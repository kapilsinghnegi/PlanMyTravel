from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import GuestSessionExpiredError, LLMProviderError, NotFoundError
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    RequirementsPatch,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.services.trip_service import TripService
from tests.conftest import FakeAgent, make_turn

COMPLETE_FIELDS = {
    "destination": "Japan",
    "duration_days": 5,
    "travel_dates": TravelDates(precision=TravelDatePrecision.MONTH, month=12),
    "departure_location": "India",
    "travellers": 1,
    "budget": Budget(amount=100_000, currency="INR"),
}


async def create_service(
    db_session: AsyncSession,
    settings: Settings,
    agent: FakeAgent,
) -> TripService:
    return TripService(session=db_session, agent=agent, settings=settings)


async def seed_trip(
    db_session: AsyncSession,
    settings: Settings,
    agent: FakeAgent,
    *,
    status: TripStatus,
    requirements: TripRequirements | None = None,
    confirmed_at: datetime | None = None,
) -> tuple[TripService, Trip]:
    service = await create_service(db_session, settings, agent)
    created = await service.create_trip(None)
    trip = await db_session.get(Trip, created.trip.id)
    assert trip is not None
    trip.status = status
    trip.requirements = (requirements or TripRequirements(**COMPLETE_FIELDS)).model_dump(
        mode="json"
    )
    trip.confirmed_at = confirmed_at
    await db_session.commit()
    return service, trip


async def test_create_trip_starts_collecting_with_all_required_fields_missing(
    db_session: AsyncSession, settings: Settings
) -> None:
    service = await create_service(db_session, settings, FakeAgent())
    response = await service.create_trip(None)

    assert response.trip.status == TripStatus.COLLECTING
    assert response.trip.missing_required_fields == [
        "destination",
        "duration_days",
        "travel_dates",
        "departure_location",
        "travellers",
        "budget",
    ]
    assert response.conversation_id
    assert response.messages == []


async def test_collection_flow_reaches_confirmation_then_ready_for_research(
    db_session: AsyncSession, settings: Settings
) -> None:
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Lovely — Japan it is. How many days will you be travelling?",
                question_field="duration_days",
                destination="Japan",
                departure_location="India",
            ),
            make_turn(
                reply="Great. When would you like to travel?",
                question_field="travel_dates",
                duration_days=5,
                travellers=1,
            ),
            make_turn(
                reply="And what budget should I keep in mind?",
                question_field="budget",
                travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12),
            ),
            make_turn(
                reply="Lovely — that gives me a clear picture.",
                budget=Budget(amount=100_000, currency="INR"),
            ),
        ]
    )
    service = await create_service(db_session, settings, agent)
    created = await service.create_trip(None)
    trip_id = created.trip.id
    guest_session_id = created.trip.guest_session_id

    first = await service.send_message(trip_id, guest_session_id, "Japan from India", None)
    assert first.trip.status == TripStatus.COLLECTING
    assert first.trip.requirements.destination == "Japan"
    assert first.trip.requirements.departure_location == "India"
    assert first.next_question is not None
    assert first.next_question.field == "duration_days"

    second = await service.send_message(trip_id, guest_session_id, "5 days, solo", None)
    assert second.trip.requirements.duration_days == 5
    assert second.trip.requirements.travellers == 1

    third = await service.send_message(trip_id, guest_session_id, "In December", None)
    assert third.trip.requirements.travel_dates is not None

    review = await service.send_message(trip_id, guest_session_id, "Under 1 lakh rupees", None)
    assert review.trip.status == TripStatus.AWAITING_CONFIRMATION
    assert review.trip.requirements.budget is not None
    assert review.trip.requirements.budget.amount == 100_000
    assert review.trip.requirements.budget.basis is None
    assert review.next_question is None
    assert any("Does this look right?" in message.content for message in review.messages)

    confirmed = await service.send_message(trip_id, guest_session_id, "Yes, go ahead", None)
    assert confirmed.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert confirmed.trip.confirmed_at is not None
    assert "preferences" in confirmed.messages[-1].content.lower()
    assert "research" in confirmed.messages[-1].content.lower()

    ready = await service.send_message(trip_id, guest_session_id, "Start researching", None)
    assert ready.trip.status == TripStatus.READY_FOR_RESEARCH
    assert ready.trip.confirmed_at is not None
    assert "ready for the research step" in ready.messages[-1].content.lower()


