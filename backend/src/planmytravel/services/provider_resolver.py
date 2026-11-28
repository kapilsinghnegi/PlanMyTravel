"""Centralized per-user & platform credential resolution for AI and search providers."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.factory import LLMCredentials, build_llm_router
from planmytravel.ai.llm.router import LLMRouter
from planmytravel.ai.research.web.cache import SearchCache
from planmytravel.ai.research.web.cached import CachedWebResearchProvider
from planmytravel.ai.research.web.factory import build_web_research_provider
from planmytravel.ai.research.web.provider import WebResearchProvider
from planmytravel.ai.research.web.types import WebErrorCategory, WebResearchFailure
from planmytravel.core.config import Settings
from planmytravel.core.encryption import CredentialEncryptionError, decrypt_provider_secret
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    ForbiddenError,
    ResearchUnavailableError,
)
from planmytravel.core.logging import redact_sensitive_text
from planmytravel.models.provider_credential import (
    SUPPORTED_BYOK_PROVIDERS,
    BYOKProvider,
    ProviderCredentialStatus,
)
from planmytravel.repositories.provider_credentials import UserProviderCredentialRepository

CredentialSource = Literal["user", "admin", "unavailable"]
ProviderKeyName = Literal["groq", "tavily"]


def normalize_provider_name(provider: str) -> ProviderKeyName:
    normalized = provider.strip().lower()
    if normalized not in SUPPORTED_BYOK_PROVIDERS:
        supported = ", ".join(SUPPORTED_BYOK_PROVIDERS)
        raise ValueError(f"Unsupported provider '{provider}'. Supported: {supported}.")
    return normalized  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class ResolvedProviderConfig:
    """Resolved runtime configuration for a single provider (Groq or Tavily)."""

    provider: ProviderKeyName
    credential_source: CredentialSource
    api_key: str | None = None
    credential_id: uuid.UUID | None = None
    credential_status: str | None = None
    model: str | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def is_user_managed(self) -> bool:
        return self.credential_source == "user"

    @property
    def is_available(self) -> bool:
        return self.credential_source != "unavailable"

    @property
    def cache_scope(self) -> str:
        if self.credential_source == "user" and self.api_key:
            digest = hashlib.sha256(self.api_key.encode("utf-8")).hexdigest()[:16]
            return f"user:{digest}"
        if self.credential_source == "admin":
            return "admin"
        return "unavailable"


class ProviderCredentialResolver:
    """Single trusted source of truth for Groq & Tavily credential selection.

    Selection policy (evaluated independently for each provider):
    1. Registered user's stored BYOK credential -> always wins (no silent fallback to admin).
    2. Otherwise (no user key, or guest session) -> admin-managed environment credential.
    3. Otherwise -> unavailable.
    """

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repo = UserProviderCredentialRepository(session)

    def admin_available(self, provider: ProviderKeyName) -> bool:
        if provider == BYOKProvider.GROQ.value:
            has_groq = bool(self.settings.groq_api_key.get_secret_value().strip())
            has_fallback = bool(
                self.settings.fallback_llm_configured
                and self.settings.fallback_llm_is_complete()
                and self.settings.fallback_llm_api_key.get_secret_value().strip()
            )
            return has_groq or has_fallback
        return bool(self.settings.tavily_api_key.get_secret_value().strip())

    async def resolve_provider(
        self,
        provider: str,
        *,
        user_id: uuid.UUID | None,
    ) -> ResolvedProviderConfig:
        normalized = normalize_provider_name(provider)

        if user_id is not None:
            record = await self.repo.get_for_user_provider(user_id, normalized)
            if record is not None:
                try:
                    decrypted = decrypt_provider_secret(
                        record.encrypted_api_key,
                        user_id=user_id,
                        provider=normalized,
                        settings=self.settings,
                    )
                except CredentialEncryptionError as exc:
                    raise CredentialEncryptionError(
                        "Your saved API key could not be decrypted. "
                        "Please re-save it in AI Provider Settings."
                    ) from exc

                return ResolvedProviderConfig(
                    provider=normalized,
                    credential_source="user",
                    api_key=decrypted,
                    credential_id=record.id,
                    credential_status=record.status,
                    model=self.settings.groq_model if normalized == "groq" else None,
                    diagnostics={
                        "key_prefix": record.key_prefix,
                        "key_last4": record.key_last4,
                        "status": record.status,
                    },
                )

        if normalized == BYOKProvider.GROQ.value:
            if self.admin_available("groq"):
                admin_key = self.settings.groq_api_key.get_secret_value().strip() or None
                return ResolvedProviderConfig(
                    provider="groq",
                    credential_source="admin",
                    api_key=admin_key,
                    model=self.settings.groq_model,
                    diagnostics={"fallback_ready": self.settings.fallback_llm_configured},
                )
            return ResolvedProviderConfig(
                provider="groq",
                credential_source="unavailable",
                model=self.settings.groq_model,
                diagnostics={"reason": "no_credentials"},
            )

        admin_tavily = self.settings.tavily_api_key.get_secret_value().strip()
        if admin_tavily:
            return ResolvedProviderConfig(
                provider="tavily",
                credential_source="admin",
                api_key=admin_tavily,
                diagnostics={"search_depth": self.settings.tavily_search_depth},
            )
        return ResolvedProviderConfig(
            provider="tavily",
            credential_source="unavailable",
            diagnostics={"reason": "no_credentials"},
        )

    async def resolve_for_trip_owner(
        self,
        provider: str,
        *,
        trip_owner_user_id: uuid.UUID | None,
        job_owner_user_id: uuid.UUID | None = None,
    ) -> ResolvedProviderConfig:
        """Resolve credentials for a background worker after verifying trip ownership."""
        if job_owner_user_id is not None and trip_owner_user_id != job_owner_user_id:
            raise ForbiddenError("Background job owner does not match trip owner.")

        # Guest trips and legacy/unowned jobs (where job_owner_user_id is None)
        # strictly use administrator-managed credentials only.
        effective_user_id = (
            trip_owner_user_id
            if (trip_owner_user_id is not None and job_owner_user_id == trip_owner_user_id)
            else None
        )
        return await self.resolve_provider(provider, user_id=effective_user_id)

    def build_llm_router(self, resolved: ResolvedProviderConfig) -> LLMRouter:
        if resolved.provider != BYOKProvider.GROQ.value:
            raise ValueError("build_llm_router requires a 'groq' resolved configuration")
        if resolved.credential_source == "unavailable":
            raise AIProviderNotConfiguredError()
        if resolved.credential_source == "user":
            if not resolved.api_key:
                raise AIProviderNotConfiguredError()
            # Strict rule: never fall back to admin credentials/fallback LLM on user BYOK keys.
            return build_llm_router(
                self.settings,
                LLMCredentials(
                    groq_api_key=resolved.api_key,
                    fallback_api_key=None,
                    allow_admin_fallback=False,
                ),
            )
        return build_llm_router(self.settings)

    def build_web_provider(
        self,
        resolved: ResolvedProviderConfig,
        *,
        cache: SearchCache | None = None,
    ) -> WebResearchProvider:
        if resolved.provider != BYOKProvider.TAVILY.value:
            raise ValueError("build_web_provider requires a 'tavily' resolved configuration")
        if resolved.credential_source == "unavailable" or not resolved.api_key:
            raise ResearchUnavailableError(
                "Web research is not configured yet. Add a Tavily API key in "
                "AI Provider Settings to enable destination search."
            )
        base = build_web_research_provider(self.settings, api_key=resolved.api_key)
        if cache is not None:
            return CachedWebResearchProvider(base, cache, cache_scope=resolved.cache_scope)
        return base

    async def mark_user_credential_failure(
        self,
        *,
        user_id: uuid.UUID,
        provider: ProviderKeyName,
        error: BaseException,
    ) -> None:
        """Update non-secret status metadata when a user's BYOK credential fails at runtime."""
        status_value: str | None = None
        error_code: str | None = None
        message: str | None = None

        if isinstance(error, LLMProviderFailure):
            if error.category is LLMErrorCategory.AUTH:
                status_value = ProviderCredentialStatus.INVALID.value
                error_code = "invalid_api_key"
                message = "The configured Groq API key was rejected by Groq."
            elif error.daily_quota:
                status_value = ProviderCredentialStatus.QUOTA_EXCEEDED.value
                error_code = "quota_exceeded"
                message = "The configured Groq API key exceeded its usage quota."
            elif error.is_rate_limit:
                status_value = ProviderCredentialStatus.RATE_LIMITED.value
                error_code = "rate_limited"
                message = "The configured Groq API key is temporarily rate-limited."
        elif isinstance(error, WebResearchFailure):
            if error.category is WebErrorCategory.AUTH:
                status_value = ProviderCredentialStatus.INVALID.value
                error_code = "invalid_api_key"
                message = "The configured Tavily API key was rejected by Tavily."
            elif error.category is WebErrorCategory.QUOTA:
                status_value = ProviderCredentialStatus.QUOTA_EXCEEDED.value
                error_code = "quota_exceeded"
                message = "The configured Tavily API key exceeded its quota or credit limit."
            elif error.category is WebErrorCategory.RATE_LIMIT:
                status_value = ProviderCredentialStatus.RATE_LIMITED.value
                error_code = "rate_limited"
                message = "The configured Tavily API key is temporarily rate-limited."

        if status_value is None:
            return

        await self.repo.update_status(
            user_id=user_id,
            provider=provider,
            status=status_value,
            last_validated_at=datetime.now(UTC),
            last_error_code=error_code,
            last_error_message=redact_sensitive_text(message or ""),
        )


__all__ = [
    "CredentialSource",
    "ProviderCredentialResolver",
    "ProviderKeyName",
    "ResolvedProviderConfig",
    "normalize_provider_name",
]
