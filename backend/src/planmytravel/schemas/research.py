from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from planmytravel.planning.geo.hierarchy import (
    CoordinateConfidence,
    CoordinateSource,
    DestinationScopeMode,
    NormalizedLocation,
    sanitize_coordinates,
)
from planmytravel.planning.money import CanonicalMoney
from planmytravel.schemas.evidence import EvidenceRef, EvidenceSourceType, EvidenceTrustLevel

RESEARCH_SCHEMA_VERSION = "2.0"
RESEARCH_PRICING_DISCLAIMER = (
    "Prices and costs are research-based estimates, not live or guaranteed quotes. "
    "Confirm current prices and availability with the external provider before booking."
)


class SourceCategory(enum.StrEnum):
    OFFICIAL = "official"
    TOURISM = "tourism"
    BOOKING = "booking"
    REVIEW = "review"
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


class DataConfidence(enum.StrEnum):
    VERIFIED = "verified"
    OUTDATED_POSSIBLE = "outdated_possible"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


class PriceScope(enum.StrEnum):
    PER_PERSON = "per_person"
    PER_ROOM_PER_NIGHT = "per_room_per_night"
    PER_ROOM_PER_BOOKING = "per_room_per_booking"
    PER_PERSON_PER_NIGHT = "per_person_per_night"
    PER_BOOKING = "per_booking"
    PER_GROUP = "per_group"
    ONE_TIME = "one_time"
    FIXED_TOTAL = "fixed_total"
    ROUND_TRIP = "round_trip"
    DAILY = "daily"
    UNKNOWN = "unknown"


