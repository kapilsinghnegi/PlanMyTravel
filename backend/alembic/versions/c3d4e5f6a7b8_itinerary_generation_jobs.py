"""itinerary generation jobs

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-24 12:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Create itinerary_generation_jobs table with indexes."""
    op.create_table(
        "itinerary_generation_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "researching",
                "selecting_attractions",
                "awaiting_attraction_review",
                "scheduling",
                "validating",
                "completed",
                "failed",
                "cancelled",
                name="itinerary_job_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
            server_default="queued",
        ),
        sa.Column("shortlist", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("user_selections", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("itinerary_id", sa.Uuid(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=160), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
            name=op.f("fk_itinerary_generation_jobs_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["itinerary_id"],
            ["itineraries.id"],
            name=op.f("fk_itinerary_generation_jobs_itinerary_id_itineraries"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_itinerary_generation_jobs")),
    )

    op.create_index(
        op.f("ix_itinerary_generation_jobs_trip_id"),
        "itinerary_generation_jobs",
        ["trip_id"],
        unique=False,
    )
    op.create_index(
        "ix_itinerary_jobs_status_available",
        "itinerary_generation_jobs",
        ["status", "available_at"],
        unique=False,
    )
    op.create_index(
        "ix_itinerary_jobs_trip_created",
        "itinerary_generation_jobs",
        ["trip_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_itinerary_jobs_active_trip",
        "itinerary_generation_jobs",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ("
            "'queued', 'researching', 'selecting_attractions', "
            "'awaiting_attraction_review', 'scheduling', 'validating'"
            ")"
        ),
    )


def downgrade() -> None:
    """Drop itinerary_generation_jobs table and indexes."""
    op.drop_index("uq_itinerary_jobs_active_trip", table_name="itinerary_generation_jobs")
    op.drop_index("ix_itinerary_jobs_trip_created", table_name="itinerary_generation_jobs")
    op.drop_index("ix_itinerary_jobs_status_available", table_name="itinerary_generation_jobs")
    op.drop_index(
        op.f("ix_itinerary_generation_jobs_trip_id"), table_name="itinerary_generation_jobs"
    )
    op.drop_table("itinerary_generation_jobs")
