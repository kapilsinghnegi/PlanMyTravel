from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from planmytravel.ai.llm.budget import (
    CompletionBudgetPlan,
    ModelTokenConstraints,
    calculate_completion_budget,
    estimate_chat_request_tokens,
    estimate_text_tokens,
    get_model_constraints,
    prepare_budgeted_research_prompt,
    resolve_effective_provider,
)
from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.router import LLMRouter
from planmytravel.core.config import Settings


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
    }
    values.update(overrides)
    return Settings(**values)


# ---------------------------------------------------------------------------
# A. Model constraints & settings validation
# ---------------------------------------------------------------------------


def test_get_model_constraints_groq_defaults_and_configured_budget() -> None:
    default_constraints = get_model_constraints("groq", "openai/gpt-oss-120b")
    assert default_constraints.request_token_budget == 8000
    assert default_constraints.max_completion_tokens == 4096
    assert default_constraints.context_window == 131_072
    assert default_constraints.safety_margin_tokens == 300
    assert default_constraints.supports_reasoning_tokens is True

    custom_settings = make_settings(groq_request_token_budget=16_000)
    custom_constraints = get_model_constraints("groq", "openai/gpt-oss-120b", custom_settings)
    assert custom_constraints.request_token_budget == 16_000
    assert custom_constraints.safety_margin_tokens == 300

    small_settings = make_settings(groq_request_token_budget=1_000)
    small_constraints = get_model_constraints("groq", "openai/gpt-oss-120b", small_settings)
    assert small_constraints.request_token_budget == 1_000
    assert small_constraints.safety_margin_tokens == 64


def test_get_model_constraints_non_groq_and_reasoning_detection() -> None:
    llama_constraints = get_model_constraints("groq", "llama-3.3-70b-versatile")
    assert llama_constraints.supports_reasoning_tokens is False
    assert llama_constraints.reasoning_reserve_tokens("high") == 0

    for reasoning_model in (
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "deepseek-r1-distill-llama-70b",
        "qwen3-32b",
    ):
        rc = get_model_constraints("groq", reasoning_model)
        assert rc.supports_reasoning_tokens is True

    fallback_constraints = get_model_constraints("openrouter", "meta-llama/llama-3.3-70b")
    assert fallback_constraints.request_token_budget is None
    assert fallback_constraints.context_window == 32_768
    assert fallback_constraints.max_completion_tokens == 4096
    assert fallback_constraints.safety_margin_tokens == 200
    assert fallback_constraints.supports_reasoning_tokens is False


def test_settings_rejects_zero_or_negative_groq_request_token_budget() -> None:
    with pytest.raises(ValidationError):
        make_settings(groq_request_token_budget=0)
    with pytest.raises(ValidationError):
        make_settings(groq_request_token_budget=-500)


def test_resolve_effective_provider_handles_router_and_cooling() -> None:
    class _StubProvider:
        def __init__(self, name: str, model: str) -> None:
            self.name = name
            self.model = model

    primary = _StubProvider("groq", "openai/gpt-oss-120b")
    fallback = _StubProvider("openrouter", "openai/gpt-4o-mini")
    router = LLMRouter(make_settings(), primary=primary, fallback=fallback)  # type: ignore[arg-type]

    assert resolve_effective_provider(router) == ("groq", "openai/gpt-oss-120b")
    router._start_cooldown(primary, seconds=60)  # type: ignore[arg-type]
    assert resolve_effective_provider(router) == ("openrouter", "openai/gpt-4o-mini")


# ---------------------------------------------------------------------------
# B. Text token estimation
# ---------------------------------------------------------------------------


def test_estimate_text_tokens_representative_inputs() -> None:
    assert estimate_text_tokens("") == 0
    assert estimate_text_tokens(None) == 0

    short_est = estimate_text_tokens("hi")
    assert short_est > 0

    short_prose = "Visit Tokyo in spring for cherry blossoms."
    long_prose = short_prose * 25
    assert estimate_text_tokens(long_prose) > estimate_text_tokens(short_prose)

    dense_json = json.dumps(
        {
            "attractions": [
                {"name": "Senso-ji", "price": None, "tags": ["temple", "historic"]},
                {"name": "Meiji Shrine", "price": 0, "tags": ["shrine", "park"]},
            ]
        },
        separators=(",", ":"),
    )
    json_est = estimate_text_tokens(dense_json)
    assert json_est >= len(dense_json) // 3

    url_text = (
        "https://www.example.com/search?destination=New+Delhi&checkin=2026-12-20"
        "&checkout=2026-12-27&guests=2&currency=INR"
    )
    assert estimate_text_tokens(url_text) > 10

    unicode_text = "नई दिल्ली से जयपुर यात्रा — ₹15,000, 東京・浅草寺 ¥7,900"
    unicode_est = estimate_text_tokens(unicode_text)
    assert unicode_est > len(unicode_text) // 2

    whitespace_text = "line one\n\n    line two\n\t\tline three\n"
    assert estimate_text_tokens(whitespace_text) > 0


