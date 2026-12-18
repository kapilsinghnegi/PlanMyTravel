"""Unit tests for Task 5.3B accommodation, flight, train, transfer, and budget integration."""

from __future__ import annotations

from datetime import UTC, date, datetime

from planmytravel.ai.research.booking.accommodation import (
    derive_accommodation_criteria,
    rank_and_enrich_hotels,
)
from planmytravel.ai.research.booking.flights import normalize_and_enrich_flights
from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
from planmytravel.ai.research.booking.trains import normalize_and_enrich_trains
from planmytravel.ai.research.booking.transfers import normalize_and_enrich_transfers
from planmytravel.ai.research.engine import apply_booking_selection, assemble_research
from planmytravel.planning.booking import BookingLinkBuilder, sanitize_external_url
from planmytravel.planning.budget import normalize_line_item_amount
from planmytravel.planning.images import ImageEnricher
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
    DayTripOption,
    HotelOption,
    PriceScope,
    ResearchSource,
    SourceCategory,
    TransportRouteOption,
    VerificationStatus,
)
from tests.unit.test_research_engine import make_draft


def _source(
    sid: str,
    *,
    category: SourceCategory = SourceCategory.BOOKING,
    verification: VerificationStatus = VerificationStatus.VERIFIED,
    domain: str = "booking.com",
    url: str = "https://www.booking.com/hotel/in/sample.html",
) -> ResearchSource:
    return ResearchSource(
        id=sid,
        title="Sample Source",
        url=url,
        domain=domain,
        category=category,
        confidence=0.9,
        verification=verification,
        retrieved_at=datetime.now(UTC),
        section="accommodation",
    )


def _dehradun_requirements(*, with_dates: bool = True) -> TripRequirements:
    return TripRequirements(
        destination="Dehradun",
        duration_days=5,
        travel_dates=(
            TravelDates(
                precision=TravelDatePrecision.EXACT,
                start_date=date(2026, 12, 10),
                end_date=date(2026, 12, 15),
            )
            if with_dates
            else None
        ),
        departure_location="Delhi",
        travellers=2,
        budget=Budget(amount=40000, currency="INR", basis=BudgetBasis.TOTAL),
        accommodation_preference="Rajpur Road mid-range hotel",
    )


def test_accommodation_criteria_never_fabricates_dates() -> None:
    criteria = derive_accommodation_criteria(_dehradun_requirements(with_dates=False))
    assert criteria.checkin_date is None
    assert criteria.checkout_date is None
    assert criteria.nights == 4
    assert criteria.guests == 2
    assert criteria.rooms == 1
    assert criteria.max_nightly_budget == 5500.0
    assert criteria.preferred_area == "Rajpur Road mid-range hotel"


def test_accommodation_dedupes_ranks_and_labels_without_inventing_data() -> None:
    now = datetime.now(UTC)
    req = _dehradun_requirements(with_dates=True)
    src_map = {"s1": _source("s1"), "s2": _source("s2", domain="tripadvisor.com")}
    hotels = [
        HotelOption(
            name="Luxury Palace",
            area="Suburbs",
            price_per_night=9500.0,
            currency="INR",
            rating=4.7,
            review_count=310,
            source_ids=["s1"],
        ),
        HotelOption(
            name="Rajpur Comfort Stay",
            area="Rajpur Road",
            description="Comfortable hotel with free wifi and breakfast",
            price_per_night=3600.0,
            currency="INR",
            rating=4.3,
            review_count=180,
            source_ids=["s1", "s2"],
        ),
        HotelOption(
            name="Rajpur Comfort Stay (Dehradun)",
            area="Rajpur Road",
            price_per_night=3600.0,
            currency="INR",
            source_ids=["s1"],
        ),
        HotelOption(
            name="Unpriced Lodge",
            area="Central Dehradun",
            source_ids=["s2"],
        ),
    ]

    ranked, areas, status = rank_and_enrich_hotels(
        hotels,
        areas=[],
        requirements=req,
        source_map=src_map,
        evidence=None,
        now=now,
        enricher=ImageEnricher(allow_category_fallback=False),
    )

    assert status.status == BookingCategoryState.COMPLETED
    # Duplicate "Rajpur Comfort Stay (Dehradun)" removed
    assert len(ranked) == 3
    assert ranked[0].name == "Rajpur Comfort Stay"
    assert ranked[0].matches_budget is None
    # With incomplete trip-level cost evidence, no "Best value" label is earned.
    assert ranked[0].recommendation_label is None
    assert ranked[0].price_status == BookingPriceStatus.VERIFIED_OFFER
    assert "Free Wifi" in ranked[0].amenities or "Wifi" in ranked[0].amenities
    assert ranked[0].checkin_date == "2026-12-10"
    assert ranked[0].checkout_date == "2026-12-15"
    assert any(link.provider == "Agoda" for link in ranked[0].booking_links)
    assert any(link.provider == "Booking.com" for link in ranked[0].booking_links)
    assert any(link.provider == "Google Hotels" for link in ranked[0].booking_links)

    unpriced = next(h for h in ranked if h.name == "Unpriced Lodge")
    assert unpriced.price_status == BookingPriceStatus.UNAVAILABLE
    assert unpriced.rating is None  # never fabricated
    assert areas == []


