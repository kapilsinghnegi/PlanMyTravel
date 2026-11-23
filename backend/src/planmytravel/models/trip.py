import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Index, Uuid
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from planmytravel.db.base import Base, JSONType, TimestampMixin

if TYPE_CHECKING:
    from planmytravel.models.conversation import Conversation
    from planmytravel.models.itinerary import Itinerary, ItineraryGenerationJob
    from planmytravel.models.research import ResearchJob, ResearchResult


class TripStatus(enum.StrEnum):
    COLLECTING = "collecting"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    COLLECTING_OPTIONAL = "collecting_optional"
    CONFIRMED = "confirmed"
    READY_FOR_RESEARCH = "ready_for_research"


class Trip(TimestampMixin, Base):
    __tablename__ = "trips"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    guest_session_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    status: Mapped[TripStatus] = mapped_column(
        SAEnum(
            TripStatus,
            name="trip_status",
            native_enum=False,
            length=32,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=TripStatus.COLLECTING,
    )
    requirements: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    attraction_selections: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    head_itinerary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "itineraries.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_trips_head_itinerary_id_itineraries",
        ),
        nullable=True,
    )
    finalized_itinerary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "itineraries.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_trips_finalized_itinerary_id_itineraries",
        ),
        nullable=True,
    )
    published_itinerary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "itineraries.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_trips_published_itinerary_id_itineraries",
        ),
        nullable=True,
    )

    conversation: Mapped["Conversation"] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
        uselist=False,
        lazy="selectin",
    )
    research_jobs: Mapped[list["ResearchJob"]] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    research_results: Mapped[list["ResearchResult"]] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    itineraries: Mapped[list["Itinerary"]] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
        foreign_keys="[Itinerary.trip_id]",
    )
    itinerary_jobs: Mapped[list["ItineraryGenerationJob"]] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
    )

    __table_args__ = (Index("ix_trips_guest_session_created", "guest_session_id", "created_at"),)
