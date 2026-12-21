"""Intent classification and natural-language preference extraction."""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from planmytravel.ai.graph.state import (
    AssistantIntent,
    AttractionStateTarget,
    ConversationalAnalysis,
    ResearchCategoryTarget,
)
from planmytravel.ai.llm.base import LLMProvider
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    AIResponseValidationError,
    LLMProviderError,
)
from planmytravel.schemas.requirements import RequirementUpdate, TripRequirements
from planmytravel.services import requirements as req_service

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "conversational_router.md"
MAX_HISTORY_MESSAGES = 14

_UNSUPPORTED_RE = re.compile(
    r"\b(?:book (?:my |the )?(?:flight|hotel|tickets?)|charge my card|"
    r"pay for|make (?:a )?payment|checkout now|process payment|refund)\b",
    re.IGNORECASE,
)

_RESEARCH_EXPLICIT_RE = re.compile(
    r"\b(?:find|search|look up|fetch|refresh|rerun|re-run|retry|re-?research|"
    r"check)\b[^.!?]*\b(?:hotels?|stays?|accommodation|flights?|trains?|"
    r"transport(?:ation)?|attractions?|places|prices?|research|again|now)\b"
    r"|\b(?:start|begin|run)\s+(?:the\s+)?research\b",
    re.IGNORECASE,
)

_PREFERENCE_CUE_RE = re.compile(
    r"\b(?:i(?:'d| would)?\s+prefer|prefer|i\s+(?:don't|do not|dislike|hate|love|want|like)|"
    r"can we focus|focus more on|let'?s reduce|reduce|lower|cheaper|"
    r"near (?:the )?(?:city )?cent(?:re|er)|fewer activities|less rushed|"
    r"relaxed|laid[-\s]?back|avoid\s+(?:crowds?|crowded|long distances?|"
    r"travelling long|traveling long))\b",
    re.IGNORECASE,
)

_ITINERARY_GENERATION_RE = re.compile(
    r"\b(?:generate|build|create|make|prepare)\b[^.!?]*\b(?:itinerary|schedule|day[\s-]?by[\s-]?day)\b",
    re.IGNORECASE,
)

_ITINERARY_SPECIFIC_RE = re.compile(
    r"\b(?:day\s*\d+|itinerary|schedule|reschedule|reorder|"
    r"swap\s+\w+|move\s+\w+\s+to\s+day|remove\s+\w+\s+from\s+day|"
    r"add\s+\w+\s+to\s+day)\b",
    re.IGNORECASE,
)

_ATTRACTION_ACTION_RE = re.compile(
    r"\b(?:must[\s-]visit|exclude|remove|drop|add|select|include)\b[^.!?]*\b(?:attraction|spot|place|museum|fort|beach|temple|palace|park|market)\b"
    r"|\bmark\s+.+\s+as\s+(?:must[\s-]visit|excluded|selected)\b",
    re.IGNORECASE,
)

_BUDGET_QUESTION_RE = re.compile(
    r"(?:\b(?:what(?:'s| is)|how much|am i|are we|breakdown|estimate|total cost)\b[^.!?]*"
    r"\b(?:budget|cost|spend|spending|price|accommodation total|hotel cost)\b"
    r"|\b(?:within budget|over budget|under budget)\b)",
    re.IGNORECASE,
)

_GENERIC_AMBIGUOUS_RE = re.compile(
    r"^(?:change (?:something|my trip|it|this)|update (?:my trip|something)|"
    r"make it better|adjust (?:it|something)|modify (?:something|trip)|"
    r"make it cheaper|cheaper please)[.!?]*$",
    re.IGNORECASE,
)

_INTEREST_KEYWORDS = (
    "history",
    "architecture",
    "local food",
    "food",
    "cuisine",
    "culture",
    "art",
    "museums",
    "nature",
    "beaches",
    "shopping",
    "nightlife",
    "adventure",
    "photography",
    "temples",
    "heritage",
    "street food",
)


@lru_cache
def _load_router_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def _detect_research_category(text: str) -> ResearchCategoryTarget:
    lower = text.lower()
    if any(word in lower for word in ("hotel", "stay", "accommodation", "resort", "hostel")):
        return "accommodation"
    if any(word in lower for word in ("flight", "airline", "airfare")):
        return "flights"
    if any(word in lower for word in ("train", "rail")):
        return "trains"
    if any(word in lower for word in ("transport", "transfer", "bus", "commute")):
        return "transportation"
    if any(word in lower for word in ("attraction", "sight", "things to do", "places")):
        return "attractions"
    if any(word in lower for word in ("budget", "price", "pricing", "cost")):
        return "pricing"
    if any(word in lower for word in ("visa", "weather", "practical", "safety", "packing")):
        return "practical_info"
    return "full"


