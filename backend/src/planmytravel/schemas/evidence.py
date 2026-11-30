"""Canonical claim-level evidence and source attribution schemas."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EvidenceSourceType(enum.StrEnum):
    """Normalized classification of an external information source."""

    OFFICIAL_PROVIDER = "official_provider"
    OFFICIAL_TOURISM = "official_tourism"
    BOOKING_PLATFORM = "booking_platform"
    ENCYCLOPEDIA = "encyclopedia"
    EDITORIAL_GUIDE = "editorial_guide"
    REVIEW_PLATFORM = "review_platform"
    BLOG_OR_SOCIAL = "blog_or_social"
    UNKNOWN = "unknown"


class EvidenceTrustLevel(enum.StrEnum):
    """Deterministic trust tier assigned from source category and verification."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNVERIFIED = "unverified"


class EvidenceClaimType(enum.StrEnum):
    """Specific kind of travel claim supported by an evidence reference."""

    FACT = "fact"
    PRICE = "price"
    OPENING_HOURS = "opening_hours"
    LOCATION = "location"
    DESCRIPTION = "description"
    AVAILABILITY = "availability"
    TRANSPORT_ROUTE = "transport_route"
    ACCOMMODATION = "accommodation"
    BOOKING_PROVIDER = "booking_provider"
    ITINERARY_ITEM = "itinerary_item"
    BUDGET_ESTIMATE = "budget_estimate"
    PRACTICAL_INFO = "practical_info"
    RECOMMENDATION = "recommendation"


class EvidenceCoverageStatus(enum.StrEnum):
    """Honest verification status for an individual claim."""

    VERIFIED = "verified"
    ESTIMATED = "estimated"
    UNVERIFIED = "unverified"
    UNAVAILABLE = "unavailable"


class EvidenceSource(BaseModel):
    """Canonical deduplicated source record used across research, chat, shares, and PDFs."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2000)
    publisher: str | None = Field(default=None, max_length=200)
    domain: str = Field(min_length=1, max_length=200)
    source_type: EvidenceSourceType = EvidenceSourceType.UNKNOWN
    category: str | None = Field(default=None, max_length=40)
    trust_level: EvidenceTrustLevel = EvidenceTrustLevel.UNVERIFIED
    verification: Literal["verified", "unverified", "stale"] = "unverified"
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    retrieved_at: datetime | None = None
    published_at: str | None = Field(default=None, max_length=40)
    section: str = Field(default="general", max_length=60)
    content_hash: str | None = Field(default=None, max_length=64)
    citation_number: int | None = Field(default=None, ge=1)


class EvidenceRef(BaseModel):
    """Claim-level link between a specific field or statement and its canonical EvidenceSource."""

    model_config = ConfigDict(extra="forbid")

    claim_type: EvidenceClaimType = EvidenceClaimType.FACT
    claim_key: str = Field(default="general", max_length=120)
    claim_text: str | None = Field(default=None, max_length=300)
    source_id: str | None = Field(default=None, max_length=32)
    excerpt: str | None = Field(default=None, max_length=360)
    status: EvidenceCoverageStatus = EvidenceCoverageStatus.UNVERIFIED
    trust_level: EvidenceTrustLevel = EvidenceTrustLevel.UNVERIFIED
    retrieved_at: datetime | None = None
    published_at: str | None = Field(default=None, max_length=40)
    citation_number: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=240)
