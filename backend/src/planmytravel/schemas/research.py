from __future__ import annotations

import enum
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

RESEARCH_SCHEMA_VERSION = "1.1"
RESEARCH_PRICING_DISCLAIMER = (
    "Prices and costs are research-based estimates, not live or guaranteed quotes. "
    "Confirm current prices with the provider before booking."
)


class SourceCategory(enum.StrEnum):
    OFFICIAL = "official"
    TOURISM = "tourism"
    GUIDE = "guide"
    TRANSPORT = "transport"
    ACCOMMODATION = "accommodation"
    FOOD = "food"
    SAFETY = "safety"
    OTHER = "other"


class VerificationStatus(enum.StrEnum):
    VERIFIED = "verified"
    ESTIMATED = "estimated"
    UNVERIFIED = "unverified"


class SynthesisStatus(enum.StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class ResearchSource(BaseModel):
    """A source that was actually retrieved during research."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16)
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2000)
    domain: str = Field(min_length=1, max_length=200)
    category: SourceCategory = SourceCategory.OTHER
    confidence: float = Field(default=0.5, ge=0, le=1)
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    retrieved_at: datetime
    section: str = Field(default="general", max_length=60)


class SourceUsage(BaseModel):
    """Synthesis-side classification of a retrieved source."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=16)
    category: SourceCategory = SourceCategory.OTHER
    section: str = Field(default="general", max_length=60)


class DestinationInsight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    detail: str = Field(min_length=1, max_length=1200)


class Attraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1200)
    location: str | None = Field(default=None, max_length=200)
    estimated_duration: str | None = Field(default=None, max_length=80)
    price_note: str | None = Field(default=None, max_length=200)
    best_time: str | None = Field(default=None, max_length=200)
    source_ids: list[str] = Field(default_factory=list, max_length=4)


class LocalExperience(BaseModel):
    """A food, market or neighbourhood experience recommended for the trip."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1200)
    price_note: str | None = Field(default=None, max_length=200)
    best_for: str | None = Field(default=None, max_length=300)
    source_ids: list[str] = Field(default_factory=list, max_length=4)


class TransportOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    cost_estimate: str | None = Field(default=None, max_length=200)
    tips: str | None = Field(default=None, max_length=400)
    source_ids: list[str] = Field(default_factory=list, max_length=4)


class Transportation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overview: str = Field(min_length=1, max_length=1200)
    options: list[TransportOption] = Field(default_factory=list, max_length=8)


class AccommodationArea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=1000)
    price_range: str | None = Field(default=None, max_length=200)
    best_for: str | None = Field(default=None, max_length=300)
    source_ids: list[str] = Field(default_factory=list, max_length=4)


class Accommodation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overview: str = Field(min_length=1, max_length=1200)
    areas: list[AccommodationArea] = Field(default_factory=list, max_length=8)


class PracticalInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visa: str | None = Field(default=None, max_length=1200)
    safety: str | None = Field(default=None, max_length=1200)
    health: str | None = Field(default=None, max_length=1200)
    money: str | None = Field(default=None, max_length=1200)
    connectivity: str | None = Field(default=None, max_length=1200)
    local_customs: str | None = Field(default=None, max_length=1200)
    best_time_to_visit: str | None = Field(default=None, max_length=1200)
    packing: str | None = Field(default=None, max_length=1200)
    source_ids: list[str] = Field(default_factory=list, max_length=6)


class BudgetBreakdownItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=80)
    amount: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=300)


class BudgetDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str | None = Field(default=None, max_length=8)
    total_estimate: float | None = Field(default=None, ge=0)
    per_person_estimate: float | None = Field(default=None, ge=0)
    breakdown: list[BudgetBreakdownItem] = Field(default_factory=list, max_length=10)
    notes: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            return None
        return cleaned


class StatedBudget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    basis: str | None = None


class BudgetEstimate(BudgetDraft):
    stated_budget: StatedBudget | None = None
    within_budget: bool | None = None


class ResearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: str = Field(min_length=1, max_length=160)
    overview: str = Field(min_length=1, max_length=2000)
    highlights: list[str] = Field(default_factory=list, max_length=8)
    insights: list[DestinationInsight] = Field(default_factory=list, max_length=8)
    attractions: list[Attraction] = Field(default_factory=list, max_length=12)
    local_experiences: list[LocalExperience] = Field(default_factory=list, max_length=8)
    transportation: Transportation
    accommodation: Accommodation
    practical_info: PracticalInfo
    budget: BudgetDraft


class ResearchDraft(ResearchBody):
    """Strict JSON-schema output of the synthesis stage."""

    source_usage: list[SourceUsage] = Field(default_factory=list, max_length=40)


class ResearchContent(ResearchBody):
    """Validated research persisted and returned to the application."""

    budget: BudgetEstimate
    sources: list[ResearchSource] = Field(default_factory=list)
    synthesis_status: SynthesisStatus = SynthesisStatus.COMPLETE
    research_notes: list[str] = Field(default_factory=list, max_length=8)
    schema_version: str = RESEARCH_SCHEMA_VERSION
    pricing_disclaimer: str = RESEARCH_PRICING_DISCLAIMER


class ResearchStageStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"


class ResearchStage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    status: ResearchStageStatus
    description: str | None = None


class ResearchJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    trip_id: uuid.UUID
    status: str
    stages: list[ResearchStage] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ResearchLatestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: ResearchJobResponse | None = None
    result: ResearchContent | None = None


class ResearchDetailResponse(ResearchLatestResponse):
    pass
