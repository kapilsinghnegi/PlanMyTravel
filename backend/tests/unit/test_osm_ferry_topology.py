from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote_plus

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.providers import (
    OSM_ATTRIBUTION,
    OSM_LICENSE,
    FreshnessState,
    OpenStreetMapCache,
    OpenStreetMapTravelProvider,
    ReliabilityState,
    build_ferry_overpass_query,
    match_ferry_topology,
    parse_ferry_elements,
)
from planmytravel.ai.research.transport_feasibility import (
    assess_corridor_feasibility,
    validate_and_normalize_route,
)
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.db.base import Base
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import ResearchJobRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingPriceStatus,
    DataConfidence,
    FeasibilityStatus,
    ResearchSource,
    RouteSupportStatus,
    ScheduleStatus,
    SourceCategory,
    Transportation,
    TransportRouteOption,
    VerificationStatus,
)
from planmytravel.services.research_execution import ResearchExecutor
from tests.unit.test_research_engine import make_draft


def _settings(**overrides: Any) -> Settings:
    vals: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "tavily_api_key": SecretStr("tvly-test"),
        "groq_api_key": SecretStr("groq-test"),
        "openstreetmap_enabled": True,
        "openstreetmap_timeout_seconds": 5.0,
    }
    vals.update(overrides)
    return Settings(**vals)


KETAPANG_COORDS = (-8.1419, 114.3964)
GILIMANUK_COORDS = (-8.1636, 114.4369)


def _valid_ferry_elements() -> list[dict[str, Any]]:
    return [
        {
            "type": "relation",
            "id": 9001,
            "tags": {
                "route": "ferry",
                "name": "Ketapang - Gilimanuk Ferry",
                "ref": "KG-1",
                "from": "Ketapang",
                "to": "Gilimanuk",
                "foot": "yes",
                "motorcar": "yes",
                "oneway": "no",
            },
            "members": [
                {
                    "type": "way",
                    "ref": 8001,
                    "role": "",
                    "geometry": [
                        {"lat": -8.1420, "lon": 114.3970},
                        {"lat": -8.1520, "lon": 114.4150},
                        {"lat": -8.1630, "lon": 114.4360},
                    ],
                },
                {"type": "node", "ref": 7001, "role": "stop", "lat": -8.1420, "lon": 114.3970},
                {"type": "node", "ref": 7002, "role": "stop", "lat": -8.1630, "lon": 114.4360},
            ],
        },
        # Duplicate relation should be deduplicated
        {
            "type": "relation",
            "id": 9001,
            "tags": {"route": "ferry", "name": "Ketapang - Gilimanuk Ferry"},
            "members": [],
        },
        # Member way 8001 should not trigger false ambiguity against relation 9001
        {
            "type": "way",
            "id": 8001,
            "tags": {"route": "ferry"},
            "geometry": [
                {"lat": -8.1420, "lon": 114.3970},
                {"lat": -8.1630, "lon": 114.4360},
            ],
        },
        {
            "type": "node",
            "id": 7001,
            "lat": -8.1420,
            "lon": 114.3970,
            "tags": {"amenity": "ferry_terminal", "name": "Ketapang Port"},
        },
        {
            "type": "node",
            "id": 7002,
            "lat": -8.1630,
            "lon": 114.4360,
            "tags": {"amenity": "ferry_terminal", "name": "Gilimanuk Port"},
        },
    ]


def test_parse_ferry_elements_dedup_missing_names_and_invalid_geometry() -> None:
    elements = [
        *_valid_ferry_elements(),
        # Way with missing name/ref and invalid (0, 0) coordinate mixed with valid points
        {
            "type": "way",
            "id": 8002,
            "tags": {"route": "ferry", "oneway": "yes"},
            "geometry": [
                {"lat": 0.0, "lon": 0.0},
                {"lat": 999.0, "lon": 10.0},
                {"lat": -8.20, "lon": 114.50},
            ],
        },
        # Relation with incomplete members (no geometry, single endpoint)
        {
            "type": "relation",
            "id": 9002,
            "tags": {"route": "ferry"},
            "members": [{"type": "way", "ref": 9999, "role": ""}],
        },
    ]
    parsed = parse_ferry_elements(elements)
    rel_ids = [o.osm_id for o in parsed if o.object_kind == "ferry_route_relation"]
    assert rel_ids == [9001, 9002]
    rel_9001 = next(o for o in parsed if o.osm_id == 9001)
    assert rel_9001.name == "Ketapang - Gilimanuk Ferry"
    assert rel_9001.directionality == "bidirectional"
    assert rel_9001.carriage_tags == {"foot": "yes", "motorcar": "yes"}
    assert rel_9001.attribution == OSM_ATTRIBUTION
    assert rel_9001.license == OSM_LICENSE

    way_8002 = next(o for o in parsed if o.osm_id == 8002)
    assert way_8002.name is None
    assert way_8002.directionality == "oneway"
    assert len(way_8002.geometry) == 1
    assert way_8002.has_complete_geometry is False

    rel_9002 = next(o for o in parsed if o.osm_id == 9002)
    assert rel_9002.has_complete_geometry is False


