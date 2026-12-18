from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from planmytravel.db.base import utcnow
from planmytravel.models.itinerary import (
    ActivityType,
    CheckpointSourceType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryEditProposal,
    ItineraryStatus,
    ProposalStatus,
)
from planmytravel.models.trip import Trip
from planmytravel.planning.editor import WorkingItinerary


class ItineraryRepository:
    """Database persistence for itineraries, days, and scheduled activities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_row_locks(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def get_next_version_number(self, trip_id: uuid.UUID) -> int:
        """Get the next version number for a trip's itinerary."""
        result = await self.session.execute(
            select(func.coalesce(func.max(Itinerary.version_number), 0)).where(
                Itinerary.trip_id == trip_id
            )
        )
        current_max = result.scalar_one()
        return current_max + 1

    async def get_by_id(
        self,
        itinerary_id: uuid.UUID,
        trip_id: uuid.UUID | None = None,
        *,
        for_update: bool = False,
        populate_existing: bool = False,
    ) -> Itinerary | None:
        """Fetch an itinerary by ID with days and activities preloaded."""
        stmt = (
            select(Itinerary)
            .options(selectinload(Itinerary.days).selectinload(ItineraryDay.activities))
            .where(Itinerary.id == itinerary_id)
        )
        if populate_existing:
            stmt = stmt.execution_options(populate_existing=True)
        if trip_id is not None:
            stmt = stmt.where(Itinerary.trip_id == trip_id)
        if for_update and self._supports_row_locks():
            stmt = stmt.with_for_update()

        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_active_for_trip(
        self,
        trip_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Itinerary | None:
        """Fetch the current active itinerary for a trip."""
        stmt = (
            select(Itinerary)
            .options(selectinload(Itinerary.days).selectinload(ItineraryDay.activities))
            .where(Itinerary.trip_id == trip_id, Itinerary.is_active.is_(True))
            .order_by(Itinerary.version_number.desc())
            .limit(1)
        )
        if for_update and self._supports_row_locks():
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_trip(self, trip_id: uuid.UUID) -> list[Itinerary]:
        """List all itinerary versions for a trip, newest version first."""
        stmt = (
            select(Itinerary)
            .options(selectinload(Itinerary.days).selectinload(ItineraryDay.activities))
            .where(Itinerary.trip_id == trip_id)
            .order_by(Itinerary.version_number.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_idempotency_key(
        self,
        trip_id: uuid.UUID,
        idempotency_key: str,
    ) -> Itinerary | None:
        """Fetch an itinerary checkpoint previously created with this idempotency key."""
        stmt = (
            select(Itinerary)
            .options(selectinload(Itinerary.days).selectinload(ItineraryDay.activities))
            .where(
                Itinerary.trip_id == trip_id,
                Itinerary.idempotency_key == idempotency_key,
            )
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def set_active_version(
        self,
        trip_id: uuid.UUID,
        itinerary_id: uuid.UUID,
    ) -> Itinerary | None:
        """Transactionally move HEAD to target itinerary version without duplicating snapshots."""
        target = await self.get_by_id(itinerary_id, trip_id=trip_id)
        if target is None:
            return None
        await self.session.execute(
            update(Itinerary).where(Itinerary.trip_id == trip_id).values(is_active=False)
        )
        await self.session.execute(
            update(Itinerary)
            .where(Itinerary.id == itinerary_id, Itinerary.trip_id == trip_id)
            .values(is_active=True)
        )
        await self.session.execute(
            update(Trip)
            .where(Trip.id == trip_id)
            .values(
                head_itinerary_id=itinerary_id,
                finalized_itinerary_id=(
                    itinerary_id if target.status == ItineraryStatus.FINALIZED else None
                ),
            )
        )
        await self.session.flush()
        return await self.get_by_id(itinerary_id, trip_id=trip_id, populate_existing=True)

    async def mark_head_finalized(self, trip: Trip, head: Itinerary) -> Itinerary:
        """Atomically finalize the active HEAD and supersede any prior finalized version."""
        await self.session.execute(
            update(Itinerary)
            .where(
                Itinerary.trip_id == trip.id,
                Itinerary.id != head.id,
                Itinerary.status == ItineraryStatus.FINALIZED,
            )
            .values(status=ItineraryStatus.ARCHIVED, was_ever_finalized=True)
        )
        now = utcnow()
        head.status = ItineraryStatus.FINALIZED
        head.was_ever_finalized = True
        head.finalized_at = now
        trip.head_itinerary_id = head.id
        trip.finalized_itinerary_id = head.id
        trip.published_itinerary_id = head.id
        await self.session.flush()
        reloaded = await self.get_by_id(head.id, trip_id=trip.id, populate_existing=True)
        assert reloaded is not None
        return reloaded

    async def mark_head_reopened(self, trip: Trip, head: Itinerary) -> Itinerary:
        """Reopen the currently finalized HEAD back into an editable Reopened Draft state."""
        head.status = ItineraryStatus.REOPENED
        head.reopened_at = utcnow()
        trip.head_itinerary_id = head.id
        trip.finalized_itinerary_id = None
        await self.session.flush()
        reloaded = await self.get_by_id(head.id, trip_id=trip.id, populate_existing=True)
        assert reloaded is not None
        return reloaded

    async def create_itinerary(
        self,
        *,
        trip_id: uuid.UUID,
        title: str = "Trip Itinerary",
        description: str | None = None,
        currency: str = "USD",
        total_cost: float | None = None,
        is_active: bool = True,
        status: ItineraryStatus = ItineraryStatus.DRAFT,
        version_summary: str | None = None,
        source_type: CheckpointSourceType = CheckpointSourceType.INITIAL_GENERATION,
        source_version_id: uuid.UUID | None = None,
        parent_version_number: int | None = None,
        was_ever_finalized: bool = False,
        change_stats: dict[str, int] | None = None,
        idempotency_key: str | None = None,
        finalized_at: dt.datetime | None = None,
        reopened_at: dt.datetime | None = None,
        generation_metadata: dict[str, Any] | None = None,
        days_data: list[dict[str, Any]] | None = None,
    ) -> Itinerary:
        """Create a new immutable itinerary checkpoint and update authoritative HEAD pointers."""
        version_number = await self.get_next_version_number(trip_id)

        if is_active:
            # Deactivate older HEAD and supersede any prior finalized HEAD (history preserved).
            await self.session.execute(
                update(Itinerary).where(Itinerary.trip_id == trip_id).values(is_active=False)
            )
            await self.session.execute(
                update(Itinerary)
                .where(
                    Itinerary.trip_id == trip_id,
                    Itinerary.status == ItineraryStatus.FINALIZED,
                )
                .values(status=ItineraryStatus.ARCHIVED, was_ever_finalized=True)
            )
            await self.session.flush()

        itinerary = Itinerary(
            trip_id=trip_id,
            version_number=version_number,
            is_active=is_active,
            status=status,
            title=title,
            description=description,
            total_cost=total_cost,
            currency=currency,
            version_summary=version_summary,
            source_type=source_type,
            source_version_id=source_version_id,
            parent_version_number=parent_version_number,
            was_ever_finalized=was_ever_finalized or (status == ItineraryStatus.FINALIZED),
            change_stats=dict(change_stats or {}),
            idempotency_key=idempotency_key,
            finalized_at=finalized_at,
            reopened_at=reopened_at,
            generation_metadata=generation_metadata or {},
        )
        self.session.add(itinerary)
        await self.session.flush()

        if is_active:
            await self.session.execute(
                update(Trip)
                .where(Trip.id == trip_id)
                .values(
                    head_itinerary_id=itinerary.id,
                    finalized_itinerary_id=(
                        itinerary.id if status == ItineraryStatus.FINALIZED else None
                    ),
                )
            )

        if days_data:
            for day_dict in days_data:
                day = ItineraryDay(
                    itinerary_id=itinerary.id,
                    day_number=day_dict["day_number"],
                    date=day_dict.get("date"),
                    title=day_dict["title"],
                    description=day_dict.get("description"),
                    notes=day_dict.get("notes"),
                )
                self.session.add(day)
                await self.session.flush()

                activities_data = day_dict.get("activities", [])
                for idx, act_dict in enumerate(activities_data):
                    activity = ItineraryActivity(
                        day_id=day.id,
                        order_index=act_dict.get("order_index", idx),
                        title=act_dict["title"],
                        description=act_dict.get("description"),
                        activity_type=act_dict.get("activity_type", ActivityType.ACTIVITY),
                        start_time=act_dict.get("start_time"),
                        end_time=act_dict.get("end_time"),
                        duration_minutes=act_dict.get("duration_minutes"),
                        location_name=act_dict.get("location_name"),
                        location_address=act_dict.get("location_address"),
                        latitude=act_dict.get("latitude"),
                        longitude=act_dict.get("longitude"),
                        cost_amount=act_dict.get("cost_amount"),
                        currency=act_dict.get("currency", currency),
                        source_evidence_ids=act_dict.get("source_evidence_ids", []),
                        is_custom=act_dict.get("is_custom", False),
                        is_manually_edited=act_dict.get("is_manually_edited", False),
                        manually_edited_fields=act_dict.get("manually_edited_fields", []),
                        is_must_visit=act_dict.get("is_must_visit", False),
                        metadata_=act_dict.get("metadata", {}),
                    )
                    self.session.add(activity)

            await self.session.flush()

        # Re-fetch with all relationships loaded
        loaded = await self.get_by_id(itinerary.id, trip_id=trip_id)
        assert loaded is not None
        return loaded

    async def create_version_from_working(
        self,
        *,
        trip_id: uuid.UUID,
        working: WorkingItinerary,
        status: ItineraryStatus = ItineraryStatus.DRAFT,
        version_summary: str | None = None,
        source_type: CheckpointSourceType = CheckpointSourceType.MANUAL_SAVE,
        source_version_id: uuid.UUID | None = None,
        parent_version_number: int | None = None,
        change_stats: dict[str, int] | None = None,
        idempotency_key: str | None = None,
        reopened_at: dt.datetime | None = None,
        is_manual_branch: bool = False,
    ) -> Itinerary:
        """Persist a WorkingItinerary snapshot as the next active major version."""
        meta = dict(working.generation_metadata or {})
        meta["is_manual_branch"] = is_manual_branch
        days_data = [
            {
                "day_number": d.day_number,
                "date": d.date,
                "title": d.title,
                "description": d.description,
                "notes": d.notes,
                "activities": [
                    {
                        "order_index": idx,
                        "title": a.title,
                        "description": a.description,
                        "activity_type": a.activity_type,
                        "start_time": a.start_time,
                        "end_time": a.end_time,
                        "duration_minutes": a.duration_minutes,
                        "location_name": a.location_name,
                        "location_address": a.location_address,
                        "latitude": a.latitude,
                        "longitude": a.longitude,
                        "cost_amount": a.cost_amount,
                        "currency": a.currency or working.currency,
                        "source_evidence_ids": list(a.source_evidence_ids),
                        "is_custom": a.is_custom,
                        "is_manually_edited": a.is_manually_edited,
                        "manually_edited_fields": list(a.manually_edited_fields),
                        "is_must_visit": a.is_must_visit,
                        "metadata": dict(a.metadata),
                    }
                    for idx, a in enumerate(d.activities)
                ],
            }
            for d in working.days
        ]
        return await self.create_itinerary(
            trip_id=trip_id,
            title=working.title,
            description=working.description,
            currency=working.currency,
            total_cost=working.total_cost,
            is_active=True,
            status=status,
            version_summary=version_summary,
            source_type=source_type,
            source_version_id=source_version_id,
            parent_version_number=parent_version_number,
            change_stats=change_stats,
            idempotency_key=idempotency_key,
            reopened_at=reopened_at,
            generation_metadata=meta,
            days_data=days_data,
        )

    async def sync_working_snapshot(
        self,
        itinerary: Itinerary,
        working: WorkingItinerary,
        *,
        version_summary: str | None = None,
    ) -> Itinerary:
        """Synchronize grouped edits onto an active manual-working itinerary version."""
        itinerary.title = working.title
        itinerary.description = working.description
        itinerary.total_cost = working.total_cost
        itinerary.currency = working.currency
        if version_summary is not None:
            itinerary.version_summary = version_summary
        itinerary.generation_metadata = dict(working.generation_metadata or {})

        day_by_num = {d.day_number: d for d in itinerary.days}
        old_act_by_id: dict[uuid.UUID, ItineraryActivity] = {
            a.id: a for d in itinerary.days for a in d.activities
        }
        retained_act_ids: set[uuid.UUID] = set()

        for w_day in working.days:
            orm_day = day_by_num.get(w_day.day_number)
            if orm_day is None:
                orm_day = ItineraryDay(
                    itinerary_id=itinerary.id,
                    day_number=w_day.day_number,
                    date=w_day.date,
                    title=w_day.title,
                    description=w_day.description,
                    notes=w_day.notes,
                )
                self.session.add(orm_day)
                await self.session.flush()
                day_by_num[w_day.day_number] = orm_day
            else:
                orm_day.date = w_day.date
                orm_day.title = w_day.title
                orm_day.description = w_day.description
                orm_day.notes = w_day.notes

            for idx, w_act in enumerate(w_day.activities):
                existing = old_act_by_id.get(w_act.id)
                if existing is not None:
                    retained_act_ids.add(existing.id)
                    existing.day_id = orm_day.id
                    existing.order_index = idx
                    existing.title = w_act.title
                    existing.description = w_act.description
                    existing.activity_type = w_act.activity_type
                    existing.start_time = w_act.start_time
                    existing.end_time = w_act.end_time
                    existing.duration_minutes = w_act.duration_minutes
                    existing.location_name = w_act.location_name
                    existing.location_address = w_act.location_address
                    existing.latitude = w_act.latitude
                    existing.longitude = w_act.longitude
                    existing.cost_amount = w_act.cost_amount
                    existing.currency = w_act.currency
                    existing.source_evidence_ids = list(w_act.source_evidence_ids)
                    existing.is_custom = w_act.is_custom
                    existing.is_manually_edited = w_act.is_manually_edited
                    existing.manually_edited_fields = list(w_act.manually_edited_fields)
                    existing.is_must_visit = w_act.is_must_visit
                    existing.metadata_ = dict(w_act.metadata)
                else:
                    new_act = ItineraryActivity(
                        id=w_act.id,
                        day_id=orm_day.id,
                        order_index=idx,
                        title=w_act.title,
                        description=w_act.description,
                        activity_type=w_act.activity_type,
                        start_time=w_act.start_time,
                        end_time=w_act.end_time,
                        duration_minutes=w_act.duration_minutes,
                        location_name=w_act.location_name,
                        location_address=w_act.location_address,
                        latitude=w_act.latitude,
                        longitude=w_act.longitude,
                        cost_amount=w_act.cost_amount,
                        currency=w_act.currency or working.currency,
                        source_evidence_ids=list(w_act.source_evidence_ids),
                        is_custom=w_act.is_custom,
                        is_manually_edited=w_act.is_manually_edited,
                        manually_edited_fields=list(w_act.manually_edited_fields),
                        is_must_visit=w_act.is_must_visit,
                        metadata_=dict(w_act.metadata),
                    )
                    self.session.add(new_act)
                    retained_act_ids.add(w_act.id)

        for old_id, old_act in old_act_by_id.items():
            if old_id not in retained_act_ids:
                await self.session.delete(old_act)

        await self.session.flush()
        reloaded = await self.get_by_id(
            itinerary.id,
            trip_id=itinerary.trip_id,
            populate_existing=True,
        )
        assert reloaded is not None
        return reloaded

    async def update_itinerary(
        self,
        itinerary: Itinerary,
        *,
        title: str | None = None,
        description: str | None = None,
        is_active: bool | None = None,
        status: ItineraryStatus | None = None,
        total_cost: float | None = None,
        currency: str | None = None,
        generation_metadata: dict[str, Any] | None = None,
    ) -> Itinerary:
        """Update metadata on an existing itinerary."""
        if is_active is True and not itinerary.is_active:
            await self.session.execute(
                update(Itinerary)
                .where(Itinerary.trip_id == itinerary.trip_id, Itinerary.id != itinerary.id)
                .values(is_active=False)
            )
            await self.session.flush()
            itinerary.is_active = True
            await self.session.execute(
                update(Trip)
                .where(Trip.id == itinerary.trip_id)
                .values(head_itinerary_id=itinerary.id)
            )
        elif is_active is False:
            raise ValueError("Cannot deactivate an itinerary directly without activating another.")

        if title is not None:
            itinerary.title = title
        if description is not None:
            itinerary.description = description
        if status is not None:
            itinerary.status = status
        if total_cost is not None:
            itinerary.total_cost = total_cost
        if currency is not None:
            itinerary.currency = currency
        if generation_metadata is not None:
            itinerary.generation_metadata = generation_metadata

        await self.session.flush()
        return itinerary

    async def get_day_by_number(
        self,
        itinerary_id: uuid.UUID,
        day_number: int,
    ) -> ItineraryDay | None:
        """Fetch a specific day of an itinerary with its activities loaded."""
        stmt = (
            select(ItineraryDay)
            .options(selectinload(ItineraryDay.activities))
            .where(
                ItineraryDay.itinerary_id == itinerary_id,
                ItineraryDay.day_number == day_number,
            )
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_activity_by_id(
        self,
        activity_id: uuid.UUID,
    ) -> ItineraryActivity | None:
        """Fetch an activity by ID."""
        stmt = (
            select(ItineraryActivity)
            .options(selectinload(ItineraryActivity.day))
            .where(ItineraryActivity.id == activity_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_activity(
        self,
        day_id: uuid.UUID,
        *,
        title: str,
        description: str | None = None,
        activity_type: ActivityType = ActivityType.ACTIVITY,
        start_time: str | None = None,
        end_time: str | None = None,
        duration_minutes: int | None = None,
        location_name: str | None = None,
        location_address: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        cost_amount: float | None = None,
        currency: str | None = None,
        source_evidence_ids: list[str] | None = None,
        is_custom: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> ItineraryActivity:
        """Add an activity to a day with automatic order_index calculation."""
        # Find next order_index
        result = await self.session.execute(
            select(func.coalesce(func.max(ItineraryActivity.order_index), -1)).where(
                ItineraryActivity.day_id == day_id
            )
        )
        next_order = result.scalar_one() + 1

        activity = ItineraryActivity(
            day_id=day_id,
            order_index=next_order,
            title=title,
            description=description,
            activity_type=activity_type,
            start_time=start_time,
            end_time=end_time,
            duration_minutes=duration_minutes,
            location_name=location_name,
            location_address=location_address,
            latitude=latitude,
            longitude=longitude,
            cost_amount=cost_amount,
            currency=currency,
            source_evidence_ids=source_evidence_ids or [],
            is_custom=is_custom,
            is_manually_edited=False,
            metadata_=metadata or {},
        )
        self.session.add(activity)
        await self.session.flush()
        return activity

    async def update_activity(
        self,
        activity: ItineraryActivity,
        *,
        title: str | None = None,
        description: str | None = None,
        activity_type: ActivityType | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        duration_minutes: int | None = None,
        location_name: str | None = None,
        location_address: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        cost_amount: float | None = None,
        currency: str | None = None,
        source_evidence_ids: list[str] | None = None,
        is_custom: bool | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ItineraryActivity:
        """Update an activity and mark it as manually edited."""
        if title is not None:
            activity.title = title
        if description is not None:
            activity.description = description
        if activity_type is not None:
            activity.activity_type = activity_type
        if start_time is not None:
            activity.start_time = start_time
        if end_time is not None:
            activity.end_time = end_time
        if duration_minutes is not None:
            activity.duration_minutes = duration_minutes
        if location_name is not None:
            activity.location_name = location_name
        if location_address is not None:
            activity.location_address = location_address
        if latitude is not None:
            activity.latitude = latitude
        if longitude is not None:
            activity.longitude = longitude
        if cost_amount is not None:
            activity.cost_amount = cost_amount
        if currency is not None:
            activity.currency = currency
        if source_evidence_ids is not None:
            activity.source_evidence_ids = source_evidence_ids
        if is_custom is not None:
            activity.is_custom = is_custom
        if metadata is not None:
            activity.metadata_ = metadata

        activity.is_manually_edited = True
        await self.session.flush()
        return activity

    async def delete_activity(self, activity: ItineraryActivity) -> None:
        """Delete an activity and re-compact remaining activity order indices."""
        day_id = activity.day_id
        removed_order = activity.order_index
        day = activity.day

        await self.session.delete(activity)
        await self.session.flush()

        # Decrement order_index of subsequent activities
        await self.session.execute(
            update(ItineraryActivity)
            .where(
                ItineraryActivity.day_id == day_id,
                ItineraryActivity.order_index > removed_order,
            )
            .values(order_index=ItineraryActivity.order_index - 1)
        )
        await self.session.flush()

        if day is not None:
            self.session.expire(day, ["activities"])

    async def reorder_activities(
        self,
        day_id: uuid.UUID,
        ordered_activity_ids: list[uuid.UUID],
    ) -> list[ItineraryActivity]:
        """Sequentially reorder all activities for a given day.

        Uses temporary negative indexing to avoid unique index collisions.
        """
        # Fetch current activities
        result = await self.session.execute(
            select(ItineraryActivity).where(ItineraryActivity.day_id == day_id)
        )
        activities = list(result.scalars().all())
        act_map = {act.id: act for act in activities}

        # Step 1: Assign negative temporary order indices
        for idx, act_id in enumerate(ordered_activity_ids):
            if act_id in act_map:
                act_map[act_id].order_index = -(idx + 1)
        await self.session.flush()

        # Step 2: Assign final positive sequential indices 0, 1, 2...
        for idx, act_id in enumerate(ordered_activity_ids):
            if act_id in act_map:
                act_map[act_id].order_index = idx
        await self.session.flush()

        # Return updated ordered list
        stmt = (
            select(ItineraryActivity)
            .where(ItineraryActivity.day_id == day_id)
            .order_by(ItineraryActivity.order_index.asc())
        )
        final_result = await self.session.execute(stmt)
        return list(final_result.scalars().all())


class ItineraryProposalRepository:
    """Persistence and transactional status transitions for AI itinerary edit proposals."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _supports_row_locks(self) -> bool:
        bind = self.session.bind
        return bool(bind is not None and bind.dialect.name != "sqlite")

    async def create(
        self,
        *,
        trip_id: uuid.UUID,
        base_itinerary_id: uuid.UUID,
        base_version_number: int,
        user_request: str,
        operations: list[dict[str, Any]],
        affected_days: list[int],
        explanation: str,
        preview_diff: dict[str, Any],
        budget_impact: dict[str, Any],
        travel_time_impact: dict[str, Any],
        validation_results: dict[str, Any],
        manual_conflicts: list[dict[str, Any]],
    ) -> ItineraryEditProposal:
        proposal = ItineraryEditProposal(
            trip_id=trip_id,
            base_itinerary_id=base_itinerary_id,
            base_version_number=base_version_number,
            status=ProposalStatus.PENDING,
            user_request=user_request,
            operations=operations,
            affected_days=affected_days,
            explanation=explanation,
            preview_diff=preview_diff,
            budget_impact=budget_impact,
            travel_time_impact=travel_time_impact,
            validation_results=validation_results,
            manual_conflicts=manual_conflicts,
        )
        self.session.add(proposal)
        await self.session.flush()
        return proposal

    async def get_by_id(
        self,
        proposal_id: uuid.UUID,
        trip_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> ItineraryEditProposal | None:
        stmt = select(ItineraryEditProposal).where(
            ItineraryEditProposal.id == proposal_id,
            ItineraryEditProposal.trip_id == trip_id,
        )
        if for_update and self._supports_row_locks():
            stmt = stmt.with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_trip(self, trip_id: uuid.UUID) -> list[ItineraryEditProposal]:
        stmt = (
            select(ItineraryEditProposal)
            .where(ItineraryEditProposal.trip_id == trip_id)
            .order_by(ItineraryEditProposal.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_latest_pending(self, trip_id: uuid.UUID) -> ItineraryEditProposal | None:
        stmt = (
            select(ItineraryEditProposal)
            .where(
                ItineraryEditProposal.trip_id == trip_id,
                ItineraryEditProposal.status == ProposalStatus.PENDING,
            )
            .order_by(ItineraryEditProposal.created_at.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def supersede_pending(self, trip_id: uuid.UUID) -> None:
        await self.session.execute(
            update(ItineraryEditProposal)
            .where(
                ItineraryEditProposal.trip_id == trip_id,
                ItineraryEditProposal.status == ProposalStatus.PENDING,
            )
            .values(status=ProposalStatus.SUPERSEDED, decided_at=utcnow())
        )

    async def mark_stale_pending_expired(
        self, trip_id: uuid.UUID, current_version_number: int
    ) -> None:
        await self.session.execute(
            update(ItineraryEditProposal)
            .where(
                ItineraryEditProposal.trip_id == trip_id,
                ItineraryEditProposal.status == ProposalStatus.PENDING,
                ItineraryEditProposal.base_version_number != current_version_number,
            )
            .values(status=ProposalStatus.EXPIRED, decided_at=utcnow())
        )
