import json
import uuid
from typing import Literal

from fastapi import APIRouter, Body, Query, status
from fastapi.responses import StreamingResponse

from planmytravel.api.deps import CurrentIdentity, OptionalIdentity, TripServiceDep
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
    service: TripServiceDep,
    identity: OptionalIdentity,
    payload: CreateTripRequest | None = Body(default=None),
) -> CreateTripResponse:
    if identity is not None and identity.is_authenticated:
        return await service.create_trip(identity)
    if identity is not None and identity.guest_session_id is not None:
        return await service.create_trip(identity)
    return await service.create_trip(payload.guest_session_id if payload else None)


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
    trip_id: uuid.UUID,
    payload: SendMessageRequest,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.send_message(
        trip_id=trip_id,
        identity=identity,
        content=payload.content,
        client_message_id=payload.client_message_id,
    )


@router.post("/{trip_id}/messages/stream")
async def send_message_stream(
    trip_id: uuid.UUID,
    payload: SendMessageRequest,
    identity: CurrentIdentity,
    service: TripServiceDep,
) -> StreamingResponse:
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
        except Exception as exc:
            err_data = json.dumps({"error": str(exc), "code": "stream_error"})
            yield f"event: message.error\ndata: {err_data}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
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
