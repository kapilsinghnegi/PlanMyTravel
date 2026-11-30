"""Secure revocable trip sharing service and public read-only view builder."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import re
import secrets
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    InvalidStateTransitionError,
    NotFoundError,
    TripNotFoundError,
)
from planmytravel.db.base import utcnow
from planmytravel.models.sharing import TripShareLink
from planmytravel.models.trip import Trip
from planmytravel.models.user import User
from planmytravel.repositories.bookings import TripBookingRepository
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.research import ResearchResultRepository
from planmytravel.repositories.sharing import TripShareRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.sharing import (
    CreateShareLinkRequest,
    CreateShareLinkResponse,
    SharedTripResponse,
    ShareLinkListResponse,
    ShareLinkResponse,
    ShareLinkStatus,
)
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.trip_snapshot import assemble_trip_snapshot

_SHARE_UNAVAILABLE_MESSAGE = "This shared trip link is invalid, expired, or has been revoked."
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_SQLITE_CREATE_LOCK = asyncio.Lock()


def _as_aware(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


def hash_share_token(raw_token: str) -> str:
    """Compute a fixed-length SHA-256 hex digest for a share token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def resolve_link_status(
    link: TripShareLink,
    *,
    now: dt.datetime | None = None,
) -> ShareLinkStatus:
    current = now or utcnow()
    if link.revoked_at is not None:
        return "revoked"
    if link.expires_at is not None and _as_aware(link.expires_at) <= current:
        return "expired"
    return "active"


def _to_share_response(link: TripShareLink) -> ShareLinkResponse:
    return ShareLinkResponse(
        id=link.id,
        trip_id=link.trip_id,
        label=link.label,
        status=resolve_link_status(link),
        created_at=link.created_at,
        expires_at=link.expires_at,
        revoked_at=link.revoked_at,
        last_accessed_at=link.last_accessed_at,
        access_count=link.access_count,
    )


def _build_share_url(frontend_url: str, raw_token: str) -> str:
    base = (frontend_url or "http://localhost:3000").strip().rstrip("/")
    return f"{base}/shared/{raw_token}"


class TripSharingService:
    """Manages authenticated owner share links and public read-only retrieval."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.trips = TripRepository(session)
        self.shares = TripShareRepository(session)
        self.itineraries = ItineraryRepository(session)
        self.research = ResearchResultRepository(session)
        self.bookings = TripBookingRepository(session)

    async def _require_owned_user_trip(
        self,
        trip_id: uuid.UUID,
        user: User,
        *,
        for_update: bool = False,
    ) -> Trip:
        trip = await self.trips.get_for_user(trip_id, user.id, for_update=for_update)
        if trip is None or trip.owner_user_id != user.id:
            raise TripNotFoundError(f"Trip {trip_id} not found")
        return trip

    async def create_share_link(
        self,
        trip_id: uuid.UUID,
        user: User,
        payload: CreateShareLinkRequest | None = None,
    ) -> CreateShareLinkResponse:
        if self.shares._supports_row_locks():
            return await self._create_share_link_locked(trip_id, user, payload)
        async with _SQLITE_CREATE_LOCK:
            return await self._create_share_link_locked(trip_id, user, payload)

    async def _create_share_link_locked(
        self,
        trip_id: uuid.UUID,
        user: User,
        payload: CreateShareLinkRequest | None = None,
    ) -> CreateShareLinkResponse:
        await self._require_owned_user_trip(trip_id, user, for_update=True)
        now = utcnow()
        active_count = await self.shares.count_active_for_trip(trip_id, now=now)
        if active_count >= self.settings.share_links_max_per_trip:
            raise InvalidStateTransitionError(
                f"Maximum of {self.settings.share_links_max_per_trip} active sharing links reached "
                "for this trip. Revoke an unused link before creating another."
            )

        req = payload or CreateShareLinkRequest()
        expires_at = (
            now + dt.timedelta(hours=req.expires_in_hours)
            if req.expires_in_hours is not None
            else None
        )
        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_share_token(raw_token)
        link = await self.shares.create(
            trip_id=trip_id,
            created_by_user_id=user.id,
            token_hash=token_hash,
            label=req.label,
            expires_at=expires_at,
        )
        await self.session.commit()
        await self.session.refresh(link)

        base = _to_share_response(link)
        return CreateShareLinkResponse(
            **base.model_dump(),
            share_token=raw_token,
            share_url=_build_share_url(self.settings.frontend_url, raw_token),
        )

    async def list_share_links(
        self,
        trip_id: uuid.UUID,
        user: User,
    ) -> ShareLinkListResponse:
        await self._require_owned_user_trip(trip_id, user)
        links = await self.shares.list_for_trip(trip_id)
        return ShareLinkListResponse(links=[_to_share_response(item) for item in links])

    async def revoke_share_link(
        self,
        trip_id: uuid.UUID,
        share_id: uuid.UUID,
        user: User,
    ) -> ShareLinkResponse:
        await self._require_owned_user_trip(trip_id, user)
        link = await self.shares.revoke(share_id, trip_id)
        if link is None:
            raise NotFoundError("Sharing link not found", code="share_link_not_found")
        await self.session.commit()
        await self.session.refresh(link)
        return _to_share_response(link)

    async def get_shared_trip(self, raw_token: str) -> SharedTripResponse:
        token = (raw_token or "").strip()
        if not _TOKEN_PATTERN.match(token):
            raise NotFoundError(_SHARE_UNAVAILABLE_MESSAGE, code="share_link_unavailable")

        candidate_hash = hash_share_token(token)
        link = await self.shares.get_by_token_hash(candidate_hash)
        if link is None or not hmac.compare_digest(link.token_hash, candidate_hash):
            raise NotFoundError(_SHARE_UNAVAILABLE_MESSAGE, code="share_link_unavailable")

        now = utcnow()
        if resolve_link_status(link, now=now) != "active":
            raise NotFoundError(_SHARE_UNAVAILABLE_MESSAGE, code="share_link_unavailable")

        trip = await self.session.get(Trip, link.trip_id)
        if trip is None or trip.owner_user_id is None:
            raise NotFoundError(_SHARE_UNAVAILABLE_MESSAGE, code="share_link_unavailable")

        await self.shares.record_access(link.id)
        await self.session.commit()

        try:
            req = TripRequirements.model_validate(trip.requirements or {})
        except Exception:
            req = TripRequirements()
        target_curr = req.budget.currency if req.budget else None
        booking_items = await self.bookings.list_for_trip(trip.id)
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=target_curr,
            payloads=(trip.requirements,),
            destination=req.destination,
            extra_currencies=[b.currency for b in booking_items if b.currency],
        )

        return await assemble_trip_snapshot(
            trip=trip,
            itinerary_repo=self.itineraries,
            research_repo=self.research,
            booking_repo=self.bookings,
            itinerary_id=None,
            prefer_finalized=True,
            shared_at=link.created_at,
            expires_at=link.expires_at,
            fx_rates=fx_rates,
        )
