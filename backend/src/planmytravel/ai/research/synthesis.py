from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from datetime import date
from typing import Any

from pydantic import ValidationError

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
from planmytravel.ai.research.prompts import load_research_prompt
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError
from planmytravel.schemas.research import ResearchDraft, ResearchSource

logger = logging.getLogger(__name__)

_COMPUTED_ONLY_SCHEMA_FIELDS = frozenset(
    {
        "id",
        "source_urls",
        "evidence_refs",
        "publisher",
        "source_type",
        "trust_level",
        "published_at",
        "content_hash",
        "booking_links",
        "informational_links",
        "opening_hours",
        "price_tier",
        "affordability_status",
        "dietary_tags",
        "image",
        "last_researched_at",
        "last_checked_at",
        "confidence_status",
        "matches_budget",
        "estimated_duration_minutes",
        "road_routing",
        "is_missing",
        "canonical_money",
        "original_amount",
        "original_currency",
        "converted_amount",
        "fx_rate",
        "fx_rate_date",
        "fx_provider",
        "conversion_status",
        # Redundant/secondary fields kept optional on Pydantic ResearchDraft while
        # keeping Groq's strict json_schema compact under its 8000 TPM budget:
        "address",
        "latitude",
        "longitude",
        "coordinate_source",
        "coordinate_confidence",
        "normalized_location",
        "destination_hierarchy",
        "confirmed_destinations",
        "suggested_destinations",
        "requires_destination_specificity",
        "specificity_message",
        "destination_scope_mode",
        "taxes_note",
        "listing_url",
        "highlights",
        "meal_types",
        "best_for",
        "tips",
        "price_range",
        "local_customs",
        "packing",
        "review_count",
        "rating_source",
        "amenities",
        "room_info",
        "checkin_date",
        "checkout_date",
        "guests",
        "rooms",
        "price_status",
        "recommendation_label",
        "rank_score",
        "is_selected",
        "origin_code",
        "destination_code",
        "departure_time",
        "arrival_time",
        "stops",
        "cabin_or_class",
        "train_number",
        "transfer_category",
        "provider",
        "route",
        "is_approximate",
        "pricing_basis",
        "unit_amount",
        "nights",
        "travellers",
        "price_source",
        "calculation_label",
        "assumption_note",
        "pricing_unit",
        "source_amount",
        "source_currency",
        "price_range_min",
        "price_range_max",
        "total_stay_price",
        "total_stay_price_min",
        "total_stay_price_max",
        "taxes_included",
        "taxes_status",
        "is_starting_price",
        "source_name",
        "budget_fit",
        "budget_fit_note",
        "tiers",
        "recommended_tier",
        "tier_recommendation_reason",
        "amount_min",
        "amount_max",
        "source_url",
        "is_search_link",
        "availability_note",
        "feasibility_status",
        "feasibility_note",
        "route_support_status",
        "schedule_status",
        "segments",
    }
)

_SCHEMA_NOISE_KEYS = frozenset(
    {
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "description",
    }
)


def prune_schema_node(node: Any, *, root: bool = True) -> Any:
    """Strip computed fields and verbose validation constraints from LLM JSON schema."""
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if not root and key in _SCHEMA_NOISE_KEYS:
                continue
            if key == "properties" and isinstance(value, dict):
                cleaned[key] = {
                    prop_name: prune_schema_node(prop_schema, root=False)
                    for prop_name, prop_schema in value.items()
                    if root or prop_name not in _COMPUTED_ONLY_SCHEMA_FIELDS
                }
            elif key == "required" and isinstance(value, list):
                cleaned[key] = [
                    item for item in value if root or item not in _COMPUTED_ONLY_SCHEMA_FIELDS
                ]
            else:
                cleaned[key] = prune_schema_node(value, root=False)
        return cleaned
    if isinstance(node, list):
        return [prune_schema_node(item, root=False) for item in node]
    return node


_prune_schema_node = prune_schema_node


class ResearchSynthesizer:
    """Turns persisted evidence into a fully validated research draft."""

    def __init__(self, llm: LLMProvider, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    async def synthesize(
        self,
        *,
        brief: ResearchBrief,
        evidence: Iterable[object],
        sources: list[ResearchSource],
    ) -> tuple[ResearchDraft, LLMCompletion]:
        findings_cap = min(self.settings.research_evidence_max_chars, 4000)
        evidence_list = list(evidence)
        initial_findings = format_findings(
            evidence_list,
            max_chars=findings_cap,
        )
        if not initial_findings.strip():
            raise AIResponseValidationError("No research evidence was available to synthesize")

        prompt_template = load_research_prompt("research_synthesis.md")
        today_str = date.today().isoformat()
        brief_json = brief.as_prompt_json()
        user_content = (
            "Produce concise, complete destination research JSON including "
            "attractions, hotels, restaurants, day_trips, transportation, "
            "accommodation, practical_info, and budget."
        )

        def _build_prompts(cap: int) -> tuple[str, list[dict[str, str]]]:
            findings = (
                initial_findings
                if cap == findings_cap
                else format_findings(evidence_list, max_chars=cap)
            )
            relevant_sources = select_relevant_sources_for_findings(
                sources, findings, max_sources=28
            )

            source_payload = [
                {
                    "id": source.id,
                    "title": source.title[:42],
                    "verification": source.verification.value,
                    "section": source.section,
                }
                for source in relevant_sources
            ]
            system_prompt = (
                prompt_template.replace("__CURRENT_DATE__", today_str)
                .replace("__BRIEF__", brief_json)
                .replace("__FINDINGS__", findings)
                .replace(
                    "__SOURCES__",
                    json.dumps(source_payload, ensure_ascii=False, separators=(",", ":")),
                )
            )
            return system_prompt, [{"role": "user", "content": user_content}]

        raw_schema = ResearchDraft.model_json_schema()
        schema_dict = _prune_schema_node(raw_schema)
        strict_schema = to_strict_json_schema(schema_dict)
        provider_name, model_name = resolve_effective_provider(self.llm, self.settings)
        system_prompt, messages, budget_plan = prepare_budgeted_research_prompt(
            provider_name=provider_name,
            model=model_name,
            settings=self.settings,
            initial_cap=findings_cap,
            compaction_caps=(2600, 1800, 1200),
            build_prompts=_build_prompts,
            schema=strict_schema,
            desired_max_completion_tokens=self.settings.research_synthesis_max_completion_tokens,
            reasoning_effort=self.settings.research_reasoning_effort,
            min_target_visible_tokens=1600,
            operation="research_synthesis",
        )
        completion = await self.llm.complete_json(
            system_prompt=system_prompt,
            messages=messages,
            schema=schema_dict,
            schema_name="destination_research",
            max_completion_tokens=budget_plan.completion_tokens,
            reasoning_effort=self.settings.research_reasoning_effort,
            operation="research_synthesis",
        )
        try:
            draft = ResearchDraft.model_validate(completion.data)
        except ValidationError as exc:
            logger.warning("Research synthesis produced an invalid draft: %s", exc)
            raise AIResponseValidationError(
                "The AI provider returned an invalid research response"
            ) from exc
        return draft, completion


__all__ = ["ResearchSynthesizer"]
