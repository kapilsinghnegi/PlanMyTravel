"""Replaceable FX rate provider and PostgreSQL-cached conversion service."""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import logging
import math
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar, Protocol
from weakref import WeakKeyDictionary

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.models.fx_rate import FXRateRecord
from planmytravel.planning.money import (
    FX_STALE_MAX_AGE_DAYS,
    FXRate,
    FXRateTable,
    normalize_currency_code,
    parse_monetary_text,
)
from planmytravel.repositories.fx_rates import FXRateRepository

logger = logging.getLogger(__name__)


class FXRateProvider(Protocol):
    """Protocol for replaceable external reference exchange-rate providers."""

    async def get_rate(
        self,
        base_currency: str,
        quote_currency: str,
    ) -> FXRate | None:
        ...


class FrankfurterFXProvider:
    """Frankfurter API v2 reference FX rate provider (https://api.frankfurter.dev)."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.frankfurter.dev",
        timeout_seconds: float = 6.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    async def get_rate(
        self,
        base_currency: str,
        quote_currency: str,
    ) -> FXRate | None:
        rates = await self.get_rates(base_currency, [quote_currency])
        target = quote_currency.upper().strip()
        return next((r for r in rates if r.quote_currency == target), None)

    async def get_rates(
        self,
        base_currency: str,
        quote_currencies: list[str],
    ) -> list[FXRate]:
        base = normalize_currency_code(base_currency)
        quotes = [
            q
            for raw in quote_currencies
            if (q := normalize_currency_code(raw)) and q != base
        ]
        if not base or not quotes:
            return []

        url = f"{self.base_url}/v2/rates"
        params = {"base": base, "quotes": ",".join(sorted(set(quotes)))}
        now = dt.datetime.now(dt.UTC)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                payload: Any = response.json()
        except Exception as exc:
            logger.warning(
                "FX rate request failed for %s -> %s: %s",
                base,
                params["quotes"],
                exc,
            )
            return []

        if not isinstance(payload, list):
            logger.warning("Unexpected Frankfurter v2 response shape: %s", type(payload).__name__)
            return []

        results: list[FXRate] = []
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            r_base = normalize_currency_code(str(entry.get("base") or ""))
            r_quote = normalize_currency_code(str(entry.get("quote") or ""))
            raw_date = entry.get("date")
            raw_rate = entry.get("rate")
            if not r_base or not r_quote or not isinstance(raw_date, str):
                continue
            try:
                rate_date = dt.date.fromisoformat(raw_date.strip()[:10])
                rate_val = float(raw_rate)
                if not math.isfinite(rate_val) or rate_val <= 0:
                    continue
                rate_dec = Decimal(str(raw_rate))
            except (ValueError, TypeError, InvalidOperation):
                continue
            if rate_dec <= 0:
                continue
            results.append(
                FXRate(
                    base_currency=r_base,
                    quote_currency=r_quote,
                    rate=rate_dec,
                    rate_date=rate_date,
                    provider="frankfurter",
                    retrieved_at=now,
                    is_stale=False,
                )
            )
        return results


def _as_utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


def _record_to_fx_rate(
    record: FXRateRecord,
    *,
    now: dt.datetime,
    stale_max_age_days: int,
) -> FXRate:
    age_days = (now.date() - record.rate_date).days
    return FXRate(
        base_currency=record.base_currency.upper(),
        quote_currency=record.quote_currency.upper(),
        rate=Decimal(str(record.rate)),
        rate_date=record.rate_date,
        provider=record.provider,
        retrieved_at=_as_utc(record.retrieved_at),
        is_stale=age_days > max(1, stale_max_age_days),
    )


class FXConversionService:
    """PostgreSQL-backed FX caching service with singleflight deduplication and staleness checks."""

    _shared_inflight: ClassVar[dict[tuple[int, str, str, str], asyncio.Task[FXRate | None]]] = {}
    _session_locks: ClassVar[WeakKeyDictionary[AsyncSession, asyncio.Lock]] = WeakKeyDictionary()

    def _get_session_lock(self) -> asyncio.Lock:
        lock = self._session_locks.get(self.session)
        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[self.session] = lock
        return lock

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        provider: FXRateProvider | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.repo = FXRateRepository(session)
        self.provider: FXRateProvider = provider or FrankfurterFXProvider(
            base_url=settings.fx_provider_base_url,
            timeout_seconds=settings.fx_timeout_seconds,
        )

    def _is_fresh_for_reuse(self, rate: FXRate, *, now: dt.datetime) -> bool:
        max_refresh = dt.timedelta(hours=max(1, self.settings.fx_cache_refresh_hours))
        age_days = (now.date() - rate.rate_date).days
        return not rate.is_stale and (now - rate.retrieved_at) <= max_refresh and age_days <= 2

    async def get_rate(
        self,
        base_currency: str,
        quote_currency: str,
        *,
        now: dt.datetime | None = None,
    ) -> FXRate | None:
        base = normalize_currency_code(base_currency)
        quote = normalize_currency_code(quote_currency)
        if not base or not quote:
            return None
        current = _as_utc(now) if now else dt.datetime.now(dt.UTC)
        if base == quote:
            return FXRate(
                base_currency=base,
                quote_currency=quote,
                rate=Decimal("1"),
                rate_date=current.date(),
                provider="identity",
                retrieved_at=current,
                is_stale=False,
            )

        stale_max_days = self.settings.fx_stale_max_age_days or FX_STALE_MAX_AGE_DAYS

        # 1. Check cached DB rates (supports direct, inverse, and pivot) under session lock
        async with self._get_session_lock():
            all_records = await self.repo.list_all()
            cached_rates = [
                _record_to_fx_rate(
                    rec,
                    now=current,
                    stale_max_age_days=stale_max_days,
                )
                for rec in all_records
            ]
            cached_table = FXRateTable(cached_rates)
            cached = cached_table.get_rate(base, quote)
            if cached is not None and self._is_fresh_for_reuse(cached, now=current):
                return cached

        # 2. Deduplicated remote lookup outside the session lock for missing/aging pairs
        fetched = await self._fetch_deduped(base, quote)
        if fetched is not None and fetched.rate > 0:
            async with self._get_session_lock():
                # Re-check if another concurrent coroutine already persisted this pair
                existing = await self.repo.get_pair(fetched.base_currency, fetched.quote_currency)
                if existing is not None:
                    existing_rate = _record_to_fx_rate(
                        existing, now=current, stale_max_age_days=stale_max_days
                    )
                    if self._is_fresh_for_reuse(existing_rate, now=current):
                        return existing_rate
                await self.repo.upsert_rate(fetched)
                await self.session.flush()
            age_days = (current.date() - fetched.rate_date).days
            is_stale = age_days > max(1, stale_max_days)
            return FXRate(
                base_currency=fetched.base_currency,
                quote_currency=fetched.quote_currency,
                rate=fetched.rate,
                rate_date=fetched.rate_date,
                provider=fetched.provider,
                retrieved_at=fetched.retrieved_at,
                is_stale=is_stale,
            )

        # 3. Graceful fallback to any stored cached rate (preserving actual date & stale flag)
        return cached

    async def _fetch_deduped(self, base: str, quote: str) -> FXRate | None:
        loop_id = id(asyncio.get_running_loop())
        provider_key = (
            self.provider.base_url
            if isinstance(self.provider, FrankfurterFXProvider)
            else f"mock:{id(self.provider)}"
        )
        key = (loop_id, provider_key, base, quote)
        existing_task = self._shared_inflight.get(key)
        if existing_task is not None and not existing_task.done():
            return await existing_task

        task = asyncio.create_task(self.provider.get_rate(base, quote))
        self._shared_inflight[key] = task
        try:
            return await task
        finally:
            if self._shared_inflight.get(key) is task:
                self._shared_inflight.pop(key, None)

    async def build_rate_table(
        self,
        currencies: Iterable[str | None],
        target_currency: str | None,
        *,
        now: dt.datetime | None = None,
    ) -> FXRateTable:
        """Prefetch and assemble a pure FXRateTable for all foreign currencies in a trip."""
        target = normalize_currency_code(target_currency)
        if not target:
            return FXRateTable()

        current = _as_utc(now) if now else dt.datetime.now(dt.UTC)
        distinct_foreign = sorted(
            {
                code
                for raw in currencies
                if (code := normalize_currency_code(raw)) and code != target
            }
        )
        if not distinct_foreign:
            return FXRateTable()

        resolved: list[FXRate] = []
        for curr in distinct_foreign:
            rate = await self.get_rate(curr, target, now=current)
            if rate is not None:
                resolved.append(rate)
        return FXRateTable(resolved)


def _walk_currency_hints(
    obj: Any,
    out: set[str],
    *,
    destination_hint: str = "",
) -> None:
    if obj is None:
        return
    if isinstance(obj, dict):
        for key in (
            "currency",
            "price_currency",
            "source_currency",
            "original_currency",
            "display_currency",
        ):
            val = obj.get(key)
            if isinstance(val, str) and (code := normalize_currency_code(val)):
                out.add(code)
        for text_key in ("price_note", "price_range", "cost_estimate", "estimated_cost"):
            tval = obj.get(text_key)
            if isinstance(tval, str) and tval.strip():
                parsed = parse_monetary_text(tval, context_text=destination_hint)
                if parsed.currency and not parsed.is_ambiguous:
                    out.add(parsed.currency)
        for val in obj.values():
            if isinstance(val, (dict, list)):
                _walk_currency_hints(val, out, destination_hint=destination_hint)
    elif isinstance(obj, list):
        for item in obj:
            _walk_currency_hints(item, out, destination_hint=destination_hint)
    elif hasattr(obj, "model_dump"):
        _walk_currency_hints(obj.model_dump(mode="python"), out, destination_hint=destination_hint)
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        _walk_currency_hints(dataclasses.asdict(obj), out, destination_hint=destination_hint)


def collect_trip_currencies(
    *payloads: Any,
    destination: str | None = None,
    extra_currencies: Iterable[str | None] = (),
) -> set[str]:
    """Collect distinct ISO currency codes referenced across trip/research/itinerary payloads."""
    found: set[str] = set()
    dest_hint = (destination or "").strip()
    for code in extra_currencies:
        if norm := normalize_currency_code(code):
            found.add(norm)
    for payload in payloads:
        _walk_currency_hints(payload, found, destination_hint=dest_hint)
    return found


async def build_trip_fx_table(
    session: AsyncSession | None,
    settings: Settings | None,
    *,
    target_currency: str | None,
    payloads: Iterable[Any] = (),
    destination: str | None = None,
    extra_currencies: Iterable[str | None] = (),
    now: dt.datetime | None = None,
) -> FXRateTable:
    """Best-effort async FX rate prefetch for all foreign currencies in a trip."""
    target = normalize_currency_code(target_currency)
    if session is None or settings is None or not target:
        return FXRateTable()
    currencies = collect_trip_currencies(
        *payloads,
        destination=destination,
        extra_currencies=extra_currencies,
    )
    foreign = {c for c in currencies if c != target}
    if not foreign:
        return FXRateTable()
    try:
        service = FXConversionService(session, settings)
        return await service.build_rate_table(foreign, target, now=now)
    except Exception as exc:
        logger.warning("Best-effort FX rate table build failed cleanly: %s", exc)
        return FXRateTable()


__all__ = [
    "FXConversionService",
    "FXRateProvider",
    "FrankfurterFXProvider",
    "build_trip_fx_table",
    "collect_trip_currencies",
]
