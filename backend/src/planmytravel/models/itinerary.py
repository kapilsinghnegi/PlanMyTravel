import datetime as dt
import enum
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from planmytravel.db.base import Base, JSONType, TimestampMixin, utcnow

if TYPE_CHECKING:
    from planmytravel.models.trip import Trip


class ItineraryStatus(enum.StrEnum):
    DRAFT = "draft"
    REOPENED = "reopened"
    FINALIZED = "finalized"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class ProposalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"


class EditOperationType(enum.StrEnum):
    ADD_ACTIVITY = "ADD_ACTIVITY"
    REMOVE_ACTIVITY = "REMOVE_ACTIVITY"
    UPDATE_ACTIVITY = "UPDATE_ACTIVITY"
    MOVE_ACTIVITY = "MOVE_ACTIVITY"
    REORDER_ACTIVITIES = "REORDER_ACTIVITIES"
    UPDATE_DAY = "UPDATE_DAY"
    UPDATE_ITINERARY_METADATA = "UPDATE_ITINERARY_METADATA"


class CheckpointSourceType(enum.StrEnum):
    INITIAL_GENERATION = "initial_generation"
    MANUAL_SAVE = "manual_save"
    AI_APPROVAL = "ai_approval"
    RESTORATION = "restoration"
    CHECKPOINT = "checkpoint"


class ActivityType(enum.StrEnum):
    ATTRACTION = "attraction"
    MEAL = "meal"
    TRANSPORT = "transport"
    LODGING = "lodging"
    ACTIVITY = "activity"
    RELAXATION = "relaxation"
    CUSTOM = "custom"