def test_matching_supported_ambiguous_terminal_only_unrelated_and_oneway() -> None:
    now = datetime.now(UTC)
    parsed = parse_ferry_elements(_valid_ferry_elements())
    res = match_ferry_topology(
        parsed,
        origin="Ketapang",
        destination="Gilimanuk",
        origin_coords=KETAPANG_COORDS,
        destination_coords=GILIMANUK_COORDS,
        retrieved_at=now,
        freshness=FreshnessState.CURRENT,
    )
    assert res.status == "supported"
    assert res.topology_evidence_status == "mapped_route"
    assert len(res.matched_routes) == 1
    assert res.matched_routes[0].osm_id == 9001
    assert res.reliability == ReliabilityState.ESTIMATED

    # Nearby but unrelated destination does NOT match
    unrelated = match_ferry_topology(
        parsed,
        origin="Ketapang",
        destination="Surabaya",
        origin_coords=KETAPANG_COORDS,
        destination_coords=(-7.2575, 112.7521),
    )
    assert unrelated.status == "none"
    assert unrelated.matched_routes == []

    # Two terminals without a mapped connecting route -> terminal_only (never supported!)
    terminals_only = parse_ferry_elements(
        [
            {
                "type": "node",
                "id": 7101,
                "lat": -8.1420,
                "lon": 114.3970,
                "tags": {"amenity": "ferry_terminal", "name": "Ketapang Terminal"},
            },
            {
                "type": "node",
                "id": 7102,
                "lat": -8.1630,
                "lon": 114.4360,
                "tags": {"amenity": "ferry_terminal", "name": "Gilimanuk Terminal"},
            },
        ]
    )
    term_res = match_ferry_topology(
        terminals_only,
        origin="Ketapang",
        destination="Gilimanuk",
        origin_coords=KETAPANG_COORDS,
        destination_coords=GILIMANUK_COORDS,
    )
    assert term_res.status == "terminal_only"
    assert term_res.topology_evidence_status == "terminal_only"
    assert term_res.matched_routes == []

    # Multiple routes matching same corridor -> ambiguous
    multi = parse_ferry_elements(
        [
            {
                "type": "way",
                "id": 8101,
                "tags": {"route": "ferry", "name": "Ferry A"},
                "geometry": [
                    {"lat": -8.1420, "lon": 114.3970},
                    {"lat": -8.1630, "lon": 114.4360},
                ],
            },
            {
                "type": "way",
                "id": 8102,
                "tags": {"route": "ferry", "name": "Ferry B"},
                "geometry": [
                    {"lat": -8.1430, "lon": 114.3980},
                    {"lat": -8.1620, "lon": 114.4350},
                ],
            },
        ]
    )
    ambig = match_ferry_topology(
        multi,
        origin="Ketapang",
        destination="Gilimanuk",
        origin_coords=KETAPANG_COORDS,
        destination_coords=GILIMANUK_COORDS,
    )
    assert ambig.status == "ambiguous"
    assert len(ambig.matched_routes) == 2

    # Oneway route in reverse direction does not match
    oneway_only = parse_ferry_elements(
        [
            {
                "type": "way",
                "id": 8201,
                "tags": {"route": "ferry", "oneway": "yes", "from": "Ketapang", "to": "Gilimanuk"},
                "geometry": [
                    {"lat": -8.1420, "lon": 114.3970},
                    {"lat": -8.1630, "lon": 114.4360},
                ],
            }
        ]
    )
    rev = match_ferry_topology(
        oneway_only,
        origin="Gilimanuk",
        destination="Ketapang",
        origin_coords=GILIMANUK_COORDS,
        destination_coords=KETAPANG_COORDS,
    )
    assert rev.status == "none"

    # Incomplete route geometry -> insufficient
    inc_only = parse_ferry_elements(
        [
            {
                "type": "relation",
                "id": 9201,
                "tags": {"route": "ferry"},
                "members": [{"type": "way", "ref": 123, "role": ""}],
            }
        ]
    )
    inc = match_ferry_topology(inc_only, origin="Ketapang", destination="Gilimanuk")
    assert inc.status == "insufficient"


