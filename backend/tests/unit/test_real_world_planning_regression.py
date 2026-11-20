"""Real-world regression tests for Task 5.3 travel planning, zoning, budget, and links."""

from __future__ import annotations

import datetime as dt

import pytest

from planmytravel.ai.research.engine import assemble_research
from planmytravel.db.base import utcnow
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.budget import (
    BudgetAggregationService,
    BudgetLineItem,
    CanonicalBudgetCategory,
    normalize_line_item_amount,
)
from planmytravel.planning.generator import DefaultItineraryGenerator
from planmytravel.planning.scheduler import _time_str_to_minutes
from planmytravel.planning.selector import HybridAttractionSelector
from planmytravel.planning.zones import classify_geographic_zone, normalize_place_identity
from planmytravel.schemas.requirements import Budget, BudgetBasis, TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    AccommodationArea,
    Attraction,
    BudgetBreakdownItem,
    BudgetCompleteness,
    BudgetDraft,
    HotelOption,
    LocalExperience,
    PracticalInfo,
    PriceScope,
    ResearchDraft,
    ResearchSource,
    SourceCategory,
    Transportation,
    TransportOption,
    VerificationStatus,
)
from planmytravel.services.itinerary_execution import _parse_trip_constraints


def _make_dehradun_draft() -> ResearchDraft:
    return ResearchDraft(
        destination="Dehradun",
        overview="Capital of Uttarakhand at the Himalayan foothills.",
        highlights=["Robber's Cave", "Mindrolling Monastery", "Chakrata Excursion"],
        attractions=[
            Attraction(
                name="Robber's Cave (Guchhupani)",
                category="Nature",
                description="Natural river cave formation on the northern outskirts.",
                location="Anarwala, Dehradun outskirts",
                estimated_duration="1-2 hours",
                price_note="Free entry.",
                source_ids=["s1"],
            ),
            Attraction(
                name="Mindrolling Monastery",
                category="Cultural",
                description="Tibetan Buddhist monastery complex with gardens and stupa.",
                location="Near Clement Town, Dehradun",
                estimated_duration="1-2 hours",
                price_note=None,
                source_ids=["s1"],
            ),
            Attraction(
                name="Sahastradhara Natural Spring",
                category="Nature",
                description="Sulfur springs and waterfalls along Baldi river.",
                location="Sahastradhara Road, Dehradun",
                estimated_duration="2-3 hours",
                price_note="Nominal entry charge.",
                source_ids=["s1"],
            ),
            Attraction(
                name="Gun Hill",
                category="Viewpoint",
                description="Scenic ridge viewpoint reached via ropeway in Mussoorie.",
                location="Mussoorie, ~35 km from Dehradun",
                estimated_duration="1-2 hours",
                price_note="Ropeway ticket applies.",
                source_ids=["s1"],
            ),
            Attraction(
                name="Tiger Falls Trek (near Chakrata)",
                category="Nature",
                description="High waterfall reached via trek near Chakrata hill station.",
                location="Chakrata, ~90 km from Dehradun",
                estimated_duration="Full day (including travel)",
                price_note=None,
                source_ids=["s1"],
            ),
        ],
        local_experiences=[
            LocalExperience(
                name="Chakrata Hill-Station Visit",
                category="Nature",
                description="Mountain getaway and ridge walks ~90 km from Dehradun.",
                price_note="Taxi costs apply.",
                source_ids=["s1"],
            ),
            LocalExperience(
                name="Paltan Bazaar Walk",
                category="Market",
                description="Bustling local market famous for spices, sweets, and crafts.",
                location="Central Dehradun",
                price_note="Free to browse.",
                source_ids=["s1"],
            ),
        ],
        transportation=Transportation(
            overview="Accessible by air, rail, and road from Delhi.",
            options=[
                TransportOption(
                    mode="Train",
                    description="Shatabdi Express from New Delhi to Dehradun.",
                    cost_estimate="INR 1,000 - 1,800",
                    source_ids=["s1"],
                )
            ],
        ),
        accommodation=Accommodation(
            overview="Stay around Rajpur Road or Central Dehradun.",
            areas=[
                AccommodationArea(
                    name="Rajpur Road",
                    description="Leafy boulevard with hotels and cafés.",
                    price_range="INR 3,000 - 6,000 per night",
                    source_ids=["s1"],
                )
            ],
            hotels=[
                HotelOption(
                    name="Seyfert Sarovar Premiere",
                    area="Rajpur Road",
                    accommodation_type="Hotel",
                    price_per_night=4200.0,
                    currency="INR",
                    price_scope=PriceScope.PER_ROOM_PER_NIGHT,
                    rating=4.3,
                    review_count=450,
                    source_ids=["s1"],
                )
            ],
        ),
        practical_info=PracticalInfo(
            safety="Generally safe; check mountain weather before Chakrata."
        ),
        budget=BudgetDraft(
            currency="INR",
            # Deliberately supply the buggy raw LLM sum (41,500) when items sum to 49,500
            total_estimate=41500.0,
            per_person_estimate=41500.0,
            breakdown=[
                BudgetBreakdownItem(category="Flights (round-trip)", amount=6000.0, currency="INR"),
                BudgetBreakdownItem(category="Airport-city taxi", amount=2000.0, currency="INR"),
                BudgetBreakdownItem(category="Hotel (6 nights)", amount=28000.0, currency="INR"),
                BudgetBreakdownItem(category="Food & drinks", amount=10500.0, currency="INR"),
                BudgetBreakdownItem(
                    category="Local transport & day-trip taxis", amount=3000.0, currency="INR"
                ),
                BudgetBreakdownItem(category="Activities", amount=0.0, currency="INR"),
            ],
        ),
    )


