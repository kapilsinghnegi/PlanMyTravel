import uuid

from fastapi import APIRouter, status

from planmytravel.api.deps import GuestSessionId, ResearchServiceDep
from planmytravel.schemas.research import (
    BookingSelectionRequest,
    ResearchDetailResponse,
    ResearchJobResponse,
    ResearchLatestResponse,
)

router = APIRouter(prefix="/trips/{trip_id}/research", tags=["research"])


@router.post("", response_model=ResearchJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_research(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
) -> ResearchJobResponse:
    return await service.start(trip_id, guest_session_id)


@router.get("", response_model=ResearchLatestResponse)
async def get_latest_research(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
) -> ResearchLatestResponse:
    return await service.latest(trip_id, guest_session_id)


@router.patch("/selection", response_model=ResearchLatestResponse)
async def select_booking_option(
    trip_id: uuid.UUID,
    selection: BookingSelectionRequest,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
) -> ResearchLatestResponse:
    return await service.select_booking_option(trip_id, guest_session_id, selection)


@router.get("/{research_id}", response_model=ResearchDetailResponse)
async def get_research(
    trip_id: uuid.UUID,
    research_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
) -> ResearchDetailResponse:
    return await service.get(trip_id, guest_session_id, research_id)
