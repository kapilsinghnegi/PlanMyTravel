from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fpdf.enums import XPos
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.booking.accommodation_pricing import (
    AccommodationTier,
    _pick_recommended_tier,
)
from planmytravel.ai.research.engine import apply_booking_selection, assemble_research
from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.models.booking import BookingCategory, BookingStatus, TripBooking
from planmytravel.models.itinerary import ItineraryStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.budget import (
    BudgetAggregationService,
    BudgetLineItem,
    CanonicalBudgetCategory,
    SoftBudgetOptimizer,
)
from planmytravel.planning.interfaces import (
    ItineraryPlan,
    PlannedDay,
    PlanningConstraints,
    ScheduledActivity,
)
from planmytravel.planning.money import (
    FXRate,
    FXRateTable,
    parse_monetary_text,
    resolve_explicit_or_parsed_money,
)
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    Accommodation,
    AccommodationArea,
    AccommodationTierSummary,
    Attraction,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetDraft,
    BudgetFitStatus,
    DataConfidence,
    HotelOption,
    PracticalInfo,
    PriceScope,
    ResearchDraft,
    ResearchSource,
    RestaurantRecommendation,
    SourceCategory,
    Transportation,
    TransportRouteOption,
    VerificationStatus,
)
from planmytravel.schemas.sharing import (
    SharedBudgetBreakdownItem,
    SharedItinerary,
    SharedItineraryBudgetSummary,
    SharedResearchBudgetSummary,
    SharedTripOverview,
    SharedTripResponse,
)
from planmytravel.services.booking_service import BookingService
from planmytravel.services.fx_service import FrankfurterFXProvider, FXConversionService
from planmytravel.services.pdf_export_service import render_trip_pdf_bytes

_ = XPos  # keep fpdf import check explicit when testing PDF rendering


class _StubFXProvider:
    def __init__(
        self, rates: dict[tuple[str, str], FXRate] | None = None, delay: float = 0.0
    ) -> None:
        self.rates = rates or {}
        self.delay = delay
        self.calls: list[tuple[str, str]] = []

    async def get_rate(self, base_currency: str, quote_currency: str) -> FXRate | None:
        self.calls.append((base_currency.upper(), quote_currency.upper()))
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        return self.rates.get((base_currency.upper(), quote_currency.upper()))


# ---------------------------------------------------------------------------
# 1. Deterministic monetary parser & currency ambiguity tests
# ---------------------------------------------------------------------------


def test_parse_monetary_text_extracts_explicit_currencies_and_ranges() -> None:
    res_jpy = parse_monetary_text("1-Day Passport: ¥7,900", context_text="Tokyo, Japan")
    assert res_jpy.amount == Decimal("7900")
    assert res_jpy.currency == "JPY"
    assert not res_jpy.is_ambiguous

    res_jpy_range = parse_monetary_text("¥7,900\u2013¥9,000", context_text="Tokyo")
    assert res_jpy_range.amount_min == Decimal("7900")
    assert res_jpy_range.amount_max == Decimal("9000")
    assert res_jpy_range.amount == Decimal("8450")
    assert res_jpy_range.currency == "JPY"

    res_inr = parse_monetary_text("₹1,500 per person")
    assert res_inr.amount == Decimal("1500")
    assert res_inr.currency == "INR"

    res_usd = parse_monetary_text("USD 120")
    assert res_usd.amount == Decimal("120")
    assert res_usd.currency == "USD"

    res_eur = parse_monetary_text("From €45")
    assert res_eur.amount == Decimal("45")
    assert res_eur.currency == "EUR"
    assert res_eur.is_starting_price is True

    res_thb = parse_monetary_text("1.5k THB")
    assert res_thb.amount == Decimal("1500")
    assert res_thb.currency == "THB"

    res_lakh = parse_monetary_text("₹1.5 lakh total")
    assert res_lakh.amount == Decimal("150000")
    assert res_lakh.currency == "INR"


