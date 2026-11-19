"""tavily research evidence, usage logs and provider job states

Revision ID: 8f3c1d2e4a5b
Revises: 4b7d2c9e1f30
Create Date: 2026-11-23 13:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8f3c1d2e4a5b"
down_revision: str | Sequence[str] | None = "4b7d2c9e1f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE_STATUS_SQL = "status IN ('pending', 'processing', 'retry_scheduled', 'rate_limited')"
LEGACY_ACTIVE_STATUS_SQL = "status IN ('pending', 'running')"


def upgrade() -> None:
    """Move to provider-aware job states and persist evidence and usage."""
    op.execute("UPDATE research_jobs SET status = 'processing' WHERE status = 'running'")

    op.drop_index("uq_research_jobs_active_trip", table_name="research_jobs")
    op.alter_column(
        "research_jobs",
        "status",
        existing_type=sa.String(length=16),
        type_=sa.String(length=24),
        existing_nullable=False,
    )
    op.create_index(
        "uq_research_jobs_active_trip",
        "research_jobs",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_STATUS_SQL),
    )

    op.create_table(
        "research_evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("query", sa.String(length=500), nullable=False),
        sa.Column("section", sa.String(length=60), nullable=False),
        sa.Column("provider", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("domain", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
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
            name=op.f("fk_research_evidence_job_id_research_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_evidence")),
        sa.UniqueConstraint("job_id", "url", name="uq_research_evidence_job_url"),
    )
    op.create_index(
        op.f("ix_research_evidence_job_id"), "research_evidence", ["job_id"], unique=False
    )
    op.create_index(
        "ix_research_evidence_job_section",
        "research_evidence",
        ["job_id", "section"],
        unique=False,
    )

    op.create_table(
        "ai_usage_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=60), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("operation", sa.String(length=80), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_category", sa.String(length=40), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["research_jobs.id"],
            name=op.f("fk_ai_usage_logs_job_id_research_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_usage_logs")),
    )
    op.create_index(op.f("ix_ai_usage_logs_job_id"), "ai_usage_logs", ["job_id"], unique=False)
    op.create_index(
        "ix_ai_usage_logs_job_created",
        "ai_usage_logs",
        ["job_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Restore the original four-state research job model."""
    op.drop_index("ix_ai_usage_logs_job_created", table_name="ai_usage_logs")
    op.drop_index(op.f("ix_ai_usage_logs_job_id"), table_name="ai_usage_logs")
    op.drop_table("ai_usage_logs")

    op.drop_index("ix_research_evidence_job_section", table_name="research_evidence")
    op.drop_index(op.f("ix_research_evidence_job_id"), table_name="research_evidence")
    op.drop_table("research_evidence")

    op.drop_index("uq_research_jobs_active_trip", table_name="research_jobs")
    op.execute(
        "UPDATE research_jobs SET status = 'pending' "
        "WHERE status IN ('retry_scheduled', 'rate_limited')"
    )
    op.execute("UPDATE research_jobs SET status = 'running' WHERE status = 'processing'")
    op.alter_column(
        "research_jobs",
        "status",
        existing_type=sa.String(length=24),
        type_=sa.String(length=16),
        existing_nullable=False,
    )
    op.create_index(
        "uq_research_jobs_active_trip",
        "research_jobs",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text(LEGACY_ACTIVE_STATUS_SQL),
    )
