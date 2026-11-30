"""Comprehensive Task 5.7 tests for pricing normalization, 3-tier grouping, and total budget."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.booking.accommodation_pricing import (
    classify_and_summarize_tiers,
    normalize_hotel_pricing,
)
from planmytravel.ai.research.engine import apply_booking_selection, assemble_research
from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.models.research import ResearchRunType
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.budget import resolve_stay_parameters
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    Accommodation,
    AccommodationTier,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetDraft,
    BudgetFitStatus,
    HotelOption,
    PriceScope,
    ResearchDraft,
    ResearchSource,
    SourceCategory,
    TaxesStatus,
    Transportation,
    VerificationStatus,
)
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.services.research_service import ResearchService


def _ahmedabad_requirements(
    *,
    budget_amount: float | None = 50_000,
    start_date: date | None = date(2026, 12, 18),
    end_date: date | None = date(2026, 12, 20),
    rooms: int | None = 1,
    travellers: int = 2,
) -> TripRequirements:
    return TripRequirements(
        destination="Ahmedabad",
        departure_location="Mumbai",
        duration_days=3,
        duration_nights=2,
        travel_dates=(
            TravelDates(
                precision=TravelDatePrecision.EXACT,
                start_date=start_date,
                end_date=end_date,
            )
            if start_date and end_date
            else TravelDates(precision=TravelDatePrecision.FLEXIBLE)
        ),
        travellers=travellers,
        rooms=rooms,
        budget=Budget(amount=budget_amount, currency="INR", basis=BudgetBasis.TOTAL)
        if budget_amount is not None
        else None,
    )


def _source(
    sid: str,
    *,
    category: SourceCategory = SourceCategory.BOOKING,
    verification: VerificationStatus = VerificationStatus.VERIFIED,
    days_ago: int = 0,
    url: str = "https://www.booking.com/hotel/in/sample-ahmedabad.html",
) -> ResearchSource:
    return ResearchSource(
        id=sid,
        title="Sample Hotel Listing",
        url=url,
        domain="booking.com",
        category=category,
        confidence=0.9,
        verification=verification,
        retrieved_at=datetime.now(UTC) - timedelta(days=days_ago),
        section="accommodation",
    )


def test_pricing_normalization_units_taxes_currency_and_freshness() -> None:
    now = datetime.now(UTC)
    req = _ahmedabad_requirements(rooms=2, travellers=3)
    stay = resolve_stay_parameters(
        days=req.duration_days,
        start_date=req.travel_dates.start_date if req.travel_dates else None,
        end_date=req.travel_dates.end_date if req.travel_dates else None,
        explicit_nights=req.duration_nights,
        travellers=req.travellers,
        explicit_rooms=req.rooms,
    )
    verified_src = _source("s1", days_ago=0)
    stale_src = _source("s2", days_ago=45)

    # 1. Per-room/night x 2 nights x 2 rooms = 4x (not multiplied by 3 travellers)
    h_room = normalize_hotel_pricing(
        HotelOption(
            name="Courtyard Stay",
            price_per_night=3500.0,
            currency="INR",
            price_scope=PriceScope.PER_ROOM_PER_NIGHT,
            taxes_note="All taxes included",
            checkin_date="2026-12-18",
            checkout_date="2026-12-20",
            listing_url="https://www.booking.com/hotel/in/courtyard.html",
            source_ids=["s1"],
        ),
        stay=stay,
        trip_currency="INR",
        matched_sources=[verified_src],
        listing_url="https://www.booking.com/hotel/in/courtyard.html",
        now=now,
    )
    assert h_room.price_per_night == 3500.0
    assert h_room.total_stay_price == 14000.0
    assert h_room.taxes_included is True
    assert h_room.taxes_status == TaxesStatus.INCLUDED
    assert h_room.price_status == BookingPriceStatus.VERIFIED_OFFER

    # 2. Per-person/night x 3 travellers x 2 nights = 6x (not multiplied by 2 rooms)
    h_person = normalize_hotel_pricing(
        HotelOption(
            name="Backpacker Hostel",
            price_per_night=900.0,
            currency="INR",
            price_scope=PriceScope.PER_PERSON_PER_NIGHT,
            price_note="₹900 per person per night plus taxes",
            source_ids=["s1"],
        ),
        stay=stay,
        trip_currency="INR",
        matched_sources=[verified_src],
        listing_url=None,
        now=now,
    )
    assert h_person.pricing_unit == "per_person_per_night"
    assert h_person.total_stay_price == 5400.0
    assert h_person.taxes_included is False
    assert h_person.taxes_status == TaxesStatus.EXCLUDED

    # 3. Total-stay price is NEVER multiplied again by nights or rooms
    h_total = normalize_hotel_pricing(
        HotelOption(
            name="Weekend Package Stay",
            price_per_night=12000.0,
            currency="INR",
            price_scope=PriceScope.FIXED_TOTAL,
            source_ids=["s1"],
        ),
        stay=stay,
        trip_currency="INR",
        matched_sources=[verified_src],
        listing_url=None,
        now=now,
    )
    assert h_total.pricing_unit == "total_stay"
    assert h_total.total_stay_price == 12000.0
    assert h_total.price_per_night == 3000.0

    # 4. Stale evidence (>14d) never gets VERIFIED_OFFER; explicit USD preserved on INR trip
    h_stale = normalize_hotel_pricing(
        HotelOption(
            name="Airport Express",
            price_note="from USD 80 per night",
            listing_url="https://www.booking.com/hotel/in/airport.html",
            checkin_date="2026-12-18",
            checkout_date="2026-12-20",
            source_ids=["s2"],
        ),
        stay=stay,
        trip_currency="INR",
        matched_sources=[stale_src],
        listing_url="https://www.booking.com/hotel/in/airport.html",
        now=now,
    )
    assert h_stale.is_starting_price is True
    assert h_stale.source_currency == "USD"

    # Ambiguous bare "$" without USD context never turns into INR
    h_amb = normalize_hotel_pricing(
        HotelOption(
            name="Ambiguous Dollar Inn",
            price_note="from $80 per night",
            source_ids=["s2"],
        ),
        stay=stay,
        trip_currency="INR",
        matched_sources=[stale_src],
        listing_url=None,
        now=now,
    )
    assert h_amb.price_per_night is None
    assert h_amb.source_currency is None
    assert h_stale.currency == "USD"
    assert h_stale.taxes_status == TaxesStatus.UNKNOWN
    assert h_stale.price_status != BookingPriceStatus.VERIFIED_OFFER

    # 5. Missing price returns UNAVAILABLE
    h_missing = normalize_hotel_pricing(
        HotelOption(name="Unpriced Inn"),
        stay=stay,
        trip_currency="INR",
        matched_sources=[],
        listing_url=None,
        now=now,
    )
    assert h_missing.price_status == BookingPriceStatus.UNAVAILABLE
    assert h_missing.total_stay_price is None


def test_tier_classification_and_no_fabricated_options() -> None:
    req = _ahmedabad_requirements(budget_amount=50_000)
    stay = resolve_stay_parameters(days=3, explicit_nights=2, travellers=2, explicit_rooms=1)

    hotels = [
        HotelOption(
            id="h-budget",
            name="Sabarmati Budget Inn",
            price_per_night=2200.0,
            total_stay_price=4400.0,
            currency="INR",
            rating=4.0,
            rank_score=74.0,
        ),
        HotelOption(
            id="h-mid",
            name="Ellisbridge Comfort Hotel",
            price_per_night=5000.0,
            total_stay_price=10000.0,
            currency="INR",
            rating=4.4,
            rank_score=86.0,
        ),
        HotelOption(
            id="h-prem",
            name="Riverfront Luxury Palace",
            price_per_night=19000.0,
            total_stay_price=38000.0,
            currency="INR",
            rating=4.8,
            rank_score=91.0,
        ),
    ]
    # Non-stay expenses 18,000 INR -> Premium makes total 56,000 (>50k), Midrange makes total 28k
    classified, tiers, rec_tier, reason = classify_and_summarize_tiers(
        hotels,
        areas=[],
        requirements=req,
        stay=stay,
        other_expenses_total=18_000.0,
        core_other_complete=True,
    )
    by_name = {h.name: h for h in classified}
    assert by_name["Sabarmati Budget Inn"].tier == AccommodationTier.BUDGET
    assert by_name["Ellisbridge Comfort Hotel"].tier == AccommodationTier.MIDRANGE
    assert by_name["Riverfront Luxury Palace"].tier == AccommodationTier.PREMIUM
    assert by_name["Riverfront Luxury Palace"].budget_fit == BudgetFitStatus.OVER_BUDGET
    assert [t.tier for t in tiers] == [
        AccommodationTier.BUDGET,
        AccommodationTier.MIDRANGE,
        AccommodationTier.PREMIUM,
    ]
    assert rec_tier == AccommodationTier.MIDRANGE
    assert "Midrange" in reason

    # Empty research: returns all 3 tiers cleanly without fabricating hotel options
    _, empty_tiers, _, _ = classify_and_summarize_tiers(
        [],
        areas=[],
        requirements=req,
        stay=stay,
    )
    assert len(empty_tiers) == 3
    assert all(t.option_count == 0 for t in empty_tiers)
    assert all(t.price_status == BookingPriceStatus.UNAVAILABLE for t in empty_tiers)
    assert all(len(t.booking_links) >= 2 for t in empty_tiers)


def test_total_trip_budget_fit_over_budget_and_manual_preservation() -> None:
    req = _ahmedabad_requirements(budget_amount=50_000)
    src = _source("s1", verification=VerificationStatus.VERIFIED)
    draft = ResearchDraft(
        destination="Ahmedabad",
        overview="Vibrant heritage and textile hub in Gujarat.",
        transportation=Transportation(overview="Direct flights and trains from Mumbai."),
        accommodation=Accommodation(
            overview="Options spanning Sabarmati Riverfront, Navrangpura, and CG Road.",
            hotels=[
                HotelOption(
                    id="h-budget",
                    name="Old City Heritage Stay",
                    area="Lal Darwaza",
                    accommodation_type="Guesthouse",
                    price_per_night=2500.0,
                    currency="INR",
                    rating=4.1,
                    source_ids=["s1"],
                ),
                HotelOption(
                    id="h-mid",
                    name="Navrangpura Courtyard",
                    area="Navrangpura",
                    accommodation_type="Hotel",
                    price_per_night=5500.0,
                    currency="INR",
                    rating=4.5,
                    source_ids=["s1"],
                ),
                HotelOption(
                    id="h-prem",
                    name="SG Highway Grand Palace",
                    area="SG Highway",
                    accommodation_type="Luxury Resort",
                    price_per_night=22000.0,
                    currency="INR",
                    rating=4.8,
                    source_ids=["s1"],
                ),
            ],
        ),
        practical_info={},
        budget=BudgetDraft(
            currency="INR",
            breakdown=[
                BudgetBreakdownItem(
                    category="Flights & Rail",
                    amount=12000.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                    price_source="user_entered",
                ),
                BudgetBreakdownItem(
                    category="Accommodation",
                    amount=11000.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                ),
                BudgetBreakdownItem(
                    category="Food & Dining",
                    amount=5500.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                ),
                BudgetBreakdownItem(
                    category="Local Transport",
                    amount=2400.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                ),
                BudgetBreakdownItem(
                    category="Activities & Entry Fees",
                    amount=1600.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                ),
            ],
        ),
    )

    content = assemble_research(draft, [src], req)
    assert content.budget.stated_budget is not None
    assert content.budget.stated_budget.amount == 50_000.0
    assert content.budget.stated_budget.basis == "total"
    assert content.budget.total_estimate is not None
    assert content.budget.per_person_estimate == round(content.budget.total_estimate / 2, 2)
    assert content.budget.within_budget is True
    assert content.budget.budget_fit in (
        BudgetFitStatus.WITHIN_BUDGET,
        BudgetFitStatus.ESTIMATED_WITHIN_BUDGET,
    )
    assert content.accommodation.recommended_tier == AccommodationTier.MIDRANGE

    # User selects Premium hotel (22,000 x 2 = 44,000 + 21,500 non-stay = 65,500 > 50,000)
    # and user_entered Flights & Rail (12,000) stays preserved
    over = apply_booking_selection(content, req, hotel_id="h-prem")
    assert over.budget.total_estimate == 65_500.0
    assert over.budget.per_person_estimate == 32_750.0
    assert over.budget.budget_fit == BudgetFitStatus.OVER_BUDGET
    assert over.budget.shortfall_amount == 15_500.0
    assert len(over.budget.adjustment_suggestions) >= 1
    flights_row = next(b for b in over.budget.breakdown if "Flights" in b.category)
    assert flights_row.amount == 12_000.0
    assert flights_row.price_source == "user_entered"


def test_booking_links_include_params_and_strip_unsafe_input() -> None:
    links = BookingLinkBuilder.hotel_search_links(
        destination="Ahmedabad\njavascript:alert(1)",
        hotel_name="Navrangpura Courtyard",
        checkin=date(2026, 12, 18),
        checkout=date(2026, 12, 20),
        guests=2,
        rooms=1,
        listing_url="http://127.0.0.1/internal",
    )
    assert all(link.url.startswith("https://") for link in links)
    assert all(link.is_search_link is True for link in links)
    booking = next(link for link in links if link.provider == "Booking.com")
    assert "checkin=2026-12-18" in booking.url
    assert "checkout=2026-12-20" in booking.url
    assert "group_adults=2" in booking.url
    assert "no_rooms=1" in booking.url


async def test_ahmedabad_end_to_end_persistence_and_selection(
    db_session: AsyncSession,
) -> None:
    """Persist and inspect a 3-day Ahmedabad trip with 2 travellers and INR 50,000 budget."""

    class _AhmedabadStubWeb:
        async def search(self, *, query: str, max_results: int = 5, search_depth: str = "basic"):
            from planmytravel.ai.research.web.types import WebResult, WebSearchResponse

            return WebSearchResponse(
                provider="stub",
                query=query,
                retrieved_at=datetime.now(UTC),
                results=[
                    WebResult(
                        title="Ahmedabad Hotels and Travel Costs",
                        url="https://www.booking.com/city/in/ahmadabad.html",
                        content=(
                            "Ahmedabad budget stays start near INR 2200/night, midrange hotels "
                            "around INR 4800/night, luxury properties around INR 16500/night."
                        ),
                    )
                ],
            )

        async def aclose(self) -> None:
            return None

    class _AhmedabadStubLLM:
        name = "stub-groq"
        model = "stub-model"

        async def complete_json(self, **kwargs: Any) -> LLMCompletion:
            return LLMCompletion(
                provider=self.name,
                model=self.model,
                data={
                    "destination": "Ahmedabad",
                    "overview": "Historic walled city, Ashram, and Gujarati culinary hub.",
                    "highlights": ["Sabarmati Ashram", "Adalaj Stepwell", "Manek Chowk"],
                    "insights": [
                        {
                            "title": "Winter season",
                            "detail": "December brings pleasant 15-28C sightseeing weather.",
                        }
                    ],
                    "attractions": [
                        {
                            "name": "Sabarmati Ashram",
                            "category": "Heritage",
                            "description": "Historic residence of Gandhi on the Sabarmati river.",
                            "location": "Sabarmati",
                            "estimated_duration": "1.5 hours",
                            "price_note": "Free entry",
                            "best_time": "Morning",
                            "source_ids": ["s1"],
                        }
                    ],
                    "local_experiences": [],
                    "restaurants": [],
                    "day_trips": [],
                    "transportation": {
                        "overview": "Mumbai-Ahmedabad trains and flights; auto/metro locally.",
                        "options": [
                            {
                                "mode": "Train",
                                "description": "Vande Bharat from Mumbai Central (~6 hours).",
                                "cost_estimate": "INR 2800 round-trip per person",
                                "source_ids": ["s1"],
                            }
                        ],
                        "routes": [
                            {
                                "mode": "train",
                                "departure_location": "Mumbai",
                                "arrival_location": "Ahmedabad",
                                "operator": "Indian Railways",
                                "duration_note": "6h 15m",
                                "price_note": "INR 2800 round trip per person",
                                "source_ids": ["s1"],
                            }
                        ],
                        "transfers": [],
                    },
                    "accommodation": {
                        "overview": "Stay around Navrangpura or Ashram Road for central access.",
                        "areas": [
                            {
                                "name": "Navrangpura & Ashram Road",
                                "description": "Central hub close to Riverfront and dining.",
                                "price_range": "INR 2,200 - INR 6,000 per night",
                                "best_for": "First-time visitors",
                                "source_ids": ["s1"],
                            }
                        ],
                        "hotels": [
                            {
                                "name": "Sabarmati Heritage Dorm & Rooms",
                                "area": "Ashram Road",
                                "accommodation_type": "Guesthouse",
                                "price_per_night": 2200.0,
                                "currency": "INR",
                                "price_note": "INR 2,200 per room per night plus taxes",
                                "rating": 4.0,
                                "source_ids": ["s1"],
                            },
                            {
                                "name": "Lemon Tree Premier The Atrium",
                                "area": "Sabarmati Riverfront",
                                "accommodation_type": "Hotel",
                                "price_per_night": 4800.0,
                                "currency": "INR",
                                "price_note": "INR 4,800 per room per night taxes included",
                                "rating": 4.4,
                                "source_ids": ["s1"],
                            },
                            {
                                "name": "The House of MG",
                                "area": "Lal Darwaza",
                                "accommodation_type": "Luxury Heritage Hotel",
                                "price_per_night": 16500.0,
                                "currency": "INR",
                                "price_note": "INR 16,500 per room per night plus taxes",
                                "rating": 4.7,
                                "source_ids": ["s1"],
                            },
                        ],
                    },
                    "practical_info": {
                        "safety": "Walkable evenings around Riverfront and Law Garden.",
                        "money": "UPI and cards accepted widely across Ahmedabad.",
                        "source_ids": ["s1"],
                    },
                    "budget": {
                        "currency": "INR",
                        "total_estimate": 26600.0,
                        "per_person_estimate": 13300.0,
                        "breakdown": [
                            {
                                "category": "Flights & Rail",
                                "amount": 5600.0,
                                "currency": "INR",
                                "scope": "fixed_total",
                            },
                            {
                                "category": "Accommodation",
                                "amount": 9600.0,
                                "currency": "INR",
                                "scope": "fixed_total",
                            },
                            {
                                "category": "Food & Dining",
                                "amount": 6000.0,
                                "currency": "INR",
                                "scope": "fixed_total",
                            },
                            {
                                "category": "Local Transport",
                                "amount": 2400.0,
                                "currency": "INR",
                                "scope": "fixed_total",
                            },
                            {
                                "category": "Activities & Entry Fees",
                                "amount": 1500.0,
                                "currency": "INR",
                                "scope": "fixed_total",
                            },
                            {
                                "category": "Other Expenses",
                                "amount": 1500.0,
                                "currency": "INR",
                                "scope": "fixed_total",
                            },
                        ],
                        "notes": ["Grounded estimate across 2 nights, 1 room, 2 travellers."],
                    },
                    "source_usage": [
                        {"source_id": "s1", "category": "booking", "section": "accommodation"}
                    ],
                },
            )

        async def aclose(self) -> None:
            return None

    req = _ahmedabad_requirements(budget_amount=50_000)
    user = User(auth_subject="sub-amd-test", email="amd@example.com", name="Amd Traveler")
    db_session.add(user)
    await db_session.flush()
    trip = Trip(
        owner_user_id=user.id,
        guest_session_id=None,
        status=TripStatus.READY_FOR_RESEARCH,
        requirements=req.model_dump(mode="json"),
    )
    db_session.add(trip)
    await db_session.flush()
    job = await ResearchJobRepository(db_session).create(
        trip_id=trip.id,
        max_attempts=2,
        run_type=ResearchRunType.FULL,
    )
    await db_session.commit()

    session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    executor = ResearchExecutor(
        settings=Settings(database_url="sqlite+aiosqlite:///:memory:"),
        session_factory=session_factory,
        web=_AhmedabadStubWeb(),  # type: ignore[arg-type]
        llm=_AhmedabadStubLLM(),  # type: ignore[arg-type]
    )
    content = await executor.run(job.id, req)
    await ResearchJobRepository(db_session).mark_completed(job=job)
    await ResearchResultRepository(db_session).add(
        trip_id=trip.id,
        job_id=job.id,
        result=content.model_dump(mode="json"),
        sources=[s.model_dump(mode="json") for s in content.sources],
        schema_version=content.schema_version,
        requirements_snapshot=req.model_dump(mode="json"),
        completeness_status=content.completeness_status.value,
    )
    await db_session.commit()

    service = ResearchService(db_session, Settings(database_url="sqlite+aiosqlite:///:memory:"))
    latest = await service.latest(trip.id, RequestIdentity.for_user(user))
    assert latest.result is not None
    assert latest.result.budget.total_estimate is not None
    assert latest.result.budget.stated_budget is not None
    assert latest.result.budget.stated_budget.amount == 50_000.0
    assert latest.result.budget.within_budget is True
    assert latest.result.budget.budget_fit in (
        BudgetFitStatus.WITHIN_BUDGET,
        BudgetFitStatus.ESTIMATED_WITHIN_BUDGET,
    )
    assert len(latest.result.accommodation.tiers) == 3
    assert latest.result.accommodation.recommended_tier == AccommodationTier.MIDRANGE

    # Select budget hotel via BookingSelectionRequest API service
    from planmytravel.schemas.research import BookingSelectionRequest

    budget_opt = next(
        h for h in latest.result.accommodation.hotels if h.tier == AccommodationTier.BUDGET
    )
    updated = await service.select_booking_option(
        trip.id,
        RequestIdentity.for_user(user),
        BookingSelectionRequest(hotel_id=budget_opt.id),
    )
    assert updated.result is not None
    assert updated.result.budget.accommodation_estimate == 4400.0
    assert updated.result.budget.within_budget is True
    assert updated.result.budget.budget_fit in (
        BudgetFitStatus.WITHIN_BUDGET,
        BudgetFitStatus.ESTIMATED_WITHIN_BUDGET,
    )
