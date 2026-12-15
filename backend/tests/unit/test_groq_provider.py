from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from groq import APIConnectionError, BadRequestError, RateLimitError
from pydantic import SecretStr

from planmytravel.ai.llm.budget import calculate_completion_budget, estimate_text_tokens
from planmytravel.ai.llm.errors import (
    LLMCompletionTruncatedError,
    LLMErrorCategory,
    LLMProviderFailure,
)
from planmytravel.ai.providers.groq import GroqProvider, to_strict_json_schema
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError, LLMProviderError


class FakeCompletions:
    def __init__(self, results: list[Any]) -> None:
        self.results = list(results)
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any):
        self.requests.append(kwargs)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeChat:
    def __init__(self, completions: FakeCompletions) -> None:
        self.completions = completions


class FakeClient:
    def __init__(self, results: list[Any]) -> None:
        self.chat = FakeChat(FakeCompletions(results))

    async def close(self) -> None:
        return None


class Completion:
    def __init__(
        self,
        content: str | None,
        *,
        usage: Any | None = None,
        finish_reason: str | None = None,
    ) -> None:
        self.choices = [
            type(
                "Choice",
                (),
                {
                    "message": type("Message", (), {"content": content})(),
                    "finish_reason": finish_reason,
                },
            )()
        ]
        self.usage = usage


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "llm_max_retries": 1,
    }
    values.update(overrides)
    return Settings(**values)


def bad_request(message: str) -> BadRequestError:
    return BadRequestError(
        message,
        response=httpx.Response(
            400, request=httpx.Request("POST", "https://api.groq.com/openai/v1")
        ),
        body=None,
    )


def rate_limit(message: str = "rate limited", retry_after: str | None = None) -> RateLimitError:
    headers = {"retry-after": retry_after} if retry_after is not None else {}
    return RateLimitError(
        message,
        response=httpx.Response(
            429,
            headers=headers,
            request=httpx.Request("POST", "https://api.groq.com/openai/v1"),
        ),
        body=None,
    )


SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}}


def test_strict_schema_flattens_nullable_enums_and_inlines_refs() -> None:
    schema = {
        "type": "object",
        "properties": {
            "basis": {"anyOf": [{"$ref": "#/$defs/Basis"}, {"type": "null"}]},
            "nested": {"anyOf": [{"$ref": "#/$defs/Nested"}, {"type": "null"}]},
        },
        "$defs": {
            "Basis": {"enum": ["total", "per_person"], "type": "string"},
            "Nested": {"type": "object", "properties": {"amount": {"type": "number"}}},
        },
    }

    strict = to_strict_json_schema(schema)

    assert "$defs" not in strict
    assert strict["properties"]["basis"]["enum"] == ["total", "per_person", None]
    assert strict["properties"]["nested"]["anyOf"][0]["additionalProperties"] is False
    assert strict["properties"]["nested"]["anyOf"][0]["required"] == ["amount"]


async def test_generate_json_uses_strict_schema_when_supported() -> None:
    client = FakeClient([Completion(json.dumps({"reply": "Hello"}))])
    provider = GroqProvider(make_settings(), client=client)

    result = await provider.generate_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert result == {"reply": "Hello"}
    request = client.chat.completions.requests[0]
    assert request["response_format"]["type"] == "json_schema"
    assert request["response_format"]["json_schema"]["strict"] is True


async def test_generate_json_falls_back_when_schema_is_rejected() -> None:
    client = FakeClient(
        [
            bad_request("invalid JSON schema for response_format"),
            Completion(json.dumps({"reply": "Fallback"})),
        ]
    )
    provider = GroqProvider(make_settings(), client=client)

    result = await provider.generate_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert result == {"reply": "Fallback"}
    assert client.chat.completions.requests[0]["response_format"]["type"] == "json_schema"
    assert client.chat.completions.requests[1]["response_format"] == {"type": "json_object"}


