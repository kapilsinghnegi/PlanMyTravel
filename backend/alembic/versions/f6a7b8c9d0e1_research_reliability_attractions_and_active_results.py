"""research reliability, active result preservation, category retries, and attraction selections

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-27 13:42:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: str | Sequence[str] | None = "e5f6a7b8c9d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Add research run reliability, active snapshot guards, and attraction selections."""
    op.add_column(
        "trips",
        sa.Column(
            "attraction_selections",
            json_type,
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )

    op.add_column(
        "research_jobs",
        sa.Column(
            "run_type",
            sa.String(length=24),
            nullable=False,
            server_default="full",
        ),
    )
    op.add_column(
        "research_jobs",
        sa.Column("target_category", sa.String(length=60), nullable=True),
    )
    op.add_column(
        "research_jobs",
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "research_jobs",
        sa.Column("previous_result_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "research_jobs",
        sa.Column(
            "requirements_snapshot",
            json_type,
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.add_column(
        "research_jobs",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "research_jobs",
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "research_jobs",
        sa.Column("safe_error", sa.Text(), nullable=True),
    )

    op.drop_index("uq_research_jobs_active_trip", table_name="research_jobs")
    op.create_index(
        "uq_research_jobs_active_trip",
        "research_jobs",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text(
            "run_type = 'full' AND "
            "status IN ('pending', 'processing', 'retry_scheduled', 'rate_limited')"
        ),
    )
    op.create_index(
        "uq_research_jobs_active_category",
        "research_jobs",
        ["trip_id", "target_category"],
        unique=True,
        postgresql_where=sa.text(
            "run_type = 'category_retry' AND target_category IS NOT NULL "
            "AND status IN ('pending', 'processing', 'retry_scheduled', 'rate_limited')"
        ),
    )
    op.create_index(
        "uq_research_jobs_trip_idempotency",
        "research_jobs",
        ["trip_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.add_column(
        "research_results",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "research_results",
        sa.Column("previous_result_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "research_results",
        sa.Column(
            "requirements_snapshot",
            json_type,
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.add_column(
        "research_results",
        sa.Column(
            "completeness_status",
            sa.String(length=32),
            nullable=False,
            server_default="complete",
        ),
    )
    op.add_column(
        "research_results",
        sa.Column(
            "version_number",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )

    # Mark only the latest research_result per trip as active before enforcing unique active index.
    op.execute(
        sa.text(
            """
            UPDATE research_results AS rr
            SET is_active = true
            WHERE rr.id = (
                SELECT inner_rr.id
                FROM research_results AS inner_rr
                WHERE inner_rr.trip_id = rr.trip_id
                ORDER BY inner_rr.created_at DESC, inner_rr.id DESC
                LIMIT 1
            )
            """
        )
    )
    op.alter_column(
        "research_results",
        "is_active",
        server_default=sa.text("true"),
    )
    op.create_index(
        "uq_research_results_active_trip",
        "research_results",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )


def downgrade() -> None:
    """Revert Task 5.4.2 research reliability and attraction selection columns/indexes."""
    op.drop_index("uq_research_results_active_trip", table_name="research_results")
    op.drop_column("research_results", "version_number")
    op.drop_column("research_results", "completeness_status")
    op.drop_column("research_results", "requirements_snapshot")
    op.drop_column("research_results", "previous_result_id")
    op.drop_column("research_results", "is_active")

    op.drop_index("uq_research_jobs_trip_idempotency", table_name="research_jobs")
    op.drop_index("uq_research_jobs_active_category", table_name="research_jobs")
    op.drop_index("uq_research_jobs_active_trip", table_name="research_jobs")
    op.create_index(
        "uq_research_jobs_active_trip",
        "research_jobs",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('pending', 'processing', 'retry_scheduled', 'rate_limited')"
        ),
    )

    op.drop_column("research_jobs", "safe_error")
    op.drop_column("research_jobs", "completed_at")
    op.drop_column("research_jobs", "started_at")
    op.drop_column("research_jobs", "requirements_snapshot")
    op.drop_column("research_jobs", "previous_result_id")
    op.drop_column("research_jobs", "idempotency_key")
    op.drop_column("research_jobs", "target_category")
    op.drop_column("research_jobs", "run_type")

    op.drop_column("trips", "attraction_selections")
