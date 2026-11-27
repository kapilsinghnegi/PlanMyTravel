import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.auth import RequestIdentity, coerce_identity
from planmytravel.core.exceptions import ForbiddenError
from planmytravel.models.checkpoint import LangGraphCheckpoint, LangGraphCheckpointWrite
from planmytravel.models.conversation import Conversation
from planmytravel.models.itinerary import (
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEditProposal,
    ItineraryGenerationJob,
)
from planmytravel.models.message import Message
from planmytravel.models.research import ResearchEvidence, ResearchJob, ResearchResult
from planmytravel.models.trip import Trip, TripLifecycleStatus, TripStatus
from planmytravel.models.usage import AIUsageLog


class TripRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_row_locks(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def create(
        self,
        *,
        owner_user_id: uuid.UUID | None = None,
        guest_session_id: uuid.UUID | None = None,
        requirements: dict,
    ) -> Trip:
        if (owner_user_id is None) == (guest_session_id is None):
            raise ValueError("Trip must have exactly one of owner_user_id or guest_session_id")
        trip = Trip(
            owner_user_id=owner_user_id,
            guest_session_id=guest_session_id,
            status=TripStatus.COLLECTING,
            lifecycle_status=TripLifecycleStatus.ACTIVE,
            requirements=requirements,
        )
        self.session.add(trip)
        await self.session.flush()
        return trip

    async def get_for_user(
        self,
        trip_id: uuid.UUID,
        owner_user_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip | None:
        statement = select(Trip).where(
            Trip.id == trip_id,
            Trip.owner_user_id == owner_user_id,
        )
        if for_update and self._supports_row_locks():
            statement = statement.with_for_update()
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def get_for_guest(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip | None:
        statement = select(Trip).where(
            Trip.id == trip_id,
            Trip.owner_user_id.is_(None),
            Trip.guest_session_id == guest_session_id,
        )
        if for_update and self._supports_row_locks():
            statement = statement.with_for_update()
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def get_for_identity(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip | None:
        resolved = coerce_identity(identity)
        if resolved.is_authenticated and resolved.user_id is not None:
            return await self.get_for_user(trip_id, resolved.user_id, for_update=for_update)
        if resolved.guest_session_id is not None:
            return await self.get_for_guest(
                trip_id, resolved.guest_session_id, for_update=for_update
            )
        return None

    async def list_for_user(self, owner_user_id: uuid.UUID) -> list[Trip]:
        result = await self.session.execute(
            select(Trip)
            .where(Trip.owner_user_id == owner_user_id)
            .order_by(Trip.updated_at.desc(), Trip.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_for_guest(self, guest_session_id: uuid.UUID) -> list[Trip]:
        result = await self.session.execute(
            select(Trip)
            .where(
                Trip.owner_user_id.is_(None),
                Trip.guest_session_id == guest_session_id,
            )
            .order_by(Trip.updated_at.desc(), Trip.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_for_identity(self, identity: RequestIdentity | uuid.UUID) -> list[Trip]:
        resolved = coerce_identity(identity)
        if resolved.is_authenticated and resolved.user_id is not None:
            return await self.list_for_user(resolved.user_id)
        if resolved.guest_session_id is not None:
            return await self.list_for_guest(resolved.guest_session_id)
        return []

    async def get_claimed_from_guest_session(
        self,
        guest_session_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> list[Trip]:
        statement = select(Trip).where(Trip.claimed_from_guest_session_id == guest_session_id)
        if for_update and self._supports_row_locks():
            statement = statement.with_for_update()
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def claim_guest_trips(
        self,
        *,
        guest_session_id: uuid.UUID,
        owner_user_id: uuid.UUID,
    ) -> tuple[list[uuid.UUID], int, int]:
        """Atomically transfer unowned guest trips to ``owner_user_id``.

        Uses a single conditional UPDATE ... WHERE owner_user_id IS NULL so concurrent
        claim attempts can never double-claim or split ownership.
        Returns ``(claimed_trip_ids, already_claimed_or_unavailable, remaining_guest_trips)``.
        Raises ``ForbiddenError`` if the guest session was already claimed by another user.
        """
        prior_claimed = await self.get_claimed_from_guest_session(guest_session_id, for_update=True)
        claimed_by_other = sum(
            1
            for trip in prior_claimed
            if trip.owner_user_id is not None and trip.owner_user_id != owner_user_id
        )
        if claimed_by_other > 0:
            raise ForbiddenError("These guest trips have already been claimed by another account.")

        update_stmt = (
            update(Trip)
            .where(
                Trip.guest_session_id == guest_session_id,
                Trip.owner_user_id.is_(None),
            )
            .values(
                owner_user_id=owner_user_id,
                claimed_from_guest_session_id=guest_session_id,
                guest_session_id=None,
            )
            .returning(Trip.id)
        )
        claimed_ids = list((await self.session.execute(update_stmt)).scalars().all())
        if claimed_ids:
            from planmytravel.ai.graph.checkpointer import migrate_trip_checkpoints

            await migrate_trip_checkpoints(
                self.session,
                trip_ids=claimed_ids,
                old_owner_scope=f"guest:{guest_session_id}",
                new_owner_scope=f"user:{owner_user_id}",
            )
        await self.session.flush()

        post_claimed = await self.get_claimed_from_guest_session(guest_session_id)
        if not claimed_ids and any(
            t.owner_user_id is not None and t.owner_user_id != owner_user_id for t in post_claimed
        ):
            raise ForbiddenError("These guest trips have already been claimed by another account.")

        claimed_set = set(claimed_ids)
        unavailable = sum(
            1 for t in post_claimed if t.owner_user_id == owner_user_id and t.id not in claimed_set
        )
        remaining = len(await self.list_for_guest(guest_session_id))
        return claimed_ids, unavailable, remaining

    async def get_research_summaries(
        self, trip_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, str | None]:
        """Return ``{trip_id: destination_image_url}`` for trips having research results."""
        if not trip_ids:
            return {}
        rows = await self.session.execute(
            select(
                ResearchResult.trip_id,
                ResearchResult.result,
                ResearchResult.is_active,
                ResearchResult.created_at,
            )
            .where(ResearchResult.trip_id.in_(trip_ids))
            .order_by(ResearchResult.is_active.desc(), ResearchResult.created_at.desc())
        )
        summaries: dict[uuid.UUID, str | None] = {}
        for trip_id, payload, _is_active, _created_at in rows.all():
            if trip_id in summaries:
                continue
            image_url: str | None = None
            if isinstance(payload, dict):
                dest_img = payload.get("destination_image")
                if isinstance(dest_img, dict):
                    raw_url = dest_img.get("image_url")
                    if isinstance(raw_url, str) and raw_url.strip():
                        image_url = raw_url.strip()
            summaries[trip_id] = image_url
        return summaries

    async def get_itinerary_summaries(
        self, trip_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[bool, int | None]]:
        """Return ``{trip_id: (has_itinerary, finalized_version_number)}``."""
        if not trip_ids:
            return {}
        rows = await self.session.execute(
            select(
                Itinerary.trip_id,
                Itinerary.status,
                Itinerary.version_number,
            ).where(Itinerary.trip_id.in_(trip_ids))
        )
        summaries: dict[uuid.UUID, tuple[bool, int | None]] = {}
        for trip_id, itin_status, version_num in rows.all():
            _had, finalized_ver = summaries.get(trip_id, (False, None))
            status_val = itin_status.value if hasattr(itin_status, "value") else str(itin_status)
            if status_val == "finalized":
                finalized_ver = version_num
            summaries[trip_id] = (True, finalized_ver)
        return summaries

    async def save(self, trip: Trip) -> Trip:
        self.session.add(trip)
        await self.session.flush()
        return trip

    async def delete_trip(self, trip: Trip) -> None:
        """Safely delete a trip and all dependent records preserving referential integrity."""
        trip_id = trip.id

        # Break circular FK pointers from trips -> itineraries and itineraries.source_version_id
        # before removing child records so deletion works cleanly on both PostgreSQL & SQLite.
        await self.session.execute(
            update(Trip)
            .where(Trip.id == trip_id)
            .values(
                head_itinerary_id=None,
                finalized_itinerary_id=None,
                published_itinerary_id=None,
            )
        )
        await self.session.execute(
            delete(ItineraryEditProposal).where(ItineraryEditProposal.trip_id == trip_id)
        )
        await self.session.execute(
            delete(ItineraryGenerationJob).where(ItineraryGenerationJob.trip_id == trip_id)
        )

        itinerary_ids = list(
            (await self.session.execute(select(Itinerary.id).where(Itinerary.trip_id == trip_id)))
            .scalars()
            .all()
        )
        if itinerary_ids:
            await self.session.execute(
                update(Itinerary).where(Itinerary.trip_id == trip_id).values(source_version_id=None)
            )
            day_ids = list(
                (
                    await self.session.execute(
                        select(ItineraryDay.id).where(ItineraryDay.itinerary_id.in_(itinerary_ids))
                    )
                )
                .scalars()
                .all()
            )
            if day_ids:
                await self.session.execute(
                    delete(ItineraryActivity).where(ItineraryActivity.day_id.in_(day_ids))
                )
            await self.session.execute(
                delete(ItineraryDay).where(ItineraryDay.itinerary_id.in_(itinerary_ids))
            )
            await self.session.execute(delete(Itinerary).where(Itinerary.trip_id == trip_id))

        research_job_ids = list(
            (
                await self.session.execute(
                    select(ResearchJob.id).where(ResearchJob.trip_id == trip_id)
                )
            )
            .scalars()
            .all()
        )
        if research_job_ids:
            await self.session.execute(
                delete(AIUsageLog).where(AIUsageLog.job_id.in_(research_job_ids))
            )
            await self.session.execute(
                delete(ResearchEvidence).where(ResearchEvidence.job_id.in_(research_job_ids))
            )
        await self.session.execute(delete(ResearchResult).where(ResearchResult.trip_id == trip_id))
        await self.session.execute(delete(ResearchJob).where(ResearchJob.trip_id == trip_id))

        conversation_ids = list(
            (
                await self.session.execute(
                    select(Conversation.id).where(Conversation.trip_id == trip_id)
                )
            )
            .scalars()
            .all()
        )
        if conversation_ids:
            await self.session.execute(
                delete(Message).where(Message.conversation_id.in_(conversation_ids))
            )
        await self.session.execute(delete(Conversation).where(Conversation.trip_id == trip_id))
        await self.session.execute(
            delete(LangGraphCheckpointWrite).where(LangGraphCheckpointWrite.trip_id == trip_id)
        )
        await self.session.execute(
            delete(LangGraphCheckpoint).where(LangGraphCheckpoint.trip_id == trip_id)
        )

        await self.session.execute(delete(Trip).where(Trip.id == trip_id))
        await self.session.flush()