async def test_generate_json_retries_malformed_output() -> None:
    client = FakeClient(
        [Completion("not json"), Completion('```json\n{"reply": "Recovered"}\n```')]
    )
    provider = GroqProvider(make_settings(), client=client)

    result = await provider.generate_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert result == {"reply": "Recovered"}
    assert len(client.chat.completions.requests) == 2


async def test_generate_json_raises_on_persistent_malformed_output() -> None:
    client = FakeClient([Completion("not json"), Completion("still not json")])
    provider = GroqProvider(make_settings(), client=client)

    with pytest.raises(AIResponseValidationError):
        await provider.generate_json(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )


async def test_complete_json_returns_usage_and_estimated_cost() -> None:
    usage = SimpleNamespace(prompt_tokens=1_000, completion_tokens=500, total_tokens=1_500)
    client = FakeClient([Completion(json.dumps({"reply": "Hello"}), usage=usage)])
    provider = GroqProvider(
        make_settings(
            llm_input_cost_per_million=1.0,
            llm_output_cost_per_million=1.0,
        ),
        client=client,
    )

    completion = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert completion.provider == "groq"
    assert completion.usage.input_tokens == 1_000
    assert completion.usage.output_tokens == 500
    assert completion.usage.total_tokens == 1_500
    assert completion.estimated_cost == pytest.approx(0.0015)


async def test_generate_json_surfaces_long_rate_limit_with_retry_after() -> None:
    client = FakeClient([rate_limit("requests per minute (RPM)", "120")])
    provider = GroqProvider(make_settings(), client=client)

    with pytest.raises(LLMProviderFailure) as info:
        await provider.generate_json(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )

    assert info.value.retry_after == 120
    assert info.value.category is LLMErrorCategory.RATE_LIMIT_RPM
    assert len(client.chat.completions.requests) == 1


async def test_generate_json_classifies_daily_quota_and_does_not_retry() -> None:
    client = FakeClient([rate_limit("tokens per day (TPD) limit reached", "0")])
    provider = GroqProvider(make_settings(), client=client)

    with pytest.raises(LLMProviderFailure) as info:
        await provider.generate_json(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )

    assert info.value.category is LLMErrorCategory.RATE_LIMIT_TPD
    assert info.value.daily_quota is True
    assert len(client.chat.completions.requests) == 1


async def test_generate_json_reads_reset_hint_from_quota_message() -> None:
    client = FakeClient(
        [
            rate_limit(
                "tokens per day (TPD): Limit 200000. Please try again in 28m9.12s.",
                None,
            )
        ]
    )
    provider = GroqProvider(make_settings(), client=client)

    with pytest.raises(LLMProviderFailure) as info:
        await provider.generate_json(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )

    assert info.value.category is LLMErrorCategory.RATE_LIMIT_TPD
    assert info.value.retry_after == pytest.approx(1_689.12)


async def test_generate_json_retries_short_rate_limit() -> None:
    client = FakeClient(
        [rate_limit("requests per minute", "0"), Completion(json.dumps({"reply": "Recovered"}))]
    )
    provider = GroqProvider(make_settings(), client=client)

    result = await provider.generate_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert result == {"reply": "Recovered"}
    assert len(client.chat.completions.requests) == 2


async def test_generate_json_maps_connection_errors_to_provider_errors() -> None:
    client = FakeClient(
        [
            APIConnectionError(request=httpx.Request("POST", "https://api.groq.com")),
            APIConnectionError(request=httpx.Request("POST", "https://api.groq.com")),
        ]
    )
    provider = GroqProvider(make_settings(), client=client)

    with pytest.raises(LLMProviderError):
        await provider.generate_json(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )


class FakeChunk:
    def __init__(self, content: str) -> None:
        self.choices = [
            type(
                "Choice",
                (),
                {"delta": type("Delta", (), {"content": content})()},
            )()
        ]


class FakeStream:
    def __init__(self, chunks: list[str]) -> None:
        self.chunks = chunks

    def __aiter__(self):
        self._iter = iter(self.chunks)
        return self

    async def __anext__(self):
        try:
            return FakeChunk(next(self._iter))
        except StopIteration:
            raise StopAsyncIteration from None


