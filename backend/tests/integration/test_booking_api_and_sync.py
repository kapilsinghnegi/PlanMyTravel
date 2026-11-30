from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import ASGITransport, AsyncClient, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from planmytravel.api.deps import get_jwt_verifier, get_trip_agent
from planmytravel.core.auth import JWKSCache, NeonJWTVerifier
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.base import Base
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.booking import BookingCategory
from planmytravel.models.itinerary import (
    ActivityType,
    CheckpointSourceType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryStatus,
)
from planmytravel.models.research import (
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from tests.conftest import FakeAgent, make_turn
from tests.integration.test_pdf_export_and_sharing_api import (
    TEST_AUDIENCE,
    TEST_ISSUER,
    TEST_JWKS_URL,
    _extract_pdf_text,
    _make_keypair,
    _sign_jwt,
)


@pytest_asyncio.fixture
async def booking_env(
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[AsyncClient, Ed25519PrivateKey, async_sessionmaker[AsyncSession]]]:
    db_file = tmp_path / "booking_test.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _get_test_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    priv, pub_jwk = _make_keypair("kid-1")
    auth_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
            "frontend_url": "https://planmytravel.test",
            "rate_limit_booking_sync_limit": 20,
            "rate_limit_booking_sync_window_seconds": 60,
        }
    )

    class _FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeHttpClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str) -> Response:
            return Response(
                200,
                request=Request("GET", url),
                content=json.dumps({"keys": [pub_jwk]}),
            )

    monkeypatch.setattr("planmytravel.core.auth.httpx.AsyncClient", _FakeHttpClient)

    verifier = NeonJWTVerifier(
        auth_settings,
        jwks_cache=JWKSCache(TEST_JWKS_URL, ttl_seconds=3600),
    )
    agent = FakeAgent(turns=[make_turn(reply="Ready.", destination="Kyoto")])

    app = create_app()
    app.dependency_overrides[get_session] = _get_test_session
    app.dependency_overrides[get_settings] = lambda: auth_settings
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_trip_agent] = lambda: agent

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, priv, session_factory
    app.dependency_overrides.clear()
    await engine.dispose()


