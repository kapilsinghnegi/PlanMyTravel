"""Repository for managing durable itinerary generation jobs."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.db.base import utcnow
from planmytravel.models.itinerary import (
    ACTIVE_ITINERARY_JOB_STATUSES,
    CLAIMABLE_ITINERARY_JOB_STATUSES,
    ItineraryGenerationJob,
    ItineraryJobStatus,
)


class ItineraryJobRepository:
    """Durable queue and lifecycle repository for itinerary generation jobs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_skip_locked(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def create(
        self,
        *,
        trip_id: uuid.UUID,
        max_attempts: int = 3,
    ) -> ItineraryGenerationJob:
        """Create a new queued itinerary generation job."""
        now = utcnow()
        job = ItineraryGenerationJob(
            trip_id=trip_id,
            status=ItineraryJobStatus.QUEUED,
            attempts=0,
            max_attempts=max_attempts,
            available_at=now,
            shortlist=[],
            user_selections={},
        )
        self.session.add(job)
        await self.session.flush()
        return job

    async def get_by_id(self, job_id: uuid.UUID) -> ItineraryGenerationJob | None:
        result = await self.session.execute(
            select(ItineraryGenerationJob).where(ItineraryGenerationJob.id == job_id)
        )
        return result.scalar_one_or_none()

    async def get_active_for_trip(self, trip_id: uuid.UUID) -> ItineraryGenerationJob | None:
        result = await self.session.execute(
            select(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.trip_id == trip_id,
                ItineraryGenerationJob.status.in_(ACTIVE_ITINERARY_JOB_STATUSES),
            )
            .order_by(ItineraryGenerationJob.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_latest_for_trip(self, trip_id: uuid.UUID) -> ItineraryGenerationJob | None:
        result = await self.session.execute(
            select(ItineraryGenerationJob)
            .where(ItineraryGenerationJob.trip_id == trip_id)
            .order_by(ItineraryGenerationJob.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_for_update(self, job_id: uuid.UUID) -> ItineraryGenerationJob | None:
        stmt = select(ItineraryGenerationJob).where(ItineraryGenerationJob.id == job_id)
        if self._supports_skip_locked():
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def claim_next(
        self,
        *,
        worker_id: str,
        lease_seconds: int = 120,
    ) -> ItineraryGenerationJob | None:
        """Atomically claim one available or lease-expired itinerary job."""
        now = utcnow()
        candidate_stmt = (
            select(ItineraryGenerationJob.id)
            .where(
                ItineraryGenerationJob.attempts < ItineraryGenerationJob.max_attempts,
                or_(
                    and_(
                        ItineraryGenerationJob.status.in_(CLAIMABLE_ITINERARY_JOB_STATUSES),
                        ItineraryGenerationJob.available_at <= now,
                        ItineraryGenerationJob.lease_expires_at.is_(None),
                    ),
                    and_(
                        ItineraryGenerationJob.status.in_(CLAIMABLE_ITINERARY_JOB_STATUSES),
                        ItineraryGenerationJob.lease_expires_at.is_not(None),
                        ItineraryGenerationJob.lease_expires_at < now,
                    ),
                ),
            )
            .order_by(ItineraryGenerationJob.available_at, ItineraryGenerationJob.created_at)
            .limit(1)
        )
        if self._supports_skip_locked():
            candidate_stmt = candidate_stmt.with_for_update(skip_locked=True)

        candidate_id = (await self.session.execute(candidate_stmt)).scalar_one_or_none()
        if candidate_id is None:
            return None

        lease_expires = now + dt.timedelta(seconds=lease_seconds)
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.id == candidate_id,
                ItineraryGenerationJob.attempts < ItineraryGenerationJob.max_attempts,
            )
            .values(
                locked_by=worker_id,
                locked_at=now,
                lease_expires_at=lease_expires,
                attempts=ItineraryGenerationJob.attempts + 1,
            )
            .returning(ItineraryGenerationJob)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def renew_lease(
        self,
        *,
        job_id: uuid.UUID,
        worker_id: str,
        lease_seconds: int = 120,
    ) -> bool:
        now = utcnow()
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.id == job_id,
                ItineraryGenerationJob.locked_by == worker_id,
                ItineraryGenerationJob.lease_expires_at > now,
            )
            .values(lease_expires_at=now + dt.timedelta(seconds=lease_seconds))
        )
        res = await self.session.execute(stmt)
        return bool(res.rowcount and res.rowcount > 0)

    async def release_lease(self, *, job_id: uuid.UUID, worker_id: str) -> bool:
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.id == job_id,
                ItineraryGenerationJob.locked_by == worker_id,
            )
            .values(
                locked_by=None,
                locked_at=None,
                lease_expires_at=None,
            )
        )
        res = await self.session.execute(stmt)
        return bool(res.rowcount and res.rowcount > 0)

    async def pause_for_review(
        self,
        *,
        job_id: uuid.UUID,
        worker_id: str,
        shortlist: list[dict[str, Any]],
    ) -> bool:
        """Pause job for user attraction review: saves shortlist and releases worker lease."""
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.id == job_id,
                ItineraryGenerationJob.locked_by == worker_id,
            )
            .values(
                status=ItineraryJobStatus.AWAITING_ATTRACTION_REVIEW,
                shortlist=shortlist,
                locked_by=None,
                locked_at=None,
                lease_expires_at=None,
            )
        )
        res = await self.session.execute(stmt)
        return bool(res.rowcount and res.rowcount > 0)

    async def submit_review(
        self,
        *,
        job_id: uuid.UUID,
        trip_id: uuid.UUID,
        user_selections: dict[str, str],
    ) -> ItineraryGenerationJob | None:
        """Submit attraction selections and resume scheduling."""
        now = utcnow()
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.id == job_id,
                ItineraryGenerationJob.trip_id == trip_id,
                ItineraryGenerationJob.status == ItineraryJobStatus.AWAITING_ATTRACTION_REVIEW,
            )
            .values(
                user_selections=user_selections,
                status=ItineraryJobStatus.SCHEDULING,
                available_at=now,
                locked_by=None,
                locked_at=None,
                lease_expires_at=None,
            )
            .returning(ItineraryGenerationJob)
        )
        res = await self.session.execute(stmt)
        return res.scalar_one_or_none()

    async def mark_completed(
        self,
        *,
        job_id: uuid.UUID,
        itinerary_id: uuid.UUID,
        worker_id: str,
    ) -> bool:
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.id == job_id,
                ItineraryGenerationJob.locked_by == worker_id,
            )
            .values(
                status=ItineraryJobStatus.COMPLETED,
                itinerary_id=itinerary_id,
                locked_by=None,
                locked_at=None,
                lease_expires_at=None,
            )
        )
        res = await self.session.execute(stmt)
        return bool(res.rowcount and res.rowcount > 0)

    async def mark_failed(
        self,
        *,
        job_id: uuid.UUID,
        error: str,
        worker_id: str | None = None,
        retryable: bool = False,
        delay_seconds: int = 30,
    ) -> bool:
        now = utcnow()
        conditions = [ItineraryGenerationJob.id == job_id]
        if worker_id is not None:
            conditions.append(ItineraryGenerationJob.locked_by == worker_id)
        if retryable:
            # Preserve current job status so SCHEDULING/VALIDATING retries do not
            # reset back to QUEUED and discard completed attraction review.
            stmt = (
                update(ItineraryGenerationJob)
                .where(*conditions)
                .values(
                    last_error=error[:2000],
                    available_at=now + dt.timedelta(seconds=delay_seconds),
                    locked_by=None,
                    locked_at=None,
                    lease_expires_at=None,
                )
            )
        else:
            stmt = (
                update(ItineraryGenerationJob)
                .where(*conditions)
                .values(
                    status=ItineraryJobStatus.FAILED,
                    last_error=error[:2000],
                    locked_by=None,
                    locked_at=None,
                    lease_expires_at=None,
                )
            )
        res = await self.session.execute(stmt)
        return bool(res.rowcount and res.rowcount > 0)

    async def reap_exhausted(self) -> int:
        now = utcnow()
        stmt = (
            update(ItineraryGenerationJob)
            .where(
                ItineraryGenerationJob.attempts >= ItineraryGenerationJob.max_attempts,
                ItineraryGenerationJob.status.in_(CLAIMABLE_ITINERARY_JOB_STATUSES),
                or_(
                    ItineraryGenerationJob.lease_expires_at.is_(None),
                    ItineraryGenerationJob.lease_expires_at < now,
                ),
            )
            .values(
                status=ItineraryJobStatus.FAILED,
                last_error="Maximum execution attempts exhausted",
                locked_by=None,
                locked_at=None,
                lease_expires_at=None,
            )
        )
        res = await self.session.execute(stmt)
        return int(res.rowcount or 0)