async def test_confirmation_is_rejected_while_required_details_are_missing(
    db_session: AsyncSession, settings: Settings
) -> None:
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Where would you like to go?",
                question_field="destination",
                duration_days=5,
            ),
        ]
    )
    service = await create_service(db_session, settings, agent)
    created = await service.create_trip(None)
    trip_id = created.trip.id
    guest_session_id = created.trip.guest_session_id

    await service.send_message(trip_id, guest_session_id, "5 days", None)
    trip = await db_session.get(Trip, trip_id)
    assert trip is not None
    trip.status = TripStatus.AWAITING_CONFIRMATION
    await db_session.commit()

    response = await service.send_message(trip_id, guest_session_id, "yes", None)

    assert response.trip.status == TripStatus.COLLECTING
    assert response.trip.confirmed_at is None
    assert response.next_question is not None
    assert response.next_question.field == "destination"


async def test_editing_details_after_confirmation_reopens_review(
    db_session: AsyncSession, settings: Settings
) -> None:
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Noted.",
                destination="Japan",
            )
        ]
    )
    service = await create_service(db_session, settings, agent)
    created = await service.create_trip(None)
    trip_id = created.trip.id
    guest_session_id = created.trip.guest_session_id

    trip = await db_session.get(Trip, trip_id)
    assert trip is not None
    trip.status = TripStatus.READY_FOR_RESEARCH
    trip.confirmed_at = datetime.now(UTC)
    trip.requirements = TripRequirements(**COMPLETE_FIELDS).model_dump(mode="json")
    await db_session.commit()

    response = await service.patch_requirements(
        trip_id,
        guest_session_id,
        RequirementsPatch(destination="Portugal"),
    )

    assert response.trip.status == TripStatus.AWAITING_CONFIRMATION
    assert response.trip.confirmed_at is None
    assert response.trip.requirements.destination == "Portugal"
    assert response.trip.requirements.budget is not None


async def test_patch_normalizes_panel_strings(db_session: AsyncSession, settings: Settings) -> None:
    service = await create_service(db_session, settings, FakeAgent())
    created = await service.create_trip(None)

    response = await service.patch_requirements(
        created.trip.id,
        created.trip.guest_session_id,
        RequirementsPatch(
            duration_days="7 days",
            budget="2 lakh INR total",
            travel_dates="December 2026",
        ),
    )

    requirements = response.trip.requirements
    assert requirements.duration_days == 7
    assert requirements.travel_dates is not None
    assert requirements.travel_dates.precision == TravelDatePrecision.MONTH_YEAR
    assert requirements.budget is not None
    assert requirements.budget.amount == 200_000
    assert requirements.budget.basis == BudgetBasis.TOTAL


async def test_repeated_client_message_id_is_idempotent(
    db_session: AsyncSession, settings: Settings
) -> None:
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Where would you like to go?",
                question_field="destination",
                duration_days=5,
            )
        ]
    )
    service = await create_service(db_session, settings, agent)
    created = await service.create_trip(None)
    trip_id = created.trip.id
    guest_session_id = created.trip.guest_session_id
    client_message_id = uuid.uuid4()

    first = await service.send_message(trip_id, guest_session_id, "5 days", client_message_id)
    second = await service.send_message(trip_id, guest_session_id, "5 days", client_message_id)

    assert len(first.messages) == 2
    assert len(second.messages) == 2
    assert len(agent.calls) == 1


async def test_guest_session_ownership_is_enforced(
    db_session: AsyncSession, settings: Settings
) -> None:
    service = await create_service(db_session, settings, FakeAgent())
    created = await service.create_trip(None)

    with pytest.raises(NotFoundError):
        await service.get_trip(created.trip.id, uuid.uuid4())


async def test_expired_guest_session_is_rejected(
    db_session: AsyncSession, settings: Settings
) -> None:
    service = await create_service(db_session, settings, FakeAgent())
    created = await service.create_trip(None)

    trip = await db_session.get(Trip, created.trip.id)
    assert trip is not None
    trip.created_at = datetime.now(UTC) - timedelta(days=60)
    await db_session.commit()

    with pytest.raises(GuestSessionExpiredError):
        await service.get_trip(created.trip.id, created.trip.guest_session_id)