# ---------------------------------------------------------------------------
# C. Chat request estimation
# ---------------------------------------------------------------------------


def test_estimate_chat_request_tokens_accounts_for_messages_and_strategy() -> None:
    base_sys = "You are a travel assistant."
    empty_est = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[],
        schema=None,
        strategy="plain",
    )
    assert empty_est > estimate_text_tokens(base_sys)

    one_msg = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[{"role": "user", "content": "Plan a trip to Jaipur."}],
        schema=None,
        strategy="plain",
    )
    two_msgs = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[
            {"role": "user", "content": "Plan a trip to Jaipur."},
            {"role": "assistant", "content": "Sure, how many days?"},
        ],
        schema=None,
        strategy="plain",
    )
    assert two_msgs > one_msg > empty_est

    schema = {
        "type": "object",
        "properties": {
            "destination": {"type": "string"},
            "days": {"type": "integer"},
            "notes": {"type": "string"},
        },
        "required": ["destination", "days", "notes"],
        "additionalProperties": False,
    }
    with_json_schema = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[{"role": "user", "content": "Plan a trip to Jaipur."}],
        schema=schema,
        strategy="json_schema",
    )
    with_json_object = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[{"role": "user", "content": "Plan a trip to Jaipur."}],
        schema=schema,
        strategy="json_object",
    )
    with_plain = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[{"role": "user", "content": "Plan a trip to Jaipur."}],
        schema=schema,
        strategy="plain",
    )
    assert with_json_schema > one_msg
    assert with_json_object == one_msg
    assert with_plain == one_msg

    empty_schema_est = estimate_chat_request_tokens(
        system_prompt=base_sys,
        messages=[],
        schema={},
        strategy="json_schema",
    )
    assert empty_schema_est >= empty_est


# ---------------------------------------------------------------------------
# D. Completion budget calculations
# ---------------------------------------------------------------------------


def test_calculate_completion_budget_respects_caps_and_headroom() -> None:
    # Normal request fits desired completion tokens
    normal = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Brief prompt.",
        messages=[{"role": "user", "content": "Hello"}],
        desired_max_completion_tokens=2048,
        reasoning_effort="low",
    )
    assert isinstance(normal, CompletionBudgetPlan)
    assert normal.fits is True
    assert normal.completion_tokens == 2048
    assert normal.request_token_budget == 8000
    assert normal.safety_margin_tokens == 300
    assert (
        normal.estimated_input_tokens + normal.completion_tokens
        <= normal.request_token_budget - normal.safety_margin_tokens
    )

    # Desired completion tokens above 4096 are capped by application maximum
    capped = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Brief prompt.",
        messages=[{"role": "user", "content": "Hello"}],
        desired_max_completion_tokens=8000,
        settings=make_settings(groq_request_token_budget=20_000),
    )
    assert capped.fits is True
    assert capped.completion_tokens == 4096

    # Large prompt reduces completion below desired and below old 2400 floor
    large_prompt = "Detailed travel evidence snippet. " * 450
    reduced = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt=large_prompt,
        messages=[{"role": "user", "content": "Summarize"}],
        desired_max_completion_tokens=3400,
        reasoning_effort="low",
    )
    assert reduced.fits is True
    assert 0 < reduced.completion_tokens < 2400
    assert (
        reduced.estimated_input_tokens + reduced.completion_tokens
        <= reduced.request_token_budget - reduced.safety_margin_tokens
    )


