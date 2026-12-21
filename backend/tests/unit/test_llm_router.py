from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import SecretStr

from planmytravel.ai.llm.errors import (
    LLMCompletionTruncatedError,
    LLMErrorCategory,
    LLMProviderFailure,
    classify_rate_limit_message,
    parse_duration,
    retry_after_from_message,
)
from planmytravel.ai.llm.router import LLMRouter
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.core.config import Settings


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "llm_max_retries": 0,
        "research_provider_cooldown_seconds": 60,
    }
    values.update(overrides)
    return Settings(**values)


class FakeProvider:
    def __init__(self, name: str, outcomes: list[Any], model: str = "model") -> None:
        self.name = name
        self.model = model
        self.outcomes = list(outcomes)
        self.calls = 0

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return LLMCompletion(
            data=outcome,
            provider=self.name,
            model=self.model,
            usage=TokenUsage(input_tokens=10, output_tokens=20, total_tokens=30),
        )

    async def stream_text(self, **kwargs: Any) -> AsyncIterator[str]:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, list):
            for item in outcome:
                yield item
        else:
            yield str(outcome)

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


def failure(
    provider: str,
    category: LLMErrorCategory,
    *,
    retry_after: float | None = None,
) -> LLMProviderFailure:
    return LLMProviderFailure(
        "provider failure",
        provider=provider,
        model="model",
        category=category,
        retry_after=retry_after,
    )


async def test_router_uses_primary_when_it_succeeds() -> None:
    primary = FakeProvider("groq", [{"reply": "primary"}])
    fallback = FakeProvider("openai", [{"reply": "fallback"}])
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    completion = await router.complete_json(
        system_prompt="prompt",
        messages=[],
        schema={},
        schema_name="test",
    )

    assert completion.data == {"reply": "primary"}
    assert primary.calls == 1
    assert fallback.calls == 0


async def test_router_switches_to_fallback_on_daily_quota() -> None:
    primary = FakeProvider(
        "groq",
        [failure("groq", LLMErrorCategory.RATE_LIMIT_TPD, retry_after=3_600)],
    )
    fallback = FakeProvider("openai", [{"reply": "fallback"}])
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    completion = await router.complete_json(
        system_prompt="prompt",
        messages=[],
        schema={},
        schema_name="test",
    )

    assert completion.data == {"reply": "fallback"}
    assert completion.provider == "openai"


async def test_router_switches_to_fallback_on_temporary_throttle() -> None:
    primary = FakeProvider(
        "groq",
        [failure("groq", LLMErrorCategory.RATE_LIMIT_TPM, retry_after=30)],
    )
    fallback = FakeProvider("openai", [{"reply": "fallback"}])
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    completion = await router.complete_json(
        system_prompt="prompt",
        messages=[],
        schema={},
        schema_name="test",
    )

    assert completion.provider == "openai"


async def test_router_reports_daily_quota_when_both_providers_are_exhausted() -> None:
    primary = FakeProvider(
        "groq",
        [failure("groq", LLMErrorCategory.RATE_LIMIT_TPD, retry_after=3_600)],
    )
    fallback = FakeProvider(
        "openai",
        [failure("openai", LLMErrorCategory.RATE_LIMIT_RPD, retry_after=7_200)],
    )
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    with pytest.raises(LLMProviderFailure) as info:
        await router.complete_json(
            system_prompt="prompt",
            messages=[],
            schema={},
            schema_name="test",
        )

    assert info.value.daily_quota is True
    assert info.value.retry_after == 7_200


async def test_router_cools_down_provider_after_daily_quota() -> None:
    primary = FakeProvider(
        "groq",
        [
            failure("groq", LLMErrorCategory.RATE_LIMIT_TPD, retry_after=3_600),
            {"reply": "should not be used"},
        ],
    )
    fallback = FakeProvider(
        "openai",
        [
            {"reply": "fallback one"},
            failure("openai", LLMErrorCategory.SERVER),
        ],
    )
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    first = await router.complete_json(
        system_prompt="prompt", messages=[], schema={}, schema_name="test"
    )
    with pytest.raises(LLMProviderFailure):
        await router.complete_json(
            system_prompt="prompt", messages=[], schema={}, schema_name="test"
        )

    assert first.provider == "openai"
    assert primary.calls == 1


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("tokens per day (TPD) limit", LLMErrorCategory.RATE_LIMIT_TPD),
        ("tokens per minute (TPM) limit", LLMErrorCategory.RATE_LIMIT_TPM),
        ("requests per day (RPD) limit", LLMErrorCategory.RATE_LIMIT_RPD),
        ("requests per minute (RPM) limit", LLMErrorCategory.RATE_LIMIT_RPM),
        ("rate limited", LLMErrorCategory.RATE_LIMIT_GENERIC),
    ],
)
def test_classify_rate_limit_message(message: str, expected: LLMErrorCategory) -> None:
    assert classify_rate_limit_message(message) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("120", 120.0),
        ("6m0s", 360.0),
        ("2m59.56s", 179.56),
        ("1h", 3_600.0),
        (None, None),
        ("unknown", None),
    ],
)
def test_parse_duration(raw: str | None, expected: float | None) -> None:
    assert parse_duration(raw) == expected


