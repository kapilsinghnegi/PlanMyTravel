import uuid

from fastapi import APIRouter, status

from planmytravel.api.deps import GuestSessionId, ItineraryServiceDep
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityReorderRequest,
    ActivityUpdateRequest,
    AttractionReviewRequest,
    ItineraryActivityResponse,
    ItineraryCreateRequest,
    ItineraryDayDetailResponse,
    ItineraryJobResponse,
    ItineraryResponse,
    ItineraryUpdateRequest,
    ItineraryVersionSummaryResponse,
)

router = APIRouter(prefix="/trips/{trip_id}/itineraries", tags=["itineraries"])
jobs_router = APIRouter(prefix="/trips/{trip_id}/itinerary-jobs", tags=["itinerary-jobs"])


@jobs_router.post("", response_model=ItineraryJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_itinerary_job(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse:
    """Start or retrieve an active background itinerary generation job."""
    return await service.start_generation_job(trip_id, guest_session_id)


@jobs_router.get("/latest", response_model=ItineraryJobResponse | None)
async def get_latest_itinerary_job(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse | None:
    """Get the latest background itinerary generation job for a trip."""
    return await service.get_latest_job(trip_id, guest_session_id)


@jobs_router.post("/{job_id}/review", response_model=ItineraryJobResponse)
async def submit_attraction_review(
    trip_id: uuid.UUID,
    job_id: uuid.UUID,
    payload: AttractionReviewRequest,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse:
    """Submit human review choices for attraction shortlist and resume scheduling."""
    return await service.submit_attraction_review(
        trip_id, guest_session_id, job_id, payload.selections
    )


@router.post("/jobs", response_model=ItineraryJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_itinerary_job_alias(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse:
    return await service.start_generation_job(trip_id, guest_session_id)


@router.get("/jobs/latest", response_model=ItineraryJobResponse | None)
async def get_latest_itinerary_job_alias(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse | None:
    return await service.get_latest_job(trip_id, guest_session_id)


@router.post("", response_model=ItineraryResponse, status_code=status.HTTP_201_CREATED)
async def create_itinerary(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    payload: ItineraryCreateRequest,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Create a new itinerary version for a trip."""
    return await service.create_itinerary(trip_id, guest_session_id, payload)


@router.get("/active", response_model=ItineraryResponse | None)
async def get_active_itinerary(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryResponse | None:
    """Retrieve the current active itinerary version for a trip."""
    return await service.get_active_itinerary(trip_id, guest_session_id)


@router.get("", response_model=list[ItineraryVersionSummaryResponse])
async def list_itinerary_versions(
    trip_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> list[ItineraryVersionSummaryResponse]:
    """List all itinerary versions created for a trip."""
    return await service.list_versions(trip_id, guest_session_id)


@router.get("/{itinerary_id}", response_model=ItineraryResponse)
async def get_itinerary(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Retrieve a specific itinerary version by ID."""
    return await service.get_itinerary(trip_id, guest_session_id, itinerary_id)


@router.patch("/{itinerary_id}", response_model=ItineraryResponse)
async def update_itinerary(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    payload: ItineraryUpdateRequest,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Update title, description, or active status of an itinerary."""
    return await service.update_itinerary(trip_id, guest_session_id, itinerary_id, payload)


@router.get("/{itinerary_id}/days/{day_number}", response_model=ItineraryDayDetailResponse)
async def get_itinerary_day(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    day_number: int,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryDayDetailResponse:
    """Retrieve full details and activities for a single day."""
    return await service.get_day(trip_id, guest_session_id, itinerary_id, day_number)


@router.post(
    "/{itinerary_id}/days/{day_number}/activities",
    response_model=ItineraryActivityResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_activity(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    day_number: int,
    payload: ActivityCreateRequest,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryActivityResponse:
    """Add a new custom or scheduled activity to a day."""
    return await service.add_activity(trip_id, guest_session_id, itinerary_id, day_number, payload)


@router.patch(
    "/{itinerary_id}/activities/{activity_id}",
    response_model=ItineraryActivityResponse,
)
async def update_activity(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    activity_id: uuid.UUID,
    payload: ActivityUpdateRequest,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> ItineraryActivityResponse:
    """Edit details of an existing activity."""
    return await service.update_activity(
        trip_id, guest_session_id, itinerary_id, activity_id, payload
    )


@router.delete(
    "/{itinerary_id}/activities/{activity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_activity(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    activity_id: uuid.UUID,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> None:
    """Remove an activity from an itinerary day."""
    await service.delete_activity(trip_id, guest_session_id, itinerary_id, activity_id)


@router.post(
    "/{itinerary_id}/days/{day_number}/reorder",
    response_model=list[ItineraryActivityResponse],
)
async def reorder_activities(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    day_number: int,
    payload: ActivityReorderRequest,
    guest_session_id: GuestSessionId,
    service: ItineraryServiceDep,
) -> list[ItineraryActivityResponse]:
    """Reorder activities within an itinerary day."""
    return await service.reorder_activities(
        trip_id, guest_session_id, itinerary_id, day_number, payload.activity_ids
    )