def test_calculate_completion_budget_insufficient_headroom_and_boundary_fit() -> None:
    # Oversized prompt cannot fit -> fits=False, 0 completion tokens, no floor forced
    oversized = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="x " * 8000,
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=2048,
        settings=make_settings(groq_request_token_budget=8000),
    )
    assert oversized.fits is False
    assert oversized.completion_tokens == 0
    assert oversized.visible_output_tokens == 0
    assert oversized.reason is not None

    # Very small configured request budget is handled safely without negative values
    tiny = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Longer prompt " * 80,
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=1024,
        settings=make_settings(groq_request_token_budget=512),
    )
    assert tiny.fits is False
    assert tiny.completion_tokens == 0
    assert tiny.visible_output_tokens == 0

    # Exact minimum-required headroom boundary on non-reasoning model (min_required = 64)
    sys_prompt = "Boundary check prompt. " * 60
    input_est = estimate_chat_request_tokens(
        system_prompt=sys_prompt,
        messages=[],
        schema=None,
        strategy="plain",
    )
    # Find exact budget >= 512 where effective_ceiling - input_est == 64
    exact_budget = max(512, input_est + 64 + 64)
    while (exact_budget - min(300, max(64, int(exact_budget * 0.04))) - input_est) != 64:
        diff = (exact_budget - min(300, max(64, int(exact_budget * 0.04))) - input_est) - 64
        exact_budget += -1 if diff > 0 else 1

    boundary_ok = calculate_completion_budget(
        provider_name="groq",
        model="llama-3.3-70b-versatile",
        system_prompt=sys_prompt,
        messages=[],
        desired_max_completion_tokens=200,
        strategy="plain",
        settings=make_settings(groq_request_token_budget=exact_budget),
    )
    assert boundary_ok.fits is True
    assert boundary_ok.completion_tokens == 64

    boundary_fail = calculate_completion_budget(
        provider_name="groq",
        model="llama-3.3-70b-versatile",
        system_prompt=sys_prompt,
        messages=[],
        desired_max_completion_tokens=200,
        strategy="plain",
        settings=make_settings(groq_request_token_budget=exact_budget - 1),
    )
    assert boundary_fail.fits is False
    assert boundary_fail.completion_tokens == 0


# ---------------------------------------------------------------------------
# E. Reasoning-token reservation
# ---------------------------------------------------------------------------


def test_reasoning_token_reservation_across_efforts_and_small_budgets() -> None:
    constraints = ModelTokenConstraints(
        context_window=131_072,
        request_token_budget=8000,
        max_completion_tokens=4096,
        safety_margin_tokens=300,
        supports_reasoning_tokens=True,
    )
    assert constraints.reasoning_reserve_tokens("none") == 0
    assert constraints.reasoning_reserve_tokens("minimal") == 0
    assert constraints.reasoning_reserve_tokens("low") == 400
    assert constraints.reasoning_reserve_tokens("medium") == 850
    assert constraints.reasoning_reserve_tokens("high") == 1400

    low_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=2048,
        reasoning_effort="low",
    )
    med_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=2048,
        reasoning_effort="medium",
    )
    high_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=2048,
        reasoning_effort="high",
    )
    assert low_plan.reasoning_reserve_tokens == 400
    assert med_plan.reasoning_reserve_tokens == 850
    assert high_plan.reasoning_reserve_tokens == 1400
    assert (
        low_plan.visible_output_tokens
        > med_plan.visible_output_tokens
        > high_plan.visible_output_tokens
    )
    assert high_plan.visible_output_tokens == 2048 - 1400

    # Small completion budget (<= nominal 400) uses reduced 35% reservation, never negative
    small_budget = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=200,
        reasoning_effort="low",
    )
    assert small_budget.fits is True
    assert small_budget.completion_tokens == 200
    assert small_budget.reasoning_reserve_tokens == int(200 * 0.35)
    assert small_budget.visible_output_tokens == 200 - int(200 * 0.35)
    assert small_budget.visible_output_tokens > 0


