import uuid

from fastapi import APIRouter, status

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


@router.patch("/{trip_id}/requirements", response_model=TripStateResponse)
async def patch_requirements(
    trip_id: uuid.UUID,
    payload: RequirementsPatch,
    guest_session_id: GuestSessionId,
    service: TripServiceDep,
) -> TripStateResponse:
    return await service.patch_requirements(trip_id, guest_session_id, payload)
