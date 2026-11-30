"""Add nullable evidence_metadata JSON column on messages for claim-level citations.

Revision ID: j6d7e8f9a0b1
Revises: i5c6d7e8f9a0
Create Date: 2026-12-08 00:50:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from planmytravel.db.base import JSONType

revision = "j6d7e8f9a0b1"
down_revision = "i5c6d7e8f9a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("evidence_metadata", JSONType, nullable=True),
    )


def downgrade() -> None:
    op.drop_column("messages", "evidence_metadata")
