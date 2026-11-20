from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.db.base import utcnow
from planmytravel.models.research import (
    ACTIVE_RESEARCH_JOB_STATUSES,
    CLAIMABLE_RESEARCH_JOB_STATUSES,
    ResearchEvidence,
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
)


class ResearchJobRepository:
    """Durable research queue backed by row-level locking."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_skip_locked(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def create(self, *, trip_id: uuid.UUID, max_attempts: int) -> ResearchJob:
        now = utcnow()
        job = ResearchJob(
            trip_id=trip_id,
            status=ResearchJobStatus.PENDING,
            attempts=0,
            max_attempts=max_attempts,
            available_at=now,
        )
        self.session.add(job)
        await self.session.flush()
        return job

    async def get_active_for_trip(self, trip_id: uuid.UUID) -> ResearchJob | None:
        result = await self.session.execute(
            select(ResearchJob)
            .where(
                ResearchJob.trip_id == trip_id,
                ResearchJob.status.in_(ACTIVE_RESEARCH_JOB_STATUSES),
            )
            .order_by(ResearchJob.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def latest_for_trip(self, trip_id: uuid.UUID) -> ResearchJob | None:
        result = await self.session.execute(
            select(ResearchJob)
            .where(ResearchJob.trip_id == trip_id)
            .order_by(ResearchJob.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_for_trip(self, job_id: uuid.UUID, trip_id: uuid.UUID) -> ResearchJob | None:
        result = await self.session.execute(
            select(ResearchJob).where(
                ResearchJob.id == job_id,
                ResearchJob.trip_id == trip_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_for_update(self, job_id: uuid.UUID) -> ResearchJob | None:
        statement = select(ResearchJob).where(ResearchJob.id == job_id)
        if self._supports_skip_locked():
            statement = statement.with_for_update()
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def claim_next(self, *, worker_id: str, lease_seconds: int) -> ResearchJob | None:
        """Atomically claim one available or lease-expired job."""
        now = utcnow()
        candidate_statement = (
            select(ResearchJob.id)
            .where(
                ResearchJob.attempts < ResearchJob.max_attempts,
                or_(
                    and_(
                        ResearchJob.status.in_(CLAIMABLE_RESEARCH_JOB_STATUSES),
                        ResearchJob.available_at <= now,
                    ),
                    and_(
                        ResearchJob.status == ResearchJobStatus.PROCESSING,
                        ResearchJob.lease_expires_at.is_not(None),
                        ResearchJob.lease_expires_at < now,
                    ),
                ),
            )
            .order_by(ResearchJob.available_at, ResearchJob.created_at)
            .limit(1)
        )
        if self._supports_skip_locked():
            candidate_statement = candidate_statement.with_for_update(skip_locked=True)

        candidate_id = (await self.session.execute(candidate_statement)).scalar_one_or_none()
        if candidate_id is None:
            return None

        statement = (
            update(ResearchJob)
            .where(
                ResearchJob.id == candidate_id,
                ResearchJob.attempts < ResearchJob.max_attempts,
            )
            .values(
                status=ResearchJobStatus.PROCESSING,
                attempts=ResearchJob.attempts + 1,
                locked_at=now,
                locked_by=worker_id,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                last_error=None,
                updated_at=now,
            )
        )
        result = await self.session.execute(statement)
        if result.rowcount != 1:  # type: ignore[attr-defined]
            return None

        claimed = await self.session.get(ResearchJob, candidate_id, populate_existing=True)
        return claimed

    async def reap_exhausted(self, *, max_error_length: int = 2000) -> int:
        """Fail jobs that have no attempts left and can never run again."""
        now = utcnow()
        message = "Research worker stopped before completion"
        result = await self.session.execute(
            update(ResearchJob)
            .where(
                ResearchJob.status.in_(ACTIVE_RESEARCH_JOB_STATUSES),
                ResearchJob.attempts >= ResearchJob.max_attempts,
                or_(
                    ResearchJob.status != ResearchJobStatus.PROCESSING,
                    ResearchJob.lease_expires_at.is_(None),
                    ResearchJob.lease_expires_at < now,
                ),
            )
            .values(
                status=ResearchJobStatus.FAILED,
                locked_at=None,
                locked_by=None,
                lease_expires_at=None,
                last_error=message[:max_error_length],
                updated_at=now,
            )
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def renew_lease(self, *, job_id: uuid.UUID, worker_id: str, lease_seconds: int) -> bool:
        now = utcnow()
        result = await self.session.execute(
            update(ResearchJob)
            .where(
                ResearchJob.id == job_id,
                ResearchJob.status == ResearchJobStatus.PROCESSING,
                ResearchJob.locked_by == worker_id,
            )
            .values(
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def release(
        self, *, job_id: uuid.UUID, worker_id: str, refund_attempt: bool = False
    ) -> bool:
        """Return a claimed job to the queue without consuming an extra attempt."""
        now = utcnow()
        values: dict[str, object] = {
            "status": ResearchJobStatus.PENDING,
            "available_at": now,
            "locked_at": None,
            "locked_by": None,
            "lease_expires_at": None,
            "updated_at": now,
        }
        if refund_attempt:
            values["attempts"] = ResearchJob.attempts - 1
        result = await self.session.execute(
            update(ResearchJob)
            .where(
                ResearchJob.id == job_id,
                ResearchJob.status == ResearchJobStatus.PROCESSING,
                ResearchJob.locked_by == worker_id,
            )
            .values(**values)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def schedule_retry(
        self,
        *,
        job: ResearchJob,
        error: str,
        backoff_seconds: float,
        status: ResearchJobStatus = ResearchJobStatus.RETRY_SCHEDULED,
        refund_attempt: bool = False,
        max_error_length: int = 2000,
    ) -> None:
        if status not in {
            ResearchJobStatus.RETRY_SCHEDULED,
            ResearchJobStatus.RATE_LIMITED,
        }:
            raise ValueError("Retry status must be retry_scheduled or rate_limited")
        now = utcnow()
        job.status = status
        job.available_at = now + timedelta(seconds=max(backoff_seconds, 0))
        if refund_attempt and job.attempts > 0:
            job.attempts -= 1
        job.locked_at = None
        job.locked_by = None
        job.lease_expires_at = None
        job.last_error = error[:max_error_length]
        job.updated_at = now
        await self.session.flush()

    async def mark_completed(self, *, job: ResearchJob) -> None:
        now = utcnow()
        job.status = ResearchJobStatus.COMPLETED
        job.locked_at = None
        job.locked_by = None
        job.lease_expires_at = None
        job.last_error = None
        job.updated_at = now
        await self.session.flush()

    async def mark_failed(
        self, *, job: ResearchJob, error: str, max_error_length: int = 2000
    ) -> None:
        now = utcnow()
        job.status = ResearchJobStatus.FAILED
        job.locked_at = None
        job.locked_by = None
        job.lease_expires_at = None
        job.last_error = error[:max_error_length]
        job.updated_at = now
        await self.session.flush()


class ResearchEvidenceRepository:
    """Persists retrieved search evidence so retries never repeat successful work."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_job(self, job_id: uuid.UUID) -> list[ResearchEvidence]:
        result = await self.session.execute(
            select(ResearchEvidence)
            .where(ResearchEvidence.job_id == job_id)
            .order_by(ResearchEvidence.retrieved_at, ResearchEvidence.id)
        )
        return list(result.scalars().all())

    async def queries_for_job(self, job_id: uuid.UUID) -> set[str]:
        result = await self.session.execute(
            select(ResearchEvidence.query).where(ResearchEvidence.job_id == job_id)
        )
        return set(result.scalars().all())

    async def add_many(
        self,
        *,
        job_id: uuid.UUID,
        provider: str,
        items: list[dict],
    ) -> int:
        if not items:
            return 0
        existing = set(
            (
                await self.session.execute(
                    select(ResearchEvidence.url).where(ResearchEvidence.job_id == job_id)
                )
            )
            .scalars()
            .all()
        )
        added = 0
        for item in items:
            url = item["url"]
            if url in existing:
                continue
            existing.add(url)
            self.session.add(
                ResearchEvidence(
                    job_id=job_id,
                    provider=provider,
                    query=item["query"],
                    section=item["section"],
                    title=item["title"],
                    url=url,
                    domain=item["domain"],
                    source_type=item.get("source_type", "other"),
                    confidence=item.get("confidence"),
                    verification=item.get("verification", "unverified"),
                    content=item.get("content"),
                    score=item.get("score"),
                    retrieved_at=item["retrieved_at"],
                )
            )
            added += 1
        if added:
            await self.session.flush()
        return added


class ResearchResultRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_job(self, job_id: uuid.UUID) -> ResearchResult | None:
        result = await self.session.execute(
            select(ResearchResult).where(ResearchResult.job_id == job_id)
        )
        return result.scalar_one_or_none()

    async def get_latest_for_trip(self, trip_id: uuid.UUID) -> ResearchResult | None:
        result = await self.session.execute(
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id)
            .order_by(ResearchResult.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def add(
        self,
        *,
        job_id: uuid.UUID,
        trip_id: uuid.UUID,
        result: dict,
        sources: list[dict],
        schema_version: str,
    ) -> ResearchResult:
        record = ResearchResult(
            job_id=job_id,
            trip_id=trip_id,
            result=result,
            sources=sources,
            schema_version=schema_version,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def update_result(self, record: ResearchResult, *, result: dict) -> ResearchResult:
        record.result = result
        record.updated_at = utcnow()
        await self.session.flush()
        return record


def as_aware(value: datetime | None) -> datetime | None:
    """Normalise SQLite's naive datetimes for comparisons in application code."""
    if value is None or value.tzinfo is not None:
        return value
    from datetime import UTC

    return value.replace(tzinfo=UTC)
