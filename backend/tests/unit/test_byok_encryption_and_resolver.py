from __future__ import annotations

import base64
import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from groq import APITimeoutError, AuthenticationError, RateLimitError
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.factory import LLMCredentials, build_llm_router
from planmytravel.ai.research.web.cache import SearchCache
from planmytravel.ai.research.web.cached import CachedWebResearchProvider
from planmytravel.ai.research.web.types import WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.core.encryption import (
    CredentialEncryptionError,
    decode_encryption_key,
    decrypt_provider_secret,
    encrypt_provider_secret,
    mask_api_key,
)
from planmytravel.models.user import User
from planmytravel.repositories.provider_credentials import UserProviderCredentialRepository
from planmytravel.services.provider_resolver import ProviderCredentialResolver
from planmytravel.services.provider_validation import ProviderValidator


def _b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "secret_key": SecretStr("test-secret-key-for-sessions-only-123"),
        "provider_encryption_key": SecretStr(_b64_key()),
        "groq_api_key": SecretStr("gsk_admin_default_key_1234"),
        "tavily_api_key": SecretStr("tvly-admin-default-key-5678"),
        "fallback_llm_provider": "openai",
        "fallback_llm_model": "gpt-4o-mini",
        "fallback_llm_api_key": SecretStr("sk-admin-fallback-key"),
        "fallback_llm_base_url": "https://api.openai.com/v1",
        "rate_limit_backend": "memory",
    }
    base.update(overrides)
    return Settings(**base)


def test_aes_gcm_roundtrip_unique_nonce_aad_binding_and_key_rotation() -> None:
    key_v1 = _b64_key()
    key_v2 = os.urandom(32).hex()
    assert len(decode_encryption_key(key_v1)) == 32
    assert len(decode_encryption_key(key_v2)) == 32

    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    settings_v1 = _settings(provider_encryption_key=SecretStr(key_v1))
    secret = "gsk_user_secret_value_abc9876"

    env_1, ver_1 = encrypt_provider_secret(
        secret, user_id=user_a, provider="groq", settings=settings_v1
    )
    env_2, ver_2 = encrypt_provider_secret(
        secret, user_id=user_a, provider="groq", settings=settings_v1
    )
    assert ver_1 == 1 and ver_2 == 1
    assert env_1.startswith("v1:")
    assert env_1 != env_2
    assert secret not in env_1

    assert (
        decrypt_provider_secret(env_1, user_id=user_a, provider="groq", settings=settings_v1)
        == secret
    )

    # Cross-user and cross-provider AAD protection
    with pytest.raises(CredentialEncryptionError):
        decrypt_provider_secret(env_1, user_id=user_b, provider="groq", settings=settings_v1)
    with pytest.raises(CredentialEncryptionError):
        decrypt_provider_secret(env_1, user_id=user_a, provider="tavily", settings=settings_v1)

    # Tampered ciphertext fails integrity check
    parts = env_1.split(":")
    tampered = f"{parts[0]}:{parts[1]}:AAAA{parts[2][4:]}"
    with pytest.raises(CredentialEncryptionError):
        decrypt_provider_secret(tampered, user_id=user_a, provider="groq", settings=settings_v1)

    # Key rotation: v2 active, v1 in fallback keyring still decrypts existing v1 envelopes
    settings_v2 = _settings(
        provider_encryption_key=SecretStr(key_v2),
        provider_encryption_key_version=2,
        provider_encryption_fallback_keys=SecretStr(f"1:{key_v1}"),
    )
    assert (
        decrypt_provider_secret(env_1, user_id=user_a, provider="groq", settings=settings_v2)
        == secret
    )
    env_v2, ver_v2 = encrypt_provider_secret(
        secret, user_id=user_a, provider="groq", settings=settings_v2
    )
    assert ver_v2 == 2
    assert env_v2.startswith("v2:")
    assert (
        decrypt_provider_secret(env_v2, user_id=user_a, provider="groq", settings=settings_v2)
        == secret
    )

    # Separate from SECRET_KEY
    other_secret_settings = _settings(
        provider_encryption_key=SecretStr(key_v1),
        secret_key=SecretStr("completely-different-secret-key-xyz"),
    )
    assert (
        decrypt_provider_secret(
            env_1, user_id=user_a, provider="groq", settings=other_secret_settings
        )
        == secret
    )


