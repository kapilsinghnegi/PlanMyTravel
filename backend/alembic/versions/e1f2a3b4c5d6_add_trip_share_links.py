"""Add revocable trip_share_links table for read-only trip sharing.

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-12-05 21:50:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trip_share_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("access_count", sa.Integer(), server_default="0", nullable=False),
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
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "ix_trip_share_links_created_by_user_id",
        "trip_share_links",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_trip_share_links_expires_at",
        "trip_share_links",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_trip_share_links_token_hash",
        "trip_share_links",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_trip_share_links_trip_created",
        "trip_share_links",
        ["trip_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_trip_share_links_trip_id",
        "trip_share_links",
        ["trip_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_trip_share_links_trip_id", table_name="trip_share_links")
    op.drop_index("ix_trip_share_links_trip_created", table_name="trip_share_links")
    op.drop_index("ix_trip_share_links_token_hash", table_name="trip_share_links")
    op.drop_index("ix_trip_share_links_expires_at", table_name="trip_share_links")
    op.drop_index("ix_trip_share_links_created_by_user_id", table_name="trip_share_links")
    op.drop_table("trip_share_links")
