"""add message ordinal

Revision ID: 1a8f8c40a4d2
Revises: 3721bbe9bda8
Create Date: 2026-11-22 13:52:29.080791

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1a8f8c40a4d2"
down_revision: str | Sequence[str] | None = "3721bbe9bda8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add a per-conversation ordinal so message order is deterministic."""
    op.add_column("messages", sa.Column("ordinal", sa.Integer(), nullable=True))
    op.execute(
        """
        WITH ranked AS (
            SELECT
                id,
                ROW_NUMBER() OVER (
                    PARTITION BY conversation_id
                    ORDER BY created_at, id
                ) AS position
            FROM messages
        )
        UPDATE messages AS m
        SET ordinal = ranked.position
        FROM ranked
        WHERE m.id = ranked.id
        """
    )
    op.alter_column("messages", "ordinal", nullable=False)
    op.create_unique_constraint(
        "uq_messages_conversation_ordinal",
        "messages",
        ["conversation_id", "ordinal"],
    )


def downgrade() -> None:
    """Remove the per-conversation ordinal."""
    op.drop_constraint("uq_messages_conversation_ordinal", "messages", type_="unique")
    op.drop_column("messages", "ordinal")