async def test_stream_text_yields_chunks() -> None:
    client = FakeClient([FakeStream(["Hello", " ", "world!"])])
    provider = GroqProvider(make_settings(), client=client)

    collected: list[str] = []
    async for token in provider.stream_text(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
    ):
        collected.append(token)

    assert "".join(collected) == "Hello world!"
    req = client.chat.completions.requests[0]
    assert req["stream"] is True


async def test_stream_text_maps_rate_limit_error() -> None:
    client = FakeClient([rate_limit("rate limit exceeded", "5")])
    provider = GroqProvider(make_settings(), client=client)

    with pytest.raises(LLMProviderFailure) as info:
        async for _ in provider.stream_text(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
        ):
            pass

    assert info.value.category is LLMErrorCategory.RATE_LIMIT_GENERIC
    assert info.value.retry_after == 5.0


def test_strict_schema_ignores_missing_defs_without_recursing() -> None:
    schema = {
        "type": "object",
        "properties": {
            "item": {"$ref": "#/$defs/MissingDef", "type": "string"},
        },
        "$defs": {},
    }

    strict = to_strict_json_schema(schema)

    assert "$ref" not in strict["properties"]["item"]
    assert strict["properties"]["item"]["type"] == "string"


async def test_generate_json_large_schema_fallback_preserves_nested_fields() -> None:
    large_schema = {
        "type": "object",
        "properties": {
            "attractions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "category": {"type": "string"},
                        "geographic_zone": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    },
                },
            },
            **{f"extra_padding_field_{idx}": {"type": "string"} for idx in range(120)},
        },
    }
    client = FakeClient(
        [
            bad_request("invalid JSON schema for response_format"),
            Completion(json.dumps({"attractions": []})),
        ]
    )
    provider = GroqProvider(make_settings(), client=client)

    result = await provider.generate_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=large_schema,
        schema_name="large_schema",
    )

    assert result == {"attractions": []}
    fallback_prompt = client.chat.completions.requests[1]["messages"][0]["content"]
    assert '"geographic_zone":"string|null"' in fallback_prompt
    assert '"category":"string"' in fallback_prompt
    assert len(fallback_prompt) < len(json.dumps(large_schema))


async def test_complete_json_records_normal_and_unknown_finish_reasons() -> None:
    usage = SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=12),
    )
    client = FakeClient(
        [
            Completion(json.dumps({"reply": "Stop"}), usage=usage, finish_reason="stop"),
            Completion(json.dumps({"reply": "Unknown"}), finish_reason="vendor_custom_done"),
        ]
    )
    provider = GroqProvider(make_settings(), client=client)

    comp_stop = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )
    assert comp_stop.data == {"reply": "Stop"}
    assert comp_stop.finish_reason == "stop"
    assert comp_stop.usage.reasoning_tokens == 12

    comp_unknown = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )
    assert comp_unknown.data == {"reply": "Unknown"}
    assert comp_unknown.finish_reason == "vendor_custom_done"


async def test_finish_reason_length_does_not_retry_identically_and_transitions_strategy() -> None:
    client = FakeClient(
        [
            # json_schema hits finish_reason="length" -> must NOT retry json_schema identically
            Completion('{"reply": "cut', finish_reason="length"),
            # transitions directly to json_object -> succeeds
            Completion(json.dumps({"reply": "Recovered in json_object"}), finish_reason="stop"),
        ]
    )
    provider = GroqProvider(make_settings(llm_max_retries=2), client=client)

    comp = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert comp.data == {"reply": "Recovered in json_object"}
    assert len(client.chat.completions.requests) == 2
    assert client.chat.completions.requests[0]["response_format"]["type"] == "json_schema"
    assert client.chat.completions.requests[1]["response_format"] == {"type": "json_object"}


