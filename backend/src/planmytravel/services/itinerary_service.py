"""Unified itinerary domain service: editing, AI proposals, versioning & finalization."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    AppError,
    InvalidStateTransitionError,
    ItineraryActivityNotFoundError,
    ItineraryDayNotFoundError,
    ItineraryNotFoundError,
    ProposalNotFoundError,
    StaleProposalError,
    TripNotFoundError,
    VersionConflictError,
)
from planmytravel.db.base import utcnow
from planmytravel.models.itinerary import (
    EditOperationType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEditProposal,
    ItineraryGenerationJob,
    ItineraryStatus,
    ProposalStatus,
)
from planmytravel.models.research import ResearchResult
from planmytravel.models.trip import Trip
from planmytravel.planning.editor import (
    apply_operations_to_snapshot,
    compare_snapshots,
    parse_trip_constraints,
    snapshot_from_itinerary,
)
from planmytravel.repositories.itinerary import (
    ItineraryProposalRepository,
    ItineraryRepository,
)
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityMoveRequest,
    ActivityUpdateRequest,
    AttractionCandidateResponse,
    BudgetImpactSchema,
    DayUpdateRequest,
    EditOperationSchema,
    ItineraryActivityResponse,
    ItineraryComparisonResponse,
    ItineraryCreateRequest,
    ItineraryDayDetailResponse,
    ItineraryDayResponse,
    ItineraryEditProposalResponse,
    ItineraryJobResponse,
    ItineraryResponse,
    ItineraryUpdateRequest,
    ItineraryVersionSummaryResponse,
    ManualEditConflictSchema,
    PreviewDiffSchema,
    TravelTimeImpactSchema,
    ValidationSummarySchema,
)
from planmytravel.services.access import ensure_guest_session_active

_EDITABLE_STATUSES = {ItineraryStatus.DRAFT, ItineraryStatus.REOPENED}


class ItineraryService:
    """Unified business logic and ownership enforcement for trip itineraries."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        editor_agent: ItineraryEditorAgent | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.trip_repo = TripRepository(session)
        self.itinerary_repo = ItineraryRepository(session)
        self.job_repo = ItineraryJobRepository(session)
        self.proposal_repo = ItineraryProposalRepository(session)
        self.editor_agent = editor_agent

    async def _ensure_trip_access(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip:
        trip = await self.trip_repo.get_for_guest(trip_id, guest_session_id, for_update=for_update)
        if trip is None:
            raise TripNotFoundError(f"Trip {trip_id} not found")
        ensure_guest_session_active(trip, self.settings)
        return trip

    async def _load_latest_research_data(self, trip_id: uuid.UUID) -> dict[str, Any] | None:
        res = await self.session.execute(
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id)
            .order_by(ResearchResult.created_at.desc())
            .limit(1)
        )
        row = res.scalar_one_or_none()
        if row and isinstance(row.result, dict):
            return row.result
        return None

    def _require_editable(
        self,
        itinerary: Itinerary,
        *,
        expected_version_number: int | None = None,
    ) -> None:
        if expected_version_number is not None and (
            itinerary.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Itinerary has advanced to version {itinerary.version_number} "
                f"(expected version {expected_version_number}). Reload and try again."
            )
        if not itinerary.is_active:
            raise InvalidStateTransitionError(
                f"Version {itinerary.version_number} is historical and cannot be modified."
            )
        if itinerary.status not in _EDITABLE_STATUSES:
            raise InvalidStateTransitionError(
                f"Itinerary version {itinerary.version_number} is {itinerary.status.value}. "
                "Reopen it before making changes."
            )

    def _activity_to_response(self, activity: ItineraryActivity) -> ItineraryActivityResponse:
        return ItineraryActivityResponse(
            id=activity.id,
            day_id=activity.day_id,
            order_index=activity.order_index,
            title=activity.title,
            description=activity.description,
            activity_type=activity.activity_type,
            start_time=activity.start_time,
            end_time=activity.end_time,
            duration_minutes=activity.duration_minutes,
            location_name=activity.location_name,
            location_address=activity.location_address,
            latitude=activity.latitude,
            longitude=activity.longitude,
            cost_amount=activity.cost_amount,
            currency=activity.currency,
            source_evidence_ids=activity.source_evidence_ids or [],
            is_custom=activity.is_custom,
            is_manually_edited=activity.is_manually_edited,
            manually_edited_fields=list(activity.manually_edited_fields or []),
            is_must_visit=bool(activity.is_must_visit),
            metadata=activity.metadata_ or {},
            created_at=activity.created_at,
            updated_at=activity.updated_at,
        )

    def _day_to_response(self, day: ItineraryDay) -> ItineraryDayResponse:
        activities = [self._activity_to_response(act) for act in day.activities]
        return ItineraryDayResponse(
            id=day.id,
            itinerary_id=day.itinerary_id,
            day_number=day.day_number,
            date=day.date,
            title=day.title,
            description=day.description,
            notes=day.notes,
            activity_count=len(activities),
            activities=activities,
            created_at=day.created_at,
            updated_at=day.updated_at,
        )

    def _itinerary_to_response(self, itinerary: Itinerary) -> ItineraryResponse:
        days = [self._day_to_response(day) for day in itinerary.days]
        total_activities = sum(len(day.activities) for day in itinerary.days)
        return ItineraryResponse(
            id=itinerary.id,
            trip_id=itinerary.trip_id,
            version_number=itinerary.version_number,
            is_active=itinerary.is_active,
            status=itinerary.status,
            title=itinerary.title,
            description=itinerary.description,
            total_cost=itinerary.total_cost,
            currency=itinerary.currency,
            version_summary=itinerary.version_summary,
            source_version_id=itinerary.source_version_id,
            parent_version_number=itinerary.parent_version_number,
            finalized_at=itinerary.finalized_at,
            reopened_at=itinerary.reopened_at,
            days_count=len(days),
            activities_count=total_activities,
            days=days,
            generation_metadata=itinerary.generation_metadata or {},
            created_at=itinerary.created_at,
            updated_at=itinerary.updated_at,
        )

    def _itinerary_to_summary(self, itinerary: Itinerary) -> ItineraryVersionSummaryResponse:
        total_activities = sum(len(day.activities) for day in itinerary.days)
        return ItineraryVersionSummaryResponse(
            id=itinerary.id,
            trip_id=itinerary.trip_id,
            version_number=itinerary.version_number,
            is_active=itinerary.is_active,
            status=itinerary.status,
            title=itinerary.title,
            version_summary=itinerary.version_summary,
            source_version_id=itinerary.source_version_id,
            parent_version_number=itinerary.parent_version_number,
            finalized_at=itinerary.finalized_at,
            reopened_at=itinerary.reopened_at,
            days_count=len(itinerary.days),
            activities_count=total_activities,
            total_cost=itinerary.total_cost,
            currency=itinerary.currency,
            created_at=itinerary.created_at,
            updated_at=itinerary.updated_at,
        )

    def _proposal_to_response(
        self, proposal: ItineraryEditProposal
    ) -> ItineraryEditProposalResponse:
        return ItineraryEditProposalResponse(
            id=proposal.id,
            trip_id=proposal.trip_id,
            base_itinerary_id=proposal.base_itinerary_id,
            base_version_number=proposal.base_version_number,
            status=proposal.status,
            user_request=proposal.user_request,
            operations=[EditOperationSchema(**op) for op in (proposal.operations or [])],
            affected_days=list(proposal.affected_days or []),
            explanation=proposal.explanation or "",
            preview_diff=PreviewDiffSchema(**(proposal.preview_diff or {})),
            budget_impact=BudgetImpactSchema(**(proposal.budget_impact or {})),
            travel_time_impact=TravelTimeImpactSchema(**(proposal.travel_time_impact or {})),
            validation_results=ValidationSummarySchema(**(proposal.validation_results or {})),
            manual_conflicts=[
                ManualEditConflictSchema(**c) for c in (proposal.manual_conflicts or [])
            ],
            resulting_itinerary_id=proposal.resulting_itinerary_id,
            decided_at=proposal.decided_at,
            created_at=proposal.created_at,
            updated_at=proposal.updated_at,
        )

    async def _apply_manual_ops_to_itinerary(
        self,
        *,
        trip: Trip,
        itinerary: Itinerary,
        operations: list[EditOperationSchema],
        summary_prefix: str = "Manual edits",
    ) -> Itinerary:
        """Apply validated manual operations using the shared domain engine."""
        research_data = await self._load_latest_research_data(trip.id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        snap = snapshot_from_itinerary(itinerary)
        outcome = apply_operations_to_snapshot(
            snap,
            operations,
            respect_manual_edits=False,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
        )
        new_summary = f"{summary_prefix}: {outcome.summary_text}"[:500]
        updated = await self.itinerary_repo.sync_working_snapshot(
            itinerary,
            outcome.after,
            version_summary=new_summary,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip.id, updated.version_number)
        return updated

    # ------------------------------------------------------------------------
    # Core CRUD & Versions
    # ------------------------------------------------------------------------

    async def create_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        payload: ItineraryCreateRequest,
    ) -> ItineraryResponse:
        """Create a new major itinerary version for a trip."""
        await self._ensure_trip_access(trip_id, guest_session_id)

        days_data = [
            {
                "day_number": day_req.day_number,
                "date": day_req.date,
                "title": day_req.title,
                "description": day_req.description,
                "notes": day_req.notes,
                "activities": [
                    act_req.model_dump(exclude_unset=True) for act_req in day_req.activities
                ],
            }
            for day_req in payload.days
        ]

        itinerary = await self.itinerary_repo.create_itinerary(
            trip_id=trip_id,
            title=payload.title,
            description=payload.description,
            total_cost=payload.total_cost,
            currency=payload.currency,
            is_active=payload.is_active,
            version_summary="Initial AI-generated itinerary",
            generation_metadata=payload.generation_metadata,
            days_data=days_data,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, itinerary.version_number)
        await self.session.flush()
        return self._itinerary_to_response(itinerary)

    async def get_active_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> ItineraryResponse | None:
        """Get the active itinerary version for a trip, or None if not yet created."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_active_for_trip(trip_id)
        if itinerary is None:
            return None
        return self._itinerary_to_response(itinerary)

    async def list_versions(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> list[ItineraryVersionSummaryResponse]:
        """List all itinerary versions created for a trip."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        versions = await self.itinerary_repo.list_for_trip(trip_id)
        return [self._itinerary_to_summary(v) for v in versions]

    async def get_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
    ) -> ItineraryResponse:
        """Get a specific itinerary by ID."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        return self._itinerary_to_response(itinerary)

    async def update_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        payload: ItineraryUpdateRequest,
    ) -> ItineraryResponse:
        """Update metadata or active flag on an existing itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        if payload.expected_version_number is not None and (
            itinerary.version_number != payload.expected_version_number
        ):
            raise VersionConflictError(
                f"Itinerary version mismatch (expected {payload.expected_version_number}, "
                f"current {itinerary.version_number})"
            )

        updated = await self.itinerary_repo.update_itinerary(
            itinerary,
            title=payload.title,
            description=payload.description,
            is_active=payload.is_active,
            status=payload.status,
            total_cost=payload.total_cost,
            currency=payload.currency,
            generation_metadata=payload.generation_metadata,
        )
        if payload.version_summary is not None:
            updated.version_summary = payload.version_summary
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    # ------------------------------------------------------------------------
    # Version Comparison, Checkpoints, Restoration & Finalization Lifecycle
    # ------------------------------------------------------------------------

    async def compare_versions(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        base_id: uuid.UUID,
        target_id: uuid.UUID,
    ) -> ItineraryComparisonResponse:
        """Compare any two itinerary versions belonging to the same trip."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        base = await self.itinerary_repo.get_by_id(base_id, trip_id=trip_id)
        target = await self.itinerary_repo.get_by_id(target_id, trip_id=trip_id)
        if base is None or target is None:
            raise ItineraryNotFoundError("One or both itinerary versions were not found")

        diff, budget_impact, travel_impact, _ = compare_snapshots(
            snapshot_from_itinerary(base),
            snapshot_from_itinerary(target),
        )
        return ItineraryComparisonResponse(
            base_version=self._itinerary_to_summary(base),
            target_version=self._itinerary_to_summary(target),
            diff=diff,
            budget_impact=budget_impact,
            travel_time_impact=travel_impact,
        )

    async def create_checkpoint(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        *,
        summary: str | None = None,
        expected_version_number: int | None = None,
    ) -> ItineraryResponse:
        """Save the current active itinerary as a fresh immutable major version checkpoint."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        current = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if current is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(current, expected_version_number=expected_version_number)

        snap = snapshot_from_itinerary(current)
        next_itinerary = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=snap,
            status=ItineraryStatus.DRAFT,
            version_summary=summary or f"Saved manual checkpoint from v{current.version_number}",
            source_version_id=current.id,
            parent_version_number=current.version_number,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, next_itinerary.version_number)
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            next_itinerary.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def restore_version(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        source_itinerary_id: uuid.UUID,
        *,
        expected_active_version_number: int | None = None,
    ) -> ItineraryResponse:
        """Restore a historical version by creating a new active major version snapshot."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        active = await self.itinerary_repo.get_active_for_trip(trip_id, for_update=True)
        if (
            expected_active_version_number is not None
            and active is not None
            and active.version_number != expected_active_version_number
        ):
            raise VersionConflictError(
                f"Active itinerary version changed to v{active.version_number} "
                f"(expected v{expected_active_version_number})."
            )

        source = await self.itinerary_repo.get_by_id(source_itinerary_id, trip_id=trip_id)
        if source is None:
            raise ItineraryNotFoundError(
                f"Historical itinerary version {source_itinerary_id} not found"
            )

        snap = snapshot_from_itinerary(source)
        restored = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=snap,
            status=ItineraryStatus.DRAFT,
            version_summary=f"Restored from v{source.version_number} ({source.title})",
            source_version_id=source.id,
            parent_version_number=source.version_number,
        )
        await self.proposal_repo.mark_stale_pending_expired(trip_id, restored.version_number)
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            restored.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def finalize_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> ItineraryResponse:
        """Transition a Draft or Reopened active itinerary to Finalized."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        if expected_version_number is not None and (
            itinerary.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Expected version v{expected_version_number}, found v{itinerary.version_number}."
            )
        if not itinerary.is_active:
            raise InvalidStateTransitionError("Only the active itinerary version can be finalized.")
        if itinerary.status not in {ItineraryStatus.DRAFT, ItineraryStatus.REOPENED}:
            raise InvalidStateTransitionError(
                f"Cannot finalize itinerary from status '{itinerary.status.value}'."
            )

        itinerary.status = ItineraryStatus.FINALIZED
        itinerary.finalized_at = utcnow()
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            itinerary.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def reopen_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> ItineraryResponse:
        """Reopen a Finalized itinerary cleanly into an editable Reopened state."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        if expected_version_number is not None and (
            itinerary.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Expected version v{expected_version_number}, found v{itinerary.version_number}."
            )
        if not itinerary.is_active:
            raise InvalidStateTransitionError("Only the active itinerary version can be reopened.")
        if itinerary.status != ItineraryStatus.FINALIZED:
            raise InvalidStateTransitionError(
                f"Cannot reopen itinerary in status '{itinerary.status.value}'. "
                "Only finalized itineraries can be reopened."
            )

        itinerary.status = ItineraryStatus.REOPENED
        itinerary.reopened_at = utcnow()
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            itinerary.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    # ------------------------------------------------------------------------
    # Manual Editing (Routes through Shared Domain Engine)
    # ------------------------------------------------------------------------

    async def get_day(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
    ) -> ItineraryDayDetailResponse:
        """Get details for a single itinerary day."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        day = await self.itinerary_repo.get_day_by_number(itinerary_id, day_number)
        if day is None:
            raise ItineraryDayNotFoundError(
                f"Day {day_number} not found for itinerary {itinerary_id}"
            )

        return ItineraryDayDetailResponse(**self._day_to_response(day).model_dump())

    async def update_day(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        payload: DayUpdateRequest,
    ) -> ItineraryDayDetailResponse:
        """Edit day title, date, description, or notes."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.UPDATE_DAY,
            day_number=day_number,
            day_title=payload.title,
            day_date=payload.date,
            day_description=payload.description,
            day_notes=payload.notes,
        )
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Manual day update"
        )
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        day = next(d for d in reloaded.days if d.day_number == day_number)
        return ItineraryDayDetailResponse(**self._day_to_response(day).model_dump())

    async def add_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        payload: ActivityCreateRequest,
    ) -> ItineraryActivityResponse:
        """Add an activity with unified domain validation and budget recalculation."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.ADD_ACTIVITY,
            day_number=day_number,
            title=payload.title,
            description=payload.description,
            activity_type=payload.activity_type,
            start_time=payload.start_time,
            end_time=payload.end_time,
            duration_minutes=payload.duration_minutes,
            location_name=payload.location_name,
            location_address=payload.location_address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            cost_amount=payload.cost_amount,
            currency=payload.currency,
            source_evidence_ids=payload.source_evidence_ids,
            is_custom=payload.is_custom,
            is_must_visit=payload.is_must_visit,
            metadata=payload.metadata,
        )
        before_ids = {a.id for d in itinerary.days for a in d.activities}
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Added activity"
        )
        created_act_id = next(
            (a.id for d in updated.days for a in d.activities if a.id not in before_ids),
            None,
        )
        assert created_act_id is not None
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        created_act = next(a for d in reloaded.days for a in d.activities if a.id == created_act_id)
        return self._activity_to_response(created_act)

    async def update_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        payload: ActivityUpdateRequest,
    ) -> ItineraryActivityResponse:
        """Edit an activity with field-level manual protection and budget sync."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.UPDATE_ACTIVITY,
            activity_id=activity_id,
            target_day_number=payload.day_number,
            title=payload.title,
            description=payload.description,
            activity_type=payload.activity_type,
            start_time=payload.start_time,
            end_time=payload.end_time,
            duration_minutes=payload.duration_minutes,
            location_name=payload.location_name,
            location_address=payload.location_address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            cost_amount=payload.cost_amount,
            currency=payload.currency,
            source_evidence_ids=payload.source_evidence_ids,
            is_custom=payload.is_custom,
            is_must_visit=payload.is_must_visit,
            metadata=payload.metadata,
        )
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Edited activity"
        )
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        act = next(
            (a for d in reloaded.days for a in d.activities if a.id == activity_id),
            None,
        )
        if act is None:
            raise ItineraryActivityNotFoundError(f"Activity {activity_id} not found")
        return self._activity_to_response(act)

    async def delete_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> None:
        """Remove an activity from an itinerary and recalculate schedule & budget."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.REMOVE_ACTIVITY,
            activity_id=activity_id,
        )
        await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Removed activity"
        )
        await self.session.commit()

    async def move_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        payload: ActivityMoveRequest,
    ) -> ItineraryResponse:
        """Move an activity to another day (or position) and recalculate transit & budget."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=payload.expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.MOVE_ACTIVITY,
            activity_id=activity_id,
            target_day_number=payload.target_day_number,
            target_order_index=payload.target_order_index,
        )
        updated = await self._apply_manual_ops_to_itinerary(
            trip=trip, itinerary=itinerary, operations=[op], summary_prefix="Moved activity"
        )
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        return self._itinerary_to_response(reloaded)

    async def reorder_activities(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        activity_ids: list[uuid.UUID],
        *,
        expected_version_number: int | None = None,
    ) -> list[ItineraryActivityResponse]:
        """Reorder activities within an itinerary day and recalculate transit times."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        itinerary = await self.itinerary_repo.get_by_id(
            itinerary_id, trip_id=trip_id, for_update=True
        )
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        self._require_editable(itinerary, expected_version_number=expected_version_number)

        op = EditOperationSchema(
            operation_type=EditOperationType.REORDER_ACTIVITIES,
            day_number=day_number,
            ordered_activity_ids=activity_ids,
        )
        try:
            updated = await self._apply_manual_ops_to_itinerary(
                trip=trip,
                itinerary=itinerary,
                operations=[op],
                summary_prefix="Reordered activities",
            )
        except AppError as exc:
            if "do not match activities" in exc.message:
                raise AppError(
                    "Provided activity IDs do not match the activities in this day",
                    code="invalid_activity_ids",
                ) from exc
            raise
        await self.session.commit()
        reloaded = await self.itinerary_repo.get_by_id(
            updated.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded is not None
        day = next(d for d in reloaded.days if d.day_number == day_number)
        return [self._activity_to_response(act) for act in day.activities]

    # ------------------------------------------------------------------------
    # AI Conversational Proposals, Preview, Approval, Rejection, Revision
    # ------------------------------------------------------------------------

    async def create_ai_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        prompt: str,
        history: list[dict[str, str]] | None = None,
        expected_version_number: int | None = None,
        revision_feedback: str | None = None,
        previous_explanation: str | None = None,
    ) -> ItineraryEditProposalResponse:
        """Generate a validated, non-mutating AI change proposal preview."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id)
        active = await self.itinerary_repo.get_active_for_trip(trip_id)
        if active is None:
            raise ItineraryNotFoundError("Generate an itinerary before requesting AI edits.")
        if expected_version_number is not None and (
            active.version_number != expected_version_number
        ):
            raise VersionConflictError(
                f"Itinerary changed to v{active.version_number} "
                f"(expected v{expected_version_number})."
            )
        if active.status not in _EDITABLE_STATUSES:
            raise InvalidStateTransitionError(
                "This itinerary is finalized. Reopen it before asking the assistant to modify it."
            )
        if self.editor_agent is None:
            from planmytravel.core.exceptions import AIProviderNotConfiguredError

            raise AIProviderNotConfiguredError()

        research_data = await self._load_latest_research_data(trip_id)
        snap = snapshot_from_itinerary(active)

        explanation, operations = await self.editor_agent.propose(
            snapshot=snap,
            requirements=trip.requirements or {},
            research_data=research_data,
            user_request=prompt,
            history=history,
            revision_feedback=revision_feedback,
            previous_explanation=previous_explanation,
        )

        return await self.build_and_store_proposal(
            trip=trip,
            active=active,
            user_request=prompt,
            explanation=explanation,
            operations=operations,
            research_data=research_data,
        )

    async def build_and_store_proposal(
        self,
        *,
        trip: Trip,
        active: Itinerary,
        user_request: str,
        explanation: str,
        operations: list[EditOperationSchema],
        research_data: dict[str, Any] | None = None,
    ) -> ItineraryEditProposalResponse:
        """Validate operations against active snapshot and persist a Pending preview proposal."""
        self._require_editable(active)
        if research_data is None:
            research_data = await self._load_latest_research_data(trip.id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        snap = snapshot_from_itinerary(active)

        outcome = apply_operations_to_snapshot(
            snap,
            operations,
            respect_manual_edits=True,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
        )

        # Mark older pending proposals superseded cleanly before creating the new preview
        await self.proposal_repo.supersede_pending(trip.id)
        proposal = await self.proposal_repo.create(
            trip_id=trip.id,
            base_itinerary_id=active.id,
            base_version_number=active.version_number,
            user_request=user_request,
            operations=[op.model_dump(mode="json", exclude_none=True) for op in operations],
            affected_days=outcome.affected_days,
            explanation=explanation,
            preview_diff=outcome.preview_diff.model_dump(mode="json"),
            budget_impact=outcome.budget_impact.model_dump(mode="json"),
            travel_time_impact=outcome.travel_time_impact.model_dump(mode="json"),
            validation_results=outcome.validation_summary.model_dump(mode="json"),
            manual_conflicts=[c.model_dump(mode="json") for c in outcome.manual_conflicts],
        )
        await self.session.commit()
        await self.session.refresh(proposal)
        return self._proposal_to_response(proposal)

    async def list_proposals(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> list[ItineraryEditProposalResponse]:
        await self._ensure_trip_access(trip_id, guest_session_id)
        proposals = await self.proposal_repo.list_for_trip(trip_id)
        return [self._proposal_to_response(p) for p in proposals]

    async def get_latest_pending_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
    ) -> ItineraryEditProposalResponse | None:
        await self._ensure_trip_access(trip_id, guest_session_id)
        proposal = await self.proposal_repo.get_latest_pending(trip_id)
        return self._proposal_to_response(proposal) if proposal else None

    async def approve_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
        *,
        expected_version_number: int | None = None,
    ) -> tuple[ItineraryResponse, ItineraryEditProposalResponse]:
        """Atomically approve a Pending AI proposal, creating a new major itinerary version."""
        trip = await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        proposal = await self.proposal_repo.get_by_id(proposal_id, trip_id, for_update=True)
        if proposal is None:
            raise ProposalNotFoundError(f"Proposal {proposal_id} not found")

        if proposal.status == ProposalStatus.EXPIRED:
            raise StaleProposalError(
                f"This proposal was created for version v{proposal.base_version_number} "
                "and has expired because a newer itinerary version is now active. "
                "Ask AI to revise the proposal before applying."
            )
        if proposal.status != ProposalStatus.PENDING:
            raise InvalidStateTransitionError(
                f"Proposal has already been {proposal.status.value} and cannot be applied again."
            )

        active = await self.itinerary_repo.get_active_for_trip(trip_id, for_update=True)
        if active is None:
            raise ItineraryNotFoundError("No active itinerary found for this trip.")

        if expected_version_number is not None and active.version_number != expected_version_number:
            raise VersionConflictError(
                f"Active itinerary changed to v{active.version_number} "
                f"(expected v{expected_version_number})."
            )

        if active.status not in _EDITABLE_STATUSES:
            raise InvalidStateTransitionError(
                f"Active itinerary v{active.version_number} is {active.status.value}. "
                "Reopen it before applying changes."
            )

        # Stale proposal check: detect base itinerary / version mismatch before applying!
        if (
            active.id != proposal.base_itinerary_id
            or active.version_number != proposal.base_version_number
        ):
            proposal.status = ProposalStatus.EXPIRED
            proposal.decided_at = utcnow()
            await self.session.commit()
            raise StaleProposalError(
                f"This proposal was created for version v{proposal.base_version_number}, "
                f"but the active itinerary is now v{active.version_number}. "
                "Ask AI to revise the proposal against the latest itinerary before applying."
            )

        ops = [EditOperationSchema(**raw) for raw in (proposal.operations or [])]
        research_data = await self._load_latest_research_data(trip_id)
        constraints = parse_trip_constraints(trip.requirements or {}, research_data=research_data)
        outcome = apply_operations_to_snapshot(
            snapshot_from_itinerary(active),
            ops,
            respect_manual_edits=True,
            constraints=constraints,
            research_data=research_data,
            strict_schedule=False,
        )

        next_status = (
            ItineraryStatus.REOPENED
            if active.status == ItineraryStatus.REOPENED
            else ItineraryStatus.DRAFT
        )
        summary = f"AI edit (from v{active.version_number}): {outcome.summary_text}"[:500]
        new_version = await self.itinerary_repo.create_version_from_working(
            trip_id=trip_id,
            working=outcome.after,
            status=next_status,
            version_summary=summary,
            source_version_id=active.id,
            parent_version_number=active.version_number,
        )

        proposal.status = ProposalStatus.APPROVED
        proposal.resulting_itinerary_id = new_version.id
        proposal.decided_at = utcnow()
        await self.session.commit()
        reloaded_ver = await self.itinerary_repo.get_by_id(
            new_version.id, trip_id=trip_id, populate_existing=True
        )
        assert reloaded_ver is not None
        await self.session.refresh(proposal)
        return self._itinerary_to_response(reloaded_ver), self._proposal_to_response(proposal)

    async def reject_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
    ) -> ItineraryEditProposalResponse:
        """Reject a Pending proposal without modifying the active itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id, for_update=True)
        proposal = await self.proposal_repo.get_by_id(proposal_id, trip_id, for_update=True)
        if proposal is None:
            raise ProposalNotFoundError(f"Proposal {proposal_id} not found")
        if proposal.status not in {ProposalStatus.PENDING, ProposalStatus.EXPIRED}:
            raise InvalidStateTransitionError(
                f"Proposal is already {proposal.status.value} and cannot be rejected."
            )
        proposal.status = ProposalStatus.REJECTED
        proposal.decided_at = utcnow()
        await self.session.commit()
        await self.session.refresh(proposal)
        return self._proposal_to_response(proposal)

    async def revise_proposal(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        proposal_id: uuid.UUID,
        *,
        feedback: str,
        history: list[dict[str, str]] | None = None,
    ) -> ItineraryEditProposalResponse:
        """Ask AI to regenerate/revise a proposal against the latest active itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        existing = await self.proposal_repo.get_by_id(proposal_id, trip_id)
        if existing is None:
            raise ProposalNotFoundError(f"Proposal {proposal_id} not found")
        if existing.status in {ProposalStatus.APPROVED, ProposalStatus.REJECTED}:
            raise InvalidStateTransitionError(
                f"Cannot revise a proposal that was already {existing.status.value}."
            )

        return await self.create_ai_proposal(
            trip_id,
            guest_session_id,
            prompt=existing.user_request,
            history=history,
            revision_feedback=feedback,
            previous_explanation=existing.explanation,
        )

    # ------------------------------------------------------------------------
    # Background Generation Jobs (Preserved from Task 5.2 / 5.3)
    # ------------------------------------------------------------------------

    def _job_to_response(self, job: ItineraryGenerationJob) -> ItineraryJobResponse:
        shortlist_items = [
            AttractionCandidateResponse(**item) if isinstance(item, dict) else item
            for item in (job.shortlist or [])
        ]
        return ItineraryJobResponse(
            id=job.id,
            trip_id=job.trip_id,
            status=job.status,
            itinerary_id=job.itinerary_id,
            shortlist=shortlist_items,
            user_selections=job.user_selections or {},
            last_error=job.last_error,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    async def start_generation_job(
        self, trip_id: uuid.UUID, guest_session_id: uuid.UUID
    ) -> ItineraryJobResponse:
        await self._ensure_trip_access(trip_id, guest_session_id)
        active_job = await self.job_repo.get_active_for_trip(trip_id)
        if active_job is not None:
            return self._job_to_response(active_job)

        job = await self.job_repo.create(trip_id=trip_id)
        await self.session.commit()
        await self.session.refresh(job)
        return self._job_to_response(job)

    async def get_latest_job(
        self, trip_id: uuid.UUID, guest_session_id: uuid.UUID
    ) -> ItineraryJobResponse | None:
        await self._ensure_trip_access(trip_id, guest_session_id)
        job = await self.job_repo.get_latest_for_trip(trip_id)
        if job is None:
            return None
        return self._job_to_response(job)

    async def submit_attraction_review(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        job_id: uuid.UUID,
        selections: dict[str, str],
    ) -> ItineraryJobResponse:
        await self._ensure_trip_access(trip_id, guest_session_id)
        job = await self.job_repo.submit_review(
            job_id=job_id,
            trip_id=trip_id,
            user_selections=selections,
        )
        if job is None:
            raise AppError(
                "Generation job not found or not in awaiting review state",
                code="job_not_awaiting_review",
            )
        await self.session.commit()
        await self.session.refresh(job)
        return self._job_to_response(job)