def test_parse_monetary_text_rejects_durations_tiers_and_ambiguous_symbols() -> None:
    assert parse_monetary_text("1 hour guided tour").amount is None
    assert parse_monetary_text("1 night stay").amount is None
    assert parse_monetary_text("Tier 1 accommodation").amount is None
    assert parse_monetary_text("1500").amount is None
    assert parse_monetary_text("").amount is None

    ambig_dollar = parse_monetary_text("$120")
    assert ambig_dollar.amount is None
    assert ambig_dollar.currency is None
    assert ambig_dollar.is_ambiguous is True

    ambig_yen = parse_monetary_text("¥7,900")
    assert ambig_yen.amount is None
    assert ambig_yen.is_ambiguous is True

    us_dollar = parse_monetary_text("$120", context_text="New York, USA")
    assert us_dollar.amount == Decimal("120")
    assert us_dollar.currency == "USD"

    cny = parse_monetary_text("¥300", context_text="Beijing, China")
    assert cny.amount == Decimal("300")
    assert cny.currency == "CNY"


def test_resolve_explicit_or_parsed_money_never_relabels_with_foreign_trip_currency() -> None:
    # Bare "$120" with no US context must NOT become INR 120
    res = resolve_explicit_or_parsed_money(
        explicit_amount=None,
        explicit_currency=None,
        note="$120",
        context_text="Tokyo, Japan",
        context_currency=None,
    )
    assert res.amount is None
    assert res.currency != "INR"

    # Explicit amount without currency with "1-Day Passport: ¥7,900" gets JPY, never 1 INR
    passport = resolve_explicit_or_parsed_money(
        explicit_amount=1.0,
        explicit_currency=None,
        note="1-Day Passport: ¥7,900",
        context_text="Tokyo DisneySea, Japan",
        context_currency=None,
    )
    assert passport.amount == Decimal("7900")
    assert passport.currency == "JPY"

    # Free admission works properly
    free = resolve_explicit_or_parsed_money(
        explicit_amount=None,
        explicit_currency=None,
        note="Free admission",
        context_text="Senso-ji, Tokyo",
        context_currency="INR",
    )
    assert free.is_free is True
    assert free.amount == Decimal("0.00")


# ---------------------------------------------------------------------------
# 2. FX provider, DB caching, cross-rates, staleness, & singleflight tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_frankfurter_provider_parses_v2_rates_and_handles_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeResponse:
        def __init__(self, status_code: int, payload: Any) -> None:
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    "error",
                    request=httpx.Request("GET", "https://api.frankfurter.dev/v2/rates"),
                    response=httpx.Response(self.status_code),
                )

        def json(self) -> Any:
            return self._payload

    class _FakeClient:
        def __init__(
            self, payload: Any, status_code: int = 200, exc: Exception | None = None
        ) -> None:
            self._payload = payload
            self._status_code = status_code
            self._exc = exc

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, params: dict[str, str] | None = None) -> _FakeResponse:
            _ = (url, params)
            if self._exc is not None:
                raise self._exc
            return _FakeResponse(self._status_code, self._payload)

    sample = [{"date": "2026-12-06", "base": "JPY", "quote": "INR", "rate": 0.5625}]
    monkeypatch.setattr(httpx, "AsyncClient", lambda timeout: _FakeClient(sample))
    provider = FrankfurterFXProvider()
    rate = await provider.get_rate("JPY", "INR")
    assert rate is not None
    assert rate.base_currency == "JPY"
    assert rate.quote_currency == "INR"
    assert rate.rate == Decimal("0.5625")
    assert rate.rate_date == dt.date(2026, 12, 6)

    # Graceful on network failure & malformed payload
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda timeout: _FakeClient(None, exc=httpx.ReadTimeout("timeout")),
    )
    assert await provider.get_rate("JPY", "INR") is None

    monkeypatch.setattr(httpx, "AsyncClient", lambda timeout: _FakeClient({"unexpected": 1}))
    assert await provider.get_rate("JPY", "INR") is None


