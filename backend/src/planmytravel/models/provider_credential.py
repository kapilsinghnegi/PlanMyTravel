from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from planmytravel.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from planmytravel.models.user import User


class BYOKProvider(enum.StrEnum):
    GROQ = "groq"
    TAVILY = "tavily"


SUPPORTED_BYOK_PROVIDERS: tuple[str, ...] = (
    BYOKProvider.GROQ.value,
    BYOKProvider.TAVILY.value,
)


class ProviderCredentialStatus(enum.StrEnum):
    ACTIVE = "active"
    INVALID = "invalid"
    QUOTA_EXCEEDED = "quota_exceeded"
    RATE_LIMITED = "rate_limited"
    UNVERIFIED = "unverified"


class UserProviderCredential(TimestampMixin, Base):
    """Encrypted per-user BYOK API credential metadata for supported AI providers."""

    __tablename__ = "user_provider_credentials"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    encryption_key_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    key_prefix: Mapped[str] = mapped_column(
        String(16), nullable=False, default="", server_default=""
    )
    key_last4: Mapped[str] = mapped_column(
        String(8), nullable=False, default="", server_default=""
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ProviderCredentialStatus.ACTIVE.value,
        server_default=ProviderCredentialStatus.ACTIVE.value,
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship(back_populates="provider_credentials")

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "provider",
            name="uq_user_provider_credentials_user_provider",
        ),
        CheckConstraint(
            "provider IN ('groq', 'tavily')",
            name="ck_user_provider_credentials_provider",
        ),
        Index("ix_user_provider_credentials_user_provider", "user_id", "provider"),
    )

    def __repr__(self) -> str:
        return (
            f"UserProviderCredential(id={self.id!r}, user_id={self.user_id!r}, "
            f"provider={self.provider!r}, status={self.status!r})"
        )


__all__ = [
    "SUPPORTED_BYOK_PROVIDERS",
    "BYOKProvider",
    "ProviderCredentialStatus",
    "UserProviderCredential",
]
