"""Focused budget/pricing extraction from retrieved web research evidence."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, ValidationError

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.attraction_recovery import prune_schema_node
from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.findings import format_findings
from planmytravel.core.exceptions import AIResponseValidationError
from planmytravel.schemas.research import BudgetDraft, ResearchSource

logger = logging.getLogger(__name__)


class PricingRecoveryDraft(BaseModel):
    """Compact structured schema for focused pricing synthesis."""

    model_config = ConfigDict(extra="forbid")

    budget: BudgetDraft


_PRICING_RECOVERY_SYSTEM_PROMPT = """You extract grounded trip cost estimates from retrieved
web research findings for a travel budget breakdown.

Rules:
1. Preserve each category item's real ISO currency from the evidence (`INR`, `JPY`, `USD`,
   `EUR`, `GBP`, etc.) and NEVER relabel a foreign numeric price with the traveller's
   currency without converting.
2. Include relevant categories such as Accommodation, Food & Dining, Local Transport,
   Activities & Entry Fees, and Flights/Rail (if a departure location is provided).
3. Use ONLY allowed `scope` values: `fixed_total`, `one_time`, `per_person`,
   `per_room_per_night`, `per_room_per_booking`, `per_person_per_night`, `per_booking`,
   `per_group`, `round_trip`, `daily`, `unknown`.
4. Only include numeric `amount` values supported by retrieved cost findings. If a
   category has no cost evidence at all, set `is_missing: true`, `amount: null`, and
   `scope: "unknown"`. Never invent prices or `1` placeholders without evidence.
5. Set `budget.total_estimate` to the arithmetic sum of the same-currency non-missing
   category totals for the trip, and `budget.per_person_estimate` to
   `total_estimate / travellers`."""


async def recover_pricing_from_evidence(
    *,
    provider: LLMProvider,
    brief: ResearchBrief,
    sources: list[ResearchSource],
    evidence_items: list[object],
    reasoning_effort: str = "low",
    hotels: Sequence[object] = (),
    routes: Sequence[object] = (),
    missing_categories: Sequence[str] = (),
) -> tuple[BudgetDraft, LLMCompletion]:
    """Run a focused budget extraction pass over retrieved cost and booking evidence."""
    cost_sections = {
        "costs",
        "accommodation",
        "flights",
        "trains",
        "transfers",
        "transportation",
        "restaurants",
        "attractions",
    }
    scoped_items = [
        item for item in evidence_items if getattr(item, "section", None) in cost_sections
    ]
    if not scoped_items:
        scoped_items = list(evidence_items)

    formatted_findings = format_findings(scoped_items, max_chars=3600)
    if not formatted_findings.strip():
        return BudgetDraft(), LLMCompletion(data={}, provider=provider.name, model=provider.model)

    source_lines = "\n".join(f"[{src.id}] {src.title[:60]} ({src.domain})" for src in sources[:24])
    hotel_names = [
        str(getattr(h, "name", "") or "").strip()
        for h in hotels[:5]
        if getattr(h, "name", None)
    ]
    route_labels = [
        (
            f"{getattr(r, 'mode', '')}: "
            f"{getattr(r, 'departure_location', '')}->{getattr(r, 'arrival_location', '')}"
        ).strip()
        for r in routes[:4]
        if getattr(r, "departure_location", None) or getattr(r, "arrival_location", None)
    ]
    context_lines: list[str] = []
    if missing_categories:
        context_lines.append(f"Missing categories to prioritize: {', '.join(missing_categories)}")
    if hotel_names:
        context_lines.append(f"Researched accommodation options: {', '.join(hotel_names)}")
    if route_labels:
        context_lines.append(f"Researched transport routes: {', '.join(route_labels)}")
    extra_context = ("\n".join(context_lines) + "\n") if context_lines else ""

    stated_budget = (
        f"{brief.budget.get('amount')} {brief.budget.get('currency')}"
        if brief.budget and brief.budget.get("amount") and brief.budget.get("currency")
        else (brief.budget.get("currency") if brief.budget else None) or "not specified"
    )
    user_prompt = (
        f"Destination: {brief.destination}\n"
        f"Departure location: {brief.departure_location or 'not specified'}\n"
        f"Duration days: {brief.duration_days}\n"
        f"Travellers: {brief.travellers}\n"
        f"Stated budget: {stated_budget}\n"
        f"Travel style: {brief.travel_style or 'balanced'}\n"
        f"{extra_context}\n"
        f"Retrieved Sources:\n{source_lines}\n\n"
        f"Evidence Snippets:\n{formatted_findings}\n\n"
        "Produce a clean, source-grounded `budget` estimate and category `breakdown`."
    )
    schema_dict = prune_schema_node(PricingRecoveryDraft.model_json_schema())
    completion = await provider.complete_json(
        system_prompt=_PRICING_RECOVERY_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_prompt}],
        schema=schema_dict,
        schema_name="pricing_recovery_draft",
        max_completion_tokens=1200,
        reasoning_effort=reasoning_effort,
        operation="research_pricing_recovery",
    )
    try:
        parsed = PricingRecoveryDraft.model_validate(completion.data)
    except ValidationError as exc:
        logger.warning("Pricing recovery returned invalid structure: %s", exc)
        raise AIResponseValidationError("Could not validate pricing recovery output") from exc
    return parsed.budget, completion
