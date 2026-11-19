"""add research jobs and results

Revision ID: 4b7d2c9e1f30
Revises: 1a8f8c40a4d2
Create Date: 2026-11-22 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b7d2c9e1f30"
down_revision: str | Sequence[str] | None = "1a8f8c40a4d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Create durable research job and result tables."""
    op.create_table(
        "research_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "running",
                "completed",
                "failed",
                name="research_job_status",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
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
            name=op.f("fk_research_jobs_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_jobs")),
    )
    op.create_index(op.f("ix_research_jobs_trip_id"), "research_jobs", ["trip_id"], unique=False)
    op.create_index(
        "ix_research_jobs_status_available",
        "research_jobs",
        ["status", "available_at"],
        unique=False,
    )
    op.create_index(
        "ix_research_jobs_trip_created",
        "research_jobs",
        ["trip_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_research_jobs_active_trip",
        "research_jobs",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )

    op.create_table(
        "research_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("result", json_type, nullable=False),
        sa.Column("sources", json_type, nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False),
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
            ["job_id"],
            ["research_jobs.id"],
            name=op.f("fk_research_results_job_id_research_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
            name=op.f("fk_research_results_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_results")),
    )
    op.create_index(
        op.f("ix_research_results_job_id"),
        "research_results",
        ["job_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_research_results_trip_id"),
        "research_results",
        ["trip_id"],
        unique=False,
    )
    op.create_index(
        "ix_research_results_trip_created",
        "research_results",
        ["trip_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop research result and job tables."""
    op.drop_index("ix_research_results_trip_created", table_name="research_results")
    op.drop_index(op.f("ix_research_results_trip_id"), table_name="research_results")
    op.drop_index(op.f("ix_research_results_job_id"), table_name="research_results")
    op.drop_table("research_results")

    op.drop_index("uq_research_jobs_active_trip", table_name="research_jobs")
    op.drop_index("ix_research_jobs_trip_created", table_name="research_jobs")
    op.drop_index("ix_research_jobs_status_available", table_name="research_jobs")
    op.drop_index(op.f("ix_research_jobs_trip_id"), table_name="research_jobs")
    op.drop_table("research_jobs")