class Itinerary(TimestampMixin, Base):
    __tablename__ = "itineraries"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[ItineraryStatus] = mapped_column(
        SAEnum(
            ItineraryStatus,
            name="itinerary_status",
            native_enum=False,
            length=20,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=ItineraryStatus.DRAFT,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="Trip Itinerary")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    version_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("itineraries.id", ondelete="SET NULL"),
        nullable=True,
    )
    parent_version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_type: Mapped[CheckpointSourceType] = mapped_column(
        SAEnum(
            CheckpointSourceType,
            name="itinerary_source_type",
            native_enum=False,
            length=32,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=CheckpointSourceType.INITIAL_GENERATION,
    )
    was_ever_finalized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    change_stats: Mapped[dict[str, int]] = mapped_column(JSONType, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    finalized_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generation_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )

    trip: Mapped["Trip"] = relationship(
        back_populates="itineraries",
        foreign_keys="[Itinerary.trip_id]",
    )
    days: Mapped[list["ItineraryDay"]] = relationship(
        back_populates="itinerary",
        cascade="all, delete-orphan",
        order_by="ItineraryDay.day_number",
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("trip_id", "version_number", name="uq_itineraries_trip_version"),
        UniqueConstraint("trip_id", "idempotency_key", name="uq_itineraries_trip_idempotency"),
        Index("ix_itineraries_trip_active", "trip_id", "is_active"),
        Index("ix_itineraries_trip_created", "trip_id", "created_at"),
        Index(
            "uq_itineraries_single_head",
            "trip_id",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
            sqlite_where=text("is_active = 1"),
        ),
        Index(
            "uq_itineraries_single_finalized",
            "trip_id",
            unique=True,
            postgresql_where=text("status = 'finalized'"),
            sqlite_where=text("status = 'finalized'"),
        ),
    )


class ItineraryDay(TimestampMixin, Base):
    __tablename__ = "itinerary_days"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    itinerary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("itineraries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    itinerary: Mapped[Itinerary] = relationship(back_populates="days")
    activities: Mapped[list["ItineraryActivity"]] = relationship(
        back_populates="day",
        cascade="all, delete-orphan",
        order_by="ItineraryActivity.order_index",
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("itinerary_id", "day_number", name="uq_itinerary_days_itinerary_day"),
        Index("ix_itinerary_days_itinerary_day", "itinerary_id", "day_number"),
    )


class ItineraryActivity(TimestampMixin, Base):
    __tablename__ = "itinerary_activities"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    day_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("itinerary_days.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    activity_type: Mapped[ActivityType] = mapped_column(
        SAEnum(
            ActivityType,
            name="activity_type",
            native_enum=False,
            length=30,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=ActivityType.ACTIVITY,
    )
    start_time: Mapped[str | None] = mapped_column(String(10), nullable=True)
    end_time: Mapped[str | None] = mapped_column(String(10), nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    location_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location_address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    source_evidence_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_manually_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    manually_edited_fields: Mapped[list[str]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    is_must_visit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONType, nullable=False, default=dict
    )

    day: Mapped[ItineraryDay] = relationship(back_populates="activities")

    __table_args__ = (Index("ix_itinerary_activities_day_order", "day_id", "order_index"),)


class ItineraryJobStatus(enum.StrEnum):
    QUEUED = "queued"
    RESEARCHING = "researching"
    SELECTING_ATTRACTIONS = "selecting_attractions"
    AWAITING_ATTRACTION_REVIEW = "awaiting_attraction_review"
    SCHEDULING = "scheduling"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_ITINERARY_JOB_STATUSES: tuple[ItineraryJobStatus, ...] = (
    ItineraryJobStatus.QUEUED,
    ItineraryJobStatus.RESEARCHING,
    ItineraryJobStatus.SELECTING_ATTRACTIONS,
    ItineraryJobStatus.AWAITING_ATTRACTION_REVIEW,
    ItineraryJobStatus.SCHEDULING,
    ItineraryJobStatus.VALIDATING,
)

CLAIMABLE_ITINERARY_JOB_STATUSES: tuple[ItineraryJobStatus, ...] = (
    ItineraryJobStatus.QUEUED,
    ItineraryJobStatus.RESEARCHING,
    ItineraryJobStatus.SELECTING_ATTRACTIONS,
    ItineraryJobStatus.SCHEDULING,
    ItineraryJobStatus.VALIDATING,
)


def _active_itinerary_job_sql() -> str:
    values = ", ".join(f"'{s.value}'" for s in ACTIVE_ITINERARY_JOB_STATUSES)
    return f"status IN ({values})"


class ItineraryGenerationJob(TimestampMixin, Base):
    __tablename__ = "itinerary_generation_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[ItineraryJobStatus] = mapped_column(
        SAEnum(
            ItineraryJobStatus,
            name="itinerary_job_status",
            native_enum=False,
            length=32,
            values_callable=lambda members: [m.value for m in members],
        ),
        nullable=False,
        default=ItineraryJobStatus.QUEUED,
    )
    shortlist: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    user_selections: Mapped[dict[str, str]] = mapped_column(JSONType, nullable=False, default=dict)
    itinerary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("itineraries.id", ondelete="SET NULL"),
        nullable=True,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    available_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    lease_expires_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    trip: Mapped["Trip"] = relationship(back_populates="itinerary_jobs")
    itinerary: Mapped[Itinerary | None] = relationship()

    __table_args__ = (
        Index("ix_itinerary_jobs_status_available", "status", "available_at"),
        Index("ix_itinerary_jobs_trip_created", "trip_id", "created_at"),
        Index(
            "uq_itinerary_jobs_active_trip",
            "trip_id",
            unique=True,
            postgresql_where=text(_active_itinerary_job_sql()),
            sqlite_where=text(_active_itinerary_job_sql()),
        ),
    )


class ItineraryEditProposal(TimestampMixin, Base):
    __tablename__ = "itinerary_edit_proposals"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    base_itinerary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("itineraries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    base_version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ProposalStatus] = mapped_column(
        SAEnum(
            ProposalStatus,
            name="itinerary_proposal_status",
            native_enum=False,
            length=24,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=ProposalStatus.PENDING,
    )
    user_request: Mapped[str] = mapped_column(Text, nullable=False)
    operations: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    affected_days: Mapped[list[int]] = mapped_column(JSONType, nullable=False, default=list)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    preview_diff: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    budget_impact: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    travel_time_impact: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    validation_results: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    manual_conflicts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    resulting_itinerary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("itineraries.id", ondelete="SET NULL"),
        nullable=True,
    )
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    trip: Mapped["Trip"] = relationship()
    base_itinerary: Mapped[Itinerary] = relationship(foreign_keys=[base_itinerary_id])
    resulting_itinerary: Mapped[Itinerary | None] = relationship(
        foreign_keys=[resulting_itinerary_id]
    )

    __table_args__ = (
        Index("ix_itinerary_proposals_trip_status", "trip_id", "status"),
        Index("ix_itinerary_proposals_trip_created", "trip_id", "created_at"),
    )
