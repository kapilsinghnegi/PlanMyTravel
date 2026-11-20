from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebResult,
    WebSearchResponse,
)
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError, ResearchUnavailableError
from planmytravel.db.base import Base, utcnow
from planmytravel.models.research import ResearchEvidence, ResearchJob
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.usage import AIUsageLog
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import SynthesisStatus
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.services.usage import UsageRecorder
from tests.unit.test_research_engine import make_draft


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
        "groq_api_key": SecretStr("test-key"),
        "llm_max_retries": 0,
        "tavily_max_results": 3,
        "research_evidence_max_chars": 8_000,
        "research_synthesis_max_completion_tokens": 2_000,
    }
    values.update(overrides)
    return Settings(**values)


class FakeWeb:
    name = "tavily"

    def __init__(
        self,
        *,
        fail_marker: str | None = None,
        empty: bool = False,
        delay: float = 0.0,
    ) -> None:
        self.fail_marker = fail_marker
        self.empty = empty
        self.delay = delay
        self.queries: list[str] = []
        self.active = 0
        self.max_active = 0

    async def search(
        self,
        *,
        query: str,
        max_results: int | None = None,
        search_depth: str | None = None,
    ) -> WebSearchResponse:
        self.queries.append(query)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail_marker and self.fail_marker in query:
                raise WebResearchFailure(
                    "search failed",
                    provider=self.name,
                    category=WebErrorCategory.RATE_LIMIT,
                    retry_after=30,
                )
            if self.empty:
                return WebSearchResponse(query=query, provider=self.name, results=[])
            digest = hashlib.sha1(query.encode()).hexdigest()[:12]
            return WebSearchResponse(
                query=query,
                provider=self.name,
                results=[
                    WebResult(
                        title=f"Guide for {query[:40]}",
                        url=f"https://example.com/{digest}",
                        content=f"Evidence about {query}",
                        score=0.8,
                    )
                ],
                retrieved_at=utcnow(),
            )
        finally:
            self.active -= 1

    async def health_check(self) -> bool:
        return True

    def validate_configuration(self) -> list[str]:
        return []

    async def aclose(self) -> None:
        return None


class FakeLLM:
    name = "fake"
    model = "fake-model"

    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return LLMCompletion(
            data=outcome,
            provider=self.name,
            model=self.model,
            usage=TokenUsage(input_tokens=100, output_tokens=200, total_tokens=300),
            estimated_cost=0.001,
        )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


async def make_job(factory: async_sessionmaker[AsyncSession]) -> tuple[uuid.UUID, uuid.UUID]:
    requirements = TripRequirements(destination="Japan", duration_days=5)
    async with factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.READY_FOR_RESEARCH,
            requirements=requirements.model_dump(mode="json"),
        )
        session.add(trip)
        await session.flush()
        job = ResearchJob(trip_id=trip.id, attempts=1, max_attempts=3)
        session.add(job)
        await session.commit()
        return trip.id, job.id


def make_executor(
    factory: async_sessionmaker[AsyncSession],
    web: FakeWeb,
    llm: FakeLLM,
    *,
    usage: UsageRecorder | None = None,
    settings: Settings | None = None,
) -> ResearchExecutor:
    return ResearchExecutor(
        settings=settings or make_settings(),
        session_factory=factory,
        web=web,  # type: ignore[arg-type]
        llm=llm,  # type: ignore[arg-type]
        usage=usage,
    )


async def evidence_count(factory: async_sessionmaker[AsyncSession]) -> int:
    async with factory() as session:
        rows = list(await session.scalars(select(ResearchEvidence)))
        return len(rows)


