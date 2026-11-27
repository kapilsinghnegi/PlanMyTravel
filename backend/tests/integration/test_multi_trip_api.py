from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.api.deps import get_trip_agent
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.conversation import Conversation
from planmytravel.models.itinerary import (
    ActivityType,
    CheckpointSourceType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEditProposal,
    ItineraryGenerationJob,
    ItineraryJobStatus,
    ItineraryStatus,
    ProposalStatus,
)
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.research import (
    ResearchEvidence,
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
)
from planmytravel.models.trip import Trip, TripLifecycleStatus, TripStatus
from tests.conftest import FakeAgent, guest_headers_from_response, make_turn


@pytest_asyncio.fixture
async def multi_trip_client(
    db_session: AsyncSession,
    settings: Settings,
) -> AsyncIterator[AsyncClient]:
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Tell me more about your dates.",
                question_field="travel_dates",
                destination="Kyoto",
                duration_days=5,
            )
        ]
    )
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_trip_agent] = lambda: agent

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


async def _new_guest(client: AsyncClient) -> dict[str, str]:
    res = await client.post("/api/v1/auth/guest-session")
    assert res.status_code == 200
    headers = guest_headers_from_response(res)
    client.cookies.clear()
    return headers


async def _create_trip(
    client: AsyncClient,
    guest_headers: dict[str, str] | None = None,
) -> tuple[uuid.UUID, dict[str, str]]:
    res = await client.post("/api/v1/trips", headers=guest_headers or {}, json={})
    assert res.status_code == 201
    data = res.json()["trip"]
    resolved_headers = guest_headers or guest_headers_from_response(res)
    client.cookies.clear()
    return uuid.UUID(data["id"]), resolved_headers


async def test_list_trips_requires_guest_session(multi_trip_client: AsyncClient) -> None:
    response = await multi_trip_client.get("/api/v1/trips")
    assert response.status_code == 401
    assert response.json()["code"] == "guest_session_required"


