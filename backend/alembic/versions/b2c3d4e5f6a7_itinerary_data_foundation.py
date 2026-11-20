"""itinerary data foundation

Revision ID: b2c3d4e5f6a7
Revises: 9a1c3e5f7b2d
Create Date: 2026-11-24 08:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "9a1c3e5f7b2d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Create itinerary, itinerary_days, and itinerary_activities tables."""
    op.create_table(
        "itineraries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "published",
                "archived",
                name="itinerary_status",
                native_enum=False,
                length=20,
            ),
            nullable=False,
            server_default="draft",
        ),
        sa.Column("title", sa.String(length=255), nullable=False, server_default="Trip Itinerary"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("total_cost", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="USD"),
        sa.Column("generation_metadata", json_type, nullable=False, server_default=sa.text("'{}'")),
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
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trip_id", "version_number", name="uq_itineraries_trip_version"),
    )
    op.create_index("ix_itineraries_trip_id", "itineraries", ["trip_id"], unique=False)
    op.create_index(
        "ix_itineraries_trip_active", "itineraries", ["trip_id", "is_active"], unique=False
    )
    op.create_index(
        "ix_itineraries_trip_created", "itineraries", ["trip_id", "created_at"], unique=False
    )

    op.create_table(
        "itinerary_days",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("itinerary_id", sa.Uuid(), nullable=False),
        sa.Column("day_number", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(["itinerary_id"], ["itineraries.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("itinerary_id", "day_number", name="uq_itinerary_days_itinerary_day"),
    )
    op.create_index(
        "ix_itinerary_days_itinerary_id", "itinerary_days", ["itinerary_id"], unique=False
    )
    op.create_index(
        "ix_itinerary_days_itinerary_day",
        "itinerary_days",
        ["itinerary_id", "day_number"],
        unique=False,
    )

    op.create_table(
        "itinerary_activities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("day_id", sa.Uuid(), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "activity_type",
            sa.Enum(
                "attraction",
                "meal",
                "transport",
                "lodging",
                "activity",
                "relaxation",
                "custom",
                name="activity_type",
                native_enum=False,
                length=30,
            ),
            nullable=False,
            server_default="activity",
        ),
        sa.Column("start_time", sa.String(length=10), nullable=True),
        sa.Column("end_time", sa.String(length=10), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("location_name", sa.String(length=255), nullable=True),
        sa.Column("location_address", sa.String(length=500), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("cost_amount", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=True),
        sa.Column("source_evidence_ids", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("is_custom", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_manually_edited", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("metadata", json_type, nullable=False, server_default=sa.text("'{}'")),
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
        sa.ForeignKeyConstraint(["day_id"], ["itinerary_days.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_itinerary_activities_day_id", "itinerary_activities", ["day_id"], unique=False
    )
    op.create_index(
        "ix_itinerary_activities_day_order",
        "itinerary_activities",
        ["day_id", "order_index"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_itinerary_activities_day_order", table_name="itinerary_activities")
    op.drop_index("ix_itinerary_activities_day_id", table_name="itinerary_activities")
    op.drop_table("itinerary_activities")

    op.drop_index("ix_itinerary_days_itinerary_day", table_name="itinerary_days")
    op.drop_index("ix_itinerary_days_itinerary_id", table_name="itinerary_days")
    op.drop_table("itinerary_days")

    op.drop_index("ix_itineraries_trip_created", table_name="itineraries")
    op.drop_index("ix_itineraries_trip_active", table_name="itineraries")
    op.drop_index("ix_itineraries_trip_id", table_name="itineraries")
    op.drop_table("itineraries")