def test_prepare_budgeted_research_prompt_compacts_and_fails_when_impossible() -> None:
    seen_caps: list[int] = []

    def _build(cap: int) -> tuple[str, list[dict[str, str]]]:
        seen_caps.append(cap)
        body = ("word " * ((cap // 5) + 1))[:cap]
        return ("Research: " + body, [{"role": "user", "content": "Go"}])

    sys_prompt, msgs, plan = prepare_budgeted_research_prompt(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        settings=make_settings(groq_request_token_budget=2500),
        initial_cap=6000,
        compaction_caps=(3000, 1500),
        build_prompts=_build,
        schema={"type": "object", "properties": {"a": {"type": "string"}}},
        desired_max_completion_tokens=2000,
        reasoning_effort="low",
        min_target_visible_tokens=1000,
        operation="test_op",
    )
    assert seen_caps == [6000, 3000, 1500]
    assert len(sys_prompt) == len("Research: ") + 1500
    assert msgs == [{"role": "user", "content": "Go"}]
    assert plan.fits is True

    with pytest.raises(LLMProviderFailure) as exc_info:
        prepare_budgeted_research_prompt(
            provider_name="groq",
            model="openai/gpt-oss-120b",
            settings=make_settings(groq_request_token_budget=600),
            initial_cap=4000,
            compaction_caps=(2000,),
            build_prompts=_build,
            schema={"type": "object", "properties": {"a": {"type": "string"}}},
            desired_max_completion_tokens=1000,
            reasoning_effort="low",
            operation="test_op",
        )
    assert exc_info.value.category is LLMErrorCategory.BAD_REQUEST


# ---------------------------------------------------------------------------
# F. Minimum visible-output invariant boundary regressions
# ---------------------------------------------------------------------------


def _budget_for_exact_available(*, system_prompt: str, target_available: int) -> int:
    input_est = estimate_chat_request_tokens(
        system_prompt=system_prompt,
        messages=[],
        schema=None,
        strategy="plain",
    )
    budget = max(512, input_est + target_available + 64)
    while True:
        margin = min(300, max(64, int(budget * 0.04)))
        avail = (budget - margin) - input_est
        if avail == target_available:
            return budget
        budget += 1 if avail < target_available else -1


@pytest.mark.parametrize(
    ("effort", "nominal_reserve"),
    [("low", 400), ("medium", 850), ("high", 1400)],
)
def test_reasoning_minimum_visible_output_boundaries(effort: str, nominal_reserve: int) -> None:
    min_visible = 64

    # 1. Desired completion == min_visible_tokens (64): 35% reserve leaves 42 < 64 -> fits=False
    eq_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=min_visible,
        reasoning_effort=effort,
        min_visible_tokens=min_visible,
    )
    assert eq_plan.fits is False
    assert eq_plan.completion_tokens == 0
    assert eq_plan.visible_output_tokens == 0
    assert eq_plan.reason is not None

    # 2. Desired completion below min_visible_tokens (48 < 64) -> fits=False
    below_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=48,
        reasoning_effort=effort,
        min_visible_tokens=min_visible,
    )
    assert below_plan.fits is False
    assert below_plan.completion_tokens == 0
    assert below_plan.visible_output_tokens == 0
    assert below_plan.reason is not None

    # 3. Desired completion slightly above min_visible (70): 70 - int(70*0.35)=46 < 64 -> False
    slightly_above_plan = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=70,
        reasoning_effort=effort,
        min_visible_tokens=min_visible,
    )
    assert slightly_above_plan.fits is False
    assert slightly_above_plan.completion_tokens == 0
    assert slightly_above_plan.visible_output_tokens == 0

    # Small-budget 35% boundary: 97 - int(97*0.35) = 64 (fits), 96 - int(96*0.35) = 63 (fails)
    small_ok = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=97,
        reasoning_effort=effort,
        min_visible_tokens=min_visible,
    )
    assert small_ok.fits is True
    assert small_ok.visible_output_tokens >= min_visible

    small_fail = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=96,
        reasoning_effort=effort,
        min_visible_tokens=min_visible,
    )
    assert small_fail.fits is False
    assert small_fail.completion_tokens == 0
    assert small_fail.visible_output_tokens == 0

    # 4 & 5. Available completion budget exactly sufficient (nominal_reserve + 64) vs 1 below
    sys_prompt = "Headroom boundary check. " * 40
    exact_budget = _budget_for_exact_available(
        system_prompt=sys_prompt,
        target_available=nominal_reserve + min_visible,
    )
    headroom_ok = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt=sys_prompt,
        messages=[],
        desired_max_completion_tokens=2048,
        strategy="plain",
        reasoning_effort=effort,
        settings=make_settings(groq_request_token_budget=exact_budget),
        min_visible_tokens=min_visible,
    )
    assert headroom_ok.fits is True
    assert headroom_ok.completion_tokens == nominal_reserve + min_visible
    assert headroom_ok.visible_output_tokens == min_visible
    assert (
        headroom_ok.estimated_input_tokens + headroom_ok.completion_tokens
        <= headroom_ok.request_token_budget - headroom_ok.safety_margin_tokens
    )

    headroom_fail = calculate_completion_budget(
        provider_name="groq",
        model="openai/gpt-oss-120b",
        system_prompt=sys_prompt,
        messages=[],
        desired_max_completion_tokens=2048,
        strategy="plain",
        reasoning_effort=effort,
        settings=make_settings(groq_request_token_budget=exact_budget - 1),
        min_visible_tokens=min_visible,
    )
    assert headroom_fail.fits is False
    assert headroom_fail.completion_tokens == 0
    assert headroom_fail.visible_output_tokens == 0
    assert headroom_fail.reason is not None


def test_non_reasoning_model_minimum_visible_output_boundaries() -> None:
    min_visible = 64
    exact_ok = calculate_completion_budget(
        provider_name="groq",
        model="llama-3.3-70b-versatile",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=min_visible,
        min_visible_tokens=min_visible,
    )
    assert exact_ok.fits is True
    assert exact_ok.completion_tokens == min_visible
    assert exact_ok.reasoning_reserve_tokens == 0
    assert exact_ok.visible_output_tokens == min_visible

    below = calculate_completion_budget(
        provider_name="groq",
        model="llama-3.3-70b-versatile",
        system_prompt="Prompt",
        messages=[{"role": "user", "content": "hi"}],
        desired_max_completion_tokens=min_visible - 1,
        min_visible_tokens=min_visible,
    )
    assert below.fits is False
    assert below.completion_tokens == 0
    assert below.visible_output_tokens == 0
    assert below.reason is not None
