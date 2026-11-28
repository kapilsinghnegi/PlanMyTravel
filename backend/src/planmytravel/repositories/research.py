from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.db.base import utcnow
from planmytravel.models.research import (
    ACTIVE_RESEARCH_JOB_STATUSES,
    CLAIMABLE_RESEARCH_JOB_STATUSES,
    ResearchEvidence,
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
    ResearchRunType,
)


class ResearchJobRepository:
    """Durable research queue backed by row-level locking."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_skip_locked(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def create(
        self,
        *,
        trip_id: uuid.UUID,
        max_attempts: int,
        owner_user_id: uuid.UUID | None = None,
        run_type: ResearchRunType | str = ResearchRunType.FULL,
        target_category: str | None = None,
        idempotency_key: str | None = None,
        previous_result_id: uuid.UUID | None = None,
        requirements_snapshot: dict[str, Any] | None = None,
    ) -> ResearchJob:
        now = utcnow()
        run_type_value = run_type.value if isinstance(run_type, ResearchRunType) else str(run_type)
        job = ResearchJob(
            trip_id=trip_id,
            owner_user_id=owner_user_id,
            status=ResearchJobStatus.PENDING,
            run_type=run_type_value,
            target_category=target_category,
            idempotency_key=idempotency_key,
            previous_result_id=previous_result_id,
            requirements_snapshot=dict(requirements_snapshot or {}),
            attempts=0,
            max_attempts=max_attempts,
            available_at=now,
        )
        self.session.add(job)
        await self.session.flush()
        return job

    async def get_active_for_trip(
        self,
        trip_id: uuid.UUID,
        *,
        run_type: ResearchRunType | str | None = None,
        target_category: str | None = None,
    ) -> ResearchJob | None:
        conditions = [
            ResearchJob.trip_id == trip_id,
            ResearchJob.status.in_(ACTIVE_RESEARCH_JOB_STATUSES),
        ]
        if run_type is not None:
            rt_val = run_type.value if isinstance(run_type, ResearchRunType) else str(run_type)
            conditions.append(ResearchJob.run_type == rt_val)
        if target_category is not None:
            conditions.append(ResearchJob.target_category == target_category)
        result = await self.session.execute(
            select(ResearchJob).where(*conditions).order_by(ResearchJob.created_at.desc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def list_active_for_trip(self, trip_id: uuid.UUID) -> list[ResearchJob]:
        result = await self.session.execute(
            select(ResearchJob)
            .where(
                ResearchJob.trip_id == trip_id,
                ResearchJob.status.in_(ACTIVE_RESEARCH_JOB_STATUSES),
            )
            .order_by(ResearchJob.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_idempotency_key(
        self, trip_id: uuid.UUID, idempotency_key: str
    ) -> ResearchJob | None:
        result = await self.session.execute(
            select(ResearchJob)
            .where(
                ResearchJob.trip_id == trip_id,
                ResearchJob.idempotency_key == idempotency_key,
            )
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
                started_at=func.coalesce(ResearchJob.started_at, now),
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
                safe_error=message[:max_error_length],
                completed_at=now,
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
        job.safe_error = None
        job.completed_at = now
        job.updated_at = now
        await self.session.flush()

    async def mark_failed(
        self,
        *,
        job: ResearchJob,
        error: str,
        safe_error: str | None = None,
        max_error_length: int = 2000,
    ) -> None:
        now = utcnow()
        job.status = ResearchJobStatus.FAILED
        job.locked_at = None
        job.locked_by = None
        job.lease_expires_at = None
        job.last_error = error[:max_error_length]
        job.safe_error = (safe_error or error)[:max_error_length]
        job.completed_at = now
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

    def _supports_for_update(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def get_by_id(self, result_id: uuid.UUID) -> ResearchResult | None:
        result = await self.session.execute(
            select(ResearchResult).where(ResearchResult.id == result_id)
        )
        return result.scalar_one_or_none()

    async def get_for_job(self, job_id: uuid.UUID) -> ResearchResult | None:
        result = await self.session.execute(
            select(ResearchResult).where(ResearchResult.job_id == job_id)
        )
        return result.scalar_one_or_none()

    async def get_active_for_trip(
        self, trip_id: uuid.UUID, *, for_update: bool = False
    ) -> ResearchResult | None:
        statement = (
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id, ResearchResult.is_active.is_(True))
            .order_by(ResearchResult.created_at.desc())
            .limit(1)
        )
        if for_update and self._supports_for_update():
            statement = statement.with_for_update()
        result = await self.session.execute(statement)
        active = result.scalar_one_or_none()
        if active is not None:
            return active
        fallback_stmt = (
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id)
            .order_by(ResearchResult.created_at.desc())
            .limit(1)
        )
        if for_update and self._supports_for_update():
            fallback_stmt = fallback_stmt.with_for_update()
        return (await self.session.execute(fallback_stmt)).scalar_one_or_none()

    async def get_latest_for_trip(self, trip_id: uuid.UUID) -> ResearchResult | None:
        result = await self.session.execute(
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id)
            .order_by(ResearchResult.is_active.desc(), ResearchResult.created_at.desc())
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
        is_active: bool = True,
        previous_result_id: uuid.UUID | None = None,
        requirements_snapshot: dict | None = None,
        completeness_status: str = "complete",
        expected_previous_id: uuid.UUID | None = None,
        min_job_created_at: datetime | None = None,
    ) -> ResearchResult:
        """Persist a research snapshot; optionally atomically swap it into active state.

        If ``min_job_created_at`` or ``expected_previous_id`` detects a newer already-active
        snapshot from another run, this record is persisted as inactive (historical) so
        older runs can never overwrite newer successful research.
        """
        current_active = await self.get_active_for_trip(trip_id, for_update=is_active)
        activate = is_active
        version_number = (current_active.version_number + 1) if current_active else 1

        if activate and current_active is not None:
            if (
                expected_previous_id is not None
                and current_active.id != expected_previous_id
                and min_job_created_at is not None
                and as_aware(current_active.created_at) is not None
                and as_aware(current_active.created_at) > as_aware(min_job_created_at)  # type: ignore[operator]
            ):
                activate = False
            elif min_job_created_at is not None and current_active.job_id != job_id:
                current_job = await self.session.get(ResearchJob, current_active.job_id)
                if (
                    current_job is not None
                    and as_aware(current_job.created_at) is not None
                    and as_aware(current_job.created_at) > as_aware(min_job_created_at)  # type: ignore[operator]
                ):
                    activate = False

        if activate and current_active is not None:
            await self.session.execute(
                update(ResearchResult)
                .where(
                    ResearchResult.trip_id == trip_id,
                    ResearchResult.is_active.is_(True),
                )
                .values(is_active=False, updated_at=utcnow())
            )

        record = ResearchResult(
            job_id=job_id,
            trip_id=trip_id,
            result=result,
            sources=sources,
            schema_version=schema_version,
            is_active=activate,
            previous_result_id=previous_result_id
            or (current_active.id if current_active is not None else None),
            requirements_snapshot=dict(requirements_snapshot or {}),
            completeness_status=completeness_status,
            version_number=version_number,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def update_result(
        self,
        record: ResearchResult,
        *,
        result: dict,
        sources: list[dict] | None = None,
        requirements_snapshot: dict | None = None,
        completeness_status: str | None = None,
    ) -> ResearchResult:
        record.result = result
        if sources is not None:
            record.sources = sources
        if requirements_snapshot is not None:
            record.requirements_snapshot = dict(requirements_snapshot)
        if completeness_status is not None:
            record.completeness_status = completeness_status
        record.updated_at = utcnow()
        await self.session.flush()
        return record


def as_aware(value: datetime | None) -> datetime | None:
    """Normalise SQLite's naive datetimes for comparisons in application code."""
    if value is None or value.tzinfo is not None:
        return value
    from datetime import UTC

    return value.replace(tzinfo=UTC)
