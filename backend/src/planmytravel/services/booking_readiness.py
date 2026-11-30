"""Deterministic, centralized booking readiness summary calculation."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from planmytravel.models.booking import (
    BookingCategory,
    BookingStatus,
    TripBooking,
)
from planmytravel.planning.booking import EXTERNAL_BOOKING_DISCLAIMER
from planmytravel.schemas.booking import (
    BookingCategoryReadiness,
    BookingReadinessResponse,
    BookingReadinessState,
)


class BookingReadinessService:
    """Computes category and trip-level readiness without conflating skipped/not-required."""

    @staticmethod
    def calculate(
        trip_id: uuid.UUID,
        bookings: Sequence[TripBooking],
        *,
        now: datetime | None = None,
    ) -> BookingReadinessResponse:
        _ = now
        total_items = len(bookings)
        by_category: dict[BookingCategory, list[TripBooking]] = {cat: [] for cat in BookingCategory}

        booked_count = 0
        pending_count = 0
        skipped_count = 0
        not_required_count = 0
        needs_review_count = 0

        for item in bookings:
            try:
                cat = BookingCategory(item.category)
            except ValueError:
                cat = BookingCategory.EXPERIENCES
            by_category[cat].append(item)

            if item.needs_review:
                needs_review_count += 1

            status = str(item.booking_status)
            if status == BookingStatus.BOOKED.value:
                booked_count += 1
            elif status == BookingStatus.PENDING.value:
                pending_count += 1
            elif status == BookingStatus.SKIPPED.value:
                skipped_count += 1
            elif status == BookingStatus.NOT_REQUIRED.value:
                not_required_count += 1
            else:
                pending_count += 1

        required_count = booked_count + pending_count
        completion_ratio = (
            round(booked_count / required_count, 3)
            if required_count > 0
            else (1.0 if total_items > 0 else 0.0)
        )

        categories: list[BookingCategoryReadiness] = []
        outstanding_categories: list[BookingCategory] = []
        for cat in BookingCategory:
            items = by_category[cat]
            if not items:
                continue
            c_booked = sum(1 for i in items if i.booking_status == BookingStatus.BOOKED.value)
            c_pending = sum(1 for i in items if i.booking_status == BookingStatus.PENDING.value)
            c_skipped = sum(1 for i in items if i.booking_status == BookingStatus.SKIPPED.value)
            c_not_req = sum(
                1 for i in items if i.booking_status == BookingStatus.NOT_REQUIRED.value
            )
            c_review = sum(1 for i in items if i.needs_review)
            c_required = c_booked + c_pending
            categories.append(
                BookingCategoryReadiness(
                    category=cat,
                    total_items=len(items),
                    required_count=c_required,
                    booked_count=c_booked,
                    pending_count=c_pending,
                    skipped_count=c_skipped,
                    not_required_count=c_not_req,
                    needs_review_count=c_review,
                )
            )
            if c_pending > 0 or c_review > 0:
                outstanding_categories.append(cat)

        readiness_state: BookingReadinessState
        if total_items == 0:
            readiness_state = "planning_complete"
            status_label = "Planning complete"
            summary = (
                "No booking requirements have been generated yet. "
                "Generate checklist items from your trip or add a manual booking."
            )
        elif required_count == 0:
            readiness_state = "planning_complete"
            status_label = "Planning complete"
            summary = (
                f"All {total_items} booking item(s) are marked skipped or not required; "
                "no external reservations are pending."
            )
        elif pending_count == 0 and booked_count > 0:
            readiness_state = "booking_checklist_complete"
            status_label = "Booking checklist complete"
            if needs_review_count > 0:
                summary = (
                    f"{booked_count} required item(s) marked booked, with {needs_review_count} "
                    "item(s) flagged for review after trip changes."
                )
            else:
                summary = (
                    f"All {booked_count} required booking item(s) are marked as booked. "
                    "Confirm reservation details directly on provider sites."
                )
        elif booked_count > 0:
            readiness_state = "partially_booked"
            status_label = "Partially booked"
            summary = (
                f"{booked_count} of {required_count} required booking(s) marked booked; "
                f"{pending_count} still pending."
            )
        else:
            readiness_state = "bookings_pending"
            status_label = "Bookings pending"
            summary = f"{pending_count} required booking item(s) still need arrangement."

        return BookingReadinessResponse(
            trip_id=trip_id,
            readiness_state=readiness_state,
            status_label=status_label,
            summary=summary,
            disclaimer=EXTERNAL_BOOKING_DISCLAIMER,
            total_items=total_items,
            required_count=required_count,
            booked_count=booked_count,
            pending_count=pending_count,
            skipped_count=skipped_count,
            not_required_count=not_required_count,
            needs_review_count=needs_review_count,
            completion_ratio=completion_ratio,
            outstanding_categories=outstanding_categories,
            categories=categories,
        )


__all__ = ["BookingReadinessService"]
