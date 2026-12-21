from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.booking.flights import normalize_and_enrich_flights
from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
from planmytravel.ai.research.booking.trains import (
    build_train_search_queries,
    normalize_and_enrich_trains,
)
from planmytravel.ai.research.booking.transfers import normalize_and_enrich_transfers
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.engine import assemble_research
from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderRequest,
    ProviderResult,
)
from planmytravel.ai.research.queries import build_queries
from planmytravel.ai.research.transport_feasibility import (
    assess_corridor_feasibility,
    validate_and_normalize_route,
)
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.db.base import Base, utcnow
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.images import ImageEnricher
from planmytravel.repositories.research import ResearchJobRepository
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    BookingCategoryState,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetDraft,
    DataConfidence,
    FeasibilityStatus,
    ResearchSource,
    RouteSupportStatus,
    ScheduleStatus,
    SourceCategory,
    Transportation,
    TransportOption,
    TransportRouteOption,
    TransportSegment,
    VerificationStatus,
)
from planmytravel.services.research_execution import ResearchExecutor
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


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite://",
        direct_database_url="sqlite+aiosqlite://",
        groq_api_key=SecretStr("test-key"),
        llm_max_retries=0,
        tavily_max_results=3,
        research_evidence_max_chars=8_000,
        research_synthesis_max_completion_tokens=2_000,
        wikivoyage_enabled=False,
        openstreetmap_enabled=False,
    )


def _req(origin: str | None, destination: str, **overrides: Any) -> TripRequirements:
    payload: dict[str, Any] = {
        "departure_location": origin,
        "destination": destination,
        "duration_days": 5,
        "duration_nights": 4,
        "travel_dates": TravelDates(
            precision=TravelDatePrecision.EXACT,
            start_date=date(2027, 4, 10),
            end_date=date(2027, 4, 15),
        ),
        "travellers": 1,
        "rooms": 1,
        "budget": Budget(amount=100000, currency="INR", basis=BudgetBasis.TOTAL),
    }
    payload.update(overrides)
    return TripRequirements(**payload)


def _src(
    sid: str,
    *,
    category: SourceCategory = SourceCategory.GUIDE,
    verification: VerificationStatus = VerificationStatus.ESTIMATED,
    domain: str = "en.wikivoyage.org",
    url: str = "https://en.wikivoyage.org/wiki/Sample",
    days_old: int = 0,
) -> ResearchSource:
    return ResearchSource(
        id=sid,
        title="Travel Route Guide",
        url=url,
        domain=domain,
        category=category,
        confidence=0.85,
        verification=verification,
        retrieved_at=datetime.now(UTC) - timedelta(days=days_old),
        section="transportation",
    )


def test_new_delhi_to_bali_rejects_impossible_train_and_road_routes() -> None:
    req = _req("New Delhi", "Bali")
    brief = build_brief(req)
    settings = _settings()

    # Query generation never asks Tavily/IRCTC for Delhi -> Bali trains
    assert build_train_search_queries(brief, req, settings) == []
    queries = build_queries(brief, settings, requirements=req)
    assert not any(q.section == "trains" for q in queries)
    trans_q = next(q for q in queries if q.section == "transportation")
    assert "trains" not in trans_q.query.lower()
    assert "flights" in trans_q.query.lower()

    # Even if an LLM produces continuous Train and Bus routes Delhi -> Bali, they are dropped
    draft = make_draft(
        destination="Bali",
        transportation=Transportation(
            overview="Flights connect New Delhi and Bali.",
            options=[
                TransportOption(
                    mode="Train",
                    description="Take an express train directly from New Delhi to Bali.",
                ),
                TransportOption(
                    mode="Flight",
                    description="Connecting or direct flights from DEL to DPS.",
                ),
            ],
            routes=[
                TransportRouteOption(
                    mode="Train",
                    departure_location="New Delhi",
                    arrival_location="Bali",
                    operator="Hallucinated Rail",
                    duration_note="18h",
                    price_amount=3500.0,
                    price_currency="INR",
                ),
                TransportRouteOption(
                    mode="Bus",
                    departure_location="New Delhi",
                    arrival_location="Bali",
                ),
                TransportRouteOption(
                    mode="Flight",
                    departure_location="New Delhi",
                    arrival_location="Bali",
                    source_ids=["s_fl"],
                ),
            ],
        ),
    )
    sources = [
        _src(
            "s_fl",
            category=SourceCategory.TRANSPORT,
            domain="skyscanner.net",
            url="https://www.skyscanner.net/flights-del-dps",
        )
    ]
    evidence = [{"url": sources[0].url, "content": "Flights from New Delhi to Bali Denpasar."}]
    assembled = assemble_research(draft, sources, req, evidence=evidence)

    modes = [r.mode.lower() for r in assembled.transportation.routes]
    assert "train" not in modes
    assert "bus" not in modes
    assert "flight" in modes
    opt_modes = [o.mode.lower() for o in assembled.transportation.options]
    assert "train" not in opt_modes
    # Transfers must NOT invent a Bali Railway Station transfer
    assert not any(
        t.transfer_category == "railway_transfer" for t in assembled.transportation.transfers
    )
    direct_transfers, _ = normalize_and_enrich_transfers(
        [], day_trips=[], requirements=req, source_map={}, now=datetime.now(UTC)
    )
    assert all(t.transfer_category != "railway_transfer" for t in direct_transfers)
    train_status = next(c for c in assembled.category_statuses if c.category == "trains")
    assert train_status.status == BookingCategoryState.SKIPPED