def test_feasibility_and_task_1_6_1_evidence_safeguards_with_ferry_topology() -> None:
    now = datetime.now(UTC)
    parsed = parse_ferry_elements(_valid_ferry_elements())
    topo = match_ferry_topology(
        parsed,
        origin="Ketapang",
        destination="Gilimanuk",
        origin_coords=KETAPANG_COORDS,
        destination_coords=GILIMANUK_COORDS,
        retrieved_at=now,
        freshness=FreshnessState.CURRENT,
    )

    # Water feasibility becomes SEASONAL_OR_CONDITIONAL (not unconditional FEASIBLE)
    water_feas = assess_corridor_feasibility(
        "Ketapang",
        "Gilimanuk",
        mode="ferry",
        ferry_topology=topo,
    )
    assert water_feas.status == FeasibilityStatus.SEASONAL_OR_CONDITIONAL
    assert "require external source verification" in water_feas.reason.lower()

    # Multimodal feasibility gets annotated without removing MULTIMODAL_REQUIRED
    mm_feas = assess_corridor_feasibility(
        "Jakarta",
        "Bali",
        mode="Multimodal (Flight + Ferry)",
        ferry_topology=topo,
    )
    assert mm_feas.status == FeasibilityStatus.MULTIMODAL_REQUIRED
    assert "mapped openstreetmap ferry topology" in mm_feas.reason.lower()

    # Absent topology does NOT declare Bali <-> Java ferry infeasible
    no_topo = match_ferry_topology([], origin="Java", destination="Bali")
    absent_feas = assess_corridor_feasibility(
        "Java",
        "Bali",
        mode="ferry",
        ferry_topology=no_topo,
    )
    assert absent_feas.status == FeasibilityStatus.SEASONAL_OR_CONDITIONAL

    # CRITICAL: OSM topology NEVER validates routes, schedules, fares, or operators in Task 1.6.1
    src = ResearchSource(
        id="s1",
        title="Unrelated guide",
        url="https://example.com/guide",
        domain="example.com",
        category=SourceCategory.GUIDE,
        verification=VerificationStatus.ESTIMATED,
        retrieved_at=now,
        section="transportation",
    )
    route, removed = validate_and_normalize_route(
        TransportRouteOption(
            mode="Ferry",
            departure_location="Ketapang",
            arrival_location="Gilimanuk",
            operator="Invented Ferry Co",
            departure_time="09:00",
            arrival_time="09:45",
            price_amount=15000.0,
            price_currency="IDR",
            schedule_status=ScheduleStatus.VERIFIED,
            source_ids=["s1"],
        ),
        default_origin="Ketapang",
        default_destination="Gilimanuk",
        source_map={"s1": src},
        evidence=[{"url": src.url, "content": "General island tourism information."}],
        now=now,
        ferry_topology=topo,
    )
    assert not removed
    assert route is not None
    assert route.route_support_status == RouteSupportStatus.UNVERIFIED
    assert route.schedule_status == ScheduleStatus.UNAVAILABLE
    assert route.price_status == BookingPriceStatus.UNAVAILABLE
    assert route.price_amount is None
    assert route.operator is None
    assert route.confidence_status == DataConfidence.UNKNOWN


