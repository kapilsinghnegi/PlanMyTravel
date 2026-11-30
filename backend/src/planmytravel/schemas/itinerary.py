from __future__ import annotations

import datetime as dt
import enum
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from planmytravel.models.itinerary import (
    ActivityType,
    CheckpointSourceType,
    EditOperationType,
    ItineraryJobStatus,
    ItineraryStatus,
    ProposalStatus,
)
from planmytravel.planning.geo.hierarchy import sanitize_coordinates
from planmytravel.schemas.evidence import EvidenceRef, EvidenceSource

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
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)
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


class ItineraryJobCreateRequest(BaseModel):
    """Optional destination scope overrides when starting itinerary generation."""

    confirmed_destinations: list[str] | None = None
    destination_scope_mode: Literal["auto", "multi_region", "country_wide"] | None = None
    allow_broad_itinerary: bool = False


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
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    cost_amount: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default="USD", max_length=10)
    source_evidence_ids: list[str] = Field(default_factory=list)
    is_custom: bool = True
    is_must_visit: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    expected_version_number: int | None = Field(default=None, ge=1)

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _validate_coords_pair(self) -> ActivityCreateRequest:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude must be provided together.")
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        return self


class ActivityUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    activity_type: ActivityType | None = None
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    location_name: str | None = Field(default=None, max_length=255)
    location_address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    cost_amount: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default=None, max_length=10)
    source_evidence_ids: list[str] | None = None
    is_custom: bool | None = None
    is_must_visit: bool | None = None
    day_number: int | None = Field(default=None, ge=1)
    metadata: dict[str, Any] | None = None
    expected_version_number: int | None = Field(default=None, ge=1)

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _validate_coords_pair(self) -> ActivityUpdateRequest:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude must be provided together.")
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        return self


class ActivityReorderRequest(BaseModel):
    activity_ids: list[uuid.UUID] = Field(min_length=1)
    expected_version_number: int | None = Field(default=None, ge=1)


class ActivityMoveRequest(BaseModel):
    target_day_number: int = Field(ge=1)
    target_order_index: int | None = Field(default=None, ge=0)
    expected_version_number: int | None = Field(default=None, ge=1)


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
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    is_custom: bool = False
    is_manually_edited: bool = False
    manually_edited_fields: list[str] = Field(default_factory=list)
    is_must_visit: bool = False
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
    expected_version_number: int | None = Field(default=None, ge=1)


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
    version_summary: str | None = Field(default=None, max_length=500)
    generation_metadata: dict[str, Any] | None = None
    expected_version_number: int | None = Field(default=None, ge=1)


class ItineraryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    version_number: int
    is_active: bool
    is_head: bool = False
    is_currently_finalized: bool = False
    was_ever_finalized: bool = False
    status: ItineraryStatus
    title: str
    description: str | None = None
    total_cost: float | None = None
    currency: str
    version_summary: str | None = None
    source_type: CheckpointSourceType = CheckpointSourceType.INITIAL_GENERATION
    source_version_id: uuid.UUID | None = None
    parent_version_number: int | None = None
    change_stats: dict[str, int] = Field(default_factory=dict)
    idempotency_key: str | None = None
    finalized_at: dt.datetime | None = None
    reopened_at: dt.datetime | None = None
    days_count: int = 0
    activities_count: int = 0
    days: list[ItineraryDayResponse] = Field(default_factory=list)
    sources: list[EvidenceSource] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    generation_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: dt.datetime
    updated_at: dt.datetime


class ItineraryVersionSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    version_number: int
    is_active: bool
    is_head: bool = False
    is_currently_finalized: bool = False
    was_ever_finalized: bool = False
    status: ItineraryStatus
    title: str
    version_summary: str | None = None
    source_type: CheckpointSourceType = CheckpointSourceType.INITIAL_GENERATION
    source_version_id: uuid.UUID | None = None
    parent_version_number: int | None = None
    change_stats: dict[str, int] = Field(default_factory=dict)
    finalized_at: dt.datetime | None = None
    reopened_at: dt.datetime | None = None
    days_count: int = 0
    activities_count: int = 0
    total_cost: float | None = None
    currency: str
    created_at: dt.datetime
    updated_at: dt.datetime


