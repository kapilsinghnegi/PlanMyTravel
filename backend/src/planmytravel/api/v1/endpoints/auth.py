from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Body, Header, Request, Response
from sqlalchemy import select

from planmytravel.api.deps import (
    AuthServiceDep,
    CurrentUser,
    RateLimiterDep,
    SessionDep,
    SettingsDep,
    VerifiedGuest,
)
from planmytravel.core.auth import RequestIdentity
from planmytravel.core.exceptions import (
    ForbiddenError,
    GuestSessionExpiredError,
    GuestSessionRequiredError,
    NotFoundError,
)
from planmytravel.core.guest_auth import (
    clear_guest_cookies,
    issue_guest_session,
    legacy_migration_cutoff,
    revoke_guest_session,
    validate_csrf_for_cookie_request,
    validate_origin_header,
    verify_guest_cookie,
)
from planmytravel.models.security import GuestSession
from planmytravel.models.trip import Trip
from planmytravel.schemas.auth import (
    ClaimGuestTripsResponse,
    GuestSessionBody,
    GuestSessionStatusResponse,
    GuestTripsPreviewResponse,
    LegacyGuestMigrationRequest,
    UserProfileResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _as_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


@router.get("/me", response_model=UserProfileResponse)
async def get_authenticated_profile(
    user: CurrentUser,
    service: AuthServiceDep,
) -> UserProfileResponse:
    return service.profile_response(user)


@router.get("/guest-session", response_model=GuestSessionStatusResponse)
async def get_guest_session_status(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
) -> GuestSessionStatusResponse:
    cookie_value = request.cookies.get(settings.guest_cookie_name)
    if not cookie_value or not cookie_value.strip():
        return GuestSessionStatusResponse(active=False)
    try:
        verified = await verify_guest_cookie(cookie_value, session, settings)
    except Exception:
        return GuestSessionStatusResponse(active=False)
    return GuestSessionStatusResponse(
        active=True,
        guest_session_id=verified.guest_session_id,
        csrf_token=verified.csrf_token,
        expires_at=verified.expires_at,
    )


@router.post("/guest-session", response_model=GuestSessionStatusResponse)
async def create_or_refresh_guest_session(
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> GuestSessionStatusResponse:
    await limiter.check(
        request=request,
        response=response,
        scope="auth",
        limit=settings.rate_limit_auth_limit,
        window_seconds=settings.rate_limit_auth_window_seconds,
    )
    validate_origin_header(request, settings)
    cookie_value = request.cookies.get(settings.guest_cookie_name)
    if cookie_value and cookie_value.strip():
        try:
            verified = await verify_guest_cookie(cookie_value, session, settings)
            validate_csrf_for_cookie_request(request, settings, verified)
            response.headers["X-CSRF-Token"] = verified.csrf_token
            return GuestSessionStatusResponse(
                active=True,
                guest_session_id=verified.guest_session_id,
                csrf_token=verified.csrf_token,
                expires_at=verified.expires_at,
            )
        except (GuestSessionRequiredError, GuestSessionExpiredError):
            pass

    issued = await issue_guest_session(session, settings, response)
    await session.commit()
    return GuestSessionStatusResponse(
        active=True,
        guest_session_id=issued.guest_session_id,
        csrf_token=issued.csrf_token,
        expires_at=issued.expires_at,
    )


@router.delete("/guest-session", response_model=GuestSessionStatusResponse)
async def clear_guest_session(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    verified_guest: VerifiedGuest,
) -> GuestSessionStatusResponse:
    await revoke_guest_session(session, verified_guest.guest_session_id)
    await session.commit()
    clear_guest_cookies(response, settings)
    return GuestSessionStatusResponse(active=False)


@router.post("/guest-session/migrate", response_model=GuestSessionStatusResponse)
async def migrate_legacy_guest_session(
    request: Request,
    response: Response,
    payload: LegacyGuestMigrationRequest,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> GuestSessionStatusResponse:
    """Time-bounded, one-time upgrade of pre-cookie legacy guest trips into a signed cookie."""
    await limiter.check(
        request=request,
        response=response,
        scope="auth",
        limit=settings.rate_limit_auth_limit,
        window_seconds=settings.rate_limit_auth_window_seconds,
    )
    validate_origin_header(request, settings)
    cutoff = legacy_migration_cutoff(settings)
    if cutoff is None:
        raise ForbiddenError("Legacy guest session migration is not enabled.")

    legacy_id = payload.legacy_guest_session_id
    existing_session = await session.get(GuestSession, legacy_id)
    if existing_session is not None:
        raise ForbiddenError("Legacy guest session has already been migrated.")

    trips_result = await session.execute(
        select(Trip).where(
            Trip.guest_session_id == legacy_id,
            Trip.owner_user_id.is_(None),
        )
    )
    legacy_trips = list(trips_result.scalars().all())
    if not legacy_trips:
        raise NotFoundError("No eligible unclaimed legacy guest trips found.")
    if any(_as_aware(t.created_at) > cutoff for t in legacy_trips):
        raise ForbiddenError("Guest session is not eligible for legacy migration.")

    issued = await issue_guest_session(
        session,
        settings,
        response,
        guest_session_id=legacy_id,
    )
    await session.commit()
    return GuestSessionStatusResponse(
        active=True,
        guest_session_id=issued.guest_session_id,
        csrf_token=issued.csrf_token,
        expires_at=issued.expires_at,
    )


@router.post("/guest-trips/preview", response_model=GuestTripsPreviewResponse)
async def preview_guest_trips(
    request: Request,
    response: Response,
    user: CurrentUser,
    service: AuthServiceDep,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    payload: GuestSessionBody | None = Body(default=None),
    x_guest_session_id: str | None = Header(default=None, alias="X-Guest-Session-Id"),
) -> GuestTripsPreviewResponse:
    del payload
    await limiter.check(
        request=request,
        response=response,
        scope="auth",
        limit=settings.rate_limit_auth_limit,
        window_seconds=settings.rate_limit_auth_window_seconds,
        identity=RequestIdentity.for_user(user),
    )
    validate_origin_header(request, settings)
    if x_guest_session_id is not None:
        raise GuestSessionRequiredError("A verified guest session cookie is required.")
    cookie_value = request.cookies.get(settings.guest_cookie_name)
    verified = await verify_guest_cookie(cookie_value, session, settings, allow_claimed=True)
    return await service.preview_guest_trips(
        user=user,
        guest_session_id=verified.guest_session_id,
    )


@router.post("/claim-guest-trips", response_model=ClaimGuestTripsResponse)
async def claim_guest_trips(
    request: Request,
    response: Response,
    user: CurrentUser,
    service: AuthServiceDep,
    session: SessionDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    payload: GuestSessionBody | None = Body(default=None),
    x_guest_session_id: str | None = Header(default=None, alias="X-Guest-Session-Id"),
) -> ClaimGuestTripsResponse:
    del payload
    await limiter.check(
        request=request,
        response=response,
        scope="auth",
        limit=settings.rate_limit_auth_limit,
        window_seconds=settings.rate_limit_auth_window_seconds,
        identity=RequestIdentity.for_user(user),
    )
    validate_origin_header(request, settings)
    if x_guest_session_id is not None:
        raise GuestSessionRequiredError("A verified guest session cookie is required.")
    cookie_value = request.cookies.get(settings.guest_cookie_name)
    verified = await verify_guest_cookie(cookie_value, session, settings, allow_claimed=True)
    result = await service.claim_guest_trips(
        user=user,
        guest_session_id=verified.guest_session_id,
    )
    await revoke_guest_session(
        session,
        verified.guest_session_id,
        claimed_by_user_id=user.id,
    )
    await session.commit()
    clear_guest_cookies(response, settings)
    return result
