from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from planmytravel.models.itinerary import ActivityType, ItineraryStatus
from planmytravel.planning.geo.hierarchy import DestinationScopeMode, NormalizedLocation
from planmytravel.schemas.evidence import (
    EvidenceRef,
    EvidenceSourceType,
    EvidenceTrustLevel,
)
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
    link_type: str = "search_results"


class SharedTripOverview(BaseModel):
    display_name: str
    destination: str | None = None
    destination_hierarchy: NormalizedLocation | None = None
    confirmed_destinations: list[str] = Field(default_factory=list)
    destination_scope_mode: DestinationScopeMode = "auto"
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
    original_amount: float | None = None
    original_currency: str | None = None
    converted_amount: float | None = None
    fx_rate: float | None = None
    fx_rate_date: dt.date | None = None
    conversion_status: str | None = None
    scope: PriceScope = PriceScope.ONE_TIME
    pricing_basis: str | None = None
    price_source: str | None = None
    confidence_status: DataConfidence | None = None
    calculation_label: str | None = None
    assumption_note: str | None = None
    is_missing: bool = False
    note: str | None = None
    citation_numbers: list[int] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class SharedItineraryBudgetSummary(BaseModel):
    total_estimated_cost: float | None = None
    verified_subtotal: float | None = None
    estimated_subtotal: float | None = None
    per_person_estimate: float | None = None
    budget_limit: float | None = None
    currency: str = "USD"
    completeness_status: str = "partial"
    is_within_budget: bool | None = None
    budget_fit_status: str | None = None
    deviation_amount: float = 0.0
    remaining_budget: float | None = None
    nights: int | None = None
    rooms: int | None = None
    travellers: int = 1
    assumptions: list[str] = Field(default_factory=list)
    missing_categories: list[str] = Field(default_factory=list)
    unconverted_categories: list[str] = Field(default_factory=list)
    has_stale_fx: bool = False
    fx_disclaimer: str | None = None
    explanation: str | None = None
    suggestions: list[str] = Field(default_factory=list)
    breakdown: list[SharedBudgetBreakdownItem] = Field(default_factory=list)


class SharedResearchBudgetSummary(BaseModel):
    currency: str | None = None
    total_estimate: float | None = None
    verified_subtotal: float | None = None
    estimated_subtotal: float | None = None
    per_person_estimate: float | None = None
    stated_budget: StatedBudget | None = None
    within_budget: bool | None = None
    completeness_status: BudgetCompleteness = BudgetCompleteness.PARTIAL
    missing_categories: list[str] = Field(default_factory=list)
    unpriced_categories: list[str] = Field(default_factory=list)
    unconverted_categories: list[str] = Field(default_factory=list)
    has_stale_fx: bool = False
    fx_disclaimer: str | None = None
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
    latitude: float | None = None
    longitude: float | None = None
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
    informational_links: list[SharedExternalLink] = Field(default_factory=list)
    confidence_status: DataConfidence = DataConfidence.ESTIMATED
    is_selected: bool = False
    citation_numbers: list[int] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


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
    latitude: float | None = None
    longitude: float | None = None
    travel_from_prev_duration_minutes: int | None = None
    travel_from_prev_distance_km: float | None = None
    travel_distance_basis: str | None = None
    cost_amount: float | None = None
    currency: str | None = None
    price_tier: str | None = None
    affordability_status: str | None = None
    opening_hours_verified: bool | None = None
    citation_numbers: list[int] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class SharedItineraryDay(BaseModel):
    day_number: int
    date: dt.date | None = None
    title: str
    description: str | None = None
    notes: str | None = None
    theme: str | None = None
    geographic_zone: str | None = None
    accommodation_anchor_name: str | None = None
    accommodation_anchor_neighborhood: str | None = None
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
    id: str | None = None
    citation_number: int | None = None
    title: str
    url: str
    publisher: str | None = None
    domain: str
    source_type: EvidenceSourceType = EvidenceSourceType.UNKNOWN
    trust_level: EvidenceTrustLevel = EvidenceTrustLevel.UNVERIFIED
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    retrieved_at: dt.datetime | None = None
    published_at: str | None = None


class SharedBookingItem(BaseModel):
    """Publicly safe booking checklist projection (excludes IDs, notes, and references)."""

    category: str
    title: str
    description: str | None = None
    booking_status: str
    travel_dates_label: str | None = None
    external_provider_name: str | None = None
    external_booking_url: str | None = None
    primary_link_type: str = "unavailable"
    alternative_links: list[SharedExternalLink] = Field(default_factory=list)
    price_amount: float | None = None
    currency: str | None = None
    price_unit: str | None = None
    converted_amount: float | None = None
    display_currency: str | None = None
    fx_rate_date: dt.date | None = None
    conversion_status: str | None = None
    price_status: str = "unavailable"
    price_source_name: str | None = None
    price_retrieved_at: dt.datetime | None = None
    citation_numbers: list[int] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class SharedBookingReadinessSummary(BaseModel):
    readiness_state: str
    status_label: str
    summary: str
    total_items: int = 0
    required_count: int = 0
    booked_count: int = 0
    pending_count: int = 0
    skipped_count: int = 0
    not_required_count: int = 0
    needs_review_count: int = 0
    outstanding_categories: list[str] = Field(default_factory=list)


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
    booking_readiness: SharedBookingReadinessSummary | None = None
    bookings: list[SharedBookingItem] = Field(default_factory=list)
    practical_info: SharedPracticalInfo | None = None
    research_notes: list[str] = Field(default_factory=list)
    sources: list[SharedSource] = Field(default_factory=list)
    last_researched_at: dt.datetime | None = None
    pricing_disclaimer: str = RESEARCH_PRICING_DISCLAIMER
