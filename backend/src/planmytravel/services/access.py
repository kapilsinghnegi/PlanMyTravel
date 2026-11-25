from __future__ import annotations

from datetime import UTC, datetime, timedelta

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import GuestSessionExpiredError
from planmytravel.models.trip import Trip


def _as_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def guest_session_expires_at(trip: Trip, settings: Settings) -> datetime | None:
    if trip.owner_user_id is not None:
        return None
    return _as_aware(trip.created_at) + timedelta(days=settings.guest_session_expire_days)


def ensure_guest_session_active(trip: Trip, settings: Settings) -> None:
    if trip.owner_user_id is not None:
        return
    expires_at = guest_session_expires_at(trip, settings)
    if expires_at is not None and datetime.now(UTC) > expires_at:
        raise GuestSessionExpiredError("This guest session has expired")
