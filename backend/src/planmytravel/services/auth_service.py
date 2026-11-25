from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import ForbiddenError
from planmytravel.models.trip import TripLifecycleStatus
from planmytravel.models.user import User
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.auth import (
    ClaimGuestTripsResponse,
    GuestTripsPreviewResponse,
    UserProfileResponse,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.trip import TripSummaryResponse
from planmytravel.services.access import guest_session_expires_at
from planmytravel.services.trip_service import _derive_trip_display_name


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.trips = TripRepository(session)

    def profile_response(self, user: User) -> UserProfileResponse:
        return UserProfileResponse.model_validate(user)

    async def preview_guest_trips(
        self,
        *,
        user: User,
        guest_session_id: uuid.UUID,
    ) -> GuestTripsPreviewResponse:
        prior_claimed = await self.trips.get_claimed_from_guest_session(guest_session_id)
        if any(t.owner_user_id is not None and t.owner_user_id != user.id for t in prior_claimed):
            raise ForbiddenError("These guest trips have already been claimed by another account.")

        already_claimed_count = sum(1 for t in prior_claimed if t.owner_user_id == user.id)
        raw_trips = await self.trips.list_for_guest(guest_session_id)
        now = datetime.now(UTC)
        eligible = [
            trip
            for trip in raw_trips
            if (exp := guest_session_expires_at(trip, self.settings)) is None or now <= exp
        ]

        trip_ids = [t.id for t in eligible]
        research_summaries = await self.trips.get_research_summaries(trip_ids)
        itinerary_summaries = await self.trips.get_itinerary_summaries(trip_ids)

        summaries: list[TripSummaryResponse] = []
        for trip in eligible:
            req = TripRequirements.model_validate(trip.requirements or {})
            has_research = trip.id in research_summaries
            dest_img = research_summaries.get(trip.id)
            has_itin, finalized_ver = itinerary_summaries.get(trip.id, (False, None))
            lifecycle = getattr(trip, "lifecycle_status", TripLifecycleStatus.ACTIVE)
            summaries.append(
                TripSummaryResponse(
                    id=trip.id,
                    owner_user_id=trip.owner_user_id,
                    guest_session_id=trip.guest_session_id,
                    ownership_mode="guest",
                    display_name=_derive_trip_display_name(req),
                    status=trip.status,
                    lifecycle_status=lifecycle,
                    departure_location=req.departure_location,
                    destination=req.destination,
                    travel_dates=req.travel_dates,
                    duration_days=req.duration_days,
                    travellers=req.travellers,
                    budget=req.budget,
                    destination_image_url=dest_img,
                    has_research=has_research,
                    has_itinerary=has_itin,
                    finalized_version_number=finalized_ver,
                    created_at=trip.created_at,
                    updated_at=trip.updated_at,
                )
            )

        return GuestTripsPreviewResponse(
            claimable_count=len(summaries),
            already_claimed_count=already_claimed_count,
            trips=summaries,
        )

    async def claim_guest_trips(
        self,
        *,
        user: User,
        guest_session_id: uuid.UUID,
    ) -> ClaimGuestTripsResponse:
        claimed_ids, unavailable, remaining = await self.trips.claim_guest_trips(
            guest_session_id=guest_session_id,
            owner_user_id=user.id,
        )
        await self.session.commit()

        count = len(claimed_ids)
        if count > 0:
            message = f"Claimed {count} trip{'s' if count != 1 else ''} into your account."
        elif unavailable > 0:
            message = "Your guest trips are already linked to your account."
        else:
            message = "No unclaimed guest trips were found for this browser session."

        return ClaimGuestTripsResponse(
            claimed_count=count,
            already_claimed_or_unavailable=unavailable,
            remaining_guest_trips=remaining,
            claimed_trip_ids=claimed_ids,
            message=message,
        )
