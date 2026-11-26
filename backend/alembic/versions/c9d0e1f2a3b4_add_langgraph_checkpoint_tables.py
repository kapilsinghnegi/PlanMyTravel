"""Add persistent LangGraph checkpoint tables scoped to trip and owner.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-02 20:35:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "langgraph_checkpoints",
        sa.Column("thread_id", sa.String(length=200), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=120), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=120), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("owner_scope", sa.String(length=160), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(length=120), nullable=True),
        sa.Column("type", sa.String(length=40), nullable=False),
        sa.Column("checkpoint", sa.LargeBinary(), nullable=False),
        sa.Column("metadata_type", sa.String(length=40), nullable=False),
        sa.Column("metadata_payload", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("thread_id", "checkpoint_ns", "checkpoint_id"),
    )
    op.create_index(
        "ix_lg_checkpoints_trip_owner",
        "langgraph_checkpoints",
        ["trip_id", "owner_scope"],
        unique=False,
    )
    op.create_index(
        "ix_lg_checkpoints_thread_ns_created",
        "langgraph_checkpoints",
        ["thread_id", "checkpoint_ns", "checkpoint_id"],
        unique=False,
    )

    op.create_table(
        "langgraph_checkpoint_writes",
        sa.Column("thread_id", sa.String(length=200), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=120), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=120), nullable=False),
        sa.Column("task_id", sa.String(length=120), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("owner_scope", sa.String(length=160), nullable=False),
        sa.Column("channel", sa.String(length=120), nullable=False),
        sa.Column("type", sa.String(length=40), nullable=False),
        sa.Column("value", sa.LargeBinary(), nullable=False),
        sa.Column("task_path", sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint(
            "thread_id", "checkpoint_ns", "checkpoint_id", "task_id", "idx"
        ),
    )


def downgrade() -> None:
    op.drop_table("langgraph_checkpoint_writes")
    op.drop_index("ix_lg_checkpoints_thread_ns_created", table_name="langgraph_checkpoints")
    op.drop_index("ix_lg_checkpoints_trip_owner", table_name="langgraph_checkpoints")
    op.drop_table("langgraph_checkpoints")