@pytest.mark.asyncio
async def test_fx_conversion_service_caching_inverse_cross_stale_and_singleflight(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    FXConversionService._shared_inflight.clear()
    now = dt.datetime(2026, 12, 7, 9, 0, tzinfo=dt.UTC)
    jpy_usd = FXRate(
        base_currency="JPY",
        quote_currency="USD",
        rate=Decimal("0.006500"),
        rate_date=dt.date(2026, 12, 6),
        provider="frankfurter",
        retrieved_at=now,
    )
    usd_inr = FXRate(
        base_currency="USD",
        quote_currency="INR",
        rate=Decimal("85.0000"),
        rate_date=dt.date(2026, 12, 6),
        provider="frankfurter",
        retrieved_at=now,
    )
    stub = _StubFXProvider(rates={("JPY", "USD"): jpy_usd, ("USD", "INR"): usd_inr}, delay=0.02)
    service = FXConversionService(db_session, settings, provider=stub)

    # Concurrent calls deduplicate via singleflight
    r1, r2 = await asyncio.gather(
        service.get_rate("JPY", "USD", now=now),
        service.get_rate("JPY", "USD", now=now),
    )
    assert r1 is not None and r2 is not None
    assert r1.rate == Decimal("0.006500")
    assert stub.calls.count(("JPY", "USD")) == 1

    # Second call uses DB cache without invoking provider again
    cached = await service.get_rate("JPY", "USD", now=now)
    assert cached is not None
    assert stub.calls.count(("JPY", "USD")) == 1

    # Inverse from DB cache (USD -> JPY) without extra network calls via rate table
    await service.get_rate("USD", "INR", now=now)
    table = await service.build_rate_table(["JPY", "USD"], "INR", now=now)
    cross = table.get_rate("JPY", "INR")
    assert cross is not None
    assert cross.rate == (Decimal("0.006500") * Decimal("85.0000")).quantize(Decimal("0.00000001"))

    # Zero double-conversion on FXRateTable
    conv1 = table.convert(Decimal("10000"), "JPY", "INR")
    assert conv1.converted_amount == Decimal("5525.00")
    assert conv1.conversion_status == "converted"
    conv_same = table.convert(conv1.converted_amount, "INR", "INR")
    assert conv_same.converted_amount == Decimal("5525.00")
    assert conv_same.conversion_status == "not_needed"

    # Stale rate > 5 days flagged accurately on fallback when provider fails
    stale_rate = FXRate(
        base_currency="EUR",
        quote_currency="INR",
        rate=Decimal("90.0"),
        rate_date=dt.date(2026, 11, 20),
        provider="frankfurter",
        retrieved_at=now - dt.timedelta(days=17),
    )
    await service.repo.upsert_rate(stale_rate)
    await db_session.flush()
    stale_service = FXConversionService(db_session, settings, provider=_StubFXProvider())
    got_stale = await stale_service.get_rate("EUR", "INR", now=now)
    assert got_stale is not None
    assert got_stale.is_stale is True
    assert got_stale.rate_date == dt.date(2026, 11, 20)


# ---------------------------------------------------------------------------
# 3. Budget aggregation & Delhi -> Japan INR 150,000 regression fixture
# ---------------------------------------------------------------------------


def test_budget_aggregation_strict_within_budget_and_no_mixed_currencies() -> None:
    fx = FXRateTable(
        [
            FXRate(
                base_currency="JPY",
                quote_currency="INR",
                rate=Decimal("0.56"),
                rate_date=dt.date(2026, 12, 6),
                provider="frankfurter",
                retrieved_at=dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.UTC),
            )
        ]
    )

    # Case A: Partial priced under limit -> NEVER True for is_within_budget
    partial = BudgetAggregationService.aggregate(
        line_items=[
            BudgetLineItem(
                category=CanonicalBudgetCategory.FLIGHTS,
                label="Flights & Rail",
                unit_amount=60000,
                total_amount=60000,
                currency="INR",
                price_source="verified",
                is_estimated=False,
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.ACCOMMODATION,
                label="Accommodation",
                unit_amount=50000,
                total_amount=50000,
                currency="JPY",
                price_source="research_estimate",
                is_estimated=True,
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.FOOD,
                label="Food & Dining",
                unit_amount=None,
                total_amount=None,
                currency="",
                is_missing=True,
                price_source="missing",
            ),
        ],
        primary_currency="INR",
        budget_limit=150000,
        budget_basis="total",
        days=6,
        travellers=2,
        fx_rates=fx,
    )
    assert partial.total_cost == pytest.approx(60000 + 28000, rel=1e-3)
    assert partial.verified_subtotal == pytest.approx(60000.0)
    assert partial.estimated_subtotal == pytest.approx(28000.0)
    assert partial.is_within_budget is None
    assert partial.budget_fit_status == BudgetFitStatus.INCOMPLETE_ESTIMATE.value
    assert partial.fx_disclaimer is not None

    # Case B: Known costs already exceed limit even with missing Food -> False (OVER_BUDGET)
    over = BudgetAggregationService.aggregate(
        line_items=[
            BudgetLineItem(
                category=CanonicalBudgetCategory.FLIGHTS,
                label="Flights & Rail",
                unit_amount=120000,
                total_amount=120000,
                currency="INR",
                price_source="verified",
                is_estimated=False,
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.ACCOMMODATION,
                label="Accommodation",
                unit_amount=80000,
                total_amount=80000,
                currency="JPY",
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.FOOD,
                label="Food & Dining",
                unit_amount=None,
                total_amount=None,
                currency="",
                is_missing=True,
                price_source="missing",
            ),
        ],
        primary_currency="INR",
        budget_limit=150000,
        budget_basis="total",
        days=6,
        travellers=2,
        fx_rates=fx,
    )
    assert over.is_within_budget is False
    assert over.budget_fit_status == BudgetFitStatus.OVER_BUDGET.value

    # Case C: Unconvertible foreign currency -> excluded from total, unconverted_categories set
    no_fx = BudgetAggregationService.aggregate(
        line_items=[
            BudgetLineItem(
                category=CanonicalBudgetCategory.FLIGHTS,
                label="Flights & Rail",
                unit_amount=40000,
                total_amount=40000,
                currency="INR",
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.ACCOMMODATION,
                label="Accommodation",
                unit_amount=50000,
                total_amount=50000,
                currency="JPY",
            ),
        ],
        primary_currency="INR",
        budget_limit=150000,
        budget_basis="total",
        days=6,
        travellers=2,
        fx_rates=FXRateTable(),
    )
    assert no_fx.total_cost == pytest.approx(40000.0)
    assert "Accommodation" in no_fx.unconverted_categories
    assert no_fx.is_within_budget is None
    assert no_fx.budget_fit_status == BudgetFitStatus.CONVERSION_UNAVAILABLE.value

    # Case D: Complete priced core categories under budget -> True
    # (FX-converted foreign items use indicative rates -> ESTIMATED_WITHIN_BUDGET;
    #  same-currency verified items -> WITHIN_BUDGET)
    complete_fx_ok = BudgetAggregationService.aggregate(
        line_items=[
            BudgetLineItem(
                category=CanonicalBudgetCategory.FLIGHTS,
                label="Flights & Rail",
                unit_amount=50000,
                total_amount=50000,
                currency="INR",
                price_source="verified",
                is_estimated=False,
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.ACCOMMODATION,
                label="Accommodation",
                unit_amount=60000,
                total_amount=60000,
                currency="JPY",
                price_source="verified",
                is_estimated=False,
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.FOOD,
                label="Food & Dining",
                unit_amount=25000,
                total_amount=25000,
                currency="JPY",
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.LOCAL_TRANSPORT,
                label="Local Transport",
                unit_amount=10000,
                total_amount=10000,
                currency="JPY",
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.ACTIVITIES,
                label="Activities & Entry Fees",
                unit_amount=15000,
                total_amount=15000,
                currency="JPY",
            ),
        ],
        primary_currency="INR",
        budget_limit=150000,
        budget_basis="total",
        days=6,
        travellers=2,
        fx_rates=fx,
    )
    assert complete_fx_ok.is_within_budget is True
    assert complete_fx_ok.budget_fit_status == BudgetFitStatus.ESTIMATED_WITHIN_BUDGET.value
    assert complete_fx_ok.total_cost == pytest.approx(50000 + (110000 * 0.56), rel=1e-3)

    verified_same_curr = BudgetAggregationService.aggregate(
        line_items=[
            BudgetLineItem(
                category=CanonicalBudgetCategory.ACCOMMODATION,
                label="Accommodation",
                unit_amount=40000,
                total_amount=40000,
                currency="INR",
                price_source="verified",
                is_estimated=False,
            ),
            BudgetLineItem(
                category=CanonicalBudgetCategory.FOOD,
                label="Food & Dining",
                unit_amount=20000,
                total_amount=20000,
                currency="INR",
                price_source="verified",
                is_estimated=False,
            ),
        ],
        primary_currency="INR",
        budget_limit=150000,
        budget_basis="total",
        days=6,
        travellers=2,
    )
    assert verified_same_curr.is_within_budget is True
    assert verified_same_curr.budget_fit_status == BudgetFitStatus.WITHIN_BUDGET.value


