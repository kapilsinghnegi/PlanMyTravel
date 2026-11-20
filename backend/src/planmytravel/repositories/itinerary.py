from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from planmytravel.models.itinerary import (
    ActivityType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryStatus,
)


class ItineraryRepository:
    """Database persistence for itineraries, days, and scheduled activities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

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
    ) -> Itinerary | None:
        """Fetch an itinerary by ID with days and activities preloaded."""
        stmt = (
            select(Itinerary)
            .options(selectinload(Itinerary.days).selectinload(ItineraryDay.activities))
            .where(Itinerary.id == itinerary_id)
        )
        if trip_id is not None:
            stmt = stmt.where(Itinerary.trip_id == trip_id)

        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_active_for_trip(self, trip_id: uuid.UUID) -> Itinerary | None:
        """Fetch the current active itinerary for a trip."""
        stmt = (
            select(Itinerary)
            .options(selectinload(Itinerary.days).selectinload(ItineraryDay.activities))
            .where(Itinerary.trip_id == trip_id, Itinerary.is_active.is_(True))
            .order_by(Itinerary.version_number.desc())
            .limit(1)
        )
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

    async def set_active_version(
        self,
        trip_id: uuid.UUID,
        itinerary_id: uuid.UUID,
    ) -> Itinerary | None:
        """Transactionally set one itinerary as active and deactivate all other versions."""
        # Deactivate all versions for this trip
        await self.session.execute(
            update(Itinerary).where(Itinerary.trip_id == trip_id).values(is_active=False)
        )
        # Activate target version
        await self.session.execute(
            update(Itinerary)
            .where(Itinerary.id == itinerary_id, Itinerary.trip_id == trip_id)
            .values(is_active=True)
        )
        await self.session.flush()
        return await self.get_by_id(itinerary_id, trip_id=trip_id)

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
        generation_metadata: dict[str, Any] | None = None,
        days_data: list[dict[str, Any]] | None = None,
    ) -> Itinerary:
        """Create a new itinerary with versioning and optional days/activities."""
        version_number = await self.get_next_version_number(trip_id)

        if is_active:
            # Deactivate older versions
            await self.session.execute(
                update(Itinerary).where(Itinerary.trip_id == trip_id).values(is_active=False)
            )

        itinerary = Itinerary(
            trip_id=trip_id,
            version_number=version_number,
            is_active=is_active,
            status=status,
            title=title,
            description=description,
            total_cost=total_cost,
            currency=currency,
            generation_metadata=generation_metadata or {},
        )
        self.session.add(itinerary)
        await self.session.flush()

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
                        metadata_=act_dict.get("metadata", {}),
                    )
                    self.session.add(activity)

            await self.session.flush()

        # Re-fetch with all relationships loaded
        loaded = await self.get_by_id(itinerary.id, trip_id=trip_id)
        assert loaded is not None
        return loaded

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
                .where(Itinerary.trip_id == itinerary.trip_id)
                .values(is_active=False)
            )
            itinerary.is_active = True
        elif is_active is False:
            itinerary.is_active = False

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
