"""Regression tests for Task P0.4 — user-facing accuracy and presentation fixes."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from fontTools.ttLib import TTFont

from planmytravel.ai.research.booking.accommodation import rank_and_enrich_hotels
from planmytravel.ai.research.booking.accommodation_pricing import (
    classify_and_summarize_tiers,
)
from planmytravel.ai.research.booking.trains import (
    build_train_search_queries,
    normalize_and_enrich_trains,
)
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.engine import _assemble_budget, assemble_research
from planmytravel.ai.research.transport_feasibility import (
    is_unresolved_cross_border_rail_corridor,
)
from planmytravel.planning.budget import (
    BudgetAnalysis,
    BudgetCategoryTotal,
    resolve_stay_parameters,
)
from planmytravel.planning.geo.hierarchy import parse_destination_location
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.money import FXRate, FXRateTable
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TripRequirements,
)
from planmytravel.schemas.research import (
    BookingCategoryState,
    BudgetBreakdownItem,
    BudgetDraft,
    BudgetFitStatus,
    FeasibilityStatus,
    HotelOption,
    PriceScope,
    Transportation,
    TransportOption,
    TransportRouteOption,
)
from planmytravel.schemas.sharing import SharedTripOverview, SharedTripResponse
from planmytravel.services.pdf_export_service import _discover_fonts, _render_overview
from tests.unit.test_research_engine import make_draft
from tests.unit.test_transport_feasibility import _req, _settings


def _requirements(
    *,
    destination: str = "Dehradun",
    duration_days: int = 3,
    duration_nights: int = 2,
    budget_amount: float | None = 20_000,
) -> TripRequirements:
    return TripRequirements(
        destination=destination,
        duration_days=duration_days,
        duration_nights=duration_nights,
        travellers=1,
        rooms=1,
        budget=(
            Budget(amount=budget_amount, currency="INR", basis=BudgetBasis.TOTAL)
            if budget_amount is not None
            else None
        ),
    )


def _thb_to_inr_table() -> FXRateTable:
    return FXRateTable(
        [
            FXRate(
                base_currency="THB",
                quote_currency="INR",
                rate=Decimal("2.5"),
                rate_date=date(2026, 12, 1),
                provider="test",
                retrieved_at=datetime(2026, 12, 1, tzinfo=UTC),
            )
        ]
    )


def test_f15_incomplete_budget_fit_clears_stale_matches_budget_flag() -> None:
    req = _requirements()
    stay = resolve_stay_parameters(days=3, explicit_nights=2, travellers=1, explicit_rooms=1)
    hotel = HotelOption(
        id="h-stale",
        name="Stale Flag Hotel",
        price_per_night=3000.0,
        total_stay_price=6000.0,
        currency="INR",
        rating=4.2,
        matches_budget=True,
    )
    classified, _tiers, _rec, _reason = classify_and_summarize_tiers(
        [hotel],
        areas=[],
        requirements=req,
        stay=stay,
        other_expenses_total=1000.0,
        core_other_complete=False,
        fx_rates=None,
    )
    assert len(classified) == 1
    assert classified[0].budget_fit == BudgetFitStatus.INCOMPLETE_ESTIMATE
    assert classified[0].matches_budget is None


def test_f18_budget_assembler_never_uses_unverified_llm_total() -> None:
    req = _requirements(destination="Jaipur", duration_days=2, duration_nights=1)
    draft = BudgetDraft(
        currency="INR",
        total_estimate=99_999.0,
        per_person_estimate=99_999.0,
        breakdown=[
            BudgetBreakdownItem(
                category="Activities & Entry Fees",
                currency="INR",
                amount=None,
                scope=PriceScope.UNKNOWN,
                is_missing=True,
            )
        ],
    )
    estimate, _note = _assemble_budget(draft, req, has_cost_evidence=False)
    assert estimate.total_estimate is None
    assert estimate.per_person_estimate is None
    assert estimate.budget_fit == BudgetFitStatus.INSUFFICIENT_EVIDENCE


def test_f19_budget_metadata_omits_total_without_priced_items() -> None:
    empty = BudgetAnalysis(
        total_cost=0.0,
        budget_limit=None,
        currency="INR",
        is_within_budget=None,
        deviation_amount=0.0,
        deviation_percentage=0.0,
        breakdown=[],
    )
    assert empty.to_metadata()["total_estimated_cost"] is None

    missing_only = BudgetAnalysis(
        total_cost=0.0,
        budget_limit=None,
        currency="INR",
        is_within_budget=None,
        deviation_amount=0.0,
        deviation_percentage=0.0,
        breakdown=[
            BudgetCategoryTotal(
                category="Accommodation",
                amount=0.0,
                percentage=100.0,
                currency="INR",
                is_missing=True,
            )
        ],
    )
    assert missing_only.to_metadata()["total_estimated_cost"] is None

    priced = BudgetAnalysis(
        total_cost=1200.0,
        budget_limit=None,
        currency="INR",
        is_within_budget=None,
        deviation_amount=0.0,
        deviation_percentage=0.0,
        breakdown=[
            BudgetCategoryTotal(
                category="Accommodation",
                amount=1200.0,
                percentage=100.0,
                currency="INR",
                is_missing=False,
            )
        ],
    )
    assert priced.to_metadata()["total_estimated_cost"] == 1200.0


def test_f20_hotel_ranking_uses_fx_rates_for_budget_fit_and_labels() -> None:
    req = _requirements(budget_amount=20_000)
    now = datetime(2026, 12, 1, tzinfo=UTC)
    hotels = [
        HotelOption(
            id="h-thb",
            name="Bangkok Riverside Inn",
            area="Riverside",
            price_per_night=1000.0,
            total_stay_price=2000.0,
            currency="THB",
            rating=4.4,
            review_count=120,
        ),
        HotelOption(
            id="h-inr",
            name="Dehradun Grand Palace",
            area="Rajpur Road",
            price_per_night=6000.0,
            total_stay_price=12_000.0,
            currency="INR",
            rating=4.4,
            review_count=120,
        ),
    ]
    # THB 2,000 x 2.5 + 10,000 non-stay = 15,000 INR (within 20,000).
    # INR 12,000 + 10,000 = 22,000 INR (over 20,000).
    ranked, _areas, _status = rank_and_enrich_hotels(
        hotels,
        areas=[],
        requirements=req,
        source_map={},
        evidence=None,
        now=now,
        enricher=ImageEnricher(allow_category_fallback=False),
        other_expenses_total=10_000.0,
        core_other_complete=True,
        fx_rates=_thb_to_inr_table(),
    )
    by_id = {h.id: h for h in ranked}
    thb = by_id["h-thb"]
    inr = by_id["h-inr"]
    assert thb.budget_fit in (BudgetFitStatus.WITHIN_BUDGET, BudgetFitStatus.NEAR_BUDGET)
    assert thb.matches_budget is True
    assert thb.canonical_money is not None
    assert thb.canonical_money.display_currency == "INR"
    assert thb.canonical_money.converted_amount == Decimal("5000.00")
    assert thb.canonical_money.conversion_status == "converted"
    assert thb.recommendation_label == "Best value"
    assert inr.budget_fit == BudgetFitStatus.OVER_BUDGET
    assert inr.matches_budget is False
    assert ranked[0].id == "h-thb"


def test_f21_suppresses_unverified_cross_border_rail_queries_and_fallback_cards() -> None:
    assert is_unresolved_cross_border_rail_corridor("New Delhi", "Bangkok") is True
    assert is_unresolved_cross_border_rail_corridor("New Delhi", "Paris") is True

    req = _req("New Delhi", "Bangkok")
    brief = build_brief(req)
    assert build_train_search_queries(brief, req, _settings()) == []

    now = datetime(2026, 12, 1, tzinfo=UTC)
    trains, status = normalize_and_enrich_trains([], requirements=req, source_map={}, now=now)
    assert trains == []
    assert status.status == BookingCategoryState.SKIPPED

    draft = make_draft(
        destination="Bangkok",
        transportation=Transportation(
            overview="Flights connect New Delhi and Bangkok.",
            options=[TransportOption(mode="Flight", description="Direct flights.")],
            routes=[
                TransportRouteOption(
                    mode="Train",
                    departure_location="New Delhi",
                    arrival_location="Bangkok",
                    operator="Unverified Rail",
                )
            ],
        ),
    )
    assembled = assemble_research(draft, [], req, evidence=[])
    assert not any(r.mode.lower() == "train" for r in assembled.transportation.routes)
    assert not any(o.mode.lower() == "train" for o in assembled.transportation.options)
    train_status = next(c for c in assembled.category_statuses if c.category == "trains")
    assert train_status.status == BookingCategoryState.SKIPPED


def test_f21_preserves_unknown_endpoint_same_country_and_feasible_cross_border_rail() -> None:
    # Unknown endpoints remain untouched (not cross-border resolved).
    assert is_unresolved_cross_border_rail_corridor("Smallville", "Nowhereburg") is False
    unknown_req = _req("Smallville", "Nowhereburg")
    assert build_train_search_queries(build_brief(unknown_req), unknown_req, _settings())

    # Same-country IRCTC corridor remains untouched.
    assert is_unresolved_cross_border_rail_corridor("New Delhi", "Mumbai") is False
    india_req = _req("New Delhi", "Mumbai")
    now = datetime(2026, 12, 1, tzinfo=UTC)
    trains, status = normalize_and_enrich_trains([], requirements=india_req, source_map={}, now=now)
    assert len(trains) == 1
    assert trains[0].feasibility_status == FeasibilityStatus.FEASIBLE
    assert status.status == BookingCategoryState.PARTIAL

    # Documented feasible cross-border rail (Eurostar) remains untouched.
    assert is_unresolved_cross_border_rail_corridor("London", "Paris") is False
    london_req = _req("London", "Paris")
    assert build_train_search_queries(build_brief(london_req), london_req, _settings())


def test_f13_bundled_unicode_font_and_readable_pdf_destination_label() -> None:
    bundle = _discover_fonts()
    assert bundle.regular is not None
    bundled_dir = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "planmytravel"
        / "assets"
        / "fonts"
    )
    assert bundle.regular.resolve() == (bundled_dir / "DejaVuSans.ttf").resolve()
    assert bundle.bold is not None
    assert bundle.bold.resolve() == (bundled_dir / "DejaVuSans-Bold.ttf").resolve()

    cmap = TTFont(str(bundle.regular)).getBestCmap() or {}
    for ch in ("₹", "฿", "—"):
        assert ord(ch) in cmap, f"Bundled font missing glyph for {ch!r}"

    hierarchy = parse_destination_location("Dehradun, India")
    assert hierarchy is not None
    snapshot = SharedTripResponse(
        shared_at=datetime(2026, 12, 1, tzinfo=UTC),
        overview=SharedTripOverview(
            display_name="Dehradun Trip",
            destination="dehradun",
            destination_hierarchy=hierarchy,
            confirmed_destinations=[],
        ),
    )

    rows: list[tuple[str, str]] = []

    class _StubPdf:
        def section_heading(self, _title: str) -> None:
            pass

        def kv_row(self, label: str, value: str) -> None:
            rows.append((label, value))

    _render_overview(_StubPdf(), snapshot)  # type: ignore[arg-type]
    destination_row = next(value for label, value in rows if label == "Destination")
    assert "Dehradun" in destination_row
    assert destination_row.lower() != "dehradun"