def _merge_interest_items(existing: list[str] | None, additions: list[str]) -> list[str]:
    merged: list[str] = list(existing or [])
    seen = {item.strip().lower() for item in merged}
    for item in additions:
        norm = item.strip().lower()
        if norm and norm not in seen:
            merged.append(item.strip())
            seen.add(norm)
    return merged


def _merge_special_items(existing: list[str] | None, additions: list[str]) -> list[str]:
    return _merge_interest_items(existing, additions)


def deterministic_classify_and_extract(
    user_text: str,
    *,
    current: TripRequirements,
    has_active_research: bool,
    has_active_itinerary: bool,
) -> ConversationalAnalysis:
    """Fallback deterministic intent classifier and NL preference extractor."""
    text = (user_text or "").strip()
    lower = text.lower()

    if _UNSUPPORTED_RE.search(text):
        return ConversationalAnalysis(
            intent=AssistantIntent.UNSUPPORTED,
            reply=(
                "I can't book flights or hotels directly or process payments. "
                "I can update your trip details, find options with external booking links, "
                "or adjust your itinerary."
            ),
        )

    if _GENERIC_AMBIGUOUS_RE.match(lower):
        question = (
            "Which part of your trip would you like to adjust — your dates, "
            "accommodation budget/tier, travel pace, or attractions?"
        )
        if "cheaper" in lower:
            question = (
                "Would you like me to lower your overall trip budget or look for "
                "more budget-friendly hotels specifically?"
            )
        return ConversationalAnalysis(
            intent=AssistantIntent.CLARIFICATION_NEEDED,
            clarification_question=question,
            reply=question,
        )

    if _BUDGET_QUESTION_RE.search(text) and not _PREFERENCE_CUE_RE.search(text):
        return ConversationalAnalysis(
            intent=AssistantIntent.BUDGET_QUESTION,
            reply="Let me check your current budget details.",
        )

    # Explicit research actions ("Find cheaper hotels now", "Refresh research")
    is_explicit_now = bool(
        re.search(r"\b(?:now|again|refresh|retry|re-?run|re-?research|start research)\b", lower)
    )
    if _RESEARCH_EXPLICIT_RE.search(text) and (
        is_explicit_now or not _PREFERENCE_CUE_RE.search(text)
    ):
        return ConversationalAnalysis(
            intent=AssistantIntent.RESEARCH_REQUEST,
            target_research_category=_detect_research_category(text),
            reply="Starting that research update for your trip.",
        )

    # Specific attraction selection vs general preference ("don't like crowded tourist attractions")
    if (
        has_active_research
        and _ATTRACTION_ACTION_RE.search(text)
        and "don't like crowded" not in lower
        and "do not like crowded" not in lower
    ):
        state: AttractionStateTarget = (
            "excluded"
            if re.search(r"\b(?:exclude|remove|drop|skip)\b", lower)
            else "must_visit"
            if re.search(r"\b(?:must[\s-]visit|prioritise|prioritize)\b", lower)
            else "selected"
        )
        return ConversationalAnalysis(
            intent=AssistantIntent.ATTRACTION_SELECTION,
            attraction_name=text,
            attraction_state=state,
            reply="Updating your attraction selection.",
        )

    # Explicit itinerary generation when requested conversationally
    if _ITINERARY_GENERATION_RE.search(text) and not re.search(
        r"\b(?:edit|change|swap|move|remove|add|reorder|modify)\b", lower
    ):
        return ConversationalAnalysis(
            intent=AssistantIntent.ITINERARY_GENERATION,
            reply="Starting itinerary generation for your trip.",
        )

    # Explicit itinerary modification when an itinerary exists
    if has_active_itinerary and _ITINERARY_SPECIFIC_RE.search(text):
        return ConversationalAnalysis(
            intent=AssistantIntent.ITINERARY_MODIFICATION,
            reply="Preparing an itinerary edit preview.",
        )

    # Natural-language preference and budget/stay extraction
    patch_data: dict[str, Any] = {}
    special_additions: list[str] = []
    interest_additions: list[str] = []
    is_budget_or_stay = False

    if any(
        phrase in lower
        for phrase in (
            "relaxed",
            "laid back",
            "laid-back",
            "slower pace",
            "less rushed",
            "take it easy",
        )
    ):
        patch_data["travel_style"] = "relaxed"

    if any(
        phrase in lower
        for phrase in (
            "fewer activities",
            "less packed",
            "not too packed",
            "light schedule",
        )
    ):
        if "travel_style" not in patch_data:
            patch_data["travel_style"] = "relaxed"
        special_additions.append("fewer activities per day")

    if any(
        phrase in lower
        for phrase in (
            "crowded",
            "avoid crowds",
            "less crowded",
            "quieter",
            "off the beaten path",
        )
    ):
        special_additions.append("avoid crowded tourist attractions")

    if any(
        phrase in lower
        for phrase in (
            "long distances",
            "long travel",
            "less travel",
            "reduce travel between",
            "nearby attractions",
            "minimize travel",
        )
    ):
        special_additions.append("minimize travel distances between attractions")

    for kw in _INTEREST_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", lower):
            interest_additions.append(kw)

    if any(
        phrase in lower
        for phrase in ("city centre", "city center", "central hotel", "central area", "downtown")
    ):
        patch_data["accommodation_preference"] = "city centre"
        is_budget_or_stay = True

    if any(
        phrase in lower
        for phrase in (
            "reduce the hotel budget",
            "lower hotel budget",
            "cheaper hotel",
            "cheaper stay",
            "budget hotel",
            "cheaper accommodation",
            "lower accommodation",
        )
    ):
        existing_stay = (
            patch_data.get("accommodation_preference") or current.accommodation_preference
        )
        if existing_stay and "budget" not in existing_stay.lower():
            patch_data["accommodation_preference"] = f"budget-friendly ({existing_stay})"
        else:
            patch_data["accommodation_preference"] = "budget-friendly"
        is_budget_or_stay = True

    parsed_budget = (
        req_service.parse_budget_text(text)
        if re.search(r"[\d₹$€£¥฿]", text) or req_service.parse_budget_preference(text) is not None
        else None
    )
    if parsed_budget is not None and (
        parsed_budget.amount is not None or parsed_budget.preference is not None
    ):
        patch_data["budget"] = parsed_budget
        is_budget_or_stay = True

    if interest_additions:
        patch_data["interests"] = _merge_interest_items(current.interests, interest_additions)

    if special_additions:
        patch_data["special_requirements"] = _merge_special_items(
            current.special_requirements, special_additions
        )

    if patch_data:
        return ConversationalAnalysis(
            intent=(
                AssistantIntent.BUDGET_OR_STAY_UPDATE
                if is_budget_or_stay
                else AssistantIntent.PREFERENCE_UPDATE
            ),
            requirements_patch=RequirementUpdate(**patch_data),
            reply="Got it — I've noted those trip preferences.",
        )

    return ConversationalAnalysis(
        intent=AssistantIntent.GENERAL_CONVERSATION,
        reply="Let me help with your trip.",
    )