def test_accommodation_creates_area_fallback_when_no_hotels_found() -> None:
    ranked, areas, status = rank_and_enrich_hotels(
        [],
        areas=[],
        requirements=_dehradun_requirements(with_dates=False),
        source_map={},
        evidence=None,
        now=datetime.now(UTC),
        enricher=ImageEnricher(allow_category_fallback=False),
    )
    assert ranked == []
    assert len(areas) == 1
    assert status.status == BookingCategoryState.PARTIAL
    assert len(areas[0].booking_links) >= 3


def test_flights_and_trains_skip_without_origin_and_provide_search_fallbacks() -> None:
    now = datetime.now(UTC)
    no_origin = TripRequirements(destination="Dehradun", duration_days=4)
    flights_empty, fl_skip = normalize_and_enrich_flights(
        [], requirements=no_origin, source_map={}, now=now
    )
    trains_empty, tr_skip = normalize_and_enrich_trains(
        [], requirements=no_origin, source_map={}, now=now
    )
    assert flights_empty == []
    assert trains_empty == []
    assert fl_skip.status == BookingCategoryState.SKIPPED
    assert tr_skip.status == BookingCategoryState.SKIPPED

    with_origin = _dehradun_requirements()
    flights, fl_status = normalize_and_enrich_flights(
        [], requirements=with_origin, source_map={}, now=now
    )
    trains, tr_status = normalize_and_enrich_trains(
        [], requirements=with_origin, source_map={}, now=now
    )
    assert fl_status.status == BookingCategoryState.PARTIAL
    assert tr_status.status == BookingCategoryState.PARTIAL
    assert flights[0].price_status == BookingPriceStatus.UNAVAILABLE
    assert trains[0].price_status == BookingPriceStatus.UNAVAILABLE
    assert any(link.provider == "Google Flights" for link in flights[0].booking_links)
    assert any(link.provider == "IRCTC" for link in trains[0].booking_links)


def test_transfers_flag_approximate_estimates_and_day_trip_legs() -> None:
    transfers, status = normalize_and_enrich_transfers(
        [],
        day_trips=[
            DayTripOption(
                name="Chakrata Excursion",
                region="Chakrata",
                description="Scenic hill station ~90 km from Dehradun.",
            )
        ],
        requirements=_dehradun_requirements(),
        source_map={},
        now=datetime.now(UTC),
    )
    assert status.status == BookingCategoryState.COMPLETED
    assert len(transfers) == 1
    assert transfers[0].transfer_category == "day_trip_transport"
    assert transfers[0].is_approximate is True
    assert any(link.provider == "Rome2Rio" for link in transfers[0].booking_links)


def test_external_url_validation_rejects_unsafe_or_local_urls() -> None:
    assert sanitize_external_url("javascript:alert(1)") is None
    assert sanitize_external_url("http://localhost:8000/test") is None
    assert sanitize_external_url("http://127.0.0.1/admin") is None
    assert sanitize_external_url("https://www.booking.com/hotel/in/test.html") is not None

    links = BookingLinkBuilder.hotel_search_links(
        destination="Dehradun",
        hotel_name="Test Hotel",
        listing_url="javascript:alert(1)",
    )
    assert all(link.url.startswith("https://") for link in links)


