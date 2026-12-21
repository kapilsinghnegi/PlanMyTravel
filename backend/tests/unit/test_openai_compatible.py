from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from planmytravel.ai.llm.errors import (
    LLMCompletionTruncatedError,
    LLMErrorCategory,
    LLMProviderFailure,
)
from planmytravel.ai.llm.factory import build_llm_router
from planmytravel.ai.llm.openai_compat import OpenAICompatibleProvider
from planmytravel.ai.llm.types import TokenUsage
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIProviderNotConfiguredError, AIResponseValidationError


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("groq-key"),
        "llm_max_retries": 0,
        "llm_timeout": 5,
    }
    values.update(overrides)
    return Settings(**values)


def make_provider(
    handler: Any, **settings_overrides: Any
) -> tuple[OpenAICompatibleProvider, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleProvider(
        make_settings(**settings_overrides),
        provider_name="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key="fallback-key",
        model="fallback/model",
        client=client,
    )
    return provider, client


SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}}


async def test_openai_compatible_returns_completion_and_usage() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.read())
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '```json\n{"reply": "Hello"}\n```'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            },
        )

    provider, client = make_provider(
        handler,
        fallback_llm_input_cost_per_million=1.0,
        fallback_llm_output_cost_per_million=1.0,
    )

    completion = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test",
    )

    assert completion.data == {"reply": "Hello"}
    assert completion.provider == "openrouter"
    assert completion.usage == TokenUsage(input_tokens=100, output_tokens=50, total_tokens=150)
    assert completion.estimated_cost == pytest.approx(0.00015)
    assert captured["auth"] == "Bearer fallback-key"
    assert captured["body"]["model"] == "fallback/model"
    await client.aclose()


async def test_openai_compatible_classifies_auth_failure() -> None:
    provider, client = make_provider(
        lambda request: httpx.Response(401, json={"error": {"message": "invalid key"}})
    )

    with pytest.raises(LLMProviderFailure) as info:
        await provider.complete_json(
            system_prompt="prompt",
            messages=[],
            schema=SCHEMA,
            schema_name="test",
        )

    assert info.value.category is LLMErrorCategory.AUTH
    await client.aclose()


async def test_openai_compatible_classifies_rate_limit() -> None:
    provider, client = make_provider(
        lambda request: httpx.Response(
            429,
            headers={"retry-after": "45"},
            json={"error": {"message": "tokens per minute (TPM) exceeded"}},
        )
    )

    with pytest.raises(LLMProviderFailure) as info:
        await provider.complete_json(
            system_prompt="prompt",
            messages=[],
            schema=SCHEMA,
            schema_name="test",
        )

    assert info.value.category is LLMErrorCategory.RATE_LIMIT_TPM
    assert info.value.retry_after == 45
    await client.aclose()


async def test_openai_compatible_retries_server_error() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503, json={"error": {"message": "busy"}})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"reply": "Recovered"}'}}]},
        )

    provider, client = make_provider(handler, llm_max_retries=1)

    completion = await provider.complete_json(
        system_prompt="prompt",
        messages=[],
        schema=SCHEMA,
        schema_name="test",
    )

    assert completion.data == {"reply": "Recovered"}
    assert calls["count"] == 2
    await client.aclose()


async def test_openai_compatible_rejects_persistent_malformed_json() -> None:
    provider, client = make_provider(
        lambda request: httpx.Response(
            200, json={"choices": [{"message": {"content": "not json"}}]}
        ),
        llm_max_retries=0,
    )

    with pytest.raises(AIResponseValidationError):
        await provider.complete_json(
            system_prompt="prompt",
            messages=[],
            schema=SCHEMA,
            schema_name="test",
        )
    await client.aclose()


async def test_factory_builds_primary_and_fallback_router() -> None:
    settings = make_settings(
        fallback_llm_provider="openrouter",
        fallback_llm_api_key=SecretStr("fallback-key"),
        fallback_llm_base_url="https://openrouter.ai/api/v1",
        fallback_llm_model="fallback/model",
    )

    router = build_llm_router(settings)

    assert router.provider_summary() == {
        "groq": "openai/gpt-oss-120b",
        "openrouter": "fallback/model",
    }
    assert router.validate_configuration() == []
    await router.aclose()


def test_factory_raises_a_safe_error_when_no_provider_is_configured() -> None:
    settings = make_settings(groq_api_key=SecretStr(""))

    with pytest.raises(AIProviderNotConfiguredError) as info:
        build_llm_router(settings)

    assert info.value.code == "ai_provider_not_configured"
    assert "AI Provider Settings" in info.value.message


async def test_factory_can_use_fallback_as_the_only_provider() -> None:
    settings = make_settings(
        groq_api_key=SecretStr(""),
        fallback_llm_provider="openrouter",
        fallback_llm_api_key=SecretStr("fallback-key"),
        fallback_llm_base_url="https://openrouter.ai/api/v1",
        fallback_llm_model="fallback/model",
    )

    router = build_llm_router(settings)

    assert router.provider_summary() == {"openrouter": "fallback/model"}
    await router.aclose()


async def test_openai_compatible_stream_text_yields_chunks() -> None:
    sse_body = (
        'data: {"choices": [{"delta": {"content": "Hello"}}]}\n\n'
        'data: {"choices": [{"delta": {"content": " world!"}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=sse_body,
            headers={"content-type": "text/event-stream"},
        )

    provider, client = make_provider(handler)
    try:
        collected: list[str] = []
        async for token in provider.stream_text(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
        ):
            collected.append(token)
        assert "".join(collected) == "Hello world!"
    finally:
        await client.aclose()


async def test_openai_compatible_stream_text_handles_error_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Rate limit reached"}})

    provider, client = make_provider(handler)
    try:
        with pytest.raises(LLMProviderFailure) as info:
            async for _ in provider.stream_text(
                system_prompt="prompt",
                messages=[{"role": "user", "content": "hi"}],
            ):
                pass
        assert info.value.category is LLMErrorCategory.RATE_LIMIT_GENERIC
    finally:
        await client.aclose()


@pytest.mark.parametrize("finish_reason", ["length", "max_tokens"])
async def test_openai_compatible_truncation_finish_reason_does_not_retry(
    finish_reason: str,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": finish_reason,
                        "message": {"content": '{"reply": "truncated'},
                    }
                ],
                "usage": {
                    "prompt_tokens": 80,
                    "completion_tokens": 120,
                    "total_tokens": 200,
                    "completion_tokens_details": {"reasoning_tokens": 30},
                },
            },
        )

    provider, client = make_provider(handler, llm_max_retries=2)
    try:
        with pytest.raises(LLMCompletionTruncatedError) as exc_info:
            await provider.complete_json(
                system_prompt="prompt",
                messages=[{"role": "user", "content": "hi"}],
                schema=SCHEMA,
                schema_name="test",
            )
        assert calls["count"] == 1
        assert exc_info.value.finish_reason == finish_reason
        assert exc_info.value.usage is not None
        assert exc_info.value.usage.reasoning_tokens == 30
    finally:
        await client.aclose()