def test_new_delhi_to_mumbai_retains_plausible_rail_and_road_without_false_verification() -> None:
    req = _req("New Delhi", "Mumbai")
    now = datetime.now(UTC)

    assert assess_corridor_feasibility("New Delhi", "Mumbai", mode="rail").status == (
        FeasibilityStatus.FEASIBLE
    )
    assert assess_corridor_feasibility("New Delhi", "Mumbai", mode="road").status == (
        FeasibilityStatus.FEASIBLE
    )

    trains, tr_status = normalize_and_enrich_trains([], requirements=req, source_map={}, now=now)
    assert len(trains) == 1
    assert trains[0].feasibility_status == FeasibilityStatus.FEASIBLE
    assert trains[0].route_support_status == RouteSupportStatus.UNAVAILABLE
    assert trains[0].schedule_status == ScheduleStatus.UNAVAILABLE
    assert trains[0].price_status == BookingPriceStatus.UNAVAILABLE
    assert trains[0].confidence_status == DataConfidence.UNKNOWN
    assert tr_status.status == BookingCategoryState.PARTIAL
    assert any(link.provider == "IRCTC" for link in trains[0].booking_links)


def test_tokyo_to_osaka_plausible_rail_without_irctc_or_fabricated_schedules() -> None:
    req = _req("Tokyo", "Osaka")
    brief = build_brief(req)
    settings = _settings()
    now = datetime.now(UTC)

    t_queries = build_train_search_queries(brief, req, settings)
    assert len(t_queries) == 1
    assert "irctc" not in t_queries[0][1].lower()

    trains, tr_status = normalize_and_enrich_trains([], requirements=req, source_map={}, now=now)
    assert len(trains) == 1
    assert trains[0].feasibility_status == FeasibilityStatus.FEASIBLE
    assert trains[0].route_support_status == RouteSupportStatus.UNAVAILABLE
    assert trains[0].schedule_status == ScheduleStatus.UNAVAILABLE
    assert trains[0].departure_time is None
    assert trains[0].operator is None
    assert not any(link.provider == "IRCTC" for link in trains[0].booking_links)
    assert tr_status.status == BookingCategoryState.PARTIAL


def test_london_to_paris_cross_channel_rail_is_feasible_and_road_needs_crossing() -> None:
    rail_feas = assess_corridor_feasibility("London", "Paris", mode="rail")
    road_feas = assess_corridor_feasibility("London", "Paris", mode="road")
    assert rail_feas.status == FeasibilityStatus.FEASIBLE
    assert road_feas.status == FeasibilityStatus.MULTIMODAL_REQUIRED

    req = _req("London", "Paris")
    now = datetime.now(UTC)
    src = _src(
        "s_euro",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="eurostar.com",
        url="https://www.eurostar.com/uk-en/train/london-to-paris",
    )
    trains, status = normalize_and_enrich_trains(
        [
            TransportRouteOption(
                mode="Train",
                departure_location="London",
                arrival_location="Paris",
                operator="Eurostar",
                source_ids=["s_euro"],
            )
        ],
        requirements=req,
        source_map={"s_euro": src},
        now=now,
    )
    assert status.status == BookingCategoryState.COMPLETED
    assert len(trains) == 1
    assert trains[0].feasibility_status == FeasibilityStatus.FEASIBLE
    assert trains[0].route_support_status == RouteSupportStatus.SUPPORTED
    # Still unavailable because no departure_time/arrival_time was sourced
    assert trains[0].schedule_status == ScheduleStatus.UNAVAILABLE
    assert not any(link.provider == "IRCTC" for link in trains[0].booking_links)