def test_category_failures_are_isolated_in_orchestrator(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("flight search failure")

    monkeypatch.setattr(
        "planmytravel.ai.research.booking.orchestrator.normalize_and_enrich_flights",
        boom,
    )
    bundle = BookingResearchOrchestrator.normalize_all(
        hotels=[HotelOption(name="Safe Hotel", price_per_night=3000.0, currency="INR")],
        areas=[],
        routes=[],
        transfers=[],
        day_trips=[],
        requirements=_dehradun_requirements(),
        source_map={},
        evidence=None,
        now=datetime.now(UTC),
        enricher=ImageEnricher(allow_category_fallback=False),
    )
    statuses = {s.category: s.status for s in bundle.category_statuses}
    assert statuses["flights"] == BookingCategoryState.FAILED
    assert statuses["accommodation"] == BookingCategoryState.COMPLETED
    assert statuses["trains"] == BookingCategoryState.PARTIAL
    assert len(bundle.hotels) == 1


def test_budget_excludes_unknown_scope_and_avoids_double_counting_alternatives() -> None:
    assert (
        normalize_line_item_amount(
            amount=5000.0,
            scope="unknown",
            days=5,
            nights=4,
            travellers=2,
            rooms=1,
        )
        is None
    )
    # 3000 per room per night * 2 rooms * 4 nights = 24,000
    assert (
        normalize_line_item_amount(
            amount=3000.0,
            scope="per_room_per_night",
            days=5,
            nights=4,
            travellers=3,
            rooms=2,
        )
        == 24000.0
    )

    draft = make_draft().model_copy(
        update={
            "destination": "Dehradun",
            "budget": BudgetDraft(
                currency="INR",
                breakdown=[
                    BudgetBreakdownItem(
                        category="Food & Dining",
                        amount=1000.0,
                        currency="INR",
                        scope=PriceScope.DAILY,
                    ),
                    BudgetBreakdownItem(
                        category="Activities",
                        amount=9999.0,
                        currency="INR",
                        scope=PriceScope.UNKNOWN,
                    ),
                ],
            ),
        }
    )
    draft = draft.model_copy(
        update={
            "accommodation": draft.accommodation.model_copy(
                update={
                    "hotels": [
                        HotelOption(name="Hotel A", price_per_night=3000.0, currency="INR"),
                        HotelOption(name="Hotel B", price_per_night=5000.0, currency="INR"),
                    ]
                }
            ),
            "transportation": draft.transportation.model_copy(
                update={
                    "routes": [
                        TransportRouteOption(
                            mode="Train",
                            departure_location="Delhi",
                            arrival_location="Dehradun",
                            price_amount=1000.0,
                            price_currency="INR",
                            price_scope=PriceScope.ROUND_TRIP,
                        ),
                        TransportRouteOption(
                            mode="Flight",
                            departure_location="Delhi",
                            arrival_location="Dehradun",
                            price_amount=6000.0,
                            price_currency="INR",
                            price_scope=PriceScope.ROUND_TRIP,
                        ),
                    ]
                }
            ),
        }
    )
    # Explicit range Dec 10 -> Dec 15 = 5 nights:
    # Food (1000*5=5000) + Hotel A (3000*5*1=15000) + Train (1000*2=2000) = 22,000 INR
    # Unknown-scope Activities (9999) is excluded; Hotel B & Flight are NOT double-counted!
    req_dates = _dehradun_requirements(with_dates=True)
    content = assemble_research(draft, [_source("s1")], req_dates)
    assert content.budget.total_estimate == 22000.0
    assert content.booking_selection_note is not None
    assert "Hotel A" in content.booking_selection_note

    # Switching selection to Hotel B (5000/night -> 25,000) updates total cleanly to 32,000 INR
    hotel_b_id = next(h.id for h in content.accommodation.hotels if h.name == "Hotel B")
    updated = apply_booking_selection(content, req_dates, hotel_id=hotel_b_id)
    assert updated.budget.total_estimate == 32000.0
    assert updated.booking_selection_note is not None
    assert "Hotel B" in updated.booking_selection_note

    # Missing dates fallback to (duration_days - 1) = 4 nights:
    # Food (5000) + Hotel A (3000*4=12000) + Train (2000) = 19,000 INR
    no_dates_content = assemble_research(
        draft, [_source("s1")], _dehradun_requirements(with_dates=False)
    )
    assert no_dates_content.budget.total_estimate == 19000.0
