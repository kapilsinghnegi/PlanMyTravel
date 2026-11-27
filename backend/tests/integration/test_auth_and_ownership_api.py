from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import ASGITransport, AsyncClient, Request, Response
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.api.deps import get_jwt_verifier, get_trip_agent
from planmytravel.core.auth import JWKSCache, NeonJWTVerifier
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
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
from tests.conftest import FakeAgent, guest_headers_from_response, make_turn

TEST_JWKS_URL = "https://ep-test-auth.neonauth.ap-southeast-1.aws.neon.tech/planmytravel/auth/.well-known/jwks.json"
TEST_ISSUER = "https://ep-test-auth.neonauth.ap-southeast-1.aws.neon.tech/planmytravel/auth"
TEST_AUDIENCE = "https://ep-test-auth.neonauth.ap-southeast-1.aws.neon.tech"


def _make_ed25519_keypair(kid: str) -> tuple[Ed25519PrivateKey, dict[str, Any]]:
    private_key = Ed25519PrivateKey.generate()
    public_jwk = OKPAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    public_jwk["kid"] = kid
    public_jwk["alg"] = "EdDSA"
    return private_key, public_jwk


def _sign_jwt(
    private_key: Ed25519PrivateKey,
    *,
    kid: str,
    sub: str,
    email: str | None = "traveler@example.com",
    email_verified: bool = True,
    name: str | None = "Traveler One",
    role: str = "authenticated",
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    exp_delta: timedelta = timedelta(minutes=15),
    nbf_delta: timedelta | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": sub,
        "iss": issuer,
        "aud": audience,
        "iat": int(now.timestamp()),
        "exp": int((now + exp_delta).timestamp()),
        "role": role,
        "email_verified": email_verified,
    }
    if nbf_delta is not None:
        payload["nbf"] = int((now + nbf_delta).timestamp())
    if email is not None:
        payload["email"] = email
    if name is not None:
        payload["name"] = name
    return jwt.encode(payload, private_key, algorithm="EdDSA", headers={"kid": kid})


class RotatingKeyState:
    def __init__(self) -> None:
        self.key1_priv, self.key1_jwk = _make_ed25519_keypair("kid-1")
        self.key2_priv, self.key2_jwk = _make_ed25519_keypair("kid-2")
        self.active_keys = [self.key1_jwk]
        self.jwks_fetches = 0


@pytest_asyncio.fixture
async def auth_env(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest_asyncio.FixtureRequest,
) -> AsyncIterator[tuple[AsyncClient, RotatingKeyState, NeonJWTVerifier]]:
    key_state = RotatingKeyState()

    auth_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
            "jwks_cache_ttl_seconds": 3600,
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
            key_state.jwks_fetches += 1
            return Response(
                200,
                request=Request("GET", url),
                content=json.dumps({"keys": key_state.active_keys}),
            )

    monkeypatch.setattr("planmytravel.core.auth.httpx.AsyncClient", _FakeHttpClient)

    verifier = NeonJWTVerifier(
        auth_settings,
        jwks_cache=JWKSCache(TEST_JWKS_URL, ttl_seconds=3600),
    )
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Sounds great! How many days is your trip?",
                question_field="duration_days",
                destination="Kyoto",
            )
        ]
    )

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: auth_settings
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_trip_agent] = lambda: agent

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client, key_state, verifier
    app.dependency_overrides.clear()


