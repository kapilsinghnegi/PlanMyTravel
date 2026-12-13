"""Tests for Wikivoyage adapter, wikitext parser, D5-D7, and ResearchExecutor."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.providers import (
    DEFAULT_PROVIDER_TIMEOUT_SECONDS,
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
    ReliabilityState,
    TravelDataProvider,
    TravelProviderRegistry,
    WikivoyageCache,
    WikivoyageTravelProvider,
)
from planmytravel.ai.research.providers.wikivoyage import (
    clean_wikitext,
    extract_listings_from_wikitext,
    extract_sections_from_wikitext,
)
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.db.base import Base
from planmytravel.models.research import ResearchEvidence, ResearchJob, ResearchJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.schemas.evidence import EvidenceSourceType
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import DataConfidence, VerificationStatus
from planmytravel.services.research_execution import ResearchExecutor
from tests.unit.test_research_engine import make_draft

SAMPLE_KYOTO_WIKITEXT = """{{pagebanner|Kyoto banner.jpg}}
== Understand ==
Kyoto served as Japan's imperial capital for over a millennium.<!-- editor note -->
<ref>Official history note</ref> Explore [[Kyoto/Higashiyama|Higashiyama]] on foot.

== Get in ==
=== By train ===
Take the {{rail|Tokaido Shinkansen}} from Tokyo ({{convert|2|hours}}).

== Get around ==
Municipal subway lines cover central [[Kyoto]] ({{km|12}} radius).

== Stay safe ==
Kyoto is generally very safe for travellers at night.