async def _seed_kyoto_trip(
    session: AsyncSession,
    *,
    owner: User,
    include_museum: bool = True,
) -> tuple[Trip, ResearchResult, Itinerary]:
    trip = Trip(
        owner_user_id=owner.id,
        status=TripStatus.CONFIRMED,
        requirements={
            "destination": "Kyoto, Japan",
            "departure_location": "San Francisco, USA",
            "duration_days": 4,
            "duration_nights": 3,
            "travel_dates": {
                "precision": "exact",
                "start_date": "2026-10-10",
                "end_date": "2026-10-13",
            },
            "travellers": 2,
            "rooms": 1,
            "budget": {"amount": 3200.0, "currency": "USD", "basis": "total"},
        },
    )
    session.add(trip)
    await session.flush()

    job = ResearchJob(trip_id=trip.id, status=ResearchJobStatus.COMPLETED)
    session.add(job)
    await session.flush()

    now_iso = datetime.now(UTC).isoformat()
    research = ResearchResult(
        trip_id=trip.id,
        job_id=job.id,
        schema_version="2.0",
        is_active=True,
        result={
            "destination": "Kyoto, Japan",
            "overview": "Historic temples and rail transit.",
            "attractions": [
                {
                    "id": "attr-kinkaku",
                    "name": "Kinkaku-ji",
                    "category": "temple",
                    "description": "Golden Pavilion temple entry ticket.",
                    "price_amount": 4.0,
                    "price_currency": "USD",
                    "source_ids": ["s1"],
                    "source_urls": ["https://www.shokoku-ji.jp/en/kinkakuji/"],
                },
                {
                    "id": "attr-free",
                    "name": "Philosopher's Path",
                    "category": "walk",
                    "description": "Free public canal walk.",
                    "price_amount": 0.0,
                    "price_currency": "USD",
                    "source_ids": [],
                    "source_urls": [],
                },
            ],
            "local_experiences": [
                {
                    "id": "exp-tea",
                    "name": "Uji Matcha Tea Ceremony",
                    "category": "culture",
                    "description": "Guided traditional tea workshop.",
                    "price_amount": 45.0,
                    "price_currency": "USD",
                    "source_ids": ["s1"],
                    "source_urls": ["https://www.viator.com/Kyoto-Tea-Ceremony"],
                }
            ],
            "transportation": {
                "overview": "International flight to Kansai and Shinkansen from Tokyo.",
                "options": [
                    {
                        "mode": "Flight",
                        "description": "Direct or one-stop flights SFO to KIX.",
                        "cost_estimate": "$920 per person",
                    }
                ],
                "routes": [
                    {
                        "id": "route-shinkansen",
                        "departure_location": "Tokyo",
                        "arrival_location": "Kyoto",
                        "mode": "train",
                        "operator": "JR Tokaido Shinkansen",
                        "price_amount": 135.0,
                        "price_currency": "USD",
                        "price_status": "verified_offer",
                        "confidence_status": "verified",
                        "booking_links": [
                            {
                                "label": "SmartEX",
                                "url": "https://smart-ex.jp/en/",
                                "provider": "JR SmartEX",
                                "link_type": "official",
                            }
                        ],
                        "source_ids": ["s1"],
                    }
                ],
                "transfers": [],
            },
            "practical_info": {
                "visa": "Visa waiver for short stays.",
                "safety": "Very safe.",
                "money": "IC cards and cash recommended.",
            },
            "budget": {
                "currency": "USD",
                "total_estimate": 2800.0,
                "per_person_estimate": 1400.0,
                "breakdown": [],
                "notes": [],
            },
            "accommodation": {
                "overview": "Central Kyoto hotels.",
                "hotels": [
                    {
                        "id": "hotel-machiyainn",
                        "name": "Kyoto Machiya Boutique Hotel",
                        "area": "Gion",
                        "price_per_night": 190.0,
                        "total_stay_price": 570.0,
                        "currency": "USD",
                        "nights": 3,
                        "price_status": "verified_offer",
                        "confidence_status": "verified",
                        "is_selected": True,
                        "listing_url": "https://www.booking.com/hotel/jp/kyoto-machiya.html",
                        "source_ids": ["s1"],
                    }
                ],
            },
        },
        sources=[
            {
                "id": "s1",
                "title": "Official Provider",
                "url": "https://www.booking.com/hotel/jp/kyoto-machiya.html",
                "domain": "booking.com",
                "category": "official",
                "confidence": 0.95,
                "verification": "verified",
                "retrieved_at": now_iso,
                "section": "accommodation",
            }
        ],
    )
    session.add(research)

    itinerary = Itinerary(
        trip_id=trip.id,
        version_number=1,
        is_active=True,
        status=ItineraryStatus.FINALIZED,
        title="Kyoto Classic",
        source_type=CheckpointSourceType.INITIAL_GENERATION,
    )
    session.add(itinerary)
    await session.flush()

    day1 = ItineraryDay(
        itinerary_id=itinerary.id,
        day_number=1,
        date=datetime(2026, 10, 10, tzinfo=UTC).date(),
        title="Arrival & Temples",
    )
    session.add(day1)
    await session.flush()

    if include_museum:
        session.add_all(
            [
                ItineraryActivity(
                    day_id=day1.id,
                    order_index=0,
                    title="Kyoto National Museum",
                    description="Reserved timed entry ticket required.",
                    activity_type=ActivityType.ATTRACTION,
                    cost_amount=12.0,
                    currency="USD",
                ),
                ItineraryActivity(
                    day_id=day1.id,
                    order_index=1,
                    title="Kinkaku-ji",
                    description="Golden Pavilion entry ticket.",
                    activity_type=ActivityType.ATTRACTION,
                    cost_amount=4.0,
                    currency="USD",
                ),
                ItineraryActivity(
                    day_id=day1.id,
                    order_index=2,
                    title="Philosopher's Path",
                    description="Free public canal walk.",
                    activity_type=ActivityType.ATTRACTION,
                    cost_amount=0.0,
                    currency="USD",
                ),
                ItineraryActivity(
                    day_id=day1.id,
                    order_index=3,
                    title="Uji Matcha Tea Ceremony",
                    description="Guided traditional tea workshop.",
                    activity_type=ActivityType.ACTIVITY,
                    cost_amount=45.0,
                    currency="USD",
                ),
            ]
        )
    await session.commit()
    return trip, research, itinerary


