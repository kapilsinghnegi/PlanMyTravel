"""Regression tests for Task 5.11.4: restaurant quality, hotel anchoring, and booking hygiene."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from planmytravel.ai.research.normalization import normalize_attractions
from planmytravel.models.booking import (
    BookingCategory,
    BookingPriceFreshness,
    BookingStatus,
    TripBooking,
)
from planmytravel.models.itinerary import (
    ActivityType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryStatus,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.booking import (
    BookingLinkBuilder,
    classify_external_link_url,
    classify_transport_booking,
    partition_booking_and_informational_links,
)
from planmytravel.planning.editor import parse_trip_constraints
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.interfaces import AttractionCandidate, PlanningConstraints
from planmytravel.planning.money import FXRate, FXRateTable
from planmytravel.planning.restaurants import (
    check_meal_suitability,
    classify_restaurant_pricing,
    pick_best_restaurant_for_slot,
    score_and_rank_restaurants,
)
from planmytravel.planning.scheduler import BalancedScheduleBuilder
from planmytravel.schemas.requirements import Budget, TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    AccommodationTier,
    Attraction,
    BudgetEstimate,
    HotelOption,
    PracticalInfo,
    ResearchContent,
    ResearchSource,
    RestaurantRecommendation,
    Transportation,
    VerificationStatus,
)
from planmytravel.services.booking_service import _filter_links, _pick_primary_link
from planmytravel.services.pdf_export_service import render_trip_pdf_bytes
from planmytravel.services.trip_snapshot import _map_bookings, _map_itinerary
from planmytravel.worker.runner import _preserve_selected_hotels_across_refresh


def _fx_jpy_to_usd() -> FXRateTable:
    return FXRateTable(
        [
            FXRate(
                base_currency="USD",
                quote_currency="JPY",
                rate=Decimal("150.0"),
                rate_date=dt.date(2026, 12, 7),
                provider="frankfurter",
                retrieved_at=dt.datetime.now(dt.UTC),
            )
        ]
    )


def test_restaurant_pricing_fx_and_unknown_never_assumed_affordable() -> None:
    fx = _fx_jpy_to_usd()
    tier_cheap, afford_cheap, conv_cheap = classify_restaurant_pricing(
        price_amount=1500.0,
        price_currency="JPY",
        target_currency="USD",
        fx_rates=fx,
        per_meal_food_budget=25.0,
    )
    assert conv_cheap == 10.0
    assert tier_cheap == "budget"
    assert afford_cheap == "within_budget"

    tier_exp, afford_exp, conv_exp = classify_restaurant_pricing(
        price_amount=9000.0,
        price_currency="JPY",
        target_currency="USD",
        fx_rates=fx,
        per_meal_food_budget=25.0,
    )
    assert conv_exp == 60.0
    assert tier_exp == "premium"
    assert afford_exp == "above_budget"

    tier_unk, afford_unk, conv_unk = classify_restaurant_pricing(
        price_amount=None,
        price_currency=None,
        target_currency="USD",
        fx_rates=fx,
        per_meal_food_budget=25.0,
    )
    assert tier_unk == "unknown"
    assert afford_unk == "unverified"
    assert conv_unk is None

    # Unconverted foreign price without FX stays unverified
    _, afford_no_fx, conv_no_fx = classify_restaurant_pricing(
        price_amount=1500.0,
        price_currency="JPY",
        target_currency="USD",
        fx_rates=None,
        per_meal_food_budget=25.0,
    )
    assert afford_no_fx == "unverified"
    assert conv_no_fx is None


def test_restaurant_opening_hours_meal_suitability_and_no_invented_certification() -> None:
    breakfast_only = {
        "name": "Morning Bakery",
        "cuisine": "Bakery",
        "meal_types": ["breakfast"],
        "opening_hours": "07:00 - 11:30",
        "description": "Fresh croissants and coffee",
    }
    dinner_ok, _, _ = check_meal_suitability(
        breakfast_only,
        meal_type="dinner",
        target_start_minutes=19 * 60,
        target_end_minutes=20 * 60 + 30,
    )
    assert dinner_ok is False

    closed_mon = {
        "name": "Izakaya Shun",
        "cuisine": "Japanese",
        "meal_types": ["dinner"],
        "opening_hours": "17:00 - 23:00 (Closed Mondays)",
        "description": "Casual skewers",
    }
    mon_ok, _, mon_verified = check_meal_suitability(
        closed_mon,
        meal_type="dinner",
        target_start_minutes=19 * 60,
        target_end_minutes=20 * 60 + 30,
        day_date=dt.date(2026, 12, 7),  # Monday
    )
    assert mon_ok is False
    assert mon_verified is True

    tue_ok, _, tue_verified = check_meal_suitability(
        closed_mon,
        meal_type="dinner",
        target_start_minutes=19 * 60,
        target_end_minutes=20 * 60 + 30,
        day_date=dt.date(2026, 12, 8),  # Tuesday
    )
    assert tue_ok is True
    assert tue_verified is True

    # Unknown hours: allowed but strictly marked unverified
    unknown_spot = {
        "name": "Neighborhood Ramen",
        "cuisine": "Ramen",
        "description": "Rich broth ramen bowl",
    }
    unk_ok, _, unk_verified = check_meal_suitability(
        unknown_spot,
        meal_type="lunch",
        target_start_minutes=12 * 60 + 30,
        target_end_minutes=13 * 60 + 45,
    )
    assert unk_ok is True
    assert unk_verified is False

    ranked = score_and_rank_restaurants(
        [
            RestaurantRecommendation(
                name="Neighborhood Ramen",
                cuisine="Ramen",
                description="Rich broth ramen bowl",
            )
        ],
        destination="Tokyo",
        requirements=TripRequirements(
            destination="Tokyo",
            duration_days=3,
            special_requirements=["vegan"],
            budget=Budget(amount=1000, currency="USD"),
        ),
    )
    assert ranked[0].dietary_tags == []  # never invents vegan tag


def test_restaurant_diversity_across_multiday_itinerary_never_loops() -> None:
    restaurants = [
        {
            "name": "Spot Alpha",
            "cuisine": "Japanese",
            "area": "Shinjuku",
            "price_amount": 18,
            "price_currency": "USD",
        },
        {
            "name": "Spot Beta",
            "cuisine": "Ramen",
            "area": "Shinjuku",
            "price_amount": 14,
            "price_currency": "USD",
        },
        {
            "name": "Spot Gamma",
            "cuisine": "Sushi",
            "area": "Ginza",
            "price_amount": 28,
            "price_currency": "USD",
        },
    ]
    used: set[str] = set()
    recent: list[str] = []
    picks = []
    for _ in range(5):
        rest, _, _ = pick_best_restaurant_for_slot(
            restaurants,
            meal_type="dinner",
            target_start_minutes=19 * 60,
            target_end_minutes=20 * 60 + 30,
            destination="Tokyo",
            zone="Shinjuku",
            per_meal_food_budget=25.0,
            target_currency="USD",
            used_identities=used,
            recent_cuisines=recent,
        )
        picks.append(rest["name"] if rest else None)

    assert len([p for p in picks if p is not None]) == 3
    assert len(set(p for p in picks if p is not None)) == 3
    assert picks[3] is None
    assert picks[4] is None

    # Full scheduler over 4 days with 3 restaurants emits generic meal blocks instead of repeating
    constraints = PlanningConstraints(
        days_count=4,
        destination="Tokyo",
        budget_currency="USD",
        restaurants=restaurants,
    )
    plan = BalancedScheduleBuilder().build_full_plan([], constraints)
    meal_titles = [
        act.title
        for day in plan.days
        for act in day.activities
        if act.activity_type == "meal"
    ]
    named_meals = [t for t in meal_titles if ":" in t]
    assert len(named_meals) == len(set(named_meals))
    assert any("Midday Lunch Break" in t or "Evening Dinner" in t for t in meal_titles)


def test_accommodation_anchoring_multicity_and_missing_coords() -> None:
    # Selected hotel overrides recommended_tier & matches city-specific days
    research_data = {
        "accommodation": {
            "recommended_tier": "premium",
            "hotels": [
                {
                    "id": "hotel-tokyo",
                    "name": "Hotel Gracery Shinjuku",
                    "tier": "midrange",
                    "neighborhood": "Shinjuku, Tokyo",
                    "latitude": 35.6955,
                    "longitude": 139.7021,
                    "is_selected": True,
                },
                {
                    "id": "hotel-kyoto",
                    "name": "The Thousand Kyoto",
                    "tier": "midrange",
                    "neighborhood": "Kyoto Station, Kyoto",
                    "latitude": 34.9866,
                    "longitude": 135.7606,
                    "is_selected": False,
                },
            ],
        },
        "restaurants": [],
    }
    constraints = parse_trip_constraints(
        {
            "destination": "Japan",
            "duration_days": 2,
            "departure_location": "Mumbai",
            "confirmed_destinations": ["Tokyo", "Kyoto"],
            "destination_scope_mode": "multi_region",
        },
        research_data=research_data,
    )
    assert constraints.selected_accommodation is not None
    assert constraints.selected_accommodation["name"] == "Hotel Gracery Shinjuku"

    tokyo_att = AttractionCandidate(
        id="att-1",
        name="Meiji Jingu",
        category="shrine",
        description="Shinto shrine in Shibuya",
        latitude=35.6764,
        longitude=139.6993,
        location_name="Shibuya, Tokyo",
        geographic_zone="Shibuya, Tokyo",
    )
    kyoto_att = AttractionCandidate(
        id="att-2",
        name="Fushimi Inari Shrine",
        category="shrine",
        description="Mountain shrine in Kyoto",
        latitude=34.9671,
        longitude=135.7727,
        location_name="Fushimi, Kyoto",
        geographic_zone="Fushimi, Kyoto",
    )

    plan = BalancedScheduleBuilder().build_full_plan([tokyo_att, kyoto_att], constraints)
    for day in plan.days:
        day_locs = " ".join(a.location_name or "" for a in day.activities).lower()
        if "kyoto" in day_locs and day.accommodation_anchor:
            assert "tokyo" not in day.accommodation_anchor["name"].lower()
            assert "kyoto" in day.accommodation_anchor["name"].lower()
        elif "shibuya" in day_locs and day.accommodation_anchor:
            assert day.accommodation_anchor["name"] == "Hotel Gracery Shinjuku"
            assert day.accommodation_anchor["selection_source"] == "user_selected"

    # Missing hotel coordinates degrade gracefully without inventing coordinates
    uncoord_constraints = PlanningConstraints(
        days_count=1,
        destination="Kyoto",
        departure_location="Tokyo",
        selected_accommodation={
            "id": "hotel-nocoord",
            "name": "Gion Ryokan",
            "neighborhood": "Gion",
            "latitude": None,
            "longitude": None,
            "is_selected": True,
        },
    )
    plan_nocoord = BalancedScheduleBuilder().build_full_plan([kyoto_att], uncoord_constraints)
    anchor_nocoord = plan_nocoord.days[0].accommodation_anchor
    assert anchor_nocoord is not None
    assert anchor_nocoord["has_valid_coordinates"] is False
    assert anchor_nocoord["latitude"] is None
    assert anchor_nocoord["longitude"] is None
    checkin = next(a for a in plan_nocoord.days[0].activities if a.activity_type == "lodging")
    assert "Gion Ryokan" in checkin.title
    assert checkin.latitude is None


def test_preserve_selected_hotels_across_full_refresh() -> None:
    prev_payload = {
        "accommodation": {
            "recommended_tier": "premium",
            "hotels": [
                {"id": "h-old", "name": "Hotel Century Southern Tower", "is_selected": True}
            ],
        }
    }
    fresh_with_match = ResearchContent(
        destination="Tokyo",
        overview="Tokyo overview",
        transportation=Transportation(overview="Train and subway"),
        accommodation=Accommodation(
            overview="Stay central",
            recommended_tier=AccommodationTier.PREMIUM,
            hotels=[
                HotelOption(id="h-new-1", name="Park Hyatt Tokyo", is_selected=False),
                HotelOption(id="h-new-2", name="Hotel Century Southern Tower", is_selected=False),
            ],
        ),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(currency="USD"),
    )
    preserved = _preserve_selected_hotels_across_refresh(prev_payload, fresh_with_match)
    sel = [h.name for h in preserved.accommodation.hotels if h.is_selected]
    assert sel == ["Hotel Century Southern Tower"]

    # If selected hotel disappears on refresh, do not silently select an unrelated hotel
    fresh_without_match = ResearchContent(
        destination="Tokyo",
        overview="Tokyo overview",
        transportation=Transportation(overview="Train and subway"),
        accommodation=Accommodation(
            overview="Stay central",
            recommended_tier=AccommodationTier.PREMIUM,
            hotels=[HotelOption(id="h-other", name="Another Hotel", is_selected=False)],
        ),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(currency="USD"),
    )
    cleared = _preserve_selected_hotels_across_refresh(prev_payload, fresh_without_match)
    assert all(not h.is_selected for h in cleared.accommodation.hotels)


def test_booking_link_classification_filters_informational_and_unsafe_urls() -> None:
    assert (
        classify_external_link_url(
            "https://en.wikipedia.org/wiki/Kinkaku-ji", link_type="official"
        )
        == "informational"
    )
    assert (
        classify_external_link_url(
            "https://www.japan-guide.com/e/e3908.html", link_type="listing"
        )
        == "informational"
    )
    assert (
        classify_external_link_url(
            "https://example.com/blog/best-tokyo-ramen", link_type="official"
        )
        == "informational"
    )
    assert (
        classify_external_link_url("https://www.booking.com/hotel/jp/machiya.html")
        == "direct_booking"
    )
    assert (
        classify_external_link_url("https://www.booking.com/searchresults.html?ss=Tokyo")
        == "search_results"
    )
    assert (
        classify_external_link_url(
            "https://shinkansen-official.jp/tickets/", link_type="official"
        )
        == "official_provider"
    )
    assert classify_external_link_url("javascript:alert(1)") == "unavailable"
    assert classify_external_link_url("http://127.0.0.1:3000/trip") == "unavailable"

    exp_links = BookingLinkBuilder.experience_links(
        name="Kinkaku-ji Temple",
        destination="Kyoto",
        official_url="https://en.wikipedia.org/wiki/Kinkaku-ji",
        category="temple",
    )
    assert all(link.link_type != "informational" for link in exp_links)
    assert all("wikipedia.org" not in link.url for link in exp_links)

    # Normalization places informational sources into informational_links, not booking_links
    norm_attrs = normalize_attractions(
        [
            Attraction(
                name="Kinkaku-ji",
                category="temple",
                description="Zen pavilion",
                source_ids=["s1"],
            )
        ],
        destination="Kyoto",
        source_map={
            "s1": ResearchSource(
                id="s1",
                title="Kinkaku-ji - Wikipedia",
                url="https://en.wikipedia.org/wiki/Kinkaku-ji",
                domain="en.wikipedia.org",
                verification=VerificationStatus.VERIFIED,
                retrieved_at=dt.datetime.now(dt.UTC),
            )
        },
        evidence=None,
        default_currency="USD",
        now=dt.datetime.now(dt.UTC),
        enricher=ImageEnricher(allow_category_fallback=False),
    )
    assert len(norm_attrs) == 1
    assert all("wikipedia.org" not in link.url for link in norm_attrs[0].booking_links)
    assert any("wikipedia.org" in link.url for link in norm_attrs[0].informational_links)

    # Service-level filter rejects informational & unsafe links
    filtered = _filter_links(
        BookingLinkBuilder.informational_links_for_urls(
            ["https://www.lonelyplanet.com/japan/kyoto"]
        ),
        disallowed_hosts=set(),
    )
    assert filtered == []
    assert _pick_primary_link(filtered) == (None, None)

    actionable, informational = partition_booking_and_informational_links(
        [
            {
                "label": "Guide",
                "url": "https://www.japan-guide.com/e/e2158.html",
                "provider": "japan-guide",
                "link_type": "official",
            },
            {
                "label": "Book",
                "url": "https://www.booking.com/hotel/jp/test.html",
                "provider": "Booking.com",
                "link_type": "listing",
            },
            {
                "label": "Bad",
                "url": "javascript:void(0)",
                "provider": "XSS",
                "link_type": "official",
            },
        ]
    )
    assert len(actionable) == 1
    assert actionable[0]["link_type"] == "direct_booking"
    assert len(informational) == 1
    assert informational[0]["link_type"] == "informational"


def test_transport_classification_distinguishes_airport_transfer_from_flights() -> None:
    assert (
        classify_transport_booking(
            "Narita Express Airport Transfer", transfer_category="airport_transfer"
        )
        == "airport_transfers"
    )
    assert (
        classify_transport_booking(
            "Airport Transfer to Hotel", description="Shuttle from Tokyo Airport"
        )
        == "airport_transfers"
    )
    assert classify_transport_booking("Nonstop Flight: Mumbai to Tokyo", mode="Flight") == "flights"
    assert (
        classify_transport_booking("JR Tokaido Shinkansen Tokyo to Kyoto", mode="Train")
        == "rail_journeys"
    )
    assert classify_transport_booking("Highway Bus to Hakone", mode="Bus") == "intercity_transport"
    assert (
        classify_transport_booking("Tokyo Metro Suica Pass", transfer_category="local_transit")
        == "local_transport"
    )


def test_snapshot_and_pdf_preserve_privacy_and_anchor() -> None:
    now = dt.datetime.now(dt.UTC)
    trip_id = uuid.uuid4()
    trip = Trip(
        id=trip_id,
        status=TripStatus.CONFIRMED,
        requirements={
            "destination": "Kyoto",
            "duration_days": 2,
            "travellers": 2,
            "budget": {"amount": 1500, "currency": "USD"},
        },
    )
    day1 = ItineraryDay(
        id=uuid.uuid4(),
        day_number=1,
        date=dt.date(2026, 12, 10),
        title="Gion Exploration",
        activities=[
            ItineraryActivity(
                id=uuid.uuid4(),
                order_index=0,
                title="Lunch: Gion Karyo",
                activity_type=ActivityType.MEAL,
                start_time="12:30",
                end_time="13:45",
                duration_minutes=75,
                location_name="Gion",
                metadata_={
                    "price_tier": "midrange",
                    "affordability_status": "within_budget",
                    "opening_hours_verified": False,
                },
            )
        ],
    )
    itin = Itinerary(
        id=uuid.uuid4(),
        trip_id=trip_id,
        version_number=1,
        status=ItineraryStatus.DRAFT,
        title="Kyoto 2-Day Plan",
        currency="USD",
        generation_metadata={
            "day_details": {
                "1": {
                    "geographic_zone": "Gion",
                    "accommodation_anchor": {
                        "name": "The Thousand Kyoto",
                        "neighborhood": "Kyoto Station",
                    },
                }
            }
        },
        days=[day1],
    )
    mapped_it = _map_itinerary(itin)
    assert mapped_it is not None
    assert mapped_it.days[0].accommodation_anchor_name == "The Thousand Kyoto"
    assert mapped_it.days[0].activities[0].price_tier == "midrange"
    assert mapped_it.days[0].activities[0].opening_hours_verified is False

    airport_booking = TripBooking(
        id=uuid.uuid4(),
        trip_id=trip_id,
        category=BookingCategory.AIRPORT_TRANSFERS.value,
        title="Kansai Airport Transfer",
        booking_status=BookingStatus.BOOKED.value,
        is_manual=False,
        external_provider_name=None,
        external_booking_url=None,
        alternative_links=[],
        price_status=BookingPriceFreshness.UNAVAILABLE.value,
        booking_reference="TOP-SECRET-REF-999",
        user_notes="Private pickup gate note",
        created_at=now,
        updated_at=now,
    )
    _, mapped_bookings = _map_bookings(trip, [airport_booking], target_currency="USD")
    assert mapped_bookings[0].category == "airport_transfers"
    assert mapped_bookings[0].primary_link_type == "unavailable"
    dumped = mapped_bookings[0].model_dump_json()
    assert "TOP-SECRET-REF-999" not in dumped
    assert "Private pickup gate note" not in dumped

    from planmytravel.schemas.requirements import TravelDates
    from planmytravel.schemas.sharing import SharedTripOverview, SharedTripResponse

    snapshot = SharedTripResponse(
        is_read_only=True,
        shared_at=now,
        overview=SharedTripOverview(
            display_name="Kyoto Escape",
            destination="Kyoto",
            duration_days=2,
            travellers=2,
            travel_dates=TravelDates(
                start_date=dt.date(2026, 12, 10), end_date=dt.date(2026, 12, 11)
            ),
        ),
        itinerary=mapped_it,
        bookings=mapped_bookings,
    )
    pdf_bytes = render_trip_pdf_bytes(snapshot)
    assert len(pdf_bytes) > 500
    assert b"TOP-SECRET-REF-999" not in pdf_bytes
    assert b"Private pickup gate note" not in pdf_bytes