== See ==
* {{see
| name=Kiyomizu-dera
| alt=清水寺
| url=https://www.kiyomizudera.or.jp/en/
| address=1-294 Kiyomizu, Higashiyama-ku
| directions=10-minute walk from Gojo-zaka bus stop
| lat=34.9949 | long=135.7850
| hours=06:00-18:00
| price={{JPY|500}}
| content=Historic hillside wooden temple overlooking '''Kyoto'''.
}}
* {{see|Fushimi Inari Taisha||Fushimi-ku||+81-75-641-7331||24/7
||34.9671|135.7727|Shinto shrine with torii gates.}}
* {{see|name=Kiyomizu-dera|address=Duplicate entry}}
* {{see|name=Bad Coords Place|lat=0|long=0|hours=09:00-17:00}}
* {{see|name=Broken Template|address=Missing closing braces

== Do ==
* {{do
| name=Nishiki Market Food Walk
| address=Nishikikoji-dori
| lat=35.0050 | long=135.7649
| content=Explore Kyoto's traditional culinary street.
}}

== Eat ==
* {{eat
| name=Gogyo Ramen
| url=https://www.gogyo.jp?utm_source=test&ref=1
| address=452 Jumonjicho, Nakagyo-ku
| lat=35.0067 | long=135.7611
| hours=11:30-23:00
| price=¥1,200
| content=Popular burnt-miso ramen shop.
}}

== Sleep ==
* {{sleep
| name=Hotel Granvia Kyoto
| url=https://www.hotelgranviakyoto.com/
| address=Kyoto Station Building
| lat=34.9858 | long=135.7588
| price=¥22,000
| checkin=15:00 | checkout=12:00
| content=Hotel directly above [[Kyoto Station]].
}}

== Go next ==
* [[Osaka]] — 15 minutes by train.
"""


def _make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "tavily_api_key": SecretStr("tvly-test"),
        "groq_api_key": SecretStr("groq-test"),
        "wikivoyage_enabled": True,
        "wikivoyage_timeout_seconds": 10.0,
    }
    values.update(overrides)
    return Settings(**values)


def _mw_response(pages: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"batchcomplete": True, "query": {"pages": pages}})


# ---------------------------------------------------------------------------
# 1. Wikitext Parser Tests
# ---------------------------------------------------------------------------


def test_wikitext_parser_extracts_sections_and_strips_boilerplate() -> None:
    sections = extract_sections_from_wikitext(SAMPLE_KYOTO_WIKITEXT)

    assert "Understand" in sections
    assert "imperial capital" in sections["Understand"]
    assert "Higashiyama" in sections["Understand"]
    assert "editor note" not in sections["Understand"]
    assert "Official history note" not in sections["Understand"]

    assert "Get in" in sections
    assert "By train: Take the Tokaido Shinkansen" in sections["Get in"]
    assert "2 hours" in sections["Get in"]

    assert "Get around" in sections
    assert "12 km radius" in sections["Get around"]

    assert "Stay safe" in sections
    assert "very safe" in sections["Stay safe"]

    # Go next boilerplate must not be extracted
    assert "Go next" not in sections


def test_wikitext_parser_handles_all_templates_variants_markup_and_edge_cases() -> None:
    url = "https://en.wikivoyage.org/wiki/Kyoto"
    listings = extract_listings_from_wikitext(SAMPLE_KYOTO_WIKITEXT, article_url=url)
    by_name = {it.name: it for it in listings}

    # Named multiline {{see}} with nested {{JPY|500}} and '''Kyoto'''
    kiyomizu = by_name["Kiyomizu-dera"]
    assert kiyomizu.listing_type == "see"
    assert kiyomizu.alt == "清水寺"
    assert kiyomizu.website == "https://www.kiyomizudera.or.jp/en/"
    assert kiyomizu.latitude == pytest.approx(34.9949)
    assert kiyomizu.longitude == pytest.approx(135.7850)
    assert kiyomizu.hours == "06:00-18:00"
    assert kiyomizu.price_text == "JPY 500"
    assert kiyomizu.price_amount == 500.0
    assert kiyomizu.price_currency == "JPY"
    assert kiyomizu.description == "Historic hillside wooden temple overlooking Kyoto."
    assert kiyomizu.wikivoyage_url == url

    # Positional {{see}} variant
    fushimi = by_name["Fushimi Inari Taisha"]
    assert fushimi.address == "Fushimi-ku"
    assert fushimi.phone == "+81-75-641-7331"
    assert fushimi.hours == "24/7"
    assert fushimi.price_text is None
    assert fushimi.price_amount is None  # missing price never becomes 0
    assert fushimi.latitude == pytest.approx(34.9671)

    # Deduplication kept only the first Kiyomizu-dera
    assert sum(1 for it in listings if it.name == "Kiyomizu-dera") == 1

    # Invalid Null Island (0, 0) coordinates rejected cleanly
    bad = by_name["Bad Coords Place"]
    assert bad.latitude is None
    assert bad.longitude is None

    # Unclosed broken template does not crash and does not emit bogus item
    assert "Broken Template" not in by_name

    # {{do}}, {{eat}}, {{sleep}}, plus generic {{listing|type=see}}
    assert by_name["Nishiki Market Food Walk"].listing_type == "do"
    eat = by_name["Gogyo Ramen"]
    assert eat.listing_type == "eat"
    assert eat.website == "https://www.gogyo.jp/?ref=1"  # utm stripped cleanly
    assert eat.price_amount == 1200.0
    assert eat.price_currency == "JPY"

    sleep = by_name["Hotel Granvia Kyoto"]
    assert sleep.listing_type == "sleep"
    assert sleep.checkin == "15:00"
    assert sleep.checkout == "12:00"
    assert sleep.description == "Hotel directly above Kyoto Station."

    generic = extract_listings_from_wikitext(
        "{{listing|type=see|name=Nijo Castle|lat=35.0142|long=135.7482}}",
        article_url=url,
    )
    assert len(generic) == 1
    assert generic[0].listing_type == "see"
    assert clean_wikitext("Visit [[Tokyo/Asakusa|Asakusa]] & [https://x.com Official]") == (
        "Visit Asakusa & Official"
    )


# ---------------------------------------------------------------------------
# 2. Wikivoyage Adapter & MediaWiki API Tests
# ---------------------------------------------------------------------------


async def test_wikivoyage_adapter_request_headers_redirect_and_cache() -> None:
    calls: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert "PlanMyTravel" in request.headers.get("user-agent", "")
        params = dict(request.url.params)
        calls.append(params)
        if params.get("titles") == "Tokyo, Japan":
            return _mw_response([{"title": "Tokyo, Japan", "missing": True}])
        if params.get("titles") == "Tokyo" and "revisions" not in params.get("prop", ""):
            return _mw_response(
                [
                    {
                        "title": "Tokyo",
                        "fullurl": "https://en.wikivoyage.org/wiki/Tokyo",
                    }
                ]
            )
        return _mw_response(
            [
                {
                    "title": "Tokyo",
                    "fullurl": "https://en.wikivoyage.org/wiki/Tokyo",
                    "revisions": [
                        {
                            "timestamp": "2026-11-20T10:00:00Z",
                            "slots": {"main": {"content": SAMPLE_KYOTO_WIKITEXT}},
                        }
                    ],
                }
            ]
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cache = WikivoyageCache(ttl_seconds=3600, max_entries=16)
    provider = WikivoyageTravelProvider(_make_settings(), client=client, cache=cache)
    assert isinstance(provider, TravelDataProvider)
    assert provider.is_configured()

    req = ProviderRequest(category=ProviderCategory.DESTINATION, destination="Tokyo, Japan")
    res = await provider.fetch(req)

    assert res.provider_id == "wikivoyage"
    assert res.status == "ok"
    assert res.reliability is ReliabilityState.ESTIMATED
    assert res.source_url == "https://en.wikivoyage.org/wiki/Tokyo"
    assert res.expires_at is None
    assert all(it.reliability is ReliabilityState.ESTIMATED for it in res.items)
    assert all(it.source_type is EvidenceSourceType.ENCYCLOPEDIA for it in res.items)
    assert all(it.license == "CC BY-SA 4.0" for it in res.items)

    call_count_after_first = len(calls)
    # Cached second request across another category makes 0 HTTP requests
    attr_res = await provider.fetch(
        ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Tokyo, Japan")
    )
    assert len(calls) == call_count_after_first
    assert any(it.title == "Kiyomizu-dera" for it in attr_res.items)

    await provider.aclose()
    await client.aclose()


async def test_wikivoyage_adapter_search_rejects_unrelated_pages_and_missing_returns_empty() -> (
    None
):
    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if params.get("list") == "search":
            return httpx.Response(
                200,
                json={
                    "query": {
                        "search": [
                            {"title": "Kyoto Protocol"},
                            {"title": "List of Hotels in Kyoto"},
                        ]
                    }
                },
            )
        return _mw_response([{"title": params.get("titles", ""), "missing": True}])

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = WikivoyageTravelProvider(_make_settings(), client=client)

    res = await provider.fetch(
        ProviderRequest(category=ProviderCategory.DESTINATION, destination="Kyoto")
    )
    assert res.status == "empty"
    assert res.is_empty
    assert res.reliability is ReliabilityState.UNAVAILABLE
    await client.aclose()


@pytest.mark.parametrize(
    ("handler_fn", "expected_cat"),
    [
        (
            lambda _r: httpx.Response(429, headers={"Retry-After": "12"}, text="rate limited"),
            ProviderErrorCategory.RATE_LIMIT,
        ),
        (
            lambda _r: httpx.Response(503, text="service unavailable"),
            ProviderErrorCategory.UNAVAILABLE,
        ),
        (
            lambda _r: httpx.Response(200, content=b"{not json"),
            ProviderErrorCategory.INVALID_RESPONSE,
        ),
        (
            lambda _r: httpx.Response(
                200, json={"error": {"code": "badquery", "info": "Invalid title"}}
            ),
            ProviderErrorCategory.INVALID_RESPONSE,
        ),
        (
            lambda _r: (_ for _ in ()).throw(httpx.ReadTimeout("timed out")),
            ProviderErrorCategory.TIMEOUT,
        ),
    ],
)
async def test_wikivoyage_adapter_error_handling_never_returns_empty_success(
    handler_fn: Any,
    expected_cat: ProviderErrorCategory,
) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler_fn))
    cache = WikivoyageCache()
    provider = WikivoyageTravelProvider(_make_settings(), client=client, cache=cache)

    with pytest.raises(ProviderFailure) as exc_info:
        await provider.fetch(
            ProviderRequest(category=ProviderCategory.DESTINATION, destination="Kyoto")
        )
    assert exc_info.value.category is expected_cat
    # Errors are never cached
    assert len(cache) == 0
    await client.aclose()


async def test_wikivoyage_unsupported_category_and_disabled_config() -> None:
    disabled = WikivoyageTravelProvider(_make_settings(wikivoyage_enabled=False))
    assert not disabled.is_configured()
    with pytest.raises(ProviderFailure) as exc_cfg:
        await disabled.fetch(
            ProviderRequest(category=ProviderCategory.DESTINATION, destination="Kyoto")
        )
    assert exc_cfg.value.category is ProviderErrorCategory.NOT_CONFIGURED
    await disabled.aclose()

    enabled = WikivoyageTravelProvider(_make_settings())
    with pytest.raises(ProviderFailure) as exc_unsup:
        await enabled.fetch(ProviderRequest(category=ProviderCategory.FLIGHTS, destination="Kyoto"))
    assert exc_unsup.value.category is ProviderErrorCategory.UNSUPPORTED_CATEGORY
    await enabled.aclose()


# ---------------------------------------------------------------------------
# 3. Registry D5, D6, and Central Reliability Gate D7 Tests
# ---------------------------------------------------------------------------


async def test_registry_d5_duplicate_and_d6_per_provider_timeout_isolation() -> None:
    class _SlowProvider:
        provider_id = "slow"
        supported_categories = frozenset({ProviderCategory.DESTINATION})
        closed = False

        def is_configured(self) -> bool:
            return True

        def validate_configuration(self) -> list[str]:
            return []

        async def fetch(self, request: ProviderRequest) -> ProviderResult:
            await asyncio.sleep(0.5)
            return ProviderResult(provider_id=self.provider_id, category=request.category)

        async def aclose(self) -> None:
            self.closed = True

    class _FastProvider:
        provider_id = "fast"
        supported_categories = frozenset({ProviderCategory.DESTINATION})
        closed = False

        def is_configured(self) -> bool:
            return True

        def validate_configuration(self) -> list[str]:
            return []

        async def fetch(self, request: ProviderRequest) -> ProviderResult:
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="ok",
                items=[
                    ProviderItem(
                        title="Fast item",
                        summary="Quick response",
                        source_url="https://en.wikivoyage.org/wiki/Kyoto",
                        source_type=EvidenceSourceType.ENCYCLOPEDIA,
                        reliability=ReliabilityState.VERIFIED,  # D7 must downgrade this!
                        retrieved_at=datetime.now(UTC),
                    )
                ],
                source_url="https://en.wikivoyage.org/wiki/Kyoto",
                reliability=ReliabilityState.VERIFIED,
            )

        async def aclose(self) -> None:
            self.closed = True

    registry = TravelProviderRegistry()
    assert registry.default_timeout_seconds == DEFAULT_PROVIDER_TIMEOUT_SECONDS
    slow = _SlowProvider()
    fast = _FastProvider()
    registry.register(slow, timeout_seconds=0.05)
    registry.register(fast)

    # D5 duplicate registration blocked unless replace=True
    with pytest.raises(ValueError, match="already registered"):
        registry.register(_FastProvider())

    req = ProviderRequest(category=ProviderCategory.DESTINATION, destination="Kyoto")
    slow_out, fast_out = await asyncio.gather(
        registry.fetch("slow", req),
        registry.fetch("fast", req),
    )

    # D6: slow provider times out cleanly without blocking fast provider
    assert not slow_out.ok
    assert slow_out.failure is not None
    assert slow_out.failure.category is ProviderErrorCategory.TIMEOUT

    # D7: malicious VERIFIED claim from fast provider is centrally downgraded to ESTIMATED
    assert fast_out.ok
    assert fast_out.result is not None
    assert fast_out.result.reliability is ReliabilityState.ESTIMATED
    assert fast_out.result.items[0].reliability is ReliabilityState.ESTIMATED

    await registry.aclose()
    assert slow.closed
    assert fast.closed


# ---------------------------------------------------------------------------
# 4. ResearchExecutor + assemble_research End-to-End Integration Tests
# ---------------------------------------------------------------------------


async def test_research_executor_runs_wikivoyage_persists_evidence_and_merges() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    trip_id = uuid.uuid4()
    job_id = uuid.uuid4()
    reqs = TripRequirements(destination="Kyoto", duration_days=4)
    async with session_factory() as session:
        session.add(
            Trip(
                id=trip_id,
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=reqs.model_dump(mode="json"),
            )
        )
        session.add(
            ResearchJob(
                id=job_id,
                trip_id=trip_id,
                status=ResearchJobStatus.PROCESSING,
                requirements_snapshot=reqs.model_dump(mode="json"),
            )
        )
        await session.commit()

    def mw_handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if "revisions" in params.get("prop", ""):
            return _mw_response(
                [
                    {
                        "title": "Kyoto",
                        "fullurl": "https://en.wikivoyage.org/wiki/Kyoto",
                        "revisions": [
                            {
                                "timestamp": "2026-11-20T10:00:00Z",
                                "slots": {"main": {"content": SAMPLE_KYOTO_WIKITEXT}},
                            }
                        ],
                    }
                ]
            )
        return _mw_response([{"title": "Kyoto", "fullurl": "https://en.wikivoyage.org/wiki/Kyoto"}])

    class _FakeWeb:
        name = "tavily"

        def validate_configuration(self) -> list[str]:
            return []

        async def search(self, *, query: str, **_: Any) -> WebSearchResponse:
            return WebSearchResponse(
                query=query,
                provider="tavily",
                results=[
                    WebResult(
                        title="Visit Kyoto Official",
                        url="https://kyoto.travel/en/guide",
                        content="Kyoto attractions and hotels.",
                        score=0.85,
                    )
                ],
                retrieved_at=datetime.now(UTC),
            )

        async def health_check(self) -> bool:
            return True

        async def aclose(self) -> None:
            return None

    class _FakeLLM:
        name = "fake"
        model = "fake-model"

        async def complete_json(self, **_: Any) -> LLMCompletion:
            draft = make_draft(destination="Kyoto").model_copy(
                update={
                    "attractions": [],
                    "restaurants": [],
                    "practical_info": make_draft(destination="Kyoto").practical_info.model_copy(
                        update={"safety": None}
                    ),
                }
            )
            return LLMCompletion(
                data=draft.model_dump(mode="json"),
                provider=self.name,
                model=self.model,
                usage=TokenUsage(input_tokens=100, output_tokens=100, total_tokens=200),
            )

        async def aclose(self) -> None:
            return None

    client = httpx.AsyncClient(transport=httpx.MockTransport(mw_handler))
    wikivoyage = WikivoyageTravelProvider(_make_settings(), client=client)
    executor = ResearchExecutor(
        settings=_make_settings(),
        session_factory=session_factory,
        web=_FakeWeb(),
        llm=_FakeLLM(),
        providers=[wikivoyage],
    )

    content = await executor.run(job_id, reqs)

    # Verify Wikivoyage evidence was persisted conservatively (never VERIFIED)
    async with session_factory() as session:
        rows = list(
            await session.scalars(select(ResearchEvidence).where(ResearchEvidence.job_id == job_id))
        )
    wv_rows = [r for r in rows if r.provider == "wikivoyage"]
    assert len(wv_rows) == 1
    assert wv_rows[0].verification == "estimated"
    assert wv_rows[0].url == "https://en.wikivoyage.org/wiki/Kyoto"
    assert wv_rows[0].content is not None
    assert "Stay safe" in wv_rows[0].content

    # Verify deterministic merge into ResearchContent without changing schemas
    assert content.practical_info.safety is not None
    assert "very safe" in content.practical_info.safety
    attr_names = {a.name for a in content.attractions}
    assert "Kiyomizu-dera" in attr_names
    kiyomizu = next(a for a in content.attractions if a.name == "Kiyomizu-dera")
    assert kiyomizu.latitude == pytest.approx(34.9949)
    assert kiyomizu.confidence_status is DataConfidence.ESTIMATED
    assert any(r.name == "Gogyo Ramen" for r in content.restaurants)
    assert any(h.name == "Hotel Granvia Kyoto" for h in content.accommodation.hotels)

    # Ensure Wikivoyage source stays ESTIMATED in ResearchContent.sources
    wv_sources = [s for s in content.sources if "wikivoyage.org" in s.url]
    assert wv_sources
    assert all(s.verification is not VerificationStatus.VERIFIED for s in wv_sources)

    await executor.aclose()
    await client.aclose()
    await engine.dispose()
