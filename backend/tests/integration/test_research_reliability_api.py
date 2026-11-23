from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.engine import assemble_research
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.conversation import Conversation
from planmytravel.models.research import ResearchJobStatus, ResearchRunType
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import Attraction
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


def _req() -> TripRequirements:
    return TripRequirements(
        destination="Japan",
        duration_days=5,
        duration_nights=4,
        travel_dates=TravelDates(
            precision=TravelDatePrecision.EXACT,
            start_date=date(2027, 4, 1),
            end_date=date(2027, 4, 6),
        ),
        departure_location="Delhi",
        travellers=2,
        rooms=1,
        budget=Budget(amount=3000, currency="USD", basis=BudgetBasis.TOTAL),
    )


async def _make_completed_trip(session: AsyncSession) -> tuple[Trip, uuid.UUID]:
    req = _req()
    trip = Trip(
        guest_session_id=uuid.uuid4(),
        status=TripStatus.READY_FOR_RESEARCH,
        requirements=req.model_dump(mode="json"),
    )
    session.add(trip)
    await session.flush()
    session.add(Conversation(trip_id=trip.id))
    await session.flush()

    jobs = ResearchJobRepository(session)
    results = ResearchResultRepository(session)
    job = await jobs.create(
        trip_id=trip.id,
        max_attempts=3,
        requirements_snapshot=req.model_dump(mode="json"),
    )
    await jobs.mark_completed(job=job)

    content = assemble_research(
        make_draft(
            destination="Japan",
            attractions=[
                Attraction(
                    id="att-fushimi",
                    name="Fushimi Inari Shrine",
                    category="Culture",
                    description="Iconic red torii gates.",
                    source_ids=["s1"],
                )
            ],
        ),
        [make_source("s1")],
        req,
    )
    payload = content.model_dump(mode="json")
    sources = payload.pop("sources", [])
    record = await results.add(
        job_id=job.id,
        trip_id=trip.id,
        result=payload,
        sources=sources,
        schema_version=content.schema_version,
        requirements_snapshot=req.model_dump(mode="json"),
        completeness_status=content.completeness_status.value,
    )
    await session.commit()
    return trip, record.id


def _headers(guest_id: uuid.UUID) -> dict[str, str]:
    return {"X-Guest-Session-Id": str(guest_id)}


async def test_refresh_preserves_active_result_during_run_and_failure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    trip, initial_result_id = await _make_completed_trip(db_session)

    # Refresh triggers a new job even after completed research
    refresh_res = await client.post(
        f"/api/v1/trips/{trip.id}/research/refresh",
        headers=_headers(trip.guest_session_id),
        json={"idempotency_key": "refresh-1"},
    )
    assert refresh_res.status_code == 202
    refresh_job = refresh_res.json()
    assert refresh_job["run_type"] == "full"
    assert refresh_job["previous_result_id"] == str(initial_result_id)

    # Idempotency key returns the exact same job
    dup_res = await client.post(
        f"/api/v1/trips/{trip.id}/research/refresh",
        headers=_headers(trip.guest_session_id),
        json={"idempotency_key": "refresh-1"},
    )
    assert dup_res.status_code == 202
    assert dup_res.json()["id"] == refresh_job["id"]

    # While running, GET /research continues returning the previous active result
    latest_running = await client.get(
        f"/api/v1/trips/{trip.id}/research",
        headers=_headers(trip.guest_session_id),
    )
    assert latest_running.status_code == 200
    body = latest_running.json()
    assert body["active_result_id"] == str(initial_result_id)
    assert body["result"]["destination"] == "Japan"
    assert body["operation_outcome"]["status"] == "running"
    assert body["operation_outcome"]["preserved_previous_result"] is True

    # If that refresh job fails, prior result STILL stays active and preserved
    job_obj = await ResearchJobRepository(db_session).get_for_trip(
        uuid.UUID(refresh_job["id"]), trip.id
    )
    assert job_obj is not None
    job_obj.status = ResearchJobStatus.FAILED
    job_obj.safe_error = "Temporary timeout while refreshing."
    await db_session.commit()

    latest_failed = await client.get(
        f"/api/v1/trips/{trip.id}/research",
        headers=_headers(trip.guest_session_id),
    )
    assert latest_failed.status_code == 200
    failed_body = latest_failed.json()
    assert failed_body["active_result_id"] == str(initial_result_id)
    assert failed_body["result"]["destination"] == "Japan"
    assert failed_body["job"]["failure_reason"] == "Temporary timeout while refreshing."
    assert failed_body["operation_outcome"]["preserved_previous_result"] is True


