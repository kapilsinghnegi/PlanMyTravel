from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.db.base import utcnow
from planmytravel.models.sharing import TripShareLink


class TripShareRepository:
    """Persistence helpers for revocable, token-hashed trip share links."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_row_locks(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def count_active_for_trip(
        self,
        trip_id: uuid.UUID,
        *,
        now: dt.datetime | None = None,
    ) -> int:
        current = now or utcnow()
        stmt = select(func.count(TripShareLink.id)).where(
            TripShareLink.trip_id == trip_id,
            TripShareLink.revoked_at.is_(None),
            (TripShareLink.expires_at.is_(None) | (TripShareLink.expires_at > current)),
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one() or 0)

    async def create(
        self,
        *,
        trip_id: uuid.UUID,
        created_by_user_id: uuid.UUID,
        token_hash: str,
        label: str | None = None,
        expires_at: dt.datetime | None = None,
    ) -> TripShareLink:
        link = TripShareLink(
            trip_id=trip_id,
            created_by_user_id=created_by_user_id,
            token_hash=token_hash,
            label=label,
            expires_at=expires_at,
        )
        self.session.add(link)
        await self.session.flush()
        return link

    async def list_for_trip(self, trip_id: uuid.UUID) -> list[TripShareLink]:
        stmt = (
            select(TripShareLink)
            .where(TripShareLink.trip_id == trip_id)
            .order_by(TripShareLink.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id_for_trip(
        self,
        share_id: uuid.UUID,
        trip_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> TripShareLink | None:
        stmt = select(TripShareLink).where(
            TripShareLink.id == share_id,
            TripShareLink.trip_id == trip_id,
        )
        if for_update and self._supports_row_locks():
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_token_hash(self, token_hash: str) -> TripShareLink | None:
        stmt = select(TripShareLink).where(TripShareLink.token_hash == token_hash)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke(
        self,
        share_id: uuid.UUID,
        trip_id: uuid.UUID,
    ) -> TripShareLink | None:
        link = await self.get_by_id_for_trip(share_id, trip_id, for_update=True)
        if link is None:
            return None
        if link.revoked_at is None:
            now = utcnow()
            await self.session.execute(
                update(TripShareLink)
                .where(
                    TripShareLink.id == share_id,
                    TripShareLink.trip_id == trip_id,
                    TripShareLink.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            await self.session.flush()
            link = await self.get_by_id_for_trip(share_id, trip_id)
        return link

    async def record_access(self, share_id: uuid.UUID) -> None:
        now = utcnow()
        await self.session.execute(
            update(TripShareLink)
            .where(TripShareLink.id == share_id)
            .values(
                access_count=TripShareLink.access_count + 1,
                last_accessed_at=now,
            )
        )