def test_delhi_to_leh_road_is_seasonal_and_rail_is_infeasible() -> None:
    rail_feas = assess_corridor_feasibility("Delhi", "Leh", mode="rail")
    road_feas = assess_corridor_feasibility("Delhi", "Leh", mode="road")
    air_feas = assess_corridor_feasibility("Delhi", "Leh", mode="flight")
    assert rail_feas.status == FeasibilityStatus.INFEASIBLE
    assert road_feas.status == FeasibilityStatus.SEASONAL_OR_CONDITIONAL
    assert air_feas.status == FeasibilityStatus.FEASIBLE


def test_plausible_guide_backed_route_is_not_marked_verified_or_schedule_verified() -> None:
    now = datetime.now(UTC)
    guide_src = _src(
        "s_wv",
        category=SourceCategory.GUIDE,
        verification=VerificationStatus.ESTIMATED,
        domain="en.wikivoyage.org",
        url="https://en.wikivoyage.org/wiki/Mumbai",
    )
    validated, drop = validate_and_normalize_route(
        TransportRouteOption(
            mode="Train",
            departure_location="New Delhi",
            arrival_location="Mumbai",
            operator="Western Railway",
            departure_time="16:30",
            arrival_time="08:30",
            source_ids=["s_wv"],
        ),
        default_origin="New Delhi",
        default_destination="Mumbai",
        source_map={"s_wv": guide_src},
        now=now,
        evidence=[{"url": guide_src.url, "content": "Overnight train from Delhi to Mumbai."}],
    )
    assert drop is None
    assert validated is not None
    assert validated.feasibility_status == FeasibilityStatus.FEASIBLE
    assert validated.route_support_status == RouteSupportStatus.SUPPORTED
    assert validated.schedule_status == ScheduleStatus.UNAVAILABLE
    assert validated.confidence_status == DataConfidence.ESTIMATED


def test_unknown_endpoints_yield_unknown_feasibility_never_confirmed() -> None:
    feas = assess_corridor_feasibility("Smallville", "Nowhereburg", mode="train")
    assert feas.status == FeasibilityStatus.UNKNOWN

    req = _req("Smallville", "Nowhereburg")
    now = datetime.now(UTC)
    trains, status = normalize_and_enrich_trains([], requirements=req, source_map={}, now=now)
    assert status.status == BookingCategoryState.PARTIAL
    assert trains[0].feasibility_status == FeasibilityStatus.UNKNOWN
    assert trains[0].route_support_status == RouteSupportStatus.UNAVAILABLE
    assert trains[0].schedule_status == ScheduleStatus.UNAVAILABLE
    assert trains[0].confidence_status == DataConfidence.UNKNOWN