def test_mask_api_key_never_exposes_body() -> None:
    prefix, last4 = mask_api_key("gsk_supersecretbody1234567890")
    assert prefix == "gsk_"
    assert last4 == "7890"
    assert "supersecret" not in f"{prefix}{last4}"

    t_prefix, t_last4 = mask_api_key("tvly-dev-abcdef1234569999")
    assert t_prefix == "tvly-dev-"
    assert t_last4 == "9999"


async def test_resolver_independent_priority_and_no_admin_fallback_for_user_groq(
    db_session: AsyncSession,
) -> None:
    settings = _settings()
    user = User(auth_subject="auth-user-1", email="u1@example.com")
    db_session.add(user)
    await db_session.flush()

    repo = UserProviderCredentialRepository(db_session)
    env_groq, ver_groq = encrypt_provider_secret(
        "gsk_user_only_key_1111", user_id=user.id, provider="groq", settings=settings
    )
    await repo.upsert_for_user(
        user_id=user.id,
        provider="groq",
        encrypted_api_key=env_groq,
        encryption_key_version=ver_groq,
        key_prefix="gsk_",
        key_last4="1111",
    )
    await db_session.commit()

    resolver = ProviderCredentialResolver(db_session, settings)
    resolved_groq = await resolver.resolve_provider("groq", user_id=user.id)
    resolved_tavily = await resolver.resolve_provider("tavily", user_id=user.id)

    assert resolved_groq.credential_source == "user"
    assert resolved_groq.api_key == "gsk_user_only_key_1111"
    assert resolved_tavily.credential_source == "admin"
    assert resolved_tavily.api_key == "tvly-admin-default-key-5678"

    # User Groq key MUST NOT attach admin fallback LLM provider
    router = resolver.build_llm_router(resolved_groq)
    try:
        assert len(router.providers) == 1
        assert router.fallback is None
    finally:
        await router.aclose()

    # Guest (user_id=None) uses admin credentials for both providers
    guest_groq = await resolver.resolve_provider("groq", user_id=None)
    assert guest_groq.credential_source == "admin"
    assert guest_groq.api_key == "gsk_admin_default_key_1234"
    guest_router = resolver.build_llm_router(guest_groq)
    try:
        assert guest_router.fallback is not None
    finally:
        await guest_router.aclose()

    # Neither configured -> unavailable
    empty_settings = _settings(
        groq_api_key=SecretStr(""),
        tavily_api_key=SecretStr(""),
        fallback_llm_provider="",
        fallback_llm_model="",
        fallback_llm_api_key=SecretStr(""),
        fallback_llm_base_url="",
    )
    empty_resolver = ProviderCredentialResolver(db_session, empty_settings)
    unavail = await empty_resolver.resolve_provider("tavily", user_id=user.id)
    assert unavail.credential_source == "unavailable"
    assert unavail.api_key is None


async def test_cached_web_provider_isolates_cache_entries_by_credential_scope() -> None:
    calls: list[str] = []

    class _FakeWeb:
        name = "tavily"

        def __init__(self, tag: str) -> None:
            self.tag = tag

        async def search(
            self, *, query: str, max_results: int | None = None, search_depth: str | None = None
        ) -> WebSearchResponse:
            calls.append(self.tag)
            return WebSearchResponse(
                query=query,
                provider=self.tag,
                results=[],
                retrieved_at=datetime.now(UTC),
            )

        async def health_check(self) -> bool:
            return True

        def validate_configuration(self) -> list[str]:
            return []

        async def aclose(self) -> None:
            return None

    cache = SearchCache(ttl_seconds=60, max_entries=16)
    p_user_a = CachedWebResearchProvider(_FakeWeb("userA"), cache, cache_scope="user:aaaa")
    p_user_b = CachedWebResearchProvider(_FakeWeb("userB"), cache, cache_scope="user:bbbb")

    res_a = await p_user_a.search(query="kyoto hotels", max_results=5, search_depth="basic")
    res_b = await p_user_b.search(query="kyoto hotels", max_results=5, search_depth="basic")
    assert res_a.provider == "userA"
    assert res_b.provider == "userB"
    assert calls == ["userA", "userB"]


