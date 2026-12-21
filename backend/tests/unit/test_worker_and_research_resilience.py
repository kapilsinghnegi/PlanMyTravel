from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.core.config import Settings
from planmytravel.models.itinerary import ItineraryGenerationJob, ItineraryJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.schemas.research import BudgetBreakdownItem, PriceScope, Transportation
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.worker.runner import ItineraryWorker, ResearchWorker


async def test_research_worker_recovers_from_connection_reset_during_poll() -> None:
    settings = Settings(research_poll_interval=0.01)
    worker = ResearchWorker(
        settings=settings,
        session_factory=MagicMock(),
        executor=MagicMock(),
        worker_id="test-research-worker",
    )

    stop = asyncio.Event()
    attempts = 0

    async def fake_reap() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionResetError("Neon dropped idle TCP connection")
        stop.set()

    worker._reap_exhausted = fake_reap  # type: ignore[method-assign]
    worker._claim = AsyncMock(return_value=None)  # type: ignore[method-assign]

    await worker.run(stop=stop)

    assert attempts >= 2
    worker._claim.assert_awaited_once()


async def test_itinerary_worker_recovers_from_connection_reset_during_poll() -> None:
    settings = Settings(research_poll_interval=0.01)
    worker = ItineraryWorker(
        settings=settings,
        session_factory=MagicMock(),
        executor=MagicMock(),
        worker_id="test-itinerary-worker",
    )

    stop = asyncio.Event()
    attempts = 0

    async def fake_reap() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionResetError("Connection reset by peer")
        stop.set()

    worker._reap_exhausted = fake_reap  # type: ignore[method-assign]
    worker._claim = AsyncMock(return_value=None)  # type: ignore[method-assign]

    await worker.run(stop=stop)

    assert attempts >= 2
    worker._claim.assert_awaited_once()


def test_transportation_empty_overview_and_budget_scope_aliases_normalize() -> None:
    transport = Transportation(overview="   ")
    assert len(transport.overview) >= 1

    item_total = BudgetBreakdownItem(category="Accommodation", amount=500, scope="total")  # type: ignore[arg-type]
    assert item_total.scope is PriceScope.FIXED_TOTAL

    item_unknown = BudgetBreakdownItem(category="Misc", amount=100, scope="variable_rate")  # type: ignore[arg-type]
    assert item_unknown.scope is PriceScope.UNKNOWN


async def test_itinerary_executor_completes_for_authenticated_user_trip(
    db_session: AsyncSession,
) -> None:
    user = User(auth_subject=f"sub-{uuid.uuid4()}", email="owner@example.com", name="Owner")
    db_session.add(user)
    await db_session.flush()

    trip = Trip(
        owner_user_id=user.id,
        guest_session_id=None,
        status=TripStatus.READY_FOR_RESEARCH,
        requirements={
            "destination": "Jaipur",
            "duration_days": 2,
            "duration_nights": 1,
            "travellers": 2,
            "rooms": 1,
            "budget": {"amount": 30000, "currency": "INR"},
        },
    )
    db_session.add(trip)
    await db_session.flush()

    job = ItineraryGenerationJob(
        trip_id=trip.id,
        status=ItineraryJobStatus.SCHEDULING,
        locked_by="test-worker",
        shortlist=[
            {
                "id": "attr-jaipur-1",
                "name": "Hawa Mahal",
                "category": "landmark",
                "description": "Historic pink sandstone palace in Jaipur.",
                "location_name": "Jaipur",
                "geographic_zone": "Old City, Jaipur",
                "selection_state": "must_visit",
            }
        ],
        user_selections={},
    )
    db_session.add(job)
    await db_session.commit()

    session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    executor = ItineraryExecutor(session_factory=session_factory)
    job_id = job.id
    await executor.execute_job(job_id, "test-worker")

    db_session.expire_all()
    refreshed_job = await db_session.get(ItineraryGenerationJob, job_id)
    assert refreshed_job is not None
    assert refreshed_job.status == ItineraryJobStatus.COMPLETED
    assert refreshed_job.itinerary_id is not None