@pytest.mark.asyncio
async def test_dehradun_seven_day_regression() -> None:
    """Verify every failure from the Dehradun 7-day screenshots is permanently resolved."""
    sources = [
        ResearchSource(
            id="s1",
            title="Uttarakhand Tourism Dehradun Guide",
            url="https://uttarakhandtourism.gov.in/dehradun",
            domain="uttarakhandtourism.gov.in",
            category=SourceCategory.TOURISM,
            confidence=0.9,
            verification=VerificationStatus.VERIFIED,
            retrieved_at=utcnow(),
            section="overview",
        )
    ]
    requirements = TripRequirements(
        destination="Dehradun",
        duration_days=7,
        departure_location="Delhi",
        travellers=1,
        interests=["hikes", "trekking", "astronomical observation"],
        budget=Budget(amount=50000.0, currency="INR", basis=BudgetBasis.TOTAL),
    )

    research_content = assemble_research(_make_dehradun_draft(), sources, requirements)

    # 1. Research budget must be reconciled from 41,500 -> exact category sum 49,500 INR
    assert research_content.budget.total_estimate == pytest.approx(49500.0)
    assert research_content.budget.per_person_estimate == pytest.approx(49500.0)
    assert research_content.budget.completeness_status == BudgetCompleteness.COMPLETE

    # 2. Hotels & routes have valid external booking search links and Google Images search URLs
    assert len(research_content.accommodation.hotels) == 1
    hotel = research_content.accommodation.hotels[0]
    assert hotel.matches_budget is True
    assert any("booking.com/searchresults.html" in link.url for link in hotel.booking_links)
    assert hotel.image is not None
    assert hotel.image.image_search_url and "tbm=isch" in hotel.image.image_search_url
    assert len(research_content.transportation.routes) >= 1
    assert any(
        "google.com/travel/flights" in link.url
        for link in research_content.transportation.routes[0].booking_links
    )

    # 3. Run Itinerary generation over the researched output
    research_dict = research_content.model_dump(mode="json")
    selector = HybridAttractionSelector()
    candidates = selector.extract_candidates_from_research(
        research_dict,
        currency="INR",
    )

    # Verify excursion classification separated Chakrata & Gun Hill (~35km/90km)
    excursions = [c for c in candidates if c.is_day_trip]
    assert any("Tiger Falls" in c.name for c in excursions)
    assert any("Gun Hill" in c.name for c in excursions)

    constraints = _parse_trip_constraints(
        requirements.model_dump(mode="json"),
        research_data=research_dict,
    )
    generator = DefaultItineraryGenerator(selector=selector)
    plan = await generator.generate_itinerary(candidates, constraints)

    assert len(plan.days) == 7
    assert plan.metadata["validation"]["is_valid"] is True

    # 4. Day 1 must NOT hold all 6+ attractions!
    day1_attractions = [
        a for a in plan.days[0].activities if a.activity_type in ("attraction", "activity")
    ]
    assert len(day1_attractions) <= 3

    # 5. No activity wraps past midnight, no overlaps, realistic meal windows across all 7 days
    day_titles = [d.title for d in plan.days]
    assert (
        len(set(day_titles)) >= 5
    )  # Days have distinct themes, not 6 identical "Discovering Dehradun"

    for day in plan.days:
        prev_end = -1
        for act in day.activities:
            assert act.start_time and act.end_time
            s_min = _time_str_to_minutes(act.start_time)
            e_min = _time_str_to_minutes(act.end_time)
            assert s_min <= e_min, f"Midnight wrap on Day {day.day_number}: {act.title}"
            assert e_min <= 21 * 60 + 30
            assert s_min >= prev_end
            prev_end = e_min

            if act.activity_type == "meal":
                meal_type = act.metadata.get("meal_type")
                if meal_type == "lunch":
                    assert 12 * 60 <= s_min <= 14 * 60 + 30
                elif meal_type == "dinner":
                    assert 18 * 60 + 30 <= s_min <= 21 * 60

    # 6. Excursion transfer to Tiger Falls/Chakrata must NOT be 15 minutes!
    tiger_days = [d for d in plan.days if any("Tiger Falls" in a.title for a in d.activities)]
    assert len(tiger_days) == 1
    tiger_day = tiger_days[0]
    transfer_acts = [a for a in tiger_day.activities if a.activity_type == "transport"]
    assert len(transfer_acts) >= 2
    assert all((t.duration_minutes or 0) >= 60 for t in transfer_acts)

    # 7. Budget must NOT be INR 469! It must reconcile with the 49,500 INR research categories
    assert plan.total_cost is not None
    assert plan.total_cost >= 49500.0
    assert plan.total_cost != pytest.approx(469.0)