def test_multimodal_journey_preserves_independent_segments_and_missing_prices() -> None:
    req = _req("New Delhi", "Bali")
    now = datetime.now(UTC)
    fl_src = _src(
        "s1",
        category=SourceCategory.TRANSPORT,
        verification=VerificationStatus.ESTIMATED,
        domain="sampleair.com",
        url="https://www.sampleair.com/routes/new-delhi-surabaya",
    )
    ferry_src = _src(
        "s2",
        category=SourceCategory.TRANSPORT,
        verification=VerificationStatus.ESTIMATED,
        domain="ferry.id",
        url="https://www.ferry.id/ketapang-gilimanuk",
    )
    bundle = BookingResearchOrchestrator.normalize_all(
        hotels=[],
        areas=[],
        routes=[
            TransportRouteOption(
                mode="Multimodal (Flight + Ferry)",
                departure_location="New Delhi",
                arrival_location="Bali",
                source_ids=["s1", "s2"],
                segments=[
                    TransportSegment(
                        origin="New Delhi",
                        destination="Surabaya",
                        mode="Flight",
                        operator="Sample Air",
                        duration_note="7h 30m",
                        price_amount=22000.0,
                        price_currency="INR",
                        source_ids=["s1"],
                    ),
                    TransportSegment(
                        origin="Ketapang (Java)",
                        destination="Gilimanuk (Bali)",
                        mode="Ferry",
                        duration_note="45m crossing",
                        transfer_details="Port shuttle from Banyuwangi",
                        source_ids=["s2"],
                    ),
                ],
            )
        ],
        transfers=[],
        day_trips=[],
        requirements=req,
        source_map={"s1": fl_src, "s2": ferry_src},
        evidence=[
            {
                "url": fl_src.url,
                "content": (
                    "Sample Air operates flights from New Delhi to Surabaya and onward to Bali "
                    "with an indicative fare of INR 22,000 and 7h 30m flight duration."
                ),
            },
            {
                "url": ferry_src.url,
                "content": (
                    "Ferries from Ketapang to Gilimanuk connect Java to Bali via ferry in 45m, "
                    "with Port shuttle from Banyuwangi."
                ),
            },
        ],
        now=now,
        enricher=ImageEnricher(allow_category_fallback=False),
    )
    mm = next(r for r in bundle.routes if "multimodal" in r.mode.lower())
    assert mm.feasibility_status == FeasibilityStatus.MULTIMODAL_REQUIRED
    assert len(mm.segments) == 2
    assert mm.segments[0].mode == "Flight"
    assert mm.segments[0].price_amount == 22000.0
    assert mm.segments[0].price_status == BookingPriceStatus.SOURCED_INDICATIVE
    assert mm.segments[1].mode == "Ferry"
    assert mm.segments[1].transfer_details == "Port shuttle from Banyuwangi"
    assert mm.segments[1].price_amount is None
    assert mm.segments[1].price_status == BookingPriceStatus.UNAVAILABLE
    assert mm.segments[1].schedule_status == ScheduleStatus.UNAVAILABLE


def test_unsupported_operators_durations_prices_and_urls_are_scrubbed() -> None:
    req = _req("New Delhi", "Mumbai")
    now = datetime.now(UTC)
    flights, fl_status = normalize_and_enrich_flights(
        [
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Mumbai",
                operator="Invented Airlines",
                origin_code="DEL",
                destination_code="BOM",
                departure_time="09:00",
                arrival_time="11:15",
                duration_note="2h 15m",
                price_amount=4999.0,
                price_currency="INR",
                listing_url="https://blog.example.com/fake-flight-deals",
                source_ids=[],
            )
        ],
        requirements=req,
        source_map={},
        now=now,
        evidence=[{"url": "https://tourism.example.com", "content": "Mumbai beaches guide."}],
    )
    assert fl_status.status == BookingCategoryState.PARTIAL
    assert len(flights) == 1
    cleaned = flights[0]
    assert cleaned.route_support_status == RouteSupportStatus.UNVERIFIED
    assert cleaned.schedule_status == ScheduleStatus.UNAVAILABLE
    assert cleaned.operator is None
    assert cleaned.departure_time is None
    assert cleaned.arrival_time is None
    assert cleaned.duration_note is None
    assert cleaned.price_amount is None
    assert cleaned.price_status == BookingPriceStatus.UNAVAILABLE
    assert cleaned.listing_url is None


class _FailingProvider:
    provider_id = "wikivoyage"
    supported_categories = frozenset({ProviderCategory.DESTINATION})

    def is_configured(self) -> bool:
        return True

    def validate_configuration(self) -> list[str]:
        return []

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        raise ProviderFailure(
            "Upstream unavailable",
            provider_id="wikivoyage",
            category=ProviderErrorCategory.UPSTREAM_ERROR,
        )

    async def aclose(self) -> None:
        return None


class _StubWeb:
    name = "tavily"

    async def search(self, *, query: str, max_results: int = 5, search_depth: str = "basic"):
        return WebSearchResponse(
            provider="tavily",
            query=query,
            retrieved_at=utcnow(),
            results=[
                WebResult(
                    title="New Delhi to Bali Flights",
                    url="https://www.skyscanner.net/del-dps",
                    content="Connecting flights connect New Delhi DEL and Denpasar DPS.",
                    score=0.9,
                )
            ],
        )

    async def aclose(self) -> None:
        return None


