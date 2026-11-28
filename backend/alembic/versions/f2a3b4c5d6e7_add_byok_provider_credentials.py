"""Add user_provider_credentials table and research_jobs.owner_user_id for BYOK.

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-06 21:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f2a3b4c5d6e7"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_provider_credentials",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column("encryption_key_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("key_prefix", sa.String(length=16), server_default="", nullable=False),
        sa.Column("key_last4", sa.String(length=8), server_default="", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('groq', 'tavily')",
            name="ck_user_provider_credentials_provider",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "provider",
            name="uq_user_provider_credentials_user_provider",
        ),
    )
    op.create_index(
        "ix_user_provider_credentials_user_id",
        "user_provider_credentials",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_user_provider_credentials_user_provider",
        "user_provider_credentials",
        ["user_id", "provider"],
        unique=False,
    )

    op.add_column(
        "research_jobs",
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        "ix_research_jobs_owner_user_id",
        "research_jobs",
        ["owner_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_research_jobs_owner_user_id_users",
        "research_jobs",
        "users",
        ["owner_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_research_jobs_owner_user_id_users",
        "research_jobs",
        type_="foreignkey",
    )
    op.drop_index("ix_research_jobs_owner_user_id", table_name="research_jobs")
    op.drop_column("research_jobs", "owner_user_id")

    op.drop_index(
        "ix_user_provider_credentials_user_provider",
        table_name="user_provider_credentials",
    )
    op.drop_index(
        "ix_user_provider_credentials_user_id",
        table_name="user_provider_credentials",
    )
    op.drop_table("user_provider_credentials")
