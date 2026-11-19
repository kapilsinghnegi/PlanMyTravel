"""research evidence classification fields

Revision ID: 9a1c3e5f7b2d
Revises: 8f3c1d2e4a5b
Create Date: 2026-11-23 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9a1c3e5f7b2d"
down_revision: str | Sequence[str] | None = "8f3c1d2e4a5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Persist deterministic source classification alongside retrieved evidence."""
    op.add_column(
        "research_evidence",
        sa.Column("source_type", sa.String(length=40), nullable=False, server_default="other"),
    )
    op.add_column(
        "research_evidence",
        sa.Column("confidence", sa.Float(), nullable=True),
    )
    op.add_column(
        "research_evidence",
        sa.Column(
            "verification",
            sa.String(length=20),
            nullable=False,
            server_default="unverified",
        ),
    )


def downgrade() -> None:
    op.drop_column("research_evidence", "verification")
    op.drop_column("research_evidence", "confidence")
    op.drop_column("research_evidence", "source_type")