class _StubLLM:
    name = "groq"
    model = "openai/gpt-oss-120b"

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        if kwargs.get("operation") == "research_pricing_recovery":
            return LLMCompletion(
                data={"budget": {"currency": "INR", "total_estimate": 50000, "breakdown": []}},
                provider=self.name,
                model=self.model,
            )
        draft = make_draft(
            destination="Bali",
            transportation=Transportation(
                overview="Fly from New Delhi to Denpasar.",
                routes=[
                    TransportRouteOption(
                        mode="Train",
                        departure_location="New Delhi",
                        arrival_location="Bali",
                    )
                ],
            ),
            budget=BudgetDraft(
                currency="INR",
                breakdown=[
                    BudgetBreakdownItem(category="Food & Dining", amount=1500, scope="daily")
                ],
            ),
        )
        return LLMCompletion(
            data=draft.model_dump(mode="json"), provider=self.name, model=self.model
        )

    async def stream_text(self, **_: Any) -> Any:
        if False:
            yield ""

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_provider_failure_does_not_crash_research_and_preserves_stale_freshness_rule(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _req("New Delhi", "Bali")
    async with session_factory() as session:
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
        settings=_settings(),
        session_factory=session_factory,
        web=_StubWeb(),
        llm=_StubLLM(),
        providers=[_FailingProvider()],
    )
    content = await executor.run(job_id, req)
    assert not any("train" in r.mode.lower() for r in content.transportation.routes)
    assert any("flight" in r.mode.lower() for r in content.transportation.routes)

    # Freshness rule: >90 day official source becomes OUTDATED_POSSIBLE, never VERIFIED
    stale_official = _src(
        "s_old",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="eurostar.com",
        url="https://www.eurostar.com/uk-en",
        days_old=120,
    )
    stale_route, _ = validate_and_normalize_route(
        TransportRouteOption(
            mode="Train",
            departure_location="London",
            arrival_location="Paris",
            departure_time="08:01",
            arrival_time="11:30",
            source_ids=["s_old"],
        ),
        default_origin="London",
        default_destination="Paris",
        source_map={"s_old": stale_official},
        now=datetime.now(UTC),
    )
    assert stale_route is not None
    assert stale_route.confidence_status == DataConfidence.OUTDATED_POSSIBLE


def test_cross_border_mainland_corridors_are_unknown_without_documented_crossing() -> None:
    for origin, destination in [
        ("New Delhi", "Bangkok"),
        ("Seoul", "Paris"),
        ("New Delhi", "Dubai"),
        ("Paris", "Berlin"),
    ]:
        for mode in ("train", "bus"):
            assessment = assess_corridor_feasibility(origin, destination, mode=mode)
            assert assessment.status == FeasibilityStatus.UNKNOWN, (
                f"Expected UNKNOWN for {origin} -> {destination} ({mode}), got {assessment.status}"
            )

    # Documented fixed island crossings (Channel Tunnel / Johor Causeway) do not extend beyond
    # their specific bilateral partner countries.
    for origin, destination in [
        ("London", "New Delhi"),
        ("Singapore", "Paris"),
    ]:
        for mode in ("train", "bus"):
            assessment = assess_corridor_feasibility(origin, destination, mode=mode)
            assert assessment.status == FeasibilityStatus.INFEASIBLE, (
                f"Expected INFEASIBLE for {origin} -> {destination} ({mode}), "
                f"got {assessment.status}"
            )

    # Same-country land feasibility does not imply verified operating rail service
    leh = assess_corridor_feasibility("New Delhi", "Leh", mode="train")
    assert leh.status == FeasibilityStatus.INFEASIBLE
    leh_road = assess_corridor_feasibility("New Delhi", "Leh", mode="bus")
    assert leh_road.status == FeasibilityStatus.SEASONAL_OR_CONDITIONAL
    mumbai = assess_corridor_feasibility("New Delhi", "Mumbai", mode="train")
    assert mumbai.status == FeasibilityStatus.FEASIBLE
    assert "operating rail infrastructure" in mumbai.reason.lower()
    assert "require evidence" in mumbai.reason.lower()
    tokyo_osaka = assess_corridor_feasibility("Tokyo", "Osaka", mode="train")
    assert tokyo_osaka.status == FeasibilityStatus.FEASIBLE
    eurostar = assess_corridor_feasibility("London", "Paris", mode="train")
    assert eurostar.status == FeasibilityStatus.FEASIBLE


