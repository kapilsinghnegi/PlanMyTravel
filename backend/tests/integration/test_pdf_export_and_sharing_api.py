from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
import zlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import ASGITransport, AsyncClient, Request, Response
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from planmytravel.api.deps import get_jwt_verifier, get_trip_agent
from planmytravel.core.auth import JWKSCache, NeonJWTVerifier
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.base import Base
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.conversation import Conversation
from planmytravel.models.itinerary import (
    ActivityType,
    CheckpointSourceType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryStatus,
)
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.research import (
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
)
from planmytravel.models.sharing import TripShareLink
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.services.sharing_service import hash_share_token
from tests.conftest import FakeAgent, guest_headers_from_response, make_turn

TEST_JWKS_URL = "https://ep-test-auth.neonauth.ap-southeast-1.aws.neon.tech/planmytravel/auth/.well-known/jwks.json"
TEST_ISSUER = "https://ep-test-auth.neonauth.ap-southeast-1.aws.neon.tech/planmytravel/auth"
TEST_AUDIENCE = "https://ep-test-auth.neonauth.ap-southeast-1.aws.neon.tech"


def _make_keypair(kid: str = "kid-1") -> tuple[Ed25519PrivateKey, dict[str, Any]]:
    priv = Ed25519PrivateKey.generate()
    pub = OKPAlgorithm.to_jwk(priv.public_key(), as_dict=True)
    pub["kid"] = kid
    pub["alg"] = "EdDSA"
    return priv, pub


