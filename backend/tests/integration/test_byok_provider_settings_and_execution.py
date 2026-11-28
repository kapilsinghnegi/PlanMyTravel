from __future__ import annotations

import base64
import json
import os
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.web.cache import SearchCache
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebResult,
    WebSearchResponse,
)
from planmytravel.api.deps import (
    get_jwt_verifier,
    get_provider_settings_service,
    get_session,
    get_settings,
)
from planmytravel.core.auth import JWKSCache, NeonJWTVerifier, RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.core.encryption import encrypt_provider_secret
from planmytravel.db.base import Base
from planmytravel.main import create_app
from planmytravel.models.checkpoint import LangGraphCheckpoint
from planmytravel.models.provider_credential import (
    ProviderCredentialStatus,
    UserProviderCredential,
)
from planmytravel.models.research import ResearchJob, ResearchJobStatus, ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.repositories.provider_credentials import UserProviderCredentialRepository
from planmytravel.schemas.provider_settings import ProviderValidationResponse
from planmytravel.services.provider_settings_service import ProviderSettingsService
from planmytravel.services.research_service import ResearchService
from planmytravel.services.trip_service import TripService
from planmytravel.worker.runner import ResearchWorker
from tests.conftest import FakeAgent, issue_test_guest_headers

TEST_JWKS_URL = "https://auth.example.test/.well-known/jwks.json"
TEST_ISSUER = "https://auth.example.test"
TEST_AUDIENCE = "https://api.planmytravel.test"


def _make_ed25519_keypair(kid: str = "kid-byok-1") -> tuple[Ed25519PrivateKey, dict[str, Any]]:
    priv = Ed25519PrivateKey.generate()
    pub_bytes = priv.public_key().public_bytes_raw()
    x_b64 = base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii")
    return priv, {"kty": "OKP", "crv": "Ed25519", "kid": kid, "use": "sig", "x": x_b64}


def _sign_jwt(
    priv: Ed25519PrivateKey,
    *,
    sub: str,
    email: str,
    kid: str = "kid-byok-1",
) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": sub,
            "email": email,
            "name": email.split("@")[0],
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "iat": now,
            "exp": now + 3600,
        },
        priv,
        algorithm="EdDSA",
        headers={"kid": kid},
    )


def _byok_settings(**overrides: object) -> Settings:
    key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    base: dict[str, object] = {
        "_env_file": None,
        "app_env": "development",
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "jwks_url": TEST_JWKS_URL,
        "jwt_issuer": TEST_ISSUER,
        "jwt_audience": TEST_AUDIENCE,
        "secret_key": SecretStr("test-secret-key-for-sessions-only-123"),
        "provider_encryption_key": SecretStr(key),
        "groq_api_key": SecretStr("gsk_admin_fallback_0000"),
        "tavily_api_key": SecretStr("tvly-admin-fallback-0000"),
        "llm_max_retries": 0,
        "rate_limit_backend": "memory",
        "rate_limit_provider_settings_limit": 50,
    }
    base.update(overrides)
    return Settings(**base)


class _StubValidator:
    def __init__(self, responses: dict[str, ProviderValidationResponse] | None = None) -> None:
        self.responses = responses or {}
        self.calls: list[tuple[str, str]] = []

    async def validate(
        self, provider: str, api_key: str, settings: Settings
    ) -> ProviderValidationResponse:
        self.calls.append((provider, api_key))
        if api_key in self.responses:
            return self.responses[api_key]
        if "invalid" in api_key:
            return ProviderValidationResponse(
                provider=provider,  # type: ignore[arg-type]
                valid=False,
                status="invalid",
                message=f"{provider} rejected this API key.",
                error_code="invalid_api_key",
                validated_at=datetime.now(UTC),
            )
        return ProviderValidationResponse(
            provider=provider,  # type: ignore[arg-type]
            valid=True,
            status="valid",
            message=f"{provider} key verified.",
            error_code=None,
            validated_at=datetime.now(UTC),
        )


