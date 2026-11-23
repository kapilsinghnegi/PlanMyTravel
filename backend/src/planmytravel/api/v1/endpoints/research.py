import uuid

from fastapi import APIRouter, Body, status

from planmytravel.api.deps import GuestSessionId, ResearchServiceDep
from planmytravel.schemas.research import (
    AttractionSelectionUpdateRequest,
    BookingSelectionRequest,
    CategoryRetryRequest,
    ResearchDetailResponse,
    ResearchJobResponse,
    ResearchLatestResponse,
    StartResearchRequest,
)

router = APIRouter(prefix="/trips/{trip_id}/research", tags=["research"])


@router.post("", response_model=ResearchJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_research(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
    body: StartResearchRequest | None = Body(default=None),
) -> ResearchJobResponse:
    return await service.start(
        trip_id,
        guest_session_id,
        idempotency_key=body.idempotency_key if body else None,
    )


@router.post("/refresh", response_model=ResearchJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def refresh_research(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
    body: StartResearchRequest | None = Body(default=None),
) -> ResearchJobResponse:
    return await service.start(
        trip_id,
        guest_session_id,
        idempotency_key=body.idempotency_key if body else None,
    )


@router.post(
    "/categories/{category}/retry",
    response_model=ResearchJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_research_category(
    trip_id: uuid.UUID,
    category: str,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
    body: CategoryRetryRequest | None = Body(default=None),
) -> ResearchJobResponse:
    return await service.retry_category(
        trip_id,
        guest_session_id,
        category=category,
        idempotency_key=body.idempotency_key if body else None,
    )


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


@router.patch("/attractions/selection", response_model=ResearchLatestResponse)
async def update_attraction_selection(
    trip_id: uuid.UUID,
    payload: AttractionSelectionUpdateRequest,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
) -> ResearchLatestResponse:
    return await service.update_attraction_selection(trip_id, guest_session_id, payload)


@router.get("/{research_id}", response_model=ResearchDetailResponse)
async def get_research(
    trip_id: uuid.UUID,
    research_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ResearchServiceDep,
) -> ResearchDetailResponse:
    return await service.get(trip_id, guest_session_id, research_id)