def test_retry_after_from_message_reads_groq_quota_hint() -> None:
    message = (
        "Rate limit reached for model `openai/gpt-oss-120b` on tokens per day (TPD): "
        "Limit 200000, Used 197001, Requested 6909. Please try again in 28m9.12s."
    )
    assert retry_after_from_message(message) == pytest.approx(1_689.12)
    assert retry_after_from_message("no hint here") is None


@pytest.mark.parametrize(
    ("category", "expected_code", "expected_status"),
    [
        (LLMErrorCategory.RATE_LIMIT_TPD, "ai_quota_exhausted", 503),
        (LLMErrorCategory.RATE_LIMIT_RPD, "ai_quota_exhausted", 503),
        (LLMErrorCategory.RATE_LIMIT_RPM, "ai_rate_limited", 429),
        (LLMErrorCategory.RATE_LIMIT_TPM, "ai_rate_limited", 429),
        (LLMErrorCategory.AUTH, "ai_provider_not_configured", 503),
        (LLMErrorCategory.CONFIGURATION, "ai_provider_not_configured", 503),
        (LLMErrorCategory.TIMEOUT, "ai_provider_unavailable", 503),
        (LLMErrorCategory.SERVER, "ai_provider_unavailable", 503),
        (LLMErrorCategory.INVALID_RESPONSE, "ai_response_failed", 502),
    ],
)
def test_failure_public_mapping_is_safe(
    category: LLMErrorCategory, expected_code: str, expected_status: int
) -> None:
    failure = LLMProviderFailure(
        "raw provider secret detail",
        provider="groq",
        model="model",
        category=category,
    )

    assert failure.public_code == expected_code
    assert failure.public_status_code == expected_status
    assert "raw provider secret detail" not in failure.public_message


def test_configuration_failure_points_users_to_provider_settings() -> None:
    failure = LLMProviderFailure(
        "missing key",
        provider="none",
        model="none",
        category=LLMErrorCategory.CONFIGURATION,
    )

    assert "AI Provider Settings" in failure.public_message


async def test_router_stream_text_uses_primary_when_healthy() -> None:
    primary = FakeProvider("primary", [["Hello", " ", "world!"]])
    fallback = FakeProvider("fallback", [])
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    tokens: list[str] = []
    async for token in router.stream_text(system_prompt="s", messages=[]):
        tokens.append(token)

    assert "".join(tokens) == "Hello world!"
    assert primary.calls == 1
    assert fallback.calls == 0


async def test_router_stream_text_falls_back_when_primary_fails() -> None:
    primary = FakeProvider(
        "primary",
        [failure("primary", LLMErrorCategory.RATE_LIMIT_TPD, retry_after=3600)],
    )
    fallback = FakeProvider("fallback", [["Fallback", " ", "response"]])
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    tokens: list[str] = []
    async for token in router.stream_text(system_prompt="s", messages=[]):
        tokens.append(token)

    assert "".join(tokens) == "Fallback response"
    assert primary.calls == 1
    assert fallback.calls == 1
    # Primary is now cooling down
    assert router._is_cooling(primary) is True


async def test_router_stream_text_raises_when_all_fail() -> None:
    primary = FakeProvider(
        "primary",
        [failure("primary", LLMErrorCategory.AUTH)],
    )
    fallback = FakeProvider(
        "fallback",
        [failure("fallback", LLMErrorCategory.SERVER)],
    )
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    with pytest.raises(LLMProviderFailure) as info:
        async for _ in router.stream_text(system_prompt="s", messages=[]):
            pass

    assert info.value.category is LLMErrorCategory.SERVER


async def test_router_falls_back_after_completion_truncation_error() -> None:
    primary = FakeProvider(
        "groq",
        [
            LLMCompletionTruncatedError(
                "truncated on groq",
                provider="groq",
                model="openai/gpt-oss-120b",
                finish_reason="length",
                strategy="plain",
            )
        ],
    )
    fallback = FakeProvider("openai", [{"reply": "fallback ok"}])
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)

    completion = await router.complete_json(
        system_prompt="prompt",
        messages=[],
        schema={},
        schema_name="test",
    )

    assert completion.data == {"reply": "fallback ok"}
    assert completion.provider == "openai"
    assert primary.calls == 1
    assert fallback.calls == 1