async def test_category_retry_and_ownership_protection(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    trip, _ = await _make_completed_trip(db_session)

    # Category retry creates category_retry job
    cat_res = await client.post(
        f"/api/v1/trips/{trip.id}/research/categories/attractions/retry",
        headers=_headers(trip.guest_session_id),
    )
    assert cat_res.status_code == 202
    assert cat_res.json()["run_type"] == "category_retry"
    assert cat_res.json()["target_category"] == "attractions"

    # Second concurrent category on different section succeeds independently
    cat2_res = await client.post(
        f"/api/v1/trips/{trip.id}/research/categories/accommodation/retry",
        headers=_headers(trip.guest_session_id),
    )
    assert cat2_res.status_code == 202
    assert cat2_res.json()["id"] != cat_res.json()["id"]

    # Invalid category returns 409/400 error
    bad_res = await client.post(
        f"/api/v1/trips/{trip.id}/research/categories/unknown_section/retry",
        headers=_headers(trip.guest_session_id),
    )
    assert bad_res.status_code in {400, 409}

    # Wrong guest session blocked cleanly
    other_guest = uuid.uuid4()
    forbidden = await client.post(
        f"/api/v1/trips/{trip.id}/research/refresh",
        headers=_headers(other_guest),
    )
    assert forbidden.status_code == 404


async def test_attraction_selection_persistence_and_unconfirmed_flag_across_refresh(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    trip, _ = await _make_completed_trip(db_session)

    # Save must_visit selection
    sel_res = await client.patch(
        f"/api/v1/trips/{trip.id}/research/attractions/selection",
        headers=_headers(trip.guest_session_id),
        json={
            "attraction_id": "att-fushimi",
            "name": "Fushimi Inari Shrine",
            "category": "Culture",
            "state": "must_visit",
        },
    )
    assert sel_res.status_code == 200
    sels = sel_res.json()["attraction_selections"]
    assert len(sels) == 1
    assert sels[0]["matched_in_research"] is True
    assert sels[0]["is_unconfirmed"] is False

    # Simulate a refresh completing that didn't rediscover Fushimi Inari
    jobs = ResearchJobRepository(db_session)
    results = ResearchResultRepository(db_session)
    j2 = await jobs.create(trip_id=trip.id, max_attempts=3, run_type=ResearchRunType.FULL)
    await jobs.mark_completed(job=j2)
    refreshed_content = assemble_research(
        make_draft(
            destination="Japan",
            attractions=[
                Attraction(
                    id="att-kinkaku",
                    name="Kinkaku-ji",
                    category="Temple",
                    description="Golden Pavilion.",
                    source_ids=["s1"],
                )
            ],
        ),
        [make_source("s1")],
        _req(),
    )
    payload: dict[str, Any] = refreshed_content.model_dump(mode="json")
    sources = payload.pop("sources", [])
    await results.add(
        job_id=j2.id,
        trip_id=trip.id,
        result=payload,
        sources=sources,
        schema_version=refreshed_content.schema_version,
        is_active=True,
    )
    await db_session.commit()

    after = await client.get(
        f"/api/v1/trips/{trip.id}/research",
        headers=_headers(trip.guest_session_id),
    )
    assert after.status_code == 200
    after_sels = after.json()["attraction_selections"]
    assert len(after_sels) == 1
    assert after_sels[0]["name"] == "Fushimi Inari Shrine"
    assert after_sels[0]["state"] == "must_visit"
    assert after_sels[0]["matched_in_research"] is False
    assert after_sels[0]["is_unconfirmed"] is True


async def test_budget_edit_only_marks_budget_related_categories_outdated(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    trip, _ = await _make_completed_trip(db_session)
    patch_res = await client.patch(
        f"/api/v1/trips/{trip.id}/requirements",
        headers=_headers(trip.guest_session_id),
        json={"budget": {"amount": 4500, "currency": "USD", "basis": "total"}},
    )
    assert patch_res.status_code == 200

    latest = await client.get(
        f"/api/v1/trips/{trip.id}/research",
        headers=_headers(trip.guest_session_id),
    )
    assert latest.status_code == 200
    outdated = latest.json()["outdated_categories"]
    assert "accommodation" in outdated
    assert "pricing" in outdated
    assert "insights" not in outdated
    assert "practical_info" not in outdated
    assert "attractions" not in outdated

    # User can immediately retry an outdated category from Research View even after edit
    retry_pricing = await client.post(
        f"/api/v1/trips/{trip.id}/research/categories/pricing/retry",
        headers=_headers(trip.guest_session_id),
    )
    assert retry_pricing.status_code == 202
    assert retry_pricing.json()["target_category"] == "pricing"
