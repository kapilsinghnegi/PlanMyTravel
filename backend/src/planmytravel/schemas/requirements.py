import enum
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from planmytravel.planning.geo.hierarchy import DestinationScopeMode


class TravelDatePrecision(enum.StrEnum):
    EXACT = "exact"
    RANGE = "range"
    MONTH_YEAR = "month_year"
    MONTH = "month"
    YEAR = "year"
    FLEXIBLE = "flexible"
    UNKNOWN = "unknown"


class BudgetBasis(enum.StrEnum):
    TOTAL = "total"
    PER_PERSON = "per_person"


class BudgetPreference(enum.StrEnum):
    """Qualitative budget preference when no exact numeric cap is supplied."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class TravelDates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    precision: TravelDatePrecision = TravelDatePrecision.UNKNOWN
    start_date: date | None = None
    end_date: date | None = None
    month: int | None = Field(default=None, ge=1, le=12)
    year: int | None = Field(default=None, ge=1900, le=2200)
    description: str | None = Field(default=None, max_length=200)


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    basis: BudgetBasis | None = None
    preference: BudgetPreference | None = None

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if len(cleaned) != 3 or not cleaned.isalpha():
            return None
        return cleaned


class TripRequirements(BaseModel):
    """Canonical trip requirements stored in the trips.requirements JSONB column."""

    model_config = ConfigDict(extra="forbid")

    destination: str | None = Field(default=None, max_length=160)
    confirmed_destinations: list[str] | None = None
    destination_scope_mode: DestinationScopeMode | None = None
    duration_days: int | None = Field(default=None, ge=1, le=365)
    duration_nights: int | None = Field(default=None, ge=1, le=365)
    travel_dates: TravelDates | None = None
    departure_location: str | None = Field(default=None, max_length=160)
    travellers: int | None = Field(default=None, ge=1, le=100)
    rooms: int | None = Field(default=None, ge=1, le=20)
    budget: Budget | None = None
    interests: list[str] | None = None
    travel_style: str | None = Field(default=None, max_length=120)
    accommodation_preference: str | None = Field(default=None, max_length=120)
    special_requirements: list[str] | None = None

    @field_validator(
        "destination",
        "departure_location",
        "travel_style",
        "accommodation_preference",
    )
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None

    @field_validator("interests", "special_requirements", "confirmed_destinations")
    @classmethod
    def _clean_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value if item and item.strip()]
        return list(dict.fromkeys(cleaned))


class RequirementUpdate(BaseModel):
    """Fields newly extracted from a user message. Null means not mentioned."""

    model_config = ConfigDict(extra="forbid")

    destination: str | None = None
    confirmed_destinations: list[str] | None = None
    destination_scope_mode: DestinationScopeMode | None = None
    duration_days: int | None = None
    duration_nights: int | None = None
    travel_dates: TravelDates | None = None
    departure_location: str | None = None
    travellers: int | None = None
    rooms: int | None = None
    budget: Budget | None = None
    interests: list[str] | None = None
    travel_style: str | None = None
    accommodation_preference: str | None = None
    special_requirements: list[str] | None = None


QuestionField = Literal[
    "destination",
    "duration_days",
    "travel_dates",
    "departure_location",
    "travellers",
    "budget",
    "interests",
    "travel_style",
    "accommodation_preference",
    "special_requirements",
]


class AssistantTurn(BaseModel):
    """Validated structured output from the trip requirements agent."""

    model_config = ConfigDict(extra="forbid")

    requirements: RequirementUpdate = Field(default_factory=RequirementUpdate)
    reply: str = Field(min_length=1, max_length=1200)
    question_field: QuestionField | None = None


class RequirementsPatch(BaseModel):
    """Flexible input accepted from the Trip Details panel."""

    model_config = ConfigDict(extra="forbid")

    destination: str | None = None
    confirmed_destinations: list[str] | str | None = None
    destination_scope_mode: DestinationScopeMode | None = None
    duration_days: int | str | None = None
    duration_nights: int | str | None = None
    travel_dates: TravelDates | str | None = None
    departure_location: str | None = None
    travellers: int | str | None = None
    rooms: int | str | None = None
    budget: Budget | str | None = None
    interests: list[str] | str | None = None
    travel_style: str | None = None
    accommodation_preference: str | None = None
    special_requirements: list[str] | str | None = None


REQUIRED_FIELDS: tuple[str, ...] = (
    "destination",
    "duration_days",
    "travel_dates",
    "departure_location",
    "travellers",
    "budget",
)

OPTIONAL_FIELDS: tuple[str, ...] = (
    "interests",
    "travel_style",
    "accommodation_preference",
    "special_requirements",
)
