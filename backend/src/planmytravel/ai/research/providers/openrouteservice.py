"""OpenRouteService (ORS) optional road-routing provider.

Uses the hosted OpenRouteService Directions v2 POST API
(``/v2/directions/{profile}``, default ``driving-car``) to obtain road-network
geometry, estimated distance (meters), and estimated baseline duration (seconds)
between two validated coordinates.

Explicit boundaries:
- Provides calculated road-network distance/duration estimates ONLY.
- Does NOT represent live traffic conditions, live ETAs, bus/coach schedules,
  operating passenger services, fares, tolls, or booking availability.
- Process-local rate/daily quota tracking protects a single worker instance; it
  cannot enforce account-wide limits across multiple separate deployments.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from planmytravel.ai.llm.errors import parse_duration
from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
)
from planmytravel.ai.research.providers.openstreetmap import OpenStreetMapCache
from planmytravel.ai.research.providers.reliability import (
    FreshnessState,
    ReliabilityState,
    evaluate_freshness,
)
from planmytravel.core.config import Settings
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import sanitize_coordinates
from planmytravel.schemas.evidence import EvidenceSourceType
from planmytravel.schemas.research import RoadRoutingMetadata

logger = logging.getLogger(__name__)

OPENROUTESERVICE_PROVIDER_ID = "openrouteservice"
OPENROUTESERVICE_DEFAULT_BASE_URL = "https://api.heigit.org/openrouteservice"
OPENROUTESERVICE_LEGACY_HOST = "api.openrouteservice.org"
OPENROUTESERVICE_DEFAULT_PROFILE = "driving-car"
OPENROUTESERVICE_MAX_ROUTE_DISTANCE_KM = 6000.0
OPENROUTESERVICE_DEFAULT_QUOTA_COOLDOWN_SECONDS = 3600.0
OPENROUTESERVICE_ROLLING_DAY_SECONDS = 86_400.0
OPENROUTESERVICE_ATTRIBUTION = (
    "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors"
)
OPENROUTESERVICE_DEFAULT_CAVEATS: tuple[str, ...] = (
    "Estimated road-network distance and baseline driving duration without live traffic.",
    "Does not establish passenger bus/coach/taxi service, schedules, fares, or road closures.",
)
_MAX_GEOMETRY_POINTS = 200
_VALID_PROFILES = frozenset(
    {
        "driving-car",
        "driving-hgv",
        "cycling-regular",
        "cycling-road",
        "cycling-mountain",
        "cycling-electric",
        "foot-walking",
        "foot-hiking",
    }
)


class RoadRouteOutcome(BaseModel):
    """Structured outcome from ``OpenRouteServiceTravelProvider.compute_route``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "stale", "unavailable", "failed"]
    metadata: RoadRoutingMetadata | None = None
    error_category: ProviderErrorCategory | None = None
    retry_after: float | None = None
    warnings: list[str] = Field(default_factory=list)


