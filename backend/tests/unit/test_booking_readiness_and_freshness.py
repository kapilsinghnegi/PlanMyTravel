from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from planmytravel.models.booking import (
    BookingCategory,
    BookingPriceFreshness,
    BookingStatus,
    TripBooking,
)
from planmytravel.planning.booking import (
    app_disallowed_hosts,
    sanitize_external_url,
    validate_external_booking_url,
)
from planmytravel.schemas.booking import BookingAlternativeLink, CreateBookingRequest
from planmytravel.schemas.research import BookingPriceStatus, DataConfidence
from planmytravel.services.booking_readiness import BookingReadinessService
from planmytravel.services.price_freshness import (
    classify_price_freshness,
    effective_booking_price_status,
)


def _make_booking(
    *,
    category: BookingCategory = BookingCategory.ACCOMMODATION,
    status: BookingStatus = BookingStatus.PENDING,
    needs_review: bool = False,
    price_amount: float | None = None,
    price_status: BookingPriceFreshness = BookingPriceFreshness.UNAVAILABLE,
    price_source_url: str | None = None,
    price_retrieved_at: datetime | None = None,
    price_valid_until: datetime | None = None,
) -> TripBooking:
    return TripBooking(
        id=uuid.uuid4(),
        trip_id=uuid.uuid4(),
        category=category.value,
        title="Sample booking",
        booking_status=status.value,
        needs_review=needs_review,
        price_amount=price_amount,
        currency="USD" if price_amount is not None else None,
        price_status=price_status.value,
        price_source_url=price_source_url,
        price_retrieved_at=price_retrieved_at,
        price_valid_until=price_valid_until,
    )


def test_external_url_validation_rejects_unsafe_and_internal_hosts() -> None:
    disallowed = app_disallowed_hosts(
        "https://app.planmytravel.example/trips/1",
        ["http://localhost:3000", "https://preview.planmytravel.example"],
    )
    assert "localhost" in disallowed
    assert "app.planmytravel.example" in disallowed
    assert "preview.planmytravel.example" in disallowed

    assert sanitize_external_url("https://www.booking.com/hotel/jp/test.html") is not None
    assert sanitize_external_url("javascript:alert(1)") is None
    assert sanitize_external_url("data:text/html,<h1>x</h1>") is None
    assert sanitize_external_url("http://127.0.0.1:8000/trips") is None
    assert sanitize_external_url("https://user:pass@booking.com/") is None
    assert (
        sanitize_external_url(
            "https://app.planmytravel.example/api/v1/trips",
            disallowed_hosts=disallowed,
        )
        is None
    )

    with pytest.raises(ValueError, match="public http:// or https://"):
        validate_external_booking_url("javascript:alert(1)")

    with pytest.raises(ValueError):
        CreateBookingRequest(
            category=BookingCategory.FLIGHTS,
            title="Outbound Flight",
            external_booking_url="http://localhost:3000/fake",
        )

    with pytest.raises(ValueError):
        BookingAlternativeLink(
            label="Bad link",
            url="data:text/plain,bad",
            provider="Bad",
        )


