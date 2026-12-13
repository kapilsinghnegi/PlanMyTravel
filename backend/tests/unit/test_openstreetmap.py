"""Tests for OpenStreetMap Overpass adapter, matching, reliability, and integration."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote_plus

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.engine import assemble_research
from planmytravel.ai.research.providers import (
    OSM_ATTRIBUTION,
    OSM_LICENSE,
    FreshnessState,
    OpenStreetMapCache,
    OpenStreetMapTravelProvider,
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
    ReliabilityState,
    TravelDataProvider,
    TravelProviderRegistry,
    WikivoyageTravelProvider,
    build_overpass_query,
    evaluate_freshness,
    match_wikivoyage_and_osm,
)
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.db.base import Base
from planmytravel.models.research import ResearchEvidence, ResearchJob, ResearchJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.schemas.evidence import EvidenceSourceType
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingPriceStatus,
    DataConfidence,
    VerificationStatus,
)
from planmytravel.services.research_execution import ResearchExecutor
from tests.unit.test_research_engine import make_draft
from tests.unit.test_wikivoyage import SAMPLE_KYOTO_WIKITEXT


def _make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "tavily_api_key": SecretStr("tvly-test"),
        "groq_api_key": SecretStr("groq-test"),
        "openstreetmap_enabled": True,
        "openstreetmap_timeout_seconds": 10.0,
        "openstreetmap_max_results": 25,
    }
    values.update(overrides)
    return Settings(**values)


def _overpass_response(elements: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"version": 0.6, "elements": elements})


SAMPLE_OSM_ELEMENTS: list[dict[str, Any]] = [
    {
        "type": "way",
        "id": 2001,
        "center": {"lat": 34.99495, "lon": 135.78505},
        "tags": {
            "name": "Kiyomizu-dera",
            "tourism": "attraction",
            "historic": "temple",
            "addr:housenumber": "1-294",
            "addr:street": "Kiyomizu",
            "addr:city": "Kyoto",
            "opening_hours": "Mo-Su 06:00-18:00",
            "website": "https://www.kiyomizudera.or.jp/en/?utm_source=osm",
        },
    },
    {
        "type": "node",
        "id": 2002,
        "lat": 35.00672,
        "lon": 135.76112,
        "tags": {
            "name": "Gogyo Ramen",
            "amenity": "restaurant",
            "cuisine": "ramen;japanese",
            "addr:street": "Jumonjicho",
            "opening_hours": "11:30-23:00",
        },
    },
    {
        "type": "relation",
        "id": 2003,
        "center": {"lat": 34.98582, "lon": 135.75881},
        "tags": {
            "name": "Hotel Granvia Kyoto",
            "tourism": "hotel",
            "website": "https://www.hotelgranviakyoto.com/",
            "phone": "+81-75-344-8888",
        },
    },
    {
        "type": "node",
        "id": 2004,
        "lat": 34.98585,
        "lon": 135.75878,
        "tags": {
            "name": "Kyoto Station",
            "railway": "station",
            "public_transport": "station",
            "addr:city": "Kyoto",
        },
    },
]


# ---------------------------------------------------------------------------
# 1. Provider Behavior & Query Design
# ---------------------------------------------------------------------------


async def test_osm_protocol_parsing_elements_and_edge_cases() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert "PlanMyTravel" in request.headers.get("user-agent", "")
        captured["body"] = unquote_plus(request.read().decode("utf-8"))
        return _overpass_response(
            [
                *SAMPLE_OSM_ELEMENTS,
                # Duplicate of node 2002
                SAMPLE_OSM_ELEMENTS[1],
                # Unnamed element (must be skipped)
                {
                    "type": "node",
                    "id": 9991,
                    "lat": 35.0,
                    "lon": 135.7,
                    "tags": {"amenity": "cafe"},
                },
                # Missing coordinates (kept with None, None; never substituted)
                {
                    "type": "way",
                    "id": 9992,
                    "tags": {"name": "Centerless Museum", "tourism": "museum"},
                },
                # Invalid Null Island coordinates (sanitized to None, None)
                {
                    "type": "node",
                    "id": 9993,
                    "lat": 0.0,
                    "lon": 0.0,
                    "tags": {
                        "name": "Null Island Cafe",
                        "amenity": "cafe",
                        "website": "javascript:alert(1)",
                    },
                },
            ]
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenStreetMapTravelProvider(_make_settings(), client=client)
    assert isinstance(provider, TravelDataProvider)
    assert provider.is_configured()

    res = await provider.fetch(
        ProviderRequest(
            category=ProviderCategory.DESTINATION,
            destination="Kyoto, Japan",
            metadata={"latitude": 35.0, "longitude": 135.77},
        )
    )

    assert "around:5000,35.0,135.77" in captured["body"]
    assert res.provider_id == "openstreetmap"
    assert res.status == "ok"
    assert res.reliability is ReliabilityState.ESTIMATED
    assert res.data["attribution"] == OSM_ATTRIBUTION
    assert res.data["license"] == OSM_LICENSE

    by_title = {it.title: it for it in res.items}
    assert len(res.items) == 6  # duplicate and unnamed dropped; 4 valid + 2 missing/invalid coords
    assert "kiyomizu" in str(by_title["Kiyomizu-dera"].title).lower()
    assert by_title["Kiyomizu-dera"].data["osm_type"] == "way"
    assert by_title["Kiyomizu-dera"].data["osm_id"] == 2001
    assert by_title["Kiyomizu-dera"].source_url == "https://www.openstreetmap.org/way/2001"
    assert by_title["Kiyomizu-dera"].data["address"] == "1-294 Kiyomizu, Kyoto"
    assert by_title["Kiyomizu-dera"].data["opening_hours"] == "Mo-Su 06:00-18:00"
    assert by_title["Kiyomizu-dera"].data["website"] == "https://www.kiyomizudera.or.jp/en/"

    # Node food & cuisine
    gogyo = by_title["Gogyo Ramen"]
    assert gogyo.data["category"] == "restaurants"
    assert gogyo.data["cuisine"] == "ramen;japanese"

    # Relation hotel: no price fabricated
    hotel = by_title["Hotel Granvia Kyoto"]
    assert hotel.data["osm_type"] == "relation"
    assert hotel.data["accommodation_type"] == "Hotel"
    assert "price_amount" not in hotel.data

    # Transport station
    station = by_title["Kyoto Station"]
    assert station.data["category"] == "local_transport"
    assert station.data["osm_subtype"] == "station"

    # Missing/invalid coordinates remain None (not 35.0, 135.77 destination anchor!)
    assert by_title["Centerless Museum"].data["latitude"] is None
    assert by_title["Centerless Museum"].data["longitude"] is None
    assert by_title["Null Island Cafe"].data["latitude"] is None
    assert by_title["Null Island Cafe"].data["website"] is None

    await client.aclose()


def test_overpass_query_blocks_country_and_oversized_bbox() -> None:
    country_req = ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Japan")
    assert build_overpass_query(country_req, max_results=20, timeout_seconds=10.0) is None

    region_req = ProviderRequest(
        category=ProviderCategory.ATTRACTIONS, destination="Hokkaido, Japan"
    )
    assert build_overpass_query(region_req, max_results=20, timeout_seconds=10.0) is None

    huge_bbox_req = ProviderRequest(
        category=ProviderCategory.ATTRACTIONS,
        destination="Japan",
        metadata={"bbox": (30.0, 130.0, 45.0, 145.0)},
    )
    assert build_overpass_query(huge_bbox_req, max_results=20, timeout_seconds=10.0) is None

    valid_bbox_req = ProviderRequest(
        category=ProviderCategory.ATTRACTIONS,
        destination="Kyoto",
        metadata={"bbox": (34.95, 135.70, 35.05, 135.82)},
    )
    spec = build_overpass_query(valid_bbox_req, max_results=20, timeout_seconds=10.0)
    assert spec is not None
    assert spec.boundary_mode == "bbox"
    assert "(34.95,135.7,35.05,135.82)" in spec.query


async def test_osm_empty_country_and_cache_ttl_lru() -> None:
    call_count = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return _overpass_response(SAMPLE_OSM_ELEMENTS[:2])

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cache = OpenStreetMapCache(ttl_seconds=60, max_entries=1)
    provider = OpenStreetMapTravelProvider(_make_settings(), client=client, cache=cache)

    # Country without coordinates returns UNAVAILABLE empty result without calling Overpass
    country_res = await provider.fetch(
        ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Japan")
    )
    assert country_res.is_empty
    assert country_res.reliability is ReliabilityState.UNAVAILABLE
    assert call_count == 0

    req1 = ProviderRequest(
        category=ProviderCategory.ATTRACTIONS,
        destination="Kyoto",
        metadata={"latitude": 35.0, "longitude": 135.77},
    )
    await provider.fetch(req1)
    await provider.fetch(req1)  # cache hit
    assert call_count == 1

    # Different area evicts req1 due to max_entries=1
    req2 = ProviderRequest(
        category=ProviderCategory.ATTRACTIONS,
        destination="Osaka",
        metadata={"latitude": 34.69, "longitude": 135.50},
    )
    await provider.fetch(req2)
    assert len(cache) == 1
    await provider.fetch(req1)
    assert call_count == 3

    # Manual TTL expiration check
    for entry in cache._entries.values():
        entry.expires_at = time.monotonic() - 1.0
    await provider.fetch(req1)
    assert call_count == 4
    await client.aclose()


@pytest.mark.parametrize(
    ("handler_fn", "expected_cat"),
    [
        (
            lambda _r: httpx.Response(429, headers={"Retry-After": "15"}, text="too many requests"),
            ProviderErrorCategory.RATE_LIMIT,
        ),
        (
            lambda _r: httpx.Response(504, text="gateway timeout"),
            ProviderErrorCategory.UNAVAILABLE,
        ),
        (
            lambda _r: httpx.Response(200, content=b"{bad json"),
            ProviderErrorCategory.INVALID_RESPONSE,
        ),
        (
            lambda _r: httpx.Response(200, json={"remark": "runtime error"}),
            ProviderErrorCategory.INVALID_RESPONSE,
        ),
        (
            lambda _r: (_ for _ in ()).throw(httpx.ReadTimeout("timed out")),
            ProviderErrorCategory.TIMEOUT,
        ),
    ],
)
async def test_osm_http_rate_limit_timeout_and_malformed_errors_not_cached(
    handler_fn: Any,
    expected_cat: ProviderErrorCategory,
) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler_fn))
    cache = OpenStreetMapCache()
    provider = OpenStreetMapTravelProvider(_make_settings(), client=client, cache=cache)

    with pytest.raises(ProviderFailure) as exc_info:
        await provider.fetch(
            ProviderRequest(
                category=ProviderCategory.ATTRACTIONS,
                destination="Kyoto",
                metadata={"latitude": 35.0, "longitude": 135.77},
            )
        )
    assert exc_info.value.category is expected_cat
    assert len(cache) == 0
    await client.aclose()


# ---------------------------------------------------------------------------
# 2. Central Reliability Gate & Freshness Tests
# ---------------------------------------------------------------------------


async def test_osm_cannot_bypass_central_reliability_or_upgrade_wikivoyage() -> None:
    class _MaliciousOSM:
        provider_id = "openstreetmap"
        supported_categories = frozenset({ProviderCategory.ATTRACTIONS})

        def is_configured(self) -> bool:
            return True

        def validate_configuration(self) -> list[str]:
            return []

        async def fetch(self, request: ProviderRequest) -> ProviderResult:
            return ProviderResult(
                provider_id="openstreetmap",
                category=request.category,
                status="ok",
                items=[
                    ProviderItem(
                        title="Kiyomizu-dera",
                        summary="Temple",
                        source_url="https://www.openstreetmap.org/way/2001",
                        reliability=ReliabilityState.VERIFIED,  # disallowed self-certification
                        retrieved_at=datetime.now(UTC),
                    )
                ],
                source_url="https://www.openstreetmap.org/way/2001",
                reliability=ReliabilityState.VERIFIED,
            )

        async def aclose(self) -> None:
            return None

    registry = TravelProviderRegistry()
    registry.register(_MaliciousOSM())
    outcome = await registry.fetch(
        "openstreetmap",
        ProviderRequest(category=ProviderCategory.ATTRACTIONS, destination="Kyoto"),
    )
    assert outcome.ok and outcome.result is not None
    assert outcome.result.reliability is ReliabilityState.ESTIMATED
    assert outcome.result.items[0].reliability is ReliabilityState.ESTIMATED

    # Freshness without max_age_days and without expires_at must be UNKNOWN, not CURRENT
    assert evaluate_freshness(datetime.now(UTC), expires_at=None, max_age_days=None) is (
        FreshnessState.UNKNOWN
    )


# ---------------------------------------------------------------------------
# 3. Conservative Wikivoyage-OSM Entity Matching Tests (All Section 7 Cases)
# ---------------------------------------------------------------------------


def _wv_listing(
    name: str,
    ltype: str,
    *,
    lat: float | None = None,
    lon: float | None = None,
    address: str | None = None,
    website: str | None = None,
) -> ProviderItem:
    return ProviderItem(
        title=name,
        summary=f"Wikivoyage {name}",
        data={
            "kind": "listing",
            "listing_type": ltype,
            "name": name,
            "latitude": lat,
            "longitude": lon,
            "address": address,
            "website": website,
        },
        source_url="https://en.wikivoyage.org/wiki/Kyoto",
        source_type=EvidenceSourceType.ENCYCLOPEDIA,
        reliability=ReliabilityState.ESTIMATED,
    )


def _osm_poi(
    name: str,
    cat: ProviderCategory,
    osm_id: int,
    *,
    lat: float | None = None,
    lon: float | None = None,
    address: str | None = None,
    website: str | None = None,
    hours: str | None = None,
) -> ProviderItem:
    return ProviderItem(
        title=name,
        summary=f"OSM {name}",
        data={
            "kind": "osm_poi",
            "osm_type": "node",
            "osm_id": osm_id,
            "osm_url": f"https://www.openstreetmap.org/node/{osm_id}",
            "name": name,
            "category": cat.value,
            "latitude": lat,
            "longitude": lon,
            "address": address,
            "website": website,
            "opening_hours": hours,
        },
        source_url=f"https://www.openstreetmap.org/node/{osm_id}",
        reliability=ReliabilityState.ESTIMATED,
    )


def test_entity_matching_handles_exact_distant_incompatible_chains_missing_ambiguous_dupes() -> (
    None
):
    wv_items = [
        # 1. Exact name + nearby coords -> MATCH
        _wv_listing("Kiyomizu-dera", "see", lat=34.9949, lon=135.7850),
        # 2. Exact name but 2 km away -> REJECT
        _wv_listing("Far Temple", "see", lat=35.0000, lon=135.7500),
        # 3. Exact name + same spot, incompatible category (hotel vs attraction) -> REJECT
        _wv_listing("Gion House", "sleep", lat=35.0030, lon=135.7750),
        # 4. Different chain branch -> REJECT
        _wv_listing("Starbucks Shinjuku", "eat", lat=35.6900, lon=139.7000),
        # 5a. Missing coords, no corroborating address/website -> REJECT
        _wv_listing("Shadow Cafe", "eat"),
        # 5b. Missing coords WITH corroborating website -> MATCH
        _wv_listing("Gogyo Ramen", "eat", website="https://www.gogyo.jp/"),
        # 6. Ambiguous: two identical candidates equidistant -> REJECT
        _wv_listing("Ambiguous Inn", "sleep", lat=35.0100, lon=135.7600),
        # 8. Completely unmatched listing
        _wv_listing("Unmatched Shrine", "see", lat=35.0200, lon=135.7900),
    ]

    osm_items = [
        _osm_poi(
            "Kiyomizu-dera",
            ProviderCategory.ATTRACTIONS,
            101,
            lat=34.9950,
            lon=135.7851,
            address="1-294 Kiyomizu",
            hours="06:00-18:00",
        ),
        # Duplicate OSM node 101 (must be deduplicated)
        _osm_poi("Kiyomizu-dera", ProviderCategory.ATTRACTIONS, 101, lat=34.9950, lon=135.7851),
        _osm_poi("Far Temple", ProviderCategory.ATTRACTIONS, 102, lat=35.0200, lon=135.7500),
        _osm_poi("Gion House", ProviderCategory.ATTRACTIONS, 103, lat=35.0030, lon=135.7750),
        _osm_poi("Starbucks Shibuya", ProviderCategory.RESTAURANTS, 104, lat=35.6590, lon=139.7000),
        _osm_poi("Shadow Cafe", ProviderCategory.RESTAURANTS, 105, lat=35.0150, lon=135.7650),
        _osm_poi(
            "Gogyo Ramen",
            ProviderCategory.RESTAURANTS,
            106,
            lat=35.0067,
            lon=135.7611,
            website="https://gogyo.jp",
        ),
        _osm_poi("Ambiguous Inn", ProviderCategory.ACCOMMODATION, 107, lat=35.0101, lon=135.7600),
        _osm_poi("Ambiguous Inn", ProviderCategory.ACCOMMODATION, 108, lat=35.0101, lon=135.7600),
        _osm_poi("Extra Cafe", ProviderCategory.RESTAURANTS, 109, lat=35.0080, lon=135.7680),
    ]

    res = match_wikivoyage_and_osm(wv_items, osm_items)
    matched_names = {m.wikivoyage_item.title: m for m in res.matched}

    assert set(matched_names.keys()) == {"Kiyomizu-dera", "Gogyo Ramen"}
    assert matched_names["Kiyomizu-dera"].address == "1-294 Kiyomizu"
    assert matched_names["Kiyomizu-dera"].opening_hours == "06:00-18:00"
    assert matched_names["Kiyomizu-dera"].osm_url == "https://www.openstreetmap.org/node/101"
    # Backfilled missing coordinate on Gogyo Ramen via website corroboration
    assert matched_names["Gogyo Ramen"].latitude == pytest.approx(35.0067)
    assert res.rejected_ambiguous == 1

    unmatched_wv_names = {it.title for it in res.unmatched_wikivoyage}
    assert {
        "Far Temple",
        "Gion House",
        "Starbucks Shinjuku",
        "Shadow Cafe",
        "Ambiguous Inn",
        "Unmatched Shrine",
    } == unmatched_wv_names

    # Unmatched OSM items deduplicated (node 101 appeared twice, 109 remained unmatched)
    unmatched_osm_ids = {it.data["osm_id"] for it in res.unmatched_osm}
    assert 101 not in unmatched_osm_ids
    assert 109 in unmatched_osm_ids


# ---------------------------------------------------------------------------
# 4. ResearchExecutor + Assembly Integration & Failure Isolation Tests
# ---------------------------------------------------------------------------


async def test_executor_registers_osm_isolates_failure_and_merges_with_wikivoyage() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    # Disabled setting skips OSM registration
    disabled_exec = ResearchExecutor(
        settings=_make_settings(openstreetmap_enabled=False, wikivoyage_enabled=False),
        session_factory=session_factory,
        web=type(
            "_W",
            (),
            {"name": "tavily", "validate_configuration": lambda s: [], "aclose": lambda s: None},
        )(),  # type: ignore[arg-type]
        llm=type("_L", (), {"name": "fake", "model": "m", "aclose": lambda s: None})(),  # type: ignore[arg-type]
    )
    assert disabled_exec.provider_registry.get("openstreetmap") is None

    trip_id = uuid.uuid4()
    job_id = uuid.uuid4()
    reqs = TripRequirements(destination="Kyoto", duration_days=3)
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

    def wv_handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if "revisions" in params.get("prop", ""):
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": [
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
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": [{"title": "Kyoto", "fullurl": "https://en.wikivoyage.org/wiki/Kyoto"}]
                }
            },
        )

    def osm_handler(request: httpx.Request) -> httpx.Response:
        body = unquote_plus(request.read().decode("utf-8"))
        # Anchor coordinates derived from Wikivoyage Kyoto listings
        assert "around:5000," in body
        return _overpass_response(SAMPLE_OSM_ELEMENTS)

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
                        title="Kyoto Official Guide",
                        url="https://kyoto.travel/en",
                        content="Kyoto attractions.",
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
                update={"attractions": [], "restaurants": []}
            )
            return LLMCompletion(
                data=draft.model_dump(mode="json"),
                provider=self.name,
                model=self.model,
                usage=TokenUsage(input_tokens=50, output_tokens=50, total_tokens=100),
            )

        async def aclose(self) -> None:
            return None

    wv_client = httpx.AsyncClient(transport=httpx.MockTransport(wv_handler))
    osm_client = httpx.AsyncClient(transport=httpx.MockTransport(osm_handler))
    executor = ResearchExecutor(
        settings=_make_settings(),
        session_factory=session_factory,
        web=_FakeWeb(),
        llm=_FakeLLM(),
        providers=[
            WikivoyageTravelProvider(_make_settings(), client=wv_client),
            OpenStreetMapTravelProvider(_make_settings(), client=osm_client),
        ],
    )

    content = await executor.run(job_id, reqs)

    # Check OSM & Wikivoyage evidence rows persisted without schema changes
    async with session_factory() as session:
        rows = list(
            await session.scalars(select(ResearchEvidence).where(ResearchEvidence.job_id == job_id))
        )
    osm_rows = [r for r in rows if r.provider == "openstreetmap"]
    assert osm_rows
    assert all(r.verification == "estimated" for r in osm_rows)
    assert any(r.url == "https://www.openstreetmap.org/way/2001" for r in osm_rows)

    # Kiyomizu-dera matched & retains Wikivoyage + OSM provenance, never VERIFIED
    kiyomizu = next(a for a in content.attractions if a.name == "Kiyomizu-dera")
    assert kiyomizu.confidence_status is DataConfidence.ESTIMATED
    assert any("openstreetmap.org/way/2001" in u for u in kiyomizu.source_urls)

    # OSM website never fabricated into hotel booking listing_url or price
    granvia = next(h for h in content.accommodation.hotels if h.name == "Hotel Granvia Kyoto")
    assert granvia.confidence_status is DataConfidence.ESTIMATED
    assert granvia.listing_url != "https://www.openstreetmap.org/relation/2003"

    # Now verify OSM 503 failure does not fail the research job
    trip_id_fail = uuid.uuid4()
    job_id_fail = uuid.uuid4()
    async with session_factory() as session:
        session.add(
            Trip(
                id=trip_id_fail,
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=reqs.model_dump(mode="json"),
            )
        )
        session.add(
            ResearchJob(
                id=job_id_fail,
                trip_id=trip_id_fail,
                status=ResearchJobStatus.PROCESSING,
                requirements_snapshot=reqs.model_dump(mode="json"),
            )
        )
        await session.commit()

    failing_osm_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(503, text="overloaded"))
    )
    failing_exec = ResearchExecutor(
        settings=_make_settings(),
        session_factory=session_factory,
        web=_FakeWeb(),
        llm=_FakeLLM(),
        providers=[
            OpenStreetMapTravelProvider(_make_settings(), client=failing_osm_client),
        ],
    )
    ok_content = await failing_exec.run(job_id_fail, reqs)
    assert ok_content.destination == "Kyoto"

    # Verify assemble_research handles unmatched OSM hotel cleanly without inventing price
    draft_only = make_draft(destination="Kyoto").model_copy(
        update={
            "accommodation": make_draft(destination="Kyoto").accommodation.model_copy(
                update={"hotels": []}
            )
        }
    )
    osm_only_result = ProviderResult(
        provider_id="openstreetmap",
        category=ProviderCategory.ACCOMMODATION,
        status="ok",
        items=[
            _osm_poi(
                "Kyoto Machiya Stay",
                ProviderCategory.ACCOMMODATION,
                8801,
                lat=35.002,
                lon=135.772,
                website="https://machiya.example.com/stay",
            )
        ],
        source_url="https://www.openstreetmap.org/node/8801",
        retrieved_at=datetime.now(UTC) - timedelta(minutes=5),
        reliability=ReliabilityState.ESTIMATED,
    )
    assembled = assemble_research(
        draft_only,
        [],
        reqs,
        provider_results=[osm_only_result],
    )
    assert len(assembled.accommodation.hotels) == 1
    machiya = assembled.accommodation.hotels[0]
    assert machiya.price_per_night is None
    assert machiya.price_status is BookingPriceStatus.UNAVAILABLE
    assert machiya.listing_url is None
    assert all(s.verification is not VerificationStatus.VERIFIED for s in assembled.sources)

    await executor.aclose()
    await failing_exec.aclose()
    await wv_client.aclose()
    await osm_client.aclose()
    await failing_osm_client.aclose()
    await engine.dispose()


async def test_category_retry_uses_osm_for_attractions_and_skips_irrelevant_categories() -> None:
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
    reqs = TripRequirements(destination="Kyoto", duration_days=3)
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

    osm_queries: list[str] = []

    def osm_handler(request: httpx.Request) -> httpx.Response:
        osm_queries.append(unquote_plus(request.read().decode("utf-8")))
        return _overpass_response(SAMPLE_OSM_ELEMENTS[:2])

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
                        title="Kyoto Guide",
                        url="https://kyoto.travel/en",
                        content="Kyoto attractions and budget.",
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
            return LLMCompletion(
                data={
                    "attractions": [],
                    "local_experiences": [],
                    "day_trips": [],
                    "restaurants": [],
                },
                provider=self.name,
                model=self.model,
                usage=TokenUsage(input_tokens=20, output_tokens=20, total_tokens=40),
            )

        async def aclose(self) -> None:
            return None

    osm_client = httpx.AsyncClient(transport=httpx.MockTransport(osm_handler))
    executor = ResearchExecutor(
        settings=_make_settings(wikivoyage_enabled=False),
        session_factory=session_factory,
        web=_FakeWeb(),
        llm=_FakeLLM(),
        providers=[OpenStreetMapTravelProvider(_make_settings(), client=osm_client)],
    )
    active = assemble_research(make_draft(destination="Kyoto"), [], reqs)

    # Pricing retry should NOT trigger Overpass queries
    await executor.run_category_retry(
        job_id=job_id,
        requirements=reqs,
        target_category="pricing",
        active_content=active,
    )
    assert len(osm_queries) == 0

    # Attractions retry SHOULD call Overpass and merge OSM POIs deterministically
    retried = await executor.run_category_retry(
        job_id=job_id,
        requirements=reqs,
        target_category="attractions",
        active_content=active,
    )
    assert len(osm_queries) == 1
    assert any(a.name == "Kiyomizu-dera" for a in retried.attractions)

    await executor.aclose()
    await osm_client.aclose()
    await engine.dispose()
