"""add lifecycle_status to trips for multi-trip active vs completed/archived grouping

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-11-27 19:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: str | Sequence[str] | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add backward-compatible lifecycle_status column and index to trips."""
    op.add_column(
        "trips",
        sa.Column(
            "lifecycle_status",
            sa.String(length=24),
            nullable=False,
            server_default="active",
        ),
    )
    op.create_index(
        "ix_trips_guest_session_lifecycle_updated",
        "trips",
        ["guest_session_id", "lifecycle_status", "updated_at"],
    )


def downgrade() -> None:
    """Remove lifecycle_status column and index from trips."""
    op.drop_index("ix_trips_guest_session_lifecycle_updated", table_name="trips")
    op.drop_column("trips", "lifecycle_status")
