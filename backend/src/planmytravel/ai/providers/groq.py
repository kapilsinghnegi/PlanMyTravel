from __future__ import annotations

import asyncio
import copy
import json
import logging
import random
import re
from collections.abc import AsyncIterator
from typing import Any

from groq import (
    APIConnectionError,
    APITimeoutError,
    AsyncGroq,
    AuthenticationError,
    BadRequestError,
    RateLimitError,
)

from planmytravel.ai.llm.budget import calculate_completion_budget
from planmytravel.ai.llm.errors import (
    LLMCompletionTruncatedError,
    LLMErrorCategory,
    LLMProviderFailure,
    is_daily_quota,
    is_json_truncation_syntax,
    is_rate_limit,
    is_truncation_error_message,
    is_truncation_finish_reason,
    retry_after_from_message,
    retry_after_seconds,
)
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage, estimate_cost
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    AIResponseValidationError,
    LLMProviderError,
)

logger = logging.getLogger(__name__)

_STRATEGIES = ("json_schema", "json_object", "plain")
_MAX_INLINE_RATE_LIMIT_WAIT = 10.0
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
                if name in definitions:
                    return resolve(copy.deepcopy(definitions[name]))
                return {key: value for key, value in node.items() if key != "$ref"}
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


def _compact_schema_outline(node: Any) -> Any:
    """Summarize a strict JSON schema into a tiny type/field-name outline for fallback."""
    if not isinstance(node, dict):
        return "any"
    if "enum" in node and isinstance(node["enum"], list):
        return "|".join("null" if item is None else str(item) for item in node["enum"])
    if "anyOf" in node and isinstance(node["anyOf"], list):
        parts = [_compact_schema_outline(variant) for variant in node["anyOf"]]
        return "|".join(part for part in parts if isinstance(part, str)) or parts[0]
    node_type = node.get("type")
    if node_type == "object" or "properties" in node:
        props = node.get("properties")
        if isinstance(props, dict):
            return {key: _compact_schema_outline(val) for key, val in props.items()}
        return "object"
    if node_type == "array" or "items" in node:
        return [_compact_schema_outline(node.get("items", {}))]
    if isinstance(node_type, str):
        return node_type
    return "any"


def _is_format_related_bad_request(message: str) -> bool:
    text = message.lower()
    return any(marker in text for marker in _FORMAT_ERROR_MARKERS)


def _headers(exc: Exception) -> dict[str, str]:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    return dict(headers) if headers else {}


def _status_code(exc: Exception) -> int | None:
    value = getattr(exc, "status_code", None)
    return value if isinstance(value, int) else None


def _failure(exc: Exception, *, provider: str, model: str) -> LLMProviderFailure:
    """Classify a Groq SDK exception into a shared failure type."""
    if isinstance(exc, LLMProviderFailure):
        return exc
    headers = _headers(exc)
    status_code = _status_code(exc)
    body = getattr(exc, "body", None)
    message = " ".join(part for part in (str(exc), str(body or "")) if part) or type(exc).__name__
    category = LLMErrorCategory.UNKNOWN

    lower_message = message.lower()
    if isinstance(exc, AuthenticationError):
        category = LLMErrorCategory.AUTH
    elif (
        isinstance(exc, RateLimitError)
        or "rate_limit_exceeded" in lower_message
        or "tokens per minute" in lower_message
        or "tpm" in lower_message
        or "tokens per day" in lower_message
        or "tpd" in lower_message
        or "limit 8000" in lower_message
    ):
        from planmytravel.ai.llm.errors import classify_rate_limit_message

        category = classify_rate_limit_message(message)
    elif isinstance(exc, APITimeoutError | asyncio.TimeoutError):
        category = LLMErrorCategory.TIMEOUT
    elif isinstance(exc, APIConnectionError):
        category = LLMErrorCategory.NETWORK
    elif isinstance(exc, BadRequestError):
        category = LLMErrorCategory.BAD_REQUEST
    else:
        from planmytravel.ai.llm.errors import classify_status_code

        category = classify_status_code(status_code, message=message, headers=headers)

    retry_after = retry_after_seconds(headers)
    if retry_after is None:
        retry_after = retry_after_from_message(message)

    return LLMProviderFailure(
        message,
        provider=provider,
        model=model,
        category=category,
        retry_after=retry_after,
        status_code=status_code,
    )