def test_delhi_to_japan_inr_150k_full_regression_pipeline() -> None:
    fx = FXRateTable(
        [
            FXRate(
                base_currency="JPY",
                quote_currency="INR",
                rate=Decimal("0.56"),
                rate_date=dt.date(2026, 12, 6),
                provider="frankfurter",
                retrieved_at=dt.datetime(2026, 12, 6, 10, 0, tzinfo=dt.UTC),
            )
        ]
    )
    requirements = TripRequirements(
        destination="Tokyo, Japan",
        departure_location="Delhi, India",
        duration_days=6,
        duration_nights=5,
        travellers=2,
        rooms=1,
        travel_dates=TravelDates(
            start_date=dt.date(2026, 12, 10),
            end_date=dt.date(2026, 12, 15),
        ),
        budget=Budget(amount=150000, currency="INR", basis=BudgetBasis.TOTAL),
    )
    sources = [
        ResearchSource(
            id="s1",
            title="Tokyo DisneySea Official Tickets",
            url="https://www.tokyodisneyresort.jp/en/tdr/ticket/",
            domain="tokyodisneyresort.jp",
            category=SourceCategory.OFFICIAL,
            verification=VerificationStatus.VERIFIED,
            retrieved_at=dt.datetime(2026, 12, 6, 10, 0, tzinfo=dt.UTC),
        ),
        ResearchSource(
            id="s2",
            title="Shinjuku Hotel Deals",
            url="https://www.booking.com/hotel/jp/shinjuku-stay.html",
            domain="booking.com",
            category=SourceCategory.BOOKING,
            verification=VerificationStatus.VERIFIED,
            retrieved_at=dt.datetime(2026, 12, 6, 10, 0, tzinfo=dt.UTC),
        ),
    ]
    draft = ResearchDraft(
        destination="Tokyo, Japan",
        overview="6-day cultural and modern Tokyo journey from Delhi.",
        highlights=["Senso-ji Temple", "Tokyo DisneySea"],
        attractions=[
            Attraction(
                name="Tokyo DisneySea",
                category="Theme Park",
                description="Marine-themed park in Maihama.",
                price_amount=1.0,  # poisoned bare 1 that parser must override with ¥7,900
                price_currency=None,
                price_note="1-Day Passport: ¥7,900",
                source_ids=["s1"],
            ),
            Attraction(
                name="Senso-ji Temple",
                category="Temple",
                description="Historic Asakusa temple.",
                price_note="Free admission",
                source_ids=["s1"],
            ),
        ],
        restaurants=[
            RestaurantRecommendation(
                name="Ichiran Shinjuku",
                cuisine="Ramen",
                description="Classic tonkotsu ramen.",
                price_note="¥1,200 per person",
                source_ids=["s2"],
            )
        ],
        transportation=Transportation(
            overview="International flight from Delhi + Tokyo Metro.",
            routes=[
                TransportRouteOption(
                    mode="Flight",
                    departure_location="Delhi",
                    arrival_location="Tokyo",
                    operator="ANA",
                    price_note="₹58,000 per person round trip",
                    price_scope=PriceScope.PER_PERSON,
                    source_ids=["s2"],
                )
            ],
        ),
        accommodation=Accommodation(
            overview="Shinjuku and Asakusa stays.",
            areas=[
                AccommodationArea(
                    name="Shinjuku",
                    description="Convenient transit hub.",
                    price_range="¥12,000\u2013¥18,000 per night",
                )
            ],
            hotels=[
                HotelOption(
                    name="Hotel Gracery Shinjuku",
                    area="Shinjuku",
                    accommodation_type="Hotel",
                    price_per_night=15000,
                    currency="JPY",
                    price_note="¥15,000 per night",
                    price_status=BookingPriceStatus.VERIFIED_OFFER,
                    confidence_status=DataConfidence.VERIFIED,
                    source_ids=["s2"],
                )
            ],
        ),
        practical_info=PracticalInfo(),
        budget=BudgetDraft(
            currency="JPY",
            breakdown=[
                BudgetBreakdownItem(
                    category="Food & Dining",
                    amount=30000,
                    currency="JPY",
                    scope=PriceScope.FIXED_TOTAL,
                ),
                BudgetBreakdownItem(
                    category="Local Transport",
                    amount=10000,
                    currency="JPY",
                    scope=PriceScope.FIXED_TOTAL,
                ),
            ],
        ),
    )

    research = assemble_research(draft, sources, requirements, fx_rates=fx)

    # Attraction poisoning fixed + restaurant normalized
    disney = next(a for a in research.attractions if a.name == "Tokyo DisneySea")
    assert disney.price_amount == pytest.approx(7900.0)
    assert disney.price_currency == "JPY"
    assert disney.canonical_money is not None
    assert disney.canonical_money.converted_amount == Decimal("4424.00")

    ramen = research.restaurants[0]
    assert ramen.price_amount == pytest.approx(1200.0)
    assert ramen.price_currency == "JPY"

    # Flights: 58,000 * 2 = 116,000 INR; Accommodation: 15,000 * 5 * 0.56 = 42,000 INR
    # Food: 30,000 * 0.56 = 16,800 INR; Local transit: 10,000 * 0.56 = 5,600 INR
    # Total well above 150,000 INR -> strictly OVER_BUDGET
    assert research.budget.currency == "INR"
    assert research.budget.within_budget is False
    assert research.budget.budget_fit == BudgetFitStatus.OVER_BUDGET
    assert research.budget.total_estimate is not None
    assert research.budget.total_estimate > 150000
    assert research.budget.fx_disclaimer is not None

    # Hotel selection maintains INR conversion
    selected_research = apply_booking_selection(
        research,
        requirements,
        hotel_id=research.accommodation.hotels[0].id,
        fx_rates=fx,
    )
    assert selected_research.budget.currency == "INR"
    assert selected_research.budget.within_budget is False

    # SoftBudgetOptimizer produces matching currency-consistent analysis
    constraints = PlanningConstraints(
        destination="Tokyo, Japan",
        departure_location="Delhi, India",
        days_count=6,
        duration_nights=5,
        travellers=2,
        rooms=1,
        budget_amount=150000,
        budget_currency="INR",
    )
    plan = ItineraryPlan(
        title="Tokyo Trip",
        description="",
        days=[
            PlannedDay(
                day_number=1,
                date=None,
                title="Arrival",
                description=None,
                notes=None,
                activities=[
                    ScheduledActivity(
                        order_index=0,
                        title="Tokyo DisneySea",
                        activity_type="attraction",
                        cost_amount=7900,
                        currency="JPY",
                    )
                ],
            )
        ],
        total_cost=None,
        currency="INR",
    )
    opt_total, opt_analysis = SoftBudgetOptimizer().analyze_and_optimize(
        plan,
        constraints,
        research_data=selected_research.model_dump(mode="python"),
        fx_rates=fx,
    )
    assert opt_analysis.currency == "INR"
    assert opt_analysis.is_within_budget is False
    assert opt_total > 150000

    # PDF export renders cleanly with both INR converted and original JPY values
    snapshot = SharedTripResponse(
        shared_at=dt.datetime.now(dt.UTC),
        overview=SharedTripOverview(
            display_name="Delhi to Tokyo",
            destination="Tokyo, Japan",
            travellers=2,
            rooms=1,
            stated_budget=Budget(amount=150000, currency="INR", basis=BudgetBasis.TOTAL),
        ),
        budget=SharedResearchBudgetSummary(
            currency="INR",
            total_estimate=selected_research.budget.total_estimate,
            verified_subtotal=selected_research.budget.verified_subtotal,
            estimated_subtotal=selected_research.budget.estimated_subtotal,
            stated_budget=selected_research.budget.stated_budget,
            within_budget=False,
            budget_fit=BudgetFitStatus.OVER_BUDGET,
            fx_disclaimer=selected_research.budget.fx_disclaimer,
            breakdown=[
                SharedBudgetBreakdownItem(
                    category=b.category,
                    amount=b.amount,
                    currency=b.currency,
                    original_amount=b.original_amount,
                    original_currency=b.original_currency,
                    converted_amount=b.converted_amount,
                    fx_rate_date=b.fx_rate_date,
                    conversion_status=b.conversion_status,
                    scope=b.scope,
                )
                for b in selected_research.budget.breakdown
            ],
        ),
        itinerary=SharedItinerary(
            version_number=1,
            status=ItineraryStatus.DRAFT,
            title="Tokyo Trip",
            currency="INR",
            total_cost=opt_total,
            budget_analysis=SharedItineraryBudgetSummary(
                total_estimated_cost=opt_total,
                verified_subtotal=opt_analysis.verified_subtotal,
                estimated_subtotal=opt_analysis.estimated_subtotal,
                budget_limit=150000,
                currency="INR",
                is_within_budget=False,
                budget_fit_status=opt_analysis.budget_fit_status,
                fx_disclaimer=opt_analysis.fx_disclaimer,
            ),
        ),
    )
    pdf_bytes = render_trip_pdf_bytes(snapshot)
    assert pdf_bytes.startswith(b"%PDF-")