async def test_ai_failure_falls_back_to_deterministic_question(
    db_session: AsyncSession, settings: Settings
) -> None:
    service = await create_service(
        db_session,
        settings,
        FakeAgent(error=LLMProviderError("The AI provider is unavailable")),
    )
    created = await service.create_trip(None)

    response = await service.send_message(
        created.trip.id,
        created.trip.guest_session_id,
        "I want to plan a trip",
        None,
    )

    assert response.trip.status == TripStatus.COLLECTING
    assert response.messages[-1].content
    assert response.next_question is not None
    assert response.next_question.field == "destination"


async def test_optional_preferences_do_not_block_research(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
    )

    response = await service.send_message(trip.id, trip.guest_session_id, "Start researching", None)

    assert response.trip.status == TripStatus.READY_FOR_RESEARCH
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert "ready for the research step" in response.messages[-1].content.lower()
    assert agent.calls == []


async def test_user_can_skip_optional_preferences(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
    )

    response = await service.send_message(trip.id, trip.guest_session_id, "Skip preferences", None)

    assert response.trip.status == TripStatus.READY_FOR_RESEARCH
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert "ready for the research step" in response.messages[-1].content.lower()
    assert agent.calls == []


async def test_user_can_supply_multiple_optional_preferences(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Lovely — I've noted all of that.",
                interests=["culture", "local food"],
                travel_style="relaxed",
                accommodation_preference="boutique hotels",
                special_requirements=["vegetarian meals"],
            )
        ]
    )
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
    )

    response = await service.send_message(
        trip.id,
        trip.guest_session_id,
        "I like culture and local food, a relaxed pace, boutique hotels and vegetarian meals",
        None,
    )

    assert response.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.interests == ["culture", "local food"]
    assert response.trip.requirements.travel_style == "relaxed"
    assert response.trip.requirements.accommodation_preference == "boutique hotels"
    assert response.trip.requirements.special_requirements == ["vegetarian meals"]
    assert agent.calls[0]["phase"] == "optional"
    assert "interests" in response.messages[-1].content.lower()


async def test_changing_an_essential_requirement_reopens_confirmation(
    db_session: AsyncSession, settings: Settings
) -> None:
    agent = FakeAgent(turns=[make_turn(reply="Noted — seven days.", duration_days=7)])
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=datetime.now(UTC),
    )

    response = await service.send_message(
        trip.id, trip.guest_session_id, "Actually, make it seven days", None
    )

    assert response.trip.status == TripStatus.AWAITING_CONFIRMATION
    assert response.trip.confirmed_at is None
    assert response.trip.requirements.duration_days == 7
    assert "Duration: 7 days" in response.messages[-1].content
    assert "reopened them for review" in response.messages[-1].content


async def test_changing_an_optional_preference_preserves_confirmation(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Noted — luxury it is.",
                accommodation_preference="luxury hotels",
                travel_style="luxury",
            )
        ]
    )
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.READY_FOR_RESEARCH,
        confirmed_at=confirmed_at,
    )

    response = await service.send_message(
        trip.id, trip.guest_session_id, "I prefer luxury hotels", None
    )

    assert response.trip.status == TripStatus.READY_FOR_RESEARCH
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.accommodation_preference == "luxury hotels"
    assert response.trip.requirements.travel_style == "luxury"
    assert "updated your preferences" in response.messages[-1].content.lower()
    assert agent.calls[0]["phase"] == "optional"


async def test_bare_acknowledgements_do_not_confirm(
    db_session: AsyncSession, settings: Settings
) -> None:
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.AWAITING_CONFIRMATION,
    )

    first = await service.send_message(trip.id, trip.guest_session_id, "Okay", None)
    second = await service.send_message(trip.id, trip.guest_session_id, "Thanks", None)

    assert first.trip.status == TripStatus.AWAITING_CONFIRMATION
    assert second.trip.status == TripStatus.AWAITING_CONFIRMATION
    assert first.trip.confirmed_at is None
    assert second.trip.confirmed_at is None
    assert "Your essential trip details are confirmed" not in second.messages[-1].content
    assert "confirm" in second.messages[-1].content.lower()
    assert first.messages[-1].content != second.messages[-1].content