@pytest.mark.asyncio
async def test_booking_sync_idempotent_preservation_privacy_and_pdf_sharing(
    booking_env: tuple[AsyncClient, Ed25519PrivateKey, async_sessionmaker[AsyncSession]],
) -> None:
    client, priv, session_factory = booking_env

    async with session_factory() as session:
        owner = User(auth_subject="sub-owner-1", email="owner@example.com", name="Owner")
        stranger = User(
            auth_subject="sub-stranger-1",
            email="stranger@example.com",
            name="Stranger",
        )
        session.add_all([owner, stranger])
        await session.flush()
        trip, research, itinerary = await _seed_kyoto_trip(session, owner=owner)
        trip.head_itinerary_id = itinerary.id
        trip.finalized_itinerary_id = itinerary.id
        await session.commit()
        trip_id = trip.id
        owner_sub = owner.auth_subject
        stranger_sub = stranger.auth_subject
        research_id = research.id
        itinerary_id = itinerary.id

    owner_headers = {"Authorization": f"Bearer {_sign_jwt(priv, sub=owner_sub)}"}
    stranger_headers = {
        "Authorization": f"Bearer {_sign_jwt(priv, sub=stranger_sub, email='stranger@example.com')}"
    }

    # 1. Cross-user isolation
    forbidden_list = await client.get(f"/api/v1/trips/{trip_id}/bookings", headers=stranger_headers)
    assert forbidden_list.status_code == 404

    # 2. First sync derives relevant categories only (skips free Philosopher's Path!)
    sync1 = await client.post(f"/api/v1/trips/{trip_id}/bookings/sync", headers=owner_headers)
    assert sync1.status_code == 200, sync1.text
    sync1_data = sync1.json()
    assert sync1_data["created_count"] >= 5
    titles = [item["title"] for item in sync1_data["bookings"]]
    assert any("Kyoto Machiya Boutique Hotel" in t for t in titles)
    assert any("Flights" in t for t in titles)
    assert any("Train: Tokyo to Kyoto" in t for t in titles)
    assert any("Kinkaku-ji" in t for t in titles)
    assert any("Uji Matcha Tea Ceremony" in t for t in titles)
    assert any("Kyoto National Museum" in t for t in titles)
    assert not any("Philosopher's Path" in t for t in titles)
    assert sync1_data["readiness"]["readiness_state"] == "bookings_pending"

    # Verified offer on hotel with fresh source timestamp
    hotel_item = next(
        b for b in sync1_data["bookings"] if b["category"] == BookingCategory.ACCOMMODATION.value
    )
    assert hotel_item["price_status"] == "verified"
    assert hotel_item["external_booking_url"].startswith("https://www.booking.com/")

    # 3. Repeated sync is strictly idempotent (zero duplicates)
    sync2 = await client.post(f"/api/v1/trips/{trip_id}/bookings/sync", headers=owner_headers)
    assert sync2.status_code == 200
    assert sync2.json()["created_count"] == 0
    assert len(sync2.json()["bookings"]) == len(sync1_data["bookings"])

    # 4. System-generated items cannot be deleted; owner marks hotel booked with private ref/notes
    del_sys = await client.delete(
        f"/api/v1/trips/{trip_id}/bookings/{hotel_item['id']}",
        headers=owner_headers,
    )
    assert del_sys.status_code == 409

    secret_ref = "PNR-PRIVATE-9988"
    secret_note = "Secret hotel loyalty PIN 4321"
    patched = await client.patch(
        f"/api/v1/trips/{trip_id}/bookings/{hotel_item['id']}",
        headers=owner_headers,
        json={
            "booking_status": "booked",
            "booking_reference": secret_ref,
            "user_notes": secret_note,
        },
    )
    assert patched.status_code == 200
    assert patched.json()["booking_status"] == "booked"
    assert patched.json()["booking_reference"] == secret_ref

    # 5. Simulate itinerary activity removal and hotel swap -> booked item preserved + needs_review
    async with session_factory() as session:
        res_row = await session.get(ResearchResult, research_id)
        assert res_row is not None
        updated_result = dict(res_row.result)
        acc = dict(updated_result["accommodation"])
        acc["hotels"] = [
            {
                **acc["hotels"][0],
                "id": "hotel-new-2",
                "name": "Gion Riverside Hotel",
            }
        ]
        updated_result["accommodation"] = acc
        res_row.result = updated_result

        acts = (
            await session.execute(
                select(ItineraryActivity).where(ItineraryActivity.title == "Kyoto National Museum")
            )
        ).scalars().all()
        for act in acts:
            await session.delete(act)
        itin = await session.get(Itinerary, itinerary_id)
        assert itin is not None
        await session.commit()

    sync3 = await client.post(f"/api/v1/trips/{trip_id}/bookings/sync", headers=owner_headers)
    assert sync3.status_code == 200
    sync3_data = sync3.json()
    assert sync3_data["preserved_booked_count"] == 1
    assert sync3_data["needs_review_count"] >= 2

    hotel_after = next(
        b for b in sync3_data["bookings"] if b["id"] == hotel_item["id"]
    )
    assert hotel_after["booking_status"] == "booked"
    assert hotel_after["booking_reference"] == secret_ref
    assert hotel_after["user_notes"] == secret_note
    assert hotel_after["needs_review"] is True

    # 6. Manual booking CRUD + URL sanitization
    bad_manual = await client.post(
        f"/api/v1/trips/{trip_id}/bookings",
        headers=owner_headers,
        json={
            "category": "experiences",
            "title": "Unsafe link",
            "external_booking_url": "javascript:alert(1)",
        },
    )
    assert bad_manual.status_code == 422

    manual = await client.post(
        f"/api/v1/trips/{trip_id}/bookings",
        headers=owner_headers,
        json={
            "category": "experiences",
            "title": "Fushimi Sake Tasting",
            "booking_status": "booked",
            "external_provider_name": "Klook",
            "external_booking_url": "https://www.klook.com/activity/kyoto-sake",
            "price_amount": 35.0,
            "currency": "USD",
            "booking_reference": "SAKE-CONF-777",
        },
    )
    assert manual.status_code == 201
    manual_id = manual.json()["id"]
    assert manual.json()["is_manual"] is True

    # 7. Shared trip & PDF export include safe booking summary and omit private notes/refs/ids
    share_res = await client.post(
        f"/api/v1/trips/{trip_id}/shares",
        headers=owner_headers,
        json={"label": "Trip share"},
    )
    assert share_res.status_code == 201, share_res.text
    share_token = share_res.json()["share_token"]

    public_view = await client.get(f"/api/v1/shared-trips/{share_token}")
    assert public_view.status_code == 200
    public_json_text = public_view.text
    public_data = public_view.json()
    assert public_data["booking_readiness"] is not None
    assert public_data["booking_readiness"]["booked_count"] == 2
    assert len(public_data["bookings"]) >= 2
    assert secret_ref not in public_json_text
    assert secret_note not in public_json_text
    assert "SAKE-CONF-777" not in public_json_text
    assert hotel_item["id"] not in public_json_text
    assert "booking_reference" not in public_json_text
    assert "user_notes" not in public_json_text

    pdf_res = await client.get(
        f"/api/v1/trips/{trip_id}/export/pdf?itinerary_id={itinerary_id}",
        headers=owner_headers,
    )
    assert pdf_res.status_code == 200
    pdf_text = _extract_pdf_text(pdf_res.content)
    assert "5. Booking Readiness & External Links" in pdf_text
    assert secret_ref not in pdf_text
    assert secret_note not in pdf_text
    assert "SAKE-CONF-777" not in pdf_text

    # 8. Delete manual item succeeds
    del_manual = await client.delete(
        f"/api/v1/trips/{trip_id}/bookings/{manual_id}",
        headers=owner_headers,
    )
    assert del_manual.status_code == 200
    assert del_manual.json()["deleted"] is True


@pytest.mark.asyncio
async def test_single_day_trip_does_not_create_accommodation_booking(
    booking_env: tuple[AsyncClient, Ed25519PrivateKey, async_sessionmaker[AsyncSession]],
) -> None:
    client, priv, session_factory = booking_env

    async with session_factory() as session:
        owner = User(auth_subject="sub-daytrip-1", email="daytrip@example.com", name="Daytripper")
        session.add(owner)
        await session.flush()
        trip = Trip(
            owner_user_id=owner.id,
            status=TripStatus.CONFIRMED,
            requirements={
                "destination": "Nara, Japan",
                "duration_days": 1,
                "duration_nights": 0,
                "travellers": 1,
            },
        )
        session.add(trip)
        await session.commit()
        trip_id = trip.id
        owner_sub = owner.auth_subject

    headers = {
        "Authorization": f"Bearer {_sign_jwt(priv, sub=owner_sub, email='daytrip@example.com')}"
    }
    sync_res = await client.post(f"/api/v1/trips/{trip_id}/bookings/sync", headers=headers)
    assert sync_res.status_code == 200
    data = sync_res.json()
    assert data["bookings"] == []
    assert data["readiness"]["readiness_state"] == "planning_complete"
