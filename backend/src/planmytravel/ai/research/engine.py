from __future__ import annotations

import logging

from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    BudgetDraft,
    BudgetEstimate,
    PracticalInfo,
    ResearchContent,
    ResearchDraft,
    ResearchSource,
    StatedBudget,
    SynthesisStatus,
    Transportation,
)

logger = logging.getLogger(__name__)


def assemble_research(
    draft: ResearchDraft,
    sources: list[ResearchSource],
    requirements: TripRequirements,
    *,
    synthesis_status: SynthesisStatus = SynthesisStatus.COMPLETE,
    research_notes: list[str] | None = None,
    cost_evidence: bool = True,
) -> ResearchContent:
    """Assemble only source-backed, schema-validated research output.

    This function is pure: it never calls a provider and never touches the
    database, which keeps assembly deterministic and easy to test.
    """
    valid_ids = {source.id for source in sources}
    _apply_source_usage(draft, sources)

    payload = draft.model_dump(exclude={"source_usage", "budget"})
    payload["destination"] = requirements.destination or draft.destination
    payload["highlights"] = [item.strip() for item in draft.highlights if item.strip()][:8]
    payload["insights"] = [
        insight.model_copy(update={"detail": insight.detail.strip()})
        for insight in draft.insights
        if insight.detail.strip()
    ][:8]
    payload["attractions"] = [
        attraction.model_copy(update={"source_ids": _filter_ids(attraction.source_ids, valid_ids)})
        for attraction in draft.attractions
    ][:12]
    payload["local_experiences"] = [
        experience.model_copy(update={"source_ids": _filter_ids(experience.source_ids, valid_ids)})
        for experience in draft.local_experiences
    ][:8]
    payload["transportation"] = draft.transportation.model_copy(
        update={
            "options": [
                option.model_copy(update={"source_ids": _filter_ids(option.source_ids, valid_ids)})
                for option in draft.transportation.options
            ][:8]
        }
    )
    payload["accommodation"] = draft.accommodation.model_copy(
        update={
            "areas": [
                area.model_copy(update={"source_ids": _filter_ids(area.source_ids, valid_ids)})
                for area in draft.accommodation.areas
            ][:8]
        }
    )
    payload["practical_info"] = draft.practical_info.model_copy(
        update={"source_ids": _filter_ids(draft.practical_info.source_ids, valid_ids)}
    )
    payload["budget"] = _assemble_budget(
        draft.budget,
        requirements,
        has_cost_evidence=cost_evidence,
    )
    return ResearchContent(
        **payload,
        sources=sources,
        synthesis_status=synthesis_status,
        research_notes=[note for note in (research_notes or []) if note.strip()][:8],
    )


def build_incomplete_research(
    sources: list[ResearchSource],
    requirements: TripRequirements,
    *,
    reason: str,
) -> ResearchContent:
    """Return a factual, source-backed result when synthesis is unavailable.

    No attractions, prices or practical claims are invented; only the sources
    that were actually retrieved are presented.
    """
    destination = requirements.destination or "your destination"
    notes = [
        reason,
        "The sources below were retrieved successfully and remain available for reference.",
    ]
    return ResearchContent(
        destination=destination,
        overview=(
            f"We gathered source material for {destination}, but could not assemble the "
            "personalized summary right now. Review the sources below, or run the research "
            "again for a complete guide."
        ),
        highlights=[],
        insights=[],
        attractions=[],
        local_experiences=[],
        transportation=Transportation(
            overview=(
                "Transportation guidance could not be assembled from the retrieved sources yet."
            )
        ),
        accommodation=Accommodation(
            overview="Accommodation guidance could not be assembled from the retrieved sources yet."
        ),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(
            notes=["Budget estimates are not available until the summary is generated."]
        ),
        sources=sources,
        synthesis_status=SynthesisStatus.INCOMPLETE,
        research_notes=notes[:8],
    )


def _filter_ids(source_ids: list[str], valid_ids: set[str]) -> list[str]:
    filtered: list[str] = []
    for source_id in source_ids:
        if source_id in valid_ids and source_id not in filtered:
            filtered.append(source_id)
    return filtered[:4]