async def test_acknowledgements_do_not_start_research_in_optional_phase(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
    )

    first = await service.send_message(trip.id, trip.guest_session_id, "Okay", None)
    second = await service.send_message(trip.id, trip.guest_session_id, "Thanks", None)

    assert first.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert second.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert first.trip.confirmed_at is not None
    assert first.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert second.trip.confirmed_at is not None
    assert second.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert "ready for the research step" not in second.messages[-1].content.lower()
    assert "start researching" in second.messages[-1].content.lower()
    assert first.messages[-1].content != second.messages[-1].content
    # Pure acknowledgements never re-run extraction or re-announce preferences.
    assert agent.calls == []
    assert "I've noted" not in second.messages[-1].content


async def test_no_special_requirements_is_recorded_as_explicit_none(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
    )

    response = await service.send_message(
        trip.id, trip.guest_session_id, "No special requirements", None
    )

    assert response.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.special_requirements == []


async def test_patch_optional_preferences_preserves_confirmation(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    service, trip = await seed_trip(
        db_session,
        settings,
        FakeAgent(),
        status=TripStatus.READY_FOR_RESEARCH,
        confirmed_at=confirmed_at,
    )

    response = await service.patch_requirements(
        trip.id,
        trip.guest_session_id,
        RequirementsPatch(interests=["Food"], special_requirements=[]),
    )

    assert response.trip.status == TripStatus.READY_FOR_RESEARCH
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.interests == ["Food"]
    assert response.trip.requirements.special_requirements == []
    assert "updated your preferences" in response.messages[-1].content.lower()


async def test_patch_essential_requirement_reopens_confirmation(
    db_session: AsyncSession, settings: Settings
) -> None:
    service, trip = await seed_trip(
        db_session,
        settings,
        FakeAgent(),
        status=TripStatus.READY_FOR_RESEARCH,
        confirmed_at=datetime.now(UTC),
    )

    response = await service.patch_requirements(
        trip.id,
        trip.guest_session_id,
        RequirementsPatch(duration_days=7),
    )

    assert response.trip.status == TripStatus.AWAITING_CONFIRMATION
    assert response.trip.confirmed_at is None
    assert response.trip.requirements.duration_days == 7
    assert "Duration: 7 days" in response.messages[-1].content


async def test_patch_optional_preferences_in_optional_phase_keeps_state(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    service, trip = await seed_trip(
        db_session,
        settings,
        FakeAgent(),
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
    )

    response = await service.patch_requirements(
        trip.id,
        trip.guest_session_id,
        RequirementsPatch(travel_style="relaxed"),
    )

    assert response.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.travel_style == "relaxed"


async def test_echoed_preferences_are_not_treated_as_new_updates(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="December is cool and quiet — a lovely time to visit.",
                interests=["culture"],
                travel_style="relaxed",
            )
        ]
    )
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
        requirements=TripRequirements(
            **COMPLETE_FIELDS, interests=["culture"], travel_style="relaxed"
        ),
    )

    response = await service.send_message(
        trip.id, trip.guest_session_id, "What is the weather like in December?", None
    )

    assert response.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.interests == ["culture"]
    assert response.trip.requirements.travel_style == "relaxed"
    assert "I've noted" not in response.messages[-1].content
    assert "December is cool" in response.messages[-1].content


async def test_repeated_explicit_none_is_not_treated_as_a_change_request(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.COLLECTING_OPTIONAL,
        confirmed_at=confirmed_at,
        requirements=TripRequirements(**COMPLETE_FIELDS, special_requirements=[]),
    )

    response = await service.send_message(
        trip.id, trip.guest_session_id, "No special requirements", None
    )

    assert response.trip.status == TripStatus.COLLECTING_OPTIONAL
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert response.trip.requirements.special_requirements == []
    assert "What would you like to change" not in response.messages[-1].content
    assert agent.calls == []


async def test_skip_preferences_in_ready_state_keeps_research_ready(
    db_session: AsyncSession, settings: Settings
) -> None:
    confirmed_at = datetime.now(UTC)
    agent = FakeAgent()
    service, trip = await seed_trip(
        db_session,
        settings,
        agent,
        status=TripStatus.READY_FOR_RESEARCH,
        confirmed_at=confirmed_at,
    )

    response = await service.send_message(trip.id, trip.guest_session_id, "No preferences", None)

    assert response.trip.status == TripStatus.READY_FOR_RESEARCH
    assert response.trip.confirmed_at is not None
    assert response.trip.confirmed_at.replace(tzinfo=UTC) == confirmed_at
    assert "What would you like to change" not in response.messages[-1].content
    assert agent.calls == []
