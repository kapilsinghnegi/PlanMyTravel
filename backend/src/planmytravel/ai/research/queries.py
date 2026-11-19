"""Deterministic section queries derived from confirmed trip requirements.

Queries are intentionally independent of the LLM: the model only sees evidence
that has already been retrieved and persisted. Personalisation uses structured
requirements only, never inferred facts such as nationality.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.core.config import Settings

# The six core categories always searched. Visa and weather are added only when
# the traveller supplied the information needed to make those queries useful.
CORE_SECTIONS: tuple[str, ...] = (
    "overview",
    "attractions",
    "local_experiences",
    "transportation",
    "accommodation",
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
    if amount and currency:
        return f"for a {currency} {amount:.0f} budget"
    if currency:
        return f"priced in {currency}"
    return ""


def _traveller_phrase(travellers: int | None) -> str:
    if not travellers:
        return ""
    return f"for {travellers} traveller" if travellers == 1 else f"for {travellers} travellers"


def _accommodation_hint(brief: ResearchBrief) -> str:
    return brief.accommodation_preference.strip() if brief.accommodation_preference else ""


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


def build_queries(brief: ResearchBrief, settings: Settings) -> list[ResearchQuery]:
    destination = brief.destination
    year = date.today().year
    depth = settings.tavily_search_depth or "basic"
    limit = settings.research_max_results_per_query or settings.tavily_max_results
    season = brief.travel_dates or ""

    interests = _interest_terms(brief)
    style = _style_terms(brief)
    budget = _budget_hint(brief)
    accommodation = _accommodation_hint(brief) or "hotels and neighbourhoods"
    travellers = brief.travellers
    departure = f"from {brief.departure_location} " if brief.departure_location else ""

    entries: list[tuple[str, str]] = [
        (
            "overview",
            _join(
                destination,
                "travel guide overview highlights and local culture",
                season,
                str(year),
            ),
        ),
        (
            "attractions",
            _join(
                "best attractions and things to do in",
                destination,
                interests,
                style,
                str(year),
            ),
        ),
        (
            "local_experiences",
            _join(
                destination,
                "local food markets neighbourhood experiences and hidden gems",
                interests,
                style,
                str(year),
            ),
        ),
        (
            "transportation",
            _join(
                departure,
                "travel to",
                destination,
                "flights airport transfers public transport and getting around",
            ),
        ),
        (
            "accommodation",
            _join(
                "where to stay in",
                destination,
                accommodation,
                _traveller_phrase(travellers),
                budget,
            ),
        ),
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
                "travel costs daily budget food transport and attraction prices",
                budget,
                season,
                str(year),
            ),
        ),
    ]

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