async def test_jwt_validation_edge_cases_and_jwks_key_rotation(
    auth_env: tuple[AsyncClient, RotatingKeyState, NeonJWTVerifier],
) -> None:
    client, keys, _verifier = auth_env
    user_sub = str(uuid.uuid4())

    # 1. Valid JWT succeeds and creates/returns canonical profile (caching JWKS)
    valid_token = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_sub, email="alice@example.com")
    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {valid_token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["auth_subject"] == user_sub
    assert me_res.json()["email"] == "alice@example.com"
    assert keys.jwks_fetches == 1

    # Second call reuses cached JWKS without re-downloading
    me_res_2 = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {valid_token}"},
    )
    assert me_res_2.status_code == 200
    assert keys.jwks_fetches == 1

    # 2. Expired token -> 401
    expired = _sign_jwt(
        keys.key1_priv,
        kid="kid-1",
        sub=user_sub,
        exp_delta=timedelta(minutes=-5),
    )
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
    ).status_code == 401

    # 3. Invalid issuer -> 401
    bad_iss = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_sub, issuer="https://evil.example")
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_iss}"})
    ).status_code == 401

    # Origin-only issuer (as emitted by Neon Auth for OAuth/email user JWTs) succeeds
    # when JWT_ISSUER is auto-derived from JWKS_URL.
    derived_settings = get_settings().model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": "",
            "jwt_audience": "",
        }
    )
    derived_verifier = NeonJWTVerifier(derived_settings, jwks_cache=_verifier.jwks_cache)
    origin_iss_token = _sign_jwt(
        keys.key1_priv,
        kid="kid-1",
        sub=user_sub,
        email="alice@example.com",
        issuer=TEST_AUDIENCE,
        audience=TEST_AUDIENCE,
    )
    claims = await derived_verifier.verify_token(origin_iss_token)
    assert claims.auth_subject == user_sub

    # 4. Invalid audience -> 401
    bad_aud = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_sub, audience="https://wrong-aud")
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_aud}"})
    ).status_code == 401

    # 5. Future nbf -> 401
    future_nbf = _sign_jwt(
        keys.key1_priv,
        kid="kid-1",
        sub=user_sub,
        nbf_delta=timedelta(minutes=5),
    )
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {future_nbf}"})
    ).status_code == 401

    # 6. Malformed token & missing token -> 401
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    ).status_code == 401
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    # 7. Anonymous Neon Auth token rejected on authenticated endpoint -> 401
    anon_tok = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_sub, role="anonymous", email=None)
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {anon_tok}"})
    ).status_code == 401

    # 8. JWKS key rotation: rotate server JWKS to kid-2, refresh once and succeed
    keys.active_keys = [keys.key2_jwk]
    rotated_tok = _sign_jwt(keys.key2_priv, kid="kid-2", sub=user_sub)
    rot_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {rotated_tok}"},
    )
    assert rot_res.status_code == 200
    assert keys.jwks_fetches == 2


async def test_invalid_bearer_does_not_fall_back_to_guest_header(
    auth_env: tuple[AsyncClient, RotatingKeyState, NeonJWTVerifier],
) -> None:
    client, _keys, _verifier = auth_env
    created = await client.post("/api/v1/trips", json={})
    assert created.status_code == 201
    trip_id = created.json()["trip"]["id"]
    guest_headers = guest_headers_from_response(created)
    client.cookies.clear()

    res = await client.get(
        f"/api/v1/trips/{trip_id}",
        headers={
            "Authorization": "Bearer bogus.token.value",
            **guest_headers,
        },
    )
    assert res.status_code == 401


