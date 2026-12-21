"""Common travel data provider contracts, normalized results, and error types."""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

from planmytravel.ai.research.providers.reliability import (
    TRUSTED_VERIFIED_PROVIDERS,
    FreshnessState,
    ReliabilityState,
    enforce_provider_claim_reliability,
    evaluate_freshness,
    map_to_verification_status,
    merge_reliability,
)
from planmytravel.ai.research.sources import normalize_url
from planmytravel.schemas.evidence import (
    EvidenceSource,
    EvidenceSourceType,
    EvidenceTrustLevel,
)
from planmytravel.schemas.research import SourceCategory


class ProviderCategory(StrEnum):
    """Normalized travel data categories supported by research providers."""

    DESTINATION = "destination"
    ACCOMMODATION = "accommodation"
    FLIGHTS = "flights"
    RAIL = "rail"
    INTERCITY_TRANSPORT = "intercity_transport"
    LOCAL_TRANSPORT = "local_transport"
    ATTRACTIONS = "attractions"
    RESTAURANTS = "restaurants"
    IMAGES = "images"
    PRACTICAL_INFO = "practical_info"
    PRICING = "pricing"
    GENERAL = "general"


class ProviderErrorCategory(StrEnum):
    """Classified provider error categories distinct from empty results."""

    NOT_CONFIGURED = "not_configured"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    QUOTA = "quota"
    INVALID_RESPONSE = "invalid_response"
    UNSUPPORTED_CATEGORY = "unsupported_category"
    AUTH = "auth"
    UNKNOWN = "unknown"


