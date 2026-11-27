"""Shared rate-limiting abstraction with PostgreSQL, optional Redis, and test memory backends."""

from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from fastapi import Request, Response
from sqlalchemy import delete, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import ConfigurationError, RateLimitExceededError
from planmytravel.db.session import get_session_factory
from planmytravel.models.security import RateLimitCounter

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int


class RateLimitBackend(Protocol):
    async def consume(self, *, key: str, limit: int, window_seconds: int) -> RateLimitDecision: ...


class InMemoryRateLimitBackend:
    """Process-local fixed-window rate limiter for local unit tests and single-node dev."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._buckets: dict[str, tuple[float, int]] = {}

    async def consume(self, *, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        now = time.monotonic()
        async with self._lock:
            entry = self._buckets.get(key)
            if entry is None or now >= entry[0]:
                expires_at = now + window_seconds
                count = 1
                self._buckets[key] = (expires_at, count)
            else:
                expires_at, prev = entry
                count = prev + 1
                self._buckets[key] = (expires_at, count)

            if len(self._buckets) > 10_000:
                expired = [k for k, (exp, _) in self._buckets.items() if now >= exp]
                for k in expired:
                    self._buckets.pop(k, None)

        reset_after = max(1, math.ceil(expires_at - now))
        remaining = max(0, limit - count)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=remaining,
            reset_after_seconds=reset_after,
        )

    def reset(self) -> None:
        self._buckets.clear()


class PostgresRateLimitBackend:
    """Distributed fixed-window rate limiter backed by PostgreSQL (and compatible with SQLite)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._session_factory = session_factory
        self._op_count = 0
        self._sqlite_lock = asyncio.Lock()

    def _get_factory(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_session_factory()

    async def consume(self, *, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        factory = self._get_factory()
        now = datetime.now(UTC)
        new_expiry = now + timedelta(seconds=window_seconds)

        async def _execute_consume() -> tuple[int, datetime]:
            async with factory() as session:
                dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
                if dialect == "postgresql":
                    stmt = pg_insert(RateLimitCounter).values(
                        bucket_key=key,
                        window_start=now,
                        count=1,
                        expires_at=new_expiry,
                    )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=[RateLimitCounter.bucket_key],
                        set_={
                            "window_start": func.coalesce(
                                text(
                                    "CASE WHEN rate_limit_counters.expires_at "
                                    "<= EXCLUDED.window_start "
                                    "THEN EXCLUDED.window_start "
                                    "ELSE rate_limit_counters.window_start END"
                                ),
                                now,
                            ),
                            "count": text(
                                "CASE WHEN rate_limit_counters.expires_at <= EXCLUDED.window_start "
                                "THEN 1 ELSE rate_limit_counters.count + 1 END"
                            ),
                            "expires_at": text(
                                "CASE WHEN rate_limit_counters.expires_at <= EXCLUDED.window_start "
                                "THEN EXCLUDED.expires_at "
                                "ELSE rate_limit_counters.expires_at END"
                            ),
                        },
                    ).returning(RateLimitCounter.count, RateLimitCounter.expires_at)
                    row = (await session.execute(stmt)).one()
                    cnt = int(row[0])
                    exp = row[1]
                else:
                    sqlite_stmt = sqlite_insert(RateLimitCounter).values(
                        bucket_key=key,
                        window_start=now,
                        count=1,
                        expires_at=new_expiry,
                    )
                    sqlite_stmt = sqlite_stmt.on_conflict_do_update(
                        index_elements=[RateLimitCounter.bucket_key],
                        set_={
                            "window_start": text(
                                "CASE WHEN rate_limit_counters.expires_at <= excluded.window_start "
                                "THEN excluded.window_start "
                                "ELSE rate_limit_counters.window_start END"
                            ),
                            "count": text(
                                "CASE WHEN rate_limit_counters.expires_at <= excluded.window_start "
                                "THEN 1 ELSE rate_limit_counters.count + 1 END"
                            ),
                            "expires_at": text(
                                "CASE WHEN rate_limit_counters.expires_at <= excluded.window_start "
                                "THEN excluded.expires_at "
                                "ELSE rate_limit_counters.expires_at END"
                            ),
                        },
                    ).returning(RateLimitCounter.count, RateLimitCounter.expires_at)
                    row_obj = (await session.execute(sqlite_stmt)).one()
                    cnt = int(row_obj[0])
                    exp = row_obj[1]

                self._op_count += 1
                if self._op_count % 200 == 0:
                    await session.execute(
                        delete(RateLimitCounter).where(
                            RateLimitCounter.expires_at < now - timedelta(hours=1)
                        )
                    )
                await session.commit()
                return cnt, exp

        if factory.kw.get("bind") is not None and factory.kw["bind"].dialect.name == "sqlite":
            async with self._sqlite_lock:
                count, expires_at = await _execute_consume()
        else:
            count, expires_at = await _execute_consume()

        exp_aware = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=UTC)
        reset_after = max(1, math.ceil((exp_aware - now).total_seconds()))
        remaining = max(0, limit - count)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=remaining,
            reset_after_seconds=reset_after,
        )


