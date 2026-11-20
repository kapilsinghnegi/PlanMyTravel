from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    ItineraryActivityNotFoundError,
    ItineraryDayNotFoundError,
    ItineraryNotFoundError,
    TripNotFoundError,
)
from planmytravel.models.itinerary import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryGenerationJob,
)
from planmytravel.models.trip import Trip
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityUpdateRequest,
    AttractionCandidateResponse,
    ItineraryActivityResponse,
    ItineraryCreateRequest,
    ItineraryDayDetailResponse,
    ItineraryDayResponse,
    ItineraryJobResponse,
    ItineraryResponse,
    ItineraryUpdateRequest,
    ItineraryVersionSummaryResponse,
)
from planmytravel.services.access import ensure_guest_session_active


class ItineraryService:
    """Business logic and ownership enforcement for trip itineraries."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.trip_repo = TripRepository(session)
        self.itinerary_repo = ItineraryRepository(session)
        self.job_repo = ItineraryJobRepository(session)

    async def _ensure_trip_access(self, trip_id: uuid.UUID, guest_session_id: uuid.UUID) -> Trip:
        trip = await self.trip_repo.get_for_guest(trip_id, guest_session_id)
        if trip is None:
            raise TripNotFoundError(f"Trip {trip_id} not found")
        ensure_guest_session_active(trip, self.settings)
        return trip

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
            days_count=len(itinerary.days),
            activities_count=total_activities,
            total_cost=itinerary.total_cost,
            currency=itinerary.currency,
            created_at=itinerary.created_at,
            updated_at=itinerary.updated_at,
        )

    async def create_itinerary(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        payload: ItineraryCreateRequest,
    ) -> ItineraryResponse:
        """Create a new itinerary version for a trip."""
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
            generation_metadata=payload.generation_metadata,
            days_data=days_data,
        )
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
        """List all itinerary versions for a trip."""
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
        """Update metadata on an existing itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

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
        return self._itinerary_to_response(updated)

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

    async def add_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        payload: ActivityCreateRequest,
    ) -> ItineraryActivityResponse:
        """Add an activity to an itinerary day."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        day = await self.itinerary_repo.get_day_by_number(itinerary_id, day_number)
        if day is None:
            raise ItineraryDayNotFoundError(
                f"Day {day_number} not found for itinerary {itinerary_id}"
            )

        activity = await self.itinerary_repo.add_activity(
            day_id=day.id,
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
            metadata=payload.metadata,
        )
        return self._activity_to_response(activity)

    async def update_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
        payload: ActivityUpdateRequest,
    ) -> ItineraryActivityResponse:
        """Edit an activity within an itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        activity = await self.itinerary_repo.get_activity_by_id(activity_id)
        if activity is None or activity.day.itinerary_id != itinerary_id:
            raise ItineraryActivityNotFoundError(f"Activity {activity_id} not found")

        updated = await self.itinerary_repo.update_activity(
            activity,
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
            metadata=payload.metadata,
        )
        return self._activity_to_response(updated)

    async def delete_activity(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        activity_id: uuid.UUID,
    ) -> None:
        """Remove an activity from an itinerary."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        activity = await self.itinerary_repo.get_activity_by_id(activity_id)
        if activity is None or activity.day.itinerary_id != itinerary_id:
            raise ItineraryActivityNotFoundError(f"Activity {activity_id} not found")

        await self.itinerary_repo.delete_activity(activity)

    async def reorder_activities(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        day_number: int,
        activity_ids: list[uuid.UUID],
    ) -> list[ItineraryActivityResponse]:
        """Reorder activities within an itinerary day."""
        await self._ensure_trip_access(trip_id, guest_session_id)
        itinerary = await self.itinerary_repo.get_by_id(itinerary_id, trip_id=trip_id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")

        day = await self.itinerary_repo.get_day_by_number(itinerary_id, day_number)
        if day is None:
            raise ItineraryDayNotFoundError(
                f"Day {day_number} not found for itinerary {itinerary_id}"
            )

        existing_ids = {act.id for act in day.activities}
        if set(activity_ids) != existing_ids:
            from planmytravel.core.exceptions import AppError

            raise AppError(
                "Provided activity IDs do not match the activities in this day",
                code="invalid_activity_ids",
            )

        updated_activities = await self.itinerary_repo.reorder_activities(day.id, activity_ids)
        return [self._activity_to_response(act) for act in updated_activities]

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
            from planmytravel.core.exceptions import AppError

            raise AppError(
                "Generation job not found or not in awaiting review state",
                code="job_not_awaiting_review",
            )
        await self.session.commit()
        await self.session.refresh(job)
        return self._job_to_response(job)
