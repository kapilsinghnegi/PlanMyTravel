"""linear itinerary HEAD pointers, checkpoint provenance, and single-finalized constraints

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-27 01:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    """Add HEAD pointers on trips, provenance/idempotency on itineraries, and unique indexes."""
    op.add_column("trips", sa.Column("head_itinerary_id", sa.Uuid(), nullable=True))
    op.add_column("trips", sa.Column("finalized_itinerary_id", sa.Uuid(), nullable=True))
    op.add_column("trips", sa.Column("published_itinerary_id", sa.Uuid(), nullable=True))

    op.add_column(
        "itineraries",
        sa.Column(
            "source_type",
            sa.Enum(
                "initial_generation",
                "manual_save",
                "ai_approval",
                "restoration",
                "checkpoint",
                name="itinerary_source_type",
                native_enum=False,
                length=32,
            ),
            nullable=False,
            server_default="initial_generation",
        ),
    )
    op.add_column(
        "itineraries",
        sa.Column(
            "was_ever_finalized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "itineraries",
        sa.Column(
            "change_stats",
            json_type,
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.add_column(
        "itineraries",
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
    )

    # Safely migrate existing itineraries without losing or deleting any history:
    # 1. Preserve historical finalization truth before normalizing status constraints.
    op.execute(
        sa.text(
            """
            UPDATE itineraries
            SET was_ever_finalized = true
            WHERE status = 'finalized' OR finalized_at IS NOT NULL
            """
        )
    )

    # 2. Keep at most one is_active (HEAD) row per trip (highest version_number wins).
    op.execute(
        sa.text(
            """
            WITH ranked_active AS (
                SELECT id,
                       trip_id,
                       ROW_NUMBER() OVER (
                           PARTITION BY trip_id
                           ORDER BY is_active DESC, version_number DESC
                       ) AS rn
                FROM itineraries
            )
            UPDATE itineraries AS i
            SET is_active = (ra.rn = 1)
            FROM ranked_active AS ra
            WHERE i.id = ra.id
            """
        )
    )

    # 3. Ensure only the HEAD row (if finalized) retains status='finalized';
    # historical finalized rows become 'archived' with was_ever_finalized=true.
    op.execute(
        sa.text(
            """
            UPDATE itineraries
            SET status = 'archived'
            WHERE status = 'finalized' AND is_active IS NOT TRUE
            """
        )
    )

    # 4. Backfill parent_version_number & source_type where missing.
    op.execute(
        sa.text(
            """
            UPDATE itineraries
            SET parent_version_number = version_number - 1
            WHERE parent_version_number IS NULL AND version_number > 1
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE itineraries
            SET source_type = CASE
                WHEN version_number = 1 THEN 'initial_generation'
                WHEN source_version_id IS NOT NULL
                    AND version_summary LIKE 'Restored from%' THEN 'restoration'
                WHEN version_summary LIKE 'AI edit%' THEN 'ai_approval'
                ELSE 'manual_save'
            END
            """
        )
    )

    # 5. Backfill authoritative HEAD, finalized HEAD, and published pointers onto trips.
    op.execute(
        sa.text(
            """
            UPDATE trips AS t
            SET head_itinerary_id = (
                SELECT i.id FROM itineraries AS i
                WHERE i.trip_id = t.id AND i.is_active IS TRUE
                ORDER BY i.version_number DESC
                LIMIT 1
            ),
            finalized_itinerary_id = (
                SELECT i.id FROM itineraries AS i
                WHERE i.trip_id = t.id AND i.is_active IS TRUE AND i.status = 'finalized'
                ORDER BY i.version_number DESC
                LIMIT 1
            ),
            published_itinerary_id = (
                SELECT i.id FROM itineraries AS i
                WHERE i.trip_id = t.id AND i.was_ever_finalized IS TRUE
                ORDER BY i.version_number DESC
                LIMIT 1
            )
            """
        )
    )

    op.create_foreign_key(
        "fk_trips_head_itinerary_id_itineraries",
        "trips",
        "itineraries",
        ["head_itinerary_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_trips_finalized_itinerary_id_itineraries",
        "trips",
        "itineraries",
        ["finalized_itinerary_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_trips_published_itinerary_id_itineraries",
        "trips",
        "itineraries",
        ["published_itinerary_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_unique_constraint(
        "uq_itineraries_trip_idempotency",
        "itineraries",
        ["trip_id", "idempotency_key"],
    )
    op.create_index(
        "uq_itineraries_single_head",
        "itineraries",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )
    op.create_index(
        "uq_itineraries_single_finalized",
        "itineraries",
        ["trip_id"],
        unique=True,
        postgresql_where=sa.text("status = 'finalized'"),
    )


def downgrade() -> None:
    """Remove HEAD pointers, provenance columns, and single-HEAD/finalized constraints."""
    op.drop_index("uq_itineraries_single_finalized", table_name="itineraries")
    op.drop_index("uq_itineraries_single_head", table_name="itineraries")
    op.drop_constraint("uq_itineraries_trip_idempotency", "itineraries", type_="unique")

    op.drop_constraint("fk_trips_published_itinerary_id_itineraries", "trips", type_="foreignkey")
    op.drop_constraint("fk_trips_finalized_itinerary_id_itineraries", "trips", type_="foreignkey")
    op.drop_constraint("fk_trips_head_itinerary_id_itineraries", "trips", type_="foreignkey")

    op.drop_column("itineraries", "idempotency_key")
    op.drop_column("itineraries", "change_stats")
    op.drop_column("itineraries", "was_ever_finalized")
    op.drop_column("itineraries", "source_type")

    op.drop_column("trips", "published_itinerary_id")
    op.drop_column("trips", "finalized_itinerary_id")
    op.drop_column("trips", "head_itinerary_id")