def test_price_freshness_classification_and_expiry() -> None:
    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

    # Verified requires recent timestamp + source URL
    assert (
        classify_price_freshness(
            price_amount=420.0,
            raw_status=BookingPriceStatus.VERIFIED_OFFER,
            confidence=DataConfidence.VERIFIED,
            retrieved_at=now - timedelta(days=2),
            source_url="https://www.booking.com/hotel/test.html",
            now=now,
            verified_max_age_days=7,
        )
        == BookingPriceFreshness.VERIFIED
    )

    # Without source URL or retrieved_at, cannot be verified -> estimated
    assert (
        classify_price_freshness(
            price_amount=420.0,
            raw_status=BookingPriceStatus.VERIFIED_OFFER,
            confidence=DataConfidence.VERIFIED,
            retrieved_at=now - timedelta(days=1),
            source_url=None,
            now=now,
        )
        == BookingPriceFreshness.ESTIMATED
    )
    assert (
        classify_price_freshness(
            price_amount=420.0,
            raw_status=BookingPriceStatus.VERIFIED_OFFER,
            source_url="https://www.booking.com/hotel/test.html",
            retrieved_at=None,
            now=now,
        )
        == BookingPriceFreshness.ESTIMATED
    )

    # Expired or old observations become stale
    assert (
        classify_price_freshness(
            price_amount=420.0,
            raw_status=BookingPriceStatus.VERIFIED_OFFER,
            source_url="https://www.booking.com/hotel/test.html",
            retrieved_at=now - timedelta(days=1),
            valid_until=now - timedelta(minutes=1),
            now=now,
        )
        == BookingPriceFreshness.STALE
    )
    assert (
        classify_price_freshness(
            price_amount=420.0,
            raw_status=BookingPriceStatus.VERIFIED_OFFER,
            source_url="https://www.booking.com/hotel/test.html",
            retrieved_at=now - timedelta(days=10),
            now=now,
            verified_max_age_days=7,
        )
        == BookingPriceFreshness.STALE
    )

    # Missing price -> unavailable
    assert (
        classify_price_freshness(
            price_amount=None,
            raw_status=BookingPriceStatus.VERIFIED_OFFER,
            now=now,
        )
        == BookingPriceFreshness.UNAVAILABLE
    )

    # Re-evaluating a persisted booking transitions old verified price -> stale
    persisted = _make_booking(
        price_amount=300.0,
        price_status=BookingPriceFreshness.VERIFIED,
        price_source_url="https://www.booking.com/hotel/test.html",
        price_retrieved_at=now - timedelta(days=12),
    )
    assert effective_booking_price_status(persisted, now=now) == BookingPriceFreshness.STALE


def test_booking_readiness_states_and_non_required_handling() -> None:
    trip_id = uuid.uuid4()

    empty = BookingReadinessService.calculate(trip_id, [])
    assert empty.readiness_state == "planning_complete"
    assert empty.required_count == 0
    assert empty.completion_ratio == 0.0

    # Skipped and not_required must be excluded from required_count
    only_skipped = BookingReadinessService.calculate(
        trip_id,
        [
            _make_booking(category=BookingCategory.FLIGHTS, status=BookingStatus.SKIPPED),
            _make_booking(
                category=BookingCategory.ATTRACTIONS, status=BookingStatus.NOT_REQUIRED
            ),
        ],
    )
    assert only_skipped.readiness_state == "planning_complete"
    assert only_skipped.required_count == 0
    assert only_skipped.booked_count == 0
    assert only_skipped.skipped_count == 1
    assert only_skipped.not_required_count == 1
    assert "booked" not in only_skipped.status_label.lower()

    pending = BookingReadinessService.calculate(
        trip_id,
        [
            _make_booking(category=BookingCategory.ACCOMMODATION, status=BookingStatus.PENDING),
            _make_booking(category=BookingCategory.FLIGHTS, status=BookingStatus.PENDING),
        ],
    )
    assert pending.readiness_state == "bookings_pending"
    assert pending.required_count == 2
    assert pending.booked_count == 0
    assert pending.completion_ratio == 0.0
    assert set(pending.outstanding_categories) == {
        BookingCategory.ACCOMMODATION,
        BookingCategory.FLIGHTS,
    }

    partial = BookingReadinessService.calculate(
        trip_id,
        [
            _make_booking(category=BookingCategory.ACCOMMODATION, status=BookingStatus.BOOKED),
            _make_booking(category=BookingCategory.FLIGHTS, status=BookingStatus.PENDING),
            _make_booking(category=BookingCategory.EXPERIENCES, status=BookingStatus.SKIPPED),
        ],
    )
    assert partial.readiness_state == "partially_booked"
    assert partial.required_count == 2
    assert partial.booked_count == 1
    assert partial.pending_count == 1
    assert partial.skipped_count == 1
    assert partial.completion_ratio == 0.5

    complete = BookingReadinessService.calculate(
        trip_id,
        [
            _make_booking(category=BookingCategory.ACCOMMODATION, status=BookingStatus.BOOKED),
            _make_booking(
                category=BookingCategory.INTERCITY_TRANSPORT,
                status=BookingStatus.BOOKED,
                needs_review=True,
            ),
            _make_booking(category=BookingCategory.ATTRACTIONS, status=BookingStatus.SKIPPED),
        ],
    )
    assert complete.readiness_state == "booking_checklist_complete"
    assert complete.required_count == 2
    assert complete.booked_count == 2
    assert complete.needs_review_count == 1
    assert BookingCategory.INTERCITY_TRANSPORT in complete.outstanding_categories