class BudgetCompleteness(enum.StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    INCOMPLETE = "incomplete"


class SynthesisStatus(enum.StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class BookingPriceStatus(enum.StrEnum):
    VERIFIED_OFFER = "verified_offer"
    SOURCED_INDICATIVE = "sourced_indicative"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"


class AccommodationTier(enum.StrEnum):
    BUDGET = "budget"
    MIDRANGE = "midrange"
    PREMIUM = "premium"


class BudgetFitStatus(enum.StrEnum):
    WITHIN_BUDGET = "within_budget"
    ESTIMATED_WITHIN_BUDGET = "estimated_within_budget"
    NEAR_BUDGET = "near_budget"
    OVER_BUDGET = "over_budget"
    INCOMPLETE_ESTIMATE = "incomplete_estimate"
    CONVERSION_UNAVAILABLE = "conversion_unavailable"
    STALE_FX = "stale_fx"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class TaxesStatus(enum.StrEnum):
    INCLUDED = "included"
    EXCLUDED = "excluded"
    UNKNOWN = "unknown"


class BookingCategoryState(enum.StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


class ResearchRunType(enum.StrEnum):
    FULL = "full"
    CATEGORY_RETRY = "category_retry"


class ResearchCompletenessStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


class AttractionUserState(enum.StrEnum):
    MUST_VISIT = "must_visit"
    SELECTED = "selected"
    EXCLUDED = "excluded"
    RECOMMENDED = "recommended"


RESEARCH_TOP_LEVEL_CATEGORIES: tuple[str, ...] = (
    "insights",
    "attractions",
    "accommodation",
    "transportation",
    "practical_info",
    "pricing",
    "images",
)

RESEARCH_RETRYABLE_CATEGORIES: tuple[str, ...] = (
    *RESEARCH_TOP_LEVEL_CATEGORIES,
    "flights",
    "trains",
    "transfers",
)


class CategoryResearchStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=60)
    status: BookingCategoryState = BookingCategoryState.COMPLETED
    completeness: ResearchCompletenessStatus | None = None
    message: str | None = Field(default=None, max_length=300)
    option_count: int = Field(default=0, ge=0)
    last_researched_at: datetime | None = None
    retryable: bool = True
    outdated: bool = False
    outdated_reason: str | None = Field(default=None, max_length=200)
    last_error: str | None = Field(default=None, max_length=300)


class ExternalLinkSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=2000)
    provider: str = Field(min_length=1, max_length=80)
    link_type: str = Field(default="search", max_length=32)
    is_external: bool = True
    is_search_link: bool = False
    availability_note: str | None = Field(default=None, max_length=200)


class ImageCandidateSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(max_length=80)
    entity_type: str | None = Field(default=None, max_length=40)
    entity_id: str | None = Field(default=None, max_length=120)
    image_url: str | None = Field(default=None, max_length=2000)
    image_search_url: str | None = Field(default=None, max_length=2000)
    source_name: str | None = Field(default=None, max_length=120)
    source_url: str | None = Field(default=None, max_length=2000)
    source_domain: str | None = Field(default=None, max_length=120)
    alt_text: str | None = Field(default=None, max_length=300)
    attribution: str | None = Field(default=None, max_length=300)
    license: str | None = Field(default=None, max_length=120)
    license_url: str | None = Field(default=None, max_length=2000)
    reuse_status: str = Field(default="discovery_only", max_length=40)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    discovered_at: datetime | None = None
    validated_at: datetime | None = None
    image_status: str = Field(default="discovery_only", max_length=40)
    is_primary: bool = True


class ImageMetadataSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    entity_type: str | None = Field(default=None, max_length=40)
    entity_id: str | None = Field(default=None, max_length=120)
    image_url: str | None = Field(default=None, max_length=2000)
    image_search_url: str | None = Field(default=None, max_length=2000)
    source_name: str | None = Field(default=None, max_length=120)
    source_url: str | None = Field(default=None, max_length=2000)
    source_domain: str | None = Field(default=None, max_length=120)
    alt_text: str | None = Field(default=None, max_length=300)
    attribution: str | None = Field(default=None, max_length=300)
    license: str | None = Field(default=None, max_length=120)
    license_url: str | None = Field(default=None, max_length=2000)
    reuse_status: str = Field(default="discovery_only", max_length=40)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    discovered_at: datetime | None = None
    validated_at: datetime | None = None
    image_status: str = Field(default="discovery_only", max_length=40)
    is_primary: bool = True
    candidates: list[ImageCandidateSchema] = Field(default_factory=list, max_length=5)


class ResearchSource(BaseModel):
    """A source that was actually retrieved during research."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16)
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2000)
    publisher: str | None = Field(default=None, max_length=200)
    domain: str = Field(min_length=1, max_length=200)
    category: SourceCategory = SourceCategory.OTHER
    source_type: EvidenceSourceType = EvidenceSourceType.UNKNOWN
    trust_level: EvidenceTrustLevel = EvidenceTrustLevel.UNVERIFIED
    confidence: float = Field(default=0.5, ge=0, le=1)
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    retrieved_at: datetime
    published_at: str | None = Field(default=None, max_length=40)
    section: str = Field(default="general", max_length=60)
    content_hash: str | None = Field(default=None, max_length=64)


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
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class Attraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1200)
    location: str | None = Field(default=None, max_length=200)
    geographic_zone: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    coordinate_source: CoordinateSource | None = None
    coordinate_confidence: CoordinateConfidence | None = None
    normalized_location: NormalizedLocation | None = None
    opening_hours: str | None = Field(default=None, max_length=200)
    estimated_duration: str | None = Field(default=None, max_length=80)
    estimated_duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    price_note: str | None = Field(default=None, max_length=200)
    price_amount: float | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_unit: str | None = Field(default=None, max_length=60)
    price_scope: PriceScope = PriceScope.PER_PERSON
    canonical_money: CanonicalMoney | None = None
    best_time: str | None = Field(default=None, max_length=200)
    is_day_trip: bool = False
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    image: ImageMetadataSchema | None = None
    last_researched_at: datetime | None = None
    confidence_status: DataConfidence = DataConfidence.ESTIMATED

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _sanitize_geo_coords(self) -> Attraction:
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        if lat is None or lon is None:
            if self.coordinate_source not in (None, "unknown"):
                object.__setattr__(self, "coordinate_source", "unknown")
            if self.coordinate_confidence not in (None, "unknown"):
                object.__setattr__(self, "coordinate_confidence", "unknown")
        return self


class LocalExperience(BaseModel):
    """A food, market, tour or neighbourhood experience recommended for the trip."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1200)
    location: str | None = Field(default=None, max_length=200)
    geographic_zone: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    coordinate_source: CoordinateSource | None = None
    coordinate_confidence: CoordinateConfidence | None = None
    normalized_location: NormalizedLocation | None = None
    estimated_duration: str | None = Field(default=None, max_length=80)
    price_note: str | None = Field(default=None, max_length=200)
    price_amount: float | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_unit: str | None = Field(default=None, max_length=60)
    price_scope: PriceScope = PriceScope.PER_PERSON
    canonical_money: CanonicalMoney | None = None
    best_for: str | None = Field(default=None, max_length=300)
    is_day_trip: bool = False
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    image: ImageMetadataSchema | None = None
    last_researched_at: datetime | None = None
    confidence_status: DataConfidence = DataConfidence.ESTIMATED

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _sanitize_geo_coords(self) -> LocalExperience:
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        if lat is None or lon is None:
            if self.coordinate_source not in (None, "unknown"):
                object.__setattr__(self, "coordinate_source", "unknown")
            if self.coordinate_confidence not in (None, "unknown"):
                object.__setattr__(self, "coordinate_confidence", "unknown")
        return self


class RestaurantRecommendation(BaseModel):
    """Structured local restaurant or food-spot recommendation."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    cuisine: str = Field(default="Local Cuisine", max_length=100)
    area: str | None = Field(default=None, max_length=160)
    geographic_zone: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    coordinate_source: CoordinateSource | None = None
    coordinate_confidence: CoordinateConfidence | None = None
    normalized_location: NormalizedLocation | None = None
    description: str = Field(min_length=1, max_length=800)
    meal_types: list[str] = Field(default_factory=list, max_length=4)
    opening_hours: str | None = Field(default=None, max_length=200)
    price_note: str | None = Field(default=None, max_length=200)
    price_amount: float | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_unit: str | None = Field(default=None, max_length=60)
    price_scope: PriceScope = PriceScope.PER_PERSON
    canonical_money: CanonicalMoney | None = None
    price_tier: Literal["budget", "midrange", "premium", "unknown"] = "unknown"
    affordability_status: Literal["within_budget", "above_budget", "unverified"] = "unverified"
    dietary_tags: list[str] = Field(default_factory=list, max_length=8)
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    image: ImageMetadataSchema | None = None
    confidence_status: DataConfidence = DataConfidence.ESTIMATED

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _sanitize_geo_coords(self) -> RestaurantRecommendation:
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        if lat is None or lon is None:
            if self.coordinate_source not in (None, "unknown"):
                object.__setattr__(self, "coordinate_source", "unknown")
            if self.coordinate_confidence not in (None, "unknown"):
                object.__setattr__(self, "coordinate_confidence", "unknown")
        return self


class DayTripOption(BaseModel):
    """An excursion or overnight side-trip outside the main city core."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    region: str | None = Field(default=None, max_length=160)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    coordinate_source: CoordinateSource | None = None
    coordinate_confidence: CoordinateConfidence | None = None
    normalized_location: NormalizedLocation | None = None
    description: str = Field(min_length=1, max_length=1200)
    distance_note: str | None = Field(default=None, max_length=160)
    travel_time_note: str | None = Field(default=None, max_length=160)
    recommended_duration: str | None = Field(default=None, max_length=120)
    price_note: str | None = Field(default=None, max_length=200)
    price_amount: float | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_unit: str | None = Field(default=None, max_length=60)
    price_scope: PriceScope = PriceScope.PER_GROUP
    canonical_money: CanonicalMoney | None = None
    highlights: list[str] = Field(default_factory=list, max_length=6)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    image: ImageMetadataSchema | None = None
    confidence_status: DataConfidence = DataConfidence.ESTIMATED

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _sanitize_geo_coords(self) -> DayTripOption:
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        if lat is None or lon is None:
            if self.coordinate_source not in (None, "unknown"):
                object.__setattr__(self, "coordinate_source", "unknown")
            if self.coordinate_confidence not in (None, "unknown"):
                object.__setattr__(self, "coordinate_confidence", "unknown")
        return self


class FeasibilityStatus(enum.StrEnum):
    FEASIBLE = "feasible"
    MULTIMODAL_REQUIRED = "multimodal_required"
    SEASONAL_OR_CONDITIONAL = "seasonal_or_conditional"
    INFEASIBLE = "infeasible"
    UNKNOWN = "unknown"


class RouteSupportStatus(enum.StrEnum):
    SUPPORTED = "supported"
    UNVERIFIED = "unverified"
    UNAVAILABLE = "unavailable"


class ScheduleStatus(enum.StrEnum):
    VERIFIED = "verified"
    UNAVAILABLE = "unavailable"


class RoadRoutingMetadata(BaseModel):
    """Calculated road-network distance/duration estimate from OpenRouteService.

    Represents road-network routing geometry and baseline (non-traffic) driving
    estimates only; does NOT verify passenger service, schedules, or fares.
    """

    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(default="openrouteservice", max_length=60)
    source_url: str = Field(
        default="https://api.heigit.org/openrouteservice/v2/directions/driving-car",
        max_length=500,
    )
    routing_profile: str = Field(default="driving-car", max_length=40)
    origin: str | None = Field(default=None, max_length=160)
    destination: str | None = Field(default=None, max_length=160)
    origin_coordinates: tuple[float, float] | None = None
    destination_coordinates: tuple[float, float] | None = None
    estimated_distance: float = Field(ge=0)
    distance_unit: str = Field(default="meters", max_length=24)
    estimated_duration: float = Field(ge=0)
    duration_unit: str = Field(default="seconds", max_length=24)
    route_geometry: list[tuple[float, float]] = Field(default_factory=list, max_length=250)
    retrieved_at: datetime
    freshness: str = Field(default="current", max_length=24)
    reliability: str = Field(default="estimated", max_length=24)
    attribution: str = Field(
        default="© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors",
        max_length=240,
    )
    caveats: list[str] = Field(default_factory=list, max_length=8)


class TransportSegment(BaseModel):
    """Single leg within a single-mode or multimodal transportation option."""

    model_config = ConfigDict(extra="forbid")

    origin: str | None = Field(default=None, max_length=160)
    destination: str | None = Field(default=None, max_length=160)
    mode: str = Field(min_length=1, max_length=60)
    operator: str | None = Field(default=None, max_length=160)
    duration_note: str | None = Field(default=None, max_length=120)
    transfer_details: str | None = Field(default=None, max_length=240)
    schedule_status: ScheduleStatus = ScheduleStatus.UNAVAILABLE
    price_amount: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_status: BookingPriceStatus = BookingPriceStatus.UNAVAILABLE
    road_routing: RoadRoutingMetadata | None = None
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)


class TransportOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    cost_estimate: str | None = Field(default=None, max_length=200)
    tips: str | None = Field(default=None, max_length=400)
    feasibility_status: FeasibilityStatus = FeasibilityStatus.UNKNOWN
    feasibility_note: str | None = Field(default=None, max_length=300)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class TransportRouteOption(BaseModel):
    """Structured flight, train, or intercity travel option from departure location."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    mode: str = Field(min_length=1, max_length=60)
    departure_location: str | None = Field(default=None, max_length=160)
    arrival_location: str | None = Field(default=None, max_length=160)
    origin_code: str | None = Field(default=None, max_length=16)
    destination_code: str | None = Field(default=None, max_length=16)
    operator: str | None = Field(default=None, max_length=160)
    train_number: str | None = Field(default=None, max_length=40)
    departure_time: str | None = Field(default=None, max_length=40)
    arrival_time: str | None = Field(default=None, max_length=40)
    duration_note: str | None = Field(default=None, max_length=120)
    stops: int | None = Field(default=None, ge=0, le=10)
    cabin_or_class: str | None = Field(default=None, max_length=80)
    price_note: str | None = Field(default=None, max_length=200)
    price_amount: float | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_unit: str | None = Field(default=None, max_length=60)
    price_scope: PriceScope = PriceScope.ROUND_TRIP
    canonical_money: CanonicalMoney | None = None
    price_status: BookingPriceStatus = BookingPriceStatus.ESTIMATED
    feasibility_status: FeasibilityStatus = FeasibilityStatus.UNKNOWN
    feasibility_note: str | None = Field(default=None, max_length=300)
    route_support_status: RouteSupportStatus = RouteSupportStatus.UNVERIFIED
    schedule_status: ScheduleStatus = ScheduleStatus.UNAVAILABLE
    segments: list[TransportSegment] = Field(default_factory=list, max_length=6)
    road_routing: RoadRoutingMetadata | None = None
    is_selected: bool = False
    listing_url: str | None = Field(default=None, max_length=2000)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    last_researched_at: datetime | None = None
    confidence_status: DataConfidence = DataConfidence.ESTIMATED


class TransferOption(BaseModel):
    """Airport, railway station, or local transfer option."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    transfer_category: str = Field(default="transfer", max_length=40)
    name: str = Field(min_length=1, max_length=160)
    provider: str | None = Field(default=None, max_length=100)
    route: str | None = Field(default=None, max_length=240)
    description: str = Field(min_length=1, max_length=600)
    duration_note: str | None = Field(default=None, max_length=120)
    price_note: str | None = Field(default=None, max_length=200)
    price_amount: float | None = Field(default=None, ge=0)
    price_min: float | None = Field(default=None, ge=0)
    price_max: float | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, max_length=8)
    price_unit: str | None = Field(default=None, max_length=60)
    price_scope: PriceScope = PriceScope.ONE_TIME
    canonical_money: CanonicalMoney | None = None
    price_status: BookingPriceStatus = BookingPriceStatus.ESTIMATED
    is_approximate: bool = True
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    last_researched_at: datetime | None = None


