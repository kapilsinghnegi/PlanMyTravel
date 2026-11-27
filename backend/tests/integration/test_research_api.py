from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.engine import assemble_research, build_incomplete_research
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.research import ResearchJob
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import (
    ResearchJobRepository,
    ResearchResultRepository,
)
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from tests.conftest import issue_test_guest_headers
from tests.unit.test_research_engine import make_draft, make_source


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as async_client:
        yield async_client


def full_requirements() -> TripRequirements:
    return TripRequirements(
        destination="Japan",
        duration_days=5,
        travel_dates=TravelDates(
            precision=TravelDatePrecision.EXACT,
            start_date=date(2027, 4, 1),
            end_date=date(2027, 4, 6),
        ),
        departure_location="Delhi",
        travellers=2,
        budget=Budget(amount=3000, currency="USD", basis=BudgetBasis.TOTAL),
    )


async def make_trip(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
    guest_session_id: uuid.UUID | None = None,
    status: TripStatus = TripStatus.READY_FOR_RESEARCH,
    requirements: dict[str, Any] | None = None,
) -> Trip:
    resolved_settings = settings or get_settings()
    gid, hdrs = await issue_test_guest_headers(session, resolved_settings, guest_session_id)
    session.info.setdefault("_guest_headers", {})[gid] = hdrs
    trip = Trip(
        guest_session_id=gid,
        status=status,
        requirements=requirements
        if requirements is not None
        else full_requirements().model_dump(mode="json"),
    )
    session.add(trip)
    await session.flush()
    return trip


def headers(guest_session_id: uuid.UUID, db_session: AsyncSession | None = None) -> dict[str, str]:
    if db_session is not None:
        return db_session.info.get("_guest_headers", {}).get(guest_session_id, {})
    return {}


