"""Add trip_bookings table for booking readiness and external booking tracking.

Revision ID: a7b8c9d0e1f2
Revises: f2a3b4c5d6e7
Create Date: 2026-12-07 10:45:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from planmytravel.db.base import JSONType

revision = "g3a4b5c6d7e8"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trip_bookings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("booking_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("is_manual", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("needs_review", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("review_reason", sa.String(length=300), nullable=True),
        sa.Column("sync_key", sa.String(length=180), nullable=True),
        sa.Column("travel_dates_label", sa.String(length=200), nullable=True),
        sa.Column("external_provider_name", sa.String(length=120), nullable=True),
        sa.Column("external_booking_url", sa.String(length=2000), nullable=True),
        sa.Column("alternative_links", JSONType, server_default=sa.text("'[]'"), nullable=False),
        sa.Column("price_amount", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=True),
        sa.Column("price_unit", sa.String(length=60), nullable=True),
        sa.Column(
            "price_status",
            sa.String(length=24),
            server_default="unavailable",
            nullable=False,
        ),
        sa.Column("price_source_name", sa.String(length=120), nullable=True),
        sa.Column("price_source_url", sa.String(length=2000), nullable=True),
        sa.Column("price_retrieved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("price_valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("price_assumptions", sa.Text(), nullable=True),
        sa.Column("booking_reference", sa.String(length=160), nullable=True),
        sa.Column("user_notes", sa.Text(), nullable=True),
        sa.Column("source_activity_id", sa.Uuid(), nullable=True),
        sa.Column("source_accommodation_id", sa.String(length=120), nullable=True),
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
            "category IN ('accommodation', 'flights', 'intercity_transport', "
            "'attractions', 'experiences')",
            name="ck_trip_bookings_category",
        ),
        sa.CheckConstraint(
            "booking_status IN ('not_required', 'pending', 'booked', 'skipped')",
            name="ck_trip_bookings_status",
        ),
        sa.CheckConstraint(
            "price_status IN ('verified', 'estimated', 'unavailable', 'stale')",
            name="ck_trip_bookings_price_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_activity_id"], ["itinerary_activities.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trip_bookings_trip_id", "trip_bookings", ["trip_id"], unique=False)
    op.create_index(
        "ix_trip_bookings_trip_category",
        "trip_bookings",
        ["trip_id", "category"],
        unique=False,
    )
    op.create_index(
        "ix_trip_bookings_trip_status",
        "trip_bookings",
        ["trip_id", "booking_status"],
        unique=False,
    )
    op.create_index(
        "ix_trip_bookings_source_activity_id",
        "trip_bookings",
        ["source_activity_id"],
        unique=False,
    )
    op.create_index(
        "uq_trip_bookings_trip_sync_key",
        "trip_bookings",
        ["trip_id", "sync_key"],
        unique=True,
        postgresql_where=sa.text("sync_key IS NOT NULL"),
        sqlite_where=sa.text("sync_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_trip_bookings_trip_sync_key", table_name="trip_bookings")
    op.drop_index("ix_trip_bookings_source_activity_id", table_name="trip_bookings")
    op.drop_index("ix_trip_bookings_trip_status", table_name="trip_bookings")
    op.drop_index("ix_trip_bookings_trip_category", table_name="trip_bookings")
    op.drop_index("ix_trip_bookings_trip_id", table_name="trip_bookings")
    op.drop_table("trip_bookings")
