from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.provider_credential import (
    ProviderCredentialStatus,
    UserProviderCredential,
)


class UserProviderCredentialRepository:
    """Persistence helpers for encrypted per-user BYOK API credentials."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_user(self, user_id: uuid.UUID) -> list[UserProviderCredential]:
        result = await self.session.execute(
            select(UserProviderCredential)
            .where(UserProviderCredential.user_id == user_id)
            .order_by(UserProviderCredential.provider.asc())
        )
        return list(result.scalars().all())

    async def get_for_user_provider(
        self,
        user_id: uuid.UUID,
        provider: str,
    ) -> UserProviderCredential | None:
        normalized = provider.strip().lower()
        result = await self.session.execute(
            select(UserProviderCredential).where(
                UserProviderCredential.user_id == user_id,
                UserProviderCredential.provider == normalized,
            )
        )
        return result.scalar_one_or_none()

    async def upsert_for_user(
        self,
        *,
        user_id: uuid.UUID,
        provider: str,
        encrypted_api_key: str,
        encryption_key_version: int,
        key_prefix: str,
        key_last4: str,
        status: str = ProviderCredentialStatus.ACTIVE.value,
        last_validated_at: datetime | None = None,
        last_error_code: str | None = None,
        last_error_message: str | None = None,
    ) -> UserProviderCredential:
        normalized = provider.strip().lower()
        existing = await self.get_for_user_provider(user_id, normalized)
        if existing is None:
            record = UserProviderCredential(
                user_id=user_id,
                provider=normalized,
                encrypted_api_key=encrypted_api_key,
                encryption_key_version=encryption_key_version,
                key_prefix=key_prefix,
                key_last4=key_last4,
                status=status,
                last_validated_at=last_validated_at,
                last_error_code=last_error_code,
                last_error_message=last_error_message,
            )
            self.session.add(record)
            await self.session.flush()
            return record

        existing.encrypted_api_key = encrypted_api_key
        existing.encryption_key_version = encryption_key_version
        existing.key_prefix = key_prefix
        existing.key_last4 = key_last4
        existing.status = status
        existing.last_validated_at = last_validated_at
        existing.last_error_code = last_error_code
        existing.last_error_message = last_error_message
        await self.session.flush()
        return existing

    async def update_status(
        self,
        *,
        user_id: uuid.UUID,
        provider: str,
        status: str,
        last_validated_at: datetime | None = None,
        last_error_code: str | None = None,
        last_error_message: str | None = None,
    ) -> UserProviderCredential | None:
        record = await self.get_for_user_provider(user_id, provider)
        if record is None:
            return None
        record.status = status
        if last_validated_at is not None:
            record.last_validated_at = last_validated_at
        record.last_error_code = last_error_code
        record.last_error_message = last_error_message
        await self.session.flush()
        return record

    async def delete_for_user_provider(self, user_id: uuid.UUID, provider: str) -> bool:
        normalized = provider.strip().lower()
        result = await self.session.execute(
            delete(UserProviderCredential).where(
                UserProviderCredential.user_id == user_id,
                UserProviderCredential.provider == normalized,
            )
        )
        return (result.rowcount or 0) > 0


__all__ = ["UserProviderCredentialRepository"]