async def test_start_research_returns_202_and_is_idempotent(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip = await make_trip(db_session, settings=settings)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["status"] == "pending"
    assert payload["trip_id"] == str(trip.id)

    duplicate = await client.post(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    assert duplicate.status_code == 202
    assert duplicate.json()["id"] == payload["id"]


async def test_start_research_requires_ready_trip(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip = await make_trip(db_session, settings=settings, status=TripStatus.COLLECTING)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )

    assert response.status_code == 409
    assert response.json()["code"] == "invalid_state_transition"


async def test_research_endpoints_enforce_ownership(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip = await make_trip(db_session, settings=settings)
    _, other_headers = await issue_test_guest_headers(db_session, settings)
    await db_session.commit()

    response = await client.post(f"/api/v1/trips/{trip.id}/research", headers=other_headers)
    assert response.status_code == 404

    missing = await client.get(f"/api/v1/trips/{trip.id}/research")
    assert missing.status_code == 401


async def test_latest_and_specific_research_return_persisted_result(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip = await make_trip(db_session, settings=settings)
    await db_session.commit()

    started = await client.post(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    job_id = uuid.UUID(started.json()["id"])

    latest = await client.get(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    assert latest.status_code == 200
    assert latest.json()["job"]["id"] == str(job_id)
    assert latest.json()["result"] is None

    content = assemble_research(
        make_draft(),
        [make_source()],
        full_requirements(),
    )
    payload = content.model_dump(mode="json")
    sources = payload.pop("sources")
    jobs = ResearchJobRepository(db_session)
    results = ResearchResultRepository(db_session)
    job = await db_session.get(ResearchJob, job_id)
    assert job is not None
    await results.add(
        job_id=job.id,
        trip_id=trip.id,
        result=payload,
        sources=sources,
        schema_version=content.schema_version,
    )
    await jobs.mark_completed(job=job)
    await db_session.commit()

    latest = await client.get(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    assert latest.status_code == 200
    body = latest.json()
    assert body["job"]["status"] == "completed"
    assert body["result"]["destination"] == "Japan"
    assert body["result"]["sources"][0]["domain"] == "example.com"
    assert body["result"]["local_experiences"][0]["name"] == "Nishiki Market"
    assert body["result"]["sources"][0]["verification"] == "unverified"
    assert body["result"]["synthesis_status"] == "complete"

    specific = await client.get(
        f"/api/v1/trips/{trip.id}/research/{job_id}",
        headers=headers(trip.guest_session_id, db_session),
    )
    assert specific.status_code == 200
    assert specific.json()["result"]["budget"]["stated_budget"]["currency"] == "USD"

    unknown = await client.get(
        f"/api/v1/trips/{trip.id}/research/{uuid.uuid4()}",
        headers=headers(trip.guest_session_id, db_session),
    )
    assert unknown.status_code == 404


async def test_incomplete_research_is_served_without_invented_content(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip = await make_trip(db_session, settings=settings)
    await db_session.commit()

    started = await client.post(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    job_id = uuid.UUID(started.json()["id"])

    content = build_incomplete_research(
        [make_source()],
        full_requirements(),
        reason="The personalized summary is temporarily unavailable.",
    )
    payload = content.model_dump(mode="json")
    sources = payload.pop("sources")
    jobs = ResearchJobRepository(db_session)
    results = ResearchResultRepository(db_session)
    job = await db_session.get(ResearchJob, job_id)
    assert job is not None
    await results.add(
        job_id=job.id,
        trip_id=trip.id,
        result=payload,
        sources=sources,
        schema_version=content.schema_version,
    )
    await jobs.mark_completed(job=job)
    await db_session.commit()

    latest = await client.get(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )

    body = latest.json()
    assert body["job"]["status"] == "completed"
    assert body["result"]["synthesis_status"] == "incomplete"
    assert body["result"]["attractions"] == []
    assert body["result"]["research_notes"]
    assert body["result"]["sources"][0]["url"] == "https://example.com/s1"


async def test_booking_selection_updates_budget_and_enforces_guest_ownership(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    trip = await make_trip(
        db_session,
        settings=settings,
        requirements=full_requirements()
        .model_copy(
            update={
                "destination": "Dehradun",
                "duration_days": 4,
                "travellers": 2,
                "budget": Budget(amount=30000, currency="INR", basis=BudgetBasis.TOTAL),
            }
        )
        .model_dump(mode="json"),
    )
    await db_session.commit()

    started = await client.post(
        f"/api/v1/trips/{trip.id}/research", headers=headers(trip.guest_session_id, db_session)
    )
    job_id = uuid.UUID(started.json()["id"])

    from planmytravel.schemas.research import HotelOption

    draft = make_draft().model_copy(
        update={
            "destination": "Dehradun",
            "budget": make_draft().budget.model_copy(update={"currency": "INR", "breakdown": []}),
            "accommodation": make_draft().accommodation.model_copy(
                update={
                    "hotels": [
                        HotelOption(name="Stay One", price_per_night=2500.0, currency="INR"),
                        HotelOption(name="Stay Two", price_per_night=4500.0, currency="INR"),
                    ]
                }
            ),
        }
    )
    content = assemble_research(
        draft,
        [make_source()],
        TripRequirements.model_validate(trip.requirements),
    )
    payload = content.model_dump(mode="json")
    sources = payload.pop("sources")
    jobs = ResearchJobRepository(db_session)
    results = ResearchResultRepository(db_session)
    job = await db_session.get(ResearchJob, job_id)
    assert job is not None
    await results.add(
        job_id=job.id,
        trip_id=trip.id,
        result=payload,
        sources=sources,
        schema_version=content.schema_version,
    )
    await jobs.mark_completed(job=job)
    await db_session.commit()

    stay_two_id = next(h.id for h in content.accommodation.hotels if h.name == "Stay Two")

    # Wrong guest session must be rejected cleanly
    _, other_headers = await issue_test_guest_headers(db_session, settings)
    await db_session.commit()
    forbidden = await client.patch(
        f"/api/v1/trips/{trip.id}/research/selection",
        headers=other_headers,
        json={"hotel_id": stay_two_id},
    )
    assert forbidden.status_code == 404

    updated = await client.patch(
        f"/api/v1/trips/{trip.id}/research/selection",
        headers=headers(trip.guest_session_id, db_session),
        json={"hotel_id": stay_two_id},
    )
    assert updated.status_code == 200
    result_json = updated.json()["result"]
    selected = [h for h in result_json["accommodation"]["hotels"] if h["is_selected"]]
    assert len(selected) == 1
    assert selected[0]["name"] == "Stay Two"
    assert "Stay Two" in result_json["booking_selection_note"]