class ProviderFailure(Exception):
    """Structured provider failure that preserves cause without crashing the job."""

    def __init__(
        self,
        message: str,
        *,
        provider_id: str,
        category: ProviderErrorCategory,
        retry_after: float | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider_id = provider_id
        self.category = category
        self.retry_after = retry_after
        self.status_code = status_code

    @property
    def is_recoverable(self) -> bool:
        return self.category in {
            ProviderErrorCategory.TIMEOUT,
            ProviderErrorCategory.RATE_LIMIT,
            ProviderErrorCategory.UNAVAILABLE,
        }

    def __str__(self) -> str:
        detail = self.args[0] if self.args else ""
        return f"{self.provider_id} [{self.category.value}]: {detail}"


_SOURCE_TYPE_TO_CATEGORY: dict[EvidenceSourceType, SourceCategory] = {
    EvidenceSourceType.OFFICIAL_PROVIDER: SourceCategory.OFFICIAL,
    EvidenceSourceType.OFFICIAL_TOURISM: SourceCategory.TOURISM,
    EvidenceSourceType.BOOKING_PLATFORM: SourceCategory.BOOKING,
    EvidenceSourceType.ENCYCLOPEDIA: SourceCategory.GUIDE,
    EvidenceSourceType.EDITORIAL_GUIDE: SourceCategory.GUIDE,
    EvidenceSourceType.REVIEW_PLATFORM: SourceCategory.REVIEW,
    EvidenceSourceType.BLOG_OR_SOCIAL: SourceCategory.OTHER,
    EvidenceSourceType.UNKNOWN: SourceCategory.OTHER,
}


def enforce_result_reliability(
    result: ProviderResult,
    *,
    max_age_days: int | None = None,
    trusted_verified_providers: frozenset[str] = TRUSTED_VERIFIED_PROVIDERS,
    now: datetime | None = None,
) -> ProviderResult:
    """Apply central server-side reliability and freshness enforcement to a ProviderResult."""
    top_freshness = result.freshness
    if top_freshness is FreshnessState.UNKNOWN and (
        result.expires_at is not None or max_age_days is not None
    ):
        top_freshness = evaluate_freshness(
            result.retrieved_at,
            result.expires_at,
            max_age_days=max_age_days,
            now=now,
        )

    sanitized_items: list[ProviderItem] = []
    for item in result.items:
        item_freshness = item.freshness
        if item_freshness is FreshnessState.UNKNOWN and (
            item.expires_at is not None or max_age_days is not None
        ):
            item_freshness = evaluate_freshness(
                item.retrieved_at or result.retrieved_at,
                item.expires_at if item.expires_at is not None else result.expires_at,
                max_age_days=max_age_days,
                now=now,
            )
        if item_freshness is FreshnessState.UNKNOWN:
            item_freshness = top_freshness

        enforced_rel = enforce_provider_claim_reliability(
            item.reliability,
            provider_id=result.provider_id,
            source_url=item.source_url or result.source_url,
            source_type=item.source_type,
            freshness=item_freshness,
            trusted_verified_providers=trusted_verified_providers,
        )
        sanitized_items.append(
            item.model_copy(
                update={
                    "reliability": enforced_rel,
                    "freshness": item_freshness,
                }
            )
        )

    if sanitized_items:
        top_rel = merge_reliability(*(it.reliability for it in sanitized_items))
        top_rel = enforce_provider_claim_reliability(
            top_rel,
            provider_id=result.provider_id,
            source_url=result.source_url or sanitized_items[0].source_url,
            source_type=sanitized_items[0].source_type,
            freshness=top_freshness,
            trusted_verified_providers=trusted_verified_providers,
        )
    else:
        top_rel = enforce_provider_claim_reliability(
            result.reliability,
            provider_id=result.provider_id,
            source_url=result.source_url,
            freshness=top_freshness,
            trusted_verified_providers=trusted_verified_providers,
        )

    return result.model_copy(
        update={
            "items": sanitized_items,
            "reliability": top_rel,
            "freshness": top_freshness,
        }
    )


class ProviderRequest(BaseModel):
    """Normalized request passed to any TravelDataProvider."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category: ProviderCategory
    destination: str = Field(min_length=1, max_length=200)
    origin: str | None = Field(default=None, max_length=200)
    query: str | None = Field(default=None, max_length=500)
    start_date: date | None = None
    end_date: date | None = None
    travellers: int = Field(default=1, ge=1, le=50)
    currency: str | None = Field(default=None, max_length=8)
    max_results: int = Field(default=6, ge=1, le=50)
    locale: str | None = Field(default=None, max_length=20)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProviderItem(BaseModel):
    """Single normalized item (structured record or web evidence snippet)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=300)
    summary: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    source_url: str | None = Field(default=None, max_length=2000)
    source_title: str | None = Field(default=None, max_length=300)
    source_type: EvidenceSourceType = EvidenceSourceType.UNKNOWN
    reliability: ReliabilityState = ReliabilityState.UNAVAILABLE
    freshness: FreshnessState = FreshnessState.UNKNOWN
    retrieved_at: datetime | None = None
    expires_at: datetime | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    license: str | None = Field(default=None, max_length=120)
    warnings: list[str] = Field(default_factory=list)

    @field_validator("source_url", mode="before")
    @classmethod
    def _sanitize_source_url(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        return normalize_url(text)


class ProviderResult(BaseModel):
    """Normalized response returned by a TravelDataProvider.

    Supports both structured category payloads (``data`` / ``items[*].data``)
    and web evidence snippets, while keeping provenance, freshness, and
    reliability explicit.
    """

    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1, max_length=60)
    category: ProviderCategory
    status: Literal["ok", "empty"] = "ok"
    data: dict[str, Any] = Field(default_factory=dict)
    items: list[ProviderItem] = Field(default_factory=list)
    source_url: str | None = Field(default=None, max_length=2000)
    source_title: str | None = Field(default=None, max_length=300)
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    freshness: FreshnessState = FreshnessState.UNKNOWN
    reliability: ReliabilityState = ReliabilityState.UNAVAILABLE
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("source_url", mode="before")
    @classmethod
    def _sanitize_top_url(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        return normalize_url(text)

    @property
    def is_empty(self) -> bool:
        return self.status == "empty" or (not self.items and not self.data)

    def to_evidence_source(self, source_id: str) -> EvidenceSource | None:
        """Build a canonical ``EvidenceSource`` when top-level source URL is available."""
        if not self.source_url:
            return None
        domain = self.source_url.split("://", 1)[1].split("/", 1)[0].removeprefix("www.")
        verification: Literal["verified", "unverified", "stale"]
        if self.freshness in {FreshnessState.STALE, FreshnessState.HISTORICAL}:
            verification = "stale"
        elif self.reliability is ReliabilityState.VERIFIED:
            verification = "verified"
        else:
            verification = "unverified"
        trust = (
            EvidenceTrustLevel.HIGH if verification == "verified" else EvidenceTrustLevel.UNVERIFIED
        )
        return EvidenceSource(
            id=source_id,
            title=(self.source_title or domain)[:300],
            url=self.source_url,
            domain=domain[:200],
            trust_level=trust,
            verification=verification,
            retrieved_at=self.retrieved_at,
            section=self.category.value,
        )

    def to_evidence_payloads(
        self,
        *,
        query: str,
        section: str | None = None,
        max_content_chars: int = 8_000,
        max_age_days: int | None = None,
        trusted_verified_providers: frozenset[str] = TRUSTED_VERIFIED_PROVIDERS,
    ) -> list[dict[str, Any]]:
        """Convert items with valid URLs into ``ResearchEvidenceRepository.add_many`` dicts.

        Enforces central reliability policy and aggregates multiple items sharing
        a canonical URL so ``uq_research_evidence_job_url`` does not drop sections
        or listings from a single destination guide.
        """
        enforced = enforce_result_reliability(
            self,
            max_age_days=max_age_days,
            trusted_verified_providers=trusted_verified_providers,
        )
        resolved_section = section or enforced.category.value
        grouped: dict[str, dict[str, Any]] = {}
        chunks_by_url: dict[str, list[str]] = {}
        scores_by_url: dict[str, list[float]] = {}

        for item in enforced.items:
            url = item.source_url or enforced.source_url
            if not url:
                continue
            domain = url.split("://", 1)[1].split("/", 1)[0].removeprefix("www.")
            title = (item.source_title or item.title or enforced.source_title or domain)[:300]
            snippet = (item.summary or "").strip()
            if snippet and item.title and not snippet.startswith(item.title):
                chunk = f"{item.title}: {snippet}"
            else:
                chunk = snippet or (item.title or "")

            effective_freshness = (
                item.freshness
                if item.freshness is not FreshnessState.UNKNOWN
                else enforced.freshness
            )
            if effective_freshness in {FreshnessState.STALE, FreshnessState.HISTORICAL}:
                verification = "stale"
            else:
                verification = map_to_verification_status(
                    item.reliability, freshness=effective_freshness
                ).value

            source_cat = _SOURCE_TYPE_TO_CATEGORY.get(item.source_type, SourceCategory.OTHER).value

            if url not in grouped:
                grouped[url] = {
                    "query": query[:500],
                    "section": resolved_section[:60],
                    "title": title,
                    "url": url[:2000],
                    "domain": domain[:200],
                    "source_type": source_cat,
                    "confidence": item.score if item.score is not None else 0.5,
                    "verification": verification,
                    "content": None,
                    "score": item.score,
                    "retrieved_at": item.retrieved_at or enforced.retrieved_at,
                }
                chunks_by_url[url] = []
                scores_by_url[url] = []
            elif grouped[url]["verification"] == "verified" and verification != "verified":
                grouped[url]["verification"] = verification

            if chunk and chunk not in chunks_by_url[url]:
                chunks_by_url[url].append(chunk)
            if item.score is not None:
                scores_by_url[url].append(item.score)

        payloads: list[dict[str, Any]] = []
        for url, payload in grouped.items():
            joined = "\n\n".join(chunks_by_url[url]).strip()
            payload["content"] = joined[:max_content_chars] if joined else None
            if scores_by_url[url]:
                best = max(scores_by_url[url])
                payload["score"] = best
                payload["confidence"] = best
            payloads.append(payload)
        return payloads


@runtime_checkable
class TravelDataProvider(Protocol):
    """Common contract for all external travel data and evidence providers."""

    provider_id: str
    supported_categories: frozenset[ProviderCategory]

    def is_configured(self) -> bool:
        """Return True only when required credentials/configuration are present."""
        ...

    def validate_configuration(self) -> list[str]:
        """Return human-readable configuration errors (empty list when valid)."""
        ...

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        """Fetch normalized travel data or raise ``ProviderFailure`` on error."""
        ...

    async def aclose(self) -> None:
        """Release underlying HTTP/transport resources."""
        ...


__all__ = [
    "ProviderCategory",
    "ProviderErrorCategory",
    "ProviderFailure",
    "ProviderItem",
    "ProviderRequest",
    "ProviderResult",
    "TravelDataProvider",
]