def _sign_jwt(
    private_key: Ed25519PrivateKey,
    *,
    sub: str,
    email: str = "owner@example.com",
    name: str = "Trip Owner",
    kid: str = "kid-1",
) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": sub,
        "iss": TEST_ISSUER,
        "aud": TEST_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
        "role": "authenticated",
        "email": email,
        "email_verified": True,
        "name": name,
    }
    return jwt.encode(payload, private_key, algorithm="EdDSA", headers={"kid": kid})


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Decode fpdf2 ToUnicode CID streams in generated PDF bytes for assertions."""
    obj_streams: dict[int, bytes] = {}
    obj_bodies: dict[int, bytes] = {}
    for m in re.finditer(rb"(\d+)\s+0\s+obj\r?\n(.*?)\r?\nendobj", pdf_bytes, re.DOTALL):
        obj_num = int(m.group(1))
        body = m.group(2)
        obj_bodies[obj_num] = body
        sm = re.search(rb"stream\r?\n(.*?)\r?\nendstream", body, re.DOTALL)
        if sm:
            raw = sm.group(1)
            try:
                obj_streams[obj_num] = zlib.decompress(raw)
            except zlib.error:
                obj_streams[obj_num] = raw

    def _parse_tounicode(raw_cmap: bytes) -> dict[int, str]:
        mapping: dict[int, str] = {}
        text = raw_cmap.decode("latin-1", errors="ignore")
        for src, dst in re.findall(r"<([0-9A-Fa-f]{4})>\s+<([0-9A-Fa-f]+)>", text):
            mapping[int(src, 16)] = bytes.fromhex(dst).decode("utf-16-be", errors="ignore")
        return mapping

    # Map font resource name (/F1, /F2, ...) -> ToUnicode CMap
    font_maps: dict[str, dict[int, str]] = {}
    for body in obj_bodies.values():
        if b"/Font <<" in body:
            for fname, fref in re.findall(rb"/(F\d+)\s+(\d+)\s+0\s+R", body):
                fbody = obj_bodies.get(int(fref), b"")
                tu = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", fbody)
                if tu and int(tu.group(1)) in obj_streams:
                    tu_bytes = obj_streams[int(tu.group(1))]
                    font_maps[fname.decode("ascii")] = _parse_tounicode(tu_bytes)

    def _unescape_pdf_str(raw: bytes) -> bytes:
        out = bytearray()
        i = 0
        while i < len(raw):
            if raw[i] == 0x5C and i + 1 < len(raw):  # backslash
                nxt = raw[i + 1]
                esc_map = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
                if nxt in esc_map:
                    out.append(esc_map[nxt])
                    i += 2
                    continue
                if nxt in (ord("("), ord(")"), ord("\\")):
                    out.append(nxt)
                    i += 2
                    continue
            out.append(raw[i])
            i += 1
        return bytes(out)

    decoded_parts: list[str] = []
    for body in obj_bodies.values():
        if b"/Type /Page" in body and b"/Contents" in body:
            c_match = re.search(rb"/Contents\s+(\d+)\s+0\s+R", body)
            if not c_match:
                continue
            page_stream = obj_streams.get(int(c_match.group(1)), b"")
            current_font: str | None = None
            for token in re.finditer(
                rb"/(F\d+)\s+[\d.]+\s+Tf|\(((?:\\.|[^\\)])*)\)\s*Tj",
                page_stream,
                re.DOTALL,
            ):
                if token.group(1):
                    current_font = token.group(1).decode("ascii")
                elif token.group(2) is not None:
                    raw_bytes = _unescape_pdf_str(token.group(2))
                    cmap = font_maps.get(current_font or "")
                    if cmap and len(raw_bytes) % 2 == 0:
                        chars = [
                            cmap.get(int.from_bytes(raw_bytes[i : i + 2], "big"), "?")
                            for i in range(0, len(raw_bytes), 2)
                        ]
                        decoded_parts.append("".join(chars))
                    else:
                        decoded_parts.append(raw_bytes.decode("latin-1", errors="ignore"))
    return "\n".join(decoded_parts)


@pytest_asyncio.fixture
async def share_env(
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[AsyncClient, Ed25519PrivateKey, AsyncSession]]:
    db_file = tmp_path / "share_test.db"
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
            "rate_limit_export_limit": 5,
            "rate_limit_export_window_seconds": 60,
            "rate_limit_shared_trip_limit": 5,
            "rate_limit_shared_trip_window_seconds": 60,
            "share_links_max_per_trip": 4,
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
            assert url == TEST_JWKS_URL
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
    agent = FakeAgent(turns=[make_turn(reply="Ready.", destination="Zürich")])

    app = create_app()
    app.dependency_overrides[get_session] = _get_test_session
    app.dependency_overrides[get_settings] = lambda: auth_settings
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_trip_agent] = lambda: agent

    transport = ASGITransport(app=app)
    async with (
        session_factory() as seed_session,
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client, priv, seed_session
    app.dependency_overrides.clear()
    await engine.dispose()


async def _seed_rich_trip(
    db_session: AsyncSession,
    *,
    owner_user: User | None = None,
    guest_session_id: uuid.UUID | None = None,
    with_research: bool = True,
    with_itineraries: bool = True,
) -> tuple[Trip, Itinerary | None, Itinerary | None]:
    trip = Trip(
        owner_user_id=owner_user.id if owner_user else None,
        guest_session_id=guest_session_id if owner_user is None else None,
        status=TripStatus.CONFIRMED,
        requirements={
            "destination": "Zürich & São Paulo",
            "departure_location": "München",
            "duration_days": 3,
            "duration_nights": 2,
            "travel_dates": {
                "precision": "exact",
                "start_date": "2026-09-10",
                "end_date": "2026-09-12",
            },
            "travellers": 2,
            "rooms": 1,
            "budget": {"amount": 2500.0, "currency": "EUR", "basis": "total"},
            "interests": ["Museums", "Café hopping"],
            "travel_style": "Balanced",
            "accommodation_preference": "Boutique hotel",
            "special_requirements": ["Vegetarian options"],
        },
    )
    db_session.add(trip)
    await db_session.flush()

    conv = Conversation(trip_id=trip.id)
    db_session.add(conv)
    await db_session.flush()
    db_session.add(
        Message(
            conversation_id=conv.id,
            role=MessageRole.USER,
            content="Secret private chat message about my passport 12345",
            ordinal=1,
        )
    )

    if with_research:
        job = ResearchJob(
            trip_id=trip.id,
            status=ResearchJobStatus.COMPLETED,
        )
        db_session.add(job)
        await db_session.flush()

        res_payload = {
            "destination": "Zürich & São Paulo",
            "overview": "Alpine lakeside elegance paired with vibrant Brazilian gastronomy.",
            "highlights": ["Bahnhofstrasse", "Kunsthaus Zürich", "Café Brésil"],
            "insights": [],
            "attractions": [],
            "local_experiences": [],
            "restaurants": [],
            "day_trips": [],
            "transportation": {
                "overview": "Direct rail and flights available.",
                "options": [],
                "routes": [],
                "transfers": [],
            },
            "accommodation": {
                "overview": "Central boutique stays recommended.",
                "areas": [],
                "recommended_tier": "midrange",
                "tier_recommendation_reason": "Fits €2,500 budget comfortably.",
                "tiers": [],
                "hotels": [
                    {
                        "id": "hotel-1",
                        "name": "Hôtel Château Zürich",
                        "area": "Old Town",
                        "address": "Limmatquai 42, Zürich",
                        "accommodation_type": "Boutique Hotel",
                        "price_per_night": 220.0,
                        "currency": "EUR",
                        "total_stay_price": 440.0,
                        "nights": 2,
                        "price_status": "verified_offer",
                        "confidence_status": "verified",
                        "tier": "midrange",
                        "is_selected": True,
                        "listing_url": "https://booking.example.com/hotel-chateau",
                        "booking_links": [],
                    }
                ],
            },
            "practical_info": {
                "visa": "Schengen rules apply.",
                "safety": "Very safe for solo and group travellers.",
                "money": "Cards widely accepted.",
            },
            "budget": {
                "currency": "EUR",
                "total_estimate": 1650.0,
                "per_person_estimate": 825.0,
                "stated_budget": {"amount": 2500.0, "currency": "EUR", "basis": "total"},
                "within_budget": True,
                "completeness_status": "partial",
                "missing_categories": ["Intercity Transfers"],
                "remaining_budget": 850.0,
                "budget_fit": "within_budget",
                "budget_fit_explanation": "Total estimated spend stays within €2,500.",
                "assumptions": ["Double occupancy assumed for 1 room."],
                "nights": 2,
                "rooms": 1,
                "travellers": 2,
                "breakdown": [
                    {
                        "category": "Accommodation",
                        "amount": 440.0,
                        "currency": "EUR",
                        "scope": "fixed_total",
                        "price_source": "verified_source",
                        "confidence_status": "verified",
                        "is_missing": False,
                    },
                    {
                        "category": "Food & Dining",
                        "amount": 320.0,
                        "currency": "EUR",
                        "scope": "daily",
                        "price_source": "estimated",
                        "confidence_status": "estimated",
                        "is_missing": False,
                    },
                ],
                "notes": [],
            },
            "research_notes": ["Book museum passes in advance."],
        }
        sources = [
            {
                "id": "s1",
                "title": "Zürich Official Tourism",
                "url": "https://www.zuerich.com/en",
                "domain": "zuerich.com",
                "category": "official",
                "confidence": 0.95,
                "verification": "verified",
                "retrieved_at": "2026-12-05T10:00:00Z",
                "section": "overview",
            }
        ]
        db_session.add(
            ResearchResult(
                trip_id=trip.id,
                job_id=job.id,
                schema_version="2.0",
                is_active=True,
                result=res_payload,
                sources=sources,
            )
        )

    v1: Itinerary | None = None
    v2: Itinerary | None = None
    if with_itineraries:
        v1 = Itinerary(
            trip_id=trip.id,
            version_number=1,
            is_active=False,
            status=ItineraryStatus.FINALIZED,
            title="Zürich Official V1",
            description="Finalized first edition",
            total_cost=1450.0,
            currency="EUR",
            source_type=CheckpointSourceType.INITIAL_GENERATION,
            was_ever_finalized=True,
            finalized_at=datetime.now(UTC),
            generation_metadata={
                "budget_analysis": {
                    "total_estimated_cost": 1450.0,
                    "per_person_estimate": 725.0,
                    "budget_limit": 2500.0,
                    "currency": "EUR",
                    "completeness_status": "partial",
                    "is_within_budget": True,
                    "travellers": 2,
                    "missing_categories": ["Intercity Transfers"],
                    "assumptions": ["Based on 2 nights double occupancy."],
                    "breakdown": [
                        {
                            "category": "Accommodation",
                            "amount": 440.0,
                            "currency": "EUR",
                            "scope": "fixed_total",
                            "price_source": "verified_source",
                            "is_missing": False,
                        }
                    ],
                },
                "day_details": {"1": {"theme": "Old Town Walk", "geographic_zone": "Altstadt"}},
            },
        )
        db_session.add(v1)
        await db_session.flush()
        d1 = ItineraryDay(
            itinerary_id=v1.id,
            day_number=1,
            date=datetime(2026, 9, 10, tzinfo=UTC).date(),
            title="Arrival & Altstadt",
            description="Easy stroll through Zürich Altstadt.",
        )
        db_session.add(d1)
        await db_session.flush()
        db_session.add(
            ItineraryActivity(
                day_id=d1.id,
                order_index=0,
                title="Café Sprüngli Breakfast",
                description="Traditional Swiss breakfast pastries",
                activity_type=ActivityType.MEAL,
                start_time="09:00",
                end_time="10:15",
                location_name="Paradeplatz",
                location_address="Bahnhofstrasse 21",
                cost_amount=45.0,
                currency="EUR",
            )
        )

        v2 = Itinerary(
            trip_id=trip.id,
            version_number=2,
            is_active=True,
            status=ItineraryStatus.DRAFT,
            title="Zürich Expanded V2",
            description="Active draft with Kunsthaus visit",
            total_cost=1650.0,
            currency="EUR",
            source_type=CheckpointSourceType.MANUAL_SAVE,
            was_ever_finalized=True,
            generation_metadata=v1.generation_metadata
            | {
                "budget_analysis": {
                    **v1.generation_metadata["budget_analysis"],
                    "total_estimated_cost": 1650.0,
                    "per_person_estimate": 825.0,
                }
            },
        )
        db_session.add(v2)
        await db_session.flush()
        d2 = ItineraryDay(
            itinerary_id=v2.id,
            day_number=1,
            date=datetime(2026, 9, 10, tzinfo=UTC).date(),
            title="Museums & Lake Promenade",
        )
        db_session.add(d2)
        await db_session.flush()
        db_session.add(
            ItineraryActivity(
                day_id=d2.id,
                order_index=0,
                title="Kunsthaus Zürich Gallery",
                activity_type=ActivityType.ATTRACTION,
                start_time="10:30",
                end_time="12:30",
                location_name="Heimplatz",
                cost_amount=30.0,
                currency="EUR",
            )
        )

        trip.head_itinerary_id = v2.id
        trip.finalized_itinerary_id = v1.id
        trip.published_itinerary_id = v1.id

    await db_session.commit()
    return trip, v1, v2


async def test_pdf_export_versions_unicode_partial_ownership_and_rate_limit(
    share_env: tuple[AsyncClient, Ed25519PrivateKey, AsyncSession],
) -> None:
    client, priv, db = share_env
    owner = User(auth_subject=str(uuid.uuid4()), email="owner@example.com", name="Owner")
    other = User(auth_subject=str(uuid.uuid4()), email="other@example.com", name="Other")
    db.add_all([owner, other])
    await db.commit()

    owner_jwt = _sign_jwt(priv, sub=owner.auth_subject, email="owner@example.com")
    other_jwt = _sign_jwt(priv, sub=other.auth_subject, email="other@example.com")

    trip, v1, v2 = await _seed_rich_trip(db, owner_user=owner)
    partial_trip, _, _ = await _seed_rich_trip(
        db,
        owner_user=owner,
        with_research=False,
        with_itineraries=False,
    )
    assert v1 is not None and v2 is not None

    # Unauthenticated export rejected
    unauth = await client.get(f"/api/v1/trips/{trip.id}/export/pdf")
    assert unauth.status_code == 401

    # Non-owner export rejected with 404
    forbidden = await client.get(
        f"/api/v1/trips/{trip.id}/export/pdf",
        headers={"Authorization": f"Bearer {other_jwt}"},
    )
    assert forbidden.status_code == 404

    # Default export chooses active HEAD (v2)
    res_head = await client.get(
        f"/api/v1/trips/{trip.id}/export/pdf",
        headers={"Authorization": f"Bearer {owner_jwt}"},
    )
    assert res_head.status_code == 200
    assert res_head.headers["content-type"] == "application/pdf"
    assert res_head.headers["cache-control"] == "no-store"
    assert "-v2.pdf" in res_head.headers["content-disposition"]
    assert res_head.content.startswith(b"%PDF-")
    head_text = _extract_pdf_text(res_head.content)
    assert "Zürich Expanded V2" in head_text or "Kunsthaus" in head_text
    assert "owner@example.com" not in head_text
    assert "passport 12345" not in head_text
    assert str(trip.id) not in head_text

    # Explicit itinerary_id exports v1 accurately
    res_v1 = await client.get(
        f"/api/v1/trips/{trip.id}/export/pdf?itinerary_id={v1.id}",
        headers={"Authorization": f"Bearer {owner_jwt}"},
    )
    assert res_v1.status_code == 200
    assert "-v1.pdf" in res_v1.headers["content-disposition"]
    v1_text = _extract_pdf_text(res_v1.content)
    assert "Zürich Official V1" in v1_text or "Sprüngli" in v1_text

    # Partially complete trip without research/itinerary exports cleanly
    res_partial = await client.get(
        f"/api/v1/trips/{partial_trip.id}/export/pdf",
        headers={"Authorization": f"Bearer {owner_jwt}"},
    )
    assert res_partial.status_code == 200
    assert res_partial.content.startswith(b"%PDF-")

    # Guest owner can export PDF for their own guest trip
    create_guest = await client.post("/api/v1/trips")
    assert create_guest.status_code == 201
    guest_trip_id = create_guest.json()["trip"]["id"]
    guest_headers = guest_headers_from_response(create_guest)
    res_guest_pdf = await client.get(
        f"/api/v1/trips/{guest_trip_id}/export/pdf",
        headers=guest_headers,
    )
    assert res_guest_pdf.status_code == 200
    assert res_guest_pdf.content.startswith(b"%PDF-")

    # Export rate limit triggers 429 on 6th request within window (limit=5)
    for _ in range(2):
        await client.get(
            f"/api/v1/trips/{trip.id}/export/pdf",
            headers={"Authorization": f"Bearer {owner_jwt}"},
        )
    rate_limited = await client.get(
        f"/api/v1/trips/{trip.id}/export/pdf",
        headers={"Authorization": f"Bearer {owner_jwt}"},
    )
    assert rate_limited.status_code == 429


async def test_trip_sharing_security_lifecycle_concurrency_and_rate_limit(
    share_env: tuple[AsyncClient, Ed25519PrivateKey, AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="planmytravel")
    client, priv, db = share_env
    owner = User(auth_subject=str(uuid.uuid4()), email="owner@example.com", name="Owner")
    other = User(auth_subject=str(uuid.uuid4()), email="other@example.com", name="Other")
    db.add_all([owner, other])
    await db.commit()

    owner_jwt = _sign_jwt(priv, sub=owner.auth_subject, email="owner@example.com")
    other_jwt = _sign_jwt(priv, sub=other.auth_subject, email="other@example.com")

    trip, v1, _ = await _seed_rich_trip(db, owner_user=owner)
    assert v1 is not None

    # Guest users cannot create or list share links
    create_guest = await client.post("/api/v1/trips")
    guest_trip_id = create_guest.json()["trip"]["id"]
    guest_headers = guest_headers_from_response(create_guest)
    guest_share = await client.post(
        f"/api/v1/trips/{guest_trip_id}/shares",
        headers=guest_headers,
        json={"label": "Guest attempt"},
    )
    assert guest_share.status_code == 401

    # Owner creates two share links -> distinct random tokens, hash-only persistence
    res1 = await client.post(
        f"/api/v1/trips/{trip.id}/shares",
        headers={"Authorization": f"Bearer {owner_jwt}"},
        json={"label": "Family", "expires_in_hours": 48},
    )
    res2 = await client.post(
        f"/api/v1/trips/{trip.id}/shares",
        headers={"Authorization": f"Bearer {owner_jwt}"},
        json={"label": "Friends"},
    )
    assert res1.status_code == 201 and res2.status_code == 201
    token1 = res1.json()["share_token"]
    token2 = res2.json()["share_token"]
    share1_id = res1.json()["id"]
    assert token1 != token2
    assert len(token1) >= 32
    assert res1.json()["share_url"] == f"https://planmytravel.test/shared/{token1}"

    stored = (
        await db.execute(select(TripShareLink).where(TripShareLink.id == uuid.UUID(share1_id)))
    ).scalar_one()
    assert stored.token_hash == hash_share_token(token1)
    assert stored.token_hash != token1
    assert len(stored.token_hash) == 64

    # Listing links never exposes token or hash
    list_res = await client.get(
        f"/api/v1/trips/{trip.id}/shares",
        headers={"Authorization": f"Bearer {owner_jwt}"},
    )
    assert list_res.status_code == 200
    listed_text = json.dumps(list_res.json())
    assert token1 not in listed_text
    assert stored.token_hash not in listed_text

    # Cross-user ownership enforcement on create, list, revoke
    assert (
        await client.get(
            f"/api/v1/trips/{trip.id}/shares",
            headers={"Authorization": f"Bearer {other_jwt}"},
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/trips/{trip.id}/shares/{share1_id}",
            headers={"Authorization": f"Bearer {other_jwt}"},
        )
    ).status_code == 404

    # Public read-only access without authentication succeeds & exposes zero sensitive info
    pub = await client.get(f"/api/v1/shared-trips/{token1}")
    assert pub.status_code == 200
    assert pub.headers["cache-control"] == "no-store"
    payload = pub.json()
    assert payload["is_read_only"] is True
    assert payload["overview"]["destination"] == "Zürich & São Paulo"
    assert payload["itinerary"]["version_number"] == v1.version_number
    assert payload["itinerary"]["status"] == "finalized"
    assert payload["budget"]["total_estimate"] == 1650.0
    assert payload["accommodation"]["hotels"][0]["name"] == "Hôtel Château Zürich"

    dumped = json.dumps(payload)
    assert "owner@example.com" not in dumped
    assert owner.auth_subject not in dumped
    assert str(owner.id) not in dumped
    assert str(trip.id) not in dumped
    assert "passport 12345" not in dumped
    assert "test-key" not in dumped

    # Public routes are read-only (POST/PATCH/DELETE rejected)
    assert (await client.post(f"/api/v1/shared-trips/{token1}", json={})).status_code == 405
    assert (await client.patch(f"/api/v1/shared-trips/{token1}", json={})).status_code == 405
    assert (await client.delete(f"/api/v1/shared-trips/{token1}")).status_code == 405

    # Invalid token returns 404
    assert (await client.get("/api/v1/shared-trips/not-a-valid-token-at-all")).status_code == 404

    # Expired link stops working & reports status='expired'
    expired_token = "expired_token_value_for_testing_123456"
    db.add(
        TripShareLink(
            trip_id=trip.id,
            created_by_user_id=owner.id,
            token_hash=hash_share_token(expired_token),
            label="Expired one",
            expires_at=datetime.now(UTC) - timedelta(minutes=5),
        )
    )
    await db.commit()
    assert (await client.get(f"/api/v1/shared-trips/{expired_token}")).status_code == 404
    list_after_exp = await client.get(
        f"/api/v1/trips/{trip.id}/shares",
        headers={"Authorization": f"Bearer {owner_jwt}"},
    )
    exp_statuses = {item["label"]: item["status"] for item in list_after_exp.json()["links"]}
    assert exp_statuses["Expired one"] == "expired"

    # Concurrent revocation is idempotent and immediately invalidates the link
    rev_a, rev_b = await asyncio.gather(
        client.delete(
            f"/api/v1/trips/{trip.id}/shares/{share1_id}",
            headers={"Authorization": f"Bearer {owner_jwt}"},
        ),
        client.post(
            f"/api/v1/trips/{trip.id}/shares/{share1_id}/revoke",
            headers={"Authorization": f"Bearer {owner_jwt}"},
        ),
    )
    assert rev_a.status_code == 200 and rev_b.status_code == 200
    assert rev_a.json()["status"] == "revoked"
    assert (await client.get(f"/api/v1/shared-trips/{token1}")).status_code == 404

    # Token never leaked in application logs
    app_logs = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith("planmytravel")
    )
    assert token1 not in app_logs
    assert token2 not in app_logs

    # Concurrent creation respects share_links_max_per_trip=4
    # (1 active left -> 3 succeed, 4th blocked)
    concurrent_results = await asyncio.gather(
        *[
            client.post(
                f"/api/v1/trips/{trip.id}/shares",
                headers={"Authorization": f"Bearer {owner_jwt}"},
                json={"label": f"Batch {i}"},
            )
            for i in range(4)
        ]
    )
    codes = sorted(r.status_code for r in concurrent_results)
    assert codes == [201, 201, 201, 409]

    # Public shared trip lookup rate limit triggers 429 after limit=5
    for _ in range(3):
        await client.get(f"/api/v1/shared-trips/{token2}")
    limited = await client.get(f"/api/v1/shared-trips/{token2}")
    assert limited.status_code == 429