def _backoff(attempt: int, *, base: float = 1.0, cap: float = 8.0) -> float:
    delay = min(cap, base * (2**attempt))
    return delay + random.uniform(0, min(1.0, delay / 2))


def _token_usage(completion: Any) -> TokenUsage:
    usage = getattr(completion, "usage", None)
    if usage is None:
        return TokenUsage()
    input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    total_tokens = int(getattr(usage, "total_tokens", 0) or input_tokens + output_tokens)
    details = getattr(usage, "completion_tokens_details", None)
    if details is None and isinstance(usage, dict):
        details = usage.get("completion_tokens_details")
    reasoning_tokens = 0
    if isinstance(details, dict):
        reasoning_tokens = int(details.get("reasoning_tokens") or 0)
    elif details is not None:
        reasoning_tokens = int(getattr(details, "reasoning_tokens", 0) or 0)
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        reasoning_tokens=reasoning_tokens,
    )


class GroqProvider:
    """Async Groq client that returns schema-validated JSON plus usage metadata."""

    name = "groq"

    def __init__(self, settings: Settings, client: AsyncGroq | Any | None = None) -> None:
        self.settings = settings
        self.model = settings.groq_model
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

    async def health_check(self) -> bool:
        return bool(self.settings.groq_api_key.get_secret_value())

    def validate_configuration(self) -> list[str]:
        issues: list[str] = []
        if not self.settings.groq_api_key.get_secret_value():
            issues.append("GROQ_API_KEY is missing")
        if not self.settings.groq_model:
            issues.append("GROQ_MODEL is missing")
        return issues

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
        strict_schema = to_strict_json_schema(schema)
        last_failure: LLMProviderFailure | None = None
        rejected_strategies: set[str] = set()

        for strategy in _STRATEGIES:
            if strategy in rejected_strategies:
                continue
            try:
                data, usage, finish_reason = await self._generate_with_strategy(
                    strategy=strategy,
                    system_prompt=system_prompt,
                    messages=messages,
                    schema=strict_schema,
                    schema_name=schema_name,
                    max_completion_tokens=max_completion_tokens,
                    reasoning_effort=reasoning_effort,
                )
                return LLMCompletion(
                    data=data,
                    provider=self.name,
                    model=self.model,
                    usage=usage,
                    estimated_cost=estimate_cost(
                        usage,
                        input_cost_per_million=self.settings.llm_input_cost_per_million,
                        output_cost_per_million=self.settings.llm_output_cost_per_million,
                    ),
                    finish_reason=finish_reason,
                )
            except LLMCompletionTruncatedError as exc:
                rejected_strategies.add(strategy)
                last_failure = exc
                if strategy != _STRATEGIES[-1]:
                    logger.warning(
                        "Groq completion truncated under strategy %s (finish_reason=%s); "
                        "trying fallback",
                        strategy,
                        exc.finish_reason,
                    )
                    continue
                raise
            except LLMProviderFailure as exc:
                last_failure = exc
                if (
                    exc.category is LLMErrorCategory.BAD_REQUEST
                    and strategy != _STRATEGIES[-1]
                    and (
                        _is_format_related_bad_request(exc.message)
                        or "token budget" in exc.message.lower()
                    )
                ):
                    rejected_strategies.add(strategy)
                    logger.warning(
                        "Groq rejected response format strategy %s (%s); trying fallback",
                        strategy,
                        exc.message[:240],
                    )
                    continue
                raise
            except AIResponseValidationError:
                raise

        assert last_failure is not None
        raise last_failure

    async def generate_json(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
        max_completion_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        """Backward-compatible helper used by the conversational assistant."""
        completion = await self.complete_json(
            system_prompt=system_prompt,
            messages=messages,
            schema=schema,
            schema_name=schema_name,
            max_completion_tokens=max_completion_tokens,
            reasoning_effort=reasoning_effort,
        )
        return completion.data

    async def stream_text(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        max_completion_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        request_messages = [{"role": "system", "content": system_prompt}, *messages]
        try:
            stream = await self._client.chat.completions.create(
                model=self.model,
                messages=request_messages,
                temperature=(
                    temperature if temperature is not None else self.settings.llm_temperature
                ),
                max_completion_tokens=(
                    max_completion_tokens or self.settings.llm_max_completion_tokens
                ),
                stream=True,
                timeout=self.settings.llm_timeout,
            )
            async for chunk in stream:
                choices = getattr(chunk, "choices", None)
                if not choices and isinstance(chunk, dict):
                    choices = chunk.get("choices")
                if choices:
                    first = choices[0]
                    delta = getattr(first, "delta", None)
                    if delta is None and isinstance(first, dict):
                        delta = first.get("delta")
                    content = getattr(delta, "content", None)
                    if content is None and isinstance(delta, dict):
                        content = delta.get("content")
                    if content:
                        yield content
        except Exception as exc:
            raise _failure(exc, provider=self.name, model=self.model) from exc

    async def _generate_with_strategy(
        self,
        *,
        strategy: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
        max_completion_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> tuple[dict[str, Any], TokenUsage, str | None]:
        schema_text = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        if len(schema_text) > 4000:
            fallback_schema_hint = json.dumps(
                _compact_schema_outline(schema),
                ensure_ascii=False,
                separators=(",", ":"),
            )
        else:
            fallback_schema_hint = schema_text

        prompt = system_prompt
        top_keys = ", ".join((schema.get("properties") or {}).keys())
        key_reminder = (
            f" Keep items concise and include ALL top-level keys ({top_keys})."
            if 0 < len(top_keys) <= 240
            else " Keep items concise and include every schema key."
        )
        base_completion_tokens = max_completion_tokens or self.settings.llm_max_completion_tokens
        effective_reasoning = reasoning_effort or self.settings.llm_reasoning_effort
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
            prompt = (
                f"{prompt}\n\nReturn ONLY a complete JSON object strictly following every exact "
                "field name and nested structure in this schema outline."
                f"{key_reminder}\n{fallback_schema_hint}"
            )
            response_format = {"type": "json_object"}
        else:
            prompt = (
                f"{prompt}\n\nReturn ONLY a complete JSON object strictly following every exact "
                "field name and nested structure in this schema outline."
                f"{key_reminder}\n{fallback_schema_hint}"
            )
            response_format = None

        budget_plan = calculate_completion_budget(
            provider_name=self.name,
            model=self.model,
            system_prompt=prompt,
            messages=messages,
            desired_max_completion_tokens=base_completion_tokens,
            schema=schema if strategy == "json_schema" else None,
            strategy=strategy,
            reasoning_effort=effective_reasoning,
            settings=self.settings,
        )
        if not budget_plan.fits:
            raise LLMProviderFailure(
                f"Groq request exceeds token budget under strategy {strategy}: "
                f"{budget_plan.reason}",
                provider=self.name,
                model=self.model,
                category=LLMErrorCategory.BAD_REQUEST,
            )

        effective_completion_tokens = budget_plan.completion_tokens
        current_messages = list(messages)
        last_error: Exception | None = None

        for attempt in range(self.settings.llm_max_retries + 1):
            request_messages = [{"role": "system", "content": prompt}, *current_messages]
            last_content: str | None = None
            last_finish_reason: str | None = None
            last_usage = TokenUsage()
            try:
                completion = await self._client.chat.completions.create(
                    model=self.model,
                    messages=request_messages,
                    temperature=self.settings.llm_temperature,
                    max_completion_tokens=effective_completion_tokens,
                    reasoning_effort=effective_reasoning,
                    response_format=response_format,
                    timeout=self.settings.llm_timeout,
                )
                choice = completion.choices[0]
                last_finish_reason = getattr(choice, "finish_reason", None)
                last_usage = _token_usage(completion)
                last_content = getattr(choice.message, "content", None)

                if is_truncation_finish_reason(last_finish_reason):
                    logger.warning(
                        "Groq completion truncated under strategy %s "
                        "(finish_reason=%s, output_tokens=%s, limit=%s)",
                        strategy,
                        last_finish_reason,
                        last_usage.output_tokens,
                        effective_completion_tokens,
                    )
                    raise LLMCompletionTruncatedError(
                        "The AI completion was truncated before finishing valid JSON",
                        provider=self.name,
                        model=self.model,
                        finish_reason=last_finish_reason,
                        strategy=strategy,
                        max_completion_tokens=effective_completion_tokens,
                        usage=last_usage,
                    )

                if not last_content or not str(last_content).strip():
                    raise AIResponseValidationError("The AI provider returned an empty response")
                return _parse_json_content(last_content), last_usage, last_finish_reason
            except RateLimitError as exc:
                failure = _failure(exc, provider=self.name, model=self.model)
                wait = failure.retry_after
                if (
                    attempt < self.settings.llm_max_retries
                    and not is_daily_quota(failure.category)
                    and is_rate_limit(failure.category)
                    and wait is not None
                    and wait <= _MAX_INLINE_RATE_LIMIT_WAIT
                ):
                    await asyncio.sleep(wait)
                    logger.info("Retrying Groq request after a short rate limit")
                    continue
                raise failure from exc
            except BadRequestError as exc:
                failure = _failure(exc, provider=self.name, model=self.model)
                if is_truncation_error_message(failure.message):
                    raise LLMCompletionTruncatedError(
                        failure.message,
                        provider=self.name,
                        model=self.model,
                        finish_reason="length",
                        strategy=strategy,
                        max_completion_tokens=effective_completion_tokens,
                    ) from exc
                raise failure from exc
            except AuthenticationError as exc:
                raise _failure(exc, provider=self.name, model=self.model) from exc
            except LLMCompletionTruncatedError:
                raise
            except AIResponseValidationError:
                raise
            except json.JSONDecodeError as exc:
                last_error = exc
                if is_json_truncation_syntax(last_content, exc):
                    raise LLMCompletionTruncatedError(
                        "The AI completion returned incomplete JSON consistent with truncation",
                        provider=self.name,
                        model=self.model,
                        finish_reason=last_finish_reason,
                        strategy=strategy,
                        max_completion_tokens=effective_completion_tokens,
                        usage=last_usage,
                    ) from exc
                if attempt < self.settings.llm_max_retries:
                    repaired_messages = [
                        *messages,
                        {
                            "role": "user",
                            "content": (
                                "Your previous response was not valid JSON. Return ONLY one "
                                "valid JSON object matching the schema with no surrounding prose."
                            ),
                        },
                    ]
                    retry_plan = calculate_completion_budget(
                        provider_name=self.name,
                        model=self.model,
                        system_prompt=prompt,
                        messages=repaired_messages,
                        desired_max_completion_tokens=base_completion_tokens,
                        schema=schema if strategy == "json_schema" else None,
                        strategy=strategy,
                        reasoning_effort=effective_reasoning,
                        settings=self.settings,
                    )
                    if retry_plan.fits:
                        current_messages = repaired_messages
                        effective_completion_tokens = retry_plan.completion_tokens
                        await asyncio.sleep(_backoff(attempt))
                        continue
                logger.warning("Groq returned malformed JSON after retries")
                raise AIResponseValidationError(
                    "The AI provider returned an invalid response"
                ) from exc
            except Exception as exc:
                last_error = exc
                failure = _failure(exc, provider=self.name, model=self.model)
                transient = failure.category in {
                    LLMErrorCategory.SERVER,
                    LLMErrorCategory.TIMEOUT,
                    LLMErrorCategory.NETWORK,
                }
                if transient and attempt < self.settings.llm_max_retries:
                    logger.info("Retrying Groq request after %s", failure.category.value)
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise failure from exc

        logger.warning("Groq request exhausted retries: %s", type(last_error).__name__)
        raise LLMProviderError("The AI provider is unavailable")


__all__ = ["GroqProvider", "to_strict_json_schema"]
