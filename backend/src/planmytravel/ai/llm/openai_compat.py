"""OpenAI-compatible fallback LLM provider.

The fallback is intentionally independent from Groq: it uses its own API key,
base URL and model, so an exhausted Groq quota does not block research. Any
provider that exposes an OpenAI-style ``/chat/completions`` endpoint can be used
(OpenAI, OpenRouter, Together, Fireworks and similar services).
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from planmytravel.ai.llm.budget import calculate_completion_budget
from planmytravel.ai.llm.errors import (
    LLMCompletionTruncatedError,
    LLMErrorCategory,
    LLMProviderFailure,
    classify_rate_limit_message,
    is_daily_quota,
    is_json_truncation_syntax,
    is_rate_limit,
    is_truncation_finish_reason,
    retry_after_from_message,
    retry_after_seconds,
)
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage, estimate_cost
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError

logger = logging.getLogger(__name__)

_MAX_INLINE_RATE_LIMIT_WAIT = 10.0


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


def _backoff(attempt: int, *, base: float = 1.0, cap: float = 8.0) -> float:
    delay = min(cap, base * (2**attempt))
    return delay + random.uniform(0, min(1.0, delay / 2))


class OpenAICompatibleProvider:
    """Fallback chat-completions provider configured entirely from settings."""

    def __init__(
        self,
        settings: Settings,
        *,
        provider_name: str,
        base_url: str,
        api_key: str,
        model: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.name = provider_name
        self.model = model
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=settings.llm_timeout)
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def health_check(self) -> bool:
        return bool(self._api_key and self._base_url and self.model)

    def validate_configuration(self) -> list[str]:
        issues: list[str] = []
        if not self._api_key:
            issues.append("FALLBACK_LLM_API_KEY is missing")
        if not self._base_url:
            issues.append("FALLBACK_LLM_BASE_URL is missing")
        if not self.model:
            issues.append("FALLBACK_LLM_MODEL is missing")
        if not self.name:
            issues.append("FALLBACK_LLM_PROVIDER is missing")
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
        schema_text = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        prompt = (
            f"{system_prompt}\n\nReturn only a JSON object matching this JSON schema "
            f"(schema name: {schema_name}):\n{schema_text}"
        )
        desired_tokens = max_completion_tokens or self.settings.llm_max_completion_tokens
        budget_plan = calculate_completion_budget(
            provider_name=self.name,
            model=self.model,
            system_prompt=prompt,
            messages=messages,
            desired_max_completion_tokens=desired_tokens,
            schema=None,
            strategy="plain",
            reasoning_effort=reasoning_effort,
            settings=self.settings,
        )
        if not budget_plan.fits:
            raise LLMProviderFailure(
                f"Fallback request exceeds token budget: {budget_plan.reason}",
                provider=self.name,
                model=self.model,
                category=LLMErrorCategory.BAD_REQUEST,
            )

        effective_max_tokens = budget_plan.completion_tokens
        current_messages = list(messages)
        last_error: Exception | None = None
        for attempt in range(self.settings.llm_max_retries + 1):
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": prompt}, *current_messages],
                "temperature": self.settings.llm_temperature,
                "max_tokens": effective_max_tokens,
            }
            last_content: str = ""
            last_finish_reason: str | None = None
            last_usage = TokenUsage()
            try:
                response = await self._client.post(
                    f"{self._base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                if response.status_code >= 400:
                    self._raise_for_status(response)
                data = response.json()
                choice = (data.get("choices") or [{}])[0]
                last_finish_reason = choice.get("finish_reason")
                last_usage = self._usage(data.get("usage"))
                last_content = (choice.get("message", {}).get("content") or "").strip()

                if is_truncation_finish_reason(last_finish_reason):
                    raise LLMCompletionTruncatedError(
                        "The fallback AI completion was truncated before finishing valid JSON",
                        provider=self.name,
                        model=self.model,
                        finish_reason=last_finish_reason,
                        strategy="plain",
                        max_completion_tokens=effective_max_tokens,
                        usage=last_usage,
                    )

                if not last_content:
                    raise AIResponseValidationError("The AI provider returned an empty response")
                return LLMCompletion(
                    data=_parse_json_content(last_content),
                    provider=self.name,
                    model=self.model,
                    usage=last_usage,
                    estimated_cost=estimate_cost(
                        last_usage,
                        input_cost_per_million=self.settings.fallback_llm_input_cost_per_million,
                        output_cost_per_million=self.settings.fallback_llm_output_cost_per_million,
                    ),
                    finish_reason=last_finish_reason,
                )
            except LLMCompletionTruncatedError:
                raise
            except LLMProviderFailure as exc:
                last_error = exc
                wait = exc.retry_after
                if (
                    attempt < self.settings.llm_max_retries
                    and is_rate_limit(exc.category)
                    and not is_daily_quota(exc.category)
                    and wait is not None
                    and wait <= _MAX_INLINE_RATE_LIMIT_WAIT
                ):
                    await asyncio.sleep(wait)
                    continue
                if attempt < self.settings.llm_max_retries and exc.category in {
                    LLMErrorCategory.SERVER,
                    LLMErrorCategory.NETWORK,
                    LLMErrorCategory.TIMEOUT,
                }:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise
            except AIResponseValidationError:
                raise
            except (TimeoutError, httpx.TimeoutException) as exc:
                last_error = exc
                failure = LLMProviderFailure(
                    "The fallback AI provider timed out",
                    provider=self.name,
                    model=self.model,
                    category=LLMErrorCategory.TIMEOUT,
                )
                if attempt < self.settings.llm_max_retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise failure from exc
            except (httpx.HTTPError, json.JSONDecodeError) as exc:
                last_error = exc
                if isinstance(exc, json.JSONDecodeError):
                    if is_json_truncation_syntax(last_content, exc):
                        raise LLMCompletionTruncatedError(
                            "The fallback AI completion returned incomplete JSON consistent with "
                            "truncation",
                            provider=self.name,
                            model=self.model,
                            finish_reason=last_finish_reason,
                            strategy="plain",
                            max_completion_tokens=effective_max_tokens,
                            usage=last_usage,
                        ) from exc
                    if attempt < self.settings.llm_max_retries:
                        current_messages = [
                            *messages,
                            {
                                "role": "user",
                                "content": (
                                    "Your previous response was not valid JSON. Return ONLY one "
                                    "valid JSON object matching the schema with no surrounding "
                                    "prose."
                                ),
                            },
                        ]
                        await asyncio.sleep(_backoff(attempt))
                        continue
                    raise AIResponseValidationError(
                        "The AI provider returned an invalid response"
                    ) from exc
                failure = LLMProviderFailure(
                    "The fallback AI provider is unreachable",
                    provider=self.name,
                    model=self.model,
                    category=LLMErrorCategory.NETWORK,
                )
                if attempt < self.settings.llm_max_retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise failure from exc

        logger.warning("Fallback provider exhausted retries: %s", type(last_error).__name__)
        raise LLMProviderFailure(
            "The fallback AI provider is unavailable",
            provider=self.name,
            model=self.model,
            category=LLMErrorCategory.UNKNOWN,
        )

    async def stream_text(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        max_completion_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system_prompt}, *messages],
            "temperature": (
                temperature if temperature is not None else self.settings.llm_temperature
            ),
            "max_tokens": max_completion_tokens or self.settings.llm_max_completion_tokens,
            "stream": True,
        }
        try:
            async with self._client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    self._raise_for_status(response)
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line.removeprefix("data:").strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk_data = json.loads(data_str)
                        choices = chunk_data.get("choices", [])
                        if choices:
                            delta = choices[0].get("delta", {})
                            content = delta.get("content")
                            if content:
                                yield content
                    except json.JSONDecodeError:
                        continue
        except LLMProviderFailure:
            raise
        except Exception as exc:
            raise LLMProviderFailure(
                str(exc),
                provider=self.name,
                model=self.model,
                category=LLMErrorCategory.NETWORK,
            ) from exc

    def _raise_for_status(self, response: httpx.Response) -> None:
        status_code = response.status_code
        headers = dict(response.headers)
        message = self._error_message(response)
        if status_code in {401, 403}:
            category = LLMErrorCategory.AUTH
        elif status_code == 429:
            category = classify_rate_limit_message(message)
        elif status_code in {408, 504}:
            category = LLMErrorCategory.TIMEOUT
        elif status_code >= 500:
            category = LLMErrorCategory.SERVER
        elif 400 <= status_code < 500:
            category = LLMErrorCategory.BAD_REQUEST
        else:
            category = LLMErrorCategory.UNKNOWN
        retry_after = retry_after_seconds(headers)
        if retry_after is None:
            retry_after = retry_after_from_message(message)
        raise LLMProviderFailure(
            message,
            provider=self.name,
            model=self.model,
            category=category,
            retry_after=retry_after,
            status_code=status_code,
        )

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            body = response.json()
        except (ValueError, json.JSONDecodeError):
            return response.text[:500] or f"HTTP {response.status_code}"
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                return str(error.get("message") or error)
            if error:
                return str(error)
            return str(body)[:500]
        return response.text[:500] or f"HTTP {response.status_code}"

    @staticmethod
    def _usage(raw: Any) -> TokenUsage:
        if not isinstance(raw, dict):
            return TokenUsage()
        input_tokens = int(raw.get("prompt_tokens") or 0)
        output_tokens = int(raw.get("completion_tokens") or 0)
        total_tokens = int(raw.get("total_tokens") or input_tokens + output_tokens)
        details = raw.get("completion_tokens_details")
        reasoning_tokens = (
            int(details.get("reasoning_tokens") or 0) if isinstance(details, dict) else 0
        )
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            reasoning_tokens=reasoning_tokens,
        )


__all__ = ["OpenAICompatibleProvider"]