async def test_authenticated_ownership_isolation_across_trip_research_itinerary_and_budget(
    auth_env: tuple[AsyncClient, RotatingKeyState, NeonJWTVerifier],
    db_session: AsyncSession,
) -> None:
    client, keys, _verifier = auth_env
    user_a_sub = str(uuid.uuid4())
    user_b_sub = str(uuid.uuid4())
    tok_a = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_a_sub, email="a@example.com")
    tok_b = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_b_sub, email="b@example.com")

    headers_a = {"Authorization": f"Bearer {tok_a}"}
    headers_b = {"Authorization": f"Bearer {tok_b}"}
    guest_res = await client.post("/api/v1/auth/guest-session")
    guest_headers = guest_headers_from_response(guest_res)
    client.cookies.clear()

    # User A creates an authenticated trip
    create_res = await client.post("/api/v1/trips", headers=headers_a)
    assert create_res.status_code == 201
    trip_payload = create_res.json()["trip"]
    trip_id = trip_payload["id"]
    assert trip_payload["ownership_mode"] == "user"
    assert trip_payload["owner_user_id"] is not None
    assert trip_payload["guest_session_id"] is None
    assert trip_payload["guest_session_expires_at"] is None

    # Populate itinerary, research, and budget data for User A's trip
    trip = await db_session.get(Trip, uuid.UUID(trip_id))
    assert trip is not None
    trip.status = TripStatus.CONFIRMED
    trip.requirements = {
        "departure_location": "Mumbai",
        "destination": "Kyoto",
        "duration_days": 3,
        "travellers": 2,
    }
    r_job = ResearchJob(
        trip_id=trip.id,
        status=ResearchJobStatus.COMPLETED,
        requirements_snapshot={"destination": "Kyoto"},
    )
    db_session.add(r_job)
    await db_session.flush()
    db_session.add(
        ResearchResult(
            trip_id=trip.id,
            job_id=r_job.id,
            result={"destination": "Kyoto"},
            sources=[],
            schema_version="5.4",
            is_active=True,
        )
    )
    v1 = Itinerary(
        trip_id=trip.id,
        version_number=1,
        is_active=False,
        status=ItineraryStatus.FINALIZED,
        title="Kyoto V1",
        source_type=CheckpointSourceType.INITIAL_GENERATION,
        was_ever_finalized=True,
    )
    db_session.add(v1)
    await db_session.flush()
    v2 = Itinerary(
        trip_id=trip.id,
        version_number=2,
        is_active=True,
        status=ItineraryStatus.DRAFT,
        title="Kyoto V2",
        source_version_id=v1.id,
        parent_version_number=1,
        source_type=CheckpointSourceType.MANUAL_SAVE,
    )
    db_session.add(v2)
    await db_session.flush()
    day = ItineraryDay(itinerary_id=v2.id, day_number=1, title="Arrival")
    db_session.add(day)
    await db_session.flush()
    db_session.add(
        ItineraryActivity(
            day_id=day.id,
            order_index=0,
            title="Fushimi Inari",
            activity_type=ActivityType.ATTRACTION,
            cost_amount=1000,
            currency="INR",
        )
    )
    trip.head_itinerary_id = v2.id
    trip.finalized_itinerary_id = v1.id
    await db_session.commit()

    # User A can list and access trip, research, itinerary versions, and export
    assert len((await client.get("/api/v1/trips", headers=headers_a)).json()["trips"]) == 1
    assert (await client.get(f"/api/v1/trips/{trip_id}", headers=headers_a)).status_code == 200
    assert (
        await client.get(f"/api/v1/trips/{trip_id}/research", headers=headers_a)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/trips/{trip_id}/itineraries/active", headers=headers_a)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/trips/{trip_id}/itineraries/{v2.id}", headers=headers_a)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/trips/{trip_id}/itineraries/{v2.id}/export", headers=headers_a)
    ).status_code == 200

    # User B has 0 trips and is denied across every User A resource
    assert (await client.get("/api/v1/trips", headers=headers_b)).json()["total"] == 0
    for method, path in [
        ("GET", f"/api/v1/trips/{trip_id}"),
        ("PATCH", f"/api/v1/trips/{trip_id}/lifecycle"),
        ("DELETE", f"/api/v1/trips/{trip_id}"),
        ("GET", f"/api/v1/trips/{trip_id}/research"),
        ("POST", f"/api/v1/trips/{trip_id}/research"),
        ("GET", f"/api/v1/trips/{trip_id}/itineraries/active"),
        ("GET", f"/api/v1/trips/{trip_id}/itineraries"),
        ("GET", f"/api/v1/trips/{trip_id}/itineraries/{v2.id}"),
        ("GET", f"/api/v1/trips/{trip_id}/itineraries/{v2.id}/export"),
        ("POST", f"/api/v1/trips/{trip_id}/itineraries/{v1.id}/restore"),
    ]:
        kwargs = {"json": {"lifecycle_status": "archived"}} if method == "PATCH" else {}
        assert (await client.request(method, path, headers=headers_b, **kwargs)).status_code == 404
        assert (
            await client.request(method, path, headers=guest_headers, **kwargs)
        ).status_code == 404

    # User A can restore historical version and delete trip safely
    restore_res = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v1.id}/restore", headers=headers_a
    )
    assert restore_res.status_code == 201
    del_res = await client.delete(f"/api/v1/trips/{trip_id}", headers=headers_a)
    assert del_res.status_code == 200


