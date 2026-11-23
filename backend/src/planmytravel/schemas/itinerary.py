from __future__ import annotations

import datetime as dt
import enum
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from planmytravel.models.itinerary import ActivityType, ItineraryJobStatus, ItineraryStatus

# ============================================================================
# Generation & Attraction Review Schemas
# ============================================================================


class AttractionSelectionState(enum.StrEnum):
    RECOMMENDED = "recommended"
    MUST_VISIT = "must_visit"
    EXCLUDED = "excluded"


class AttractionCandidateResponse(BaseModel):
    id: str
    name: str
    category: str = "Attraction"
    description: str = ""
    latitude: float | None = None
    longitude: float | None = None
    estimated_duration_minutes: int | None = None
    cost_estimate: float | None = None
    currency: str = "USD"
    source_ids: list[str] = Field(default_factory=list)
    location_name: str | None = None
    geographic_zone: str | None = None
    opening_hours: str | None = None
    best_time_of_day: str | None = None
    is_day_trip: bool = False
    image_url: str | None = None
    image_search_url: str | None = None
    image_source_name: str | None = None
    image_source_url: str | None = None
    image_source_domain: str | None = None
    image_alt_text: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None
    image_license_url: str | None = None
    image_reuse_status: str | None = None
    booking_links: list[dict[str, Any]] = Field(default_factory=list)
    rating: float | None = None
    review_count: int | None = None
    confidence_status: str = "estimated"
    selection_state: str = "recommended"
    match_reasons: list[str] = Field(default_factory=list)


class AttractionReviewRequest(BaseModel):
    selections: dict[str, str] = Field(
        description="Candidate IDs mapped to 'recommended', 'must_visit', or 'excluded'"
    )


class ItineraryJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    status: ItineraryJobStatus
    itinerary_id: uuid.UUID | None = None
    shortlist: list[AttractionCandidateResponse] = Field(default_factory=list)
    user_selections: dict[str, str] = Field(default_factory=dict)
    last_error: str | None = None
    created_at: dt.datetime
    updated_at: dt.datetime


# ============================================================================
# Activity Schemas
# ============================================================================


class ActivityCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    activity_type: ActivityType = ActivityType.ACTIVITY
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    location_name: str | None = Field(default=None, max_length=255)
    location_address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    cost_amount: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default="USD", max_length=10)
    source_evidence_ids: list[str] = Field(default_factory=list)
    is_custom: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActivityUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    activity_type: ActivityType | None = None
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    location_name: str | None = Field(default=None, max_length=255)
    location_address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    cost_amount: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default=None, max_length=10)
    source_evidence_ids: list[str] | None = None
    is_custom: bool | None = None
    metadata: dict[str, Any] | None = None


class ActivityReorderRequest(BaseModel):
    activity_ids: list[uuid.UUID] = Field(min_length=1)


class ItineraryActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    day_id: uuid.UUID
    order_index: int
    title: str
    description: str | None = None
    activity_type: ActivityType
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = None
    location_name: str | None = None
    location_address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    cost_amount: float | None = None
    currency: str | None = None
    source_evidence_ids: list[str] = Field(default_factory=list)
    is_custom: bool = False
    is_manually_edited: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict, alias="metadata_")
    created_at: dt.datetime
    updated_at: dt.datetime


# ============================================================================
# Day Schemas
# ============================================================================


class DayCreateRequest(BaseModel):
    day_number: int = Field(ge=1)
    date: dt.date | None = None
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    notes: str | None = None
    activities: list[ActivityCreateRequest] = Field(default_factory=list)


class DayUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    date: dt.date | None = None
    description: str | None = None
    notes: str | None = None


class ItineraryDayResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    itinerary_id: uuid.UUID
    day_number: int
    date: dt.date | None = None
    title: str
    description: str | None = None
    notes: str | None = None
    activity_count: int = 0
    activities: list[ItineraryActivityResponse] = Field(default_factory=list)
    created_at: dt.datetime
    updated_at: dt.datetime


class ItineraryDayDetailResponse(ItineraryDayResponse):
    pass


# ============================================================================
# Itinerary Schemas
# ============================================================================


class ItineraryCreateRequest(BaseModel):
    title: str = Field(default="Trip Itinerary", max_length=255)
    description: str | None = None
    total_cost: float | None = Field(default=None, ge=0.0)
    currency: str = Field(default="USD", max_length=10)
    is_active: bool = True
    days: list[DayCreateRequest] = Field(default_factory=list)
    generation_metadata: dict[str, Any] = Field(default_factory=dict)


class ItineraryUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    is_active: bool | None = None
    status: ItineraryStatus | None = None
    total_cost: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default=None, max_length=10)
    generation_metadata: dict[str, Any] | None = None


class ItineraryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    version_number: int
    is_active: bool
    status: ItineraryStatus
    title: str
    description: str | None = None
    total_cost: float | None = None
    currency: str
    days_count: int = 0
    activities_count: int = 0
    days: list[ItineraryDayResponse] = Field(default_factory=list)
    generation_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: dt.datetime
    updated_at: dt.datetime


class ItineraryVersionSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    version_number: int
    is_active: bool
    status: ItineraryStatus
    title: str
    days_count: int = 0
    activities_count: int = 0
    total_cost: float | None = None
    currency: str
    created_at: dt.datetime
    updated_at: dt.datetime