class Transportation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overview: str = Field(min_length=1, max_length=1200)
    options: list[TransportOption] = Field(default_factory=list, max_length=8)
    routes: list[TransportRouteOption] = Field(default_factory=list, max_length=8)
    transfers: list[TransferOption] = Field(default_factory=list, max_length=6)

    @field_validator("overview", mode="before")
    @classmethod
    def _ensure_non_empty_overview(cls, value: Any) -> str:
        if isinstance(value, str) and value.strip():
            return value.strip()
        return "Local and intercity transport options based on destination findings."


class AccommodationArea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=1000)
    price_range: str | None = Field(default=None, max_length=200)
    best_for: str | None = Field(default=None, max_length=300)
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)


class HotelOption(BaseModel):
    """Structured hotel/resort option with comparison fields and external booking links."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    area: str | None = Field(default=None, max_length=160)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    coordinate_source: CoordinateSource | None = None
    coordinate_confidence: CoordinateConfidence | None = None
    normalized_location: NormalizedLocation | None = None
    accommodation_type: str = Field(default="Hotel", max_length=80)
    description: str | None = Field(default=None, max_length=800)
    amenities: list[str] = Field(default_factory=list, max_length=12)
    room_info: str | None = Field(default=None, max_length=200)
    price_per_night: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    price_scope: PriceScope = PriceScope.PER_ROOM_PER_NIGHT
    pricing_unit: str | None = Field(default=None, max_length=40)
    source_amount: float | None = Field(default=None, ge=0)
    source_currency: str | None = Field(default=None, max_length=8)
    price_range_min: float | None = Field(default=None, ge=0)
    price_range_max: float | None = Field(default=None, ge=0)
    total_stay_price: float | None = Field(default=None, ge=0)
    total_stay_price_min: float | None = Field(default=None, ge=0)
    total_stay_price_max: float | None = Field(default=None, ge=0)
    canonical_money: CanonicalMoney | None = None
    nights: int | None = Field(default=None, ge=1)
    price_status: BookingPriceStatus = BookingPriceStatus.ESTIMATED
    price_note: str | None = Field(default=None, max_length=200)
    taxes_note: str | None = Field(default=None, max_length=200)
    taxes_included: bool | None = None
    taxes_status: TaxesStatus = TaxesStatus.UNKNOWN
    is_starting_price: bool = False
    checkin_date: str | None = Field(default=None, max_length=20)
    checkout_date: str | None = Field(default=None, max_length=20)
    guests: int | None = Field(default=None, ge=1, le=50)
    rooms: int | None = Field(default=None, ge=1, le=20)
    tier: AccommodationTier | None = None
    budget_fit: BudgetFitStatus | None = None
    budget_fit_note: str | None = Field(default=None, max_length=240)
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    rating_source: str | None = Field(default=None, max_length=100)
    provider: str | None = Field(default=None, max_length=100)
    source_name: str | None = Field(default=None, max_length=120)
    listing_url: str | None = Field(default=None, max_length=2000)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    informational_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)
    image: ImageMetadataSchema | None = None
    last_checked_at: datetime | None = None
    confidence_status: DataConfidence = DataConfidence.ESTIMATED
    matches_budget: bool | None = None
    recommendation_label: str | None = Field(default=None, max_length=60)
    rank_score: float | None = Field(default=None, ge=0, le=100)
    is_selected: bool = False
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    source_urls: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _sanitize_geo_coords(self) -> HotelOption:
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        if lat is None or lon is None:
            if self.coordinate_source not in (None, "unknown"):
                object.__setattr__(self, "coordinate_source", "unknown")
            if self.coordinate_confidence not in (None, "unknown"):
                object.__setattr__(self, "coordinate_confidence", "unknown")
        return self


class AccommodationTierSummary(BaseModel):
    """Summary metrics, evidence status, and budget fit for one accommodation tier."""

    model_config = ConfigDict(extra="forbid")

    tier: AccommodationTier
    label: str = Field(min_length=1, max_length=60)
    nightly_min: float | None = Field(default=None, ge=0)
    nightly_max: float | None = Field(default=None, ge=0)
    total_stay_min: float | None = Field(default=None, ge=0)
    total_stay_max: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    nights: int = Field(default=1, ge=1)
    rooms: int = Field(default=1, ge=1)
    guests: int = Field(default=1, ge=1)
    price_status: BookingPriceStatus = BookingPriceStatus.UNAVAILABLE
    confidence_status: DataConfidence = DataConfidence.UNKNOWN
    option_count: int = Field(default=0, ge=0)
    recommended_option_id: str | None = Field(default=None, max_length=80)
    recommended_option_name: str | None = Field(default=None, max_length=200)
    is_recommended_tier: bool = False
    budget_fit: BudgetFitStatus = BudgetFitStatus.INSUFFICIENT_EVIDENCE
    is_estimated: bool = True
    explanation: str = Field(default="", max_length=600)
    assumptions: list[str] = Field(default_factory=list, max_length=6)
    booking_links: list[ExternalLinkSchema] = Field(default_factory=list, max_length=6)


class Accommodation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overview: str = Field(min_length=1, max_length=1200)
    areas: list[AccommodationArea] = Field(default_factory=list, max_length=8)
    hotels: list[HotelOption] = Field(default_factory=list, max_length=8)
    tiers: list[AccommodationTierSummary] = Field(default_factory=list, max_length=3)
    recommended_tier: AccommodationTier | None = None
    tier_recommendation_reason: str | None = Field(default=None, max_length=500)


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
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class BudgetBreakdownItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=80)
    amount: float | None = Field(default=None, ge=0)
    amount_min: float | None = Field(default=None, ge=0)
    amount_max: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    scope: PriceScope = PriceScope.ONE_TIME
    is_missing: bool = False
    note: str | None = Field(default=None, max_length=300)
    pricing_basis: str | None = Field(default=None, max_length=40)
    unit_amount: float | None = Field(default=None, ge=0)
    nights: int | None = Field(default=None, ge=1)
    rooms: int | None = Field(default=None, ge=1)
    travellers: int | None = Field(default=None, ge=1)
    price_source: str | None = Field(default=None, max_length=40)
    confidence_status: DataConfidence | None = None
    source_url: str | None = Field(default=None, max_length=2000)
    calculation_label: str | None = Field(default=None, max_length=240)
    assumption_note: str | None = Field(default=None, max_length=240)
    original_amount: float | None = Field(default=None, ge=0)
    original_currency: str | None = Field(default=None, max_length=8)
    converted_amount: float | None = Field(default=None, ge=0)
    fx_rate: float | None = Field(default=None, gt=0)
    fx_rate_date: str | None = Field(default=None, max_length=20)
    fx_provider: str | None = Field(default=None, max_length=40)
    conversion_status: str | None = Field(default=None, max_length=24)
    canonical_money: CanonicalMoney | None = None
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)

    @field_validator("scope", mode="before")
    @classmethod
    def _normalize_scope(cls, value: Any) -> PriceScope:
        if isinstance(value, PriceScope):
            return value
        if not isinstance(value, str) or not value.strip():
            return PriceScope.ONE_TIME
        normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
        alias_map = {
            "total": PriceScope.FIXED_TOTAL,
            "trip_total": PriceScope.FIXED_TOTAL,
            "per_trip": PriceScope.FIXED_TOTAL,
            "fixed": PriceScope.FIXED_TOTAL,
            "per_stay": PriceScope.PER_BOOKING,
            "per_night": PriceScope.DAILY,
        }
        if normalized in alias_map:
            return alias_map[normalized]
        try:
            return PriceScope(normalized)
        except ValueError:
            return PriceScope.UNKNOWN


class BudgetDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str | None = Field(default=None, max_length=8)
    total_estimate: float | None = Field(default=None, ge=0)
    per_person_estimate: float | None = Field(default=None, ge=0)
    breakdown: list[BudgetBreakdownItem] = Field(default_factory=list, max_length=12)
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
    completeness_status: BudgetCompleteness = BudgetCompleteness.PARTIAL
    missing_categories: list[str] = Field(default_factory=list)
    remaining_budget: float | None = None
    shortfall_amount: float | None = Field(default=None, ge=0)
    accommodation_estimate: float | None = Field(default=None, ge=0)
    accommodation_estimate_min: float | None = Field(default=None, ge=0)
    accommodation_estimate_max: float | None = Field(default=None, ge=0)
    budget_fit: BudgetFitStatus = BudgetFitStatus.INSUFFICIENT_EVIDENCE
    budget_fit_explanation: str | None = Field(default=None, max_length=500)
    adjustment_suggestions: list[str] = Field(default_factory=list, max_length=6)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    nights: int | None = Field(default=None, ge=1)
    rooms: int | None = Field(default=None, ge=1)
    travellers: int | None = Field(default=None, ge=1)
    unconverted_currencies: dict[str, float] = Field(default_factory=dict)
    verified_subtotal: float | None = Field(default=None, ge=0)
    estimated_subtotal: float | None = Field(default=None, ge=0)
    unpriced_categories: list[str] = Field(default_factory=list)
    unconverted_categories: list[str] = Field(default_factory=list)
    has_stale_fx: bool = False
    fx_disclaimer: str | None = Field(default=None, max_length=400)
    fx_rates_used: list[dict[str, Any]] = Field(default_factory=list)


class ResearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: str = Field(min_length=1, max_length=160)
    overview: str = Field(min_length=1, max_length=2000)
    highlights: list[str] = Field(default_factory=list, max_length=8)
    insights: list[DestinationInsight] = Field(default_factory=list, max_length=8)
    attractions: list[Attraction] = Field(default_factory=list, max_length=14)
    local_experiences: list[LocalExperience] = Field(default_factory=list, max_length=8)
    restaurants: list[RestaurantRecommendation] = Field(default_factory=list, max_length=8)
    day_trips: list[DayTripOption] = Field(default_factory=list, max_length=6)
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
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    destination_image: ImageMetadataSchema | None = None
    category_statuses: list[CategoryResearchStatus] = Field(default_factory=list, max_length=16)
    booking_selection_note: str | None = Field(default=None, max_length=400)
    synthesis_status: SynthesisStatus = SynthesisStatus.COMPLETE
    completeness_status: ResearchCompletenessStatus = ResearchCompletenessStatus.COMPLETE
    category_snapshots: dict[str, dict[str, Any]] = Field(default_factory=dict)
    research_notes: list[str] = Field(default_factory=list, max_length=8)
    last_researched_at: datetime | None = None
    destination_hierarchy: NormalizedLocation | None = None
    confirmed_destinations: list[str] = Field(default_factory=list, max_length=20)
    suggested_destinations: list[NormalizedLocation] = Field(default_factory=list, max_length=12)
    requires_destination_specificity: bool = False
    specificity_message: str | None = Field(default=None, max_length=400)
    destination_scope_mode: DestinationScopeMode = "auto"
    schema_version: str = RESEARCH_SCHEMA_VERSION
    pricing_disclaimer: str = RESEARCH_PRICING_DISCLAIMER
    _recovered_transport_slice: Transportation | None = PrivateAttr(default=None)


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
    run_type: ResearchRunType = ResearchRunType.FULL
    target_category: str | None = None
    completeness_status: ResearchCompletenessStatus = ResearchCompletenessStatus.PENDING
    stages: list[ResearchStage] = Field(default_factory=list)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    failure_reason: str | None = None
    previous_result_id: uuid.UUID | None = None
    idempotency_key: str | None = None
    created_at: datetime
    updated_at: datetime


class AttractionSelectionStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attraction_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    state: AttractionUserState
    matched_in_research: bool = True
    is_unconfirmed: bool = False
    updated_at: datetime | None = None


class ResearchOperationOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["completed", "partial", "failed", "running", "idle"]
    run_type: ResearchRunType | None = None
    target_category: str | None = None
    completeness_status: ResearchCompletenessStatus | None = None
    preserved_previous_result: bool = False
    reused_active_job: bool = False
    message: str | None = None


class ResearchLatestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: ResearchJobResponse | None = None
    result: ResearchContent | None = None
    active_jobs: list[ResearchJobResponse] = Field(default_factory=list)
    active_result_id: uuid.UUID | None = None
    previous_result_id: uuid.UUID | None = None
    outdated_categories: dict[str, str] = Field(default_factory=dict)
    attraction_selections: list[AttractionSelectionStatus] = Field(default_factory=list)
    operation_outcome: ResearchOperationOutcome | None = None


class ResearchDetailResponse(ResearchLatestResponse):
    pass


class StartResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(default=None, max_length=128)


class CategoryRetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(default=None, max_length=128)


class AttractionSelectionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attraction_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    state: AttractionUserState


class BookingSelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hotel_id: str | None = Field(default=None, max_length=80)
    route_id: str | None = Field(default=None, max_length=80)
