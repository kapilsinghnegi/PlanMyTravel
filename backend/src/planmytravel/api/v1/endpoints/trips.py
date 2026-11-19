import json
import uuid

from fastapi import APIRouter, status
from fastapi.responses import StreamingResponse

from planmytravel.api.deps import GuestSessionId, TripServiceDep
from planmytravel.schemas.requirements import RequirementsPatch
from planmytravel.schemas.trip import (
    CreateTripRequest,
    CreateTripResponse,
    MessagesResponse,
    SendMessageRequest,
    TripStateResponse,
)

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("", response_model=CreateTripResponse, status_code=status.HTTP_201_CREATED)
async def create_trip(
    payload: CreateTripRequest,
    service: TripServiceDep,
) -> CreateTripResponse:
    return await service.create_trip(payload.guest_session_id)


@router.get("/{trip_id}", response_model=TripStateResponse)
async def get_trip(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.get_trip(trip_id, guest_session_id)


@router.get("/{trip_id}/messages", response_model=MessagesResponse)
async def get_messages(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: TripServiceDep,
) -> MessagesResponse:
    return await service.get_messages(trip_id, guest_session_id)


@router.post("/{trip_id}/messages", response_model=TripStateResponse)
async def send_message(
    trip_id: uuid.UUID,
    payload: SendMessageRequest,
    guest_session_id: GuestSessionId,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.send_message(
        trip_id=trip_id,
        guest_session_id=guest_session_id,
        content=payload.content,
        client_message_id=payload.client_message_id,
    )


@router.post("/{trip_id}/messages/stream")
async def send_message_stream(
    trip_id: uuid.UUID,
    payload: SendMessageRequest,
    guest_session_id: GuestSessionId,
    service: TripServiceDep,
) -> StreamingResponse:
    async def event_generator():
        try:
            async for event in service.send_message_stream(
                trip_id=trip_id,
                guest_session_id=guest_session_id,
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
    guest_session_id: GuestSessionId,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.patch_requirements(trip_id, guest_session_id, payload)