@pytest.mark.asyncio
async def test_overpass_ferry_caching_stale_fallback_and_failures() -> None:
    calls = 0
    mode = "ok"

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if mode == "timeout":
            raise httpx.ReadTimeout("Overpass timeout")
        if mode == "429":
            return httpx.Response(429, headers={"Retry-After": "60"})
        if mode == "503":
            return httpx.Response(503, text="Overloaded")
        if mode == "bad_json":
            return httpx.Response(200, text="not-json")
        return httpx.Response(200, json={"version": 0.6, "elements": _valid_ferry_elements()})

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    cache = OpenStreetMapCache(ttl_seconds=60, max_entries=16)
    provider = OpenStreetMapTravelProvider(_settings(), cache=cache, client=client)
    try:
        # 1. Successful bounded query + cache hit
        r1 = await provider.fetch_ferry_topology(
            "Ketapang",
            "Gilimanuk",
            origin_coords=KETAPANG_COORDS,
            destination_coords=GILIMANUK_COORDS,
        )
        r2 = await provider.fetch_ferry_topology(
            "Ketapang",
            "Gilimanuk",
            origin_coords=KETAPANG_COORDS,
            destination_coords=GILIMANUK_COORDS,
        )
        assert r1.status == "supported"
        assert r2.status == "supported"
        assert calls == 1  # Cache hit

        # 2. Expire cache TTL and trigger Overpass failure -> preserves stale valid topology
        for entry in cache._entries.values():
            entry.expires_at = time.monotonic() - 10.0
        mode = "503"
        stale_res = await provider.fetch_ferry_topology(
            "Ketapang",
            "Gilimanuk",
            origin_coords=KETAPANG_COORDS,
            destination_coords=GILIMANUK_COORDS,
        )
        assert stale_res.status == "supported"
        assert stale_res.freshness == FreshnessState.STALE

        # 3. Uncached errors return unavailable cleanly without raising
        for err_mode in ("timeout", "429", "503", "bad_json"):
            mode = err_mode
            err_res = await provider.fetch_ferry_topology(
                "PortA",
                "PortB",
                origin_coords=(10.0, 20.0),
                destination_coords=(10.1, 20.1),
            )
            assert err_res.status == "unavailable"
            assert err_res.reliability == ReliabilityState.UNAVAILABLE
    finally:
        await client.aclose()

    # Unbounded query (missing coords and bbox) returns None safely
    assert build_ferry_overpass_query() is None


def test_ambiguous_terminal_only_insufficient_and_unavailable_feasibility_semantics() -> None:
    ambig_elements = [
        {
            "type": "way",
            "id": 8101,
            "tags": {"route": "ferry", "name": "Ferry A"},
            "geometry": [
                {"lat": -8.1420, "lon": 114.3970},
                {"lat": -8.1630, "lon": 114.4360},
            ],
        },
        {
            "type": "way",
            "id": 8102,
            "tags": {"route": "ferry", "name": "Ferry B"},
            "geometry": [
                {"lat": -8.1430, "lon": 114.3980},
                {"lat": -8.1620, "lon": 114.4350},
            ],
        },
    ]
    ambig_topo = match_ferry_topology(
        parse_ferry_elements(ambig_elements),
        origin="Ketapang",
        destination="Gilimanuk",
        origin_coords=KETAPANG_COORDS,
        destination_coords=GILIMANUK_COORDS,
    )
    assert ambig_topo.status == "ambiguous"

    # Ambiguous water corridor MUST remain UNKNOWN (not SEASONAL_OR_CONDITIONAL)
    ambig_feas = assess_corridor_feasibility(
        "Ketapang",
        "Gilimanuk",
        mode="ferry",
        ferry_topology=ambig_topo,
    )
    assert ambig_feas.status == FeasibilityStatus.UNKNOWN
    assert "ambiguous" in ambig_feas.reason.lower() or "multiple" in ambig_feas.reason.lower()

    # Multimodal with ambiguous topology must NOT describe the crossing as supported
    mm_ambig = assess_corridor_feasibility(
        "Jakarta",
        "Bali",
        mode="Multimodal (Flight + Ferry)",
        ferry_topology=ambig_topo,
    )
    assert mm_ambig.status == FeasibilityStatus.MULTIMODAL_REQUIRED
    assert "supports" not in mm_ambig.reason.lower()

    # terminal_only and insufficient -> UNKNOWN
    term_topo = match_ferry_topology(
        parse_ferry_elements(
            [
                {
                    "type": "node",
                    "id": 7101,
                    "lat": -8.1420,
                    "lon": 114.3970,
                    "tags": {"amenity": "ferry_terminal", "name": "Ketapang Terminal"},
                },
                {
                    "type": "node",
                    "id": 7102,
                    "lat": -8.1630,
                    "lon": 114.4360,
                    "tags": {"amenity": "ferry_terminal", "name": "Gilimanuk Terminal"},
                },
            ]
        ),
        origin="Ketapang",
        destination="Gilimanuk",
        origin_coords=KETAPANG_COORDS,
        destination_coords=GILIMANUK_COORDS,
    )
    assert (
        assess_corridor_feasibility(
            "Ketapang", "Gilimanuk", mode="ferry", ferry_topology=term_topo
        ).status
        == FeasibilityStatus.UNKNOWN
    )

    inc_topo = match_ferry_topology(
        parse_ferry_elements(
            [
                {
                    "type": "relation",
                    "id": 9201,
                    "tags": {"route": "ferry"},
                    "members": [{"type": "way", "ref": 123, "role": ""}],
                }
            ]
        ),
        origin="Ketapang",
        destination="Gilimanuk",
    )
    assert (
        assess_corridor_feasibility(
            "Ketapang", "Gilimanuk", mode="ferry", ferry_topology=inc_topo
        ).status
        == FeasibilityStatus.UNKNOWN
    )

    # unavailable topology does not penalize an independently established route
    unavail_topo = ambig_topo.model_copy(
        update={"status": "unavailable", "topology_evidence_status": "unavailable"}
    )
    assert (
        assess_corridor_feasibility(
            "Java", "Bali", mode="ferry", ferry_topology=unavail_topo
        ).status
        == FeasibilityStatus.SEASONAL_OR_CONDITIONAL
    )