async def test_executor_persists_evidence_then_reuses_it_after_synthesis_failure(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan", duration_days=5)
    web = FakeWeb()
    llm = FakeLLM(
        [
            LLMProviderFailure(
                "tokens per day exhausted",
                provider="groq",
                model="openai/gpt-oss-120b",
                category=LLMErrorCategory.RATE_LIMIT_TPD,
                retry_after=3_600,
            ),
            make_draft().model_dump(mode="json"),
        ]
    )
    executor = make_executor(session_factory, web, llm, usage=UsageRecorder(session_factory))

    with pytest.raises(LLMProviderFailure):
        await executor.run(job_id, requirements)

    stored = await evidence_count(session_factory)
    assert stored > 0
    first_query_count = len(web.queries)

    content = await executor.run(job_id, requirements)

    assert content.destination == "Japan"
    assert len(web.queries) == first_query_count
    assert await evidence_count(session_factory) == stored
    assert llm.calls == 2

    async with session_factory() as session:
        logs = list(await session.scalars(select(AIUsageLog).order_by(AIUsageLog.created_at)))
    assert [log.status for log in logs] == ["failed", "success"]
    assert logs[0].error_category == LLMErrorCategory.RATE_LIMIT_TPD.value
    assert logs[1].total_tokens == 300


async def test_executor_continues_when_one_query_fails(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan", duration_days=5)
    web = FakeWeb(fail_marker="attractions")
    llm = FakeLLM([make_draft().model_dump(mode="json")])
    executor = make_executor(session_factory, web, llm)

    content = await executor.run(job_id, requirements)

    assert content.destination == "Japan"
    assert len(web.queries) == 11
    assert await evidence_count(session_factory) == 10


async def test_executor_raises_when_no_web_results_are_available(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan")
    executor = make_executor(
        session_factory,
        FakeWeb(empty=True),
        FakeLLM([make_draft().model_dump(mode="json")]),
    )

    with pytest.raises(ResearchUnavailableError):
        await executor.run(job_id, requirements)


async def test_executor_surfaces_web_failure_when_every_query_fails(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan")
    executor = make_executor(
        session_factory,
        FakeWeb(fail_marker="Japan"),
        FakeLLM([]),
    )

    with pytest.raises(WebResearchFailure):
        await executor.run(job_id, requirements)


async def test_executor_rejects_invalid_synthesis_output(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan")
    executor = make_executor(
        session_factory,
        FakeWeb(),
        FakeLLM([{"destination": "Japan"}]),
    )

    with pytest.raises(AIResponseValidationError):
        await executor.run(job_id, requirements)


async def test_executor_returns_source_only_research_when_llm_is_unavailable(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan")
    llm = FakeLLM(
        [
            LLMProviderFailure(
                "no provider configured",
                provider="none",
                model="none",
                category=LLMErrorCategory.CONFIGURATION,
            )
        ]
    )
    executor = make_executor(session_factory, FakeWeb(), llm)

    content = await executor.run(job_id, requirements)

    assert content.synthesis_status == SynthesisStatus.INCOMPLETE
    assert content.sources
    assert content.attractions == []
    assert content.budget.total_estimate is None
    assert content.research_notes
    assert llm.calls == 1


async def test_executor_persists_evidence_classification(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan")
    executor = make_executor(
        session_factory,
        FakeWeb(),
        FakeLLM([make_draft().model_dump(mode="json")]),
    )

    await executor.run(job_id, requirements)

    async with session_factory() as session:
        rows = list(await session.scalars(select(ResearchEvidence)))

    assert rows
    assert all(row.source_type for row in rows)
    assert all(row.verification in {"verified", "estimated", "unverified"} for row in rows)
    assert all(row.confidence is not None for row in rows)


async def test_executor_limits_search_concurrency(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_job(session_factory)
    requirements = TripRequirements(destination="Japan")
    web = FakeWeb(delay=0.01)
    executor = make_executor(
        session_factory,
        web,
        FakeLLM([make_draft().model_dump(mode="json")]),
        settings=make_settings(research_max_concurrency=2),
    )

    await executor.run(job_id, requirements)

    assert len(web.queries) == 11
    assert len(set(web.queries)) == len(web.queries)
    assert web.max_active == 2
