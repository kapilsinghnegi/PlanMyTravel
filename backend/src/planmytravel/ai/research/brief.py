from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict

from planmytravel.schemas.requirements import TripRequirements


class ResearchBrief(BaseModel):
    """Personalised research context derived from stored trip requirements."""

    model_config = ConfigDict(extra="forbid")

    destination: str
    confirmed_destinations: list[str] | None = None
    duration_days: int | None = None
    travel_dates: str | None = None
    departure_location: str | None = None
    travellers: int | None = None
    budget: dict | None = None
    interests: list[str] | None = None
    travel_style: str | None = None
    accommodation_preference: str | None = None
    special_requirements: list[str] | None = None
    traveller_nationality: str | None = None

    def as_prompt_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=2)


def _format_travel_dates(requirements: TripRequirements) -> str | None:
    dates = requirements.travel_dates
    if dates is None:
        return None
    if dates.description:
        return dates.description
    if dates.start_date and dates.end_date:
        return f"{dates.start_date.isoformat()} to {dates.end_date.isoformat()}"
    if dates.start_date:
        return f"from {dates.start_date.isoformat()}"
    if dates.month and dates.year:
        return f"{dates.month:02d}/{dates.year}"
    if dates.month:
        return f"month {dates.month}"
    if dates.year:
        return str(dates.year)
    return None


def build_brief(requirements: TripRequirements) -> ResearchBrief:
    budget: dict | None = None
    if requirements.budget is not None and (
        requirements.budget.amount is not None
        or requirements.budget.currency is not None
        or requirements.budget.basis is not None
        or requirements.budget.preference is not None
    ):
        budget = {
            "amount": requirements.budget.amount,
            "currency": requirements.budget.currency,
            "basis": (
                requirements.budget.basis.value if requirements.budget.basis is not None else None
            ),
            "preference": (
                requirements.budget.preference.value
                if requirements.budget.preference is not None
                else None
            ),
        }

    confirmed_destinations = (
        list(requirements.confirmed_destinations) if requirements.confirmed_destinations else None
    )

    return ResearchBrief(
        destination=requirements.destination or "the destination",
        confirmed_destinations=confirmed_destinations,
        duration_days=requirements.duration_days,
        travel_dates=_format_travel_dates(requirements),
        departure_location=requirements.departure_location,
        travellers=requirements.travellers,
        budget=budget,
        interests=requirements.interests,
        travel_style=requirements.travel_style,
        accommodation_preference=requirements.accommodation_preference,
        special_requirements=requirements.special_requirements,
        # Nationality is not collected yet. It must never be inferred from the
        # departure location, so the brief leaves it unknown.
        traveller_nationality=None,
    )