def test_official_source_without_corroborated_claims_scrubs_schedule_operator_price_and_id() -> (
    None
):
    now = datetime.now(UTC)
    src = _src(
        "s1",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="eurostar.com",
        url="https://www.eurostar.com/uk-en/train/london-to-paris",
    )
    route, removed = validate_and_normalize_route(
        TransportRouteOption(
            mode="Train",
            departure_location="London",
            arrival_location="Paris",
            operator="Eurostar",
            train_number="ES9014",
            departure_time="08:01",
            arrival_time="11:30",
            duration_note="2h 15m",
            stops=0,
            cabin_or_class="Standard Premier",
            price_amount=89.0,
            price_currency="EUR",
            price_note="From €89 one-way",
            schedule_status=ScheduleStatus.VERIFIED,
            source_ids=["s1"],
        ),
        default_origin="London",
        default_destination="Paris",
        source_map={"s1": src},
        evidence=[
            {
                "url": src.url,
                "content": (
                    "High-speed rail trains connect London and Paris across the Channel Tunnel."
                ),
            }
        ],
        now=now,
    )
    assert not removed
    assert route is not None
    assert route.route_support_status == RouteSupportStatus.SUPPORTED
    assert route.schedule_status == ScheduleStatus.UNAVAILABLE
    assert route.departure_time is None
    assert route.arrival_time is None
    assert route.operator is None
    assert route.train_number is None
    assert route.duration_note is None
    assert route.stops is None
    assert route.cabin_or_class is None
    assert route.price_amount is None
    assert route.price_currency is None
    assert route.price_note == "Fare not verified in retrieved sources."
    assert route.price_status == BookingPriceStatus.UNAVAILABLE
    assert route.confidence_status != DataConfidence.VERIFIED


def test_partial_claim_corroboration_keeps_backed_fields_and_scrubs_unbacked_fields() -> None:
    now = datetime.now(UTC)
    src = _src(
        "s1",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="eurostar.com",
        url="https://www.eurostar.com/uk-en/train/london-to-paris",
    )
    route, _ = validate_and_normalize_route(
        TransportRouteOption(
            mode="Train",
            departure_location="London",
            arrival_location="Paris",
            operator="Eurostar",
            train_number="ES9999",
            departure_time="08:01",
            arrival_time="11:30",
            duration_note="2h 15m",
            stops=0,
            price_amount=89.0,
            price_currency="EUR",
            schedule_status=ScheduleStatus.VERIFIED,
            source_ids=["s1"],
        ),
        default_origin="London",
        default_destination="Paris",
        source_map={"s1": src},
        evidence=[
            {
                "url": src.url,
                "content": (
                    "Eurostar rail service from London to Paris departs 08:01 and arrives 11:30 "
                    "(journey time 2 hours 15 minutes). Fares from €89."
                ),
            }
        ],
        now=now,
    )
    assert route is not None
    assert route.route_support_status == RouteSupportStatus.SUPPORTED
    assert route.schedule_status == ScheduleStatus.VERIFIED
    assert route.departure_time == "08:01"
    assert route.arrival_time == "11:30"
    assert route.operator == "Eurostar"
    assert route.duration_note == "2h 15m"
    assert route.price_amount == 89.0
    assert route.price_currency == "EUR"
    assert route.price_status == BookingPriceStatus.SOURCED_INDICATIVE
    assert route.train_number is None
    assert route.stops is None


