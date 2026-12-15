"""Shared LLM types used by every provider and by research orchestration."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TokenUsage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)


class LLMCompletion(BaseModel):
    """Validated structured output plus provider metadata."""

    model_config = ConfigDict(extra="forbid")

    data: dict[str, Any]
    provider: str
    model: str
    usage: TokenUsage = Field(default_factory=TokenUsage)
    estimated_cost: float | None = None
    finish_reason: str | None = None

    @property
    def total_tokens(self) -> int:
        return self.usage.total_tokens or (self.usage.input_tokens + self.usage.output_tokens)


def estimate_cost(
    usage: TokenUsage,
    *,
    input_cost_per_million: float | None,
    output_cost_per_million: float | None,
) -> float | None:
    """Estimate USD cost from per-million token pricing when it is known."""
    if input_cost_per_million is None or output_cost_per_million is None:
        return None
    cost = (
        usage.input_tokens * input_cost_per_million + usage.output_tokens * output_cost_per_million
    ) / 1_000_000
    return round(cost, 6)
