import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    GuestSessionExpiredError,
    TripNotFoundError,
)
from planmytravel.models.itinerary import (
    ActivityType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityUpdateRequest,
    DayCreateRequest,
    ItineraryCreateRequest,
    ItineraryUpdateRequest,
)
from planmytravel.services.itinerary_service import ItineraryService


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite://",
        direct_database_url="sqlite+aiosqlite://",
        guest_session_expire_days=30,
    )


async def _create_test_trip(
    session: AsyncSession, guest_session_id: uuid.UUID | None = None
) -> Trip:
    gid = guest_session_id or uuid.uuid4()
    trip = Trip(
        guest_session_id=gid,
        status=TripStatus.COLLECTING,
        requirements={"destination": "Tokyo", "duration_days": 5},
    )
    session.add(trip)
    await session.flush()
    return trip


class TestItineraryModelsAndConstraints:
    @pytest.mark.asyncio
    async def test_itinerary_cascade_delete(self, db_session: AsyncSession) -> None:
        trip = await _create_test_trip(db_session)

        itinerary = Itinerary(
            trip_id=trip.id,
            version_number=1,
            title="Tokyo Trip",
            is_active=True,
        )
        db_session.add(itinerary)
        await db_session.flush()

        day = ItineraryDay(
            itinerary_id=itinerary.id,
            day_number=1,
            title="Day 1",
        )
        db_session.add(day)
        await db_session.flush()

        activity = ItineraryActivity(
            day_id=day.id,
            order_index=0,
            title="Visit Senso-ji",
            activity_type=ActivityType.ATTRACTION,
        )
        db_session.add(activity)
        await db_session.flush()

        # Delete trip -> should cascade delete itinerary, days, and activities
        await db_session.delete(trip)
        await db_session.flush()

        repo = ItineraryRepository(db_session)
        assert await repo.get_by_id(itinerary.id) is None
        assert await repo.get_activity_by_id(activity.id) is None

    @pytest.mark.asyncio
    async def test_duplicate_version_constraint(self, db_session: AsyncSession) -> None:
        trip = await _create_test_trip(db_session)

        itinerary_1 = Itinerary(
            trip_id=trip.id,
            version_number=1,
            title="Version 1",
        )
        db_session.add(itinerary_1)
        await db_session.flush()

        itinerary_duplicate = Itinerary(
            trip_id=trip.id,
            version_number=1,  # Same version number
            title="Version 1 Duplicate",
        )
        db_session.add(itinerary_duplicate)
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()

    @pytest.mark.asyncio
    async def test_duplicate_day_number_constraint(self, db_session: AsyncSession) -> None:
        trip = await _create_test_trip(db_session)

        itinerary = Itinerary(trip_id=trip.id, version_number=1, title="V1")
        db_session.add(itinerary)
        await db_session.flush()

        day_1 = ItineraryDay(itinerary_id=itinerary.id, day_number=1, title="First Day 1")
        db_session.add(day_1)
        await db_session.flush()

        day_duplicate = ItineraryDay(itinerary_id=itinerary.id, day_number=1, title="Second Day 1")
        db_session.add(day_duplicate)
        with pytest.raises(IntegrityError):
            await db_session.flush()
        await db_session.rollback()