def test_route_source_matching_rejects_wrong_route_and_hotel_booking_category() -> None:
    now = datetime.now(UTC)
    eurostar_src = _src(
        "s_lp",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="eurostar.com",
        url="https://www.eurostar.com/uk-en/train/london-to-paris",
    )
    wrong_route, _ = validate_and_normalize_route(
        TransportRouteOption(
            mode="Train",
            departure_location="Delhi",
            arrival_location="Mumbai",
            operator="Indian Railways",
            train_number="12952",
            departure_time="16:55",
            arrival_time="08:35",
            price_amount=2500.0,
            price_currency="INR",
            schedule_status=ScheduleStatus.VERIFIED,
            source_ids=["s_lp"],
        ),
        default_origin="Delhi",
        default_destination="Mumbai",
        source_map={"s_lp": eurostar_src},
        evidence=[
            {
                "url": eurostar_src.url,
                "content": (
                    "Eurostar train from London to Paris departs 08:01 arrives 11:30 for €89."
                ),
            }
        ],
        now=now,
    )
    assert wrong_route is not None
    assert wrong_route.route_support_status == RouteSupportStatus.UNVERIFIED
    assert wrong_route.schedule_status == ScheduleStatus.UNAVAILABLE
    assert wrong_route.price_amount is None
    assert wrong_route.operator is None
    assert wrong_route.train_number is None

    hotel_src = _src(
        "s_hotel",
        category=SourceCategory.BOOKING,
        verification=VerificationStatus.VERIFIED,
        domain="booking.com",
        url="https://www.booking.com/hotel/in/sample-mumbai.html",
    )
    hotel_on_train, _ = validate_and_normalize_route(
        TransportRouteOption(
            mode="Train",
            departure_location="Delhi",
            arrival_location="Mumbai",
            operator="Rajdhani Express",
            price_amount=2500.0,
            price_currency="INR",
            source_ids=["s_hotel"],
        ),
        default_origin="Delhi",
        default_destination="Mumbai",
        source_map={"s_hotel": hotel_src},
        evidence=[
            {
                "url": hotel_src.url,
                "content": (
                    "Hotel rooms in Mumbai for travellers from New Delhi, near the station. "
                    "Rates from INR 2,500 per night."
                ),
            }
        ],
        now=now,
    )
    assert hotel_on_train is not None
    assert hotel_on_train.route_support_status == RouteSupportStatus.UNVERIFIED
    assert hotel_on_train.price_amount is None
    assert hotel_on_train.operator is None


def test_empty_evidence_and_empty_snippet_remain_unverified() -> None:
    now = datetime.now(UTC)
    src = _src(
        "s1",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="irctc.co.in",
        url="https://www.irctc.co.in/nget/train-search",
    )
    for ev in ([], [{"url": src.url, "content": "   "}]):
        route, _ = validate_and_normalize_route(
            TransportRouteOption(
                mode="Train",
                departure_location="Delhi",
                arrival_location="Mumbai",
                operator="Rajdhani Express",
                train_number="12952",
                departure_time="16:55",
                arrival_time="08:35",
                duration_note="15h 40m",
                price_amount=2800.0,
                price_currency="INR",
                schedule_status=ScheduleStatus.VERIFIED,
                source_ids=["s1"],
            ),
            default_origin="Delhi",
            default_destination="Mumbai",
            source_map={"s1": src},
            evidence=ev,
            now=now,
        )
        assert route is not None
        assert route.route_support_status == RouteSupportStatus.UNVERIFIED
        assert route.schedule_status == ScheduleStatus.UNAVAILABLE
        assert route.price_status == BookingPriceStatus.UNAVAILABLE
        assert route.price_amount is None
        assert route.operator is None
        assert route.train_number is None
        assert route.departure_time is None
        assert route.arrival_time is None
        assert route.duration_note is None


def test_segment_level_claim_corroboration_scrubs_unbacked_segment_fields() -> None:
    now = datetime.now(UTC)
    src = _src(
        "s1",
        category=SourceCategory.OFFICIAL,
        verification=VerificationStatus.VERIFIED,
        domain="sampleair.com",
        url="https://www.sampleair.com/routes/delhi-bali",
    )
    route, _ = validate_and_normalize_route(
        TransportRouteOption(
            mode="Multimodal (Flight + Ferry)",
            departure_location="New Delhi",
            arrival_location="Bali",
            source_ids=["s1"],
            segments=[
                TransportSegment(
                    origin="New Delhi",
                    destination="Surabaya",
                    mode="Flight",
                    operator="Sample Air",
                    duration_note="7h 30m",
                    transfer_details="Fabricated private jet transfer",
                    price_amount=22000.0,
                    price_currency="INR",
                    schedule_status=ScheduleStatus.VERIFIED,
                    source_ids=["s1"],
                )
            ],
        ),
        default_origin="New Delhi",
        default_destination="Bali",
        source_map={"s1": src},
        evidence=[
            {
                "url": src.url,
                "content": (
                    "Sample Air flies between New Delhi and Surabaya connecting onwards to Bali."
                ),
            }
        ],
        now=now,
    )
    assert route is not None
    assert len(route.segments) == 1
    seg = route.segments[0]
    assert seg.operator == "Sample Air"
    assert seg.duration_note is None
    assert seg.transfer_details is None
    assert seg.price_amount is None
    assert seg.price_currency is None
    assert seg.price_status == BookingPriceStatus.UNAVAILABLE
    assert seg.schedule_status == ScheduleStatus.UNAVAILABLE
