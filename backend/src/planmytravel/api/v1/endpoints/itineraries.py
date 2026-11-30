import uuid

from fastapi import APIRouter, Body, Query, Request, Response, status

from planmytravel.api.deps import (
    CurrentIdentity,
    ItineraryServiceDep,
    RateLimiterDep,
    SettingsDep,
)
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityMoveRequest,
    ActivityReorderRequest,
    ActivityUpdateRequest,
    ApproveProposalRequest,
    ApproveProposalResponse,
    AttractionReviewRequest,
    CheckpointRequest,
    CreateProposalRequest,
    DayUpdateRequest,
    FinalizeRequest,
    ItineraryActivityResponse,
    ItineraryComparisonResponse,
    ItineraryCreateRequest,
    ItineraryDayDetailResponse,
    ItineraryEditProposalResponse,
    ItineraryExportResponse,
    ItineraryJobCreateRequest,
    ItineraryJobResponse,
    ItineraryResponse,
    ItineraryUpdateRequest,
    ItineraryVersionSummaryResponse,
    PublicationStatusResponse,
    RestoreVersionRequest,
    ReviseProposalRequest,
    SaveCheckpointRequest,
    SaveCheckpointResponse,
)

router = APIRouter(prefix="/trips/{trip_id}/itineraries", tags=["itineraries"])
jobs_router = APIRouter(prefix="/trips/{trip_id}/itinerary-jobs", tags=["itinerary-jobs"])


