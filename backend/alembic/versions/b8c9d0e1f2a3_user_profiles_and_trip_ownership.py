"""Create users profile table and migrate trips to dual user/guest ownership.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-11-30 14:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b8c9d0e1f2a3"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("auth_subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("avatar_url", sa.String(length=2048), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("auth_subject", name="uq_users_auth_subject"),
    )
    op.create_index("ix_users_auth_subject", "users", ["auth_subject"], unique=True)

    with op.batch_alter_table("trips") as batch_op:
        batch_op.add_column(sa.Column("owner_user_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("claimed_from_guest_session_id", sa.Uuid(), nullable=True))
        batch_op.alter_column("guest_session_id", existing_type=sa.Uuid(), nullable=True)
        batch_op.create_index("ix_trips_owner_user_id", ["owner_user_id"], unique=False)
        batch_op.create_index(
            "ix_trips_claimed_from_guest_session_id",
            ["claimed_from_guest_session_id"],
            unique=False,
        )
        batch_op.create_index(
            "ix_trips_owner_user_lifecycle_updated",
            ["owner_user_id", "lifecycle_status", "updated_at"],
            unique=False,
        )
        batch_op.create_foreign_key(
            "fk_trips_owner_user_id_users",
            "users",
            ["owner_user_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_check_constraint(
            "ck_trips_single_owner",
            "(owner_user_id IS NOT NULL AND guest_session_id IS NULL) OR "
            "(owner_user_id IS NULL AND guest_session_id IS NOT NULL)",
        )


def downgrade() -> None:
    # Backfill guest_session_id from claimed_from_guest_session_id (or generate a fallback UUID)
    # before dropping user ownership so existing trips remain intact on rollback.
    op.execute(
        """
        UPDATE trips
        SET guest_session_id = claimed_from_guest_session_id
        WHERE guest_session_id IS NULL AND claimed_from_guest_session_id IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE trips
        SET guest_session_id = id
        WHERE guest_session_id IS NULL
        """
    )

    with op.batch_alter_table("trips") as batch_op:
        batch_op.drop_constraint("ck_trips_single_owner", type_="check")
        batch_op.drop_constraint("fk_trips_owner_user_id_users", type_="foreignkey")
        batch_op.drop_index("ix_trips_owner_user_lifecycle_updated")
        batch_op.drop_index("ix_trips_claimed_from_guest_session_id")
        batch_op.drop_index("ix_trips_owner_user_id")
        batch_op.alter_column("guest_session_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.drop_column("claimed_from_guest_session_id")
        batch_op.drop_column("owner_user_id")

    op.drop_index("ix_users_auth_subject", table_name="users")
    op.drop_table("users")
