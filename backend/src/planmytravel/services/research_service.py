from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.engine import apply_booking_selection
from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import InvalidStateTransitionError, NotFoundError
from planmytravel.models.research import (
    ACTIVE_RESEARCH_JOB_STATUSES,
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
)
from planmytravel.models.research import (
    ResearchRunType as ModelRunType,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.repositories.research import (
    ResearchJobRepository,
    ResearchResultRepository,
)
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    RESEARCH_RETRYABLE_CATEGORIES,
    AttractionSelectionStatus,
    AttractionSelectionUpdateRequest,
    AttractionUserState,
    BookingSelectionRequest,
    ResearchCompletenessStatus,
    ResearchContent,
    ResearchJobResponse,
    ResearchLatestResponse,
    ResearchOperationOutcome,
    ResearchRunType,
    ResearchStage,
    ResearchStageStatus,
)
from planmytravel.services import requirements as req_service
from planmytravel.services.access import ensure_guest_session_active
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.research_freshness import compute_outdated_categories

logger = logging.getLogger(__name__)

ELIGIBLE_TRIP_STATUSES = {TripStatus.CONFIRMED, TripStatus.READY_FOR_RESEARCH}


STAGE_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    ("preferences", "Understanding preferences", "Trip details and constraints confirmed"),
    ("destination", "Researching destination", "Overview, practical info, and destination vibe"),
    ("attractions", "Finding attractions", "Top sights, cultural spots, and local experiences"),
    ("transportation", "Comparing travel options", "Flights, trains, and local transfers"),
    ("accommodation", "Finding suitable accommodation", "Hotels, stay areas, and booking links"),
    ("budget", "Estimating budget", "Analysing scoped costs and category totals"),
    (
        "synthesis",
        "Organizing booking links",
        "Compiling structured recommendations and provider links",
    ),
)


def derive_stages(job: ResearchJob) -> list[ResearchStage]:
    evidence = getattr(job, "evidence", None) or []
    sections = {getattr(item, "section", "") for item in evidence}
    status = job.status

    if status == ResearchJobStatus.COMPLETED:
        return [
            ResearchStage(
                key=key,
                label=label,
                status=ResearchStageStatus.COMPLETED,
                description=desc,
            )
            for key, label, desc in STAGE_DEFINITIONS
        ]

    step_completed = [
        True,  # preferences
        bool("overview" in sections or "practical" in sections),
        bool("attractions" in sections or "local_experiences" in sections),
        bool(
            "transportation" in sections
            or "flights" in sections
            or "trains" in sections
            or "transfers" in sections
        ),
        bool("accommodation" in sections),
        bool("costs" in sections),
        status == ResearchJobStatus.COMPLETED,
    ]

    active_idx = next(
        (i for i, comp in enumerate(step_completed) if not comp), len(STAGE_DEFINITIONS) - 1
    )

    stages: list[ResearchStage] = []
    for i, (key, label, desc) in enumerate(STAGE_DEFINITIONS):
        if step_completed[i]:
            stage_status = ResearchStageStatus.COMPLETED
        elif i == active_idx:
            if status == ResearchJobStatus.FAILED:
                stage_status = ResearchStageStatus.ERROR
            elif status in (
                ResearchJobStatus.PROCESSING,
                ResearchJobStatus.PENDING,
                ResearchJobStatus.RETRY_SCHEDULED,
                ResearchJobStatus.RATE_LIMITED,
            ):
                stage_status = ResearchStageStatus.RUNNING
            else:
                stage_status = ResearchStageStatus.PENDING
        else:
            stage_status = ResearchStageStatus.PENDING

        stages.append(
            ResearchStage(
                key=key,
                label=label,
                status=stage_status,
                description=desc,
            )
        )
    return stages


