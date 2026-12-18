"""Deterministic section queries derived from confirmed trip requirements.

Queries are intentionally independent of the LLM: the model only sees evidence
that has already been retrieved and persisted. Personalisation uses structured
requirements only, never inferred facts such as nationality.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import date

from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.transport_feasibility import assess_corridor_feasibility
from planmytravel.core.config import Settings
from planmytravel.planning.geo.hierarchy import ordered_destination_names
from planmytravel.schemas.requirements import Budget, TripRequirements
from planmytravel.schemas.research import FeasibilityStatus

# Core categories searched across all trips.
CORE_SECTIONS: tuple[str, ...] = (
    "overview",
    "attractions",
    "local_experiences",
    "restaurants",
    "day_trips",
    "transportation",
    "accommodation",
    "flights",
    "trains",
    "transfers",
    "costs",
    "practical",
)


@dataclass(frozen=True, slots=True)
class ResearchQuery:
    section: str
    query: str
    max_results: int
    search_depth: str


def _join(*parts: str) -> str:
    return " ".join(" ".join(parts).split())


def _interest_terms(brief: ResearchBrief, *, limit: int = 3) -> str:
    if not brief.interests:
        return ""
    cleaned = [interest.strip() for interest in brief.interests if interest.strip()]
    return " ".join(cleaned[:limit])


def _style_terms(brief: ResearchBrief) -> str:
    if not brief.travel_style:
        return ""
    return brief.travel_style.strip()


def _budget_hint(brief: ResearchBrief) -> str:
    if not brief.budget:
        return ""
    amount = brief.budget.get("amount")
    currency = brief.budget.get("currency")
    preference = brief.budget.get("preference")
    if amount and currency:
        return f"for a {currency} {amount:.0f} budget"
    if preference and currency:
        return f"for a {preference} budget priced in {currency}"
    if preference:
        return f"for a {preference} budget"
    if currency:
        return f"priced in {currency}"
    return ""


def _build_transportation_overview_query(
    *,
    origin: str | None,
    destination: str,
) -> str:
    dep = f"from {origin.strip()} " if origin and origin.strip() else ""
    if origin and origin.strip():
        rail_feas = assess_corridor_feasibility(origin, destination, mode="rail")
        road_feas = assess_corridor_feasibility(origin, destination, mode="road")
        if (
            rail_feas.status == FeasibilityStatus.INFEASIBLE
            and road_feas.status == FeasibilityStatus.INFEASIBLE
        ):
            return _join(
                dep,
                "to",
                destination,
                "flights multimodal connections airport transfers and getting around",
            )
        if rail_feas.status == FeasibilityStatus.INFEASIBLE:
            road_phrase = (
                "seasonal mountain road conditions"
                if road_feas.status == FeasibilityStatus.SEASONAL_OR_CONDITIONAL
                else "buses road routes"
            )
            return _join(
                dep,
                "to",
                destination,
                "flights",
                road_phrase,
                "airport transfers and getting around",
            )
    return _join(
        dep,
        "to",
        destination,
        "flights trains buses airport transfers and local getting around",
    )


def _dedupe(entries: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: set[str] = set()
    unique: list[tuple[str, str]] = []
    for section, query in entries:
        key = " ".join(query.lower().split())
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append((section, query))
    return unique


def build_queries(
    brief: ResearchBrief,
    settings: Settings,
    requirements: TripRequirements | None = None,
) -> list[ResearchQuery]:
    destination = brief.destination
    dest_targets = ordered_destination_names(
        destination,
        brief.confirmed_destinations
        or (requirements.confirmed_destinations if requirements else None),
    )
    primary_dest = dest_targets[0] if dest_targets else destination
    is_multi_city = len(dest_targets) >= 2
    year = date.today().year
    depth = settings.tavily_search_depth or "basic"
    limit = settings.research_max_results_per_query or settings.tavily_max_results
    season = brief.travel_dates or ""

    interests = _interest_terms(brief)
    style = _style_terms(brief)
    budget = _budget_hint(brief)

    if requirements is None:
        budget_obj = None
        if isinstance(brief.budget, dict):
            budget_obj = Budget(
                amount=brief.budget.get("amount"),
                currency=brief.budget.get("currency"),
                preference=brief.budget.get("preference"),
            )
        requirements = TripRequirements(
            destination=destination,
            confirmed_destinations=brief.confirmed_destinations,
            duration_days=brief.duration_days,
            departure_location=brief.departure_location,
            travellers=brief.travellers,
            budget=budget_obj,
            accommodation_preference=brief.accommodation_preference,
        )

    entries: list[tuple[str, str]] = [
        (
            "overview",
            _join(
                destination,
                "travel guide overview highlights neighbourhoods and local culture",
                season,
                str(year),
            ),
        ),
        (
            "local_experiences",
            _join(
                destination,
                "local experiences tours markets and cultural activities",
                interests,
                style,
                str(year),
            ),
        ),
        (
            "restaurants",
            _join(
                "best restaurants local food cafes and dining areas in",
                destination,
                style,
                str(year),
            ),
        ),
        (
            "day_trips",
            _join(
                "best day trips excursions and nearby hill or scenic spots from",
                primary_dest,
                interests,
                str(year),
            ),
        ),
        (
            "transportation",
            _build_transportation_overview_query(
                origin=brief.departure_location,
                destination=primary_dest,
            ),
        ),
    ]

    if is_multi_city:
        for city in dest_targets[:4]:
            entries.append(
                (
                    "attractions",
                    _join(
                        "top attractions landmarks opening hours and entry fees in",
                        city,
                        interests,
                        style,
                        str(year),
                    ),
                )
            )
        for prev_city, next_city in itertools.pairwise(dest_targets):
            entries.append(
                (
                    "transportation",
                    _build_transportation_overview_query(
                        origin=prev_city,
                        destination=next_city,
                    ),
                )
            )
    else:
        entries.append(
            (
                "attractions",
                _join(
                    "top attractions landmarks opening hours and entry fees in",
                    primary_dest,
                    interests,
                    style,
                    str(year),
                ),
            )
        )

    entries.extend(
        BookingResearchOrchestrator.build_category_queries(brief, requirements, settings)
    )

    entries.extend(
        [
            (
                "practical",
                _join(
                    destination,
                    "travel safety health money SIM cards local customs and etiquette",
                    str(year),
                ),
            ),
            (
                "costs",
                _join(
                    destination,
                    "travel costs daily budget hotels food transport and attraction ticket prices",
                    budget,
                    season,
                    str(year),
                ),
            ),
        ]
    )

    if brief.traveller_nationality:
        entries.append(
            (
                "practical",
                _join(
                    destination,
                    "visa requirements for",
                    brief.traveller_nationality,
                    "citizens official immigration",
                    str(year),
                ),
            )
        )

    if brief.travel_dates:
        entries.append(
            (
                "practical",
                _join(destination, "weather and best time to visit", brief.travel_dates),
            )
        )

    return [
        ResearchQuery(
            section=section,
            query=query,
            max_results=limit,
            search_depth=depth,
        )
        for section, query in _dedupe(entries)
    ]


__all__ = ["CORE_SECTIONS", "ResearchQuery", "build_queries"]