async def test_list_trips_filters_sorts_paginates_and_derives_display_names(
    multi_trip_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    headers_a = await _new_guest(multi_trip_client)
    headers_b = await _new_guest(multi_trip_client)

    trip_draft_id, _ = await _create_trip(multi_trip_client, headers_a)
    trip_active_id, _ = await _create_trip(multi_trip_client, headers_a)
    trip_completed_id, _ = await _create_trip(multi_trip_client, headers_a)
    trip_archived_id, _ = await _create_trip(multi_trip_client, headers_a)
    other_session_trip_id, _ = await _create_trip(multi_trip_client, headers_b)

    now = datetime.now(UTC)

    # Draft trip: no departure or destination -> "Untitled draft trip"
    draft = await db_session.get(Trip, trip_draft_id)
    assert draft is not None
    draft.created_at = now - timedelta(days=3)
    draft.updated_at = now - timedelta(hours=3)

    # Active trip: both departure & destination -> "{departure} to {destination}"
    active = await db_session.get(Trip, trip_active_id)
    assert active is not None
    active.requirements = {
        "departure_location": "Mumbai",
        "destination": "Delhi",
        "duration_days": 4,
        "travellers": 2,
    }
    active.created_at = now - timedelta(days=2)
    active.updated_at = now - timedelta(minutes=5)

    # Completed older trip
    completed = await db_session.get(Trip, trip_completed_id)
    assert completed is not None
    completed.requirements = {"departure_location": "Pune", "destination": "Goa"}
    completed.lifecycle_status = TripLifecycleStatus.COMPLETED
    completed.created_at = now - timedelta(days=4)
    completed.updated_at = now - timedelta(hours=2)

    # Archived older trip (destination only -> fallback to destination name)
    archived = await db_session.get(Trip, trip_archived_id)
    assert archived is not None
    archived.requirements = {"destination": "Tokyo"}
    archived.lifecycle_status = TripLifecycleStatus.ARCHIVED
    archived.created_at = now - timedelta(days=1)
    archived.updated_at = now - timedelta(hours=1)

    other = await db_session.get(Trip, other_session_trip_id)
    assert other is not None
    other.requirements = {"departure_location": "London", "destination": "Paris"}

    await db_session.commit()

    # All trips for session A only (4 trips, session B trip excluded)
    all_res = await multi_trip_client.get("/api/v1/trips", headers=headers_a)
    assert all_res.status_code == 200
    all_data = all_res.json()
    assert all_data["total"] == 4
    assert all_data["active_count"] == 2
    assert all_data["older_count"] == 2
    assert [t["id"] for t in all_data["trips"]] == [
        str(trip_active_id),
        str(trip_archived_id),
        str(trip_completed_id),
        str(trip_draft_id),
    ]
    by_id = {t["id"]: t for t in all_data["trips"]}
    assert by_id[str(trip_draft_id)]["display_name"] == "Untitled draft trip"
    assert by_id[str(trip_active_id)]["display_name"] == "Mumbai to Delhi"
    assert by_id[str(trip_completed_id)]["display_name"] == "Pune to Goa"
    assert by_id[str(trip_archived_id)]["display_name"] == "Tokyo"

    # Active filter
    active_res = await multi_trip_client.get("/api/v1/trips?lifecycle=active", headers=headers_a)
    assert active_res.status_code == 200
    assert {t["id"] for t in active_res.json()["trips"]} == {
        str(trip_active_id),
        str(trip_draft_id),
    }

    # Older filter includes completed + archived
    older_res = await multi_trip_client.get("/api/v1/trips?lifecycle=older", headers=headers_a)
    assert older_res.status_code == 200
    assert {t["id"] for t in older_res.json()["trips"]} == {
        str(trip_completed_id),
        str(trip_archived_id),
    }

    # Search filter
    search_res = await multi_trip_client.get("/api/v1/trips?search=mumbai", headers=headers_a)
    assert search_res.status_code == 200
    assert [t["id"] for t in search_res.json()["trips"]] == [str(trip_active_id)]

    # Sort created_asc + pagination limit/offset
    page_res = await multi_trip_client.get(
        "/api/v1/trips?sort=created_asc&limit=2&offset=1",
        headers=headers_a,
    )
    assert page_res.status_code == 200
    assert page_res.json()["total"] == 4
    assert [t["id"] for t in page_res.json()["trips"]] == [
        str(trip_draft_id),
        str(trip_active_id),
    ]


async def test_update_lifecycle_validates_and_enforces_ownership(
    multi_trip_client: AsyncClient,
) -> None:
    owner_headers = await _new_guest(multi_trip_client)
    other_headers = await _new_guest(multi_trip_client)
    trip_id, _ = await _create_trip(multi_trip_client, owner_headers)

    # Mark completed
    completed_res = await multi_trip_client.patch(
        f"/api/v1/trips/{trip_id}/lifecycle",
        headers=owner_headers,
        json={"lifecycle_status": "completed"},
    )
    assert completed_res.status_code == 200
    assert completed_res.json()["lifecycle_status"] == "completed"

    # Reopen back to active
    reopen_res = await multi_trip_client.patch(
        f"/api/v1/trips/{trip_id}/lifecycle",
        headers=owner_headers,
        json={"lifecycle_status": "active"},
    )
    assert reopen_res.status_code == 200
    assert reopen_res.json()["lifecycle_status"] == "active"

    # Cross-session access hides trip existence (404)
    forbidden_res = await multi_trip_client.patch(
        f"/api/v1/trips/{trip_id}/lifecycle",
        headers=other_headers,
        json={"lifecycle_status": "archived"},
    )
    assert forbidden_res.status_code == 404

    # Invalid lifecycle value -> 422
    invalid_res = await multi_trip_client.patch(
        f"/api/v1/trips/{trip_id}/lifecycle",
        headers=owner_headers,
        json={"lifecycle_status": "deleted"},
    )
    assert invalid_res.status_code == 422


async def test_delete_trip_removes_all_related_data_safely_without_touching_sibling(
    multi_trip_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    headers = await _new_guest(multi_trip_client)
    target_trip_id, _ = await _create_trip(multi_trip_client, headers)
    sibling_trip_id, _ = await _create_trip(multi_trip_client, headers)

    target_trip = await db_session.get(Trip, target_trip_id)
    assert target_trip is not None
    target_trip.status = TripStatus.CONFIRMED
    target_trip.requirements = {"departure_location": "Bengaluru", "destination": "Jaipur"}

    # Add conversation message
    convo = (
        await db_session.execute(select(Conversation).where(Conversation.trip_id == target_trip_id))
    ).scalar_one()
    db_session.add(
        Message(
            conversation_id=convo.id,
            role=MessageRole.USER,
            content="Plan Jaipur",
            ordinal=1,
        )
    )

    # Add research job, evidence, and result
    r_job = ResearchJob(
        trip_id=target_trip_id,
        status=ResearchJobStatus.COMPLETED,
        requirements_snapshot={"destination": "Jaipur"},
    )
    db_session.add(r_job)
    await db_session.flush()
    db_session.add(
        ResearchEvidence(
            job_id=r_job.id,
            query="Jaipur attractions",
            section="attractions",
            provider="tavily",
            title="Amber Fort",
            url="https://example.com/amber-fort",
            domain="example.com",
        )
    )
    db_session.add(
        ResearchResult(
            trip_id=target_trip_id,
            job_id=r_job.id,
            result={"destination": "Jaipur"},
            sources=[],
            schema_version="5.4",
            is_active=True,
        )
    )

    # Add itinerary chain with circular FKs + finalized pointer + day + activity + proposal + job
    v1 = Itinerary(
        trip_id=target_trip_id,
        version_number=1,
        is_active=False,
        status=ItineraryStatus.FINALIZED,
        title="Jaipur V1",
        source_type=CheckpointSourceType.INITIAL_GENERATION,
        was_ever_finalized=True,
    )
    db_session.add(v1)
    await db_session.flush()

    v2 = Itinerary(
        trip_id=target_trip_id,
        version_number=2,
        is_active=True,
        status=ItineraryStatus.DRAFT,
        title="Jaipur V2",
        source_version_id=v1.id,
        parent_version_number=1,
        source_type=CheckpointSourceType.RESTORATION,
    )
    db_session.add(v2)
    await db_session.flush()

    day = ItineraryDay(itinerary_id=v2.id, day_number=1, title="Arrival Day")
    db_session.add(day)
    await db_session.flush()

    db_session.add(
        ItineraryActivity(
            day_id=day.id,
            order_index=0,
            title="Hawa Mahal",
            activity_type=ActivityType.ATTRACTION,
        )
    )
    db_session.add(
        ItineraryGenerationJob(
            trip_id=target_trip_id,
            status=ItineraryJobStatus.COMPLETED,
            itinerary_id=v2.id,
        )
    )
    db_session.add(
        ItineraryEditProposal(
            trip_id=target_trip_id,
            base_itinerary_id=v2.id,
            base_version_number=2,
            status=ProposalStatus.PENDING,
            user_request="Add dinner",
        )
    )

    target_trip.head_itinerary_id = v2.id
    target_trip.finalized_itinerary_id = v1.id
    await db_session.commit()

    del_res = await multi_trip_client.delete(f"/api/v1/trips/{target_trip_id}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted": True, "trip_id": str(target_trip_id)}

    db_session.expire_all()
    assert await db_session.get(Trip, target_trip_id) is None
    assert (
        await db_session.execute(select(ResearchJob).where(ResearchJob.trip_id == target_trip_id))
    ).scalars().all() == []
    assert (
        await db_session.execute(
            select(ResearchResult).where(ResearchResult.trip_id == target_trip_id)
        )
    ).scalars().all() == []
    assert (
        await db_session.execute(select(Itinerary).where(Itinerary.trip_id == target_trip_id))
    ).scalars().all() == []
    assert (
        await db_session.execute(
            select(ItineraryEditProposal).where(ItineraryEditProposal.trip_id == target_trip_id)
        )
    ).scalars().all() == []

    # Sibling trip remains intact
    sibling_get = await multi_trip_client.get(f"/api/v1/trips/{sibling_trip_id}", headers=headers)
    assert sibling_get.status_code == 200

    # Deleting already-deleted or non-existent trip returns 404
    second_del = await multi_trip_client.delete(f"/api/v1/trips/{target_trip_id}", headers=headers)
    assert second_del.status_code == 404


async def test_cross_session_ownership_isolation_across_trip_scoped_endpoints(
    multi_trip_client: AsyncClient,
) -> None:
    owner_headers = await _new_guest(multi_trip_client)
    stranger_headers = await _new_guest(multi_trip_client)
    trip_id, _ = await _create_trip(multi_trip_client, owner_headers)

    # Trip GET & DELETE
    assert (
        await multi_trip_client.get(f"/api/v1/trips/{trip_id}", headers=stranger_headers)
    ).status_code == 404
    assert (
        await multi_trip_client.delete(f"/api/v1/trips/{trip_id}", headers=stranger_headers)
    ).status_code == 404

    # Research endpoints
    assert (
        await multi_trip_client.get(f"/api/v1/trips/{trip_id}/research", headers=stranger_headers)
    ).status_code == 404
    assert (
        await multi_trip_client.post(f"/api/v1/trips/{trip_id}/research", headers=stranger_headers)
    ).status_code == 404

    # Itinerary, job & version endpoints
    assert (
        await multi_trip_client.get(
            f"/api/v1/trips/{trip_id}/itineraries/active", headers=stranger_headers
        )
    ).status_code == 404
    assert (
        await multi_trip_client.get(
            f"/api/v1/trips/{trip_id}/itineraries", headers=stranger_headers
        )
    ).status_code == 404
    assert (
        await multi_trip_client.get(
            f"/api/v1/trips/{trip_id}/itinerary-jobs/latest", headers=stranger_headers
        )
    ).status_code == 404
    assert (
        await multi_trip_client.post(
            f"/api/v1/trips/{trip_id}/itinerary-jobs", headers=stranger_headers
        )
    ).status_code == 404

    # Malformed trip UUID returns 422
    assert (
        await multi_trip_client.get("/api/v1/trips/not-a-uuid", headers=stranger_headers)
    ).status_code == 422
