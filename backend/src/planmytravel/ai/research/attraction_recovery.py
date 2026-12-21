"""Focused source-backed attraction discovery & recovery synthesis.

Used both when an initial full research synthesis omits verified attractions
and when the user explicitly retries the ``attractions`` research category.
Strict evidence grounding: never fabricates attractions outside retrieved sources.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.budget import (
    prepare_budgeted_research_prompt,
    resolve_effective_provider,
)
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.providers.groq import to_strict_json_schema
from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.findings import (
    format_findings,
    select_relevant_sources_for_findings,
)
from planmytravel.ai.research.synthesis import prune_schema_node
from planmytravel.core.exceptions import AIResponseValidationError
from planmytravel.schemas.research import (
    Attraction,
    DayTripOption,
    LocalExperience,
    ResearchSource,
    RestaurantRecommendation,
)

logger = logging.getLogger(__name__)


class AttractionRecoveryDraft(BaseModel):
    """Focused JSON-schema output strictly for attractions & experiences recovery."""

    model_config = ConfigDict(extra="forbid")

    attractions: list[Attraction] = Field(default_factory=list, max_length=12)
    local_experiences: list[LocalExperience] = Field(default_factory=list, max_length=6)
    day_trips: list[DayTripOption] = Field(default_factory=list, max_length=4)
    restaurants: list[RestaurantRecommendation] = Field(default_factory=list, max_length=6)


_ATTRACTION_RECOVERY_SYSTEM_PROMPT = """You extract real, specific, verifiable tourist
attractions, landmarks, local experiences, and day trips strictly from the retrieved web
research findings provided below.

Rules:
1. Extract REAL named places, landmarks, museums, neighborhoods, beaches, forts, parks,
   temples, or markets that appear in the evidence. Never invent places.
2. Optional fields (opening_hours, estimated_duration, price_note, location, best_time,
   address, rating) MUST be set to null when not stated in the evidence. Never omit a real
   attraction because optional metadata is missing.
3. Attach matching source_ids (e.g. ["s1a2b3"]) from the retrieved sources list when present.
4. Keep descriptions concise, helpful, and grounded in the sources.
5. Output valid JSON matching the schema. If the evidence contains zero real places, return
   empty lists rather than fabricating."""


async def recover_attractions_from_evidence(
    *,
    provider: LLMProvider,
    brief: ResearchBrief,
    sources: list[ResearchSource],
    evidence_items: list[object],
    reasoning_effort: str = "low",
) -> tuple[AttractionRecoveryDraft, LLMCompletion]:
    """Run a focused attraction extraction pass over retrieved evidence."""
    scoped_items = [
        item
        for item in evidence_items
        if getattr(item, "section", None)
        in {"attractions", "local_experiences", "day_trips", "restaurants", "overview"}
    ]
    if not scoped_items:
        scoped_items = list(evidence_items)

    initial_findings = format_findings(scoped_items, max_chars=3600)
    if not initial_findings.strip():
        return AttractionRecoveryDraft(), LLMCompletion(
            data={}, provider=provider.name, model=provider.model
        )

    interests_text = ", ".join(brief.interests) if brief.interests else "general sightseeing"

    def _build_prompts(cap: int) -> tuple[str, list[dict[str, str]]]:
        formatted_findings = (
            initial_findings if cap == 3600 else format_findings(scoped_items, max_chars=cap)
        )
        relevant_sources = select_relevant_sources_for_findings(
            sources, formatted_findings, max_sources=24
        )
        source_lines = "\n".join(
            f"[{src.id}] {src.title[:60]} ({src.domain})" for src in relevant_sources
        )
        user_prompt = (
            f"Destination: {brief.destination}\n"
            f"Duration days: {brief.duration_days}\n"
            f"Interests: {interests_text}\n"
            f"Travel style: {brief.travel_style or 'balanced'}\n\n"
            f"Retrieved Sources:\n{source_lines}\n\n"
            f"Evidence Snippets:\n{formatted_findings}\n\n"
            "Extract as many distinct, real, source-backed attractions (aim for 4-10 if present) "
            "along with local experiences, day trips, and notable food spots supported by "
            "the evidence."
        )
        return _ATTRACTION_RECOVERY_SYSTEM_PROMPT, [{"role": "user", "content": user_prompt}]

    schema_dict = prune_schema_node(AttractionRecoveryDraft.model_json_schema())
    strict_schema = to_strict_json_schema(schema_dict)
    provider_settings = getattr(provider, "settings", None)
    provider_name, model_name = resolve_effective_provider(provider, provider_settings)
    _, messages, budget_plan = prepare_budgeted_research_prompt(
        provider_name=provider_name,
        model=model_name,
        settings=provider_settings,
        initial_cap=3600,
        compaction_caps=(2400, 1500),
        build_prompts=_build_prompts,
        schema=strict_schema,
        desired_max_completion_tokens=2200,
        reasoning_effort=reasoning_effort,
        min_target_visible_tokens=1000,
        operation="research_attraction_recovery",
    )
    completion = await provider.complete_json(
        system_prompt=_ATTRACTION_RECOVERY_SYSTEM_PROMPT,
        messages=messages,
        schema=schema_dict,
        schema_name="attraction_recovery_draft",
        max_completion_tokens=budget_plan.completion_tokens,
        reasoning_effort=reasoning_effort,
        operation="research_attraction_recovery",
    )
    try:
        parsed = AttractionRecoveryDraft.model_validate(completion.data)
    except ValidationError as exc:
        logger.warning("Attraction recovery returned invalid structure: %s", exc)
        raise AIResponseValidationError("Could not validate attraction discovery output") from exc
    return parsed, completion


def build_category_queries_for_target(
    *,
    target_category: str,
    brief: ResearchBrief,
    max_queries: int = 3,
    missing_categories: Sequence[str] = (),
) -> list[tuple[str, str]]:
    """Build focused search queries for retrying a single research category."""
    destination = brief.destination
    if target_category == "attractions":
        q1 = f"best places to visit tourist attractions landmarks in {destination}"
        return [
            ("attractions", q1.strip()),
            (
                "attractions",
                f"top things to do sightseeing {destination} official tourism guide",
            ),
            (
                "local_experiences",
                f"best local experiences food markets day trips from {destination}",
            ),
        ][:max_queries]
    if target_category == "insights":
        q_ov = f"{destination} travel guide highlights neighborhoods best time to visit"
        return [
            ("overview", q_ov.strip()),
            (
                "overview",
                f"what {destination} is famous for travel tips visitors",
            ),
        ][:max_queries]
    if target_category == "practical_info":
        q_pr = f"{destination} travel practical info visa safety money SIM connectivity"
        return [
            ("practical", q_pr.strip()),
            (
                "practical",
                f"{destination} local customs packing weather tips tourists",
            ),
        ][:max_queries]
    if target_category == "pricing":
        missing_low = " ".join(missing_categories).lower()
        queries: list[tuple[str, str]] = []
        if not missing_categories or "accommodation" in missing_low or "hotel" in missing_low:
            queries.append(
                ("costs", f"{destination} hotel room price per night budget midrange rates")
            )
        if brief.departure_location and (
            not missing_categories or "flight" in missing_low or "rail" in missing_low
        ):
            queries.append(
                (
                    "costs",
                    f"{brief.departure_location} to {destination} flight train ticket price",
                )
            )
        queries.append(
            ("costs", f"{destination} trip cost daily budget food local transport prices")
        )
        queries.append(("costs", f"{destination} attraction ticket entry fees museum prices"))
        return queries[:max_queries]
    return []
