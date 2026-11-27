import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    auth_subject: str
    email: str | None = None
    name: str | None = None
    avatar_url: str | None = None
    created_at: datetime


class GuestSessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuestSessionStatusResponse(BaseModel):
    active: bool = False
    guest_session_id: uuid.UUID | None = None
    csrf_token: str | None = None
    expires_at: datetime | None = None


class LegacyGuestMigrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legacy_guest_session_id: uuid.UUID


class ClaimGuestTripsResponse(BaseModel):
    claimed_count: int = 0
    already_claimed_or_unavailable: int = 0
    remaining_guest_trips: int = 0
    claimed_trip_ids: list[uuid.UUID] = Field(default_factory=list)
    message: str


class GuestTripsPreviewResponse(BaseModel):
    claimable_count: int = 0
    already_claimed_count: int = 0
    trips: list = Field(default_factory=list)
