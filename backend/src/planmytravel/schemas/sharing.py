from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from planmytravel.models.itinerary import ActivityType, ItineraryStatus
from planmytravel.schemas.requirements import Budget, TravelDates
from planmytravel.schemas.research import (
    RESEARCH_PRICING_DISCLAIMER,
    AccommodationTier,
    BookingPriceStatus,
    BudgetCompleteness,
    BudgetFitStatus,
    DataConfidence,
    PriceScope,
    StatedBudget,
    VerificationStatus,
)

ShareLinkStatus = Literal["active", "expired", "revoked"]


class CreateShareLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=120)
    expires_in_hours: int | None = Field(default=None, ge=1, le=24 * 365)

    @field_validator("label")
    @classmethod
    def _clean_label(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class ShareLinkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    label: str | None = None
    status: ShareLinkStatus
    created_at: dt.datetime
    expires_at: dt.datetime | None = None
    revoked_at: dt.datetime | None = None
    last_accessed_at: dt.datetime | None = None
    access_count: int = 0


class CreateShareLinkResponse(ShareLinkResponse):
    """Returned once when a share link is created; plaintext token is never stored."""

    share_token: str
    share_url: str


class ShareLinkListResponse(BaseModel):
    links: list[ShareLinkResponse] = Field(default_factory=list)


class SharedExternalLink(BaseModel):
    label: str
    url: str
    provider: str


class SharedTripOverview(BaseModel):
    display_name: str
    destination: str | None = None
    departure_location: str | None = None
    duration_days: int | None = None
    duration_nights: int | None = None
    travel_dates: TravelDates | None = None
    travellers: int | None = None
    rooms: int | None = None
    travel_style: str | None = None
    accommodation_preference: str | None = None
    interests: list[str] = Field(default_factory=list)
    special_requirements: list[str] = Field(default_factory=list)
    stated_budget: Budget | None = None


class SharedBudgetBreakdownItem(BaseModel):
    category: str
    amount: float | None = None
    amount_min: float | None = None
    amount_max: float | None = None
    currency: str | None = None
    scope: PriceScope = PriceScope.ONE_TIME
    pricing_basis: str | None = None
    price_source: str | None = None
    confidence_status: DataConfidence | None = None
    calculation_label: str | None = None
    assumption_note: str | None = None
    is_missing: bool = False
    note: str | None = None


class SharedItineraryBudgetSummary(BaseModel):
    total_estimated_cost: float | None = None
    per_person_estimate: float | None = None
    budget_limit: float | None = None
    currency: str = "USD"
    completeness_status: str = "partial"
    is_within_budget: bool | None = None
    deviation_amount: float = 0.0
    remaining_budget: float | None = None
    nights: int | None = None
    rooms: int | None = None
    travellers: int = 1
    assumptions: list[str] = Field(default_factory=list)
    missing_categories: list[str] = Field(default_factory=list)
    explanation: str | None = None
    suggestions: list[str] = Field(default_factory=list)
    breakdown: list[SharedBudgetBreakdownItem] = Field(default_factory=list)


class SharedResearchBudgetSummary(BaseModel):
    currency: str | None = None
    total_estimate: float | None = None
    per_person_estimate: float | None = None
    stated_budget: StatedBudget | None = None
    within_budget: bool | None = None
    completeness_status: BudgetCompleteness = BudgetCompleteness.PARTIAL
    missing_categories: list[str] = Field(default_factory=list)
    remaining_budget: float | None = None
    shortfall_amount: float | None = None
    accommodation_estimate: float | None = None
    accommodation_estimate_min: float | None = None
    accommodation_estimate_max: float | None = None
    budget_fit: BudgetFitStatus = BudgetFitStatus.INSUFFICIENT_EVIDENCE
    budget_fit_explanation: str | None = None
    adjustment_suggestions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    nights: int | None = None
    rooms: int | None = None
    travellers: int | None = None
    breakdown: list[SharedBudgetBreakdownItem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class SharedHotelOption(BaseModel):
    name: str
    area: str | None = None
    address: str | None = None
    accommodation_type: str = "Hotel"
    description: str | None = None
    room_info: str | None = None
    price_per_night: float | None = None
    currency: str | None = None
    price_range_min: float | None = None
    price_range_max: float | None = None
    total_stay_price: float | None = None
    total_stay_price_min: float | None = None
    total_stay_price_max: float | None = None
    nights: int | None = None
    price_status: BookingPriceStatus = BookingPriceStatus.ESTIMATED
    price_note: str | None = None
    taxes_note: str | None = None
    tier: AccommodationTier | None = None
    budget_fit: BudgetFitStatus | None = None
    budget_fit_note: str | None = None
    rating: float | None = None
    review_count: int | None = None
    provider: str | None = None
    listing_url: str | None = None
    booking_links: list[SharedExternalLink] = Field(default_factory=list)
    confidence_status: DataConfidence = DataConfidence.ESTIMATED
    is_selected: bool = False


class SharedAccommodationTier(BaseModel):
    tier: AccommodationTier
    label: str
    nightly_min: float | None = None
    nightly_max: float | None = None
    total_stay_min: float | None = None
    total_stay_max: float | None = None
    currency: str | None = None
    nights: int = 1
    rooms: int = 1
    guests: int = 1
    price_status: BookingPriceStatus = BookingPriceStatus.UNAVAILABLE
    confidence_status: DataConfidence = DataConfidence.UNKNOWN
    option_count: int = 0
    recommended_option_name: str | None = None
    is_recommended_tier: bool = False
    budget_fit: BudgetFitStatus = BudgetFitStatus.INSUFFICIENT_EVIDENCE
    is_estimated: bool = True
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    booking_links: list[SharedExternalLink] = Field(default_factory=list)


class SharedAccommodation(BaseModel):
    overview: str | None = None
    recommended_tier: AccommodationTier | None = None
    tier_recommendation_reason: str | None = None
    tiers: list[SharedAccommodationTier] = Field(default_factory=list)
    hotels: list[SharedHotelOption] = Field(default_factory=list)


class SharedItineraryActivity(BaseModel):
    order_index: int
    title: str
    description: str | None = None
    activity_type: ActivityType = ActivityType.ACTIVITY
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = None
    location_name: str | None = None
    location_address: str | None = None
    cost_amount: float | None = None
    currency: str | None = None


class SharedItineraryDay(BaseModel):
    day_number: int
    date: dt.date | None = None
    title: str
    description: str | None = None
    notes: str | None = None
    theme: str | None = None
    geographic_zone: str | None = None
    activities: list[SharedItineraryActivity] = Field(default_factory=list)


class SharedItinerary(BaseModel):
    version_number: int
    status: ItineraryStatus
    title: str
    description: str | None = None
    total_cost: float | None = None
    currency: str = "USD"
    finalized_at: dt.datetime | None = None
    days: list[SharedItineraryDay] = Field(default_factory=list)
    budget_analysis: SharedItineraryBudgetSummary | None = None
    warnings: list[str] = Field(default_factory=list)


class SharedPracticalInfo(BaseModel):
    visa: str | None = None
    safety: str | None = None
    health: str | None = None
    money: str | None = None
    connectivity: str | None = None
    local_customs: str | None = None
    best_time_to_visit: str | None = None
    packing: str | None = None


class SharedSource(BaseModel):
    title: str
    url: str
    domain: str
    verification: VerificationStatus = VerificationStatus.UNVERIFIED


class SharedTripResponse(BaseModel):
    """Strictly allowlisted read-only trip payload for public share links."""

    is_read_only: Literal[True] = True
    shared_at: dt.datetime
    expires_at: dt.datetime | None = None
    overview: SharedTripOverview
    research_overview: str | None = None
    highlights: list[str] = Field(default_factory=list)
    budget: SharedResearchBudgetSummary | None = None
    accommodation: SharedAccommodation | None = None
    itinerary: SharedItinerary | None = None
    practical_info: SharedPracticalInfo | None = None
    research_notes: list[str] = Field(default_factory=list)
    sources: list[SharedSource] = Field(default_factory=list)
    last_researched_at: dt.datetime | None = None
    pricing_disclaimer: str = RESEARCH_PRICING_DISCLAIMER
