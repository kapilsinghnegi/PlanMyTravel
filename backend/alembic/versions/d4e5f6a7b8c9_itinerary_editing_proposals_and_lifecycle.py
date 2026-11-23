"""itinerary editing proposals, lifecycle timestamps, and manual field tracking

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-11-26 15:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Add lifecycle/version metadata columns and itinerary_edit_proposals table."""
    op.add_column("itineraries", sa.Column("version_summary", sa.String(length=500), nullable=True))
    op.add_column("itineraries", sa.Column("source_version_id", sa.Uuid(), nullable=True))
    op.add_column("itineraries", sa.Column("parent_version_number", sa.Integer(), nullable=True))
    op.add_column(
        "itineraries",
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "itineraries",
        sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_itineraries_source_version_id_itineraries",
        "itineraries",
        "itineraries",
        ["source_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "itinerary_activities",
        sa.Column(
            "manually_edited_fields",
            json_type,
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.add_column(
        "itinerary_activities",
        sa.Column(
            "is_must_visit",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.create_table(
        "itinerary_edit_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("base_itinerary_id", sa.Uuid(), nullable=False),
        sa.Column("base_version_number", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                "expired",
                "superseded",
                name="itinerary_proposal_status",
                native_enum=False,
                length=24,
            ),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("user_request", sa.Text(), nullable=False),
        sa.Column("operations", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("affected_days", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column("preview_diff", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("budget_impact", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("travel_time_impact", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("validation_results", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("manual_conflicts", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("resulting_itinerary_id", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
            name=op.f("fk_itinerary_edit_proposals_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["base_itinerary_id"],
            ["itineraries.id"],
            name=op.f("fk_itinerary_edit_proposals_base_itinerary_id_itineraries"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resulting_itinerary_id"],
            ["itineraries.id"],
            name=op.f("fk_itinerary_edit_proposals_resulting_itinerary_id_itineraries"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_itinerary_edit_proposals")),
    )
    op.create_index(
        op.f("ix_itinerary_edit_proposals_trip_id"),
        "itinerary_edit_proposals",
        ["trip_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_itinerary_edit_proposals_base_itinerary_id"),
        "itinerary_edit_proposals",
        ["base_itinerary_id"],
        unique=False,
    )
    op.create_index(
        "ix_itinerary_proposals_trip_status",
        "itinerary_edit_proposals",
        ["trip_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_itinerary_proposals_trip_created",
        "itinerary_edit_proposals",
        ["trip_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop itinerary_edit_proposals and lifecycle/manual-edit columns."""
    op.drop_index("ix_itinerary_proposals_trip_created", table_name="itinerary_edit_proposals")
    op.drop_index("ix_itinerary_proposals_trip_status", table_name="itinerary_edit_proposals")
    op.drop_index(
        op.f("ix_itinerary_edit_proposals_base_itinerary_id"),
        table_name="itinerary_edit_proposals",
    )
    op.drop_index(
        op.f("ix_itinerary_edit_proposals_trip_id"),
        table_name="itinerary_edit_proposals",
    )
    op.drop_table("itinerary_edit_proposals")

    op.drop_column("itinerary_activities", "is_must_visit")
    op.drop_column("itinerary_activities", "manually_edited_fields")

    op.drop_constraint(
        "fk_itineraries_source_version_id_itineraries",
        "itineraries",
        type_="foreignkey",
    )
    op.drop_column("itineraries", "reopened_at")
    op.drop_column("itineraries", "finalized_at")
    op.drop_column("itineraries", "parent_version_number")
    op.drop_column("itineraries", "source_version_id")
    op.drop_column("itineraries", "version_summary")
