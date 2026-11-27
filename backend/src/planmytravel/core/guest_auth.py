"""Server-issued guest session credentials, signed cookies, and CSRF validation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlparse

from fastapi import Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    ConfigurationError,
    CSRFValidationError,
    GuestSessionExpiredError,
    GuestSessionRequiredError,
)
from planmytravel.models.security import GuestSession

STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True, slots=True)
class VerifiedGuestSession:
    """Verified server-issued guest session parsed from HttpOnly cookie + DB check."""

    guest_session_id: uuid.UUID
    csrf_token: str
    expires_at: datetime


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes:
    padding = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(f"{raw}{padding}".encode("ascii"))


def _hash_secret(raw_secret: str) -> str:
    return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()


def _as_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _signing_key(settings: Settings) -> bytes:
    configured = settings.secret_key.get_secret_value().strip()
    if configured:
        return hashlib.sha256(f"pmt-guest-v1:{configured}".encode()).digest()
    if settings.is_production:
        raise ConfigurationError("SECRET_KEY is required in production")
    seed = settings.database_url or settings.frontend_url or "planmytravel-dev"
    return hashlib.sha256(f"pmt-dev-guest-v1:{seed}".encode()).digest()


def _sign_payload(payload: dict[str, object], key: bytes) -> str:
    body = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = _b64url_encode(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())
    return f"v1.{body}.{sig}"


def _verify_signed_payload(token: str, key: bytes) -> dict[str, object]:
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != "v1":
        raise GuestSessionRequiredError("Guest session credential is invalid")
    body, provided_sig = parts[1], parts[2]
    expected_sig = _b64url_encode(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise GuestSessionRequiredError("Guest session credential is invalid")
    try:
        decoded = json.loads(_b64url_decode(body).decode("utf-8"))
    except Exception as exc:
        raise GuestSessionRequiredError("Guest session credential is invalid") from exc
    if not isinstance(decoded, dict):
        raise GuestSessionRequiredError("Guest session credential is invalid")
    return decoded


def _cookie_samesite(settings: Settings) -> Literal["lax", "strict", "none"]:
    raw = settings.guest_cookie_samesite.strip().lower()
    if raw in {"lax", "strict", "none"}:
        return raw  # type: ignore[return-value]
    return "lax"


def set_guest_cookies(
    response: Response,
    settings: Settings,
    *,
    cookie_value: str,
    csrf_token: str,
    max_age_seconds: int,
) -> None:
    secure = settings.resolved_guest_cookie_secure
    samesite = _cookie_samesite(settings)
    if samesite == "none" and not secure:
        samesite = "lax"
    domain = settings.guest_cookie_domain.strip() or None

    response.set_cookie(
        key=settings.guest_cookie_name,
        value=cookie_value,
        max_age=max_age_seconds,
        httponly=True,
        secure=secure,
        samesite=samesite,
        path="/",
        domain=domain,
    )
    response.set_cookie(
        key=settings.guest_csrf_cookie_name,
        value=csrf_token,
        max_age=max_age_seconds,
        httponly=False,
        secure=secure,
        samesite=samesite,
        path="/",
        domain=domain,
    )
    response.headers["X-CSRF-Token"] = csrf_token


def clear_guest_cookies(response: Response, settings: Settings) -> None:
    domain = settings.guest_cookie_domain.strip() or None
    secure = settings.resolved_guest_cookie_secure
    samesite = _cookie_samesite(settings)
    if samesite == "none" and not secure:
        samesite = "lax"
    response.delete_cookie(
        key=settings.guest_cookie_name,
        path="/",
        domain=domain,
        secure=secure,
        samesite=samesite,
        httponly=True,
    )
    response.delete_cookie(
        key=settings.guest_csrf_cookie_name,
        path="/",
        domain=domain,
        secure=secure,
        samesite=samesite,
        httponly=False,
    )


async def issue_guest_session(
    session: AsyncSession,
    settings: Settings,
    response: Response,
    *,
    guest_session_id: uuid.UUID | None = None,
) -> VerifiedGuestSession:
    """Create and persist a high-entropy server guest session and attach cookies."""
    now = datetime.now(UTC)
    max_age = settings.guest_session_expire_days * 86_400
    expires_at = now + timedelta(days=settings.guest_session_expire_days)
    sid = guest_session_id or uuid.uuid4()
    raw_secret = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)

    record = await session.get(GuestSession, sid)
    if record is None:
        record = GuestSession(
            id=sid,
            secret_hash=_hash_secret(raw_secret),
            expires_at=expires_at,
            revoked_at=None,
            claimed_by_user_id=None,
        )
        session.add(record)
    else:
        record.secret_hash = _hash_secret(raw_secret)
        record.expires_at = expires_at
        record.revoked_at = None
        record.claimed_by_user_id = None
    await session.flush()

    cookie_value = _sign_payload(
        {
            "sid": str(sid),
            "secret": raw_secret,
            "csrf": csrf_token,
            "iat": int(now.timestamp()),
            "exp": int(expires_at.timestamp()),
        },
        _signing_key(settings),
    )
    set_guest_cookies(
        response,
        settings,
        cookie_value=cookie_value,
        csrf_token=csrf_token,
        max_age_seconds=max_age,
    )
    return VerifiedGuestSession(
        guest_session_id=sid,
        csrf_token=csrf_token,
        expires_at=expires_at,
    )


async def verify_guest_cookie(
    cookie_value: str | None,
    session: AsyncSession,
    settings: Settings,
    *,
    allow_claimed: bool = False,
) -> VerifiedGuestSession:
    """Verify the signed HttpOnly guest cookie and confirm active server session state."""
    if not cookie_value or not cookie_value.strip():
        raise GuestSessionRequiredError("Authentication or a guest session is required")

    payload = _verify_signed_payload(cookie_value, _signing_key(settings))
    raw_sid = payload.get("sid")
    raw_secret = payload.get("secret")
    raw_csrf = payload.get("csrf")
    raw_exp = payload.get("exp")

    if (
        not isinstance(raw_sid, str)
        or not isinstance(raw_secret, str)
        or not isinstance(raw_csrf, str)
        or not isinstance(raw_exp, int | float)
    ):
        raise GuestSessionRequiredError("Guest session credential is invalid")

    try:
        sid = uuid.UUID(raw_sid)
    except ValueError as exc:
        raise GuestSessionRequiredError("Guest session credential is invalid") from exc

    now = datetime.now(UTC)
    if now.timestamp() > float(raw_exp):
        raise GuestSessionExpiredError("This guest session has expired")

    record = await session.get(GuestSession, sid)
    if record is None:
        raise GuestSessionRequiredError("Guest session is invalid or has expired")
    if record.claimed_by_user_id is not None and not allow_claimed:
        raise GuestSessionRequiredError("Guest session is no longer active")
    if record.revoked_at is not None and record.claimed_by_user_id is None:
        raise GuestSessionRequiredError("Guest session is no longer active")
    if now > _as_aware(record.expires_at):
        raise GuestSessionExpiredError("This guest session has expired")
    if not hmac.compare_digest(_hash_secret(raw_secret), record.secret_hash):
        raise GuestSessionRequiredError("Guest session credential is invalid")

    return VerifiedGuestSession(
        guest_session_id=sid,
        csrf_token=raw_csrf,
        expires_at=_as_aware(record.expires_at),
    )


async def revoke_guest_session(
    session: AsyncSession,
    guest_session_id: uuid.UUID,
    *,
    claimed_by_user_id: uuid.UUID | None = None,
) -> None:
    record = await session.get(GuestSession, guest_session_id)
    if record is None:
        return
    record.revoked_at = datetime.now(UTC)
    if claimed_by_user_id is not None:
        record.claimed_by_user_id = claimed_by_user_id
    await session.flush()


def _extract_origin(raw_url: str) -> str | None:
    try:
        parsed = urlparse(raw_url.strip())
    except Exception:
        return None
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    return None


def validate_origin_header(request: Request, settings: Settings) -> None:
    """Reject cross-site requests whose Origin or Referer is outside allowed origins."""
    allowed = {o.rstrip("/").lower() for o in settings.cors_origin_list if o != "*"}
    request_origin = f"{request.url.scheme.lower()}://{request.url.netloc.lower()}"
    if request.url.netloc:
        allowed.add(request_origin)

    origin = request.headers.get("origin")
    if origin:
        normalized = _extract_origin(origin)
        if not normalized or normalized not in allowed:
            raise CSRFValidationError("Cross-origin request blocked by CSRF protection")
        return

    referer = request.headers.get("referer")
    if referer:
        normalized_ref = _extract_origin(referer)
        if not normalized_ref or normalized_ref not in allowed:
            raise CSRFValidationError("Cross-origin request blocked by CSRF protection")


def validate_csrf_for_cookie_request(
    request: Request,
    settings: Settings,
    verified_guest: VerifiedGuestSession,
) -> None:
    """Enforce Origin/Referer + synchronizer CSRF token on cookie-authenticated writes."""
    if request.method.upper() not in STATE_CHANGING_METHODS:
        return
    validate_origin_header(request, settings)
    provided = (request.headers.get("x-csrf-token") or "").strip()
    if not provided or not hmac.compare_digest(provided, verified_guest.csrf_token):
        raise CSRFValidationError("Missing or invalid CSRF token")


def legacy_migration_cutoff(settings: Settings) -> datetime | None:
    """Return cutoff timestamp if time-bounded legacy guest migration is active."""
    if not settings.legacy_guest_migration_enabled:
        return None
    raw_until = settings.legacy_guest_migration_until.strip()
    if not raw_until:
        return None
    try:
        parsed = datetime.fromisoformat(raw_until.replace("Z", "+00:00"))
    except ValueError:
        return None
    cutoff = _as_aware(parsed)
    if datetime.now(UTC) > cutoff:
        return None
    return cutoff
