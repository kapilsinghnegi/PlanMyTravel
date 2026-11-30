from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from planmytravel.models.booking import (
    BookingCategory,
    BookingPriceFreshness,
    BookingStatus,
)
from planmytravel.planning.booking import EXTERNAL_BOOKING_DISCLAIMER, validate_external_booking_url
from planmytravel.planning.money import CanonicalMoney
from planmytravel.schemas.evidence import EvidenceRef, EvidenceSource

BookingReadinessState = Literal[
    "planning_complete",
    "bookings_pending",
    "partially_booked",
    "booking_checklist_complete",
]


class BookingAlternativeLink(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=2000)
    provider: str = Field(min_length=1, max_length=80)
    link_type: str = Field(default="search_results", max_length=32)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        validated = validate_external_booking_url(value)
        if validated is None:
            raise ValueError("Alternative link URL must be a valid public HTTP(S) URL.")
        return validated


class TripBookingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trip_id: uuid.UUID
    category: BookingCategory
    title: str
    description: str | None = None
    booking_status: BookingStatus
    is_manual: bool = False
    needs_review: bool = False
    review_reason: str | None = None
    travel_dates_label: str | None = None

    external_provider_name: str | None = None
    external_booking_url: str | None = None
    primary_link_type: str = "unavailable"
    alternative_links: list[BookingAlternativeLink] = Field(default_factory=list)

    price_amount: float | None = None
    currency: str | None = None
    price_unit: str | None = None
    converted_amount: float | None = None
    display_currency: str | None = None
    fx_rate: float | None = None
    fx_rate_date: dt.date | None = None
    fx_provider: str | None = None
    conversion_status: str | None = None
    canonical_money: CanonicalMoney | None = None
    price_status: BookingPriceFreshness = BookingPriceFreshness.UNAVAILABLE
    price_source_name: str | None = None
    price_source_url: str | None = None
    price_retrieved_at: dt.datetime | None = None
    price_valid_until: dt.datetime | None = None
    price_assumptions: str | None = None

    booking_reference: str | None = None
    user_notes: str | None = None

    source_activity_id: uuid.UUID | None = None
    source_accommodation_id: str | None = None
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    created_at: dt.datetime
    updated_at: dt.datetime


class BookingCategoryReadiness(BaseModel):
    category: BookingCategory
    total_items: int = 0
    required_count: int = 0
    booked_count: int = 0
    pending_count: int = 0
    skipped_count: int = 0
    not_required_count: int = 0
    needs_review_count: int = 0


class BookingReadinessResponse(BaseModel):
    trip_id: uuid.UUID
    readiness_state: BookingReadinessState
    status_label: str
    summary: str
    disclaimer: str = EXTERNAL_BOOKING_DISCLAIMER
    total_items: int = 0
    required_count: int = 0
    booked_count: int = 0
    pending_count: int = 0
    skipped_count: int = 0
    not_required_count: int = 0
    needs_review_count: int = 0
    completion_ratio: float = 0.0
    outstanding_categories: list[BookingCategory] = Field(default_factory=list)
    categories: list[BookingCategoryReadiness] = Field(default_factory=list)


class TripBookingsListResponse(BaseModel):
    trip_id: uuid.UUID
    bookings: list[TripBookingResponse] = Field(default_factory=list)
    readiness: BookingReadinessResponse
    sources: list[EvidenceSource] = Field(default_factory=list)
    fx_disclaimer: str | None = None


class BookingSyncResponse(BaseModel):
    trip_id: uuid.UUID
    created_count: int = 0
    updated_count: int = 0
    preserved_booked_count: int = 0
    needs_review_count: int = 0
    bookings: list[TripBookingResponse] = Field(default_factory=list)
    readiness: BookingReadinessResponse
    sources: list[EvidenceSource] = Field(default_factory=list)
    fx_disclaimer: str | None = None


class CreateBookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: BookingCategory
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    booking_status: BookingStatus = BookingStatus.PENDING
    travel_dates_label: str | None = Field(default=None, max_length=200)
    external_provider_name: str | None = Field(default=None, max_length=120)
    external_booking_url: str | None = Field(default=None, max_length=2000)
    price_amount: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=10)
    price_unit: str | None = Field(default=None, max_length=60)
    price_source_name: str | None = Field(default=None, max_length=120)
    price_source_url: str | None = Field(default=None, max_length=2000)
    price_assumptions: str | None = Field(default=None, max_length=500)
    booking_reference: str | None = Field(default=None, max_length=160)
    user_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Title cannot be empty")
        return cleaned

    @field_validator("external_booking_url", "price_source_url")
    @classmethod
    def _validate_urls(cls, value: str | None) -> str | None:
        return validate_external_booking_url(value)

    @field_validator("currency")
    @classmethod
    def _clean_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class UpdateBookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: BookingCategory | None = None
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    booking_status: BookingStatus | None = None
    needs_review: bool | None = None
    travel_dates_label: str | None = Field(default=None, max_length=200)
    external_provider_name: str | None = Field(default=None, max_length=120)
    external_booking_url: str | None = Field(default=None, max_length=2000)
    price_amount: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=10)
    price_unit: str | None = Field(default=None, max_length=60)
    price_source_name: str | None = Field(default=None, max_length=120)
    price_source_url: str | None = Field(default=None, max_length=2000)
    price_assumptions: str | None = Field(default=None, max_length=500)
    booking_reference: str | None = Field(default=None, max_length=160)
    user_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Title cannot be empty")
        return cleaned

    @field_validator("external_booking_url", "price_source_url")
    @classmethod
    def _validate_urls(cls, value: str | None) -> str | None:
        return validate_external_booking_url(value)

    @field_validator("currency")
    @classmethod
    def _clean_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class DeleteBookingResponse(BaseModel):
    id: uuid.UUID
    trip_id: uuid.UUID
    deleted: bool


__all__ = [
    "BookingAlternativeLink",
    "BookingCategoryReadiness",
    "BookingReadinessResponse",
    "BookingReadinessState",
    "BookingSyncResponse",
    "CreateBookingRequest",
    "DeleteBookingResponse",
    "TripBookingResponse",
    "TripBookingsListResponse",
    "UpdateBookingRequest",
]
