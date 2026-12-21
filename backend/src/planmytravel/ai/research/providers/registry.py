"""Lightweight registry and category dispatch for TravelDataProvider adapters."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderRequest,
    ProviderResult,
    TravelDataProvider,
    enforce_result_reliability,
)
from planmytravel.ai.research.providers.reliability import TRUSTED_VERIFIED_PROVIDERS

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True, slots=True)
class ProviderFetchOutcome:
    """Distinguishes a valid/empty ProviderResult from a ProviderFailure."""

    provider_id: str
    result: ProviderResult | None = None
    failure: ProviderFailure | None = None

    @property
    def ok(self) -> bool:
        return self.result is not None and self.failure is None


@dataclass
class TravelProviderRegistry:
    """In-process registry mapping travel categories to configured providers.

    Supports:
    - D5: Explicit duplicate-registration rejection by default (``replace=True``
      records retired instances for cleanup or use ``await replace_provider(...)``).
    - D6: Per-provider timeouts (20s default with explicit provider overrides).
    - D7: Central reliability gate enforced on every fetched result.
    """

    default_timeout_seconds: float = DEFAULT_PROVIDER_TIMEOUT_SECONDS
    provider_timeouts: dict[str, float] = field(default_factory=dict)
    trusted_verified_providers: frozenset[str] = TRUSTED_VERIFIED_PROVIDERS
    max_evidence_age_days: int | None = None
    _providers: dict[str, TravelDataProvider] = field(default_factory=dict)
    _retired_providers: list[TravelDataProvider] = field(default_factory=list)

    def register(
        self,
        provider: TravelDataProvider,
        *,
        replace: bool = False,
        timeout_seconds: float | None = None,
    ) -> TravelDataProvider | None:
        """Register a provider, failing on duplicates unless ``replace=True``.

        Returns the displaced provider (if any) and retains it in
        ``_retired_providers`` until ``aclose()`` or ``aclose_retired()`` runs so
        underlying HTTP clients are never silently leaked.
        """
        existing = self._providers.get(provider.provider_id)
        if existing is not None:
            if not replace:
                raise ValueError(
                    f"Provider '{provider.provider_id}' is already registered; "
                    "pass replace=True to explicitly replace it."
                )
            if existing is not provider:
                self._retired_providers.append(existing)
        self._providers[provider.provider_id] = provider
        if timeout_seconds is not None:
            if timeout_seconds <= 0:
                raise ValueError("timeout_seconds must be positive")
            self.provider_timeouts[provider.provider_id] = timeout_seconds
        return existing

    async def replace_provider(
        self,
        provider: TravelDataProvider,
        *,
        timeout_seconds: float | None = None,
    ) -> None:
        """Explicitly replace a registered provider and close the retired instance."""
        displaced = self.register(provider, replace=True, timeout_seconds=timeout_seconds)
        if displaced is not None and displaced is not provider:
            if displaced in self._retired_providers:
                self._retired_providers.remove(displaced)
            try:
                await displaced.aclose()
            except Exception as exc:
                logger.warning(
                    "Failed closing replaced provider %s cleanly: %s",
                    displaced.provider_id,
                    exc,
                )

    def set_timeout(self, provider_id: str, timeout_seconds: float) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.provider_timeouts[provider_id] = timeout_seconds

    def timeout_for(
        self,
        provider_id: str,
        *,
        override: float | None = None,
    ) -> float:
        if override is not None:
            if override <= 0:
                raise ValueError("override timeout must be positive")
            return override
        return self.provider_timeouts.get(provider_id, self.default_timeout_seconds)

    def get(self, provider_id: str) -> TravelDataProvider | None:
        return self._providers.get(provider_id)

    def providers(self) -> list[TravelDataProvider]:
        return list(self._providers.values())

    def providers_for(
        self,
        category: ProviderCategory,
        *,
        configured_only: bool = False,
    ) -> list[TravelDataProvider]:
        matches = [
            provider
            for provider in self._providers.values()
            if category in provider.supported_categories
        ]
        if configured_only:
            return [provider for provider in matches if provider.is_configured()]
        return matches

    async def fetch(
        self,
        provider_id: str,
        request: ProviderRequest,
        *,
        timeout_seconds: float | None = None,
    ) -> ProviderFetchOutcome:
        """Execute a single provider fetch with timeout isolation and reliability gating."""
        provider = self._providers.get(provider_id)
        if provider is None:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' is not registered",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.NOT_CONFIGURED,
                ),
            )
        if request.category not in provider.supported_categories:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' does not support '{request.category.value}'",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.UNSUPPORTED_CATEGORY,
                ),
            )
        try:
            configured = provider.is_configured()
            issues = [] if configured else provider.validate_configuration()
        except Exception as exc:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' configuration check failed: {type(exc).__name__}",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.UNKNOWN,
                ),
            )
        if not configured:
            detail = "; ".join(issues) if issues else f"Provider '{provider_id}' is not configured"
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    detail,
                    provider_id=provider_id,
                    category=ProviderErrorCategory.NOT_CONFIGURED,
                ),
            )

        effective_timeout = self.timeout_for(provider_id, override=timeout_seconds)
        try:
            raw_result = await asyncio.wait_for(
                provider.fetch(request),
                timeout=effective_timeout,
            )
        except ProviderFailure as exc:
            return ProviderFetchOutcome(provider_id=provider_id, failure=exc)
        except ValidationError as exc:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' produced invalid response data: {exc}",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.INVALID_RESPONSE,
                ),
            )
        except TimeoutError:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' timed out after {effective_timeout:.1f}s",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.TIMEOUT,
                ),
            )
        except Exception as exc:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Unexpected provider error: {type(exc).__name__}",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.UNKNOWN,
                ),
            )

        if not isinstance(raw_result, ProviderResult):
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' returned {type(raw_result).__name__} "
                    "instead of ProviderResult",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.INVALID_RESPONSE,
                ),
            )
        if raw_result.provider_id != provider_id:
            return ProviderFetchOutcome(
                provider_id=provider_id,
                failure=ProviderFailure(
                    f"Provider '{provider_id}' returned mismatched provider_id "
                    f"'{raw_result.provider_id}'",
                    provider_id=provider_id,
                    category=ProviderErrorCategory.INVALID_RESPONSE,
                ),
            )

        enforced = enforce_result_reliability(
            raw_result,
            max_age_days=self.max_evidence_age_days,
            trusted_verified_providers=self.trusted_verified_providers,
        )
        return ProviderFetchOutcome(provider_id=provider_id, result=enforced)

    async def aclose_retired(self) -> None:
        retired = list(self._retired_providers)
        self._retired_providers.clear()
        for provider in retired:
            try:
                await provider.aclose()
            except Exception as exc:
                logger.warning(
                    "Failed closing retired provider %s cleanly: %s",
                    provider.provider_id,
                    exc,
                )

    async def aclose(self) -> None:
        await self.aclose_retired()
        for provider in list(self._providers.values()):
            try:
                await provider.aclose()
            except Exception as exc:
                logger.warning(
                    "Failed closing provider %s cleanly: %s",
                    provider.provider_id,
                    exc,
                )


__all__ = [
    "DEFAULT_PROVIDER_TIMEOUT_SECONDS",
    "ProviderFetchOutcome",
    "TravelProviderRegistry",
]
