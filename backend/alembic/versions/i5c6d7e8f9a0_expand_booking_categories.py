"""Expand trip_bookings category constraint for transport subcategories.

Revision ID: i5c6d7e8f9a0
Revises: h4b5c6d7e8f9
Create Date: 2026-12-07 18:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "i5c6d7e8f9a0"
down_revision = "h4b5c6d7e8f9"
branch_labels = None
depends_on = None

_NEW_CHECK = (
    "category IN ('accommodation', 'flights', 'airport_transfers', 'rail_journeys', "
    "'intercity_transport', 'local_transport', 'other_transport', 'attractions', 'experiences')"
)
_OLD_CHECK = (
    "category IN ('accommodation', 'flights', 'intercity_transport', "
    "'attractions', 'experiences')"
)


def upgrade() -> None:
    with op.batch_alter_table("trip_bookings", schema=None) as batch_op:
        batch_op.drop_constraint("ck_trip_bookings_category", type_="check")
        batch_op.create_check_constraint("ck_trip_bookings_category", _NEW_CHECK)


def downgrade() -> None:
    with op.batch_alter_table("trip_bookings", schema=None) as batch_op:
        batch_op.drop_constraint("ck_trip_bookings_category", type_="check")
        batch_op.create_check_constraint("ck_trip_bookings_category", _OLD_CHECK)