def _decode_polyline(encoded: str, *, precision: int = 5) -> list[tuple[float, float]]:
    """Decode an ORS/Google encoded polyline string into validated ``(lat, lon)`` pairs."""
    if not encoded:
        return []
    points: list[tuple[float, float]] = []
    index = 0
    lat = 0
    lon = 0
    factor = 10**precision
    length = len(encoded)
    while index < length:
        shift = 0
        result = 0
        while True:
            if index >= length:
                return []
            b = ord(encoded[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += dlat

        shift = 0
        result = 0
        while True:
            if index >= length:
                return []
            b = ord(encoded[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlon = ~(result >> 1) if (result & 1) else (result >> 1)
        lon += dlon

        s_lat, s_lon, _, _ = sanitize_coordinates(
            lat / factor,
            lon / factor,
            reject_null_island=True,
        )
        if s_lat is not None and s_lon is not None:
            points.append((round(s_lat, 6), round(s_lon, 6)))
    return points


def _normalize_geometry(raw_geometry: Any) -> list[tuple[float, float]]:
    """Normalize polyline string or GeoJSON LineString geometry into ``(lat, lon)`` points."""
    pts: list[tuple[float, float]] = []
    if isinstance(raw_geometry, str):
        pts = _decode_polyline(raw_geometry.strip())
    elif isinstance(raw_geometry, dict):
        coords = raw_geometry.get("coordinates")
        if isinstance(coords, list):
            for entry in coords:
                if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                    continue
                # GeoJSON / ORS coordinate order is [lon, lat]
                raw_lon, raw_lat = entry[0], entry[1]
                s_lat, s_lon, _, _ = sanitize_coordinates(raw_lat, raw_lon, reject_null_island=True)
                if s_lat is not None and s_lon is not None:
                    pts.append((round(s_lat, 6), round(s_lon, 6)))
    elif isinstance(raw_geometry, list):
        for entry in raw_geometry:
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            raw_lon, raw_lat = entry[0], entry[1]
            s_lat, s_lon, _, _ = sanitize_coordinates(raw_lat, raw_lon, reject_null_island=True)
            if s_lat is not None and s_lon is not None:
                pts.append((round(s_lat, 6), round(s_lon, 6)))

    if len(pts) <= _MAX_GEOMETRY_POINTS:
        return pts
    step = (len(pts) - 1) / (_MAX_GEOMETRY_POINTS - 1)
    sampled = [pts[round(i * step)] for i in range(_MAX_GEOMETRY_POINTS - 1)]
    sampled.append(pts[-1])
    return sampled


def _normalize_ors_base_url(raw_url: str) -> str:
    """Normalize ORS base URL without duplicating ``/openrouteservice``."""
    trimmed = raw_url.strip().rstrip("/")
    if not trimmed:
        return ""
    parsed = urlsplit(trimmed)
    host = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/")
    if host == "api.heigit.org" and path == "":
        return f"{trimmed}/openrouteservice"
    return trimmed


def _parse_reset_delay(raw_reset: str | None) -> float | None:
    """Validate and convert an ``X-Ratelimit-Reset`` header to a positive delay in seconds."""
    if raw_reset is None:
        return None
    try:
        val = float(str(raw_reset).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val <= 0:
        return None
    if val >= 1_000_000_000.0:
        delay = val - time.time()
        return delay if delay > 0 else None
    if val <= OPENROUTESERVICE_ROLLING_DAY_SECONDS:
        return val
    return None


def _extract_error_summary(response: httpx.Response) -> tuple[str, int | None]:
    """Extract lowercase error text and optional numeric error code from an ORS error body."""
    try:
        data = response.json()
    except ValueError:
        return response.text.lower(), None
    if not isinstance(data, dict):
        return response.text.lower(), None
    parts: list[str] = []
    code: int | None = None
    err = data.get("error")
    if isinstance(err, dict):
        raw_code = err.get("code")
        if isinstance(raw_code, int) and not isinstance(raw_code, bool):
            code = raw_code
        if isinstance(err.get("message"), str):
            parts.append(err["message"])
    elif isinstance(err, str):
        parts.append(err)
    if isinstance(data.get("message"), str):
        parts.append(data["message"])
    return " ".join(parts).lower(), code


@dataclass
class _ProcessLocalRateTracker:
    """Process-local sliding-window (1-min & 24-hour rolling) tracker for hosted ORS limits."""

    per_minute_limit: int = 40
    daily_limit: int = 2000
    _minute_calls: deque[float] = field(default_factory=deque)
    _daily_calls: deque[float] = field(default_factory=deque)
    _cooldown_until_monotonic: float = 0.0
    _quota_cooldown_until_monotonic: float = 0.0

    def _prune(self, now_mono: float) -> None:
        min_cutoff = now_mono - 60.0
        while self._minute_calls and self._minute_calls[0] <= min_cutoff:
            self._minute_calls.popleft()
        day_cutoff = now_mono - OPENROUTESERVICE_ROLLING_DAY_SECONDS
        while self._daily_calls and self._daily_calls[0] <= day_cutoff:
            self._daily_calls.popleft()

    def check_available(self) -> tuple[ProviderErrorCategory, float | None] | None:
        now_mono = time.monotonic()
        self._prune(now_mono)
        if now_mono < self._quota_cooldown_until_monotonic:
            return (
                ProviderErrorCategory.QUOTA,
                round(self._quota_cooldown_until_monotonic - now_mono, 2),
            )
        if len(self._daily_calls) >= self.daily_limit:
            wait = max(
                1.0,
                OPENROUTESERVICE_ROLLING_DAY_SECONDS - (now_mono - self._daily_calls[0]),
            )
            return ProviderErrorCategory.QUOTA, round(wait, 2)
        if now_mono < self._cooldown_until_monotonic:
            return ProviderErrorCategory.RATE_LIMIT, round(
                self._cooldown_until_monotonic - now_mono, 2
            )
        if len(self._minute_calls) >= self.per_minute_limit:
            wait = max(1.0, 60.0 - (now_mono - self._minute_calls[0]))
            return ProviderErrorCategory.RATE_LIMIT, round(wait, 2)
        return None

    def record_call(self) -> None:
        now_mono = time.monotonic()
        self._prune(now_mono)
        self._minute_calls.append(now_mono)
        self._daily_calls.append(now_mono)

    def observe_headers(self, headers: httpx.Headers) -> None:
        raw_rem = headers.get("x-ratelimit-remaining")
        raw_reset = headers.get("x-ratelimit-reset")
        if raw_rem is not None:
            try:
                rem = int(float(raw_rem))
            except (TypeError, ValueError):
                return
            if rem <= 0:
                delay = _parse_reset_delay(raw_reset)
                wait = min(delay, 3600.0) if delay is not None and delay >= 1.0 else 60.0
                self._cooldown_until_monotonic = max(
                    self._cooldown_until_monotonic,
                    time.monotonic() + wait,
                )

    def mark_rate_limited(self, retry_after: float | None = None) -> None:
        wait = retry_after if retry_after is not None and retry_after >= 1.0 else 60.0
        self._cooldown_until_monotonic = max(
            self._cooldown_until_monotonic,
            time.monotonic() + min(wait, 3600.0),
        )

    def mark_daily_quota_exhausted(self, reset_after: float | None = None) -> None:
        wait = (
            min(reset_after, OPENROUTESERVICE_ROLLING_DAY_SECONDS)
            if reset_after is not None and reset_after >= 1.0
            else OPENROUTESERVICE_DEFAULT_QUOTA_COOLDOWN_SECONDS
        )
        self._quota_cooldown_until_monotonic = max(
            self._quota_cooldown_until_monotonic,
            time.monotonic() + wait,
        )


def _parse_ors_response(
    payload: Any,
    *,
    profile: str,
    origin: str | None,
    destination: str | None,
    origin_coords: tuple[float, float],
    destination_coords: tuple[float, float],
    source_url: str,
    retrieved_at: datetime,
    freshness: FreshnessState,
    extra_caveats: list[str] | None = None,
) -> RoadRoutingMetadata:
    """Validate and normalize an ORS v2 Directions JSON or GeoJSON response."""
    if not isinstance(payload, dict):
        raise ValueError("OpenRouteService response must be a JSON object.")

    summary: Any = None
    raw_geometry: Any = None

    routes = payload.get("routes")
    features = payload.get("features")
    if isinstance(routes, list) and routes:
        first = routes[0]
        if not isinstance(first, dict):
            raise ValueError("OpenRouteService route entry is malformed.")
        summary = first.get("summary")
        raw_geometry = first.get("geometry")
    elif isinstance(features, list) and features:
        first = features[0]
        if not isinstance(first, dict):
            raise ValueError("OpenRouteService GeoJSON feature entry is malformed.")
        props = first.get("properties")
        if isinstance(props, dict):
            summary = props.get("summary")
        raw_geometry = first.get("geometry")
    else:
        raise ValueError("OpenRouteService returned no routes.")

    if not isinstance(summary, dict):
        raise ValueError("OpenRouteService route missing summary.")

    raw_dist = summary.get("distance")
    raw_dur = summary.get("duration")
    if (
        isinstance(raw_dist, bool)
        or isinstance(raw_dur, bool)
        or not isinstance(raw_dist, (int, float))
        or not isinstance(raw_dur, (int, float))
    ):
        raise ValueError("OpenRouteService summary missing numeric distance or duration.")
    dist_m = float(raw_dist)
    dur_s = float(raw_dur)
    if not (math.isfinite(dist_m) and math.isfinite(dur_s)) or dist_m < 0 or dur_s < 0:
        raise ValueError("OpenRouteService summary contained invalid distance or duration.")

    geometry = _normalize_geometry(raw_geometry)
    if raw_geometry is not None and len(geometry) < 2:
        raise ValueError("OpenRouteService route geometry is invalid or incomplete.")

    caveats = list(OPENROUTESERVICE_DEFAULT_CAVEATS)
    for item in extra_caveats or ():
        if item and item not in caveats:
            caveats.append(item)

    return RoadRoutingMetadata(
        provider_id=OPENROUTESERVICE_PROVIDER_ID,
        source_url=source_url,
        routing_profile=profile,
        origin=origin,
        destination=destination,
        origin_coordinates=(round(origin_coords[0], 6), round(origin_coords[1], 6)),
        destination_coordinates=(
            round(destination_coords[0], 6),
            round(destination_coords[1], 6),
        ),
        estimated_distance=round(dist_m, 2),
        distance_unit="meters",
        estimated_duration=round(dur_s, 1),
        duration_unit="seconds",
        route_geometry=geometry,
        retrieved_at=retrieved_at,
        freshness=freshness.value,
        reliability=ReliabilityState.ESTIMATED.value,
        attribution=OPENROUTESERVICE_ATTRIBUTION,
        caveats=caveats[:8],
    )


class OpenRouteServiceTravelProvider:
    """Optional hosted OpenRouteService Directions v2 provider."""

    provider_id = OPENROUTESERVICE_PROVIDER_ID
    supported_categories: frozenset[ProviderCategory] = frozenset(
        {
            ProviderCategory.INTERCITY_TRANSPORT,
            ProviderCategory.LOCAL_TRANSPORT,
        }
    )

    def __init__(
        self,
        settings: Settings,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        profile: str | None = None,
        timeout_seconds: float | None = None,
        cache: OpenStreetMapCache | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        raw_key = (
            api_key if api_key is not None else settings.openrouteservice_api_key.get_secret_value()
        )
        self._api_key = raw_key.strip()
        self._base_url = _normalize_ors_base_url(
            base_url if base_url is not None else settings.openrouteservice_base_url
        )
        self._profile = (
            profile if profile is not None else settings.openrouteservice_profile
        ).strip() or OPENROUTESERVICE_DEFAULT_PROFILE
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.openrouteservice_timeout_seconds
        )
        self._cache = (
            cache
            if cache is not None
            else OpenStreetMapCache(
                ttl_seconds=settings.openrouteservice_cache_ttl_seconds,
                max_entries=settings.openrouteservice_cache_max_entries,
            )
        )
        self._rate_tracker = _ProcessLocalRateTracker(
            per_minute_limit=settings.openrouteservice_per_minute_limit,
            daily_limit=settings.openrouteservice_daily_limit,
        )
        self._semaphore = asyncio.Semaphore(settings.openrouteservice_max_concurrency)
        self._inflight: dict[str, asyncio.Future[RoadRouteOutcome]] = {}
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=self._timeout_seconds)

    def is_configured(self) -> bool:
        return not self.validate_configuration()

    def validate_configuration(self) -> list[str]:
        issues: list[str] = []
        if not self.settings.openrouteservice_enabled:
            issues.append("OpenRouteService provider is disabled")
        if not self._base_url or not self._base_url.startswith(("http://", "https://")):
            issues.append("OPENROUTESERVICE_BASE_URL must be an HTTP(S) URL")
        else:
            host = (urlsplit(self._base_url).hostname or "").lower()
            if host == OPENROUTESERVICE_LEGACY_HOST:
                issues.append(
                    "OPENROUTESERVICE_BASE_URL uses removed legacy host "
                    f"'{OPENROUTESERVICE_LEGACY_HOST}' (shut down Nov 24, 2026); "
                    f"migrate to '{OPENROUTESERVICE_DEFAULT_BASE_URL}'."
                )
        if not self._api_key:
            issues.append("OPENROUTESERVICE_API_KEY is not configured")
        if self._profile not in _VALID_PROFILES:
            issues.append(f"Unsupported OpenRouteService profile '{self._profile}'")
        return issues

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _endpoint_url(self, profile: str) -> str:
        return f"{self._base_url}/v2/directions/{profile}"

    @staticmethod
    def _build_cache_key(
        *,
        profile: str,
        origin_coords: tuple[float, float],
        destination_coords: tuple[float, float],
        origin_name: str | None,
        destination_name: str | None,
    ) -> str:
        # API key MUST NEVER appear in cache keys.
        o_norm = " ".join((origin_name or "").lower().split())
        d_norm = " ".join((destination_name or "").lower().split())
        return (
            f"{profile}|{round(origin_coords[0], 5)},{round(origin_coords[1], 5)}"
            f"->{round(destination_coords[0], 5)},{round(destination_coords[1], 5)}"
            f"|{o_norm}|{d_norm}"
        )

    def _stale_fallback(
        self,
        cache_key: str,
        *,
        reason: str,
        error_category: ProviderErrorCategory | None = None,
        retry_after: float | None = None,
    ) -> RoadRouteOutcome | None:
        stale = self._cache.get_stale(cache_key)
        if isinstance(stale, RoadRoutingMetadata):
            caveats = [
                *stale.caveats,
                "Cached road routing is stale after refresh failure; confirm route independently.",
            ]
            return RoadRouteOutcome(
                status="stale",
                metadata=stale.model_copy(
                    update={"freshness": FreshnessState.STALE.value, "caveats": caveats[:8]}
                ),
                error_category=error_category,
                retry_after=retry_after,
                warnings=[reason],
            )
        return None

    async def _post_directions(
        self,
        *,
        profile: str,
        origin_coords: tuple[float, float],
        destination_coords: tuple[float, float],
    ) -> dict[str, Any]:
        url = self._endpoint_url(profile)
        headers = {
            "Authorization": self._api_key,
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        }
        # ORS explicitly expects [longitude, latitude] ordering.
        body = {
            "coordinates": [
                [origin_coords[1], origin_coords[0]],
                [destination_coords[1], destination_coords[0]],
            ]
        }

        async with self._semaphore:
            self._rate_tracker.record_call()
            try:
                response = await self._client.post(
                    url,
                    json=body,
                    headers=headers,
                    timeout=self._timeout_seconds,
                )
            except (TimeoutError, httpx.TimeoutException) as exc:
                raise ProviderFailure(
                    "OpenRouteService directions request timed out",
                    provider_id=self.provider_id,
                    category=ProviderErrorCategory.TIMEOUT,
                ) from exc
            except httpx.HTTPError as exc:
                raise ProviderFailure(
                    f"OpenRouteService network error: {type(exc).__name__}",
                    provider_id=self.provider_id,
                    category=ProviderErrorCategory.UNAVAILABLE,
                ) from exc

        self._rate_tracker.observe_headers(response.headers)
        retry_after = parse_duration(response.headers.get("retry-after"))
        reset_delay = _parse_reset_delay(response.headers.get("x-ratelimit-reset"))
        effective_wait = retry_after if retry_after is not None else reset_delay
        err_summary, _err_code = _extract_error_summary(response)

        if response.status_code == 429:
            if "daily quota" in err_summary or (
                "quota" in err_summary
                and "per-minute" not in err_summary
                and "minute" not in err_summary
            ):
                self._rate_tracker.mark_daily_quota_exhausted(reset_after=effective_wait)
                raise ProviderFailure(
                    "OpenRouteService daily quota exceeded",
                    provider_id=self.provider_id,
                    category=ProviderErrorCategory.QUOTA,
                    retry_after=effective_wait,
                    status_code=429,
                )
            self._rate_tracker.mark_rate_limited(effective_wait)
            raise ProviderFailure(
                "OpenRouteService rate limit exceeded",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.RATE_LIMIT,
                retry_after=effective_wait,
                status_code=429,
            )
        if response.status_code == 403:
            if any(
                tok in err_summary
                for tok in ("quota", "allowance", "daily limit", "limit exceeded")
            ):
                self._rate_tracker.mark_daily_quota_exhausted(reset_after=effective_wait)
                raise ProviderFailure(
                    "OpenRouteService daily quota exceeded",
                    provider_id=self.provider_id,
                    category=ProviderErrorCategory.QUOTA,
                    retry_after=effective_wait,
                    status_code=403,
                )
            if any(
                tok in err_summary
                for tok in (
                    "api key",
                    "invalid key",
                    "key",
                    "token",
                    "credential",
                    "unauthorized",
                    "expired",
                    "blocked",
                )
            ):
                raise ProviderFailure(
                    "OpenRouteService rejected API credentials (403)",
                    provider_id=self.provider_id,
                    category=ProviderErrorCategory.AUTH,
                    status_code=403,
                )
            raise ProviderFailure(
                "OpenRouteService authorization denied (403)",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.AUTH,
                status_code=403,
            )
        if response.status_code == 401:
            raise ProviderFailure(
                "OpenRouteService authentication failed (401)",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.AUTH,
                status_code=401,
            )
        if response.status_code >= 500:
            raise ProviderFailure(
                f"OpenRouteService server error ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNAVAILABLE,
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise ProviderFailure(
                f"OpenRouteService HTTP error ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
                status_code=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderFailure(
                "OpenRouteService returned malformed JSON",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            ) from exc
        if not isinstance(payload, dict):
            raise ProviderFailure(
                "OpenRouteService returned unexpected non-object JSON",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )
        return payload

    async def compute_route(
        self,
        *,
        origin_coords: tuple[float, float] | None,
        destination_coords: tuple[float, float] | None,
        origin: str | None = None,
        destination: str | None = None,
        profile: str | None = None,
        extra_caveats: list[str] | None = None,
    ) -> RoadRouteOutcome:
        """Compute or retrieve a cached road route between two validated ``(lat, lon)`` points."""
        eff_profile = (profile or self._profile).strip() or OPENROUTESERVICE_DEFAULT_PROFILE
        if eff_profile not in _VALID_PROFILES:
            return RoadRouteOutcome(
                status="failed",
                error_category=ProviderErrorCategory.INVALID_RESPONSE,
                warnings=[f"Unsupported OpenRouteService profile '{eff_profile}'."],
            )
        if origin_coords is None or destination_coords is None:
            return RoadRouteOutcome(
                status="unavailable",
                warnings=["Both origin and destination coordinates are required for road routing."],
            )

        o_lat, o_lon, _, _ = sanitize_coordinates(
            origin_coords[0], origin_coords[1], reject_null_island=True
        )
        d_lat, d_lon, _, _ = sanitize_coordinates(
            destination_coords[0], destination_coords[1], reject_null_island=True
        )
        if o_lat is None or o_lon is None or d_lat is None or d_lon is None:
            return RoadRouteOutcome(
                status="unavailable",
                warnings=["Origin or destination coordinates failed validation."],
            )

        straight_km = DistanceCalculator.haversine_distance(o_lat, o_lon, d_lat, d_lon)
        if straight_km is not None and straight_km > OPENROUTESERVICE_MAX_ROUTE_DISTANCE_KM:
            return RoadRouteOutcome(
                status="unavailable",
                warnings=[
                    f"Distance ({straight_km:.0f} km) exceeds OpenRouteService "
                    f"{OPENROUTESERVICE_MAX_ROUTE_DISTANCE_KM:.0f} km route limit."
                ],
            )

        cache_key = self._build_cache_key(
            profile=eff_profile,
            origin_coords=(o_lat, o_lon),
            destination_coords=(d_lat, d_lon),
            origin_name=origin,
            destination_name=destination,
        )
        cached = self._cache.get(cache_key)
        if isinstance(cached, RoadRoutingMetadata):
            return RoadRouteOutcome(status="ok", metadata=cached)

        if not self.is_configured():
            stale = self._stale_fallback(
                cache_key,
                reason="OpenRouteService is not configured; returning stale cached route.",
                error_category=ProviderErrorCategory.NOT_CONFIGURED,
            )
            if stale is not None:
                return stale
            return RoadRouteOutcome(
                status="unavailable",
                error_category=ProviderErrorCategory.NOT_CONFIGURED,
                warnings=self.validate_configuration(),
            )

        limit_hit = self._rate_tracker.check_available()
        if limit_hit is not None:
            cat, wait = limit_hit
            msg = f"OpenRouteService {cat.value} limit reached."
            stale = self._stale_fallback(
                cache_key,
                reason=msg,
                error_category=cat,
                retry_after=wait,
            )
            if stale is not None:
                return stale
            return RoadRouteOutcome(
                status="failed",
                error_category=cat,
                retry_after=wait,
                warnings=[msg],
            )

        existing_future = self._inflight.get(cache_key)
        if existing_future is not None:
            return await existing_future

        loop = asyncio.get_running_loop()
        future: asyncio.Future[RoadRouteOutcome] = loop.create_future()
        self._inflight[cache_key] = future
        try:
            outcome = await self._execute_uncached_route(
                cache_key=cache_key,
                profile=eff_profile,
                origin=origin,
                destination=destination,
                origin_coords=(o_lat, o_lon),
                destination_coords=(d_lat, d_lon),
                extra_caveats=extra_caveats,
            )
            if not future.done():
                future.set_result(outcome)
            return outcome
        except Exception as exc:  # pragma: no cover - defensive guard
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            self._inflight.pop(cache_key, None)

    async def _execute_uncached_route(
        self,
        *,
        cache_key: str,
        profile: str,
        origin: str | None,
        destination: str | None,
        origin_coords: tuple[float, float],
        destination_coords: tuple[float, float],
        extra_caveats: list[str] | None,
    ) -> RoadRouteOutcome:
        try:
            payload = await self._post_directions(
                profile=profile,
                origin_coords=origin_coords,
                destination_coords=destination_coords,
            )
            retrieved_at = datetime.now(UTC)
            max_age_days = max(
                1, int(self.settings.openrouteservice_cache_ttl_seconds // 86_400) or 7
            )
            freshness = evaluate_freshness(
                retrieved_at,
                expires_at=None,
                max_age_days=max_age_days,
                now=retrieved_at,
            )
            meta = _parse_ors_response(
                payload,
                profile=profile,
                origin=origin,
                destination=destination,
                origin_coords=origin_coords,
                destination_coords=destination_coords,
                source_url=self._endpoint_url(profile),
                retrieved_at=retrieved_at,
                freshness=freshness,
                extra_caveats=extra_caveats,
            )
        except ProviderFailure as exc:
            stale = self._stale_fallback(
                cache_key,
                reason=str(exc),
                error_category=exc.category,
                retry_after=exc.retry_after,
            )
            if stale is not None:
                return stale
            return RoadRouteOutcome(
                status="failed",
                error_category=exc.category,
                retry_after=exc.retry_after,
                warnings=[str(exc)],
            )
        except ValueError as exc:
            stale = self._stale_fallback(
                cache_key,
                reason=str(exc),
                error_category=ProviderErrorCategory.INVALID_RESPONSE,
            )
            if stale is not None:
                return stale
            return RoadRouteOutcome(
                status="failed",
                error_category=ProviderErrorCategory.INVALID_RESPONSE,
                warnings=[str(exc)],
            )

        self._cache.set(cache_key, meta)
        return RoadRouteOutcome(status="ok", metadata=meta)

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        """Satisfy ``TravelDataProvider`` for road-routing requests with explicit coordinates."""
        if request.category not in self.supported_categories:
            raise ProviderFailure(
                f"OpenRouteService does not support category '{request.category.value}'",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNSUPPORTED_CATEGORY,
            )
        meta = request.metadata or {}
        o_coords = meta.get("origin_coordinates")
        d_coords = meta.get("destination_coordinates")
        o_tuple = (
            (float(o_coords[0]), float(o_coords[1]))
            if isinstance(o_coords, (list, tuple)) and len(o_coords) == 2
            else None
        )
        d_tuple = (
            (float(d_coords[0]), float(d_coords[1]))
            if isinstance(d_coords, (list, tuple)) and len(d_coords) == 2
            else None
        )
        outcome = await self.compute_route(
            origin_coords=o_tuple,
            destination_coords=d_tuple,
            origin=request.origin,
            destination=request.destination,
            profile=str(meta.get("profile") or self._profile),
        )
        if outcome.status == "failed" and outcome.error_category is not None:
            raise ProviderFailure(
                outcome.warnings[0] if outcome.warnings else "OpenRouteService routing failed",
                provider_id=self.provider_id,
                category=outcome.error_category,
                retry_after=outcome.retry_after,
            )
        if outcome.metadata is None:
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="empty",
                items=[],
                retrieved_at=datetime.now(UTC),
                freshness=FreshnessState.UNKNOWN,
                reliability=ReliabilityState.UNAVAILABLE,
                limitations=outcome.warnings,
            )

        road = outcome.metadata
        dist_km = road.estimated_distance / 1000.0
        dur_min = round(road.estimated_duration / 60.0)
        summary = (
            f"Estimated road route ({road.routing_profile}): "
            f"{dist_km:.1f} km, ~{dur_min} min (baseline, no live traffic)."
        )
        fresh = FreshnessState.STALE if outcome.status == "stale" else FreshnessState.CURRENT
        item = ProviderItem(
            title=f"Road route: {road.origin or 'Origin'} to {road.destination or 'Destination'}",
            summary=summary,
            data={"kind": "road_routing", **road.model_dump(mode="json")},
            source_url=road.source_url,
            source_title=f"OpenRouteService ({road.routing_profile})",
            source_type=EvidenceSourceType.UNKNOWN,
            reliability=ReliabilityState.ESTIMATED,
            freshness=fresh,
            retrieved_at=road.retrieved_at,
            warnings=road.caveats,
        )
        return ProviderResult(
            provider_id=self.provider_id,
            category=request.category,
            status="ok",
            data=road.model_dump(mode="json"),
            items=[item],
            source_url=road.source_url,
            source_title=f"OpenRouteService ({road.routing_profile})",
            retrieved_at=road.retrieved_at,
            freshness=fresh,
            reliability=ReliabilityState.ESTIMATED,
            warnings=road.caveats,
        )


__all__ = [
    "OPENROUTESERVICE_ATTRIBUTION",
    "OPENROUTESERVICE_DEFAULT_BASE_URL",
    "OPENROUTESERVICE_DEFAULT_CAVEATS",
    "OPENROUTESERVICE_DEFAULT_PROFILE",
    "OPENROUTESERVICE_MAX_ROUTE_DISTANCE_KM",
    "OPENROUTESERVICE_PROVIDER_ID",
    "OpenRouteServiceTravelProvider",
    "RoadRouteOutcome",
]
