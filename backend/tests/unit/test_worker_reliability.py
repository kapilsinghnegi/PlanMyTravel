"""Focused regression tests for Task P0.3 — ItineraryWorker & job lease safety (F-11)."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import InvalidStateTransitionError
from planmytravel.db.base import Base, utcnow
from planmytravel.models.itinerary import ItineraryGenerationJob, ItineraryJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.worker.runner import ItineraryWorker


@pytest_asyncio.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "research_job_timeout_seconds": 300.0,
        "research_lease_seconds": 60,
    }
    values.update(overrides)
    return Settings(**values)


async def _seed_trip(factory: async_sessionmaker[AsyncSession]) -> uuid.UUID:
    async with factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.CONFIRMED,
            requirements={"destination": "Jaipur", "duration_days": 3},
        )
        session.add(trip)
        await session.commit()
        return trip.id


class _FakeExecutor:
    def __init__(self, behavior: Any) -> None:
        self._behavior = behavior
        self.calls: list[tuple[uuid.UUID, str]] = []

    async def execute_job(self, job_id: uuid.UUID, worker_id: str) -> None:
        self.calls.append((job_id, worker_id))
        if callable(self._behavior):
            await self._behavior(job_id, worker_id)
        else:
            raise self._behavior


@pytest.mark.asyncio
async def test_mark_failed_enforces_worker_id_ownership_guard(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id = await _seed_trip(session_factory)
    async with session_factory() as session:
        repo = ItineraryJobRepository(session)
        job = await repo.create(trip_id=trip_id)
        await session.commit()

        claimed = await repo.claim_next(worker_id="worker-b", lease_seconds=120)
        assert claimed is not None
        assert claimed.locked_by == "worker-b"
        await session.commit()

        # Stale worker-a must not overwrite worker-b's active job.
        stale_updated = await repo.mark_failed(
            job_id=job.id,
            error="stale worker error",
            worker_id="worker-a",
            retryable=False,
        )
        await session.commit()
        assert stale_updated is False

        reloaded = await repo.get_by_id(job.id)
        assert reloaded is not None
        assert reloaded.locked_by == "worker-b"
        assert reloaded.status == ItineraryJobStatus.QUEUED
        assert reloaded.last_error is None

        # Current lease owner worker-b can mark failed.
        owner_updated = await repo.mark_failed(
            job_id=job.id,
            error="owner error",
            worker_id="worker-b",
            retryable=True,
            delay_seconds=15,
        )
        await session.commit()
        assert owner_updated is True

        reloaded_after = await repo.get_by_id(job.id)
        assert reloaded_after is not None
        assert reloaded_after.locked_by is None
        assert reloaded_after.last_error == "owner error"


@pytest.mark.asyncio
async def test_retryable_failure_preserves_scheduling_phase(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id = await _seed_trip(session_factory)
    async with session_factory() as session:
        repo = ItineraryJobRepository(session)
        job = await repo.create(trip_id=trip_id)
        await session.commit()

        claimed = await repo.claim_next(worker_id="worker-1", lease_seconds=60)
        assert claimed is not None
        await repo.pause_for_review(
            job_id=job.id,
            worker_id="worker-1",
            shortlist=[{"id": "a1", "name": "Amber Fort", "selection_state": "recommended"}],
        )
        await session.commit()

        resumed = await repo.submit_review(
            job_id=job.id,
            trip_id=trip_id,
            user_selections={"a1": "must_visit"},
        )
        assert resumed is not None
        assert resumed.status == ItineraryJobStatus.SCHEDULING
        await session.commit()

        reclaimed = await repo.claim_next(worker_id="worker-2", lease_seconds=60)
        assert reclaimed is not None
        assert reclaimed.status == ItineraryJobStatus.SCHEDULING
        await session.commit()

    worker = ItineraryWorker(
        settings=_settings(research_job_timeout_seconds=10.0),
        session_factory=session_factory,
        executor=_FakeExecutor(RuntimeError("transient schedule failure")),  # type: ignore[arg-type]
        worker_id="worker-2",
    )
    await worker._process(reclaimed)

    async with session_factory() as session:
        repo = ItineraryJobRepository(session)
        after = await repo.get_by_id(reclaimed.id)
        assert after is not None
        assert after.status == ItineraryJobStatus.SCHEDULING
        assert after.user_selections == {"a1": "must_visit"}
        assert after.locked_by is None
        assert after.last_error == "transient schedule failure"
        assert after.available_at is not None
        available_at = (
            after.available_at.replace(tzinfo=dt.UTC)
            if after.available_at.tzinfo is None
            else after.available_at
        )
        assert available_at >= utcnow() - dt.timedelta(seconds=5)


@pytest.mark.asyncio
async def test_execution_timeout_triggers_retryable_mark_failed(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id = await _seed_trip(session_factory)
    async with session_factory() as session:
        repo = ItineraryJobRepository(session)
        await repo.create(trip_id=trip_id)
        await session.commit()
        claimed = await repo.claim_next(worker_id="worker-timeout", lease_seconds=60)
        assert claimed is not None
        await session.commit()

    async def _hang(_job_id: uuid.UUID, _worker_id: str) -> None:
        await asyncio.sleep(5)

    worker = ItineraryWorker(
        settings=_settings(research_job_timeout_seconds=0.05),
        session_factory=session_factory,
        executor=_FakeExecutor(_hang),  # type: ignore[arg-type]
        worker_id="worker-timeout",
    )
    await worker._process(claimed)

    async with session_factory() as session:
        reloaded = await session.get(ItineraryGenerationJob, claimed.id)
        assert reloaded is not None
        assert reloaded.locked_by is None
        assert reloaded.status == ItineraryJobStatus.QUEUED
        assert reloaded.last_error is not None
        assert "timed out" in reloaded.last_error.lower()


@pytest.mark.asyncio
async def test_permanent_app_error_is_not_retried(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id = await _seed_trip(session_factory)
    async with session_factory() as session:
        repo = ItineraryJobRepository(session)
        await repo.create(trip_id=trip_id)
        await session.commit()
        claimed = await repo.claim_next(worker_id="worker-perm", lease_seconds=60)
        assert claimed is not None
        assert claimed.attempts < claimed.max_attempts
        await session.commit()

    worker = ItineraryWorker(
        settings=_settings(research_job_timeout_seconds=10.0),
        session_factory=session_factory,
        executor=_FakeExecutor(InvalidStateTransitionError("cannot transition")),  # type: ignore[arg-type]
        worker_id="worker-perm",
    )
    await worker._process(claimed)

    async with session_factory() as session:
        reloaded = await session.get(ItineraryGenerationJob, claimed.id)
        assert reloaded is not None
        assert reloaded.status == ItineraryJobStatus.FAILED
        assert reloaded.locked_by is None
        assert reloaded.last_error == "cannot transition"
