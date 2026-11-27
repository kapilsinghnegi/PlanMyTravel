from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import httpx
import jwt
from jwt import InvalidTokenError as PyJWTError
from jwt import PyJWKSet

from planmytravel.core.config import Settings
from planmytravel.core.exceptions import InvalidTokenError

if TYPE_CHECKING:
    from planmytravel.models.trip import Trip
    from planmytravel.models.user import User

logger = logging.getLogger(__name__)

ALLOWED_JWT_ALGORITHMS = ("EdDSA", "RS256", "ES256")


@dataclass(frozen=True, slots=True)
class AuthenticatedTokenClaims:
    """Verified claims extracted from a Neon Managed Better Auth JWT."""

    auth_subject: str
    email: str | None = None
    email_verified: bool = False
    name: str | None = None
    avatar_url: str | None = None
    role: str | None = None


@dataclass(frozen=True, slots=True)
class RequestIdentity:
    """Authoritative request identity resolved once at the API boundary."""

    user: User | None = None
    guest_session_id: uuid.UUID | None = None

    @property
    def is_authenticated(self) -> bool:
        return self.user is not None

    @property
    def mode(self) -> Literal["user", "guest"]:
        return "user" if self.user is not None else "guest"

    @property
    def user_id(self) -> uuid.UUID | None:
        return self.user.id if self.user is not None else None

    @classmethod
    def for_guest(cls, guest_session_id: uuid.UUID) -> RequestIdentity:
        return cls(user=None, guest_session_id=guest_session_id)

    @classmethod
    def for_user(cls, user: User) -> RequestIdentity:
        return cls(user=user, guest_session_id=None)

    @classmethod
    def from_trip(cls, trip: Trip) -> RequestIdentity:
        if trip.owner_user_id is not None:
            loaded_owner = trip.__dict__.get("owner")
            if loaded_owner is not None:
                return cls(user=loaded_owner, guest_session_id=None)
            # Internal identity carrying verified owner_user_id for service calls.
            from planmytravel.models.user import User as UserModel

            stub = UserModel(id=trip.owner_user_id, auth_subject=str(trip.owner_user_id))
            return cls(user=stub, guest_session_id=None)
        if trip.guest_session_id is not None:
            return cls(user=None, guest_session_id=trip.guest_session_id)
        raise ValueError("Trip has neither owner_user_id nor guest_session_id")


def coerce_identity(identity_or_guest_id: RequestIdentity | uuid.UUID) -> RequestIdentity:
    if isinstance(identity_or_guest_id, uuid.UUID):
        return RequestIdentity.for_guest(identity_or_guest_id)
    return identity_or_guest_id


class JWKSCache:
    """Thread/async-safe JWKS cache supporting TTL expiry and key-rotation refresh."""

    def __init__(
        self,
        jwks_url: str,
        *,
        ttl_seconds: int = 3600,
        http_timeout: float = 10.0,
    ) -> None:
        self.jwks_url = jwks_url.strip()
        self.ttl_seconds = ttl_seconds
        self.http_timeout = http_timeout
        self._lock = asyncio.Lock()
        self._jwk_set: PyJWKSet | None = None
        self._fetched_at: float = 0.0

    def invalidate(self) -> None:
        self._jwk_set = None
        self._fetched_at = 0.0

    async def get_signing_key(self, kid: str | None) -> Any:
        jwk_set = await self._ensure_keys(force_refresh=False)
        key = self._find_key(jwk_set, kid)
        if key is not None:
            return key

        # Key ID not in cache (possible rotation): refresh JWKS once safely.
        jwk_set = await self._ensure_keys(force_refresh=True)
        key = self._find_key(jwk_set, kid)
        if key is None:
            raise InvalidTokenError("Unable to verify authentication token signing key")
        return key

    def _find_key(self, jwk_set: PyJWKSet, kid: str | None) -> Any | None:
        keys = getattr(jwk_set, "keys", []) or []
        if kid:
            for item in keys:
                if item.key_id == kid:
                    return item.key
            return None
        if len(keys) == 1:
            return keys[0].key
        return None

    async def _ensure_keys(self, *, force_refresh: bool) -> PyJWKSet:
        now = time.monotonic()
        if (
            not force_refresh
            and self._jwk_set is not None
            and (now - self._fetched_at) < self.ttl_seconds
        ):
            return self._jwk_set

        async with self._lock:
            now = time.monotonic()
            if (
                not force_refresh
                and self._jwk_set is not None
                and (now - self._fetched_at) < self.ttl_seconds
            ):
                return self._jwk_set

            if not self.jwks_url:
                raise InvalidTokenError("Authentication verification is not configured")

            try:
                async with httpx.AsyncClient(timeout=self.http_timeout) as client:
                    response = await client.get(self.jwks_url)
                    response.raise_for_status()
                    payload = response.json()
            except Exception as exc:
                logger.warning("Failed to fetch JWKS metadata: %s", type(exc).__name__)
                if self._jwk_set is not None and not force_refresh:
                    return self._jwk_set
                raise InvalidTokenError("Authentication verification service unavailable") from exc

            keys_data = payload.get("keys") if isinstance(payload, dict) else None
            if not isinstance(keys_data, list) or not keys_data:
                raise InvalidTokenError("Authentication signing keys unavailable")

            self._jwk_set = PyJWKSet.from_dict(payload)
            self._fetched_at = time.monotonic()
            return self._jwk_set


