"""Deterministic classification of retrieved web evidence.

The synthesis model must never be trusted to decide whether a fact is verified.
This module classifies each retrieved result from observable metadata (domain,
title, content and provider score) so the rest of the pipeline can distinguish
official sources from general guides and mark prices as estimates.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from planmytravel.schemas.research import SourceCategory, VerificationStatus

_OFFICIAL_SUFFIXES = (
    ".gov",
    ".gov.uk",
    ".gov.au",
    ".gov.in",
    ".govt.nz",
    ".gov.sg",
    ".gov.za",
    ".gob",
    ".gouv.fr",
    ".go.jp",
    ".gc.ca",
    ".europa.eu",
)
_SAFETY_HOSTS = (
    "travel.state.gov",
    "smartraveller.gov.au",
    "cdc.gov",
    "who.int",
    "gov.uk/foreign-travel-advice",
    "travel.gc.ca",
    "iatatravelcentre.com",
)
_TOURISM_HINTS = ("visit", "tourism", "travelboard", "welcome", "discover")
_ACCOMMODATION_HOSTS = (
    "booking.com",
    "agoda",
    "expedia.",
    "trivago",
    "airbnb.",
    "hostelworld",
    "hotels.com",
)
_BOOKING_HOSTS = (
    "viator",
    "getyourguide",
    "klook",
    "makemytrip",
    "goibibo",
    "skyscanner",
    "kayak",
)
_REVIEW_HOSTS = (
    "tripadvisor",
    "yelp",
    "zomato",
)
_TRANSPORT_HOSTS = (
    "rome2rio",
    "seat61",
    "trainline",
    "irctc",
    "rail",
    "transit",
    "transport",
    "airline",
    "flight",
)
_FOOD_HOSTS = ("michelin", "eater", "food", "restaurant", "cafe", "timeout")
_GUIDE_HOSTS = (
    "lonelyplanet",
    "wikivoyage",
    "culturetrip",
    "atlasobscura",
    "roughguides",
    "frommers",
    "fodors",
)

_CATEGORY_BASE_CONFIDENCE: dict[SourceCategory, float] = {
    SourceCategory.OFFICIAL: 0.9,
    SourceCategory.TOURISM: 0.8,
    SourceCategory.SAFETY: 0.85,
    SourceCategory.TRANSPORT: 0.75,
    SourceCategory.BOOKING: 0.72,
    SourceCategory.ACCOMMODATION: 0.7,
    SourceCategory.REVIEW: 0.65,
    SourceCategory.GUIDE: 0.65,
    SourceCategory.FOOD: 0.6,
    SourceCategory.OTHER: 0.5,
}

_TITLE_NOISE = re.compile(r"[^a-z0-9]+")


def _host_and_path(url: str) -> tuple[str, str]:
    try:
        parts = urlsplit(url)
    except ValueError:
        return "", ""
    return (parts.hostname or "").lower(), (parts.path or "").lower()


def classify_source(*, url: str, title: str = "") -> SourceCategory:
    """Classify a retrieved source from its host, path and title.

    Precedence matters: safety and official sources win over generic travel
    guides even when the title contains words like "travel".
    """
    host, path = _host_and_path(url)
    haystack = f"{host}{path} {title}".lower()
    combined = f"{host}{path}"

    if any(marker in combined for marker in _SAFETY_HOSTS):
        return SourceCategory.SAFETY
    if host.endswith(_OFFICIAL_SUFFIXES):
        return SourceCategory.OFFICIAL
    if any(marker in host for marker in _BOOKING_HOSTS):
        return SourceCategory.BOOKING
    if any(marker in host for marker in _REVIEW_HOSTS):
        return SourceCategory.REVIEW
    if any(marker in host for marker in _ACCOMMODATION_HOSTS):
        return SourceCategory.ACCOMMODATION
    if any(marker in combined for marker in _TRANSPORT_HOSTS):
        return SourceCategory.TRANSPORT
    if any(marker in host for marker in _FOOD_HOSTS):
        return SourceCategory.FOOD
    if any(marker in combined for marker in _GUIDE_HOSTS):
        return SourceCategory.GUIDE
    if any(marker in haystack for marker in _TOURISM_HINTS):
        return SourceCategory.TOURISM
    return SourceCategory.OTHER


def confidence_for(
    *,
    category: SourceCategory,
    score: float | None,
    content: str | None,
) -> float:
    """Blend the source type with the provider's relevance score."""
    base = _CATEGORY_BASE_CONFIDENCE[category]
    if score is not None:
        bounded = max(0.0, min(1.0, float(score)))
        base = base * 0.7 + bounded * 0.3
    if not content or len(content.strip()) < 40:
        base -= 0.15
    return round(max(0.0, min(1.0, base)), 2)


