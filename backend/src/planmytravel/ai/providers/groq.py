from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
from typing import Any

from groq import APIConnectionError, APITimeoutError, AsyncGroq, BadRequestError

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError, LLMProviderError

logger = logging.getLogger(__name__)

_STRATEGIES = ("json_schema", "json_object", "plain")
_FORMAT_ERROR_MARKERS = (
    "json_schema",
    "response_format",
    "json_validate_failed",
    "failed to validate json",
    "failed to generate json",
)


def to_strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make a Pydantic JSON schema acceptable to strict structured outputs.

    Groq's strict validator requires every ``anyOf`` branch to be
    distinguishable. Pydantic emits ``anyOf: [enum, null]`` for optional enums,
    so those are flattened into a single enum that includes ``null``. Local
    ``$ref`` values are inlined as well.
    """
    result = copy.deepcopy(schema)
    definitions = result.get("$defs", {}) | result.get("definitions", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.removeprefix("#/$defs/")
                return resolve(copy.deepcopy(definitions.get(name, node)))
            return {key: resolve(value) for key, value in node.items()}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    def flatten_nullable_enum(node: Any) -> Any:
        if isinstance(node, dict):
            variants = node.get("anyOf")
            if isinstance(variants, list) and len(variants) == 2:
                null_variant = next((item for item in variants if item.get("type") == "null"), None)
                other = next((item for item in variants if item is not null_variant), None)
                if null_variant is not None and isinstance(other, dict) and "enum" in other:
                    enum_values = [*other["enum"], None]
                    node = {"enum": enum_values}
            return {key: flatten_nullable_enum(value) for key, value in node.items()}
        if isinstance(node, list):
            return [flatten_nullable_enum(item) for item in node]
        return node

    result = flatten_nullable_enum(resolve(result))
    result.pop("$defs", None)
    result.pop("definitions", None)

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("default", None)
            node.pop("title", None)
            node.pop("examples", None)
            node.pop("$schema", None)
            properties = node.get("properties")
            if isinstance(properties, dict):
                node["additionalProperties"] = False
                node["required"] = list(properties.keys())
                for value in properties.values():
                    visit(value)
            items = node.get("items")
            if isinstance(items, dict):
                visit(items)
            for key in ("anyOf", "oneOf", "allOf"):
                variants = node.get(key)
                if isinstance(variants, list):
                    for variant in variants:
                        visit(variant)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(result)
    return result


def _parse_json_content(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise json.JSONDecodeError("Expected a JSON object", text, 0)
    return value


def _is_format_related_bad_request(exc: BadRequestError) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _FORMAT_ERROR_MARKERS)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, (APIConnectionError, APITimeoutError, asyncio.TimeoutError)):
        return True
    status_code = getattr(exc, "status_code", None)
    return status_code in {408, 409, 429, 500, 502, 503, 504}


class GroqProvider:
    """Thin async Groq client wrapper with structured JSON responses."""

    def __init__(self, settings: Settings, client: AsyncGroq | Any | None = None) -> None:
        self.settings = settings
        api_key = settings.groq_api_key.get_secret_value()
        if client is None and not api_key:
            raise LLMProviderError("The AI provider is not configured")
        self._client = client or AsyncGroq(api_key=api_key, timeout=settings.llm_timeout)

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            result = close()
            if hasattr(result, "__await__"):
                await result

    async def generate_json(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
    ) -> dict[str, Any]:
        strict_schema = to_strict_json_schema(schema)
        last_error: Exception | None = None

        for strategy in _STRATEGIES:
            try:
                return await self._generate_with_strategy(
                    strategy=strategy,
                    system_prompt=system_prompt,
                    messages=messages,
                    schema=strict_schema,
                    schema_name=schema_name,
                )
            except BadRequestError as exc:
                last_error = exc
                if strategy != _STRATEGIES[-1] and _is_format_related_bad_request(exc):
                    logger.warning(
                        "Groq rejected response format strategy %s; trying fallback", strategy
                    )
                    continue
                logger.warning("Groq rejected the structured response request")
                raise LLMProviderError("The AI provider rejected the request") from exc
            except (LLMProviderError, AIResponseValidationError):
                raise
            except Exception as exc:  # pragma: no cover - defensive boundary
                last_error = exc
                logger.exception("Unexpected Groq provider failure")
                raise LLMProviderError("The AI provider is unavailable") from exc

        logger.warning("All Groq response strategies failed: %s", type(last_error).__name__)
        raise LLMProviderError("The AI provider is unavailable")

    async def _generate_with_strategy(
        self,
        *,
        strategy: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
    ) -> dict[str, Any]:
        schema_text = json.dumps(schema, ensure_ascii=False)
        prompt = system_prompt
        response_format: dict[str, Any] | None
        if strategy == "json_schema":
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                },
            }
        elif strategy == "json_object":
            prompt = f"{prompt}\n\nReturn only a JSON object matching this schema:\n{schema_text}"
            response_format = {"type": "json_object"}
        else:
            prompt = f"{prompt}\n\nReturn only a JSON object matching this schema:\n{schema_text}"
            response_format = None

        request_messages = [{"role": "system", "content": prompt}, *messages]
        last_error: Exception | None = None

        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                completion = await self._client.chat.completions.create(
                    model=self.settings.groq_model,
                    messages=request_messages,
                    temperature=self.settings.llm_temperature,
                    max_completion_tokens=self.settings.llm_max_completion_tokens,
                    reasoning_effort=self.settings.llm_reasoning_effort,
                    response_format=response_format,
                    timeout=self.settings.llm_timeout,
                )
                content = completion.choices[0].message.content
                if not content:
                    raise AIResponseValidationError("The AI provider returned an empty response")
                return _parse_json_content(content)
            except BadRequestError:
                raise
            except AIResponseValidationError:
                raise
            except json.JSONDecodeError as exc:
                last_error = exc
                if attempt < self.settings.llm_max_retries:
                    await asyncio.sleep(min(2**attempt, 4))
                    continue
                logger.warning("Groq returned malformed JSON after retries")
                raise AIResponseValidationError(
                    "The AI provider returned an invalid response"
                ) from exc
            except Exception as exc:
                last_error = exc
                if _is_retryable(exc) and attempt < self.settings.llm_max_retries:
                    logger.info("Retrying Groq request after transient failure")
                    await asyncio.sleep(min(2**attempt, 4))
                    continue
                logger.warning("Groq request failed: %s", type(exc).__name__)
                raise LLMProviderError("The AI provider is unavailable") from exc

        logger.warning("Groq request exhausted retries: %s", type(last_error).__name__)
        raise LLMProviderError("The AI provider is unavailable")
