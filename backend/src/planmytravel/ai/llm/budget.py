"""Conservative token estimation and completion-budget planning.

Avoids simplistic ``len(text) / 3.5`` heuristics that undercount JSON structure,
URLs, and non-ASCII characters, and enforces provider/model request ceilings
(such as Groq's 8,000 TPM on-demand limit for ``openai/gpt-oss-120b``) plus
reasoning-token reserves without ever forcing a floor above available headroom.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.core.config import Settings

_TOKEN_CHUNK_RE = re.compile(r"[A-Za-z0-9_]+|\s+|[^\w\s]", re.UNICODE)

_REASONING_MODEL_MARKERS = ("gpt-oss", "deepseek-r1", "qwq", "qwen3")
_REASONING_RESERVES = {
    "none": 0,
    "minimal": 0,
    "low": 400,
    "medium": 850,
    "high": 1400,
}

# JSON Schema strict mode compiles into structured-output constraints outside the
# chat messages array, whereas json_object/plain injects schema instructions as
# plain text inside the system prompt (1.0x).
_JSON_SCHEMA_INPUT_WEIGHT = 0.40
_MESSAGE_FRAMING_TOKENS = 4
_REQUEST_PRIMER_AND_WRAPPER_TOKENS = 35
_JSON_SCHEMA_WRAPPER_TOKENS = 24


@dataclass(frozen=True)
class ModelTokenConstraints:
    """Provider/model token limits and reasoning-token characteristics."""

    context_window: int
    request_token_budget: int | None
    max_completion_tokens: int
    safety_margin_tokens: int
    supports_reasoning_tokens: bool = False

    def reasoning_reserve_tokens(self, reasoning_effort: str | None) -> int:
        if not self.supports_reasoning_tokens:
            return 0
        key = (reasoning_effort or "low").strip().lower()
        return _REASONING_RESERVES.get(key, 400)


@dataclass(frozen=True)
class CompletionBudgetPlan:
    """Calculated token budget for a single completion request."""

    estimated_input_tokens: int
    completion_tokens: int
    reasoning_reserve_tokens: int
    visible_output_tokens: int
    request_token_budget: int
    safety_margin_tokens: int
    fits: bool
    reason: str | None = None


def resolve_effective_provider(
    provider: Any,
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Resolve the underlying provider name/model when called through an LLMRouter."""
    primary = getattr(provider, "primary", None)
    fallback = getattr(provider, "fallback", None)
    is_cooling = getattr(provider, "_is_cooling", None)
    if primary is not None:
        if callable(is_cooling) and is_cooling(primary) and fallback is not None:
            return str(getattr(fallback, "name", "unknown")), str(getattr(fallback, "model", ""))
        return str(getattr(primary, "name", "unknown")), str(getattr(primary, "model", ""))
    name = str(getattr(provider, "name", "unknown") or "unknown")
    if name.lower() == "router" and settings is not None:
        name = settings.llm_provider
    model = str(getattr(provider, "model", "") or "")
    return name, model


def get_model_constraints(
    provider_name: str,
    model: str,
    settings: Settings | None = None,
) -> ModelTokenConstraints:
    """Return conservative token constraints for the configured provider and model."""
    provider_low = (provider_name or "").strip().lower()
    model_low = (model or "").strip().lower()
    is_reasoning = any(marker in model_low for marker in _REASONING_MODEL_MARKERS)

    if provider_low == "groq":
        raw_budget = getattr(settings, "groq_request_token_budget", 8000) if settings else 8000
        budget = int(raw_budget) if raw_budget is not None else 8000
        safety = min(300, max(64, int(budget * 0.04)))
        return ModelTokenConstraints(
            context_window=131_072,
            request_token_budget=budget,
            max_completion_tokens=4096,
            safety_margin_tokens=safety,
            supports_reasoning_tokens=is_reasoning,
        )

    return ModelTokenConstraints(
        context_window=32_768,
        request_token_budget=None,
        max_completion_tokens=4096,
        safety_margin_tokens=200,
        supports_reasoning_tokens=is_reasoning,
    )


