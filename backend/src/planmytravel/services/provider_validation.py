"""Lightweight official API-key validation for Groq and Tavily BYOK credentials."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncGroq,
    AuthenticationError,
    PermissionDeniedError,
    RateLimitError,
)

from planmytravel.ai.llm.errors import is_daily_quota
from planmytravel.ai.research.web.tavily import TavilyProvider
from planmytravel.ai.research.web.types import WebErrorCategory, WebResearchFailure
from planmytravel.core.config import Settings
from planmytravel.schemas.provider_settings import ProviderName, ProviderValidationResponse
from planmytravel.services.provider_resolver import normalize_provider_name

_VALIDATION_TIMEOUT_CAP_SECONDS = 12.0


class ProviderValidator:
    """Validate user-supplied Groq and Tavily API keys using lightweight provider checks."""

    async def validate(
        self,
        provider: str,
        api_key: str,
        settings: Settings,
    ) -> ProviderValidationResponse:
        normalized = normalize_provider_name(provider)
        cleaned = api_key.strip()
        if not cleaned:
            return ProviderValidationResponse(
                provider=normalized,
                valid=False,
                status="invalid",
                message="API key cannot be empty.",
                error_code="empty_api_key",
                validated_at=datetime.now(UTC),
            )

        if normalized == "groq":
            return await self._validate_groq(cleaned, settings)
        return await self._validate_tavily(cleaned, settings)

    async def _validate_groq(
        self,
        api_key: str,
        settings: Settings,
    ) -> ProviderValidationResponse:
        timeout = min(float(settings.llm_timeout), _VALIDATION_TIMEOUT_CAP_SECONDS)
        client = AsyncGroq(api_key=api_key, timeout=timeout, max_retries=0)
        now = datetime.now(UTC)
        try:
            await client.models.list()
        except (AuthenticationError, PermissionDeniedError):
            return ProviderValidationResponse(
                provider="groq",
                valid=False,
                status="invalid",
                message=(
                    "Groq rejected this API key. Check that the key is active "
                    "and copied correctly."
                ),
                error_code="invalid_api_key",
                validated_at=now,
            )
        except RateLimitError as exc:
            detail = str(exc).lower()
            if (
                is_daily_quota(detail)
                or "billing" in detail
                or "credit" in detail
                or "quota" in detail
            ):
                return ProviderValidationResponse(
                    provider="groq",
                    valid=False,
                    status="quota_exceeded",
                    message="This Groq API key has reached its quota or billing limit.",
                    error_code="quota_exceeded",
                    validated_at=now,
                )
            return ProviderValidationResponse(
                provider="groq",
                valid=False,
                status="rate_limited",
                message=(
                    "Groq is temporarily rate-limiting requests for this key. "
                    "Try again shortly."
                ),
                error_code="rate_limited",
                validated_at=now,
            )
        except (APITimeoutError, APIConnectionError):
            return ProviderValidationResponse(
                provider="groq",
                valid=False,
                status="unavailable",
                message=(
                    "Could not reach Groq to verify the key right now. "
                    "Please try again shortly."
                ),
                error_code="provider_unavailable",
                validated_at=now,
            )
        except APIStatusError as exc:
            if exc.status_code in {401, 403}:
                return ProviderValidationResponse(
                    provider="groq",
                    valid=False,
                    status="invalid",
                    message="Groq rejected this API key.",
                    error_code="invalid_api_key",
                    validated_at=now,
                )
            if exc.status_code == 402:
                return ProviderValidationResponse(
                    provider="groq",
                    valid=False,
                    status="quota_exceeded",
                    message="This Groq account has insufficient credits or quota.",
                    error_code="quota_exceeded",
                    validated_at=now,
                )
            return ProviderValidationResponse(
                provider="groq",
                valid=False,
                status="unavailable",
                message="Groq returned a temporary verification error. Please try again shortly.",
                error_code="provider_unavailable",
                validated_at=now,
            )
        finally:
            await client.close()

        return ProviderValidationResponse(
            provider="groq",
            valid=True,
            status="valid",
            message="Groq API key verified.",
            error_code=None,
            validated_at=now,
        )

    async def _validate_tavily(
        self,
        api_key: str,
        settings: Settings,
    ) -> ProviderValidationResponse:
        timeout = min(float(settings.tavily_timeout), _VALIDATION_TIMEOUT_CAP_SECONDS)
        val_settings = settings.model_copy(
            update={"tavily_timeout": timeout, "tavily_max_retries": 0}
        )
        now = datetime.now(UTC)
        async with httpx.AsyncClient(timeout=timeout) as client:
            provider = TavilyProvider(val_settings, client=client, api_key=api_key)
            try:
                await provider.search(
                    query="travel planning test",
                    max_results=1,
                    search_depth="basic",
                )
            except WebResearchFailure as exc:
                if exc.category is WebErrorCategory.AUTH:
                    return ProviderValidationResponse(
                        provider="tavily",
                        valid=False,
                        status="invalid",
                        message=(
                            "Tavily rejected this API key. Check that the key is active "
                            "and copied correctly."
                        ),
                        error_code="invalid_api_key",
                        validated_at=now,
                    )
                if exc.category is WebErrorCategory.QUOTA:
                    return ProviderValidationResponse(
                        provider="tavily",
                        valid=False,
                        status="quota_exceeded",
                        message="This Tavily API key has exceeded its credit or quota limit.",
                        error_code="quota_exceeded",
                        validated_at=now,
                    )
                if exc.category is WebErrorCategory.RATE_LIMIT:
                    return ProviderValidationResponse(
                        provider="tavily",
                        valid=False,
                        status="rate_limited",
                        message=(
                            "Tavily is temporarily rate-limiting requests for this key. "
                            "Try again shortly."
                        ),
                        error_code="rate_limited",
                        validated_at=now,
                    )
                return ProviderValidationResponse(
                    provider="tavily",
                    valid=False,
                    status="unavailable",
                    message=(
                        "Could not reach Tavily to verify the key right now. "
                        "Please try again shortly."
                    ),
                    error_code="provider_unavailable",
                    validated_at=now,
                )

        return ProviderValidationResponse(
            provider="tavily",
            valid=True,
            status="valid",
            message="Tavily API key verified.",
            error_code=None,
            validated_at=now,
        )


__all__ = ["ProviderName", "ProviderValidator"]
