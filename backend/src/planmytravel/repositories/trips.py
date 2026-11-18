import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.trip import Trip, TripStatus


class TripRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_row_locks(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def create(
        self,
        *,
        guest_session_id: uuid.UUID,
        requirements: dict,
    ) -> Trip:
        trip = Trip(
            guest_session_id=guest_session_id,
            status=TripStatus.COLLECTING,
            requirements=requirements,
        )
        self.session.add(trip)
        await self.session.flush()
        return trip

    async def get_for_guest(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip | None:
        statement = select(Trip).where(
            Trip.id == trip_id,
            Trip.guest_session_id == guest_session_id,
        )
        if for_update and self._supports_row_locks():
            statement = statement.with_for_update()
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def save(self, trip: Trip) -> Trip:
        self.session.add(trip)
        await self.session.flush()
        return trip
