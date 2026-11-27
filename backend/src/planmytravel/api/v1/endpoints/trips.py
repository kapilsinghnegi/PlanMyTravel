import json
import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Body, Header, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from planmytravel.api.deps import (
    CurrentIdentity,
    OptionalIdentity,
    RateLimiterDep,
    SessionDep,
    SettingsDep,
    TripServiceDep,
)
from planmytravel.core.auth import RequestIdentity
from planmytravel.core.exceptions import (
    SAFE_STREAM_ERROR_MESSAGE,
    AppError,
    GuestSessionRequiredError,
)
from planmytravel.core.guest_auth import issue_guest_session, validate_origin_header
from planmytravel.schemas.requirements import RequirementsPatch
from planmytravel.schemas.trip import (
    CreateTripRequest,
    CreateTripResponse,
    DeleteTripResponse,
    MessagesResponse,
    SendMessageRequest,
    TripLifecycleUpdateRequest,
    TripListResponse,
    TripStateResponse,
    TripSummaryResponse,
)

router = APIRouter(prefix="/trips", tags=["trips"])


@router.get("", response_model=TripListResponse)
async def list_trips(
    identity: CurrentIdentity,
    service: TripServiceDep,
    lifecycle: Literal["all", "active", "older", "completed", "archived"] = Query(default="all"),
    search: str | None = Query(default=None, max_length=120),
    sort: Literal["updated_desc", "created_desc", "created_asc", "name_asc"] = Query(
        default="updated_desc"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> TripListResponse:
    return await service.list_trips(
        identity,
        lifecycle=lifecycle,
        search=search,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=CreateTripResponse, status_code=status.HTTP_201_CREATED)
async def create_trip(
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    service: TripServiceDep,
    identity: OptionalIdentity,
    payload: CreateTripRequest | None = Body(default=None),
    x_guest_session_id: str | None = Header(default=None, alias="X-Guest-Session-Id"),
) -> CreateTripResponse:
    del payload
    if identity is not None:
        return await service.create_trip(identity)
    if x_guest_session_id is not None:
        raise GuestSessionRequiredError(
            "Arbitrary X-Guest-Session-Id headers are not accepted. Use a server guest session."
        )
    validate_origin_header(request, settings)
    issued = await issue_guest_session(session, settings, response)
    return await service.create_trip(RequestIdentity.for_guest(issued.guest_session_id))


@router.get("/{trip_id}", response_model=TripStateResponse)
async def get_trip(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.get_trip(trip_id, identity)


@router.patch("/{trip_id}/lifecycle", response_model=TripSummaryResponse)
async def update_trip_lifecycle(
    trip_id: uuid.UUID,
    payload: TripLifecycleUpdateRequest,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> TripSummaryResponse:
    return await service.update_lifecycle(trip_id, identity, payload)


@router.delete("/{trip_id}", response_model=DeleteTripResponse)
async def delete_trip(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> DeleteTripResponse:
    return await service.delete_trip(trip_id, identity)


@router.get("/{trip_id}/messages", response_model=MessagesResponse)
async def get_messages(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> MessagesResponse:
    return await service.get_messages(trip_id, identity)


@router.post("/{trip_id}/messages", response_model=TripStateResponse)
async def send_message(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    payload: SendMessageRequest,
    identity: CurrentIdentity,
    service: TripServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> TripStateResponse:
    await limiter.check(
        request=request,
        response=response,
        scope="chat",
        limit=settings.rate_limit_chat_limit,
        window_seconds=settings.rate_limit_chat_window_seconds,
        identity=identity,
        trip_id=trip_id,
    )
    return await service.send_message(
        trip_id=trip_id,
        identity=identity,
        content=payload.content,
        client_message_id=payload.client_message_id,
    )


@router.post("/{trip_id}/messages/stream")
async def send_message_stream(
    request: Request,
    trip_id: uuid.UUID,
    payload: SendMessageRequest,
    identity: CurrentIdentity,
    service: TripServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> StreamingResponse:
    decision = await limiter.check(
        request=request,
        response=None,
        scope="chat",
        limit=settings.rate_limit_chat_limit,
        window_seconds=settings.rate_limit_chat_window_seconds,
        identity=identity,
        trip_id=trip_id,
    )
    async def event_generator():
        try:
            async for event in service.send_message_stream(
                trip_id=trip_id,
                identity=identity,
                content=payload.content,
                client_message_id=payload.client_message_id,
            ):
                event_name = event.get("event", "message")
                data_str = json.dumps(event.get("data", {}))
                yield f"event: {event_name}\ndata: {data_str}\n\n"
        except AppError as exc:
            err_data = json.dumps(
                {
                    "error": getattr(exc, "public_message", exc.message),
                    "code": getattr(exc, "public_code", exc.code),
                }
            )
            yield f"event: message.error\ndata: {err_data}\n\n"
        except Exception:
            logging.getLogger(__name__).exception(
                "Unhandled streaming error for trip %s", trip_id
            )
            err_data = json.dumps({"error": SAFE_STREAM_ERROR_MESSAGE, "code": "stream_error"})
            yield f"event: message.error\ndata: {err_data}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-RateLimit-Limit": str(decision.limit),
            "X-RateLimit-Remaining": str(decision.remaining),
            "X-RateLimit-Reset": str(decision.reset_after_seconds),
        },
    )


@router.patch("/{trip_id}/requirements", response_model=TripStateResponse)
async def patch_requirements(
    trip_id: uuid.UUID,
    payload: RequirementsPatch,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.patch_requirements(trip_id, identity, payload)
