"""Creates LLM providers from configuration.

Credentials are resolved through ``LLMCredentials`` rather than read directly
inside providers. This keeps the door open for per-user BYOK later: the same
factory can be called with user-managed keys without changing provider code.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import SecretStr

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.openai_compat import OpenAICompatibleProvider
from planmytravel.ai.llm.router import LLMRouter
from planmytravel.ai.providers.groq import GroqProvider
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIProviderNotConfiguredError, ConfigurationError


@dataclass(frozen=True)
class LLMCredentials:
    """Provider credentials. ``None`` means use platform-managed settings."""

    groq_api_key: str | None = None
    fallback_api_key: str | None = None
    allow_admin_fallback: bool = True


def resolve_credentials(
    settings: Settings, credentials: LLMCredentials | None = None
) -> LLMCredentials:
    if credentials is not None and not credentials.allow_admin_fallback:
        return LLMCredentials(
            groq_api_key=credentials.groq_api_key,
            fallback_api_key=None,
            allow_admin_fallback=False,
        )
    return LLMCredentials(
        groq_api_key=(
            credentials.groq_api_key
            if credentials and credentials.groq_api_key
            else settings.groq_api_key.get_secret_value()
        ),
        fallback_api_key=(
            credentials.fallback_api_key
            if credentials and credentials.fallback_api_key
            else settings.fallback_llm_api_key.get_secret_value()
        ),
        allow_admin_fallback=True,
    )


def build_llm_router(settings: Settings, credentials: LLMCredentials | None = None) -> LLMRouter:
    resolved = resolve_credentials(settings, credentials)
    fallback_ready = bool(
        resolved.allow_admin_fallback
        and settings.fallback_llm_configured
        and settings.fallback_llm_is_complete()
        and resolved.fallback_api_key
    )

    if not resolved.groq_api_key and not fallback_ready:
        raise AIProviderNotConfiguredError()

    if resolved.allow_admin_fallback and unresolved_fallback(settings, resolved):
        raise ConfigurationError("The fallback AI provider configuration is incomplete")

    primary: LLMProvider
    if resolved.groq_api_key:
        primary_settings = settings
        if resolved.groq_api_key != settings.groq_api_key.get_secret_value():
            primary_settings = settings.model_copy(
                update={"groq_api_key": SecretStr(resolved.groq_api_key)}
            )
        primary = GroqProvider(primary_settings)
    else:
        # A complete fallback configuration can operate on its own when no
        # primary key is present. This keeps BYOK deployments flexible.
        primary = OpenAICompatibleProvider(
            settings,
            provider_name=settings.fallback_llm_provider,
            base_url=settings.fallback_llm_base_url or "https://api.openai.com/v1",
            api_key=resolved.fallback_api_key,
            model=settings.fallback_llm_model,
        )
        return LLMRouter(settings, primary=primary)

    fallback = None
    if fallback_ready:
        fallback = OpenAICompatibleProvider(
            settings,
            provider_name=settings.fallback_llm_provider,
            base_url=settings.fallback_llm_base_url or "https://api.openai.com/v1",
            api_key=resolved.fallback_api_key,
            model=settings.fallback_llm_model,
        )

    return LLMRouter(settings, primary=primary, fallback=fallback)


def unresolved_fallback(settings: Settings, resolved: LLMCredentials) -> bool:
    """Return True when fallback settings are present but unusable."""
    if not settings.fallback_llm_configured:
        return False
    return bool(not settings.fallback_llm_is_complete() or not resolved.fallback_api_key)


__all__ = ["LLMCredentials", "build_llm_router", "resolve_credentials"]
