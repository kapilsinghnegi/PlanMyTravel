"""Regression tests for Task 5.4.1 shared budget calculation, duration, and sync."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.engine import apply_booking_selection, assemble_research
from planmytravel.core.config import Settings
from planmytravel.models.itinerary import ActivityType
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.budget import (
    SoftBudgetOptimizer,
    normalize_line_item_amount,
    resolve_stay_parameters,
)
from planmytravel.planning.editor import parse_trip_constraints
from planmytravel.planning.interfaces import ItineraryPlan, PlannedDay
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    DayCreateRequest,
    EditOperationSchema,
    EditOperationType,
    ItineraryCreateRequest,
    SaveCheckpointRequest,
)
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    BudgetBreakdownItem,
    BudgetDraft,
    HotelOption,
    PriceScope,
)
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.trip_service import TripService
from tests.unit.test_booking_research import _source
from tests.unit.test_itinerary_editing_and_proposals import FakeAgent
from tests.unit.test_research_engine import make_draft


def _mumbai_requirements(
    *,
    days: int = 3,
    nights: int | None = 3,
    travellers: int = 1,
    rooms: int | None = 1,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
) -> TripRequirements:
    travel_dates = (
        TravelDates(
            precision=TravelDatePrecision.RANGE,
            start_date=start_date,
            end_date=end_date,
        )
        if start_date and end_date
        else None
    )
    return TripRequirements(
        destination="Mumbai",
        duration_days=days,
        duration_nights=nights,
        travel_dates=travel_dates,
        travellers=travellers,
        rooms=rooms,
        budget=Budget(amount=25000.0, currency="INR", basis=BudgetBasis.TOTAL),
    )


def _mumbai_research_draft(
    *,
    hotel_price: float | None = 7000.0,
    hotel_scope: PriceScope = PriceScope.PER_ROOM_PER_NIGHT,
    breakdown: list[BudgetBreakdownItem] | None = None,
) -> Any:
    draft = make_draft(
        destination="Mumbai",
        budget=BudgetDraft(
            currency="INR",
            breakdown=breakdown
            if breakdown is not None
            else [
                # Intentionally reproduces LLM emitting total-like 21,000 tagged per_room_per_night
                # while structured hotel carries true 7,000 / room / night rate.
                BudgetBreakdownItem(
                    category="Accommodation",
                    amount=21000.0,
                    currency="INR",
                    scope=PriceScope.PER_ROOM_PER_NIGHT,
                ),
                BudgetBreakdownItem(
                    category="Food & Dining",
                    amount=5000.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                ),
                BudgetBreakdownItem(
                    category="Local Transport",
                    amount=3000.0,
                    currency="INR",
                    scope=PriceScope.FIXED_TOTAL,
                ),
            ],
        ),
    )
    hotels = (
        [
            HotelOption(
                name="Marine Drive Stay",
                area="South Mumbai",
                price_per_night=hotel_price,
                currency="INR",
                price_scope=hotel_scope,
            )
        ]
        if hotel_price is not None
        else [
            HotelOption(
                name="Marine Drive Stay",
                area="South Mumbai",
                price_per_night=None,
                currency="INR",
                price_scope=PriceScope.UNKNOWN,
            )
        ]
    )
    return draft.model_copy(
        update={"accommodation": draft.accommodation.model_copy(update={"hotels": hotels})}
    )


# ---------------------------------------------------------------------------
# 1. Accommodation calculations
# ---------------------------------------------------------------------------


def test_mumbai_repro_one_traveller_one_room_three_nights_is_21000() -> None:
    """Exact §1 reproducer: ₹7,000 x 3 nights x 1 room = ₹21,000 across Research & Itinerary."""
    req = _mumbai_requirements(days=3, nights=3, travellers=1, rooms=1)
    research = assemble_research(_mumbai_research_draft(), [_source("s1")], req)

    acc_item = next(b for b in research.budget.breakdown if b.category.lower() == "accommodation")
    assert acc_item.amount == pytest.approx(21000.0)
    assert acc_item.scope == PriceScope.FIXED_TOTAL
    assert acc_item.pricing_basis == "per_room_per_night"
    assert acc_item.unit_amount == pytest.approx(7000.0)
    assert acc_item.nights == 3
    assert acc_item.rooms == 1
    assert acc_item.calculation_label == "₹7,000 / room / night \u00d7 3 nights \u00d7 1 room"
    # 21,000 stay + 5,000 food + 3,000 transport = 29,000 (NOT 50,000)
    assert research.budget.total_estimate == pytest.approx(29000.0)

    constraints = parse_trip_constraints(
        req.model_dump(mode="json"),
        research_data=research.model_dump(mode="json"),
    )
    plan = ItineraryPlan(
        title="Mumbai Escape",
        description=None,
        days=[
            PlannedDay(
                day_number=d,
                date=None,
                title=f"Day {d}",
                description=None,
                notes=None,
                activities=[],
            )
            for d in range(1, 4)
        ],
        total_cost=None,
        currency="INR",
    )
    total_cost, analysis = SoftBudgetOptimizer().analyze_and_optimize(
        plan, constraints, research_data=research.model_dump(mode="json")
    )
    itin_acc = next(b for b in analysis.breakdown if b.category == "Accommodation")
    assert itin_acc.amount == pytest.approx(21000.0)
    assert itin_acc.calculation_label == "₹7,000 / room / night \u00d7 3 nights \u00d7 1 room"
    # Identical 29,000 total (NOT 92,000)
    assert total_cost == pytest.approx(29000.0)


def test_two_travellers_sharing_one_room_is_21000() -> None:
    req = _mumbai_requirements(days=3, nights=3, travellers=2, rooms=1)
    research = assemble_research(_mumbai_research_draft(), [_source("s1")], req)
    acc = next(b for b in research.budget.breakdown if b.category == "Accommodation")
    assert acc.amount == pytest.approx(21000.0)
    assert acc.rooms == 1
    assert acc.travellers == 2


def test_two_rooms_three_nights_at_7000_is_42000() -> None:
    req = _mumbai_requirements(days=3, nights=3, travellers=4, rooms=2)
    research = assemble_research(_mumbai_research_draft(), [_source("s1")], req)
    acc = next(b for b in research.budget.breakdown if b.category == "Accommodation")
    assert acc.amount == pytest.approx(42000.0)
    assert acc.calculation_label == "₹7,000 / room / night \u00d7 3 nights \u00d7 2 rooms"


def test_multiple_travellers_explicit_room_count_respected() -> None:
    # 5 travellers sharing 2 rooms -> 7,000 * 3 * 2 = 42,000 (not 5 rooms, not 3 default rooms)
    req = _mumbai_requirements(days=3, nights=3, travellers=5, rooms=2)
    research = assemble_research(_mumbai_research_draft(), [_source("s1")], req)
    acc = next(b for b in research.budget.breakdown if b.category == "Accommodation")
    assert acc.amount == pytest.approx(42000.0)
    assert acc.rooms == 2


def test_unknown_room_count_uses_documented_default_assumption() -> None:
    req = _mumbai_requirements(days=3, nights=3, travellers=3, rooms=None)
    research = assemble_research(_mumbai_research_draft(), [_source("s1")], req)
    acc = next(b for b in research.budget.breakdown if b.category == "Accommodation")
    # Default: ceil(3/2) = 2 rooms -> 7,000 * 3 * 2 = 42,000 with explicit assumption
    assert acc.amount == pytest.approx(42000.0)
    assert acc.rooms == 2
    assert acc.assumption_note is not None
    assert "Assumed 2 rooms for 3 travelers" in acc.assumption_note


def test_missing_accommodation_price_never_becomes_verified_zero() -> None:
    req = _mumbai_requirements(days=3, nights=3, travellers=1, rooms=1)
    draft = _mumbai_research_draft(
        hotel_price=None,
        breakdown=[
            BudgetBreakdownItem(
                category="Accommodation",
                amount=None,
                currency="INR",
                scope=PriceScope.UNKNOWN,
                is_missing=True,
            ),
            BudgetBreakdownItem(
                category="Food & Dining",
                amount=5000.0,
                currency="INR",
                scope=PriceScope.FIXED_TOTAL,
            ),
        ],
    )
    research = assemble_research(draft, [_source("s1")], req)
    acc = next(b for b in research.budget.breakdown if b.category == "Accommodation")
    assert acc.amount is None
    assert acc.is_missing is True
    assert acc.price_source in {"missing", "unverified"}
    assert "Accommodation" in research.budget.missing_categories
    assert research.budget.within_budget is None


def test_user_entered_accommodation_cost_not_overwritten_by_research_estimate() -> None:
    req = _mumbai_requirements(days=3, nights=3, travellers=1, rooms=1)
    draft = _mumbai_research_draft(
        hotel_price=7000.0,
        breakdown=[
            BudgetBreakdownItem(
                category="Accommodation",
                amount=15000.0,
                currency="INR",
                scope=PriceScope.FIXED_TOTAL,
                price_source="user_entered",
                note="User booked friend's guesthouse rate",
            ),
            BudgetBreakdownItem(
                category="Food & Dining",
                amount=5000.0,
                currency="INR",
                scope=PriceScope.FIXED_TOTAL,
            ),
        ],
    )
    research = assemble_research(draft, [_source("s1")], req)
    acc = next(b for b in research.budget.breakdown if b.category == "Accommodation")
    assert acc.amount == pytest.approx(15000.0)
    assert acc.price_source == "user_entered"
    assert research.budget.total_estimate == pytest.approx(20000.0)


@pytest.mark.parametrize(
    ("scope", "amount", "days", "nights", "travellers", "rooms", "expected"),
    [
        ("per_person", 2500.0, 3, 3, 2, 1, 5000.0),
        ("per_room_per_night", 7000.0, 3, 3, 2, 1, 21000.0),
        ("per_room_per_booking", 18000.0, 3, 3, 2, 2, 36000.0),
        ("per_person_per_night", 1500.0, 3, 3, 2, 1, 9000.0),
        ("per_booking", 12000.0, 3, 3, 3, 2, 12000.0),
        ("fixed_total", 21000.0, 3, 3, 3, 2, 21000.0),
        ("unknown", 7000.0, 3, 3, 1, 1, None),
    ],
)
def test_all_explicit_pricing_bases(
    scope: str,
    amount: float,
    days: int,
    nights: int,
    travellers: int,
    rooms: int,
    expected: float | None,
) -> None:
    result = normalize_line_item_amount(
        amount=amount,
        scope=scope,
        days=days,
        nights=nights,
        travellers=travellers,
        rooms=rooms,
    )
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 2. Duration & nights boundary calculations
# ---------------------------------------------------------------------------


def test_duration_three_days_and_three_nights() -> None:
    stay = resolve_stay_parameters(days=3, explicit_nights=3, travellers=1, explicit_rooms=1)
    assert stay.days == 3
    assert stay.nights == 3
    assert stay.nights_source == "explicit_nights"


def test_duration_three_days_and_two_nights() -> None:
    stay = resolve_stay_parameters(days=3, explicit_nights=2, travellers=1, explicit_rooms=1)
    assert stay.days == 3
    assert stay.nights == 2


def test_explicit_arrival_and_departure_dates_govern_nights() -> None:
    stay_3n = resolve_stay_parameters(
        days=3,
        start_date=dt.date(2026, 11, 10),
        end_date=dt.date(2026, 11, 13),
        travellers=1,
        explicit_rooms=1,
    )
    assert stay_3n.nights == 3
    assert stay_3n.nights_source == "explicit_dates"

    stay_2n = resolve_stay_parameters(
        days=3,
        start_date=dt.date(2026, 11, 10),
        end_date=dt.date(2026, 11, 12),
        travellers=1,
        explicit_rooms=1,
    )
    assert stay_2n.nights == 2
    assert stay_2n.nights_source == "explicit_dates"


def test_missing_dates_with_supplied_duration_documents_assumption() -> None:
    stay = resolve_stay_parameters(days=3, travellers=1, explicit_rooms=1)
    assert stay.nights == 2
    assert stay.nights_source == "derived_from_days"
    assert stay.nights_assumption is not None
    assert "Assumed 2 nights from 3-day duration" in stay.nights_assumption


# ---------------------------------------------------------------------------
# 3. Research & Itinerary Synchronization
# ---------------------------------------------------------------------------


def test_legacy_double_multiplied_breakdown_recovered_to_exact_21000() -> None:
    """Even if persisted research.budget.breakdown had legacy 42,000 + per_room_per_night,
    SoftBudgetOptimizer resolves from the structured hotel rate -> ₹21,000, not ₹84,000."""
    req = _mumbai_requirements(days=3, nights=3, travellers=1, rooms=1)
    legacy_research = {
        "accommodation": {
            "hotels": [
                {
                    "name": "Marine Drive Stay",
                    "price_per_night": 7000.0,
                    "currency": "INR",
                    "price_scope": "per_room_per_night",
                }
            ]
        },
        "budget": {
            "currency": "INR",
            "breakdown": [
                {
                    "category": "Accommodation",
                    "amount": 42000.0,
                    "currency": "INR",
                    "scope": "per_room_per_night",
                },
                {
                    "category": "Food & Dining",
                    "amount": 8000.0,
                    "currency": "INR",
                    "scope": "fixed_total",
                },
            ],
        },
    }
    constraints = parse_trip_constraints(req.model_dump(mode="json"), research_data=legacy_research)
    plan = ItineraryPlan(
        title="Mumbai Escape",
        description=None,
        days=[
            PlannedDay(
                day_number=d,
                date=None,
                title=f"Day {d}",
                description=None,
                notes=None,
                activities=[],
            )
            for d in range(1, 4)
        ],
        total_cost=None,
        currency="INR",
    )
    total, analysis = SoftBudgetOptimizer().analyze_and_optimize(
        plan, constraints, research_data=legacy_research
    )
    acc = next(b for b in analysis.breakdown if b.category == "Accommodation")
    assert acc.amount == pytest.approx(21000.0)
    assert total == pytest.approx(29000.0)


def test_recalculation_never_duplicates_cost_categories() -> None:
    req = _mumbai_requirements(days=3, nights=3, travellers=1, rooms=1)
    dup_draft = _mumbai_research_draft(
        breakdown=[
            BudgetBreakdownItem(
                category="Hotel",
                amount=7000.0,
                currency="INR",
                scope=PriceScope.PER_ROOM_PER_NIGHT,
            ),
            BudgetBreakdownItem(
                category="Accommodation",
                amount=7000.0,
                currency="INR",
                scope=PriceScope.PER_ROOM_PER_NIGHT,
            ),
            BudgetBreakdownItem(
                category="Food & Dining",
                amount=5000.0,
                currency="INR",
                scope=PriceScope.FIXED_TOTAL,
            ),
            BudgetBreakdownItem(
                category="Meals",
                amount=5000.0,
                currency="INR",
                scope=PriceScope.FIXED_TOTAL,
            ),
        ]
    )
    research = assemble_research(dup_draft, [_source("s1")], req)
    # Apply booking selection should also keep categories deduplicated cleanly
    hotel_id = research.accommodation.hotels[0].id
    reselected = apply_booking_selection(research, req, hotel_id=hotel_id)
    assert reselected.budget.total_estimate == pytest.approx(26000.0)
    assert len([b for b in reselected.budget.breakdown if "accom" in b.category.lower()]) == 1
    assert len([b for b in reselected.budget.breakdown if "food" in b.category.lower()]) == 1


@pytest.mark.asyncio
async def test_editing_unrelated_activity_and_restoration_sync_budget_cleanly(
    db_session: AsyncSession,
) -> None:
    settings = Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite://",
        direct_database_url="sqlite+aiosqlite://",
        groq_api_key=SecretStr("test-key"),
        llm_max_retries=0,
    )
    trip_service = TripService(session=db_session, agent=FakeAgent(turns=[]), settings=settings)
    created = await trip_service.create_trip(None)
    trip = await db_session.get(Trip, created.trip.id)
    assert trip is not None
    trip.status = TripStatus.READY_FOR_RESEARCH
    trip.requirements = _mumbai_requirements(days=3, nights=3, travellers=1, rooms=1).model_dump(
        mode="json"
    )
    guest_id = trip.guest_session_id
    await db_session.flush()

    itin_service = ItineraryService(session=db_session, settings=settings)
    v1 = await itin_service.create_itinerary(
        trip.id,
        guest_id,
        ItineraryCreateRequest(
            title="Mumbai Heritage",
            currency="INR",
            total_cost=29500.0,
            days=[
                DayCreateRequest(
                    day_number=1,
                    title="South Mumbai",
                    activities=[
                        ActivityCreateRequest(
                            title="Gateway of India",
                            activity_type=ActivityType.ATTRACTION,
                            start_time="09:00",
                            end_time="10:30",
                            cost_amount=0.0,
                            currency="INR",
                        ),
                        ActivityCreateRequest(
                            title="Museum Entry",
                            activity_type=ActivityType.ATTRACTION,
                            start_time="11:00",
                            end_time="12:30",
                            cost_amount=500.0,
                            currency="INR",
                        ),
                    ],
                ),
                DayCreateRequest(
                    day_number=2,
                    title="Bandra",
                    activities=[
                        ActivityCreateRequest(
                            title="Bandstand Walk",
                            activity_type=ActivityType.ACTIVITY,
                            start_time="10:00",
                            end_time="11:30",
                            cost_amount=0.0,
                            currency="INR",
                        )
                    ],
                ),
                DayCreateRequest(
                    day_number=3,
                    title="Colaba",
                    activities=[
                        ActivityCreateRequest(
                            title="Colaba Causeway",
                            activity_type=ActivityType.ACTIVITY,
                            start_time="10:00",
                            end_time="12:00",
                            cost_amount=0.0,
                            currency="INR",
                        )
                    ],
                ),
            ],
            generation_metadata={
                "budget_analysis": {
                    "total_estimated_cost": 29500.0,
                    "currency": "INR",
                    "breakdown": [
                        {"category": "Accommodation", "amount": 21000.0, "currency": "INR"},
                        {"category": "Activities & Entry Fees", "amount": 500.0, "currency": "INR"},
                    ],
                }
            },
        ),
    )

    # Inject research result into mocked loader for ItineraryService edits
    research_payload = assemble_research(
        _mumbai_research_draft(), [_source("s1")], TripRequirements(**trip.requirements)
    ).model_dump(mode="json")

    async def _mock_research(_tid: uuid.UUID) -> dict[str, Any]:
        return research_payload

    itin_service._load_latest_research_data = _mock_research  # type: ignore[method-assign]

    # Edit unrelated activity (rename Gateway -> Gateway Sunrise Walk) and add ₹1,000 activity
    gateway_id = v1.days[0].activities[0].id
    save_v2 = await itin_service.save_checkpoint(
        trip.id,
        guest_id,
        v1.id,
        SaveCheckpointRequest(
            operations=[
                EditOperationSchema(
                    operation_type=EditOperationType.UPDATE_ACTIVITY,
                    activity_id=gateway_id,
                    title="Gateway Sunrise Walk",
                ),
                EditOperationSchema(
                    operation_type=EditOperationType.ADD_ACTIVITY,
                    day_number=2,
                    title="Elephanta Ferry Tour",
                    start_time="13:00",
                    end_time="16:00",
                    cost_amount=1000.0,
                    currency="INR",
                ),
            ],
            expected_version_number=1,
        ),
    )
    v2 = save_v2.itinerary
    v2_meta = v2.generation_metadata["budget_analysis"]
    v2_acc = next(b for b in v2_meta["breakdown"] if b["category"] == "Accommodation")
    # Accommodation remains exactly ₹21,000; Food 5k + Transport 3k + Activities 1,500 -> 30,500
    assert v2_acc["amount"] == pytest.approx(21000.0)
    assert v2.total_cost == pytest.approx(30500.0)

    # Restore v1 -> creates v3 with v1's restored total_cost (29,500)
    v3 = await itin_service.restore_version(trip.id, guest_id, v1.id)
    assert v3.version_number == 3
    assert v3.total_cost == pytest.approx(29500.0)