def test_pick_recommended_tier_formats_budget_with_trip_currency() -> None:
    tiers = [
        AccommodationTierSummary(
            tier=AccommodationTier.MIDRANGE,
            label="Midrange",
            nightly_min=15000,
            nightly_max=18000,
            total_stay_min=75000,
            total_stay_max=90000,
            currency="JPY",
            nights=5,
            rooms=1,
            guests=2,
            option_count=2,
            budget_fit=BudgetFitStatus.WITHIN_BUDGET,
            explanation="Stay",
        )
    ]
    chosen, reason = _pick_recommended_tier(
        tiers,
        total_trip_budget=150000,
        trip_currency="INR",
        other_expenses_total=0.0,
        preferred_style="balanced",
    )
    assert chosen == AccommodationTier.MIDRANGE
    # Must display ₹150,000 (INR), NEVER ¥150,000!
    assert "₹150,000" in reason or "INR" in reason
    assert "¥150,000" not in reason


@pytest.mark.asyncio
async def test_booking_service_exposes_converted_amount_with_fx_cache(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    now = dt.datetime.now(dt.UTC)
    guest_id = uuid.uuid4()
    trip = Trip(
        id=uuid.uuid4(),
        guest_session_id=guest_id,
        status=TripStatus.CONFIRMED,
        requirements={
            "destination": "Tokyo, Japan",
            "budget": {"amount": 150000, "currency": "INR", "basis": "total"},
        },
    )
    db_session.add(trip)
    booking = TripBooking(
        trip_id=trip.id,
        category=BookingCategory.ACCOMMODATION.value,
        title="Stay: Hotel Gracery Shinjuku",
        booking_status=BookingStatus.PENDING.value,
        price_amount=40000,
        currency="JPY",
        price_unit="total (5 nights)",
    )
    db_session.add(booking)
    await db_session.flush()

    fx_svc = FXConversionService(db_session, settings)
    await fx_svc.repo.upsert_rate(
        FXRate(
            base_currency="JPY",
            quote_currency="INR",
            rate=Decimal("0.55"),
            rate_date=now.date(),
            provider="frankfurter",
            retrieved_at=now,
        )
    )
    await db_session.commit()

    svc = BookingService(db_session, settings)
    resp = await svc.list_bookings(
        trip.id,
        RequestIdentity(guest_session_id=guest_id),
    )
    assert len(resp.bookings) == 1
    row = resp.bookings[0]
    assert row.price_amount == 40000
    assert row.currency == "JPY"
    assert row.converted_amount == pytest.approx(22000.0)
    assert row.display_currency == "INR"
    assert row.conversion_status == "converted"
    assert resp.fx_disclaimer is not None
