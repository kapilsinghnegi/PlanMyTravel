import uuid

from fastapi import APIRouter, Body, status

from planmytravel.api.deps import CurrentIdentity, ResearchServiceDep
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
    identity: CurrentIdentity,
    service: ResearchServiceDep,
    body: StartResearchRequest | None = Body(default=None),
) -> ResearchJobResponse:
    return await service.start(
        trip_id,
        identity,
        idempotency_key=body.idempotency_key if body else None,
    )


@router.post("/refresh", response_model=ResearchJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def refresh_research(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: ResearchServiceDep,
    body: StartResearchRequest | None = Body(default=None),
) -> ResearchJobResponse:
    return await service.start(
        trip_id,
        identity,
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
    identity: CurrentIdentity,
    service: ResearchServiceDep,
    body: CategoryRetryRequest | None = Body(default=None),
) -> ResearchJobResponse:
    return await service.retry_category(
        trip_id,
        identity,
        category=category,
        idempotency_key=body.idempotency_key if body else None,
    )


@router.get("", response_model=ResearchLatestResponse)
async def get_latest_research(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: ResearchServiceDep,
) -> ResearchLatestResponse:
    return await service.latest(trip_id, identity)


@router.patch("/selection", response_model=ResearchLatestResponse)
async def select_booking_option(
    trip_id: uuid.UUID,
    selection: BookingSelectionRequest,
    identity: CurrentIdentity,
    service: ResearchServiceDep,
) -> ResearchLatestResponse:
    return await service.select_booking_option(trip_id, identity, selection)


@router.patch("/attractions/selection", response_model=ResearchLatestResponse)
async def update_attraction_selection(
    trip_id: uuid.UUID,
    payload: AttractionSelectionUpdateRequest,
    identity: CurrentIdentity,
    service: ResearchServiceDep,
) -> ResearchLatestResponse:
    return await service.update_attraction_selection(trip_id, identity, payload)


@router.get("/{research_id}", response_model=ResearchDetailResponse)
async def get_research(
    trip_id: uuid.UUID,
    research_id: uuid.UUID,
    identity: CurrentIdentity,
    service: ResearchServiceDep,
) -> ResearchDetailResponse:
    return await service.get(trip_id, identity, research_id)
