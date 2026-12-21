from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, timedelta
from typing import Any

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.errors import (
    LLMCompletionTruncatedError,
    LLMErrorCategory,
    LLMProviderFailure,
)
from planmytravel.ai.research.engine import assemble_research
from planmytravel.core.config import Settings
from planmytravel.db.base import Base, utcnow
from planmytravel.models.conversation import Conversation
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.research import ResearchJob, ResearchJobStatus, ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.worker.runner import ResearchWorker
from tests.unit.test_research_engine import make_draft, make_source


@pytest_asyncio.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "research_poll_interval": 0.01,
        "research_lease_seconds": 10,
        "research_job_timeout_seconds": 5,
        "research_backoff_base_seconds": 0,
        "research_backoff_jitter_seconds": 0,
        "llm_max_retries": 0,
    }
    values.update(overrides)
    return Settings(**values)


class StubExecutor:
    def __init__(
        self,
        error: Exception | None = None,
        *,
        delay: float = 0,
    ) -> None:
        self.error = error
        self.delay = delay
        self.calls: list[uuid.UUID] = []

    async def run(self, job_id: uuid.UUID, requirements: TripRequirements) -> Any:
        self.calls.append(job_id)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return assemble_research(
            make_draft(source_usage=[]),
            [make_source()],
            requirements,
        )

    async def aclose(self) -> None:
        return None


async def make_trip_and_job(
    factory: async_sessionmaker[AsyncSession],
    *,
    max_attempts: int = 2,
) -> tuple[uuid.UUID, uuid.UUID]:
    requirements = TripRequirements(destination="Japan", duration_days=5)
    async with factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.READY_FOR_RESEARCH,
            requirements=requirements.model_dump(mode="json"),
        )
        session.add(trip)
        await session.flush()
        session.add(Conversation(trip_id=trip.id))
        job = ResearchJob(
            trip_id=trip.id,
            status=ResearchJobStatus.PENDING,
            attempts=0,
            max_attempts=max_attempts,
            available_at=utcnow(),
        )
        session.add(job)
        await session.commit()
        return trip.id, job.id


def make_worker(
    factory: async_sessionmaker[AsyncSession],
    executor: StubExecutor,
    **settings_overrides: Any,
) -> ResearchWorker:
    return ResearchWorker(
        settings=make_settings(**settings_overrides),
        session_factory=factory,
        executor=executor,  # type: ignore[arg-type]
        worker_id="worker-test",
    )


def rate_limit_error(
    category: LLMErrorCategory = LLMErrorCategory.RATE_LIMIT_TPM,
    retry_after: float | None = 120,
) -> LLMProviderFailure:
    return LLMProviderFailure(
        "The AI provider is rate limited",
        provider="groq",
        model="openai/gpt-oss-120b",
        category=category,
        retry_after=retry_after,
    )


def _aware(value: Any) -> Any:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


async def test_worker_completes_job_and_persists_result(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_trip_and_job(session_factory)
    worker = make_worker(session_factory, StubExecutor())

    processed = await worker.run_once()

    assert processed is True
    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.COMPLETED
        assert job.attempts == 1
        assert job.locked_by is None

        result = await session.scalar(select(ResearchResult).where(ResearchResult.job_id == job_id))
        assert result is not None
        assert result.result["destination"] == "Japan"
        assert result.sources[0]["url"] == "https://example.com/s1"

        messages = list(await session.scalars(select(Message)))
        assert any(
            message.role == MessageRole.ASSISTANT and "is ready" in message.content
            for message in messages
        )


async def test_worker_schedules_retry_after_failure(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, job_id = await make_trip_and_job(session_factory, max_attempts=2)
    worker = make_worker(
        session_factory,
        StubExecutor(error=RuntimeError("temporary outage")),
        research_backoff_base_seconds=60,
    )

    await worker.run_once()

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.RETRY_SCHEDULED
        assert job.attempts == 1
        assert job.locked_by is None
        assert "temporary outage" in (job.last_error or "")
        result = await session.scalar(select(ResearchResult).where(ResearchResult.job_id == job_id))
        assert result is None


async def test_worker_rate_limit_refunds_attempt_and_uses_retry_after(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, job_id = await make_trip_and_job(session_factory, max_attempts=2)
    worker = make_worker(
        session_factory,
        StubExecutor(error=rate_limit_error()),
        research_backoff_base_seconds=5,
    )
    before = utcnow()

    await worker.run_once()

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.RATE_LIMITED
        assert job.attempts == 0
        assert _aware(job.available_at) - before >= timedelta(seconds=110)


async def test_worker_daily_quota_uses_quota_window(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, job_id = await make_trip_and_job(session_factory, max_attempts=1)
    worker = make_worker(
        session_factory,
        StubExecutor(error=rate_limit_error(LLMErrorCategory.RATE_LIMIT_TPD, retry_after=None)),
        research_daily_quota_max_wait_seconds=7_200,
    )
    before = utcnow()

    await worker.run_once()

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.RATE_LIMITED
        assert job.attempts == 0
        assert _aware(job.available_at) - before >= timedelta(seconds=7_000)


async def test_worker_caps_rate_limit_wait(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, job_id = await make_trip_and_job(session_factory, max_attempts=2)
    worker = make_worker(
        session_factory,
        StubExecutor(error=rate_limit_error(retry_after=7_200)),
        research_rate_limit_max_wait_seconds=600,
    )
    before = utcnow()

    await worker.run_once()

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert _aware(job.available_at) - before <= timedelta(seconds=620)


async def test_worker_fails_job_and_adds_notice_when_attempts_exhausted(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_trip_and_job(session_factory, max_attempts=1)
    worker = make_worker(
        session_factory,
        StubExecutor(error=RuntimeError("permanent outage")),
    )

    await worker.run_once()

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.FAILED
        assert job.last_error

        messages = list(await session.scalars(select(Message)))
        assert any("wasn't able to finish researching" in message.content for message in messages)


async def test_worker_does_not_write_result_after_losing_lease(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, job_id = await make_trip_and_job(session_factory)
    worker = make_worker(session_factory, StubExecutor())

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        job.status = ResearchJobStatus.PROCESSING
        job.attempts = 1
        job.locked_by = "another-worker"
        await session.commit()

    content = assemble_research(
        make_draft(),
        [make_source()],
        TripRequirements(destination="Japan"),
    )
    await worker._complete(job_id, content)

    async with session_factory() as session:
        result = await session.scalar(select(ResearchResult).where(ResearchResult.job_id == job_id))
        assert result is None
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.PROCESSING


async def test_worker_stops_gracefully_without_claiming(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await make_trip_and_job(session_factory)
    stop = asyncio.Event()
    stop.set()
    worker = make_worker(session_factory, StubExecutor())

    await worker.run(stop=stop)

    async with session_factory() as session:
        job = await session.scalar(select(ResearchJob))
        assert job is not None
        assert job.status == ResearchJobStatus.PENDING


async def test_worker_does_not_retry_completion_truncation_failure(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_trip_and_job(session_factory, max_attempts=3)
    worker = make_worker(
        session_factory,
        StubExecutor(
            error=LLMCompletionTruncatedError(
                "truncated output",
                provider="groq",
                model="openai/gpt-oss-120b",
                finish_reason="length",
                strategy="plain",
            )
        ),
    )

    await worker.run_once()

    async with session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.FAILED
        assert job.attempts == 1
