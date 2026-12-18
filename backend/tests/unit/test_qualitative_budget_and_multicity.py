"""Regression tests for Task P0.5 — Qualitative Budgets & Multi-City Support.

Covers F-02, F-03, F-04, F-25, and F-37 including cross-feature flows.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from planmytravel.ai.graph.classifier import deterministic_classify_and_extract
from planmytravel.ai.research.booking.accommodation import build_accommodation_search_queries
from planmytravel.ai.research.booking.flights import build_flight_search_queries
from planmytravel.ai.research.booking.trains import build_train_search_queries
from planmytravel.ai.research.booking.transfers import build_transfer_search_queries
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderItem,
    ProviderResult,
)
from planmytravel.ai.research.providers.registry import ProviderFetchOutcome
from planmytravel.ai.research.queries import _budget_hint, build_queries
from planmytravel.core.config import Settings
from planmytravel.planning.geo.hierarchy import (
    ordered_destination_names,
    split_multi_destinations,
)
from planmytravel.planning.interfaces import AttractionCandidate, PlanningConstraints
from planmytravel.planning.scheduler import BalancedScheduleBuilder
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    BudgetPreference,
    RequirementsPatch,
    RequirementUpdate,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    Accommodation,
    BudgetEstimate,
    HotelOption,
    PracticalInfo,
    ResearchContent,
    Transportation,
    TransportRouteOption,
)
from planmytravel.services import requirements as req_service
from planmytravel.services.booking_service import BookingService
from planmytravel.services.research_execution import ResearchExecutor


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "wikivoyage_enabled": True,
        "openstreetmap_enabled": True,
    }
    values.update(overrides)
    return Settings(**values)


# ---------------------------------------------------------------------------
# F-02: Qualitative budget parsing, confirmation, persistence & brief
# ---------------------------------------------------------------------------


def test_parse_budget_text_qualitative_tiers_never_invent_amounts() -> None:
    mod = req_service.parse_budget_text("Moderate")
    assert mod is not None
    assert mod.preference == BudgetPreference.MODERATE
    assert mod.amount is None
    assert mod.currency is None

    low = req_service.parse_budget_text("low budget")
    assert low is not None
    assert low.preference == BudgetPreference.LOW
    assert low.amount is None

    high = req_service.parse_budget_text("High")
    assert high is not None
    assert high.preference == BudgetPreference.HIGH
    assert high.amount is None

    mod_inr = req_service.parse_budget_text("Moderate budget in INR")
    assert mod_inr is not None
    assert mod_inr.preference == BudgetPreference.MODERATE
    assert mod_inr.currency == "INR"
    assert mod_inr.amount is None

    assert req_service.parse_budget_text("Flexible") is None
    assert req_service.parse_budget_text("   ") is None
    assert req_service.parse_budget_text(None) is None


def test_qualitative_budget_domestic_and_international_confirmation() -> None:
    for dest in ("Jaipur", "Bangkok"):
        req = TripRequirements(
            destination=dest,
            departure_location="Delhi",
            duration_days=5,
            travellers=2,
            travel_dates=TravelDates(precision=TravelDatePrecision.FLEXIBLE, description="Flex"),
            budget=req_service.parse_budget_text("Moderate"),
        )
        assert req_service.missing_required_fields(req) == []
        assert req_service.is_complete(req) is True
        assert req_service.format_budget(req.budget) == "Moderate"

        brief = build_brief(req)
        assert brief.budget is not None
        assert brief.budget["preference"] == "moderate"
        assert brief.budget["amount"] is None
        assert _budget_hint(brief) == "for a moderate budget"

        # Round-trip JSON reconstruction preserves qualitative preference.
        reconstructed = TripRequirements.model_validate(req.model_dump(mode="json"))
        assert reconstructed.budget is not None
        assert reconstructed.budget.preference == BudgetPreference.MODERATE
        assert reconstructed.budget.amount is None


def test_apply_patch_preserves_moderate_and_switches_cleanly() -> None:
    current = TripRequirements(destination="Jaipur", duration_days=4)
    patched = req_service.apply_patch(current, RequirementsPatch(budget="Moderate"))
    assert patched.budget is not None
    assert patched.budget.preference == BudgetPreference.MODERATE
    assert patched.budget.amount is None

    # Switching from qualitative to explicit numeric clears stale preference.
    switched_num = req_service.merge_requirements(
        patched,
        RequirementUpdate(budget=Budget(amount=50000, currency="INR", basis=BudgetBasis.TOTAL)),
    )
    assert switched_num.budget is not None
    assert switched_num.budget.amount == 50000
    assert switched_num.budget.currency == "INR"
    assert switched_num.budget.preference is None

    # Switching from numeric to qualitative clears stale amount.
    switched_qual = req_service.merge_requirements(
        switched_num,
        RequirementUpdate(budget=Budget(preference=BudgetPreference.LOW)),
    )
    assert switched_qual.budget is not None
    assert switched_qual.budget.preference == BudgetPreference.LOW
    assert switched_qual.budget.amount is None


def test_classifier_recognizes_moderate_budget() -> None:
    current = TripRequirements(destination="Jaipur")
    analysis = deterministic_classify_and_extract(
        "Moderate budget",
        current=current,
        has_active_research=False,
        has_active_itinerary=False,
    )
    assert analysis.requirements_patch.budget is not None
    assert analysis.requirements_patch.budget.preference == BudgetPreference.MODERATE
    assert analysis.requirements_patch.budget.amount is None


# ---------------------------------------------------------------------------
# F-37: THB fallback currency parsing & conservative inference
# ---------------------------------------------------------------------------


def test_currency_parsing_thb_and_major_currencies() -> None:
    thb_code = req_service.parse_budget_text("THB 25,000")
    assert thb_code is not None
    assert thb_code.currency == "THB"
    assert thb_code.amount == 25000.0

    thb_sym = req_service.parse_budget_text("฿15,000 total")
    assert thb_sym is not None
    assert thb_sym.currency == "THB"
    assert thb_sym.amount == 15000.0
    assert thb_sym.basis == BudgetBasis.TOTAL

    thb_word = req_service.parse_budget_text("25000 baht")
    assert thb_word is not None
    assert thb_word.currency == "THB"
    assert thb_word.amount == 25000.0

    assert req_service._format_amount(25000, "THB") == "฿25,000"

    usd = req_service.parse_budget_text("USD 1,200")
    assert usd is not None and usd.currency == "USD" and usd.amount == 1200.0

    inr = req_service.parse_budget_text("₹50,000")
    assert inr is not None and inr.currency == "INR" and inr.amount == 50000.0

    eur = req_service.parse_budget_text("€800")
    assert eur is not None and eur.currency == "EUR" and eur.amount == 800.0

    sgd = req_service.parse_budget_text("S$500")
    assert sgd is not None and sgd.currency == "SGD" and sgd.amount == 500.0

    # Ambiguous English word "try" must NOT be guessed as Turkish Lira (TRY).
    ambig = req_service.parse_budget_text("Try 5000")
    assert ambig is not None
    assert ambig.amount == 5000.0
    assert ambig.currency is None


# ---------------------------------------------------------------------------
# F-25: Structured confirmed destinations & comma-separated parsing
# ---------------------------------------------------------------------------


def test_split_multi_destinations_and_ordered_names() -> None:
    comma_pair = split_multi_destinations("Jaipur, Udaipur")
    assert [loc.name for loc in comma_pair] == ["Jaipur", "Udaipur"]
    assert all(loc.location_type == "city" for loc in comma_pair)

    and_pair = split_multi_destinations("Jaipur and Udaipur")
    assert [loc.name for loc in and_pair] == ["Jaipur", "Udaipur"]

    trailing_country = split_multi_destinations("Tokyo, Kyoto, Osaka, Japan")
    assert [loc.name for loc in trailing_country] == ["Tokyo", "Kyoto", "Osaka"]
    assert all(loc.country_code == "JP" for loc in trailing_country)

    multi_word = split_multi_destinations("New Delhi")
    assert [loc.name for loc in multi_word] == ["New Delhi"]

    city_country = split_multi_destinations("Paris, France")
    assert len(city_country) == 1
    assert city_country[0].name == "Paris"
    assert city_country[0].country_code == "FR"

    locality_city = split_multi_destinations("Shinjuku, Tokyo, Japan")
    assert len(locality_city) == 1
    assert locality_city[0].location_type == "locality"
    assert locality_city[0].city == "Tokyo"

    assert ordered_destination_names("") == []
    assert ordered_destination_names(None) == []


def test_confirmed_destinations_flow_through_merge_and_brief() -> None:
    merged = req_service.merge_requirements(
        TripRequirements(),
        RequirementUpdate(destination="Jaipur and Udaipur"),
    )
    assert merged.confirmed_destinations == ["Jaipur", "Udaipur"]

    brief = build_brief(merged)
    assert brief.confirmed_destinations == ["Jaipur", "Udaipur"]

    # Explicit confirmed_destinations are preserved verbatim on update.
    explicit = req_service.merge_requirements(
        merged,
        RequirementUpdate(confirmed_destinations=["Udaipur", "Jaipur"]),
    )
    assert explicit.confirmed_destinations == ["Udaipur", "Jaipur"]


# ---------------------------------------------------------------------------
# F-03: Multi-city research queries & structured provider lookups
# ---------------------------------------------------------------------------


def test_multi_city_queries_use_individual_cities_and_intercity_leg() -> None:
    settings = _settings()
    req = TripRequirements(
        destination="Jaipur and Udaipur",
        confirmed_destinations=["Jaipur", "Udaipur"],
        departure_location="Delhi",
        duration_days=7,
        travellers=2,
        budget=Budget(preference=BudgetPreference.MODERATE),
    )
    brief = build_brief(req)

    all_queries = build_queries(brief, settings, requirements=req)
    acc_queries = build_accommodation_search_queries(brief, req, settings)
    flight_queries = build_flight_search_queries(brief, req, settings)
    train_queries = build_train_search_queries(brief, req, settings)
    transfer_queries = build_transfer_search_queries(brief, req, settings)

    assert any("Jaipur" in q and "Jaipur and Udaipur" not in q for _, q in acc_queries)
    assert any("Udaipur" in q and "Jaipur and Udaipur" not in q for _, q in acc_queries)
    assert len(flight_queries) == 1
    assert "Delhi to Jaipur" in flight_queries[0][1]
    assert "Jaipur and Udaipur" not in flight_queries[0][1]
    assert any("Delhi to Jaipur" in q for _, q in train_queries)
    assert any("Jaipur to Udaipur" in q for _, q in train_queries)
    assert any("Jaipur" in q and "Udaipur" not in q for _, q in transfer_queries)
    assert any("Udaipur" in q and "Jaipur" not in q for _, q in transfer_queries)
    assert any(q.section == "attractions" and "Jaipur" in q.query for q in all_queries)
    assert any(q.section == "attractions" and "Udaipur" in q.query for q in all_queries)


@pytest.mark.asyncio
async def test_collect_structured_providers_queries_each_city_separately() -> None:
    calls: list[tuple[str, str]] = []

    class _StubProvider:
        def __init__(self, provider_id: str) -> None:
            self.provider_id = provider_id
            self.supported_categories = frozenset({ProviderCategory.DESTINATION})

        def is_configured(self) -> bool:
            return True

        async def fetch(self, request: Any) -> ProviderResult:
            calls.append((self.provider_id, request.destination))
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                items=[
                    ProviderItem(
                        title=f"Guide for {request.destination}",
                        data={"name": request.destination},
                    )
                ],
            )

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=AsyncMock(),
        web=AsyncMock(),
        llm=AsyncMock(),
        providers=[_StubProvider("wikivoyage"), _StubProvider("openstreetmap")],  # type: ignore[list-item]
    )
    executor._should_auto_collect = lambda _pid: True  # type: ignore[method-assign]

    collected: list[ProviderResult] = []

    async def _fake_collect(
        _job_id: Any,
        provider_id: str,
        request: Any,
        **_kwargs: Any,
    ) -> Any:
        prov = executor.provider_registry.get(provider_id)
        assert prov is not None
        res = await prov.fetch(request)
        collected.append(res)
        return ProviderFetchOutcome(provider_id=provider_id, result=res)

    executor.collect_provider_evidence = _fake_collect  # type: ignore[method-assign]
    results = await executor._collect_structured_providers(
        uuid.uuid4(),
        destination="Jaipur and Udaipur",
        confirmed_destinations=["Jaipur", "Udaipur"],
        target_category="destination",
    )

    assert calls == [
        ("wikivoyage", "Jaipur"),
        ("openstreetmap", "Jaipur"),
        ("wikivoyage", "Udaipur"),
        ("openstreetmap", "Udaipur"),
    ]
    assert len(results) == 4
    assert all(
        item.data.get("destination_city") in {"Jaipur", "Udaipur"}
        for r in results
        for item in r.items
    )


# ---------------------------------------------------------------------------
# F-04: Multi-city itinerary grouping, transit, accommodation & booking sync
# ---------------------------------------------------------------------------


def test_multi_city_itinerary_contiguous_blocks_and_honest_transfer() -> None:
    builder = BalancedScheduleBuilder()
    candidates = [
        AttractionCandidate(
            id="j1",
            name="Hawa Mahal",
            category="landmark",
            description="Iconic palace in Jaipur.",
            location_name="Jaipur",
            geographic_zone="Old City, Jaipur",
        ),
        AttractionCandidate(
            id="j2",
            name="Amber Fort",
            category="fort",
            description="Hilltop fort in Jaipur.",
            location_name="Jaipur",
            geographic_zone="Amer, Jaipur",
        ),
        AttractionCandidate(
            id="u1",
            name="City Palace Udaipur",
            category="palace",
            description="Lakefront palace in Udaipur.",
            location_name="Udaipur",
            geographic_zone="Old City, Udaipur",
        ),
        AttractionCandidate(
            id="u2",
            name="Lake Pichola",
            category="lake",
            description="Scenic lake in Udaipur.",
            location_name="Udaipur",
            geographic_zone="Lake Pichola, Udaipur",
        ),
    ]
    constraints = PlanningConstraints(
        days_count=7,
        destination="Jaipur and Udaipur",
        confirmed_destinations=["Jaipur", "Udaipur"],
        departure_location="Delhi",
        budget_currency="INR",
        accommodations=[
            {"id": "hj", "name": "Jaipur Heritage Stay", "city": "Jaipur"},
            {"id": "hu", "name": "Udaipur Lake Inn", "city": "Udaipur"},
        ],
    )

    plan = builder.build_full_plan(candidates, constraints)
    assert len(plan.days) == 7
    assert plan.metadata["multi_city"] is True
    assert plan.metadata["confirmed_destinations"] == ["Jaipur", "Udaipur"]

    # Contiguous city blocks: all Jaipur days come strictly before all Udaipur days.
    day_cities = [d.activities[0].metadata["destination_city"] for d in plan.days]
    first_udaipur = day_cities.index("Udaipur")
    assert first_udaipur >= 1
    assert all(c == "Jaipur" for c in day_cities[:first_udaipur])
    assert all(c == "Udaipur" for c in day_cities[first_udaipur:])

    # Transition day has explicit honest transfer without fabricated schedule/fare/duration.
    transition_day = plan.days[first_udaipur]
    transfer = transition_day.activities[0]
    assert transfer.title == "Transfer from Jaipur to Udaipur"
    assert transfer.activity_type == "transport"
    assert transfer.metadata["is_intercity_transfer"] is True
    assert transfer.metadata["verification_required"] is True
    assert transfer.cost_amount is None
    assert transfer.duration_minutes is None

    # No combined literal "Jaipur and Udaipur" fallback zone.
    assert all("Jaipur and Udaipur" not in (d.geographic_zone or "") for d in plan.days)

    # Short duration warns instead of silently dropping cities.
    short_plan = builder.build_full_plan(
        candidates,
        PlanningConstraints(
            days_count=1,
            destination="Jaipur and Udaipur",
            confirmed_destinations=["Jaipur", "Udaipur"],
            budget_currency="INR",
        ),
    )
    assert "planning_warnings" in short_plan.metadata
    assert "Udaipur" in short_plan.metadata["planning_warnings"][0]


def test_booking_service_emits_per_city_stays_on_multi_city_trip() -> None:
    svc = BookingService(session=AsyncMock(), settings=_settings())
    req = TripRequirements(
        destination="Jaipur and Udaipur",
        confirmed_destinations=["Jaipur", "Udaipur"],
        departure_location="Delhi",
        duration_days=6,
        travellers=2,
        budget=Budget(preference=BudgetPreference.MODERATE),
    )
    content = ResearchContent(
        destination="Jaipur and Udaipur",
        overview="Twin city trip in Rajasthan.",
        accommodation=Accommodation(
            overview="Heritage and lakefront stays across Jaipur and Udaipur.",
            hotels=[
                HotelOption(
                    id="h-jaipur",
                    name="Jaipur Haveli",
                    area="Old City, Jaipur",
                    description="Heritage stay in Jaipur.",
                    price_per_night=4000,
                    currency="INR",
                )
            ],
        ),
        transportation=Transportation(
            overview="Flights to Jaipur.",
            routes=[
                TransportRouteOption(
                    mode="flight",
                    departure_location="Delhi",
                    arrival_location="Jaipur",
                )
            ],
        ),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(currency="INR"),
        last_researched_at=datetime.now(UTC),
    )

    candidates = svc._derive_candidates(
        requirements=req,
        content=content,
        itinerary=None,
        attraction_selections={},
        now=datetime.now(UTC),
    )
    keys = {c.sync_key for c in candidates}
    assert "accommodation:jaipur" in keys
    assert "accommodation:udaipur" in keys
    assert "accommodation:primary" not in keys

    udaipur_stay = next(c for c in candidates if c.sync_key == "accommodation:udaipur")
    assert udaipur_stay.source_accommodation_id is None
    assert "Udaipur" in udaipur_stay.title

    flight_cand = next(c for c in candidates if c.category.value == "flights")
    assert "Jaipur and Udaipur" not in flight_cand.title
    assert "Delhi to Jaipur" in flight_cand.title


def test_orchestrator_normalize_all_uses_primary_city_for_multicity_surface_routes() -> None:
    from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
    from planmytravel.planning.images import ImageEnricher

    req = TripRequirements(
        destination="Jaipur and Udaipur",
        confirmed_destinations=["Jaipur", "Udaipur"],
        departure_location="Delhi",
        duration_days=7,
        travellers=2,
        budget=Budget(preference=BudgetPreference.MODERATE),
    )
    bundle = BookingResearchOrchestrator.normalize_all(
        hotels=[],
        areas=[],
        routes=[
            TransportRouteOption(
                mode="bus",
                departure_location="Delhi",
                arrival_location=None,
            )
        ],
        transfers=[],
        day_trips=[],
        requirements=req,
        source_map={},
        evidence=[],
        now=datetime.now(UTC),
        enricher=ImageEnricher(allow_category_fallback=False),
    )
    bus_routes = [r for r in bundle.routes if r.mode.lower() == "bus"]
    assert len(bus_routes) == 1
    assert bus_routes[0].arrival_location == "Jaipur"
    assert "Jaipur and Udaipur" not in (bus_routes[0].arrival_location or "")