class RedisRateLimitBackend:
    """Optional Redis fixed-window backend using atomic INCR + EXPIRE."""

    def __init__(self, redis_url: str) -> None:
        try:
            import redis.asyncio as aioredis  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ConfigurationError(
                "RATE_LIMIT_BACKEND=redis requires the 'redis' Python package."
            ) from exc
        self._client = aioredis.from_url(redis_url, decode_responses=True)

    async def consume(self, *, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        pipe = self._client.pipeline()
        pipe.incr(key)
        pipe.ttl(key)
        count, ttl = await pipe.execute()
        count = int(count)
        ttl = int(ttl)
        if ttl < 0:
            await self._client.expire(key, window_seconds)
            ttl = window_seconds
        reset_after = max(1, ttl)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(0, limit - count),
            reset_after_seconds=reset_after,
        )


def resolve_client_ip(request: Request, settings: Settings) -> str:
    """Extract client IP safely without trusting spoofable headers unless enabled."""
    if settings.trusted_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            first_hop = forwarded.split(",")[0].strip()
            if first_hop:
                return first_hop[:64]
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "unknown"


class RateLimiter:
    """Coordinates IP, identity, and trip-scoped rate limit checks."""

    def __init__(self, settings: Settings, backend: RateLimitBackend) -> None:
        self.settings = settings
        self.backend = backend

    async def check(
        self,
        *,
        request: Request,
        response: Response | None,
        scope: str,
        limit: int,
        window_seconds: int,
        identity: RequestIdentity | None = None,
        trip_id: uuid.UUID | None = None,
    ) -> RateLimitDecision:
        if not self.settings.rate_limit_enabled:
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_after_seconds=window_seconds,
            )

        client_ip = resolve_client_ip(request, self.settings)
        keys = [f"rl:{scope}:ip:{client_ip}"]
        if identity is not None:
            if identity.is_authenticated and identity.user_id is not None:
                keys.append(f"rl:{scope}:user:{identity.user_id}")
            elif identity.guest_session_id is not None:
                keys.append(f"rl:{scope}:guest:{identity.guest_session_id}")
        if trip_id is not None:
            keys.append(f"rl:{scope}:trip:{trip_id}")

        decisions: list[RateLimitDecision] = []
        for key in keys:
            decision = await self.backend.consume(
                key=key,
                limit=limit,
                window_seconds=window_seconds,
            )
            decisions.append(decision)
            if not decision.allowed:
                raise RateLimitExceededError(
                    "Too many requests. Please wait a moment before trying again.",
                    retry_after=decision.reset_after_seconds,
                    limit=decision.limit,
                    remaining=0,
                    reset_after=decision.reset_after_seconds,
                )

        min_remaining = min(d.remaining for d in decisions)
        max_reset = max(d.reset_after_seconds for d in decisions)
        aggregate = RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=min_remaining,
            reset_after_seconds=max_reset,
        )
        if response is not None:
            response.headers["X-RateLimit-Limit"] = str(aggregate.limit)
            response.headers["X-RateLimit-Remaining"] = str(aggregate.remaining)
            response.headers["X-RateLimit-Reset"] = str(aggregate.reset_after_seconds)
        return aggregate


def build_rate_limiter(
    settings: Settings,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> RateLimiter:
    backend_name = settings.rate_limit_backend.strip().lower()
    if backend_name == "memory":
        if settings.is_production:
            raise ConfigurationError(
                "In-memory rate limiting is not permitted in production; use 'postgres' or 'redis'."
            )
        backend: RateLimitBackend = InMemoryRateLimitBackend()
    elif backend_name == "redis":
        if not settings.redis_url.strip():
            raise ConfigurationError("REDIS_URL is required when RATE_LIMIT_BACKEND=redis")
        backend = RedisRateLimitBackend(settings.redis_url.strip())
    elif backend_name == "postgres":
        backend = PostgresRateLimitBackend(session_factory=session_factory)
    else:
        raise ConfigurationError(f"Unsupported rate limit backend: {backend_name}")
    return RateLimiter(settings=settings, backend=backend)
