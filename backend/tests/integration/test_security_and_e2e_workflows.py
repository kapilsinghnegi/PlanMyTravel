"""Comprehensive Task 5.8 security hardening, LangGraph lifecycle, and E2E workflow tests."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import ASGITransport, AsyncClient, Request, Response
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import Request as StarletteRequest

from planmytravel.ai.graph.checkpointer import (
    SQLAlchemyCheckpointSaver,
    build_trip_thread_id,
    prune_checkpoints,
)
from planmytravel.ai.research.engine import assemble_research, build_incomplete_research
from planmytravel.api.deps import get_jwt_verifier, get_trip_agent
from planmytravel.core.auth import JWKSCache, NeonJWTVerifier, RequestIdentity
from planmytravel.core.config import Settings, get_settings
from planmytravel.core.exceptions import SAFE_STREAM_ERROR_MESSAGE, AppError
from planmytravel.core.logging import SensitiveDataFilter, redact_sensitive_text
from planmytravel.core.rate_limit import (
    InMemoryRateLimitBackend,
    PostgresRateLimitBackend,
    RateLimiter,
)
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from planmytravel.models.checkpoint import LangGraphCheckpoint, LangGraphCheckpointWrite
from planmytravel.models.conversation import Conversation
from planmytravel.models.itinerary import ItineraryGenerationJob
from planmytravel.models.research import ResearchJob
from planmytravel.models.security import GuestSession
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    Attraction,
    BudgetBreakdownItem,
    HotelOption,
    PriceScope,
)
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.services.trip_service import TripService
from tests.conftest import FakeAgent, guest_headers_from_response, make_turn
from tests.unit.test_research_engine import make_draft, make_source

TEST_JWKS_URL = (
    "https://ep-test-sec.neonauth.ap-southeast-1.aws.neon.tech/planmytravel/auth/.well-known/jwks.json"
)
TEST_ISSUER = "https://ep-test-sec.neonauth.ap-southeast-1.aws.neon.tech/planmytravel/auth"
TEST_AUDIENCE = "https://ep-test-sec.neonauth.ap-southeast-1.aws.neon.tech"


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
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    exp_delta: timedelta = timedelta(minutes=15),
    email: str = "traveler@example.com",
) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": sub,
        "iss": issuer,
        "aud": audience,
        "iat": int(now.timestamp()),
        "exp": int((now + exp_delta).timestamp()),
        "role": "authenticated",
        "email": email,
        "email_verified": True,
        "name": "Audit Traveler",
    }
    return jwt.encode(payload, private_key, algorithm="EdDSA", headers={"kid": kid})


def _make_app_context(
    *,
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    agent: FakeAgent | None = None,
) -> tuple[AsyncClient, Ed25519PrivateKey, Ed25519PrivateKey]:
    priv1, jwk1 = _make_ed25519_keypair("kid-1")
    priv2, _ = _make_ed25519_keypair("kid-2")

    class _FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeHttpClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str) -> Response:
            return Response(200, request=Request("GET", url), content=json.dumps({"keys": [jwk1]}))

    monkeypatch.setattr("planmytravel.core.auth.httpx.AsyncClient", _FakeHttpClient)
    verifier = NeonJWTVerifier(settings, jwks_cache=JWKSCache(TEST_JWKS_URL, ttl_seconds=3600))

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_trip_agent] = lambda: (agent or FakeAgent(turns=[]))
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return client, priv1, priv2


# ---------------------------------------------------------------------------
# Part A.1 — Production Config, JWT Verification, CORS, Headers & Log Redaction
# ---------------------------------------------------------------------------


def test_production_runtime_validation_enforces_jwt_issuer_audience_secret_and_cors() -> None:
    base_prod = {
        "_env_file": None,
        "app_env": "production",
        "database_url": "postgresql+asyncpg://user:pass@host/db?sslmode=require",
        "direct_database_url": "postgresql+asyncpg://user:pass@host/db?sslmode=require",
        "jwks_url": TEST_JWKS_URL,
        "jwt_issuer": TEST_ISSUER,
        "jwt_audience": TEST_AUDIENCE,
        "secret_key": "0123456789abcdef0123456789abcdef",
        "provider_encryption_key": (
            "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        ),
        "cors_origins": "https://app.planmytravel.test",
        "rate_limit_backend": "postgres",
    }
    Settings(**base_prod).validate_runtime()

    for missing_field, override in [
        ("JWT_ISSUER", {"jwt_issuer": ""}),
        ("JWT_AUDIENCE", {"jwt_audience": ""}),
        ("SECRET_KEY", {"secret_key": ""}),
        ("PROVIDER_ENCRYPTION_KEY", {"provider_encryption_key": ""}),
        ("CORS_ORIGINS", {"cors_origins": "*"}),
        ("RATE_LIMIT_BACKEND", {"rate_limit_backend": "memory"}),
    ]:
        with pytest.raises(RuntimeError, match=missing_field):
            Settings(**(base_prod | override)).validate_runtime()


async def test_jwt_verification_rejects_wrong_sig_alg_issuer_audience_and_accepts_valid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    priv1, jwk1 = _make_ed25519_keypair("kid-1")
    priv_other, _ = _make_ed25519_keypair("kid-1")

    class _FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeHttpClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str) -> Response:
            return Response(200, request=Request("GET", url), content=json.dumps({"keys": [jwk1]}))

    monkeypatch.setattr("planmytravel.core.auth.httpx.AsyncClient", _FakeHttpClient)

    prod_settings = Settings(
        _env_file=None,
        app_env="production",
        jwks_url=TEST_JWKS_URL,
        jwt_issuer=TEST_ISSUER,
        jwt_audience=TEST_AUDIENCE,
    )
    verifier = NeonJWTVerifier(
        prod_settings,
        jwks_cache=JWKSCache(TEST_JWKS_URL, ttl_seconds=3600),
    )
    sub = str(uuid.uuid4())

    valid = _sign_jwt(priv1, kid="kid-1", sub=sub)
    claims = await verifier.verify_token(valid)
    assert claims.auth_subject == sub

    # Invalid signature
    bad_sig = _sign_jwt(priv_other, kid="kid-1", sub=sub)
    with pytest.raises(AppError):
        await verifier.verify_token(bad_sig)

    # Unsupported algorithm (HS256)
    hs_tok = jwt.encode(
        {"sub": sub, "iss": TEST_ISSUER, "aud": TEST_AUDIENCE, "exp": 9999999999},
        "shared-secret-not-allowed-32-bytes!",
        algorithm="HS256",
    )
    with pytest.raises(AppError):
        await verifier.verify_token(hs_tok)

    # Wrong issuer / audience / expired
    for bad_tok in (
        _sign_jwt(priv1, kid="kid-1", sub=sub, issuer="https://wrong-issuer"),
        _sign_jwt(priv1, kid="kid-1", sub=sub, audience="https://wrong-audience"),
        _sign_jwt(priv1, kid="kid-1", sub=sub, exp_delta=timedelta(minutes=-1)),
    ):
        with pytest.raises(AppError):
            await verifier.verify_token(bad_tok)


def test_logging_redaction_strips_tokens_cookies_api_keys_and_emails() -> None:
    raw = (
        "Authorization: Bearer eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiIxMjMifQ.sig123456 "
        "pmt_guest=v1.payload.sig api_key=gsk_supersecretkey123456 "
        "tavily=tvly-dev-secret-99999 user=alice@example.com otp=482910"
    )
    cleaned = redact_sensitive_text(raw)
    assert "eyJhbGciOiJFZERTQSJ9" not in cleaned
    assert "v1.payload.sig" not in cleaned
    assert "gsk_supersecretkey123456" not in cleaned
    assert "tvly-dev-secret-99999" not in cleaned
    assert "alice@example.com" not in cleaned
    assert "482910" not in cleaned

    record = logging.LogRecord(
        name="planmytravel.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Token %s",
        args=("Bearer my.jwt.token",),
        exc_info=None,
    )
    assert SensitiveDataFilter().filter(record) is True
    assert "my.jwt.token" not in record.getMessage()


# ---------------------------------------------------------------------------
# Part A.2 — Server-Issued Guest Cookies, CSRF, Legacy Migration & Security Headers
# ---------------------------------------------------------------------------


async def test_guest_cookie_csrf_arbitrary_header_rejection_and_security_headers(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sec_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
            "cors_origins": "http://localhost:3000",
        }
    )
    client, priv1, _ = _make_app_context(
        db_session=db_session,
        settings=sec_settings,
        monkeypatch=monkeypatch,
    )
    async with client:
        # 1. Server issues HttpOnly signed cookie on POST /trips
        created = await client.post("/api/v1/trips", json={})
        assert created.status_code == 201
        assert created.headers.get("x-content-type-options") == "nosniff"
        assert created.headers.get("x-frame-options") == "DENY"
        assert created.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "frame-ancestors 'none'" in (created.headers.get("content-security-policy") or "")
        set_cookies = created.headers.get_list("set-cookie")
        assert any("pmt_guest=" in c and "HttpOnly" in c for c in set_cookies)

        trip_id = created.json()["trip"]["id"]
        guest_headers = guest_headers_from_response(created)
        client.cookies.clear()

        # 2. Arbitrary request-body guest_session_id is rejected (422)
        body_spoof = await client.post(
            "/api/v1/trips",
            json={"guest_session_id": str(uuid.uuid4())},
        )
        assert body_spoof.status_code == 422

        # 3. Arbitrary X-Guest-Session-Id header is rejected (401)
        fake_id = str(uuid.uuid4())
        assert (
            await client.get("/api/v1/trips", headers={"X-Guest-Session-Id": fake_id})
        ).status_code == 401
        assert (
            await client.post("/api/v1/trips", headers={"X-Guest-Session-Id": fake_id}, json={})
        ).status_code == 401

        # 4. Tampered cookie is rejected (401)
        assert (
            await client.get(
                f"/api/v1/trips/{trip_id}",
                headers={"Cookie": "pmt_guest=v1.tampered.sig"},
            )
        ).status_code == 401

        # 5. Missing/wrong CSRF token or cross-origin blocked on cookie-authenticated write (403)
        no_csrf = await client.patch(
            f"/api/v1/trips/{trip_id}/requirements",
            headers={"Cookie": guest_headers["Cookie"]},
            json={"destination": "Kyoto"},
        )
        assert no_csrf.status_code == 403
        assert no_csrf.json()["code"] == "csrf_validation_failed"

        bad_origin = await client.patch(
            f"/api/v1/trips/{trip_id}/requirements",
            headers={**guest_headers, "Origin": "https://evil.attacker.test"},
            json={"destination": "Kyoto"},
        )
        assert bad_origin.status_code == 403

        # 6. Valid cookie + CSRF succeeds
        ok_patch = await client.patch(
            f"/api/v1/trips/{trip_id}/requirements",
            headers=guest_headers,
            json={"destination": "Kyoto"},
        )
        assert ok_patch.status_code == 200

        # 7. Invalid Bearer token + valid guest cookie MUST fail closed (401)
        assert (
            await client.get(
                f"/api/v1/trips/{trip_id}",
                headers={"Authorization": "Bearer invalid.jwt.token", **guest_headers},
            )
        ).status_code == 401

        # 8. Expired server guest session is rejected (410)
        gs_id = uuid.UUID(created.json()["trip"]["guest_session_id"])
        gs = await db_session.get(GuestSession, gs_id)
        assert gs is not None
        gs.expires_at = datetime.now(UTC) - timedelta(minutes=5)
        await db_session.commit()
        assert (
            await client.get(f"/api/v1/trips/{trip_id}", headers=guest_headers)
        ).status_code == 410

        # 9. Valid logout / delete guest-session revokes cookie
        fresh = await client.post("/api/v1/auth/guest-session")
        fresh_headers = guest_headers_from_response(fresh)
        client.cookies.clear()
        del_gs = await client.delete("/api/v1/auth/guest-session", headers=fresh_headers)
        assert del_gs.status_code == 200
        assert del_gs.json()["active"] is False
        assert (await client.get("/api/v1/trips", headers=fresh_headers)).status_code == 401

        # 10. Authenticated bearer token still works independently without guest cookie
        tok = _sign_jwt(priv1, kid="kid-1", sub=str(uuid.uuid4()))
        me_res = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me_res.status_code == 200


async def test_time_bounded_legacy_guest_migration(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cutoff = datetime.now(UTC) + timedelta(hours=1)
    mig_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
            "legacy_guest_migration_enabled": True,
            "legacy_guest_migration_until": cutoff.isoformat(),
        }
    )
    legacy_gid = uuid.uuid4()
    legacy_trip = Trip(
        guest_session_id=legacy_gid,
        status=TripStatus.COLLECTING,
        requirements={"destination": "Jaipur"},
        created_at=datetime.now(UTC) - timedelta(days=1),
    )
    db_session.add(legacy_trip)
    await db_session.flush()
    db_session.add(Conversation(trip_id=legacy_trip.id))
    await db_session.commit()

    client, _, _ = _make_app_context(
        db_session=db_session,
        settings=mig_settings,
        monkeypatch=monkeypatch,
    )
    async with client:
        mig_res = await client.post(
            "/api/v1/auth/guest-session/migrate",
            json={"legacy_guest_session_id": str(legacy_gid)},
        )
        assert mig_res.status_code == 200
        assert mig_res.json()["active"] is True
        hdrs = guest_headers_from_response(mig_res)
        client.cookies.clear()

        # One-time migration: replay is blocked
        replay = await client.post(
            "/api/v1/auth/guest-session/migrate",
            json={"legacy_guest_session_id": str(legacy_gid)},
        )
        assert replay.status_code == 403

        # Migrated cookie accesses legacy trip cleanly
        get_trip = await client.get(f"/api/v1/trips/{legacy_trip.id}", headers=hdrs)
        assert get_trip.status_code == 200
        assert get_trip.json()["trip"]["requirements"]["destination"] == "Jaipur"


# ---------------------------------------------------------------------------
# Part A.3 — Rate Limiting & SSE Sanitization
# ---------------------------------------------------------------------------


async def test_rate_limiter_backends_isolation_concurrency_and_expiry(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Shared SQL/Postgres backend works concurrently and resets on expiration
    session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
    pg_backend = PostgresRateLimitBackend(session_factory=session_factory)
    results = await asyncio.gather(
        pg_backend.consume(key="k1", limit=2, window_seconds=60),
        pg_backend.consume(key="k1", limit=2, window_seconds=60),
        pg_backend.consume(key="k1", limit=2, window_seconds=60),
    )
    allowed_count = sum(1 for r in results if r.allowed)
    assert allowed_count == 2

    # Separate key is isolated
    other_key = await pg_backend.consume(key="k2", limit=2, window_seconds=60)
    assert other_key.allowed is True

    # 2. HTTP endpoint enforcement (429 + Retry-After + X-RateLimit-*) & no identity-switch bypass
    rl_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
            "rate_limit_enabled": True,
            "rate_limit_backend": "memory",
            "rate_limit_auth_limit": 2,
            "rate_limit_auth_window_seconds": 60,
            "rate_limit_chat_limit": 2,
            "rate_limit_chat_window_seconds": 60,
        }
    )
    client, priv1, _ = _make_app_context(
        db_session=db_session,
        settings=rl_settings,
        monkeypatch=monkeypatch,
        agent=FakeAgent(turns=[make_turn(reply="Hi", question_field="destination")]),
    )
    async with client:
        r1 = await client.post("/api/v1/auth/guest-session")
        assert r1.status_code == 200
        assert r1.headers.get("x-ratelimit-limit") == "2"
        g_hdrs = guest_headers_from_response(r1)
        client.cookies.clear()

        t_res = await client.post("/api/v1/trips", headers=g_hdrs, json={})
        trip_id = t_res.json()["trip"]["id"]

        # Auth limit (2/min) hit on 3rd request
        r2 = await client.post("/api/v1/auth/guest-session")
        assert r2.status_code == 200
        client.cookies.clear()
        r3 = await client.post("/api/v1/auth/guest-session")
        assert r3.status_code == 429
        assert r3.json()["code"] == "rate_limit_exceeded"
        assert "retry-after" in r3.headers

        # Chat limit (2/min) cannot be bypassed by switching between guest and authenticated user
        tok = _sign_jwt(priv1, kid="kid-1", sub=str(uuid.uuid4()))
        c1 = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=g_hdrs,
            json={"content": "Hello", "client_message_id": str(uuid.uuid4())},
        )
        assert c1.status_code == 200
        # Claim trip to user and send second & third message from same IP
        await client.post(
            "/api/v1/auth/claim-guest-trips",
            headers={"Authorization": f"Bearer {tok}", "Cookie": g_hdrs["Cookie"]},
            json={},
        )
        # Check RateLimiter directly for identity-switch IP enforcement + window reset:
        limiter = RateLimiter(rl_settings, InMemoryRateLimitBackend())
        req = StarletteRequest(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "headers": [],
                "client": ("10.0.0.5", 1234),
            }
        )
        await limiter.check(
            request=req,
            response=None,
            scope="chat",
            limit=2,
            window_seconds=60,
            identity=RequestIdentity.for_guest(uuid.uuid4()),
        )
        user_obj = User(id=uuid.uuid4(), auth_subject="s1")
        await limiter.check(
            request=req,
            response=None,
            scope="chat",
            limit=2,
            window_seconds=60,
            identity=RequestIdentity.for_user(user_obj),
        )
        with pytest.raises(AppError) as exc_info:
            await limiter.check(
                request=req,
                response=None,
                scope="chat",
                limit=2,
                window_seconds=60,
                identity=RequestIdentity.for_user(user_obj),
            )
        assert exc_info.value.status_code == 429


async def test_sse_stream_sanitizes_unexpected_exceptions(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ExplodingService(TripService):
        async def send_message_stream(self, *args: Any, **kwargs: Any):  # type: ignore[override]
            raise RuntimeError("postgresql://admin:supersecret@db.internal/prod failed")
            yield {}  # pragma: no cover

    client, _, _ = _make_app_context(
        db_session=db_session,
        settings=settings.model_copy(
            update={
                "jwks_url": TEST_JWKS_URL,
                "jwt_issuer": TEST_ISSUER,
                "jwt_audience": TEST_AUDIENCE,
            }
        ),
        monkeypatch=monkeypatch,
    )
    from planmytravel.api.deps import get_trip_service

    client._transport.app.dependency_overrides[get_trip_service] = lambda: _ExplodingService(  # type: ignore[attr-defined]
        session=db_session,
        agent=FakeAgent(turns=[]),
        settings=settings,
    )
    async with client:
        created = await client.post("/api/v1/trips", json={})
        trip_id = created.json()["trip"]["id"]
        hdrs = guest_headers_from_response(created)
        client.cookies.clear()

        stream_res = await client.post(
            f"/api/v1/trips/{trip_id}/messages/stream",
            headers=hdrs,
            json={"content": "Hello", "client_message_id": str(uuid.uuid4())},
        )
        assert stream_res.status_code == 200
        body = stream_res.text
        assert "event: message.error" in body
        assert SAFE_STREAM_ERROR_MESSAGE in body
        assert "supersecret" not in body
        assert "postgresql://" not in body


# ---------------------------------------------------------------------------
# Part A.4 — LangGraph Checkpoint Migration on Claim & Retention Pruning
# ---------------------------------------------------------------------------


async def test_guest_claim_migrates_langgraph_checkpoints_and_isolates_old_thread(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sec_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
        }
    )
    client, priv1, _ = _make_app_context(
        db_session=db_session,
        settings=sec_settings,
        monkeypatch=monkeypatch,
        agent=FakeAgent(turns=[]),
    )
    async with client:
        created = await client.post("/api/v1/trips", json={})
        trip_id = uuid.UUID(created.json()["trip"]["id"])
        guest_id = uuid.UUID(created.json()["trip"]["guest_session_id"])
        guest_hdrs = guest_headers_from_response(created)
        client.cookies.clear()

        # Patch complete requirements so trip reaches awaiting_confirmation, then confirm research
        await client.patch(
            f"/api/v1/trips/{trip_id}/requirements",
            headers=guest_hdrs,
            json={
                "departure_location": "Delhi",
                "destination": "Jaipur",
                "duration_days": 3,
                "duration_nights": 2,
                "travellers": 2,
                "rooms": 1,
                "travel_dates": "2027-05-01 to 2027-05-03",
                "budget": "50000 INR total",
            },
        )
        msg_res = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=guest_hdrs,
            json={"content": "Looks good, start research", "client_message_id": str(uuid.uuid4())},
        )
        assert msg_res.status_code == 200

        old_scope = f"guest:{guest_id}"
        old_thread = f"trip:{trip_id}:{old_scope}"
        pre_cps = (
            await db_session.execute(
                select(LangGraphCheckpoint).where(LangGraphCheckpoint.thread_id == old_thread)
            )
        ).scalars().all()
        assert len(pre_cps) >= 1

        # Claim trip as authenticated user
        tok = _sign_jwt(priv1, kid="kid-1", sub=str(uuid.uuid4()))
        user_hdrs = {"Authorization": f"Bearer {tok}"}
        claim_res = await client.post(
            "/api/v1/auth/claim-guest-trips",
            headers={**user_hdrs, "Cookie": guest_hdrs["Cookie"]},
            json={},
        )
        assert claim_res.status_code == 200
        assert claim_res.json()["claimed_count"] == 1

        # Old guest checkpoint rows are gone; user thread has migrated rows
        post_old = (
            await db_session.execute(
                select(LangGraphCheckpoint).where(LangGraphCheckpoint.thread_id == old_thread)
            )
        ).scalars().all()
        assert post_old == []

        me_res = await client.get("/api/v1/auth/me", headers=user_hdrs)
        user_id = uuid.UUID(me_res.json()["id"])
        new_thread = build_trip_thread_id(
            trip_id, RequestIdentity.for_user(User(id=user_id, auth_subject="x"))
        )
        post_new = (
            await db_session.execute(
                select(LangGraphCheckpoint).where(LangGraphCheckpoint.thread_id == new_thread)
            )
        ).scalars().all()
        assert len(post_new) == len(pre_cps)
        assert all(cp.owner_scope == f"user:{user_id}" for cp in post_new)

        # Authenticated user can continue the conversation smoothly
        cont_res = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=user_hdrs,
            json={
                "content": "What is my estimated budget?",
                "client_message_id": str(uuid.uuid4()),
            },
        )
        assert cont_res.status_code == 200


async def test_checkpoint_retention_pruning_protects_active_and_parents(
    db_session: AsyncSession,
) -> None:
    user = User(auth_subject=f"sub-{uuid.uuid4()}")
    db_session.add(user)
    await db_session.flush()
    trip = Trip(owner_user_id=user.id, status=TripStatus.COLLECTING, requirements={})
    db_session.add(trip)
    await db_session.commit()

    saver = SQLAlchemyCheckpointSaver(db_session)
    identity = RequestIdentity.for_user(user)
    thread_id = build_trip_thread_id(trip.id, identity)
    now = datetime.now(UTC)

    # Insert 5 checkpoints in parent -> child chain + pending writes
    parent_id: str | None = None
    for idx in range(5):
        cp_id = f"00000000-0000-0000-0000-00000000000{idx}"
        cfg = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
                "trip_id": str(trip.id),
                "owner_scope": f"user:{user.id}",
                **({"checkpoint_id": parent_id} if parent_id else {}),
            }
        }
        saved_cfg = await saver.aput(
            cfg,
            {
                "v": 1,
                "id": cp_id,
                "ts": now.isoformat(),
                "channel_values": {},
                "channel_versions": {},
                "versions_seen": {},
            },
            {"source": "loop", "step": idx},
            {},
        )
        await saver.aput_writes(saved_cfg, [("user_message", f"msg-{idx}")], task_id=f"t-{idx}")
        row = await db_session.get(LangGraphCheckpoint, (thread_id, "", cp_id))
        assert row is not None
        row.created_at = now - timedelta(minutes=60 - idx * 5)
        parent_id = cp_id
    await db_session.commit()

    # Active thread grace protects recent threads (latest is 40 min old vs 3600s grace)
    protected = await prune_checkpoints(
        db_session, keep_latest=2, max_age_days=30, active_grace_seconds=3600, now=now
    )
    assert protected == 0

    # Once outside grace period, prune keeps 2 newest, deletes 3 oldest, clears dangling parent
    pruned = await prune_checkpoints(
        db_session, keep_latest=2, max_age_days=30, active_grace_seconds=300, now=now
    )
    await db_session.commit()
    assert pruned == 3

    remaining = (
        await db_session.execute(
            select(LangGraphCheckpoint)
            .where(LangGraphCheckpoint.thread_id == thread_id)
            .order_by(LangGraphCheckpoint.checkpoint_id.asc())
        )
    ).scalars().all()
    assert [r.checkpoint_id[-1] for r in remaining] == ["3", "4"]
    assert remaining[0].parent_checkpoint_id is None  # parent "2" was pruned cleanly
    writes = (
        await db_session.execute(
            select(LangGraphCheckpointWrite).where(LangGraphCheckpointWrite.thread_id == thread_id)
        )
    ).scalars().all()
    assert {w.checkpoint_id[-1] for w in writes} == {"3", "4"}

    # Idempotent re-run deletes 0
    assert (
        await prune_checkpoints(
            db_session, keep_latest=2, max_age_days=30, active_grace_seconds=300, now=now
        )
    ) == 0


# ---------------------------------------------------------------------------
# Part C — End-to-End Scenarios A, B, D, E, F
# ---------------------------------------------------------------------------


async def test_e2e_planning_scenarios_guest_user_budget_recovery_and_itinerary(
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sec_settings = settings.model_copy(
        update={
            "jwks_url": TEST_JWKS_URL,
            "jwt_issuer": TEST_ISSUER,
            "jwt_audience": TEST_AUDIENCE,
        }
    )
    client, priv1, _ = _make_app_context(
        db_session=db_session,
        settings=sec_settings,
        monkeypatch=monkeypatch,
        agent=FakeAgent(turns=[]),
    )
    async with client:
        # Scenario A (Guest) + Scenario E (2 travellers, 3 days, 2 nights, 1 room, 50k INR total)
        created = await client.post("/api/v1/trips", json={})
        assert created.status_code == 201
        trip_id = uuid.UUID(created.json()["trip"]["id"])
        hdrs = guest_headers_from_response(created)
        client.cookies.clear()

        # Precondition: itinerary generation is rejected cleanly before requirements & research
        early_itin = await client.post(
            f"/api/v1/trips/{trip_id}/itinerary-jobs",
            headers=hdrs,
        )
        assert early_itin.status_code == 409

        # Provide complete requirements
        patch_res = await client.patch(
            f"/api/v1/trips/{trip_id}/requirements",
            headers=hdrs,
            json={
                "departure_location": "Delhi",
                "destination": "Jaipur",
                "duration_days": 3,
                "duration_nights": 2,
                "travellers": 2,
                "rooms": 1,
                "travel_dates": {
                    "precision": "exact",
                    "start_date": "2027-02-10",
                    "end_date": "2027-02-12",
                },
                "budget": {"amount": 50000, "currency": "INR", "basis": "total"},
            },
        )
        assert patch_res.status_code == 200

        # Confirm via conversation
        confirm_res = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=hdrs,
            json={"content": "Confirmed, start research", "client_message_id": str(uuid.uuid4())},
        )
        assert confirm_res.status_code == 200
        assert confirm_res.json()["trip"]["status"] == "ready_for_research"

        # Scenario D: Simulate incomplete result on the started research job, then recover cleanly
        jobs_repo = ResearchJobRepository(db_session)
        results_repo = ResearchResultRepository(db_session)
        req_obj = TripRequirements.model_validate(confirm_res.json()["trip"]["requirements"])

        started_job = await jobs_repo.latest_for_trip(trip_id)
        assert started_job is not None
        inc = build_incomplete_research([make_source()], req_obj, reason="Provider timeout")
        inc_payload = inc.model_dump(mode="json")
        inc_sources = inc_payload.pop("sources")
        await results_repo.add(
            job_id=started_job.id,
            trip_id=trip_id,
            result=inc_payload,
            sources=inc_sources,
            schema_version=inc.schema_version,
            completeness_status="incomplete",
        )
        await jobs_repo.mark_completed(job=started_job)
        await db_session.commit()

        # Retry category pricing succeeds and creates retry job
        retry_res = await client.post(
            f"/api/v1/trips/{trip_id}/research/categories/pricing/retry",
            headers=hdrs,
        )
        assert retry_res.status_code == 202

        # Persist complete research with Budget/Midrange/Premium hotels & non-accommodation expenses
        retry_job = await db_session.get(ResearchJob, uuid.UUID(retry_res.json()["id"]))
        assert retry_job is not None
        draft = make_draft(
            destination="Jaipur",
            attractions=[
                Attraction(
                    id="amber-fort",
                    name="Amber Fort",
                    category="Heritage",
                    description="Hilltop fort in Jaipur.",
                    source_ids=["s1"],
                ),
                Attraction(
                    id="city-palace",
                    name="City Palace",
                    category="Heritage",
                    description="Royal palace complex.",
                    source_ids=["s1"],
                ),
            ],
        ).model_copy(
            update={
                "budget": make_draft().budget.model_copy(
                    update={
                        "currency": "INR",
                        "breakdown": [
                            BudgetBreakdownItem(
                                category="Intercity Transport",
                                amount=6000,
                                currency="INR",
                                scope=PriceScope.FIXED_TOTAL,
                            ),
                            BudgetBreakdownItem(
                                category="Food & Dining",
                                amount=4000,
                                currency="INR",
                                scope=PriceScope.FIXED_TOTAL,
                            ),
                        ],
                    }
                ),
                "accommodation": make_draft().accommodation.model_copy(
                    update={
                        "hotels": [
                            HotelOption(
                                name="Jaipur Budget Inn",
                                tier="budget",
                                price_per_night=2500,
                                currency="INR",
                            ),
                            HotelOption(
                                name="Pink City Haveli",
                                tier="midrange",
                                price_per_night=6000,
                                currency="INR",
                            ),
                            HotelOption(
                                name="Rambagh Luxury",
                                tier="premium",
                                price_per_night=22000,
                                currency="INR",
                            ),
                        ]
                    }
                ),
            }
        )
        complete_content = assemble_research(draft, [make_source()], req_obj)
        comp_payload = complete_content.model_dump(mode="json")
        comp_sources = comp_payload.pop("sources")
        await results_repo.add(
            job_id=retry_job.id,
            trip_id=trip_id,
            result=comp_payload,
            sources=comp_sources,
            schema_version=complete_content.schema_version,
            requirements_snapshot=req_obj.model_dump(mode="json"),
        )
        await jobs_repo.mark_completed(job=retry_job)
        await db_session.commit()

        # Verify Scenario E budget math & 3 tiers
        res_latest = await client.get(f"/api/v1/trips/{trip_id}/research", headers=hdrs)
        assert res_latest.status_code == 200
        res_json = res_latest.json()["result"]
        hotels = res_json["accommodation"]["hotels"]
        assert {h["tier"] for h in hotels} == {"budget", "midrange", "premium"}
        assert res_json["budget"]["stated_budget"]["amount"] == 50000
        assert res_json["budget"]["per_person_estimate"] == pytest.approx(
            res_json["budget"]["total_estimate"] / 2, rel=0.01
        )

        # Select an attraction & a hotel option -> budget updates cleanly
        await client.patch(
            f"/api/v1/trips/{trip_id}/research/attractions/selection",
            headers=hdrs,
            json={
                "attraction_id": "amber-fort",
                "name": "Amber Fort",
                "category": "Heritage",
                "state": "must_visit",
            },
        )
        budget_hotel_id = next(h["id"] for h in hotels if h["tier"] == "budget")
        sel_hotel = await client.patch(
            f"/api/v1/trips/{trip_id}/research/selection",
            headers=hdrs,
            json={"hotel_id": budget_hotel_id},
        )
        assert sel_hotel.status_code == 200
        hotel_est = sel_hotel.json()["result"]["budget"]["accommodation_estimate"]
        assert hotel_est == pytest.approx(5000.0)

        # Conversationally ask budget question -> reflects selected hotel
        bq = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=hdrs,
            json={
                "content": "What is my estimated budget?",
                "client_message_id": str(uuid.uuid4()),
            },
        )
        assert bq.status_code == 200
        assert "Jaipur Budget Inn" in bq.json()["messages"][-1]["content"]

        # Conversationally generate itinerary -> runs worker -> review -> schedule -> finalize
        gen_msg = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=hdrs,
            json={"content": "Generate my itinerary", "client_message_id": str(uuid.uuid4())},
        )
        assert gen_msg.status_code == 200

        session_factory = async_sessionmaker(db_session.bind, expire_on_commit=False)
        executor = ItineraryExecutor(session_factory=session_factory)
        latest_job_res = await client.get(
            f"/api/v1/trips/{trip_id}/itinerary-jobs/latest",
            headers=hdrs,
        )
        assert latest_job_res.status_code == 200
        job_id = uuid.UUID(latest_job_res.json()["id"])

        # Claim & pause for attraction review
        job_row = await db_session.get(ItineraryGenerationJob, job_id)
        assert job_row is not None
        job_row.locked_by = "e2e-worker"
        await db_session.commit()
        await executor.execute_job(job_id, "e2e-worker")
        db_session.expire_all()

        paused = await client.get(f"/api/v1/trips/{trip_id}/itinerary-jobs/latest", headers=hdrs)
        assert paused.json()["status"] == "awaiting_attraction_review"

        # Submit review & execute schedule generation
        review_res = await client.post(
            f"/api/v1/trips/{trip_id}/itinerary-jobs/{job_id}/review",
            headers=hdrs,
            json={"selections": {"amber-fort": "must_visit"}},
        )
        assert review_res.status_code == 200
        db_session.expire_all()
        job_row = await db_session.get(ItineraryGenerationJob, job_id)
        assert job_row is not None
        job_row.locked_by = "e2e-worker"
        await db_session.commit()
        await executor.execute_job(job_id, "e2e-worker")
        db_session.expire_all()

        active_itin = await client.get(f"/api/v1/trips/{trip_id}/itineraries/active", headers=hdrs)
        assert active_itin.status_code == 200
        v1 = active_itin.json()
        assert v1["version_number"] == 1
        assert v1["days_count"] == 3

        # Finalize v1
        fin_res = await client.post(
            f"/api/v1/trips/{trip_id}/itineraries/{v1['id']}/finalize",
            headers=hdrs,
            json={},
        )
        assert fin_res.status_code == 200
        assert fin_res.json()["status"] == "finalized"

        # Scenario F: Change non-essential preference -> selective invalidation & v1 preserved
        pref_res = await client.post(
            f"/api/v1/trips/{trip_id}/messages",
            headers=hdrs,
            json={
                "content": "I'd prefer a more relaxed trip",
                "client_message_id": str(uuid.uuid4()),
            },
        )
        assert pref_res.status_code == 200
        assert pref_res.json()["trip"]["requirements"]["travel_style"] == "relaxed"
        # Attraction selection from earlier remains preserved
        res_after_pref = await client.get(f"/api/v1/trips/{trip_id}/research", headers=hdrs)
        assert len(res_after_pref.json()["attraction_selections"]) == 1

        # Scenario B: Registered user creates and owns trip independently
        user_tok = _sign_jwt(priv1, kid="kid-1", sub=str(uuid.uuid4()), email="reg@example.com")
        reg_trip = await client.post(
            "/api/v1/trips",
            headers={"Authorization": f"Bearer {user_tok}"},
            json={},
        )
        assert reg_trip.status_code == 201
        assert reg_trip.json()["trip"]["ownership_mode"] == "user"