@jobs_router.post("", response_model=ItineraryJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_itinerary_job(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    payload: ItineraryJobCreateRequest | None = Body(default=None),
) -> ItineraryJobResponse:
    """Start or retrieve an active background itinerary generation job."""
    await limiter.check(
        request=request,
        response=response,
        scope="itinerary",
        limit=settings.rate_limit_itinerary_limit,
        window_seconds=settings.rate_limit_itinerary_window_seconds,
        identity=guest_session_id,
        trip_id=trip_id,
    )
    return await service.start_generation_job(
        trip_id,
        guest_session_id,
        confirmed_destinations=payload.confirmed_destinations if payload else None,
        destination_scope_mode=payload.destination_scope_mode if payload else None,
        allow_broad_itinerary=payload.allow_broad_itinerary if payload else False,
    )


@jobs_router.get("/latest", response_model=ItineraryJobResponse | None)
async def get_latest_itinerary_job(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse | None:
    """Get the latest background itinerary generation job for a trip."""
    return await service.get_latest_job(trip_id, guest_session_id)


@jobs_router.post("/{job_id}/review", response_model=ItineraryJobResponse)
async def submit_attraction_review(
    trip_id: uuid.UUID,
    job_id: uuid.UUID,
    payload: AttractionReviewRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse:
    """Submit human review choices for attraction shortlist and resume scheduling."""
    return await service.submit_attraction_review(
        trip_id, guest_session_id, job_id, payload.selections
    )


@router.post("/jobs", response_model=ItineraryJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_itinerary_job_alias(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    payload: ItineraryJobCreateRequest | None = Body(default=None),
) -> ItineraryJobResponse:
    await limiter.check(
        request=request,
        response=response,
        scope="itinerary",
        limit=settings.rate_limit_itinerary_limit,
        window_seconds=settings.rate_limit_itinerary_window_seconds,
        identity=guest_session_id,
        trip_id=trip_id,
    )
    return await service.start_generation_job(
        trip_id,
        guest_session_id,
        confirmed_destinations=payload.confirmed_destinations if payload else None,
        destination_scope_mode=payload.destination_scope_mode if payload else None,
        allow_broad_itinerary=payload.allow_broad_itinerary if payload else False,
    )


@router.get("/jobs/latest", response_model=ItineraryJobResponse | None)
async def get_latest_itinerary_job_alias(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryJobResponse | None:
    return await service.get_latest_job(trip_id, guest_session_id)


@router.post("", response_model=ItineraryResponse, status_code=status.HTTP_201_CREATED)
async def create_itinerary(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    payload: ItineraryCreateRequest,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Create a new itinerary version for a trip."""
    return await service.create_itinerary(trip_id, guest_session_id, payload)


@router.get("/active", response_model=ItineraryResponse | None)
async def get_active_itinerary(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryResponse | None:
    """Retrieve the current active itinerary version for a trip."""
    return await service.get_active_itinerary(trip_id, guest_session_id)


@router.get("", response_model=list[ItineraryVersionSummaryResponse])
async def list_itinerary_versions(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> list[ItineraryVersionSummaryResponse]:
    """List all itinerary versions created for a trip."""
    return await service.list_versions(trip_id, guest_session_id)


# Static comparison & AI edit proposal routes BEFORE parameterized /{itinerary_id}


@router.get("/compare", response_model=ItineraryComparisonResponse)
async def compare_itinerary_versions(
    trip_id: uuid.UUID,
    base_id: uuid.UUID,
    target_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryComparisonResponse:
    """Compare two itinerary versions belonging to the trip."""
    return await service.compare_versions(
        trip_id, guest_session_id, base_id=base_id, target_id=target_id
    )


@router.get("/publication-status", response_model=PublicationStatusResponse)
async def get_itinerary_publication_status(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> PublicationStatusResponse:
    """Report HEAD, current finalized official snapshot, and unpublished draft indicator."""
    return await service.get_publication_status(trip_id, guest_session_id)


@router.get("/proposals", response_model=list[ItineraryEditProposalResponse])
async def list_edit_proposals(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> list[ItineraryEditProposalResponse]:
    """List AI itinerary edit proposals for a trip."""
    return await service.list_proposals(trip_id, guest_session_id)


@router.get("/proposals/latest", response_model=ItineraryEditProposalResponse | None)
async def get_latest_pending_proposal(
    trip_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryEditProposalResponse | None:
    """Retrieve the latest pending AI edit proposal for preview."""
    return await service.get_latest_pending_proposal(trip_id, guest_session_id)


@router.post(
    "/proposals",
    response_model=ItineraryEditProposalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_edit_proposal(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    payload: CreateProposalRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> ItineraryEditProposalResponse:
    """Generate a validated AI itinerary change proposal preview without mutating active data."""
    await limiter.check(
        request=request,
        response=response,
        scope="itinerary",
        limit=settings.rate_limit_itinerary_limit,
        window_seconds=settings.rate_limit_itinerary_window_seconds,
        identity=guest_session_id,
        trip_id=trip_id,
    )
    return await service.create_ai_proposal(
        trip_id,
        guest_session_id,
        prompt=payload.prompt,
        expected_version_number=payload.expected_version_number,
    )


@router.post(
    "/proposals/{proposal_id}/approve",
    response_model=ApproveProposalResponse,
)
async def approve_edit_proposal(
    trip_id: uuid.UUID,
    proposal_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    payload: ApproveProposalRequest | None = None,
) -> ApproveProposalResponse:
    """Approve and apply a pending AI proposal as a new major itinerary version."""
    itinerary, proposal, checkpoint_created = await service.approve_proposal_outcome(
        trip_id,
        guest_session_id,
        proposal_id,
        expected_version_number=payload.expected_version_number if payload else None,
        conflict_resolutions=payload.conflict_resolutions if payload else None,
        idempotency_key=payload.idempotency_key if payload else None,
    )
    return ApproveProposalResponse(
        itinerary=itinerary,
        proposal=proposal,
        checkpoint_created=checkpoint_created,
    )


@router.post(
    "/proposals/{proposal_id}/reject",
    response_model=ItineraryEditProposalResponse,
)
async def reject_edit_proposal(
    trip_id: uuid.UUID,
    proposal_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryEditProposalResponse:
    """Reject a pending AI proposal without changing the active itinerary."""
    return await service.reject_proposal(trip_id, guest_session_id, proposal_id)


@router.post(
    "/proposals/{proposal_id}/revise",
    response_model=ItineraryEditProposalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def revise_edit_proposal(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    proposal_id: uuid.UUID,
    payload: ReviseProposalRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> ItineraryEditProposalResponse:
    """Ask the AI assistant to revise a proposal against the latest active itinerary."""
    await limiter.check(
        request=request,
        response=response,
        scope="itinerary",
        limit=settings.rate_limit_itinerary_limit,
        window_seconds=settings.rate_limit_itinerary_window_seconds,
        identity=guest_session_id,
        trip_id=trip_id,
    )
    return await service.revise_proposal(
        trip_id,
        guest_session_id,
        proposal_id,
        feedback=payload.feedback,
    )


# Specific itinerary version, lifecycle, day, and activity endpoints


@router.get("/{itinerary_id}", response_model=ItineraryResponse)
async def get_itinerary(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Retrieve a specific itinerary version by ID."""
    return await service.get_itinerary(trip_id, guest_session_id, itinerary_id)


@router.patch("/{itinerary_id}", response_model=ItineraryResponse)
async def update_itinerary(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    payload: ItineraryUpdateRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Update title, description, or active status of an itinerary."""
    return await service.update_itinerary(trip_id, guest_session_id, itinerary_id, payload)


@router.post("/{itinerary_id}/save-checkpoint", response_model=SaveCheckpointResponse)
async def save_itinerary_checkpoint(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    payload: SaveCheckpointRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> SaveCheckpointResponse:
    """Validate and save accumulated manual edits as one new Draft HEAD checkpoint."""
    return await service.save_checkpoint(trip_id, guest_session_id, itinerary_id, payload)


@router.get("/{itinerary_id}/export", response_model=ItineraryExportResponse)
async def export_itinerary_version(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryExportResponse:
    """Export an exact version-stamped itinerary snapshot."""
    return await service.export_itinerary_version(trip_id, guest_session_id, itinerary_id)


@router.post("/{itinerary_id}/checkpoint", response_model=ItineraryResponse)
async def create_itinerary_checkpoint(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    payload: CheckpointRequest | None = None,
) -> ItineraryResponse:
    """Create an immutable major version checkpoint from current active itinerary state."""
    return await service.create_checkpoint(
        trip_id,
        guest_session_id,
        itinerary_id,
        summary=payload.summary if payload else None,
        expected_version_number=payload.expected_version_number if payload else None,
        idempotency_key=payload.idempotency_key if payload else None,
    )


@router.post(
    "/{itinerary_id}/restore",
    response_model=ItineraryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def restore_itinerary_version(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    payload: RestoreVersionRequest | None = None,
) -> ItineraryResponse:
    """Restore a historical version by creating a new Draft HEAD with current HEAD as parent."""
    return await service.restore_version(
        trip_id,
        guest_session_id,
        itinerary_id,
        expected_active_version_number=(
            payload.expected_active_version_number if payload else None
        ),
        idempotency_key=payload.idempotency_key if payload else None,
    )


@router.post("/{itinerary_id}/finalize", response_model=ItineraryResponse)
async def finalize_itinerary(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    payload: FinalizeRequest | None = None,
) -> ItineraryResponse:
    """Finalize a Draft or Reopened itinerary version."""
    return await service.finalize_itinerary(
        trip_id,
        guest_session_id,
        itinerary_id,
        expected_version_number=payload.expected_version_number if payload else None,
    )


@router.post("/{itinerary_id}/reopen", response_model=ItineraryResponse)
async def reopen_itinerary(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    payload: FinalizeRequest | None = None,
) -> ItineraryResponse:
    """Reopen a Finalized itinerary back into an editable state."""
    return await service.reopen_itinerary(
        trip_id,
        guest_session_id,
        itinerary_id,
        expected_version_number=payload.expected_version_number if payload else None,
    )


@router.get("/{itinerary_id}/days/{day_number}", response_model=ItineraryDayDetailResponse)
async def get_itinerary_day(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    day_number: int,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryDayDetailResponse:
    """Retrieve full details and activities for a single day."""
    return await service.get_day(trip_id, guest_session_id, itinerary_id, day_number)


@router.patch("/{itinerary_id}/days/{day_number}", response_model=ItineraryDayDetailResponse)
async def update_itinerary_day(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    day_number: int,
    payload: DayUpdateRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryDayDetailResponse:
    """Update a day's title, date, description, or notes."""
    return await service.update_day(trip_id, guest_session_id, itinerary_id, day_number, payload)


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
    guest_session_id: CurrentIdentity,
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
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryActivityResponse:
    """Edit details of an existing activity."""
    return await service.update_activity(
        trip_id, guest_session_id, itinerary_id, activity_id, payload
    )


@router.post(
    "/{itinerary_id}/activities/{activity_id}/move",
    response_model=ItineraryResponse,
)
async def move_activity(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    activity_id: uuid.UUID,
    payload: ActivityMoveRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> ItineraryResponse:
    """Move an activity to another day (or order position)."""
    return await service.move_activity(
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
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
    expected_version_number: int | None = Query(default=None, ge=1),
) -> None:
    """Remove an activity from an itinerary day."""
    await service.delete_activity(
        trip_id,
        guest_session_id,
        itinerary_id,
        activity_id,
        expected_version_number=expected_version_number,
    )


@router.post(
    "/{itinerary_id}/days/{day_number}/reorder",
    response_model=list[ItineraryActivityResponse],
)
async def reorder_activities(
    trip_id: uuid.UUID,
    itinerary_id: uuid.UUID,
    day_number: int,
    payload: ActivityReorderRequest,
    guest_session_id: CurrentIdentity,
    service: ItineraryServiceDep,
) -> list[ItineraryActivityResponse]:
    """Reorder activities within an itinerary day."""
    return await service.reorder_activities(
        trip_id,
        guest_session_id,
        itinerary_id,
        day_number,
        payload.activity_ids,
        expected_version_number=payload.expected_version_number,
    )