class TestItineraryServiceCRUD:
    @pytest.mark.asyncio
    async def test_create_and_retrieve_active_itinerary(
        self, db_session: AsyncSession, test_settings: Settings
    ) -> None:
        trip = await _create_test_trip(db_session)
        service = ItineraryService(db_session, test_settings)

        # Initially active itinerary is None
        assert await service.get_active_itinerary(trip.id, trip.guest_session_id) is None

        # Create itinerary with days and activities
        payload = ItineraryCreateRequest(
            title="5-Day Tokyo Highlights",
            description="Cultural exploration",
            currency="JPY",
            total_cost=75000.0,
            days=[
                DayCreateRequest(
                    day_number=1,
                    date=date(2026, 4, 10),
                    title="Historic Asakusa",
                    description="Old Tokyo vibe",
                    activities=[
                        ActivityCreateRequest(
                            title="Senso-ji Temple",
                            activity_type=ActivityType.ATTRACTION,
                            start_time="09:00",
                            end_time="11:30",
                            duration_minutes=150,
                            location_name="Senso-ji",
                            latitude=35.7148,
                            longitude=139.7967,
                            cost_amount=0.0,
                        ),
                        ActivityCreateRequest(
                            title="Lunch at Nakamise",
                            activity_type=ActivityType.MEAL,
                            start_time="12:00",
                            duration_minutes=60,
                            cost_amount=2500.0,
                        ),
                    ],
                ),
                DayCreateRequest(
                    day_number=2,
                    title="Modern Shibuya",
                    activities=[
                        ActivityCreateRequest(
                            title="Shibuya Sky",
                            activity_type=ActivityType.ATTRACTION,
                            duration_minutes=90,
                            cost_amount=2000.0,
                        )
                    ],
                ),
            ],
        )

        created = await service.create_itinerary(trip.id, trip.guest_session_id, payload)
        assert created.version_number == 1
        assert created.is_active is True
        assert created.title == "5-Day Tokyo Highlights"
        assert created.days_count == 2
        assert created.activities_count == 3
        assert len(created.days[0].activities) == 2
        assert created.days[0].activities[0].title == "Senso-ji Temple"

        # Check get_active_itinerary
        active = await service.get_active_itinerary(trip.id, trip.guest_session_id)
        assert active is not None
        assert active.id == created.id

    @pytest.mark.asyncio
    async def test_version_isolation_and_switching(
        self, db_session: AsyncSession, test_settings: Settings
    ) -> None:
        trip = await _create_test_trip(db_session)
        service = ItineraryService(db_session, test_settings)

        # Create version 1
        v1 = await service.create_itinerary(
            trip.id,
            trip.guest_session_id,
            ItineraryCreateRequest(title="Itinerary v1", is_active=True),
        )
        assert v1.version_number == 1
        assert v1.is_active is True

        # Create version 2 (active by default)
        v2 = await service.create_itinerary(
            trip.id,
            trip.guest_session_id,
            ItineraryCreateRequest(title="Itinerary v2", is_active=True),
        )
        assert v2.version_number == 2
        assert v2.is_active is True

        # v1 should now be inactive
        v1_refreshed = await service.get_itinerary(trip.id, trip.guest_session_id, v1.id)
        assert v1_refreshed.is_active is False

        # Active should be v2
        active = await service.get_active_itinerary(trip.id, trip.guest_session_id)
        assert active is not None
        assert active.id == v2.id

        # Switch back to v1
        await service.update_itinerary(
            trip.id,
            trip.guest_session_id,
            v1.id,
            ItineraryUpdateRequest(is_active=True),
        )
        v1_active = await service.get_active_itinerary(trip.id, trip.guest_session_id)
        assert v1_active is not None
        assert v1_active.id == v1.id

        # Listing versions returns both in descending version order
        versions = await service.list_versions(trip.id, trip.guest_session_id)
        assert len(versions) == 2
        assert [v.version_number for v in versions] == [2, 1]

    @pytest.mark.asyncio
    async def test_activity_lifecycle_add_edit_delete(
        self, db_session: AsyncSession, test_settings: Settings
    ) -> None:
        trip = await _create_test_trip(db_session)
        service = ItineraryService(db_session, test_settings)

        itinerary = await service.create_itinerary(
            trip.id,
            trip.guest_session_id,
            ItineraryCreateRequest(
                title="Trip",
                days=[DayCreateRequest(day_number=1, title="Day 1")],
            ),
        )

        # Add an activity
        act1 = await service.add_activity(
            trip.id,
            trip.guest_session_id,
            itinerary.id,
            day_number=1,
            payload=ActivityCreateRequest(
                title="Morning Walk",
                activity_type=ActivityType.RELAXATION,
                duration_minutes=45,
            ),
        )
        assert act1.title == "Morning Walk"
        assert act1.order_index == 0
        assert act1.is_custom is True
        assert act1.is_manually_edited is False

        # Add second activity
        act2 = await service.add_activity(
            trip.id,
            trip.guest_session_id,
            itinerary.id,
            day_number=1,
            payload=ActivityCreateRequest(
                title="Museum Visit",
                activity_type=ActivityType.ATTRACTION,
                duration_minutes=120,
            ),
        )
        assert act2.order_index == 1

        # Edit first activity
        updated_act1 = await service.update_activity(
            trip.id,
            trip.guest_session_id,
            itinerary.id,
            act1.id,
            payload=ActivityUpdateRequest(title="Morning Jog", duration_minutes=30),
        )
        assert updated_act1.title == "Morning Jog"
        assert updated_act1.duration_minutes == 30
        assert updated_act1.is_manually_edited is True

        # Delete first activity -> second activity should shift to order_index 0
        await service.delete_activity(trip.id, trip.guest_session_id, itinerary.id, act1.id)
        day_detail = await service.get_day(trip.id, trip.guest_session_id, itinerary.id, 1)
        assert len(day_detail.activities) == 1
        assert day_detail.activities[0].id == act2.id
        assert day_detail.activities[0].order_index == 0

    @pytest.mark.asyncio
    async def test_reorder_activities(
        self, db_session: AsyncSession, test_settings: Settings
    ) -> None:
        trip = await _create_test_trip(db_session)
        service = ItineraryService(db_session, test_settings)

        itinerary = await service.create_itinerary(
            trip.id,
            trip.guest_session_id,
            ItineraryCreateRequest(
                title="Trip",
                days=[
                    DayCreateRequest(
                        day_number=1,
                        title="Day 1",
                        activities=[
                            ActivityCreateRequest(title="Item A"),
                            ActivityCreateRequest(title="Item B"),
                            ActivityCreateRequest(title="Item C"),
                        ],
                    )
                ],
            ),
        )

        day = await service.get_day(trip.id, trip.guest_session_id, itinerary.id, 1)
        acts = day.activities
        act_a, act_b, act_c = acts[0], acts[1], acts[2]

        # Reorder to C -> A -> B
        reordered = await service.reorder_activities(
            trip.id,
            trip.guest_session_id,
            itinerary.id,
            1,
            [act_c.id, act_a.id, act_b.id],
        )

        assert [a.title for a in reordered] == ["Item C", "Item A", "Item B"]
        assert [a.order_index for a in reordered] == [0, 1, 2]

    @pytest.mark.asyncio
    async def test_guest_session_validation(
        self, db_session: AsyncSession, test_settings: Settings
    ) -> None:
        trip = await _create_test_trip(db_session)
        service = ItineraryService(db_session, test_settings)

        # Wrong guest session
        other_guest_id = uuid.uuid4()
        with pytest.raises(TripNotFoundError):
            await service.get_active_itinerary(trip.id, other_guest_id)

        # Expired guest session
        trip.created_at = datetime.now(UTC) - timedelta(days=60)
        await db_session.flush()
        with pytest.raises(GuestSessionExpiredError):
            await service.get_active_itinerary(trip.id, trip.guest_session_id)

    @pytest.mark.asyncio
    async def test_itinerary_executor_assistant_message(self, db_session: AsyncSession) -> None:
        from planmytravel.models.conversation import Conversation
        from planmytravel.models.message import MessageRole
        from planmytravel.repositories.messages import MessageRepository
        from planmytravel.services.itinerary_execution import ItineraryExecutor

        trip = await _create_test_trip(db_session)
        conversation = Conversation(trip_id=trip.id)
        db_session.add(conversation)
        await db_session.flush()

        executor = ItineraryExecutor(session_factory=None)  # type: ignore[arg-type]
        await executor._add_assistant_message(
            db_session,
            trip_id=trip.id,
            content="Your itinerary is ready!",
        )

        msg_repo = MessageRepository(db_session)
        messages = await msg_repo.list_by_conversation(conversation.id)
        assert len(messages) == 1
        assert messages[0].role == MessageRole.ASSISTANT
        assert messages[0].content == "Your itinerary is ready!"
