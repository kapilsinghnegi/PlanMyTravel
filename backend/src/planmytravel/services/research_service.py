from __future__ import annotations

import logging
import uuid

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.engine import apply_booking_selection
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import InvalidStateTransitionError, NotFoundError
from planmytravel.models.research import ResearchJob, ResearchJobStatus, ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import (
    ResearchJobRepository,
    ResearchResultRepository,
)
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingSelectionRequest,
    ResearchContent,
    ResearchJobResponse,
    ResearchLatestResponse,
    ResearchStage,
    ResearchStageStatus,
)
from planmytravel.services import requirements as req_service
from planmytravel.services.access import ensure_guest_session_active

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

    async def start(self, trip_id: uuid.UUID, guest_session_id: uuid.UUID) -> ResearchJobResponse:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        ensure_guest_session_active(trip, self.settings)
        self._ensure_eligible(trip)

        job = await self.jobs.get_active_for_trip(trip_id)
        if job is None:
            job = await self.jobs.create(
                trip_id=trip_id,
                max_attempts=self.settings.research_max_attempts,
            )
            try:
                await self.session.commit()
            except IntegrityError:
                # A concurrent request created the active job first.
                await self.session.rollback()
                job = await self.jobs.get_active_for_trip(trip_id)
                if job is None:
                    raise
            else:
                await self.session.refresh(job)
        else:
            await self.session.commit()
        return self._job_response(job)

    async def latest(
        self, trip_id: uuid.UUID, guest_session_id: uuid.UUID
    ) -> ResearchLatestResponse:
        trip = await self._owned_trip(trip_id, guest_session_id)
        job = await self.jobs.latest_for_trip(trip.id)
        if job is None:
            return ResearchLatestResponse()
        result = await self.results.get_for_job(job.id)
        return ResearchLatestResponse(
            job=self._job_response(job),
            result=self._content(result),
        )

    async def get(
        self, trip_id: uuid.UUID, guest_session_id: uuid.UUID, research_id: uuid.UUID
    ) -> ResearchLatestResponse:
        trip = await self._owned_trip(trip_id, guest_session_id)
        job = await self.jobs.get_for_trip(research_id, trip.id)
        if job is None:
            raise NotFoundError("Research not found")
        result = await self.results.get_for_job(job.id)
        return ResearchLatestResponse(
            job=self._job_response(job),
            result=self._content(result),
        )

    async def select_booking_option(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        selection: BookingSelectionRequest,
    ) -> ResearchLatestResponse:
        trip = await self._owned_trip(trip_id, guest_session_id)
        job = await self.jobs.latest_for_trip(trip.id)
        if job is None:
            raise NotFoundError("Research not found")
        record = await self.results.get_for_job(job.id)
        content = self._content(record)
        if record is None or content is None:
            raise NotFoundError("Research results not found")

        requirements = TripRequirements.model_validate(trip.requirements or {})
        updated_content = apply_booking_selection(
            content,
            requirements,
            hotel_id=selection.hotel_id,
            route_id=selection.route_id,
        )
        serialized = updated_content.model_dump(mode="json", exclude={"sources"})
        await self.results.update_result(record, result=serialized)
        await self.session.commit()
        return ResearchLatestResponse(
            job=self._job_response(job),
            result=updated_content,
        )

    async def _owned_trip(self, trip_id: uuid.UUID, guest_session_id: uuid.UUID) -> Trip:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id)
        if trip is None:
            raise NotFoundError("Trip not found")
        ensure_guest_session_active(trip, self.settings)
        return trip

    def _ensure_eligible(self, trip: Trip) -> None:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        if trip.status not in ELIGIBLE_TRIP_STATUSES:
            raise InvalidStateTransitionError("Confirm your trip details before starting research")
        if req_service.missing_required_fields(requirements):
            raise InvalidStateTransitionError("A few required trip details are still missing")
        if trip.status == TripStatus.CONFIRMED:
            trip.status = TripStatus.READY_FOR_RESEARCH
            if trip.confirmed_at is None:
                trip.confirmed_at = trip.updated_at

    def _job_response(self, job: ResearchJob) -> ResearchJobResponse:
        return ResearchJobResponse(
            id=job.id,
            trip_id=job.trip_id,
            status=job.status.value,
            stages=derive_stages(job),
            created_at=job.created_at,
            updated_at=job.updated_at,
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
