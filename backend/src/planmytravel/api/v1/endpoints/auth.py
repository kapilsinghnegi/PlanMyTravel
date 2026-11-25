from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Header

from planmytravel.api.deps import (
    AuthServiceDep,
    CurrentUser,
    parse_optional_guest_session_id,
)
from planmytravel.core.exceptions import GuestSessionRequiredError
from planmytravel.schemas.auth import (
    ClaimGuestTripsResponse,
    GuestSessionBody,
    GuestTripsPreviewResponse,
    UserProfileResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _resolve_guest_session_id(
    payload: GuestSessionBody | None,
    x_guest_session_id: str | None,
) -> uuid.UUID:
    if payload is not None and payload.guest_session_id is not None:
        return payload.guest_session_id
    parsed = parse_optional_guest_session_id(x_guest_session_id)
    if parsed is None:
        raise GuestSessionRequiredError("No guest session ID was provided to claim.")
    return parsed


@router.get("/me", response_model=UserProfileResponse)
async def get_authenticated_profile(
    user: CurrentUser,
    service: AuthServiceDep,
) -> UserProfileResponse:
    return service.profile_response(user)


@router.post("/guest-trips/preview", response_model=GuestTripsPreviewResponse)
async def preview_guest_trips(
    user: CurrentUser,
    service: AuthServiceDep,
    payload: GuestSessionBody | None = Body(default=None),
    x_guest_session_id: Annotated[str | None, Header(alias="X-Guest-Session-Id")] = None,
) -> GuestTripsPreviewResponse:
    guest_session_id = _resolve_guest_session_id(payload, x_guest_session_id)
    return await service.preview_guest_trips(user=user, guest_session_id=guest_session_id)


@router.post("/claim-guest-trips", response_model=ClaimGuestTripsResponse)
async def claim_guest_trips(
    user: CurrentUser,
    service: AuthServiceDep,
    payload: GuestSessionBody | None = Body(default=None),
    x_guest_session_id: Annotated[str | None, Header(alias="X-Guest-Session-Id")] = None,
) -> ClaimGuestTripsResponse:
    guest_session_id = _resolve_guest_session_id(payload, x_guest_session_id)
    return await service.claim_guest_trips(user=user, guest_session_id=guest_session_id)
