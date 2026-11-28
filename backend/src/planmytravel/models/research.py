import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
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


class ResearchJobStatus(enum.StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    RETRY_SCHEDULED = "retry_scheduled"
    RATE_LIMITED = "rate_limited"
    COMPLETED = "completed"
    FAILED = "failed"


class ResearchRunType(enum.StrEnum):
    FULL = "full"
    CATEGORY_RETRY = "category_retry"


ACTIVE_RESEARCH_JOB_STATUSES: tuple[ResearchJobStatus, ...] = (
    ResearchJobStatus.PENDING,
    ResearchJobStatus.PROCESSING,
    ResearchJobStatus.RETRY_SCHEDULED,
    ResearchJobStatus.RATE_LIMITED,
)

# Statuses that a worker may claim once their availability window opens.
CLAIMABLE_RESEARCH_JOB_STATUSES: tuple[ResearchJobStatus, ...] = (
    ResearchJobStatus.PENDING,
    ResearchJobStatus.RETRY_SCHEDULED,
    ResearchJobStatus.RATE_LIMITED,
)


def _active_status_sql() -> str:
    values = ", ".join(f"'{status.value}'" for status in ACTIVE_RESEARCH_JOB_STATUSES)
    return f"status IN ({values})"


class ResearchJob(TimestampMixin, Base):
    __tablename__ = "research_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[ResearchJobStatus] = mapped_column(
        SAEnum(
            ResearchJobStatus,
            name="research_job_status",
            native_enum=False,
            length=24,
            values_callable=lambda members: [member.value for member in members],
        ),
        nullable=False,
        default=ResearchJobStatus.PENDING,
    )
    run_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ResearchRunType.FULL.value,
        server_default=ResearchRunType.FULL.value,
    )
    target_category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    previous_result_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    requirements_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    safe_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    trip: Mapped["Trip"] = relationship(back_populates="research_jobs")
    result: Mapped["ResearchResult | None"] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        uselist=False,
        lazy="selectin",
    )
    evidence: Mapped[list["ResearchEvidence"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_research_jobs_status_available", "status", "available_at"),
        Index("ix_research_jobs_trip_created", "trip_id", "created_at"),
        Index(
            "uq_research_jobs_active_trip",
            "trip_id",
            unique=True,
            postgresql_where=text(f"run_type = 'full' AND {_active_status_sql()}"),
            sqlite_where=text(f"run_type = 'full' AND {_active_status_sql()}"),
        ),
        Index(
            "uq_research_jobs_active_category",
            "trip_id",
            "target_category",
            unique=True,
            postgresql_where=text(
                "run_type = 'category_retry' AND target_category IS NOT NULL AND "
                + _active_status_sql()
            ),
            sqlite_where=text(
                "run_type = 'category_retry' AND target_category IS NOT NULL AND "
                + _active_status_sql()
            ),
        ),
        Index(
            "uq_research_jobs_trip_idempotency",
            "trip_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class ResearchEvidence(TimestampMixin, Base):
    """Source material retrieved by a web research provider before synthesis."""

    __tablename__ = "research_evidence"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("research_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    query: Mapped[str] = mapped_column(String(500), nullable=False)
    section: Mapped[str] = mapped_column(String(60), nullable=False, default="general")
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    domain: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False, default="other")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification: Mapped[str] = mapped_column(String(20), nullable=False, default="unverified")
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    job: Mapped[ResearchJob] = relationship(back_populates="evidence")

    __table_args__ = (
        UniqueConstraint("job_id", "url", name="uq_research_evidence_job_url"),
        Index("ix_research_evidence_job_section", "job_id", "section"),
    )


class ResearchResult(TimestampMixin, Base):
    __tablename__ = "research_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("research_jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    result: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    previous_result_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    requirements_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    completeness_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="complete",
        server_default="complete",
    )
    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )

    trip: Mapped["Trip"] = relationship(back_populates="research_results")
    job: Mapped[ResearchJob] = relationship(back_populates="result")

    __table_args__ = (
        Index("ix_research_results_trip_created", "trip_id", "created_at"),
        Index(
            "uq_research_results_active_trip",
            "trip_id",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
            sqlite_where=text("is_active = 1"),
        ),
    )
