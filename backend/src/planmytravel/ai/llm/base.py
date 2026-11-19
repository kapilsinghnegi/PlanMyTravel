"""Provider-agnostic LLM interface."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from planmytravel.ai.llm.types import LLMCompletion


@runtime_checkable
class LLMProvider(Protocol):
    """A structured-output chat completion provider."""

    name: str
    model: str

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
    ) -> LLMCompletion: ...

    def stream_text(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        max_completion_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]: ...

    async def health_check(self) -> bool: ...

    async def aclose(self) -> None: ...


class ConfigurationIssue(Exception):
    """Raised when a provider cannot be used because of missing configuration."""