class NeonJWTVerifier:
    """Verifies Neon Managed Better Auth JWTs against the configured JWKS endpoint."""

    def __init__(self, settings: Settings, *, jwks_cache: JWKSCache | None = None) -> None:
        self.settings = settings
        self.jwks_cache = jwks_cache or JWKSCache(
            settings.jwks_url,
            ttl_seconds=settings.jwks_cache_ttl_seconds,
        )

    async def verify_token(self, token: str) -> AuthenticatedTokenClaims:
        raw = token.strip()
        if not raw or len(raw.split(".")) != 3:
            raise InvalidTokenError("Invalid authentication token format")

        try:
            header = jwt.get_unverified_header(raw)
        except PyJWTError as exc:
            raise InvalidTokenError("Invalid authentication token header") from exc

        alg = header.get("alg")
        if alg not in ALLOWED_JWT_ALGORITHMS:
            raise InvalidTokenError("Unsupported authentication token algorithm")

        kid = header.get("kid")
        signing_key = await self.jwks_cache.get_signing_key(
            str(kid) if isinstance(kid, str) and kid else None
        )

        issuers = self.settings.resolved_jwt_issuers
        audience = self.settings.resolved_jwt_audience
        if self.settings.is_production:
            if not self.settings.jwt_issuer.strip() or not self.settings.jwt_audience.strip():
                raise InvalidTokenError(
                    "Authentication issuer and audience verification are not configured"
                )
        if not issuers or not audience:
            raise InvalidTokenError(
                "Authentication issuer and audience verification are not configured"
            )
        decode_kwargs: dict[str, Any] = {
            "algorithms": [alg],
            "issuer": issuers[0] if len(issuers) == 1 else issuers,
            "audience": audience,
            "options": {
                "require": ["exp", "sub"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_nbf": True,
                "verify_iat": True,
                "verify_iss": True,
                "verify_aud": True,
            },
        }

        try:
            claims = jwt.decode(raw, signing_key, **decode_kwargs)
        except PyJWTError as exc:
            raise InvalidTokenError("Authentication token is invalid or expired") from exc

        if not isinstance(claims, dict):
            raise InvalidTokenError("Invalid authentication token payload")

        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub.strip():
            raise InvalidTokenError("Authentication token missing subject")

        role = claims.get("role")
        is_anon = bool(claims.get("is_anonymous"))
        if is_anon or (isinstance(role, str) and role.strip().lower() == "anonymous"):
            raise InvalidTokenError("Authenticated account token is required")

        email_raw = claims.get("email")
        email = email_raw.strip() if isinstance(email_raw, str) and email_raw.strip() else None
        email_verified = bool(claims.get("email_verified", False))
        name_raw = claims.get("name")
        name = name_raw.strip() if isinstance(name_raw, str) and name_raw.strip() else None
        avatar_raw = claims.get("image") or claims.get("picture")
        avatar_url = (
            avatar_raw.strip() if isinstance(avatar_raw, str) and avatar_raw.strip() else None
        )

        return AuthenticatedTokenClaims(
            auth_subject=sub.strip(),
            email=email if email_verified else None,
            email_verified=email_verified,
            name=name,
            avatar_url=avatar_url,
            role=str(role).strip() if isinstance(role, str) else None,
        )
