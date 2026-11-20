from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from groq import APIConnectionError, BadRequestError, RateLimitError
from pydantic import SecretStr

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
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
    def __init__(self, content: str, *, usage: Any | None = None) -> None:
        self.choices = [
            type(
                "Choice",
                (),
                {"message": type("Message", (), {"content": content})()},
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