class ResearchService:
    """Owns research eligibility, job creation and result retrieval."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.trips = TripRepository(session)
        self.jobs = ResearchJobRepository(session)
        self.results = ResearchResultRepository(session)

    async def start(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        *,
        idempotency_key: str | None = None,
    ) -> ResearchJobResponse:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        ensure_guest_session_active(trip, self.settings)
        active_result = await self.results.get_active_for_trip(trip_id)
        self._ensure_eligible(trip, has_prior_research=active_result is not None)

        if idempotency_key:
            existing_idem = await self.jobs.get_by_idempotency_key(trip_id, idempotency_key)
            if existing_idem is not None:
                return self._job_response(existing_idem)

        job = await self.jobs.get_active_for_trip(trip_id, run_type=ModelRunType.FULL)
        if job is None:
            job = await self.jobs.create(
                trip_id=trip_id,
                owner_user_id=trip.owner_user_id,
                max_attempts=self.settings.research_max_attempts,
                run_type=ModelRunType.FULL,
                idempotency_key=idempotency_key,
                previous_result_id=active_result.id if active_result is not None else None,
                requirements_snapshot=dict(trip.requirements or {}),
            )
            try:
                await self.session.commit()
            except IntegrityError:
                await self.session.rollback()
                job = await self.jobs.get_active_for_trip(trip_id, run_type=ModelRunType.FULL)
                if job is None and idempotency_key:
                    job = await self.jobs.get_by_idempotency_key(trip_id, idempotency_key)
                if job is None:
                    raise
            else:
                await self.session.refresh(job)
        else:
            await self.session.commit()
        return self._job_response(job)

    async def retry_category(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        *,
        category: str,
        idempotency_key: str | None = None,
    ) -> ResearchJobResponse:
        normalized_category = category.strip().lower()
        if normalized_category not in RESEARCH_RETRYABLE_CATEGORIES:
            raise InvalidStateTransitionError(
                f"Research category '{category}' cannot be retried individually"
            )

        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        ensure_guest_session_active(trip, self.settings)
        active_result = await self.results.get_active_for_trip(trip_id)
        self._ensure_eligible(trip, has_prior_research=active_result is not None)

        if idempotency_key:
            existing_idem = await self.jobs.get_by_idempotency_key(trip_id, idempotency_key)
            if existing_idem is not None:
                return self._job_response(existing_idem)

        # If a full refresh is already running, reuse it rather than starting a conflicting retry.
        active_full = await self.jobs.get_active_for_trip(trip_id, run_type=ModelRunType.FULL)
        if active_full is not None:
            await self.session.commit()
            return self._job_response(active_full)

        if active_result is None:
            # No prior result yet: fall back cleanly to a full research job.
            return await self.start(trip_id, identity, idempotency_key=idempotency_key)

        existing_cat = await self.jobs.get_active_for_trip(
            trip_id,
            run_type=ModelRunType.CATEGORY_RETRY,
            target_category=normalized_category,
        )
        if existing_cat is not None:
            await self.session.commit()
            return self._job_response(existing_cat)

        job = await self.jobs.create(
            trip_id=trip_id,
            owner_user_id=trip.owner_user_id,
            max_attempts=self.settings.research_max_attempts,
            run_type=ModelRunType.CATEGORY_RETRY,
            target_category=normalized_category,
            idempotency_key=idempotency_key,
            previous_result_id=active_result.id,
            requirements_snapshot=dict(trip.requirements or {}),
        )
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            job = await self.jobs.get_active_for_trip(
                trip_id,
                run_type=ModelRunType.CATEGORY_RETRY,
                target_category=normalized_category,
            )
            if job is None and idempotency_key:
                job = await self.jobs.get_by_idempotency_key(trip_id, idempotency_key)
            if job is None:
                raise
        else:
            await self.session.refresh(job)
        return self._job_response(job)

    async def latest(
        self, trip_id: uuid.UUID, identity: RequestIdentity | uuid.UUID
    ) -> ResearchLatestResponse:
        trip = await self._owned_trip(trip_id, identity)
        job = await self.jobs.latest_for_trip(trip.id)
        active_jobs = await self.jobs.list_active_for_trip(trip.id)
        active_record = await self.results.get_active_for_trip(trip.id)
        raw_content = self._content(active_record)
        requirements = TripRequirements.model_validate(trip.requirements or {})

        outdated_map: dict[str, str] = {}
        content = raw_content
        if active_record is not None and raw_content is not None:
            outdated_map = compute_outdated_categories(
                requirements,
                result_snapshot=active_record.requirements_snapshot or None,
                category_snapshots=raw_content.category_snapshots or None,
            )
            if outdated_map:
                updated_statuses = [
                    item.model_copy(
                        update={
                            "outdated": item.category in outdated_map,
                            "outdated_reason": outdated_map.get(item.category),
                        }
                    )
                    for item in raw_content.category_statuses
                ]
                content = raw_content.model_copy(update={"category_statuses": updated_statuses})

        selections = self._build_attraction_selections(trip, content)
        outcome = self._build_operation_outcome(job, active_record, content)
        return ResearchLatestResponse(
            job=self._job_response(job) if job is not None else None,
            result=content,
            active_jobs=[self._job_response(item) for item in active_jobs],
            active_result_id=active_record.id if active_record is not None else None,
            previous_result_id=(
                getattr(job, "previous_result_id", None)
                or (active_record.previous_result_id if active_record is not None else None)
            ),
            outdated_categories=outdated_map,
            attraction_selections=selections,
            operation_outcome=outcome,
        )

    async def get(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        research_id: uuid.UUID,
    ) -> ResearchLatestResponse:
        trip = await self._owned_trip(trip_id, identity)
        job = await self.jobs.get_for_trip(research_id, trip.id)
        if job is None:
            raise NotFoundError("Research not found")
        record = await self.results.get_for_job(job.id)
        active_fallback = (
            record if record is not None else await self.results.get_active_for_trip(trip.id)
        )
        content = self._content(active_fallback)
        return ResearchLatestResponse(
            job=self._job_response(job),
            result=content,
            active_result_id=active_fallback.id if active_fallback is not None else None,
            previous_result_id=getattr(job, "previous_result_id", None),
            attraction_selections=self._build_attraction_selections(trip, content),
            operation_outcome=self._build_operation_outcome(job, active_fallback, content),
        )

    async def select_booking_option(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        selection: BookingSelectionRequest,
    ) -> ResearchLatestResponse:
        trip = await self._owned_trip(trip_id, identity)
        record = await self.results.get_active_for_trip(trip.id, for_update=True)
        content = self._content(record)
        if record is None or content is None:
            raise NotFoundError("Research results not found")

        requirements = TripRequirements.model_validate(trip.requirements or {})
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=(requirements.budget.currency if requirements.budget else None),
            payloads=(content,),
            destination=requirements.destination,
        )
        updated_content = apply_booking_selection(
            content,
            requirements,
            hotel_id=selection.hotel_id,
            route_id=selection.route_id,
            fx_rates=fx_rates,
        )
        serialized = updated_content.model_dump(mode="json", exclude={"sources"})
        await self.results.update_result(record, result=serialized)
        await self.session.commit()
        return await self.latest(trip_id, identity)

    async def update_attraction_selection(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        payload: AttractionSelectionUpdateRequest,
    ) -> ResearchLatestResponse:
        """Persist user attraction preference across future research refreshes."""
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        ensure_guest_session_active(trip, self.settings)

        current_map = dict(trip.attraction_selections or {})
        if payload.state == AttractionUserState.RECOMMENDED:
            current_map.pop(payload.attraction_id, None)
        else:
            current_map[payload.attraction_id] = {
                "attraction_id": payload.attraction_id,
                "name": payload.name.strip(),
                "category": payload.category,
                "state": payload.state.value,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        trip.attraction_selections = current_map
        await self.session.commit()
        return await self.latest(trip_id, identity)

    async def _owned_trip(self, trip_id: uuid.UUID, identity: RequestIdentity | uuid.UUID) -> Trip:
        trip = await self.trips.get_for_identity(trip_id, identity)
        if trip is None:
            raise NotFoundError("Trip not found")
        ensure_guest_session_active(trip, self.settings)
        return trip

    def _ensure_eligible(self, trip: Trip, *, has_prior_research: bool = False) -> None:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        if req_service.missing_required_fields(requirements):
            raise InvalidStateTransitionError("A few required trip details are still missing")
        if trip.status == TripStatus.AWAITING_CONFIRMATION and has_prior_research:
            trip.status = TripStatus.READY_FOR_RESEARCH
            if trip.confirmed_at is None:
                trip.confirmed_at = trip.updated_at
        if trip.status not in ELIGIBLE_TRIP_STATUSES:
            raise InvalidStateTransitionError("Confirm your trip details before starting research")
        if trip.status == TripStatus.CONFIRMED:
            trip.status = TripStatus.READY_FOR_RESEARCH
            if trip.confirmed_at is None:
                trip.confirmed_at = trip.updated_at

    def _job_response(self, job: ResearchJob) -> ResearchJobResponse:
        raw_run_type = getattr(job, "run_type", "full") or "full"
        try:
            run_type = ResearchRunType(raw_run_type)
        except ValueError:
            run_type = ResearchRunType.FULL

        if job.status in ACTIVE_RESEARCH_JOB_STATUSES:
            comp = (
                ResearchCompletenessStatus.RUNNING
                if job.status == ResearchJobStatus.PROCESSING
                else ResearchCompletenessStatus.PENDING
            )
        elif job.status == ResearchJobStatus.FAILED:
            comp = ResearchCompletenessStatus.FAILED
        elif job.result is not None:
            try:
                comp = ResearchCompletenessStatus(
                    getattr(job.result, "completeness_status", "complete")
                )
            except ValueError:
                comp = ResearchCompletenessStatus.COMPLETE
        else:
            comp = ResearchCompletenessStatus.COMPLETE

        return ResearchJobResponse(
            id=job.id,
            trip_id=job.trip_id,
            status=job.status.value,
            run_type=run_type,
            target_category=getattr(job, "target_category", None),
            completeness_status=comp,
            stages=derive_stages(job),
            started_at=getattr(job, "started_at", None),
            completed_at=getattr(job, "completed_at", None),
            failure_reason=(
                getattr(job, "safe_error", None) if job.status == ResearchJobStatus.FAILED else None
            ),
            previous_result_id=getattr(job, "previous_result_id", None),
            idempotency_key=getattr(job, "idempotency_key", None),
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _build_attraction_selections(
        self, trip: Trip, content: ResearchContent | None
    ) -> list[AttractionSelectionStatus]:
        stored = getattr(trip, "attraction_selections", None) or {}
        if not isinstance(stored, dict):
            return []
        known_ids: set[str] = set()
        known_names: set[str] = set()
        if content is not None:
            for item in (
                *content.attractions,
                *content.local_experiences,
                *content.day_trips,
            ):
                if getattr(item, "id", None):
                    known_ids.add(str(item.id))
                norm = normalize_place_identity(item.name)
                if norm:
                    known_names.add(norm)

        out: list[AttractionSelectionStatus] = []
        for att_id, raw in stored.items():
            if isinstance(raw, str):
                name = att_id
                category = None
                state_str = raw
                updated_at = None
            elif isinstance(raw, dict):
                name = str(raw.get("name") or att_id)
                category = raw.get("category")
                state_str = str(raw.get("state") or "selected")
                raw_ts = raw.get("updated_at")
                try:
                    updated_at = datetime.fromisoformat(raw_ts) if isinstance(raw_ts, str) else None
                except ValueError:
                    updated_at = None
            else:
                continue
            try:
                state = AttractionUserState(state_str)
            except ValueError:
                state = AttractionUserState.SELECTED
            matched = (
                True
                if content is None
                else (att_id in known_ids or normalize_place_identity(name) in known_names)
            )
            out.append(
                AttractionSelectionStatus(
                    attraction_id=att_id,
                    name=name,
                    category=category,
                    state=state,
                    matched_in_research=matched,
                    is_unconfirmed=not matched,
                    updated_at=updated_at,
                )
            )
        return out

    def _build_operation_outcome(
        self,
        job: ResearchJob | None,
        active_record: ResearchResult | None,
        content: ResearchContent | None,
    ) -> ResearchOperationOutcome:
        if job is None:
            return ResearchOperationOutcome(status="idle")
        raw_rt = getattr(job, "run_type", "full") or "full"
        try:
            rt = ResearchRunType(raw_rt)
        except ValueError:
            rt = ResearchRunType.FULL
        target = getattr(job, "target_category", None)
        preserved = active_record is not None and (
            job.status in ACTIVE_RESEARCH_JOB_STATUSES or job.status == ResearchJobStatus.FAILED
        )
        if job.status in ACTIVE_RESEARCH_JOB_STATUSES:
            return ResearchOperationOutcome(
                status="running",
                run_type=rt,
                target_category=target,
                completeness_status=ResearchCompletenessStatus.RUNNING,
                preserved_previous_result=preserved,
                message=(
                    f"Refreshing {target.replace('_', ' ')}..."
                    if rt == ResearchRunType.CATEGORY_RETRY and target
                    else "Researching destination details..."
                ),
            )
        if job.status == ResearchJobStatus.FAILED:
            return ResearchOperationOutcome(
                status="failed",
                run_type=rt,
                target_category=target,
                completeness_status=ResearchCompletenessStatus.FAILED,
                preserved_previous_result=active_record is not None,
                message=getattr(job, "safe_error", None)
                or "Research could not be completed. Please try again.",
            )
        comp = (
            content.completeness_status
            if content is not None
            else ResearchCompletenessStatus.COMPLETE
        )
        if comp == ResearchCompletenessStatus.PARTIAL:
            return ResearchOperationOutcome(
                status="partial",
                run_type=rt,
                target_category=target,
                completeness_status=comp,
                preserved_previous_result=False,
                message="Research completed with some incomplete sections.",
            )
        return ResearchOperationOutcome(
            status="completed",
            run_type=rt,
            target_category=target,
            completeness_status=comp,
            preserved_previous_result=False,
            message=(
                f"Updated {target.replace('_', ' ')}."
                if rt == ResearchRunType.CATEGORY_RETRY and target
                else "Destination research is up to date."
            ),
        )

    def _content(self, result: ResearchResult | None) -> ResearchContent | None:
        if result is None:
            return None
        payload = {**result.result, "sources": result.sources}
        payload.setdefault("schema_version", result.schema_version)
        try:
            return ResearchContent.model_validate(payload)
        except ValidationError:
            logger.warning("Stored research result could not be validated (job %s)", result.job_id)
            return None
