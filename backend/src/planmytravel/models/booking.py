from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from planmytravel.db.base import Base, JSONType, TimestampMixin

if TYPE_CHECKING:
    from planmytravel.models.trip import Trip


class BookingCategory(enum.StrEnum):
    ACCOMMODATION = "accommodation"
    FLIGHTS = "flights"
    AIRPORT_TRANSFERS = "airport_transfers"
    RAIL_JOURNEYS = "rail_journeys"
    INTERCITY_TRANSPORT = "intercity_transport"
    LOCAL_TRANSPORT = "local_transport"
    OTHER_TRANSPORT = "other_transport"
    ATTRACTIONS = "attractions"
    EXPERIENCES = "experiences"


class BookingStatus(enum.StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    BOOKED = "booked"
    SKIPPED = "skipped"


class BookingPriceFreshness(enum.StrEnum):
    VERIFIED = "verified"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"
    STALE = "stale"


class TripBooking(TimestampMixin, Base):
    """Per-trip actionable booking checklist item with external links and private owner notes."""

    __tablename__ = "trip_bookings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    booking_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=BookingStatus.PENDING.value,
        server_default=BookingStatus.PENDING.value,
    )
    is_manual: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    needs_review: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    review_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sync_key: Mapped[str | None] = mapped_column(String(180), nullable=True)
    travel_dates_label: Mapped[str | None] = mapped_column(String(200), nullable=True)

    external_provider_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    external_booking_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    alternative_links: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )

    price_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    price_unit: Mapped[str | None] = mapped_column(String(60), nullable=True)
    price_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=BookingPriceFreshness.UNAVAILABLE.value,
        server_default=BookingPriceFreshness.UNAVAILABLE.value,
    )
    price_source_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    price_source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    price_retrieved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    price_valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    price_assumptions: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Strictly private to the trip owner; never included in public shared views or default PDFs.
    booking_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    user_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_activity_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("itinerary_activities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_accommodation_id: Mapped[str | None] = mapped_column(String(120), nullable=True)

    trip: Mapped[Trip] = relationship(back_populates="bookings")

    __table_args__ = (
        CheckConstraint(
            "category IN ('accommodation', 'flights', 'airport_transfers', 'rail_journeys', "
            "'intercity_transport', 'local_transport', 'other_transport', "
            "'attractions', 'experiences')",
            name="ck_trip_bookings_category",
        ),
        CheckConstraint(
            "booking_status IN ('not_required', 'pending', 'booked', 'skipped')",
            name="ck_trip_bookings_status",
        ),
        CheckConstraint(
            "price_status IN ('verified', 'estimated', 'unavailable', 'stale')",
            name="ck_trip_bookings_price_status",
        ),
        Index("ix_trip_bookings_trip_category", "trip_id", "category"),
        Index("ix_trip_bookings_trip_status", "trip_id", "booking_status"),
        Index(
            "uq_trip_bookings_trip_sync_key",
            "trip_id",
            "sync_key",
            unique=True,
            postgresql_where=text("sync_key IS NOT NULL"),
            sqlite_where=text("sync_key IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return (
            f"TripBooking(id={self.id!r}, trip_id={self.trip_id!r}, "
            f"category={self.category!r}, status={self.booking_status!r})"
        )


__all__ = [
    "BookingCategory",
    "BookingPriceFreshness",
    "BookingStatus",
    "TripBooking",
]