async def test_json_object_truncation_falls_back_to_plain_and_never_succeeds_partial() -> None:
    client = FakeClient(
        [
            bad_request("invalid JSON schema for response_format"),
            # json_object returns 200 OK with finish_reason="length" (even syntactically closed)
            Completion(json.dumps({"reply": "partial"}), finish_reason="length"),
            # transitions to plain (response_format=None) -> succeeds
            Completion(json.dumps({"reply": "Plain ok"}), finish_reason="stop"),
        ]
    )
    provider = GroqProvider(make_settings(llm_max_retries=2), client=client)

    comp = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert comp.data == {"reply": "Plain ok"}
    assert len(client.chat.completions.requests) == 3
    assert client.chat.completions.requests[0]["response_format"]["type"] == "json_schema"
    assert client.chat.completions.requests[1]["response_format"] == {"type": "json_object"}
    assert client.chat.completions.requests[2]["response_format"] is None


async def test_all_strategies_truncated_raises_structured_error_without_repeating() -> None:
    client = FakeClient(
        [
            Completion('{"reply": "cut', finish_reason="length"),
            Completion('{"reply": "cut', finish_reason="length"),
            Completion('{"reply": "cut', finish_reason="length"),
        ]
    )
    provider = GroqProvider(make_settings(llm_max_retries=2), client=client)

    with pytest.raises(LLMCompletionTruncatedError) as exc_info:
        await provider.complete_json(
            system_prompt="prompt",
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )

    assert exc_info.value.category is LLMErrorCategory.COMPLETION_TRUNCATED
    assert exc_info.value.finish_reason == "length"
    assert isinstance(exc_info.value, AIResponseValidationError)
    assert isinstance(exc_info.value, LLMProviderFailure)
    # Exactly 1 attempt per strategy (3 total), zero identical retries
    assert len(client.chat.completions.requests) == 3


async def test_bad_request_truncation_does_not_retry_identically_before_fallback() -> None:
    client = FakeClient(
        [
            bad_request(
                "max completion tokens reached before generating a valid document: "
                "the output was truncated to fit max_completion_tokens"
            ),
            Completion(json.dumps({"reply": "Fallback succeeded"}), finish_reason="stop"),
        ]
    )
    provider = GroqProvider(make_settings(llm_max_retries=2), client=client)

    comp = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert comp.data == {"reply": "Fallback succeeded"}
    assert len(client.chat.completions.requests) == 2
    assert client.chat.completions.requests[0]["response_format"]["type"] == "json_schema"
    assert client.chat.completions.requests[1]["response_format"] == {"type": "json_object"}


async def test_malformed_json_retry_modifies_request_and_truncation_syntax_is_detected() -> None:
    # Non-truncated malformed JSON modifies messages on retry (not identical)
    client = FakeClient([Completion("not json"), Completion(json.dumps({"reply": "Fixed"}))])
    provider = GroqProvider(make_settings(llm_max_retries=1), client=client)
    comp = await provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )
    assert comp.data == {"reply": "Fixed"}
    assert len(client.chat.completions.requests) == 2
    assert len(client.chat.completions.requests[1]["messages"]) > len(
        client.chat.completions.requests[0]["messages"]
    )

    # Truncation-like JSON syntax (even with finish_reason=None) falls back rather than retrying
    trunc_client = FakeClient(
        [
            Completion('{"reply": "cut mid string', finish_reason=None),
            Completion(json.dumps({"reply": "Recovered"}), finish_reason="stop"),
        ]
    )
    trunc_provider = GroqProvider(make_settings(llm_max_retries=2), client=trunc_client)
    comp2 = await trunc_provider.complete_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )
    assert comp2.data == {"reply": "Recovered"}
    assert trunc_client.chat.completions.requests[0]["response_format"]["type"] == "json_schema"
    assert trunc_client.chat.completions.requests[1]["response_format"] == {"type": "json_object"}