def verification_for(
    category: SourceCategory,
    confidence: float,
) -> VerificationStatus:
    """Mark a source verified, estimated or unverified without model input."""
    if (
        category
        in {
            SourceCategory.OFFICIAL,
            SourceCategory.TOURISM,
            SourceCategory.SAFETY,
            SourceCategory.TRANSPORT,
        }
        and confidence >= 0.75
    ):
        return VerificationStatus.VERIFIED
    if confidence >= 0.55:
        return VerificationStatus.ESTIMATED
    return VerificationStatus.UNVERIFIED


def evidence_age_days(retrieved_at: datetime, *, now: datetime | None = None) -> int:
    reference = now or datetime.now(UTC)
    if retrieved_at.tzinfo is None:
        retrieved_at = retrieved_at.replace(tzinfo=UTC)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    return max(0, (reference - retrieved_at).days)


def is_fresh(
    retrieved_at: datetime,
    *,
    max_age_days: int,
    now: datetime | None = None,
) -> bool:
    return evidence_age_days(retrieved_at, now=now) <= max_age_days


def _title_key(title: str) -> str:
    return _TITLE_NOISE.sub("", title.lower())[:80]


def evidence_identity(*, url: str, title: str) -> tuple[str, str]:
    """Return a key that catches both exact URL and near-duplicate titles."""
    host, _ = _host_and_path(url)
    return host, _title_key(title)


def dedupe_evidence(items: Iterable[object]) -> list[object]:
    """Keep the first occurrence of each URL or same-host duplicate title."""
    seen_urls: set[str] = set()
    seen_titles: set[tuple[str, str]] = set()
    kept: list[object] = []
    for item in items:
        url = str(getattr(item, "url", "") or "").strip()
        title = str(getattr(item, "title", "") or "").strip()
        if not url:
            continue
        identity = evidence_identity(url=url, title=title)
        if url in seen_urls or (identity[1] and identity in seen_titles):
            continue
        seen_urls.add(url)
        if identity[1]:
            seen_titles.add(identity)
        kept.append(item)
    return kept


@dataclass(frozen=True, slots=True)
class EvidenceMetadata:
    category: SourceCategory
    confidence: float
    verification: VerificationStatus
    fresh: bool


def classify_evidence(
    *,
    url: str,
    title: str,
    content: str | None,
    score: float | None,
    retrieved_at: datetime,
    max_age_days: int,
    now: datetime | None = None,
) -> EvidenceMetadata:
    category = classify_source(url=url, title=title)
    confidence = confidence_for(category=category, score=score, content=content)
    return EvidenceMetadata(
        category=category,
        confidence=confidence,
        verification=verification_for(category, confidence),
        fresh=is_fresh(retrieved_at, max_age_days=max_age_days, now=now),
    )


__all__ = [
    "EvidenceMetadata",
    "classify_evidence",
    "classify_source",
    "confidence_for",
    "dedupe_evidence",
    "evidence_age_days",
    "evidence_identity",
    "is_fresh",
    "verification_for",
]
