"""Reliability, verification, and freshness helpers for travel data providers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum

from planmytravel.schemas.evidence import EvidenceCoverageStatus, EvidenceSourceType
from planmytravel.schemas.research import VerificationStatus


class ReliabilityState(StrEnum):
    """Honest reliability classification for provider and synthesized travel claims."""

    VERIFIED = "verified"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"


class FreshnessState(StrEnum):
    """Freshness classification, intentionally separate from source verification."""

    CURRENT = "current"
    STALE = "stale"
    HISTORICAL = "historical"
    UNKNOWN = "unknown"


# Providers capped at ESTIMATED under server-side trust policy regardless of self-claimed status.
ESTIMATED_ONLY_PROVIDERS: frozenset[str] = frozenset({"wikivoyage", "tavily", "openstreetmap"})
ESTIMATED_ONLY_SOURCE_TYPES: frozenset[EvidenceSourceType] = frozenset(
    {
        EvidenceSourceType.ENCYCLOPEDIA,
        EvidenceSourceType.EDITORIAL_GUIDE,
        EvidenceSourceType.REVIEW_PLATFORM,
        EvidenceSourceType.BLOG_OR_SOCIAL,
    }
)
# Explicit allowlist of providers permitted to emit VERIFIED items (empty by default until
# authoritative structured providers are explicitly authorized).
TRUSTED_VERIFIED_PROVIDERS: frozenset[str] = frozenset()


def evaluate_freshness(
    retrieved_at: datetime | None,
    expires_at: datetime | None = None,
    *,
    max_age_days: int | None = None,
    now: datetime | None = None,
) -> FreshnessState:
    """Evaluate freshness without inventing an expiration guarantee.

    If ``expires_at`` is provided by the provider, ``now > expires_at`` yields
    ``STALE`` and ``now <= expires_at`` yields ``CURRENT``.
    If ``expires_at`` is ``None`` and ``max_age_days`` is given, age is measured
    against ``retrieved_at``. If neither timestamp nor policy establishes
    freshness, returns ``UNKNOWN``.
    """
    ref_now = now or datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    if expires_at is not None:
        exp_utc = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=UTC)
        return FreshnessState.STALE if ref_now > exp_utc else FreshnessState.CURRENT

    if retrieved_at is None:
        return FreshnessState.UNKNOWN

    ret_utc = retrieved_at if retrieved_at.tzinfo is not None else retrieved_at.replace(tzinfo=UTC)

    if max_age_days is not None and max_age_days > 0:
        if ref_now - ret_utc > timedelta(days=max_age_days):
            return FreshnessState.STALE
        return FreshnessState.CURRENT

    return FreshnessState.UNKNOWN


def resolve_reliability(
    proposed: ReliabilityState,
    *,
    has_source: bool,
    is_llm_derived: bool = False,
    is_estimate: bool = False,
) -> ReliabilityState:
    """Enforce conservative reliability rules.

    - Missing source evidence cannot be ``VERIFIED``.
    - LLM-derived or estimated values can never be upgraded to ``VERIFIED``.
    """
    if proposed is ReliabilityState.UNAVAILABLE:
        return ReliabilityState.UNAVAILABLE
    if is_estimate or is_llm_derived:
        return ReliabilityState.ESTIMATED
    if not has_source:
        return (
            ReliabilityState.ESTIMATED
            if proposed is ReliabilityState.ESTIMATED
            else ReliabilityState.UNAVAILABLE
        )
    return proposed


def enforce_provider_claim_reliability(
    proposed: ReliabilityState,
    *,
    provider_id: str,
    source_url: str | None,
    source_type: EvidenceSourceType = EvidenceSourceType.UNKNOWN,
    freshness: FreshnessState = FreshnessState.UNKNOWN,
    trusted_verified_providers: frozenset[str] = TRUSTED_VERIFIED_PROVIDERS,
) -> ReliabilityState:
    """Central reliability gate preventing providers from self-certifying as VERIFIED.

    Rules:
    - ``UNAVAILABLE`` stays ``UNAVAILABLE``.
    - Missing ``source_url`` can never be ``VERIFIED``.
    - Providers in ``ESTIMATED_ONLY_PROVIDERS`` (e.g. ``wikivoyage``, ``tavily``)
      or ``ESTIMATED_ONLY_SOURCE_TYPES`` (e.g. ``ENCYCLOPEDIA``) are capped at
      ``ESTIMATED``.
    - Providers outside ``trusted_verified_providers`` cannot emit ``VERIFIED``.
    - Stale or historical observations cannot be classified as current ``VERIFIED``
      evidence; they are capped at ``ESTIMATED``.
    """
    if proposed is ReliabilityState.UNAVAILABLE:
        return ReliabilityState.UNAVAILABLE

    has_source = bool(source_url and source_url.strip())
    pid = provider_id.strip().lower()

    if proposed is ReliabilityState.VERIFIED:
        if not has_source:
            return ReliabilityState.UNAVAILABLE
        if pid in ESTIMATED_ONLY_PROVIDERS or source_type in ESTIMATED_ONLY_SOURCE_TYPES:
            return ReliabilityState.ESTIMATED
        if pid not in trusted_verified_providers:
            return ReliabilityState.ESTIMATED
        if freshness in {FreshnessState.STALE, FreshnessState.HISTORICAL}:
            return ReliabilityState.ESTIMATED
        return ReliabilityState.VERIFIED

    return resolve_reliability(
        proposed,
        has_source=has_source,
        is_estimate=(proposed is ReliabilityState.ESTIMATED),
    )


def merge_reliability(*states: ReliabilityState) -> ReliabilityState:
    """Conservatively combine multiple reliability states.

    A collection is ``VERIFIED`` only if non-empty and all states are ``VERIFIED``.
    If all states are ``UNAVAILABLE``, returns ``UNAVAILABLE``; otherwise ``ESTIMATED``.
    """
    if not states:
        return ReliabilityState.UNAVAILABLE
    unique = set(states)
    if unique == {ReliabilityState.VERIFIED}:
        return ReliabilityState.VERIFIED
    if unique == {ReliabilityState.UNAVAILABLE}:
        return ReliabilityState.UNAVAILABLE
    return ReliabilityState.ESTIMATED


def map_to_evidence_coverage(state: ReliabilityState) -> EvidenceCoverageStatus:
    """Map ``ReliabilityState`` to canonical ``EvidenceCoverageStatus``."""
    if state is ReliabilityState.VERIFIED:
        return EvidenceCoverageStatus.VERIFIED
    if state is ReliabilityState.ESTIMATED:
        return EvidenceCoverageStatus.ESTIMATED
    return EvidenceCoverageStatus.UNAVAILABLE


def map_to_verification_status(
    state: ReliabilityState,
    *,
    freshness: FreshnessState = FreshnessState.UNKNOWN,
) -> VerificationStatus:
    """Map ``ReliabilityState`` (and freshness) to research ``VerificationStatus``."""
    if state is ReliabilityState.VERIFIED and freshness not in {
        FreshnessState.STALE,
        FreshnessState.HISTORICAL,
    }:
        return VerificationStatus.VERIFIED
    if state is ReliabilityState.ESTIMATED:
        return VerificationStatus.ESTIMATED
    return VerificationStatus.UNVERIFIED


__all__ = [
    "ESTIMATED_ONLY_PROVIDERS",
    "ESTIMATED_ONLY_SOURCE_TYPES",
    "TRUSTED_VERIFIED_PROVIDERS",
    "FreshnessState",
    "ReliabilityState",
    "enforce_provider_claim_reliability",
    "evaluate_freshness",
    "map_to_evidence_coverage",
    "map_to_verification_status",
    "merge_reliability",
    "resolve_reliability",
]
