from __future__ import annotations

from datetime import UTC, datetime, timedelta

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import GuestSessionExpiredError
from planmytravel.models.trip import Trip


def _as_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def guest_session_expires_at(trip: Trip, settings: Settings) -> datetime:
    return _as_aware(trip.created_at) + timedelta(days=settings.guest_session_expire_days)


def ensure_guest_session_active(trip: Trip, settings: Settings) -> None:
    if datetime.now(UTC) > guest_session_expires_at(trip, settings):
        raise GuestSessionExpiredError("This guest session has expired")