@pytest_asyncio.fixture
async def ferry_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


class _StubWeb:
    name = "tavily_stub"

    def validate_configuration(self) -> list[str]:
        return []

    async def search(
        self,
        *,
        query: str,
        max_results: int = 5,
        search_depth: str | None = None,
    ) -> WebSearchResponse:
        return WebSearchResponse(
            query=query,
            provider="tavily",
            results=[
                WebResult(
                    title="Ferry Travel Guide",
                    url="https://en.wikivoyage.org/wiki/Gilimanuk",
                    content="Information about Gilimanuk harbour.",
                    score=0.8,
                )
            ],
            retrieved_at=datetime.now(UTC),
        )

    async def aclose(self) -> None:
        return None


class _StubDraftLLM:
    name = "groq"
    model = "openai/gpt-oss-120b"

    def __init__(self, routes: list[TransportRouteOption]) -> None:
        self._routes = routes

    def validate_configuration(self) -> list[str]:
        return []

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        if kwargs.get("operation") == "research_pricing_recovery":
            return LLMCompletion(
                data={"budget": {"currency": "INR", "total_estimate": 50000, "breakdown": []}},
                provider=self.name,
                model=self.model,
            )
        draft = make_draft(
            destination="Gilimanuk",
            transportation=Transportation(
                overview="Surface and ferry access.",
                routes=self._routes,
            ),
        )
        return LLMCompletion(
            data=draft.model_dump(mode="json"),
            provider=self.name,
            model=self.model,
        )