def _apply_source_usage(draft: ResearchDraft, sources: list[ResearchSource]) -> None:
    usage = {item.source_id: item for item in draft.source_usage}
    section_by_source: dict[str, str] = {}
    for section, source_ids in (
        (
            "attractions",
            [item for attraction in draft.attractions for item in attraction.source_ids],
        ),
        (
            "local_experiences",
            [item for experience in draft.local_experiences for item in experience.source_ids],
        ),
        (
            "transportation",
            [item for option in draft.transportation.options for item in option.source_ids],
        ),
        (
            "accommodation",
            [item for area in draft.accommodation.areas for item in area.source_ids],
        ),
        ("practical_info", draft.practical_info.source_ids),
    ):
        for source_id in source_ids:
            section_by_source.setdefault(source_id, section)

    for source in sources:
        item = usage.get(source.id)
        if item is not None:
            source.category = item.category
            source.section = item.section or section_by_source.get(source.id, "general")
        elif source.id in section_by_source:
            source.section = section_by_source[source.id]


def _assemble_budget(
    draft: BudgetDraft,
    requirements: TripRequirements,
    *,
    has_cost_evidence: bool,
) -> BudgetEstimate:
    stated: StatedBudget | None = None
    if (
        requirements.budget is not None
        and requirements.budget.amount is not None
        and requirements.budget.currency is not None
    ):
        stated = StatedBudget(
            amount=requirements.budget.amount,
            currency=requirements.budget.currency,
            basis=(
                requirements.budget.basis.value if requirements.budget.basis is not None else None
            ),
        )

    within_budget: bool | None = None
    notes: list[str] = []
    if stated is not None and draft.currency == stated.currency:
        if draft.total_estimate is not None:
            allowed = stated.amount
            if stated.basis == "per_person":
                allowed *= requirements.travellers or 1
            within_budget = draft.total_estimate <= allowed
            if not within_budget:
                notes.append(
                    f"The estimated total of {draft.total_estimate:.0f} "
                    f"{draft.currency} is above your stated budget of "
                    f"{stated.amount:.0f} {stated.currency}. "
                    "Consider adjusting the scope, duration or accommodation level."
                )
    elif stated is not None and draft.currency is not None:
        notes.append(
            f"Estimates are in {draft.currency}, while your stated budget is in "
            f"{stated.currency}. Currency conversion was not applied, so the budget "
            "comparison is not exact."
        )

    if draft.total_estimate is None and draft.breakdown:
        notes.append(
            "A total estimate could not be verified from the retrieved sources. "
            "Review the category estimates and confirm current prices."
        )

    notes.extend(_budget_consistency_notes(draft, travellers=requirements.travellers))

    if not has_cost_evidence and _has_budget_figures(draft):
        notes.append(
            "Price figures could not be matched to retrieved cost sources, so treat "
            "them as rough estimates and confirm current prices before booking."
        )

    combined = [*notes, *draft.notes]
    deduped = list(dict.fromkeys(note.strip() for note in combined if note.strip()))
    budget = draft.model_dump()
    budget["notes"] = deduped[:8]
    return BudgetEstimate(
        **budget,
        stated_budget=stated,
        within_budget=within_budget,
    )


def _has_budget_figures(draft: BudgetDraft) -> bool:
    return bool(
        draft.total_estimate is not None
        or draft.per_person_estimate is not None
        or any(item.amount is not None for item in draft.breakdown)
    )


def _budget_consistency_notes(
    draft: BudgetDraft,
    *,
    travellers: int | None,
) -> list[str]:
    """Flag internally inconsistent estimates instead of trusting them blindly."""
    notes: list[str] = []
    breakdown_total = sum(item.amount for item in draft.breakdown if item.amount is not None)
    if draft.total_estimate and breakdown_total > 0:
        difference = abs(draft.total_estimate - breakdown_total)
        if difference / max(draft.total_estimate, breakdown_total) > 0.25:
            notes.append(
                "The estimated total differs from the sum of the category estimates, "
                "so treat the overall figure as approximate."
            )
    if draft.total_estimate and draft.per_person_estimate and travellers and travellers > 0:
        expected = draft.per_person_estimate * travellers
        difference = abs(draft.total_estimate - expected)
        if difference / max(draft.total_estimate, expected) > 0.25:
            notes.append(
                "The per-person and total estimates are not fully consistent; "
                "confirm the final cost before booking."
            )
    return notes


__all__ = ["assemble_research", "build_incomplete_research"]
