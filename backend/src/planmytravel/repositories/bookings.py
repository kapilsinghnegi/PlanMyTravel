from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.booking import TripBooking


class TripBookingRepository:
    """Persistence operations for trip booking checklist items."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_trip(self, trip_id: uuid.UUID) -> list[TripBooking]:
        result = await self.session.execute(
            select(TripBooking)
            .where(TripBooking.trip_id == trip_id)
            .order_by(TripBooking.created_at.asc(), TripBooking.title.asc())
        )
        return list(result.scalars().all())

    async def get_for_trip(
        self,
        booking_id: uuid.UUID,
        trip_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> TripBooking | None:
        stmt = select(TripBooking).where(
            TripBooking.id == booking_id,
            TripBooking.trip_id == trip_id,
        )
        if for_update:
            bind = self.session.bind
            if bind is not None and bind.dialect.name != "sqlite":
                stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def add(self, booking: TripBooking) -> TripBooking:
        self.session.add(booking)
        await self.session.flush()
        return booking

    async def delete_for_trip(self, booking_id: uuid.UUID, trip_id: uuid.UUID) -> bool:
        result = await self.session.execute(
            delete(TripBooking).where(
                TripBooking.id == booking_id,
                TripBooking.trip_id == trip_id,
            )
        )
        return (result.rowcount or 0) > 0


__all__ = ["TripBookingRepository"]