def test_place_normalization_and_zone_separation() -> None:
    assert normalize_place_identity("Robber's Cave (Guchhupani)") == "robbers cave"
    assert normalize_place_identity("Robbers Cave Visit") == "robbers cave"

    excursion = classify_geographic_zone(
        name="Tiger Falls",
        location="Chakrata, ~90 km from Dehradun",
        destination="Dehradun",
    )
    assert excursion.is_excursion is True
    assert excursion.distance_tier == "excursion"
    assert excursion.zone_name == "Chakrata"


def test_scoped_budget_normalization_and_currency_safety() -> None:
    assert (
        normalize_line_item_amount(
            amount=3000.0,
            scope="per_room_per_night",
            days=5,
            nights=4,
            travellers=2,
            rooms=1,
        )
        == 12000.0
    )
    assert (
        normalize_line_item_amount(
            amount=1500.0,
            scope="daily",
            days=5,
            nights=4,
            travellers=2,
            rooms=1,
        )
        == 7500.0
    )

    items = [
        BudgetLineItem(
            category=CanonicalBudgetCategory.ACCOMMODATION,
            label="Hotel",
            unit_amount=3000.0,
            total_amount=12000.0,
            currency="INR",
            scope="per_room_per_night",
        ),
        BudgetLineItem(
            category=CanonicalBudgetCategory.FOOD,
            label="Food",
            unit_amount=1500.0,
            total_amount=7500.0,
            currency="INR",
            scope="daily",
        ),
        BudgetLineItem(
            category=CanonicalBudgetCategory.ACTIVITIES,
            label="Foreign Tour",
            unit_amount=50.0,
            total_amount=50.0,
            currency="USD",
            scope="per_person",
        ),
    ]
    analysis = BudgetAggregationService.aggregate(
        line_items=items,
        primary_currency="INR",
        budget_limit=50000.0,
        budget_basis="total",
        days=5,
        travellers=1,
    )
    # Never sums 50 USD into INR without rate; preserves unconverted bucket and flags incomplete
    assert analysis.total_cost == 19500.0
    assert analysis.unconverted_currencies == {"USD": 50.0}
    assert analysis.completeness_status == "incomplete"
    assert analysis.is_within_budget is None
    assert analysis.remaining_budget is None


def test_booking_link_builders_have_query_params_not_homepages() -> None:
    hotel_links = BookingLinkBuilder.hotel_search_links(
        destination="Dehradun",
        hotel_name="Seyfert Sarovar Premiere",
        checkin=dt.date(2026, 12, 10),
        checkout=dt.date(2026, 12, 15),
        guests=2,
        rooms=1,
    )
    assert len(hotel_links) >= 3
    for link in hotel_links:
        assert "?" in link.url
        assert "Dehradun" in link.url or "Seyfert" in link.url