def test_build_llm_router_with_no_admin_fallback_prevents_silent_admin_fallback() -> None:
    settings = _settings()
    router = build_llm_router(
        settings,
        LLMCredentials(
            groq_api_key="gsk_user_key_only",
            fallback_api_key=None,
            allow_admin_fallback=False,
        ),
    )
    assert router.fallback is None
    assert len(router.providers) == 1


async def test_provider_validator_classifies_groq_and_tavily_outcomes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings()
    validator = ProviderValidator()

    class _MockGroqClient:
        def __init__(self, *, outcome: str) -> None:
            self.outcome = outcome
            self.models = self

        async def list(self) -> object:
            req = httpx.Request("GET", "https://api.groq.com/openai/v1/models")
            if self.outcome == "auth":
                raise AuthenticationError(
                    "Invalid API key",
                    response=httpx.Response(401, request=req),
                    body=None,
                )
            if self.outcome == "quota":
                raise RateLimitError(
                    "Daily tokens per day quota exceeded",
                    response=httpx.Response(429, request=req),
                    body=None,
                )
            if self.outcome == "timeout":
                raise APITimeoutError(request=req)
            return {"data": []}

        async def close(self) -> None:
            return None

    monkeypatch.setattr(
        "planmytravel.services.provider_validation.AsyncGroq",
        lambda **kwargs: _MockGroqClient(outcome="ok"),
    )
    ok_res = await validator.validate("groq", "gsk_valid_key_1234", settings)
    assert ok_res.valid is True
    assert ok_res.status == "valid"

    monkeypatch.setattr(
        "planmytravel.services.provider_validation.AsyncGroq",
        lambda **kwargs: _MockGroqClient(outcome="auth"),
    )
    auth_res = await validator.validate("groq", "gsk_bad_key_1234", settings)
    assert auth_res.valid is False
    assert auth_res.status == "invalid"

    monkeypatch.setattr(
        "planmytravel.services.provider_validation.AsyncGroq",
        lambda **kwargs: _MockGroqClient(outcome="quota"),
    )
    quota_res = await validator.validate("groq", "gsk_quota_key_1234", settings)
    assert quota_res.valid is False
    assert quota_res.status == "quota_exceeded"

    monkeypatch.setattr(
        "planmytravel.services.provider_validation.AsyncGroq",
        lambda **kwargs: _MockGroqClient(outcome="timeout"),
    )
    timeout_res = await validator.validate("groq", "gsk_timeout_key_1234", settings)
    assert timeout_res.valid is False
    assert timeout_res.status == "unavailable"

    # Tavily auth & success checks
    class _FakeTavilyHttpClient:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

        async def __aenter__(self) -> _FakeTavilyHttpClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, **kwargs: object) -> httpx.Response:
            req = httpx.Request("POST", url)
            if self.status_code == 200:
                return httpx.Response(200, request=req, json={"results": []})
            return httpx.Response(self.status_code, request=req, json={"detail": "Unauthorized"})

    monkeypatch.setattr(
        "planmytravel.services.provider_validation.httpx.AsyncClient",
        lambda **kwargs: _FakeTavilyHttpClient(200),
    )
    t_ok = await validator.validate("tavily", "tvly-valid-123456", settings)
    assert t_ok.valid is True

    monkeypatch.setattr(
        "planmytravel.services.provider_validation.httpx.AsyncClient",
        lambda **kwargs: _FakeTavilyHttpClient(401),
    )
    t_auth = await validator.validate("tavily", "tvly-bad-123456", settings)
    assert t_auth.valid is False
    assert t_auth.status == "invalid"


def test_llm_failure_category_helper_preserved() -> None:
    err = LLMProviderFailure(
        "bad auth", provider="groq", model="openai/gpt-oss-120b", category=LLMErrorCategory.AUTH
    )
    assert err.category is LLMErrorCategory.AUTH
