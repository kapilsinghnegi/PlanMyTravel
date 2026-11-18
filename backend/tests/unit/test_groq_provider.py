from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from groq import APIConnectionError, BadRequestError
from pydantic import SecretStr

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
    def __init__(self, content: str) -> None:
        self.choices = [
            type(
                "Choice",
                (),
                {"message": type("Message", (), {"content": content})()},
            )()
        ]


def make_settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite://",
        direct_database_url="sqlite+aiosqlite://",
        groq_api_key=SecretStr("test-key"),
        llm_max_retries=1,
    )


def bad_request(message: str) -> BadRequestError:
    return BadRequestError(
        message,
        response=httpx.Response(
            400, request=httpx.Request("POST", "https://api.groq.com/openai/v1")
        ),
        body=None,
    )


def test_strict_schema_flattens_nullable_enums_and_inlines_refs() -> None:
    schema = {
        "type": "object",
        "properties": {
            "basis": {
                "anyOf": [
                    {"$ref": "#/$defs/Basis"},
                    {"type": "null"},
                ]
            },
            "nested": {
                "anyOf": [
                    {"$ref": "#/$defs/Nested"},
                    {"type": "null"},
                ]
            },
        },
        "$defs": {
            "Basis": {"enum": ["total", "per_person"], "type": "string"},
            "Nested": {
                "type": "object",
                "properties": {"amount": {"type": "number"}},
            },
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
        schema={"type": "object", "properties": {"reply": {"type": "string"}}},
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
        schema={"type": "object", "properties": {"reply": {"type": "string"}}},
        schema_name="test_schema",
    )

    assert result == {"reply": "Fallback"}
    assert client.chat.completions.requests[0]["response_format"]["type"] == "json_schema"
    assert client.chat.completions.requests[1]["response_format"] == {"type": "json_object"}


async def test_generate_json_retries_malformed_output() -> None:
    client = FakeClient(
        [
            Completion("not json"),
            Completion('```json\n{"reply": "Recovered"}\n```'),
        ]
    )
    provider = GroqProvider(make_settings(), client=client)

    result = await provider.generate_json(
        system_prompt="prompt",
        messages=[{"role": "user", "content": "hi"}],
        schema={"type": "object", "properties": {"reply": {"type": "string"}}},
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
            schema={"type": "object", "properties": {"reply": {"type": "string"}}},
            schema_name="test_schema",
        )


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
            schema={"type": "object", "properties": {"reply": {"type": "string"}}},
            schema_name="test_schema",
        )
