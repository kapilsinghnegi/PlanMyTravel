from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from planmytravel.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from planmytravel.models.provider_credential import UserProviderCredential
    from planmytravel.models.trip import Trip


class User(TimestampMixin, Base):
    """Application-level user profile keyed by verified Neon Auth subject."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    auth_subject: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
    )
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    trips: Mapped[list[Trip]] = relationship(
        back_populates="owner",
        cascade="all, delete-orphan",
    )
    provider_credentials: Mapped[list[UserProviderCredential]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