@pytest.mark.asyncio
async def test_executor_invokes_ferry_topology_reuses_provider_deduplicates(
    ferry_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ferry_queries: list[str] = []
    fail_overpass = False

    async def _handler(request: httpx.Request) -> httpx.Response:
        body = unquote_plus(request.content.decode("utf-8", errors="ignore"))
        if 'route"="ferry"' in body:
            ferry_queries.append(body)
            if fail_overpass:
                return httpx.Response(503, text="Overpass down")
            return httpx.Response(200, json={"version": 0.6, "elements": _valid_ferry_elements()})
        # Normal destination POI query returns Ketapang & Gilimanuk terminal coords
        return httpx.Response(
            200,
            json={
                "version": 0.6,
                "elements": [
                    {
                        "type": "node",
                        "id": 7001,
                        "lat": KETAPANG_COORDS[0],
                        "lon": KETAPANG_COORDS[1],
                        "tags": {"amenity": "ferry_terminal", "name": "Ketapang"},
                    },
                    {
                        "type": "node",
                        "id": 7002,
                        "lat": GILIMANUK_COORDS[0],
                        "lon": GILIMANUK_COORDS[1],
                        "tags": {"amenity": "ferry_terminal", "name": "Gilimanuk"},
                    },
                ],
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    osm_provider = OpenStreetMapTravelProvider(
        _settings(openstreetmap_cache_ttl_seconds=0),
        client=client,
    )
    req = TripRequirements(
        departure_location="Ketapang",
        destination="Gilimanuk",
        duration_days=3,
        travellers=1,
    )

    try:
        # 1. Two duplicate Ferry routes for the same corridor -> single fetch_ferry_topology call
        async with ferry_session_factory() as session:
            trip = Trip(
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=req.model_dump(mode="json"),
            )
            session.add(trip)
            await session.flush()
            job = await ResearchJobRepository(session).create(trip_id=trip.id, max_attempts=2)
            await session.commit()
            job_id = job.id

        executor = ResearchExecutor(
            settings=_settings(wikivoyage_enabled=False),
            session_factory=ferry_session_factory,
            web=_StubWeb(),
            llm=_StubDraftLLM(
                [
                    TransportRouteOption(
                        mode="Ferry",
                        departure_location="Ketapang",
                        arrival_location="Gilimanuk",
                        departure_time="08:00",
                        arrival_time="08:45",
                        price_amount=15000.0,
                        price_currency="IDR",
                        schedule_status=ScheduleStatus.VERIFIED,
                        source_ids=["s1"],
                    ),
                    TransportRouteOption(
                        mode="Ferry",
                        departure_location="Ketapang",
                        arrival_location="Gilimanuk",
                        source_ids=["s1"],
                    ),
                ]
            ),
            providers=[osm_provider],
        )
        assert executor.provider_registry.get("openstreetmap") is osm_provider

        content = await executor.run(job_id, req)
        assert len(ferry_queries) == 1  # Deduplicated across duplicate corridor routes
        ferry_routes = [r for r in content.transportation.routes if "ferry" in r.mode.lower()]
        assert len(ferry_routes) == 2
        # Topology reached feasibility, yet Task 1.6.1 safeguards kept route unverified
        assert ferry_routes[0].feasibility_status == FeasibilityStatus.SEASONAL_OR_CONDITIONAL
        assert ferry_routes[0].route_support_status == RouteSupportStatus.UNVERIFIED
        assert ferry_routes[0].schedule_status == ScheduleStatus.UNAVAILABLE
        assert ferry_routes[0].price_status == BookingPriceStatus.UNAVAILABLE
        assert ferry_routes[0].price_amount is None

        # 2. Non-water route (Train) triggers ZERO ferry topology lookups
        ferry_queries.clear()
        async with ferry_session_factory() as session:
            trip2 = Trip(
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=req.model_dump(mode="json"),
            )
            session.add(trip2)
            await session.flush()
            job2 = await ResearchJobRepository(session).create(trip_id=trip2.id, max_attempts=2)
            await session.commit()
            job2_id = job2.id
        executor_train = ResearchExecutor(
            settings=_settings(wikivoyage_enabled=False),
            session_factory=ferry_session_factory,
            web=_StubWeb(),
            llm=_StubDraftLLM(
                [
                    TransportRouteOption(
                        mode="Train",
                        departure_location="New Delhi",
                        arrival_location="Mumbai",
                        source_ids=["s1"],
                    )
                ]
            ),
            providers=[osm_provider],
        )
        await executor_train.run(job2_id, req)
        assert len(ferry_queries) == 0

        # 3. Missing origin coords -> ZERO unbounded queries; Overpass failure -> isolated
        ferry_queries.clear()
        fail_overpass = True
        req_no_coords = TripRequirements(
            departure_location="UnknownPort",
            destination="UnknownIsland",
            duration_days=3,
            travellers=1,
        )
        async with ferry_session_factory() as session:
            trip3 = Trip(
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=req_no_coords.model_dump(mode="json"),
            )
            session.add(trip3)
            await session.flush()
            job3 = await ResearchJobRepository(session).create(trip_id=trip3.id, max_attempts=2)
            await session.commit()
            job3_id = job3.id
        executor_fail = ResearchExecutor(
            settings=_settings(wikivoyage_enabled=False),
            session_factory=ferry_session_factory,
            web=_StubWeb(),
            llm=_StubDraftLLM(
                [
                    TransportRouteOption(
                        mode="Ferry",
                        departure_location="UnknownPort",
                        arrival_location="UnknownIsland",
                        source_ids=["s1"],
                    )
                ]
            ),
            providers=[osm_provider],
        )
        res_safe = await executor_fail.run(job3_id, req_no_coords)
        assert len(ferry_queries) == 0
        assert any("ferry" in r.mode.lower() for r in res_safe.transportation.routes)

        # 4. Overpass 503 failure with valid coords is isolated and does not break research
        async with ferry_session_factory() as session:
            trip4 = Trip(
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=req.model_dump(mode="json"),
            )
            session.add(trip4)
            await session.flush()
            job4 = await ResearchJobRepository(session).create(trip_id=trip4.id, max_attempts=2)
            await session.commit()
            job4_id = job4.id
        executor_503 = ResearchExecutor(
            settings=_settings(wikivoyage_enabled=False),
            session_factory=ferry_session_factory,
            web=_StubWeb(),
            llm=_StubDraftLLM(
                [
                    TransportRouteOption(
                        mode="Ferry",
                        departure_location="Ketapang",
                        arrival_location="Gilimanuk",
                        source_ids=["s1"],
                    )
                ]
            ),
            providers=[osm_provider],
        )
        res_503 = await executor_503.run(job4_id, req)
        assert any("ferry" in r.mode.lower() for r in res_503.transportation.routes)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_conservative_ferry_coordinate_resolution(
    ferry_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from planmytravel.ai.research.providers import (
        ProviderCategory,
        ProviderItem,
        ProviderResult,
    )
    from tests.unit.test_ourairports import SAMPLE_CSV

    executor = ResearchExecutor(
        settings=_settings(wikivoyage_enabled=False, openstreetmap_enabled=False),
        session_factory=ferry_session_factory,
        web=_StubWeb(),
        llm=_StubDraftLLM([]),
    )
    executor.airport_reference.load_csv_text(SAMPLE_CSV, retrieved_at=datetime.now(UTC))

    req = TripRequirements(
        departure_location="York",
        destination="Gilimanuk",
        duration_days=3,
        travellers=1,
    )

    # 1. Exact normalized match succeeds; substring collision ("York" vs "New York") is rejected
    provider_results = [
        ProviderResult(
            provider_id="openstreetmap",
            category=ProviderCategory.LOCAL_TRANSPORT,
            items=[
                ProviderItem(
                    title="New York",
                    data={"name": "New York", "latitude": 40.7128, "longitude": -74.0060},
                ),
                ProviderItem(
                    title="Ketapang",
                    data={"name": "Ketapang", "latitude": -8.1419, "longitude": 114.3964},
                ),
            ],
        )
    ]
    assert (
        executor._resolve_place_coordinates(
            "York",
            requirements=req,
            provider_results=provider_results,
        )
        is None
    )
    assert executor._resolve_place_coordinates(
        "  ketapang ",
        requirements=req,
        provider_results=provider_results,
    ) == (-8.1419, 114.3964)

    # 2. Multiple distinct geographic candidates for the same name -> unresolved (None)
    ambiguous_results = [
        ProviderResult(
            provider_id="openstreetmap",
            category=ProviderCategory.LOCAL_TRANSPORT,
            items=[
                ProviderItem(
                    title="Springfield",
                    data={"name": "Springfield", "latitude": 39.7817, "longitude": -89.6501},
                ),
                ProviderItem(
                    title="Springfield",
                    data={"name": "Springfield", "latitude": 42.1015, "longitude": -72.5898},
                ),
            ],
        )
    ]
    assert (
        executor._resolve_place_coordinates(
            "Springfield",
            requirements=req,
            provider_results=ambiguous_results,
        )
        is None
    )

    # 3. Airport coordinates are NOT used for a city endpoint ("Leh"),
    #    but ARE used when the endpoint explicitly identifies the airport ("IXL" or "... Airport")
    assert (
        executor._resolve_place_coordinates(
            "Leh",
            requirements=req,
            provider_results=[],
        )
        is None
    )
    ixl_coords = executor._resolve_place_coordinates(
        "IXL",
        requirements=req,
        provider_results=[],
    )
    assert ixl_coords == pytest.approx((34.1359, 77.5465))
    named_airport_coords = executor._resolve_place_coordinates(
        "Kushok Bakula Rimpochee Airport",
        requirements=req,
        provider_results=[],
    )
    assert named_airport_coords == pytest.approx((34.1359, 77.5465))
