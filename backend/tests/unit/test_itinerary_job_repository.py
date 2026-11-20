import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.itinerary import (
    ItineraryJobStatus,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.itinerary_job import ItineraryJobRepository


async def _create_test_trip(session: AsyncSession) -> Trip:
    trip = Trip(
        guest_session_id=uuid.uuid4(),
        status=TripStatus.COLLECTING,
        requirements={"destination": "Rome", "duration_days": 3},
    )
    session.add(trip)
    await session.commit()
    await session.refresh(trip)
    return trip


@pytest.mark.asyncio
async def test_job_repository_create_and_claim(db_session: AsyncSession) -> None:
    trip = await _create_test_trip(db_session)
    repo = ItineraryJobRepository(db_session)

    job = await repo.create(trip_id=trip.id)
    assert job.status == ItineraryJobStatus.QUEUED
    assert job.attempts == 0
    assert job.locked_by is None
    await db_session.commit()

    # Worker claims next
    claimed = await repo.claim_next(worker_id="worker-1", lease_seconds=60)
    assert claimed is not None
    assert claimed.id == job.id
    assert claimed.locked_by == "worker-1"
    assert claimed.attempts == 1
    assert claimed.lease_expires_at is not None
    await db_session.commit()


@pytest.mark.asyncio
async def test_job_repository_pause_and_submit_review(db_session: AsyncSession) -> None:
    trip = await _create_test_trip(db_session)
    repo = ItineraryJobRepository(db_session)

    job = await repo.create(trip_id=trip.id)
    await db_session.commit()

    claimed = await repo.claim_next(worker_id="worker-1", lease_seconds=60)
    assert claimed is not None

    # Pause for attraction review: saves shortlist and frees worker lock
    shortlist = [
        {"id": "attr-1", "name": "Colosseum", "selection_state": "recommended"},
        {"id": "attr-2", "name": "Vatican", "selection_state": "recommended"},
    ]
    paused = await repo.pause_for_review(
        job_id=job.id,
        worker_id="worker-1",
        shortlist=shortlist,
    )
    assert paused is True
    await db_session.commit()

    reloaded = await repo.get_by_id(job.id)
    assert reloaded is not None
    assert reloaded.status == ItineraryJobStatus.AWAITING_ATTRACTION_REVIEW
    assert reloaded.locked_by is None
    assert len(reloaded.shortlist) == 2

    # Human user submits selections
    selections = {"attr-1": "must_visit", "attr-2": "excluded"}
    resumed = await repo.submit_review(
        job_id=job.id,
        trip_id=trip.id,
        user_selections=selections,
    )
    assert resumed is not None
    assert resumed.status == ItineraryJobStatus.SCHEDULING
    assert resumed.user_selections == selections
    await db_session.commit()

    # Claimable again by worker
    reclaimed = await repo.claim_next(worker_id="worker-2", lease_seconds=60)
    assert reclaimed is not None
    assert reclaimed.id == job.id
    assert reclaimed.locked_by == "worker-2"