async def test_fallback_recalculates_completion_budget_and_stays_within_tpm() -> None:
    # Large schema (>4000 chars) + sizable prompt near 8000 TPM must REDUCE completion tokens
    # on fallback rather than adding an unbudgeted +600 bump.
    large_schema = {
        "type": "object",
        "properties": {f"field_{idx}": {"type": "string"} for idx in range(130)},
    }
    long_prompt = "Travel research detail. " * 350  # ~8,400 chars (~2,800+ tokens)
    client = FakeClient(
        [
            bad_request("invalid JSON schema for response_format"),
            Completion(json.dumps({"field_0": "ok"}), finish_reason="stop"),
        ]
    )
    provider = GroqProvider(
        make_settings(llm_max_completion_tokens=3400, groq_request_token_budget=8000),
        client=client,
    )

    comp = await provider.complete_json(
        system_prompt=long_prompt,
        messages=[{"role": "user", "content": "hi"}],
        schema=large_schema,
        schema_name="large_schema",
    )

    assert comp.data == {"field_0": "ok"}
    req_schema = client.chat.completions.requests[0]
    req_obj = client.chat.completions.requests[1]
    assert req_obj["max_completion_tokens"] <= 3400
    # Verify fallback prompt + completion fits within configured 8000 TPM budget
    fallback_sys = req_obj["messages"][0]["content"]
    fallback_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt=fallback_sys,
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=3400,
        schema=None,
        strategy="json_object",
        reasoning_effort="low",
        settings=provider.settings,
    )
    assert fallback_plan.fits is True
    assert req_obj["max_completion_tokens"] == fallback_plan.completion_tokens
    assert (
        fallback_plan.estimated_input_tokens + req_obj["max_completion_tokens"]
        <= fallback_plan.request_token_budget - fallback_plan.safety_margin_tokens
    )
    # Also schema request respected budget
    assert req_schema["max_completion_tokens"] <= 3400


async def test_oversized_prompt_fails_explicitly_without_calling_provider() -> None:
    huge_prompt = "Oversized destination dossier token chunk. " * 900  # > 36,000 chars
    client = FakeClient([Completion(json.dumps({"reply": "unreachable"}))])
    provider = GroqProvider(make_settings(groq_request_token_budget=8000), client=client)

    with pytest.raises(LLMProviderFailure) as exc_info:
        await provider.complete_json(
            system_prompt=huge_prompt,
            messages=[{"role": "user", "content": "hi"}],
            schema=SCHEMA,
            schema_name="test_schema",
        )

    assert exc_info.value.category is LLMErrorCategory.BAD_REQUEST
    assert len(client.chat.completions.requests) == 0


def test_token_budget_handles_reasoning_reserves_and_prompt_sizes() -> None:
    small_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Brief prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=2048,
        reasoning_effort="low",
    )
    assert small_plan.fits is True
    assert small_plan.completion_tokens == 2048
    assert small_plan.reasoning_reserve_tokens == 400
    assert small_plan.visible_output_tokens == 1648

    high_reasoning_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Brief prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=2048,
        reasoning_effort="high",
    )
    assert high_reasoning_plan.reasoning_reserve_tokens > small_plan.reasoning_reserve_tokens
    assert high_reasoning_plan.visible_output_tokens < small_plan.visible_output_tokens

    # Conservative estimator counts dense JSON at least as aggressively as len/3.0
    dense_json = json.dumps({"k": [1, 2, 3, "value"] * 40}, separators=(",", ":"))
    assert estimate_text_tokens(dense_json) >= len(dense_json) // 3


async def test_corrective_retry_recalculates_token_budget() -> None:
    prompt = "Travel planning details. " * 200
    client = FakeClient([Completion("not json"), Completion(json.dumps({"reply": "Fixed"}))])
    provider = GroqProvider(
        make_settings(
            llm_max_retries=1,
            llm_max_completion_tokens=2048,
            groq_request_token_budget=3200,
        ),
        client=client,
    )

    comp = await provider.complete_json(
        system_prompt=prompt,
        messages=[{"role": "user", "content": "hi"}],
        schema=SCHEMA,
        schema_name="test_schema",
    )

    assert comp.data == {"reply": "Fixed"}
    assert len(client.chat.completions.requests) == 2
    req0_tokens = client.chat.completions.requests[0]["max_completion_tokens"]
    req1_tokens = client.chat.completions.requests[1]["max_completion_tokens"]
    # Corrective user message adds input tokens, so recalculated retry ceiling is strictly lower
    assert req1_tokens < req0_tokens
