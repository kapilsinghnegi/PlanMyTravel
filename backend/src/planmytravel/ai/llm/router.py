"""Primary/fallback LLM routing with per-provider cooldowns."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.errors import (
    LLMErrorCategory,
    LLMProviderFailure,
    is_daily_quota,
    is_rate_limit,
)
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.core.config import Settings

logger = logging.getLogger(__name__)

_DAILY_QUOTA_CATEGORIES = frozenset(
    {LLMErrorCategory.RATE_LIMIT_TPD, LLMErrorCategory.RATE_LIMIT_RPD}
)


class LLMRouter:
    """Tries the primary provider first and an independent fallback second."""

    name = "router"

    def __init__(
        self,
        settings: Settings,
        primary: LLMProvider,
        fallback: LLMProvider | None = None,
    ) -> None:
        self.settings = settings
        self.primary = primary
        self.fallback = fallback
        self.model = primary.model
        self._cooldown_until: dict[str, float] = {}
        self.last_failure: LLMProviderFailure | None = None

    @property
    def providers(self) -> list[LLMProvider]:
        return [provider for provider in (self.primary, self.fallback) if provider is not None]

    def _is_cooling(self, provider: LLMProvider) -> bool:
        until = self._cooldown_until.get(provider.name)
        return until is not None and until > time.monotonic()

    def _start_cooldown(self, provider: LLMProvider, *, seconds: float | None = None) -> None:
        duration = seconds or self.settings.research_provider_cooldown_seconds
        if duration <= 0:
            return
        self._cooldown_until[provider.name] = time.monotonic() + duration
        logger.warning("Cooling down LLM provider %s for %.0fs", provider.name, duration)

    async def complete_json(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
        max_completion_tokens: int | None = None,
        reasoning_effort: str | None = None,
        operation: str = "synthesis",
    ) -> LLMCompletion:
        failures: list[LLMProviderFailure] = []
        self.last_failure = None

        for provider in self.providers:
            if self._is_cooling(provider):
                logger.info("Skipping LLM provider %s during cooldown", provider.name)
                continue
            try:
                return await provider.complete_json(
                    system_prompt=system_prompt,
                    messages=messages,
                    schema=schema,
                    schema_name=schema_name,
                    max_completion_tokens=max_completion_tokens,
                    reasoning_effort=reasoning_effort,
                    operation=operation,
                )
            except LLMProviderFailure as exc:
                failures.append(exc)
                logger.warning("LLM provider %s failed: %s", provider.name, exc.category.value)
                if exc.daily_quota or exc.category is LLMErrorCategory.AUTH:
                    self._start_cooldown(
                        provider,
                        seconds=(
                            max(
                                self.settings.research_provider_cooldown_seconds,
                                exc.retry_after or 0.0,
                            )
                            if exc.daily_quota
                            else None
                        ),
                    )
                # A provider-specific rejection or quota prevents progress here,
                # so try the independent fallback when one is configured.
                continue

        if not failures:
            if not self.providers:
                raise LLMProviderFailure(
                    "No AI provider is configured",
                    provider="none",
                    model="none",
                    category=LLMErrorCategory.CONFIGURATION,
                )
            last = self._best_failure([])
            self.last_failure = last
            raise last

        best = self._best_failure(failures)
        self.last_failure = best
        raise best

    async def stream_text(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        max_completion_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        failures: list[LLMProviderFailure] = []
        self.last_failure = None

        for provider in self.providers:
            if self._is_cooling(provider):
                logger.info("Skipping LLM provider %s during cooldown", provider.name)
                continue
            started = False
            try:
                stream_fn = getattr(provider, "stream_text", None)
                if not callable(stream_fn):
                    continue
                async for chunk in stream_fn(
                    system_prompt=system_prompt,
                    messages=messages,
                    max_completion_tokens=max_completion_tokens,
                    temperature=temperature,
                ):
                    started = True
                    yield chunk
                return
            except LLMProviderFailure as exc:
                failures.append(exc)
                logger.warning(
                    "LLM provider %s streaming failed: %s", provider.name, exc.category.value
                )
                if exc.daily_quota or exc.category is LLMErrorCategory.AUTH:
                    self._start_cooldown(
                        provider,
                        seconds=(
                            max(
                                self.settings.research_provider_cooldown_seconds,
                                exc.retry_after or 0.0,
                            )
                            if exc.daily_quota
                            else None
                        ),
                    )
                if started:
                    raise
                continue
            except Exception as exc:
                if started:
                    raise
                failures.append(
                    LLMProviderFailure(
                        str(exc),
                        provider=provider.name,
                        model=provider.model,
                        category=LLMErrorCategory.UNKNOWN,
                    )
                )
                continue

        if not failures:
            if not self.providers:
                raise LLMProviderFailure(
                    "No AI provider is configured",
                    provider="none",
                    model="none",
                    category=LLMErrorCategory.CONFIGURATION,
                )
            best = self._best_failure([])
            self.last_failure = best
            raise best

        best = self._best_failure(failures)
        self.last_failure = best
        raise best

    @staticmethod
    def _best_failure(failures: list[LLMProviderFailure]) -> LLMProviderFailure:
        if not failures:
            return LLMProviderFailure(
                "All AI providers are cooling down",
                provider="none",
                model="none",
                category=LLMErrorCategory.RATE_LIMIT_GENERIC,
                retry_after=None,
            )
        daily = [failure for failure in failures if is_daily_quota(failure.category)]
        if daily:
            return max(daily, key=lambda failure: failure.retry_after or 0.0)
        throttled = [failure for failure in failures if is_rate_limit(failure.category)]
        if throttled:
            candidate = max(throttled, key=lambda failure: failure.retry_after or 0.0)
            # Preserve the fallback's independent quota signal when it is known.
            return candidate
        return failures[-1]

    async def health_check(self) -> bool:
        for provider in self.providers:
            if await provider.health_check():
                return True
        return False

    def validate_configuration(self) -> list[str]:
        issues: list[str] = []
        for provider in self.providers:
            checker = getattr(provider, "validate_configuration", None)
            if callable(checker):
                issues.extend(checker())
        if self.fallback is None:
            logger.info("No fallback LLM provider configured")
        return issues

    def provider_summary(self) -> dict[str, str]:
        summary = {self.primary.name: self.primary.model}
        if self.fallback is not None:
            summary[self.fallback.name] = self.fallback.model
        return summary

    async def aclose(self) -> None:
        for provider in self.providers:
            await provider.aclose()


__all__ = ["_DAILY_QUOTA_CATEGORIES", "LLMProvider", "LLMRouter"]