async def test_guest_trip_claiming_is_atomic_idempotent_and_isolated(
    auth_env: tuple[AsyncClient, RotatingKeyState, NeonJWTVerifier],
    db_session: AsyncSession,
) -> None:
    client, keys, _verifier = auth_env
    guest_res = await client.post("/api/v1/auth/guest-session")
    assert guest_res.status_code == 200
    guest_headers = guest_headers_from_response(guest_res)
    client.cookies.clear()

    # Guest creates 2 trips + research job
    t1 = (await client.post("/api/v1/trips", headers=guest_headers, json={})).json()["trip"]
    t2 = (await client.post("/api/v1/trips", headers=guest_headers, json={})).json()["trip"]
    await client.post(
        f"/api/v1/trips/{t1['id']}/messages",
        headers=guest_headers,
        json={"content": "Plan Kyoto for 4 days", "client_message_id": str(uuid.uuid4())},
    )

    user_a_sub = str(uuid.uuid4())
    user_b_sub = str(uuid.uuid4())
    tok_claim_a = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_a_sub, email="a@example.com")
    tok_claim_b = _sign_jwt(keys.key1_priv, kid="kid-1", sub=user_b_sub, email="b@example.com")
    headers_a = {"Authorization": f"Bearer {tok_claim_a}"}
    headers_b = {"Authorization": f"Bearer {tok_claim_b}"}

    # Preview unclaimed guest trips as authenticated User A (requires verified guest cookie)
    preview_res = await client.post(
        "/api/v1/auth/guest-trips/preview",
        headers={**headers_a, "Cookie": guest_headers["Cookie"]},
        json={},
    )
    assert preview_res.status_code == 200
    assert preview_res.json()["claimable_count"] == 2

    # Claim trips atomically via per-request sessions on the test engine
    from sqlalchemy.ext.asyncio import async_sessionmaker

    session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def _fresh_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as s:
            yield s

    client._transport.app.dependency_overrides[get_session] = _fresh_session  # type: ignore[attr-defined]
    claim1, claim2 = await asyncio.gather(
        client.post(
            "/api/v1/auth/claim-guest-trips",
            headers={**headers_a, "Cookie": guest_headers["Cookie"]},
            json={},
        ),
        client.post(
            "/api/v1/auth/claim-guest-trips",
            headers={**headers_a, "Cookie": guest_headers["Cookie"]},
            json={},
        ),
    )
    client._transport.app.dependency_overrides[get_session] = lambda: db_session  # type: ignore[attr-defined]
    assert claim1.status_code == 200
    assert claim2.status_code == 200
    total_claimed = claim1.json()["claimed_count"] + claim2.json()["claimed_count"]
    assert total_claimed == 2

    # Idempotent third call reports 0 newly claimed and 2 already linked
    claim3 = await client.post(
        "/api/v1/auth/claim-guest-trips",
        headers={**headers_a, "Cookie": guest_headers["Cookie"]},
        json={},
    )
    assert claim3.status_code == 200
    assert claim3.json()["claimed_count"] == 0
    assert claim3.json()["already_claimed_or_unavailable"] == 2
    assert claim3.json()["remaining_guest_trips"] == 0

    # User A now owns both trips + conversation messages
    trips_a = (await client.get("/api/v1/trips", headers=headers_a)).json()
    assert trips_a["total"] == 2
    t1_state = await client.get(f"/api/v1/trips/{t1['id']}", headers=headers_a)
    assert t1_state.status_code == 200
    assert t1_state.json()["trip"]["ownership_mode"] == "user"
    assert len(t1_state.json()["messages"]) == 2

    # Original guest credential can no longer access claimed trips (revoked/rejected with 401)
    assert (await client.get("/api/v1/trips", headers=guest_headers)).status_code == 401
    assert (await client.get(f"/api/v1/trips/{t1['id']}", headers=guest_headers)).status_code == 401
    assert (await client.get(f"/api/v1/trips/{t2['id']}", headers=guest_headers)).status_code == 401

    # Another user B cannot claim User A's already-claimed guest session -> 403
    claim_b = await client.post(
        "/api/v1/auth/claim-guest-trips",
        headers={**headers_b, "Cookie": guest_headers["Cookie"]},
        json={},
    )
    assert claim_b.status_code == 403

    # Background job models remain intact via trip_id for user-owned trip
    db_session.expire_all()
    db_trip = (
        await db_session.execute(select(Trip).where(Trip.id == uuid.UUID(t1["id"])))
    ).scalar_one()
    assert db_trip.owner_user_id is not None
    assert db_trip.guest_session_id is None
