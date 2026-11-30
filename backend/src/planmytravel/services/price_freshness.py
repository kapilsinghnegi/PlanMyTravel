"""Shared price and availability freshness classification for booking items."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from planmytravel.core.config import Settings
from planmytravel.models.booking import BookingPriceFreshness, TripBooking
from planmytravel.schemas.research import BookingPriceStatus, DataConfidence


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def classify_price_freshness(
    *,
    price_amount: float | None,
    raw_status: BookingPriceStatus | str | None = None,
    confidence: DataConfidence | str | None = None,
    retrieved_at: datetime | None = None,
    valid_until: datetime | None = None,
    source_url: str | None = None,
    now: datetime | None = None,
    verified_max_age_days: int = 7,
    estimated_max_age_days: int = 30,
) -> BookingPriceFreshness:
    """Classify a booking price accurately using timestamps, validity, and source quality.

    - Never returns ``verified`` without a retrieval timestamp and source URL.
    - Marks expired or overly old observations as ``stale``.
    - Treats prices missing retrieval timestamps as ``estimated`` (or ``unavailable``).
    """
    if price_amount is None or price_amount < 0:
        return BookingPriceFreshness.UNAVAILABLE

    current = _as_utc(now) or datetime.now(UTC)
    retrieved = _as_utc(retrieved_at)
    expires_at = _as_utc(valid_until)

    if expires_at is not None and expires_at <= current:
        return BookingPriceFreshness.STALE

    status_str = (
        raw_status.value
        if isinstance(raw_status, BookingPriceStatus)
        else str(raw_status or "").lower()
    )
    conf_str = (
        confidence.value
        if isinstance(confidence, DataConfidence)
        else str(confidence or "").lower()
    )

    if status_str == BookingPriceStatus.UNAVAILABLE.value:
        return BookingPriceFreshness.UNAVAILABLE

    is_verified_claim = (
        status_str
        in {BookingPriceStatus.VERIFIED_OFFER.value, BookingPriceFreshness.VERIFIED.value}
        or conf_str == DataConfidence.VERIFIED.value
    ) and bool(source_url)

    if retrieved is None:
        return BookingPriceFreshness.ESTIMATED

    age = current - retrieved
    if is_verified_claim:
        if age <= timedelta(days=max(1, verified_max_age_days)):
            return BookingPriceFreshness.VERIFIED
        return BookingPriceFreshness.STALE

    if age > timedelta(days=max(1, estimated_max_age_days)):
        return BookingPriceFreshness.STALE
    return BookingPriceFreshness.ESTIMATED


def effective_booking_price_status(
    booking: TripBooking,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> BookingPriceFreshness:
    """Re-evaluate current freshness of a persisted TripBooking against current time."""
    if booking.price_amount is None:
        return BookingPriceFreshness.UNAVAILABLE

    verified_days = settings.booking_verified_price_max_age_days if settings else 7
    estimated_days = settings.research_evidence_max_age_days if settings else 30

    stored = str(booking.price_status or "").lower()
    raw_status: str | None = stored
    confidence: str | None = DataConfidence.VERIFIED.value if stored == "verified" else None
    if stored == BookingPriceFreshness.STALE.value:
        # Preserve stale unless valid_until is explicitly future, which won't recover verified.
        return BookingPriceFreshness.STALE

    return classify_price_freshness(
        price_amount=booking.price_amount,
        raw_status=raw_status,
        confidence=confidence,
        retrieved_at=booking.price_retrieved_at,
        valid_until=booking.price_valid_until,
        source_url=booking.price_source_url,
        now=now,
        verified_max_age_days=verified_days,
        estimated_max_age_days=estimated_days,
    )


__all__ = ["classify_price_freshness", "effective_booking_price_status"]