# ============================================================================
# Unified Editing, Diff Preview, Versioning & Lifecycle Schemas (Task 5.4)
# ============================================================================


class EditOperationSchema(BaseModel):
    operation_type: EditOperationType
    day_number: int | None = Field(default=None, ge=1)
    target_day_number: int | None = Field(default=None, ge=1)
    activity_id: uuid.UUID | None = None
    ordered_activity_ids: list[uuid.UUID] | None = None
    target_order_index: int | None = Field(default=None, ge=0)
    title: str | None = Field(default=None, max_length=255)
    description: str | None = None
    activity_type: ActivityType | None = None
    start_time: str | None = Field(default=None, max_length=10)
    end_time: str | None = Field(default=None, max_length=10)
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    location_name: str | None = Field(default=None, max_length=255)
    location_address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    cost_amount: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default=None, max_length=10)
    source_evidence_ids: list[str] | None = None
    is_custom: bool | None = None
    is_must_visit: bool | None = None
    metadata: dict[str, Any] | None = None
    day_title: str | None = Field(default=None, max_length=255)
    day_date: dt.date | None = None
    day_description: str | None = None
    day_notes: str | None = None
    itinerary_title: str | None = Field(default=None, max_length=255)
    itinerary_description: str | None = None
    reason: str | None = Field(default=None, max_length=400)

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _reject_bool_coords(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Coordinate must be a finite number, not a boolean.")
        return value

    @model_validator(mode="after")
    def _validate_coords_pair(self) -> EditOperationSchema:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude must be provided together.")
        lat, lon, _, _ = sanitize_coordinates(
            self.latitude, self.longitude, reject_null_island=True
        )
        object.__setattr__(self, "latitude", lat)
        object.__setattr__(self, "longitude", lon)
        return self


class FieldConflictDetailSchema(BaseModel):
    conflict_key: str
    field: str
    existing_value: str | None = None
    proposed_value: str | None = None
    resolution: Literal["preserve_manual", "allow_ai"] = "preserve_manual"


class ManualEditConflictSchema(BaseModel):
    activity_id: uuid.UUID
    activity_title: str
    day_number: int
    conflicting_fields: list[str] = Field(default_factory=list)
    field_conflicts: list[FieldConflictDetailSchema] = Field(default_factory=list)
    resolution: str = "preserved_manual_edit"
    message: str


class PreviewDiffItemSchema(BaseModel):
    change_type: str  # "added" | "removed" | "modified" | "moved" | "reordered"
    day_number: int
    target_day_number: int | None = None
    activity_id: uuid.UUID | None = None
    title: str
    before_timing: str | None = None
    after_timing: str | None = None
    before_location: str | None = None
    after_location: str | None = None
    before_cost: float | None = None
    after_cost: float | None = None
    currency: str | None = None
    changed_fields: list[str] = Field(default_factory=list)
    protected_fields_preserved: list[str] = Field(default_factory=list)


class PreviewDayDiffSchema(BaseModel):
    day_number: int
    before_title: str | None = None
    after_title: str | None = None
    before_date: dt.date | None = None
    after_date: dt.date | None = None
    before_description: str | None = None
    after_description: str | None = None


class PreviewDiffSchema(BaseModel):
    items: list[PreviewDiffItemSchema] = Field(default_factory=list)
    day_changes: list[PreviewDayDiffSchema] = Field(default_factory=list)
    metadata_changes: list[str] = Field(default_factory=list)
    content_changed: bool = True
    has_metadata_only_changes: bool = False


class BudgetImpactSchema(BaseModel):
    before_total: float | None = None
    after_total: float | None = None
    delta: float | None = None
    currency: str = "USD"
    budget_limit: float | None = None
    within_budget_before: bool | None = None
    within_budget_after: bool | None = None
    completeness_status: str = "partial"
    explanation: str | None = None


class TravelTimeImpactSchema(BaseModel):
    before_total_minutes: int = 0
    after_total_minutes: int = 0
    delta_minutes: int = 0
    affected_days: list[int] = Field(default_factory=list)


class ValidationSummarySchema(BaseModel):
    is_valid: bool = True
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    feasibility_score_before: int | None = None
    feasibility_score_after: int | None = None


class ItineraryEditProposalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    base_itinerary_id: uuid.UUID
    base_version_number: int
    status: ProposalStatus
    user_request: str
    operations: list[EditOperationSchema] = Field(default_factory=list)
    affected_days: list[int] = Field(default_factory=list)
    explanation: str = ""
    preview_diff: PreviewDiffSchema = Field(default_factory=PreviewDiffSchema)
    budget_impact: BudgetImpactSchema = Field(default_factory=BudgetImpactSchema)
    travel_time_impact: TravelTimeImpactSchema = Field(default_factory=TravelTimeImpactSchema)
    validation_results: ValidationSummarySchema = Field(default_factory=ValidationSummarySchema)
    manual_conflicts: list[ManualEditConflictSchema] = Field(default_factory=list)
    resulting_itinerary_id: uuid.UUID | None = None
    decided_at: dt.datetime | None = None
    created_at: dt.datetime
    updated_at: dt.datetime


class CreateProposalRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    expected_version_number: int | None = Field(default=None, ge=1)


class ApproveProposalRequest(BaseModel):
    expected_version_number: int | None = Field(default=None, ge=1)
    conflict_resolutions: dict[str, Literal["preserve_manual", "allow_ai"]] = Field(
        default_factory=dict
    )
    idempotency_key: str | None = Field(default=None, max_length=128)


class ApproveProposalResponse(BaseModel):
    itinerary: ItineraryResponse
    proposal: ItineraryEditProposalResponse
    checkpoint_created: bool = True


class ReviseProposalRequest(BaseModel):
    feedback: str = Field(min_length=1, max_length=2000)


class RestoreVersionRequest(BaseModel):
    expected_active_version_number: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = Field(default=None, max_length=128)


class CheckpointRequest(BaseModel):
    summary: str | None = Field(default=None, max_length=500)
    expected_version_number: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = Field(default=None, max_length=128)


class SaveCheckpointRequest(BaseModel):
    operations: list[EditOperationSchema] = Field(default_factory=list)
    summary: str | None = Field(default=None, max_length=500)
    expected_version_number: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = Field(default=None, max_length=128)


class SaveCheckpointResponse(BaseModel):
    itinerary: ItineraryResponse
    checkpoint_created: bool
    message: str


class FinalizeRequest(BaseModel):
    expected_version_number: int | None = Field(default=None, ge=1)


class PublicationStatusResponse(BaseModel):
    trip_id: uuid.UUID
    head_itinerary_id: uuid.UUID | None = None
    head_version_number: int | None = None
    head_status: ItineraryStatus | None = None
    is_head_finalized: bool = False
    official_itinerary_id: uuid.UUID | None = None
    official_version_number: int | None = None
    official_finalized_at: dt.datetime | None = None
    has_unpublished_draft_changes: bool = False


class ItineraryExportResponse(BaseModel):
    exported_at: dt.datetime
    trip_id: uuid.UUID
    itinerary_id: uuid.UUID
    version_number: int
    source_type: CheckpointSourceType
    is_head: bool
    is_currently_finalized: bool
    was_ever_finalized: bool
    parent_version_number: int | None = None
    version_summary: str | None = None
    itinerary: ItineraryResponse


class ItineraryComparisonResponse(BaseModel):
    base_version: ItineraryVersionSummaryResponse
    target_version: ItineraryVersionSummaryResponse
    diff: PreviewDiffSchema
    budget_impact: BudgetImpactSchema
    travel_time_impact: TravelTimeImpactSchema