def _make_app(
    db_session: AsyncSession,
    settings: Settings,
    validator: _StubValidator,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[AsyncClient, Ed25519PrivateKey]:
    priv, jwk = _make_ed25519_keypair()

    class _FakeJWKSClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeJWKSClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str) -> httpx.Response:
            return httpx.Response(
                200,
                request=httpx.Request("GET", url),
                content=json.dumps({"keys": [jwk]}),
            )

    monkeypatch.setattr("planmytravel.core.auth.httpx.AsyncClient", _FakeJWKSClient)
    verifier = NeonJWTVerifier(settings, jwks_cache=JWKSCache(TEST_JWKS_URL, ttl_seconds=3600))

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_provider_settings_service] = lambda: ProviderSettingsService(
        db_session, settings, validator=validator  # type: ignore[arg-type]
    )
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return client, priv


async def test_provider_settings_api_requires_auth_enforces_allowlist_and_masks_secrets(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _byok_settings()
    validator = _StubValidator()
    client, priv = _make_app(db_session, settings, validator, monkeypatch)

    try:
        # Unauthenticated & guest sessions cannot access BYOK settings
        unauth = await client.get("/api/v1/settings/providers")
        assert unauth.status_code == 401

        _, guest_headers = await issue_test_guest_headers(db_session, settings)
        guest_put = await client.put(
            "/api/v1/settings/providers/groq",
            headers=guest_headers,
            json={"api_key": "gsk_guest_blocked_1234"},
        )
        assert guest_put.status_code == 401

        user_a_token = _sign_jwt(priv, sub="user-a-sub", email="a@example.com")
        user_b_token = _sign_jwt(priv, sub="user-b-sub", email="b@example.com")
        headers_a = {"Authorization": f"Bearer {user_a_token}"}
        headers_b = {"Authorization": f"Bearer {user_b_token}"}

        # Unsupported provider rejected by allowlist
        bad_provider = await client.put(
            "/api/v1/settings/providers/openai",
            headers=headers_a,
            json={"api_key": "sk-unsupported-123456"},
        )
        assert bad_provider.status_code == 422

        # Initial GET shows admin fallback active, no user key configured
        initial = await client.get("/api/v1/settings/providers", headers=headers_a)
        assert initial.status_code == 200
        assert initial.headers.get("cache-control") == "no-store"
        providers_map = {item["provider"]: item for item in initial.json()["providers"]}
        assert providers_map["groq"]["credential_source"] == "admin"
        assert providers_map["groq"]["configured"] is False
        assert providers_map["tavily"]["credential_source"] == "admin"

        # Invalid key rejected and NOT stored
        bad_save = await client.put(
            "/api/v1/settings/providers/groq",
            headers=headers_a,
            json={"api_key": "gsk_invalid_secret_9999"},
        )
        assert bad_save.status_code == 400
        assert bad_save.json()["code"] == "invalid_provider_key"

        # Valid Groq key saved encrypted, masked in response, plaintext absent
        raw_groq = "gsk_userA_valid_secret_8877"
        good_save = await client.put(
            "/api/v1/settings/providers/groq",
            headers=headers_a,
            json={"api_key": raw_groq},
        )
        assert good_save.status_code == 200
        assert good_save.headers.get("cache-control") == "no-store"
        saved_body = good_save.json()
        assert saved_body["configured"] is True
        assert saved_body["credential_source"] == "user"
        assert saved_body["masked_key"].startswith("gsk_")
        assert saved_body["masked_key"].endswith("8877")
        assert raw_groq not in json.dumps(saved_body)

        # DB holds ciphertext only, never plaintext
        row = (
            await db_session.execute(
                select(UserProviderCredential).where(UserProviderCredential.provider == "groq")
            )
        ).scalar_one()
        assert raw_groq not in row.encrypted_api_key
        assert row.encrypted_api_key.startswith("v1:")

        # User B isolation: cannot see or delete User A's credential
        user_b_list = await client.get("/api/v1/settings/providers", headers=headers_b)
        b_groq = {i["provider"]: i for i in user_b_list.json()["providers"]}["groq"]
        assert b_groq["configured"] is False
        assert b_groq["credential_source"] == "admin"

        b_delete = await client.delete("/api/v1/settings/providers/groq", headers=headers_b)
        assert b_delete.status_code == 200
        assert b_delete.json()["deleted"] is False

        # Validate stored key & delete for User A
        val_res = await client.post("/api/v1/settings/providers/groq/validate", headers=headers_a)
        assert val_res.status_code == 200
        assert val_res.json()["valid"] is True

        del_res = await client.delete("/api/v1/settings/providers/groq", headers=headers_a)
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True
        assert del_res.json()["credential_source"] == "admin"
    finally:
        await client.aclose()


async def test_research_worker_verifies_ownership_resolves_user_vs_guest_and_prevents_leaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _byok_settings()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    used_groq_keys: list[str] = []
    used_tavily_keys: list[str] = []

    class _FakeGroqRouter:
        name = "groq"
        model = "openai/gpt-oss-120b"

        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        async def complete_json(self, **kwargs: Any) -> LLMCompletion:
            used_groq_keys.append(self.api_key)
            if "invalid" in self.api_key:
                raise LLMProviderFailure(
                    "Invalid API Key",
                    provider="groq",
                    model=self.model,
                    category=LLMErrorCategory.AUTH,
                    status_code=401,
                )
            schema_name = kwargs.get("schema_name", "")
            if "attraction" in schema_name:
                data = {
                    "attractions": [],
                    "local_experiences": [],
                    "day_trips": [],
                    "restaurants": [],
                }
            else:
                data = {
                    "destination": "Kyoto",
                    "overview": "Kyoto guide",
                    "highlights": ["Fushimi Inari"],
                    "attractions": [
                        {
                            "name": "Fushimi Inari",
                            "description": "Historic shrine",
                            "category": "sightseeing",
                            "source_ids": ["S1"],
                        }
                    ],
                    "local_experiences": [],
                    "day_trips": [],
                    "restaurants": [],
                    "insights": [],
                    "transportation": {"overview": "Trains", "routes": []},
                    "accommodation": {"overview": "Central hotels", "areas": [], "hotels": []},
                    "practical_info": {},
                    "budget": {
                        "currency": "USD",
                        "total_estimate": 1500,
                        "breakdown": [],
                    },
                }
            return LLMCompletion(
                data=data,
                provider="groq",
                model=self.model,
                usage=TokenUsage(),
            )

        async def aclose(self) -> None:
            return None

    class _FakeTavily:
        name = "tavily"

        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        async def search(
            self, *, query: str, max_results: int | None = None, search_depth: str | None = None
        ) -> WebSearchResponse:
            used_tavily_keys.append(self.api_key)
            if "invalid" in self.api_key:
                raise WebResearchFailure(
                    "Unauthorized",
                    provider="tavily",
                    category=WebErrorCategory.AUTH,
                    status_code=401,
                )
            return WebSearchResponse(
                query=query,
                provider="tavily",
                results=[
                    WebResult(
                        title="Kyoto Official Guide",
                        url="https://kyoto.travel/en/",
                        content="Kyoto travel highlights and costs.",
                    )
                ],
                retrieved_at=datetime.now(UTC),
            )

        async def health_check(self) -> bool:
            return True

        def validate_configuration(self) -> list[str]:
            return []

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(
        "planmytravel.services.provider_resolver.build_llm_router",
        lambda _s, creds=None: _FakeGroqRouter(
            creds.groq_api_key
            if creds and creds.groq_api_key
            else _s.groq_api_key.get_secret_value()
        ),
    )
    monkeypatch.setattr(
        "planmytravel.services.provider_resolver.build_web_research_provider",
        lambda _s, *, api_key=None: _FakeTavily(api_key or _s.tavily_api_key.get_secret_value()),
    )

    try:
        async with session_factory() as session:
            user = User(auth_subject="worker-user", email="worker@example.com")
            other_user = User(auth_subject="other-user", email="other@example.com")
            session.add_all([user, other_user])
            await session.flush()

            repo = UserProviderCredentialRepository(session)
            enc_g, vg = encrypt_provider_secret(
                "gsk_user_worker_key_4321",
                user_id=user.id,
                provider="groq",
                settings=settings,
            )
            enc_t, vt = encrypt_provider_secret(
                "tvly-user-worker-key-4321",
                user_id=user.id,
                provider="tavily",
                settings=settings,
            )
            await repo.upsert_for_user(
                user_id=user.id,
                provider="groq",
                encrypted_api_key=enc_g,
                encryption_key_version=vg,
                key_prefix="gsk_",
                key_last4="4321",
            )
            await repo.upsert_for_user(
                user_id=user.id,
                provider="tavily",
                encrypted_api_key=enc_t,
                encryption_key_version=vt,
                key_prefix="tvly-",
                key_last4="4321",
            )

            reqs = {
                "destination": "Kyoto",
                "duration_days": 3,
                "travellers": 2,
                "departure_location": "Tokyo",
                "travel_dates": {"precision": "flexible", "description": "May"},
                "budget": {"amount": 2000, "currency": "USD", "basis": "total"},
            }
            user_trip = Trip(
                owner_user_id=user.id,
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=reqs,
                confirmed_at=datetime.now(UTC),
            )
            guest_sess_id = uuid.uuid4()
            guest_trip = Trip(
                guest_session_id=guest_sess_id,
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=reqs,
                confirmed_at=datetime.now(UTC),
            )
            session.add_all([user_trip, guest_trip])
            await session.commit()

            research_svc = ResearchService(session, settings)
            user_job_resp = await research_svc.start(
                user_trip.id, RequestIdentity.for_user(user)
            )
            guest_job_resp = await research_svc.start(
                guest_trip.id, RequestIdentity.for_guest(guest_sess_id)
            )

            # Verify jobs store trusted owner_user_id (not keys)
            user_job = await session.get(ResearchJob, user_job_resp.id)
            guest_job = await session.get(ResearchJob, guest_job_resp.id)
            assert user_job is not None and user_job.owner_user_id == user.id
            assert guest_job is not None and guest_job.owner_user_id is None

        worker = ResearchWorker(
            settings=settings,
            session_factory=session_factory,
            search_cache=SearchCache(ttl_seconds=60, max_entries=32),
            use_dynamic_providers=True,
        )

        # Process both jobs
        assert await worker.run_once() is True
        assert await worker.run_once() is True

        assert "gsk_user_worker_key_4321" in used_groq_keys
        assert "tvly-user-worker-key-4321" in used_tavily_keys
        assert "gsk_admin_fallback_0000" in used_groq_keys
        assert "tvly-admin-fallback-0000" in used_tavily_keys

        # Verify no API keys leaked into jobs or results
        async with session_factory() as session:
            all_jobs = (await session.execute(select(ResearchJob))).scalars().all()
            all_results = (await session.execute(select(ResearchResult))).scalars().all()
            assert all(j.status == ResearchJobStatus.COMPLETED for j in all_jobs)
            dumped = json.dumps([j.requirements_snapshot for j in all_jobs]) + json.dumps(
                [r.result for r in all_results]
            )
            assert "gsk_user_worker_key_4321" not in dumped
            assert "tvly-user-worker-key-4321" not in dumped

            # Test mismatched owner_user_id fails without executing research
            mismatch_job = ResearchJob(
                trip_id=user_trip.id,
                owner_user_id=other_user.id,
                status=ResearchJobStatus.PENDING,
                run_type="full",
                requirements_snapshot=reqs,
                max_attempts=3,
            )
            session.add(mismatch_job)
            await session.commit()
            mismatch_id = mismatch_job.id

        assert await worker.run_once() is True
        async with session_factory() as session:
            mismatched = await session.get(ResearchJob, mismatch_id)
            assert mismatched is not None
            assert mismatched.status == ResearchJobStatus.FAILED
            assert "ownership" in (mismatched.safe_error or "").lower()

            # Invalid user Groq key: no admin fallback, immediate fail, credential marked invalid
            enc_bad, vb = encrypt_provider_secret(
                "gsk_invalid_worker_key_0001",
                user_id=user.id,
                provider="groq",
                settings=settings,
            )
            await UserProviderCredentialRepository(session).upsert_for_user(
                user_id=user.id,
                provider="groq",
                encrypted_api_key=enc_bad,
                encryption_key_version=vb,
                key_prefix="gsk_",
                key_last4="0001",
            )
            bad_job = ResearchJob(
                trip_id=user_trip.id,
                owner_user_id=user.id,
                status=ResearchJobStatus.PENDING,
                run_type="full",
                requirements_snapshot=reqs,
                max_attempts=3,
            )
            session.add(bad_job)
            await session.commit()
            bad_job_id = bad_job.id

        assert await worker.run_once() is True
        async with session_factory() as session:
            failed_job = await session.get(ResearchJob, bad_job_id)
            assert failed_job is not None
            assert failed_job.status == ResearchJobStatus.FAILED
            assert "Groq API key" in (failed_job.safe_error or "")
            cred = await UserProviderCredentialRepository(session).get_for_user_provider(
                user.id, "groq"
            )
            assert cred is not None
            assert cred.status == ProviderCredentialStatus.INVALID.value
    finally:
        await engine.dispose()


async def test_trip_service_resolves_user_groq_without_checkpoint_leak(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _byok_settings()
    user = User(auth_subject="chat-user", email="chat@example.com")
    db_session.add(user)
    await db_session.flush()

    secret_key = "gsk_user_chat_secret_9876"
    enc, ver = encrypt_provider_secret(
        secret_key, user_id=user.id, provider="groq", settings=settings
    )
    await UserProviderCredentialRepository(db_session).upsert_for_user(
        user_id=user.id,
        provider="groq",
        encrypted_api_key=enc,
        encryption_key_version=ver,
        key_prefix="gsk_",
        key_last4="9876",
    )
    await db_session.commit()

    # FakeAgent directly injected uses test double cleanly; real TripAssistantAgent triggers BYOK
    svc = TripService(session=db_session, agent=FakeAgent(), settings=settings)
    created = await svc.create_trip(RequestIdentity.for_user(user))
    assert created.trip.owner_user_id == user.id

    # Real TripAssistantAgent dynamically resolves user's BYOK Groq key per turn
    seen_groq_keys: list[str] = []

    class _TurnRouter:
        name = "groq"
        model = "openai/gpt-oss-120b"
        last_failure = None

        def __init__(self, key: str) -> None:
            self.key = key

        async def complete_json(self, **kwargs: Any) -> LLMCompletion:
            seen_groq_keys.append(self.key)
            return LLMCompletion(
                data={
                    "reply": "Kyoto sounds wonderful! When are you travelling?",
                    "requirements": {"destination": "Kyoto"},
                    "question_field": "travel_dates",
                },
                provider="groq",
                model=self.model,
                usage=TokenUsage(),
            )

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(
        "planmytravel.services.provider_resolver.build_llm_router",
        lambda _s, creds=None: _TurnRouter(
            creds.groq_api_key
            if creds and creds.groq_api_key
            else _s.groq_api_key.get_secret_value()
        ),
    )

    byok_svc = TripService(
        session=db_session,
        agent=TripAssistantAgent(None),
        settings=settings,
    )
    state_res = await byok_svc.send_message(
        created.trip.id,
        RequestIdentity.for_user(user),
        "I want to visit Kyoto",
        None,
    )
    assert seen_groq_keys == [secret_key]
    assert state_res.trip.requirements.destination == "Kyoto"

    checkpoints = (await db_session.execute(select(LangGraphCheckpoint))).scalars().all()
    assert checkpoints
    assert all(secret_key.encode() not in cp.checkpoint for cp in checkpoints)