async def classify_and_extract_turn(
    *,
    provider: LLMProvider | None,
    user_text: str,
    requirements: TripRequirements,
    missing_fields: list[str],
    trip_status: str,
    history: list[dict[str, str]],
    has_active_research: bool,
    has_active_itinerary: bool,
) -> tuple[ConversationalAnalysis, dict[str, Any] | None]:
    """Run LLM-backed structured classification/extraction with deterministic fallback."""
    if provider is None:
        return (
            deterministic_classify_and_extract(
                user_text,
                current=requirements,
                has_active_research=has_active_research,
                has_active_itinerary=has_active_itinerary,
            ),
            None,
        )

    system_prompt = (
        _load_router_prompt()
        .replace("__CURRENT_DATE__", date.today().isoformat())
        .replace("__TRIP_STATUS__", trip_status)
        .replace("__HAS_ACTIVE_RESEARCH__", "yes" if has_active_research else "no")
        .replace("__HAS_ACTIVE_ITINERARY__", "yes" if has_active_itinerary else "no")
        .replace("__MISSING_FIELDS__", json.dumps(missing_fields))
        .replace(
            "__CURRENT_REQUIREMENTS__",
            json.dumps(requirements.model_dump(mode="json"), ensure_ascii=False, indent=2),
        )
    )
    trimmed_history = history[-MAX_HISTORY_MESSAGES:]

    try:
        completion = await provider.complete_json(
            system_prompt=system_prompt,
            messages=trimmed_history,
            schema=ConversationalAnalysis.model_json_schema(),
            schema_name="conversational_turn_analysis",
            operation="conversational_orchestration",
        )
        analysis = ConversationalAnalysis.model_validate(completion.data)
        return analysis, None
    except AIProviderNotConfiguredError as exc:
        notice = {"code": exc.code, "message": exc.message}
    except LLMProviderError as exc:
        notice = {
            "code": getattr(exc, "public_code", "ai_provider_unavailable"),
            "message": getattr(
                exc,
                "public_message",
                "The AI assistant is temporarily unavailable. Please try again shortly.",
            ),
        }
    except (AIResponseValidationError, ValidationError):
        notice = {
            "code": "ai_response_failed",
            "message": "The AI assistant returned an unexpected response. Please try again.",
        }

    fallback = deterministic_classify_and_extract(
        user_text,
        current=requirements,
        has_active_research=has_active_research,
        has_active_itinerary=has_active_itinerary,
    )
    return fallback, notice
