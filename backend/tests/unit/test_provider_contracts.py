"""Focused unit tests for Task 1.2 provider contracts and reliability foundation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.providers import (
    FreshnessState,
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
    ReliabilityState,
    TravelDataProvider,
    TravelProviderRegistry,
    WebSearchTravelProviderAdapter,
    evaluate_freshness,
    map_to_evidence_coverage,
    map_to_verification_status,
    merge_reliability,
    resolve_reliability,
)
from planmytravel.ai.research.web.tavily import TavilyProvider
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebSearchResponse,
)
from planmytravel.core.config import Settings
from planmytravel.db.base import Base
from planmytravel.models.research import ResearchJob, ResearchJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import ResearchEvidenceRepository
from planmytravel.schemas.evidence import EvidenceCoverageStatus, EvidenceSourceType
from planmytravel.schemas.research import VerificationStatus
from planmytravel.services.research_execution import ResearchExecutor


class _StubProvider:
    provider_id = "stub"
    supported_categories = frozenset({ProviderCategory.ATTRACTIONS, ProviderCategory.DESTINATION})

    def __init__(
        self,
        *,
        configured: bool = True,
        result: ProviderResult | None = None,
        error: Exception | None = None,
    ) -> None:
        self._configured = configured
        self._result = result
        self._error = error

    def is_configured(self) -> bool:
        return self._configured

    def validate_configuration(self) -> list[str]:
        return [] if self._configured else ["STUB_API_KEY is missing"]

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        if self._error is not None:
            raise self._error
        if self._result is not None:
            return self._result
        return ProviderResult(
            provider_id=self.provider_id,
            category=request.category,
            status="empty",
            reliability=ReliabilityState.UNAVAILABLE,
        )

    async def aclose(self) -> None:
        return None


class _FakeLLM:
    name = "fake"
    model = "fake-model"

    async def complete_json(self, **_: Any) -> LLMCompletion:
        return LLMCompletion(text="{}", data={}, usage=TokenUsage())

    async def aclose(self) -> None:
        return None


class _FakeWeb:
    name = "tavily"

    def __init__(
        self,
        response: WebSearchResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self._response = response
        self._error = error

    def validate_configuration(self) -> list[str]:
        return []

    async def search(self, **_: Any) -> WebSearchResponse:
        if self._error is not None:
            raise self._error
        assert self._response is not None
        return self._response

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


def _make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "tavily_api_key": SecretStr("tvly-test"),
        "tavily_max_retries": 0,
        "tavily_timeout": 5.0,
    }
    values.update(overrides)
    return Settings(**values)


def test_provider_contract_compliance() -> None:
    stub = _StubProvider()
    assert isinstance(stub, TravelDataProvider)

    web_adapter = WebSearchTravelProviderAdapter(_FakeWeb())
    assert isinstance(web_adapter, TravelDataProvider)


def test_valid_normalized_provider_result_and_missing_optional_metadata() -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    result = ProviderResult(
        provider_id="wikivoyage",
        category=ProviderCategory.ATTRACTIONS,
        status="ok",
        data={"destination": "Kyoto"},
        items=[
            ProviderItem(
                title="Fushimi Inari Taisha",
                summary="Famous hillside Shinto shrine.",
                data={"latitude": 34.9671, "longitude": 135.7727, "hours": "24/7"},
                source_url=None,
                source_title=None,
                source_type=EvidenceSourceType.ENCYCLOPEDIA,
                reliability=ReliabilityState.VERIFIED,
                freshness=FreshnessState.UNKNOWN,
                retrieved_at=now,
                expires_at=None,
            )
        ],
        source_url=None,
        source_title=None,
        retrieved_at=now,
        expires_at=None,
        freshness=FreshnessState.UNKNOWN,
        reliability=ReliabilityState.VERIFIED,
    )

    assert not result.is_empty
    assert result.expires_at is None
    assert result.to_evidence_source("s1") is None
    assert result.to_evidence_payloads(query="Kyoto attractions") == []


def test_reliability_and_freshness_rules() -> None:
    # LLM-derived or missing-source claims can never be upgraded to VERIFIED.
    assert (
        resolve_reliability(
            ReliabilityState.VERIFIED,
            has_source=True,
            is_llm_derived=True,
        )
        is ReliabilityState.ESTIMATED
    )
    assert (
        resolve_reliability(
            ReliabilityState.VERIFIED,
            has_source=False,
        )
        is ReliabilityState.UNAVAILABLE
    )
    assert (
        resolve_reliability(
            ReliabilityState.VERIFIED,
            has_source=True,
            is_estimate=True,
        )
        is ReliabilityState.ESTIMATED
    )
    assert (
        resolve_reliability(
            ReliabilityState.VERIFIED,
            has_source=True,
        )
        is ReliabilityState.VERIFIED
    )

    assert (
        merge_reliability(ReliabilityState.VERIFIED, ReliabilityState.ESTIMATED)
        is ReliabilityState.ESTIMATED
    )
    assert (
        merge_reliability(ReliabilityState.VERIFIED, ReliabilityState.VERIFIED)
        is ReliabilityState.VERIFIED
    )
    assert merge_reliability(ReliabilityState.UNAVAILABLE) is ReliabilityState.UNAVAILABLE

    assert map_to_evidence_coverage(ReliabilityState.VERIFIED) is EvidenceCoverageStatus.VERIFIED
    assert map_to_evidence_coverage(ReliabilityState.ESTIMATED) is EvidenceCoverageStatus.ESTIMATED
    assert (
        map_to_evidence_coverage(ReliabilityState.UNAVAILABLE) is EvidenceCoverageStatus.UNAVAILABLE
    )

    assert map_to_verification_status(ReliabilityState.VERIFIED) is VerificationStatus.VERIFIED
    assert map_to_verification_status(ReliabilityState.ESTIMATED) is VerificationStatus.ESTIMATED
    assert map_to_verification_status(ReliabilityState.UNAVAILABLE) is VerificationStatus.UNVERIFIED

    # Freshness is evaluated honestly without inventing expiry.
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    assert evaluate_freshness(None) is FreshnessState.UNKNOWN
    assert (
        evaluate_freshness(now - timedelta(days=2), max_age_days=7, now=now)
        is FreshnessState.CURRENT
    )
    assert (
        evaluate_freshness(now - timedelta(days=10), max_age_days=7, now=now)
        is FreshnessState.STALE
    )
    assert (
        evaluate_freshness(now, expires_at=now - timedelta(minutes=1), now=now)
        is FreshnessState.STALE
    )
    assert (
        evaluate_freshness(now, expires_at=None, max_age_days=None, now=now)
        is FreshnessState.UNKNOWN
    )


async def test_registry_distinguishes_not_configured_unsupported_timeout_and_empty() -> None:
    registry = TravelProviderRegistry()
    registry.register(_StubProvider(configured=False))
    req = ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto")

    not_configured = await registry.fetch("stub", req)
    assert not not_configured.ok
    assert not_configured.failure is not None
    assert not_configured.failure.category is ProviderErrorCategory.NOT_CONFIGURED

    # Unsupported category
    registry.register(_StubProvider(configured=True), replace=True)
    unsupported = await registry.fetch(
        "stub",
        ProviderRequest(category=ProviderCategory.FLIGHTS, destination="Kyoto"),
    )
    assert not unsupported.ok
    assert unsupported.failure is not None
    assert unsupported.failure.category is ProviderErrorCategory.UNSUPPORTED_CATEGORY

    # Timeout failure
    registry.register(_StubProvider(configured=True, error=TimeoutError("timed out")), replace=True)
    timed_out = await registry.fetch("stub", req)
    assert not timed_out.ok
    assert timed_out.failure is not None
    assert timed_out.failure.category is ProviderErrorCategory.TIMEOUT
    assert timed_out.failure.is_recoverable

    # Empty result vs failure
    registry.register(_StubProvider(configured=True, result=None), replace=True)
    empty_outcome = await registry.fetch("stub", req)
    assert empty_outcome.ok
    assert empty_outcome.failure is None
    assert empty_outcome.result is not None
    assert empty_outcome.result.is_empty
    assert empty_outcome.result.reliability is ReliabilityState.UNAVAILABLE


async def test_tavily_adapter_preserves_existing_tavily_behavior_and_errors() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Japan Guide Kyoto",
                        "url": "https://www.japan-guide.com/e/e2158.html",
                        "content": "Kyoto attractions and temples.",
                        "score": 0.88,
                        "published_date": "2026-10-01",
                    }
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tavily = TavilyProvider(_make_settings(), client=client)
    adapter = WebSearchTravelProviderAdapter(tavily)

    assert adapter.is_configured()
    result = await adapter.fetch(
        ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto")
    )
    assert result.provider_id == "tavily"
    assert result.status == "ok"
    assert not result.is_empty
    assert result.reliability is ReliabilityState.ESTIMATED
    assert len(result.items) == 1
    assert result.items[0].source_url == "https://www.japan-guide.com/e/e2158.html"
    await client.aclose()

    failing_adapter = WebSearchTravelProviderAdapter(
        _FakeWeb(
            error=WebResearchFailure(
                "Timed out",
                provider="tavily",
                category=WebErrorCategory.TIMEOUT,
            )
        )
    )
    with pytest.raises(ProviderFailure) as exc_info:
        await failing_adapter.fetch(
            ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto")
        )
    assert exc_info.value.category is ProviderErrorCategory.TIMEOUT


async def test_research_executor_persists_provider_evidence_and_isolates_failures() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    trip_id = uuid.uuid4()
    job_id = uuid.uuid4()
    async with session_factory() as session:
        session.add(
            Trip(
                id=trip_id,
                guest_session_id=uuid.uuid4(),
                status=TripStatus.CONFIRMED,
                requirements={"destination": "Kyoto"},
            )
        )
        session.add(
            ResearchJob(
                id=job_id,
                trip_id=trip_id,
                status=ResearchJobStatus.PROCESSING,
                requirements_snapshot={"destination": "Kyoto"},
            )
        )
        await session.commit()

    now = datetime.now(UTC)
    good_provider = _StubProvider(
        configured=True,
        result=ProviderResult(
            provider_id="stub",
            category=ProviderCategory.ATTRACTIONS,
            status="ok",
            items=[
                ProviderItem(
                    title="Kiyomizu-dera",
                    summary="Historic wooden temple in eastern Kyoto.",
                    source_url="https://en.wikivoyage.org/wiki/Kyoto",
                    source_title="Kyoto - Wikivoyage",
                    source_type=EvidenceSourceType.ENCYCLOPEDIA,
                    reliability=ReliabilityState.VERIFIED,
                    freshness=FreshnessState.CURRENT,
                    retrieved_at=now,
                    score=0.9,
                )
            ],
            source_url="https://en.wikivoyage.org/wiki/Kyoto",
            source_title="Kyoto - Wikivoyage",
            retrieved_at=now,
            freshness=FreshnessState.CURRENT,
            reliability=ReliabilityState.VERIFIED,
        ),
    )

    executor = ResearchExecutor(
        settings=_make_settings(),
        session_factory=session_factory,
        web=_FakeWeb(
            response=WebSearchResponse(
                query="Kyoto", provider="tavily", results=[], retrieved_at=now
            )
        ),
        llm=_FakeLLM(),
        providers=[good_provider],
    )

    outcome = await executor.collect_provider_evidence(
        job_id,
        "stub",
        ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto"),
    )
    assert outcome.ok

    async with session_factory() as session:
        stored = await ResearchEvidenceRepository(session).list_for_job(job_id)
        assert len(stored) == 1
        assert stored[0].provider == "stub"
        # D7: unapproved / encyclopedia providers cannot self-certify VERIFIED
        assert stored[0].verification == "estimated"
        assert stored[0].url == "https://en.wikivoyage.org/wiki/Kyoto"

    # Failure does not crash ResearchExecutor
    failing_registry_provider = _StubProvider(
        configured=True,
        error=ProviderFailure(
            "Upstream down",
            provider_id="stub_fail",
            category=ProviderErrorCategory.UNAVAILABLE,
        ),
    )
    failing_registry_provider.provider_id = "stub_fail"
    executor.provider_registry.register(failing_registry_provider)

    fail_outcome = await executor.collect_provider_evidence(
        job_id,
        "stub_fail",
        ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto"),
    )
    assert not fail_outcome.ok
    assert fail_outcome.failure is not None
    assert fail_outcome.failure.category is ProviderErrorCategory.UNAVAILABLE

    await executor.aclose()
    await engine.dispose()


class _TrackingProvider(_StubProvider):
    def __init__(self, provider_id: str, *, fail_close: bool = False) -> None:
        super().__init__(configured=True)
        self.provider_id = provider_id
        self.fail_close = fail_close
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True
        if self.fail_close:
            raise RuntimeError("close failed")


async def test_registry_rejects_invalid_and_mismatched_provider_responses() -> None:
    req = ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto")

    class GarbageProvider(_StubProvider):
        provider_id = "garbage"

        async def fetch(self, request: ProviderRequest) -> ProviderResult:  # type: ignore[override]
            return {"not": "a ProviderResult"}  # type: ignore[return-value]

    class InvalidResultProvider(_StubProvider):
        provider_id = "invalid"

        async def fetch(self, request: ProviderRequest) -> ProviderResult:
            # Raises pydantic ValidationError inside fetch (empty provider_id).
            return ProviderResult(provider_id="", category=request.category)

    class MismatchProvider(_StubProvider):
        provider_id = "mismatch"

        async def fetch(self, request: ProviderRequest) -> ProviderResult:
            return ProviderResult(
                provider_id="someone-else",
                category=request.category,
                status="ok",
                items=[
                    ProviderItem(
                        title="T",
                        summary="s",
                        source_url="https://example.com/x",
                        reliability=ReliabilityState.ESTIMATED,
                    )
                ],
            )

    class RaisingConfigProvider(_StubProvider):
        provider_id = "badconfig"

        def is_configured(self) -> bool:
            raise RuntimeError("config exploded")

    registry = TravelProviderRegistry()
    for provider in (GarbageProvider(), InvalidResultProvider(), MismatchProvider()):
        registry.register(provider)

    for provider_id in ("garbage", "invalid", "mismatch"):
        outcome = await registry.fetch(provider_id, req)
        assert not outcome.ok, provider_id
        assert outcome.failure is not None
        assert outcome.failure.category is ProviderErrorCategory.INVALID_RESPONSE, provider_id

    registry.register(RaisingConfigProvider())
    outcome = await registry.fetch("badconfig", req)
    assert not outcome.ok
    assert outcome.failure is not None
    assert outcome.failure.category is ProviderErrorCategory.UNKNOWN


async def test_registry_isolates_failures_across_providers() -> None:
    registry = TravelProviderRegistry()
    failing = _StubProvider(configured=True, error=TimeoutError("slow upstream"))
    failing.provider_id = "slow-fail"
    good = _StubProvider(
        configured=True,
        result=ProviderResult(
            provider_id="good",
            category=ProviderCategory.ATTRACTIONS,
            status="ok",
            items=[
                ProviderItem(
                    title="Kiyomizu-dera",
                    summary="Temple.",
                    source_url="https://example.com/kiyomizu",
                    reliability=ReliabilityState.ESTIMATED,
                )
            ],
        ),
    )
    good.provider_id = "good"
    registry.register(failing)
    registry.register(good)

    req = ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto")
    failed_outcome = await registry.fetch("slow-fail", req)
    assert not failed_outcome.ok
    assert failed_outcome.failure is not None
    assert failed_outcome.failure.category is ProviderErrorCategory.TIMEOUT

    good_outcome = await registry.fetch("good", req)
    assert good_outcome.ok
    assert good_outcome.result is not None
    assert not good_outcome.result.is_empty
    assert [p.provider_id for p in registry.providers_for(ProviderCategory.ATTRACTIONS)] == [
        "slow-fail",
        "good",
    ]


async def test_registry_aclose_closes_all_providers_despite_one_failure() -> None:
    registry = TravelProviderRegistry()
    first = _TrackingProvider("first", fail_close=True)
    second = _TrackingProvider("second")
    registry.register(first)
    registry.register(second)

    await registry.aclose()  # must not raise

    assert first.closed
    assert second.closed

    # D5: Duplicate registration fails by default; replace=True tracks retired provider.
    replacement = _TrackingProvider("second")
    with pytest.raises(ValueError, match="already registered"):
        registry.register(replacement)

    displaced = registry.register(replacement, replace=True)
    assert displaced is second
    assert registry.get("second") is replacement

    # Replace via async helper closes displaced provider immediately.
    third = _TrackingProvider("second")
    await registry.replace_provider(third)
    assert replacement.closed
    assert registry.get("second") is third
    await registry.aclose()
    assert third.closed


def test_stale_verified_items_never_persist_as_verified() -> None:
    now = datetime.now(UTC)
    result = ProviderResult(
        provider_id="stub",
        category=ProviderCategory.ATTRACTIONS,
        status="ok",
        items=[
            ProviderItem(
                title="Stale verified",
                summary="old",
                source_url="https://example.com/stale",
                reliability=ReliabilityState.VERIFIED,
                freshness=FreshnessState.STALE,
                retrieved_at=now - timedelta(days=90),
            ),
            ProviderItem(
                title="Historical verified",
                summary="older",
                source_url="https://example.com/historical",
                reliability=ReliabilityState.VERIFIED,
                freshness=FreshnessState.HISTORICAL,
                retrieved_at=now - timedelta(days=900),
            ),
            ProviderItem(
                title="Current verified",
                summary="fresh",
                source_url="https://example.com/current",
                reliability=ReliabilityState.VERIFIED,
                freshness=FreshnessState.CURRENT,
                retrieved_at=now,
            ),
            ProviderItem(
                title="Current estimated",
                summary="estimated",
                source_url="https://example.com/estimated",
                reliability=ReliabilityState.ESTIMATED,
                freshness=FreshnessState.CURRENT,
                retrieved_at=now,
            ),
        ],
        source_url="https://example.com/stale",
        retrieved_at=now,
        reliability=ReliabilityState.VERIFIED,
        freshness=FreshnessState.STALE,
    )

    # Trusted non-encyclopedia provider preserves verified for current items, never stale.
    payloads = result.to_evidence_payloads(
        query="Kyoto",
        trusted_verified_providers=frozenset({"stub"}),
    )
    assert [p["verification"] for p in payloads] == [
        "stale",
        "stale",
        "verified",
        "estimated",
    ]

    # Untrusted provider trying to emit VERIFIED is centrally downgraded to estimated.
    untrusted_payloads = result.to_evidence_payloads(query="Kyoto")
    assert [p["verification"] for p in untrusted_payloads] == [
        "stale",
        "stale",
        "estimated",
        "estimated",
    ]

    source = result.to_evidence_source("s1")
    assert source is not None
    assert source.verification == "stale"
    assert source.trust_level.value == "unverified"


def test_evaluate_freshness_with_only_expires_at() -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    assert (
        evaluate_freshness(None, expires_at=now - timedelta(days=1), now=now)
        is FreshnessState.STALE
    )
    assert (
        evaluate_freshness(None, expires_at=now + timedelta(days=1), now=now)
        is FreshnessState.CURRENT
    )


async def test_research_executor_aclose_closes_post_hoc_registered_providers() -> None:
    from unittest.mock import MagicMock

    executor = ResearchExecutor(
        settings=_make_settings(),
        session_factory=MagicMock(),  # type: ignore[arg-type]
        web=_FakeWeb(),
        llm=_FakeLLM(),
    )
    tracked = _TrackingProvider("tracked")
    executor.provider_registry.register(tracked)

    await executor.aclose()

    assert tracked.closed