def estimate_text_tokens(text: str | None) -> int:
    """Conservatively estimate BPE tokens for English, JSON, URLs, and non-ASCII text.

    Pure-Python estimator with a 10% safety buffer and a ``len / 3.0`` floor for
    non-trivial payloads so dense JSON keys/punctuation are never undercounted.
    """
    if not text:
        return 0

    structural = 0.0
    for match in _TOKEN_CHUNK_RE.finditer(text):
        chunk = match.group(0)
        first = chunk[0]
        if first.isspace():
            structural += chunk.count("\n") * 0.5 + (len(chunk) // 4)
        elif first.isalnum() or first == "_":
            structural += 1.0 if len(chunk) <= 4 else math.ceil(len(chunk) / 3.4)
        else:
            non_ascii = sum(1 for ch in chunk if ord(ch) > 127)
            ascii_punct = len(chunk) - non_ascii
            structural += non_ascii * 1.5 + ascii_punct * 0.70

    buffered = math.ceil(structural * 1.10)
    if len(text) >= 12:
        return max(1, buffered, math.ceil(len(text) / 3.0))
    return max(1, buffered)


def estimate_chat_request_tokens(
    *,
    system_prompt: str,
    messages: Sequence[dict[str, str]],
    schema: dict[str, Any] | None = None,
    strategy: str = "json_schema",
) -> int:
    """Estimate input tokens including system prompt, user/assistant messages,
    chat-message framing overhead, and strict schema overhead when applicable."""
    total = _REQUEST_PRIMER_AND_WRAPPER_TOKENS
    total += _MESSAGE_FRAMING_TOKENS + estimate_text_tokens(system_prompt)
    for msg in messages:
        role = str(msg.get("role") or "")
        content = str(msg.get("content") or "")
        total += (
            _MESSAGE_FRAMING_TOKENS + estimate_text_tokens(role) + estimate_text_tokens(content)
        )

    if schema is not None and strategy == "json_schema":
        schema_json = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        total += _JSON_SCHEMA_WRAPPER_TOKENS + math.ceil(
            estimate_text_tokens(schema_json) * _JSON_SCHEMA_INPUT_WEIGHT
        )
    return total


def calculate_completion_budget(
    *,
    provider_name: str,
    model: str,
    system_prompt: str,
    messages: Sequence[dict[str, str]],
    desired_max_completion_tokens: int,
    schema: dict[str, Any] | None = None,
    strategy: str = "json_schema",
    reasoning_effort: str | None = "low",
    settings: Settings | None = None,
    min_visible_tokens: int = 64,
) -> CompletionBudgetPlan:
    """Compute a safe ``max_completion_tokens`` inside the provider's request ceiling.

    Never raises a minimum floor above available headroom. Accounts for reasoning
    tokens sharing ``max_completion_tokens`` on reasoning-capable models.
    """
    constraints = get_model_constraints(provider_name, model, settings)
    request_budget = (
        min(constraints.context_window, constraints.request_token_budget)
        if constraints.request_token_budget is not None
        else constraints.context_window
    )
    effective_ceiling = max(0, request_budget - constraints.safety_margin_tokens)
    estimated_input = estimate_chat_request_tokens(
        system_prompt=system_prompt,
        messages=messages,
        schema=schema,
        strategy=strategy,
    )
    available = effective_ceiling - estimated_input

    desired = max(1, int(desired_max_completion_tokens))
    required_visible = max(0, int(min_visible_tokens))
    nominal_reasoning = constraints.reasoning_reserve_tokens(reasoning_effort)

    if available <= 0:
        return CompletionBudgetPlan(
            estimated_input_tokens=estimated_input,
            completion_tokens=0,
            reasoning_reserve_tokens=nominal_reasoning,
            visible_output_tokens=0,
            request_token_budget=request_budget,
            safety_margin_tokens=constraints.safety_margin_tokens,
            fits=False,
            reason=(
                f"estimated input ({estimated_input} tokens) leaves {available} completion tokens "
                f"for budget {request_budget}"
            ),
        )

    completion_tokens = min(desired, available, constraints.max_completion_tokens)
    if nominal_reasoning > 0:
        applied_reasoning = (
            nominal_reasoning
            if completion_tokens > nominal_reasoning
            else int(completion_tokens * 0.35)
        )
    else:
        applied_reasoning = 0
    visible_output_tokens = max(0, completion_tokens - applied_reasoning)

    if visible_output_tokens < required_visible:
        return CompletionBudgetPlan(
            estimated_input_tokens=estimated_input,
            completion_tokens=0,
            reasoning_reserve_tokens=nominal_reasoning,
            visible_output_tokens=0,
            request_token_budget=request_budget,
            safety_margin_tokens=constraints.safety_margin_tokens,
            fits=False,
            reason=(
                f"completion budget ({completion_tokens} tokens) leaves {visible_output_tokens} "
                f"visible output tokens after {applied_reasoning} reasoning reserve, below "
                f"minimum required ({required_visible})"
            ),
        )

    return CompletionBudgetPlan(
        estimated_input_tokens=estimated_input,
        completion_tokens=completion_tokens,
        reasoning_reserve_tokens=applied_reasoning,
        visible_output_tokens=visible_output_tokens,
        request_token_budget=request_budget,
        safety_margin_tokens=constraints.safety_margin_tokens,
        fits=True,
        reason=None,
    )


def prepare_budgeted_research_prompt(
    *,
    provider_name: str,
    model: str,
    settings: Settings | None,
    initial_cap: int,
    compaction_caps: Sequence[int],
    build_prompts: Callable[[int], tuple[str, list[dict[str, str]]]],
    schema: dict[str, Any],
    desired_max_completion_tokens: int,
    reasoning_effort: str | None,
    min_target_visible_tokens: int = 800,
    operation: str = "research",
) -> tuple[str, list[dict[str, str]], CompletionBudgetPlan]:
    """Iteratively compact findings caps until prompt + completion fits safely in budget."""
    caps: list[int] = []
    for cap in (initial_cap, *compaction_caps):
        bounded = min(initial_cap, cap)
        if bounded > 0 and bounded not in caps:
            caps.append(bounded)

    best_prompts: tuple[str, list[dict[str, str]]] | None = None
    best_plan: CompletionBudgetPlan | None = None

    for cap in caps:
        system_prompt, messages = build_prompts(cap)
        plan = calculate_completion_budget(
            provider_name=provider_name,
            model=model,
            system_prompt=system_prompt,
            messages=messages,
            desired_max_completion_tokens=desired_max_completion_tokens,
            schema=schema,
            strategy="json_schema",
            reasoning_effort=reasoning_effort,
            settings=settings,
        )
        best_prompts = (system_prompt, messages)
        best_plan = plan
        if plan.fits and plan.visible_output_tokens >= min_target_visible_tokens:
            return system_prompt, messages, plan

    assert best_prompts is not None and best_plan is not None
    if best_plan.fits:
        return best_prompts[0], best_prompts[1], best_plan

    raise LLMProviderFailure(
        f"{operation} request exceeds model token budget: {best_plan.reason}",
        provider=provider_name,
        model=model,
        category=LLMErrorCategory.BAD_REQUEST,
    )


__all__ = [
    "CompletionBudgetPlan",
    "ModelTokenConstraints",
    "calculate_completion_budget",
    "estimate_chat_request_tokens",
    "estimate_text_tokens",
    "get_model_constraints",
    "prepare_budgeted_research_prompt",
    "resolve_effective_provider",
]
