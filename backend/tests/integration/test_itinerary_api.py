from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.research import ResearchJob, ResearchJobStatus, ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from tests.conftest import issue_test_guest_headers


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as async_client:
        yield async_client


async def make_test_trip(
    session: AsyncSession, settings: Settings
) -> tuple[Trip, dict[str, str]]:
    guest_id, hdrs = await issue_test_guest_headers(session, settings)
    trip = Trip(
        guest_session_id=guest_id,
        status=TripStatus.CONFIRMED,
        requirements={"destination": "Tokyo", "duration_days": 3},
    )
    session.add(trip)
    await session.flush()
    return trip, hdrs


@pytest.mark.asyncio
async def test_itinerary_endpoints_full_lifecycle(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip, hdrs = await make_test_trip(db_session, settings)
    await db_session.commit()

    # 1. Initially active itinerary is null
    res = await client.get(
        f"/api/v1/trips/{trip.id}/itineraries/active",
        headers=hdrs,
    )
    assert res.status_code == 200
    assert res.json() is None

    # 2. Create itinerary (POST 201)
    payload = {
        "title": "3 Days in Tokyo",
        "description": "Best spots",
        "currency": "USD",
        "total_cost": 500.0,
        "is_active": True,
        "days": [
            {
                "day_number": 1,
                "title": "Asakusa Day",
                "activities": [
                    {
                        "title": "Senso-ji",
                        "activity_type": "attraction",
                        "start_time": "09:00",
                        "duration_minutes": 120,
                    },
                    {
                        "title": "Tokyo Skytree",
                        "activity_type": "attraction",
                        "start_time": "14:00",
                        "duration_minutes": 90,
                    },
                ],
            },
            {
                "day_number": 2,
                "title": "Shibuya Day",
                "activities": [],
            },
        ],
    }

    create_res = await client.post(
        f"/api/v1/trips/{trip.id}/itineraries",
        headers=hdrs,
        json=payload,
    )
    assert create_res.status_code == 201
    itinerary_data = create_res.json()
    itinerary_id = itinerary_data["id"]
    assert itinerary_data["version_number"] == 1
    assert itinerary_data["is_active"] is True
    assert itinerary_data["days_count"] == 2
    assert itinerary_data["activities_count"] == 2

    # 3. Get active itinerary
    active_res = await client.get(
        f"/api/v1/trips/{trip.id}/itineraries/active",
        headers=hdrs,
    )
    assert active_res.status_code == 200
    assert active_res.json()["id"] == itinerary_id

    # 4. List versions
    versions_res = await client.get(
        f"/api/v1/trips/{trip.id}/itineraries",
        headers=hdrs,
    )
    assert versions_res.status_code == 200
    versions = versions_res.json()
    assert len(versions) == 1
    assert versions[0]["version_number"] == 1

    # 5. Get day 1 details
    day_res = await client.get(
        f"/api/v1/trips/{trip.id}/itineraries/{itinerary_id}/days/1",
        headers=hdrs,
    )
    assert day_res.status_code == 200
    day_data = day_res.json()
    assert day_data["day_number"] == 1
    assert len(day_data["activities"]) == 2
    act_1_id = day_data["activities"][0]["id"]
    act_2_id = day_data["activities"][1]["id"]

    # 6. Add custom activity to day 1
    add_act_res = await client.post(
        f"/api/v1/trips/{trip.id}/itineraries/{itinerary_id}/days/1/activities",
        headers=hdrs,
        json={
            "title": "Evening Ramen",
            "activity_type": "meal",
            "start_time": "18:30",
            "cost_amount": 15.0,
        },
    )
    assert add_act_res.status_code == 201
    new_act = add_act_res.json()
    assert new_act["title"] == "Evening Ramen"
    assert new_act["order_index"] == 2
    act_3_id = new_act["id"]

    # 7. Edit an activity
    patch_act_res = await client.patch(
        f"/api/v1/trips/{trip.id}/itineraries/{itinerary_id}/activities/{act_3_id}",
        headers=hdrs,
        json={"title": "Special Ramen Feast", "cost_amount": 20.0},
    )
    assert patch_act_res.status_code == 200
    assert patch_act_res.json()["title"] == "Special Ramen Feast"
    assert patch_act_res.json()["is_manually_edited"] is True

    # 8. Reorder activities
    reorder_res = await client.post(
        f"/api/v1/trips/{trip.id}/itineraries/{itinerary_id}/days/1/reorder",
        headers=hdrs,
        json={"activity_ids": [act_3_id, act_1_id, act_2_id]},
    )
    assert reorder_res.status_code == 200
    reordered_acts = reorder_res.json()
    assert [a["id"] for a in reordered_acts] == [act_3_id, act_1_id, act_2_id]
    assert [a["order_index"] for a in reordered_acts] == [0, 1, 2]

    # 9. Delete an activity
    delete_res = await client.delete(
        f"/api/v1/trips/{trip.id}/itineraries/{itinerary_id}/activities/{act_3_id}",
        headers=hdrs,
    )
    assert delete_res.status_code == 204

    # 10. Verify remaining activities after deletion
    refreshed_day_res = await client.get(
        f"/api/v1/trips/{trip.id}/itineraries/{itinerary_id}/days/1",
        headers=hdrs,
    )
    assert len(refreshed_day_res.json()["activities"]) == 2


@pytest.mark.asyncio
async def test_itinerary_jobs_api_lifecycle(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip, hdrs = await make_test_trip(db_session, settings)
    trip.status = TripStatus.READY_FOR_RESEARCH
    trip.requirements = {
        "departure_location": "Delhi",
        "destination": "Tokyo",
        "duration_days": 3,
        "duration_nights": 2,
        "travellers": 2,
        "rooms": 1,
        "travel_dates": {
            "precision": "exact",
            "start_date": "2027-04-01",
            "end_date": "2027-04-03",
        },
        "budget": {"amount": 50000, "currency": "INR", "basis": "total"},
    }
    r_job = ResearchJob(
        trip_id=trip.id,
        status=ResearchJobStatus.COMPLETED,
        requirements_snapshot=dict(trip.requirements),
    )
    db_session.add(r_job)
    await db_session.flush()
    db_session.add(
        ResearchResult(
            trip_id=trip.id,
            job_id=r_job.id,
            result={
                "destination": "Tokyo",
                "synthesis_status": "complete",
                "attractions": [
                    {
                        "id": "c1",
                        "name": "Temple",
                        "category": "Culture",
                        "description": "Historic temple",
                    }
                ],
            },
            sources=[],
            schema_version="5.4",
            is_active=True,
        )
    )
    await db_session.commit()

    # 1. Start generation job
    start_res = await client.post(
        f"/api/v1/trips/{trip.id}/itinerary-jobs",
        headers=hdrs,
    )
    assert start_res.status_code == 202
    job_data = start_res.json()
    assert job_data["status"] == "queued"
    job_id = job_data["id"]

    # 2. Start again is idempotent
    second_start_res = await client.post(
        f"/api/v1/trips/{trip.id}/itinerary-jobs",
        headers=hdrs,
    )
    assert second_start_res.status_code == 202
    assert second_start_res.json()["id"] == job_id

    # 3. Get latest job
    latest_res = await client.get(
        f"/api/v1/trips/{trip.id}/itinerary-jobs/latest",
        headers=hdrs,
    )
    assert latest_res.status_code == 200
    assert latest_res.json()["id"] == job_id

    # 4. Move job to awaiting_attraction_review for testing review submit
    from planmytravel.repositories.itinerary_job import ItineraryJobRepository

    repo = ItineraryJobRepository(db_session)
    await repo.claim_next(worker_id="test-worker", lease_seconds=60)
    await repo.pause_for_review(
        job_id=uuid.UUID(job_id),
        worker_id="test-worker",
        shortlist=[
            {
                "id": "c1",
                "name": "Temple",
                "selection_state": "recommended",
                "booking_links": [
                    {
                        "label": "View on Google Maps",
                        "url": "https://www.google.com/maps/search/?api=1&query=Temple",
                        "provider": "Google Maps",
                        "link_type": "map",
                        "is_external": True,
                    }
                ],
            }
        ],
    )
    await db_session.commit()

    paused_latest = await client.get(
        f"/api/v1/trips/{trip.id}/itinerary-jobs/latest",
        headers=hdrs,
    )
    assert paused_latest.status_code == 200
    assert paused_latest.json()["shortlist"][0]["booking_links"][0]["is_external"] is True

    # 5. Submit review
    review_res = await client.post(
        f"/api/v1/trips/{trip.id}/itinerary-jobs/{job_id}/review",
        headers=hdrs,
        json={"selections": {"c1": "must_visit"}},
    )
    assert review_res.status_code == 200
    updated_job = review_res.json()
    assert updated_job["status"] == "scheduling"
    assert updated_job["user_selections"] == {"c1": "must_visit"}
