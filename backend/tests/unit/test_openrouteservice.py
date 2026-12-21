from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.providers import (
    OPENROUTESERVICE_ATTRIBUTION,
    OPENROUTESERVICE_MAX_ROUTE_DISTANCE_KM,
    FreshnessState,
    OpenRouteServiceTravelProvider,
    OpenStreetMapCache,
    OpenStreetMapTravelProvider,
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderRequest,
    ReliabilityState,
)
from planmytravel.ai.research.transport_feasibility import validate_and_normalize_route
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.db.base import Base
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import ResearchJobRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingPriceStatus,
    DataConfidence,
    FeasibilityStatus,
    ResearchSource,
    RoadRoutingMetadata,
    RouteSupportStatus,
    ScheduleStatus,
    SourceCategory,
    Transportation,
    TransportRouteOption,
    TransportSegment,
    VerificationStatus,
)
from planmytravel.services.research_execution import ResearchExecutor
from tests.unit.test_research_engine import make_draft

TEST_SECRET_KEY = "ors-super-secret-token-xyz-987654"
DELHI_COORDS = (28.6139, 77.2090)
JAIPUR_COORDS = (26.9124, 75.7873)


def _settings(**overrides: Any) -> Settings:
    vals: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "tavily_api_key": SecretStr("tvly-test"),
        "groq_api_key": SecretStr("groq-test"),
        "openstreetmap_enabled": False,
        "wikivoyage_enabled": False,
        "openrouteservice_enabled": True,
        "openrouteservice_api_key": SecretStr(TEST_SECRET_KEY),
        "openrouteservice_timeout_seconds": 5.0,
        "openrouteservice_cache_ttl_seconds": 300,
    }
    vals.update(overrides)
    return Settings(**vals)


def _ors_json_success(distance_m: float = 281450.5, duration_s: float = 17120.2) -> dict[str, Any]:
    return {
        "routes": [
            {
                "summary": {"distance": distance_m, "duration": duration_s},
                # Simple valid encoded polyline (approx 2 points)
                "geometry": "_p~iF~ps|U_ulLnnqC",
            }
        ],
        "metadata": {"service": "routing", "query": {"profile": "driving-car"}},
    }


def _ors_geojson_success(distance_m: float = 14200.0, duration_s: float = 1520.0) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "summary": {"distance": distance_m, "duration": duration_s},
                },
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.2090, 28.6139], [75.7873, 26.9124]],
                },
            }
        ],
    }


@pytest.mark.asyncio
async def test_ors_unconfigured_without_api_key() -> None:
    provider = OpenRouteServiceTravelProvider(_settings(openrouteservice_api_key=SecretStr("")))
    try:
        assert not provider.is_configured()
        issues = provider.validate_configuration()
        assert any("OPENROUTESERVICE_API_KEY" in issue for issue in issues)
        outcome = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
        )
        assert outcome.status == "unavailable"
        assert outcome.metadata is None
        assert outcome.error_category == ProviderErrorCategory.NOT_CONFIGURED
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_ors_success_json_headers_lon_lat_ordering_and_attribution() -> None:
    captured_requests: list[tuple[str, str, dict[str, str], dict[str, Any]]] = []

    async def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((request.method, str(request.url), dict(request.headers), body))
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    provider = OpenRouteServiceTravelProvider(_settings(), client=client)
    try:
        outcome = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="New Delhi",
            destination="Jaipur",
        )
        assert outcome.status == "ok"
        assert outcome.metadata is not None
        meta = outcome.metadata
        assert meta.provider_id == "openrouteservice"
        assert meta.routing_profile == "driving-car"
        assert meta.estimated_distance == pytest.approx(281450.5)
        assert meta.distance_unit == "meters"
        assert meta.estimated_duration == pytest.approx(17120.2)
        assert meta.duration_unit == "seconds"
        assert meta.origin_coordinates == DELHI_COORDS
        assert meta.destination_coordinates == JAIPUR_COORDS
        assert len(meta.route_geometry) >= 2
        assert meta.freshness == FreshnessState.CURRENT.value
        assert meta.reliability == ReliabilityState.ESTIMATED.value
        assert meta.attribution == OPENROUTESERVICE_ATTRIBUTION
        assert any("traffic" in c.lower() for c in meta.caveats)

        assert len(captured_requests) == 1
        method, url, headers, body = captured_requests[0]
        assert method == "POST"
        assert url == "https://api.heigit.org/openrouteservice/v2/directions/driving-car"
        assert headers.get("authorization") == TEST_SECRET_KEY
        # Must use [longitude, latitude] ordering in request payload
        assert body["coordinates"] == [
            [DELHI_COORDS[1], DELHI_COORDS[0]],
            [JAIPUR_COORDS[1], JAIPUR_COORDS[0]],
        ]
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_ors_geojson_response_and_cache_collision_safety() -> None:
    calls = 0

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_ors_geojson_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    cache = OpenStreetMapCache(ttl_seconds=300, max_entries=16)
    provider = OpenRouteServiceTravelProvider(_settings(), cache=cache, client=client)
    try:
        o1 = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
        )
        assert o1.status == "ok"
        assert o1.metadata is not None
        assert o1.metadata.route_geometry == [
            (28.6139, 77.2090),
            (26.9124, 75.7873),
        ]
        # Identical request hits cache
        o2 = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
        )
        assert o2.status == "ok"
        assert calls == 1

        # Different profile does NOT collide in cache
        o3 = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
            profile="cycling-regular",
        )
        assert o3.status == "ok"
        assert calls == 2

        # Different coordinates do NOT collide in cache
        o4 = await provider.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
        )
        assert o4.status == "ok"
        assert calls == 3
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_ors_inflight_coalescing() -> None:
    calls = 0

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    provider = OpenRouteServiceTravelProvider(_settings(), client=client)
    try:
        r1, r2, r3 = await asyncio.gather(
            provider.compute_route(
                origin_coords=DELHI_COORDS,
                destination_coords=JAIPUR_COORDS,
                origin="Delhi",
                destination="Jaipur",
            ),
            provider.compute_route(
                origin_coords=DELHI_COORDS,
                destination_coords=JAIPUR_COORDS,
                origin="Delhi",
                destination="Jaipur",
            ),
            provider.compute_route(
                origin_coords=DELHI_COORDS,
                destination_coords=JAIPUR_COORDS,
                origin="Delhi",
                destination="Jaipur",
            ),
        )
        assert calls == 1
        assert r1.status == "ok"
        assert r2.status == "ok"
        assert r3.status == "ok"
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_ors_stale_cache_fallback_and_uncached_failures() -> None:
    mode = "ok"

    async def _handler(request: httpx.Request) -> httpx.Response:
        if mode == "503":
            return httpx.Response(503, text="Service unavailable")
        if mode == "timeout":
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    cache = OpenStreetMapCache(ttl_seconds=60, max_entries=8)
    provider = OpenRouteServiceTravelProvider(_settings(), cache=cache, client=client)
    try:
        first = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
        )
        assert first.status == "ok"

        # Expire active TTL entry -> upstream 503 serves stale fallback
        for entry in cache._entries.values():
            entry.expires_at = 0.0
        mode = "503"
        stale_outcome = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
            origin="Delhi",
            destination="Jaipur",
        )
        assert stale_outcome.status == "stale"
        assert stale_outcome.metadata is not None
        assert stale_outcome.metadata.freshness == FreshnessState.STALE.value
        assert any("stale" in c.lower() for c in stale_outcome.metadata.caveats)

        # Uncached failure must NOT be cached
        mode = "timeout"
        uncached_fail = await provider.compute_route(
            origin_coords=(28.4, 77.0),
            destination_coords=(27.1, 78.0),
            origin="Gurgaon",
            destination="Agra",
        )
        assert uncached_fail.status == "failed"
        assert uncached_fail.metadata is None
        assert uncached_fail.error_category == ProviderErrorCategory.TIMEOUT
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_ors_error_handling_and_secret_key_never_leaks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    scenario = "429"

    async def _handler(request: httpx.Request) -> httpx.Response:
        if scenario == "429":
            return httpx.Response(429, headers={"Retry-After": "45"}, text=f"key={TEST_SECRET_KEY}")
        if scenario == "403_quota":
            return httpx.Response(403, text="Quota exceeded for today")
        if scenario == "401":
            return httpx.Response(401, text="Unauthorized")
        if scenario == "400":
            return httpx.Response(400, json={"error": {"message": "Point not routable"}})
        if scenario == "bad_json":
            return httpx.Response(200, text="<html>oops</html>")
        if scenario == "empty_routes":
            return httpx.Response(200, json={"routes": []})
        if scenario == "missing_summary":
            return httpx.Response(200, json={"routes": [{"geometry": "_p~iF~ps|U_ulLnnqC"}]})
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    # 1. HTTP 429 rate limit
    p_rl = OpenRouteServiceTravelProvider(_settings(), client=client)
    try:
        r_rl = await p_rl.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
        )
        assert r_rl.status == "failed"
        assert r_rl.error_category == ProviderErrorCategory.RATE_LIMIT
        assert r_rl.retry_after == pytest.approx(45.0)
        # Immediate follow-up blocked locally without hitting network
        scenario = "ok"
        r_rl2 = await p_rl.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=(27.1, 78.0),
        )
        assert r_rl2.status == "failed"
        assert r_rl2.error_category == ProviderErrorCategory.RATE_LIMIT
    finally:
        await p_rl.aclose()

    # 2. HTTP 403 quota exhausted -> QUOTA cooldown blocks further requests
    scenario = "403_quota"
    p_q = OpenRouteServiceTravelProvider(_settings(), client=client)
    try:
        r_q = await p_q.compute_route(origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS)
        assert r_q.status == "failed"
        assert r_q.error_category == ProviderErrorCategory.QUOTA
    finally:
        await p_q.aclose()

    # 3. Malformed payloads / 401 / 400
    for sc, expected_cat in (
        ("401", ProviderErrorCategory.AUTH),
        ("400", ProviderErrorCategory.INVALID_RESPONSE),
        ("bad_json", ProviderErrorCategory.INVALID_RESPONSE),
        ("empty_routes", ProviderErrorCategory.INVALID_RESPONSE),
        ("missing_summary", ProviderErrorCategory.INVALID_RESPONSE),
    ):
        scenario = sc
        p = OpenRouteServiceTravelProvider(_settings(), client=client)
        try:
            res = await p.compute_route(
                origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS
            )
            assert res.status == "failed"
            assert res.error_category == expected_cat
            serialized = json.dumps(res.model_dump(mode="json"))
            assert TEST_SECRET_KEY not in serialized
        finally:
            await p.aclose()

    # Secret API key MUST NEVER appear in logs
    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert TEST_SECRET_KEY not in all_logs


@pytest.mark.asyncio
async def test_ors_ratelimit_headers_and_local_limits() -> None:
    calls = 0

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        reset_epoch = str(int(datetime.now(UTC).timestamp()) + 120)
        return httpx.Response(
            200,
            json=_ors_json_success(),
            headers={"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": reset_epoch},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    provider = OpenRouteServiceTravelProvider(
        _settings(openrouteservice_per_minute_limit=10, openrouteservice_daily_limit=10),
        client=client,
    )
    try:
        r1 = await provider.compute_route(
            origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS
        )
        assert r1.status == "ok"
        assert calls == 1

        # Second call with different coords triggers header cooldown without making HTTP call
        r2 = await provider.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=(27.1, 78.0),
        )
        assert r2.status == "failed"
        assert r2.error_category == ProviderErrorCategory.RATE_LIMIT
        assert calls == 1
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_ors_endpoint_migration_normalization_and_legacy_rejection() -> None:
    urls_seen: list[str] = []

    async def _handler(request: httpx.Request) -> httpx.Response:
        urls_seen.append(str(request.url))
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    try:
        # 1. Root HeiGIT URL & trailing slashes normalize cleanly without duplicate path segments
        for raw_base, expected_url in (
            (
                "https://api.heigit.org",
                "https://api.heigit.org/openrouteservice/v2/directions/driving-car",
            ),
            (
                "https://api.heigit.org/",
                "https://api.heigit.org/openrouteservice/v2/directions/driving-car",
            ),
            (
                "https://api.heigit.org/openrouteservice/",
                "https://api.heigit.org/openrouteservice/v2/directions/driving-car",
            ),
            (
                "https://custom-ors.example/routing/",
                "https://custom-ors.example/routing/v2/directions/driving-car",
            ),
        ):
            urls_seen.clear()
            p = OpenRouteServiceTravelProvider(
                _settings(openrouteservice_base_url=raw_base, openrouteservice_cache_ttl_seconds=0),
                client=client,
            )
            try:
                assert p.is_configured()
                res = await p.compute_route(
                    origin_coords=DELHI_COORDS,
                    destination_coords=JAIPUR_COORDS,
                )
                assert res.status == "ok"
                assert urls_seen == [expected_url]
            finally:
                await p.aclose()

        # 2. Legacy removed hostname api.openrouteservice.org is rejected with migration guidance
        urls_seen.clear()
        legacy = OpenRouteServiceTravelProvider(
            _settings(openrouteservice_base_url="https://api.openrouteservice.org"),
            client=client,
        )
        try:
            assert not legacy.is_configured()
            issues = legacy.validate_configuration()
            assert any("api.openrouteservice.org" in i and "api.heigit.org" in i for i in issues)
            out = await legacy.compute_route(
                origin_coords=DELHI_COORDS,
                destination_coords=JAIPUR_COORDS,
            )
            assert out.status == "unavailable"
            assert out.error_category == ProviderErrorCategory.NOT_CONFIGURED
            assert urls_seen == []
        finally:
            await legacy.aclose()
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_ors_daily_quota_rolling_24h_cooldown_stale_cache_and_independent_instances(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    mode = "ok"
    fake_mono = 10_000.0

    import planmytravel.ai.research.providers.openrouteservice as ors_mod

    monkeypatch.setattr(ors_mod.time, "monotonic", lambda: fake_mono)

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if mode == "403_quota":
            return httpx.Response(
                403,
                json={"error": {"code": 403, "message": "Quota exceeded for this API key"}},
                headers={"X-RateLimit-Reset": "not-a-number"},
            )
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    cache = OpenStreetMapCache(ttl_seconds=60, max_entries=16)
    provider_a = OpenRouteServiceTravelProvider(
        _settings(openrouteservice_daily_limit=5, openrouteservice_per_minute_limit=100),
        cache=cache,
        client=client,
    )
    provider_b = OpenRouteServiceTravelProvider(
        _settings(openrouteservice_daily_limit=5, openrouteservice_per_minute_limit=100),
        client=client,
    )
    try:
        # 1. Seed cache then expire TTL so stale fallback is available during quota exhaustion
        r1 = await provider_a.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
        )
        assert r1.status == "ok"
        assert calls == 1
        for entry in cache._entries.values():
            entry.expires_at = fake_mono - 1.0

        # 2. Explicit 403 quota exhaustion with malformed reset header activates cooldown
        mode = "403_quota"
        stale_res = await provider_a.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=JAIPUR_COORDS,
        )
        assert stale_res.status == "stale"
        assert stale_res.metadata is not None
        assert stale_res.metadata.freshness == FreshnessState.STALE.value
        assert calls == 2

        # 3. Uncached corridor during active quota cooldown does NOT call upstream API
        mode = "ok"
        blocked = await provider_a.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=(27.1, 78.0),
        )
        assert blocked.status == "failed"
        assert blocked.error_category == ProviderErrorCategory.QUOTA
        assert blocked.retry_after is not None
        assert blocked.retry_after >= 3599.0
        assert calls == 2

        # 4. Independent instance has its own process-local tracker (does not share quota state)
        indep = await provider_b.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=(27.1, 78.0),
        )
        assert indep.status == "ok"
        assert calls == 3

        # 5. Advancing monotonic time by < 24h does NOT reset cooldown prematurely;
        #    advancing past the conservative cooldown allows requests again
        fake_mono += 1800.0
        still_blocked = await provider_a.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=(27.1, 78.0),
        )
        assert still_blocked.status == "failed"
        assert still_blocked.error_category == ProviderErrorCategory.QUOTA
        assert calls == 3

        fake_mono += 1900.0
        recovered = await provider_a.compute_route(
            origin_coords=(28.5, 77.1),
            destination_coords=(27.1, 78.0),
        )
        assert recovered.status == "ok"
        assert calls == 4
    finally:
        await provider_a.aclose()
        await provider_b.aclose()
        await client.aclose()


@pytest.mark.asyncio
async def test_ors_403_classification_and_malformed_or_relative_rate_headers() -> None:
    calls = 0
    scenario = "403_invalid_key"

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if scenario == "403_invalid_key":
            return httpx.Response(
                403,
                json={"error": {"message": "Invalid API key provided"}},
            )
        if scenario == "403_other":
            return httpx.Response(
                403,
                json={"error": {"message": "Access forbidden for this profile"}},
            )
        if scenario == "429_daily_quota":
            return httpx.Response(
                429,
                json={"error": {"message": "Daily quota exceeded"}},
                headers={"RETRY-AFTER": "120"},
            )
        if scenario == "rel_reset":
            return httpx.Response(
                200,
                json=_ors_json_success(),
                headers={"x-ratelimit-remaining": "0", "X-RateLimit-Reset": "90"},
            )
        if scenario == "bad_headers":
            return httpx.Response(
                200,
                json=_ors_json_success(),
                headers={"x-ratelimit-remaining": "0", "X-RateLimit-Reset": "NaN"},
            )
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    try:
        # 1. 403 invalid key -> AUTH (does NOT trigger quota cooldown)
        p_key = OpenRouteServiceTravelProvider(_settings(), client=client)
        r_key = await p_key.compute_route(
            origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS
        )
        assert r_key.status == "failed"
        assert r_key.error_category == ProviderErrorCategory.AUTH
        await p_key.aclose()

        # 2. 403 other authorization failure -> AUTH (not QUOTA)
        scenario = "403_other"
        p_auth = OpenRouteServiceTravelProvider(_settings(), client=client)
        r_auth = await p_auth.compute_route(
            origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS
        )
        assert r_auth.status == "failed"
        assert r_auth.error_category == ProviderErrorCategory.AUTH
        await p_auth.aclose()

        # 3. 429 explicitly reporting daily quota -> QUOTA cooldown
        scenario = "429_daily_quota"
        p_dq = OpenRouteServiceTravelProvider(_settings(), client=client)
        r_dq = await p_dq.compute_route(
            origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS
        )
        assert r_dq.status == "failed"
        assert r_dq.error_category == ProviderErrorCategory.QUOTA
        assert r_dq.retry_after == pytest.approx(120.0)
        await p_dq.aclose()

        # 4. Relative seconds X-RateLimit-Reset + case-insensitive headers
        scenario = "rel_reset"
        calls = 0
        p_rel = OpenRouteServiceTravelProvider(_settings(), client=client)
        assert (
            await p_rel.compute_route(origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS)
        ).status == "ok"
        r_rel2 = await p_rel.compute_route(
            origin_coords=(28.5, 77.1), destination_coords=(27.1, 78.0)
        )
        assert r_rel2.status == "failed"
        assert r_rel2.error_category == ProviderErrorCategory.RATE_LIMIT
        assert r_rel2.retry_after is not None and 85.0 <= r_rel2.retry_after <= 90.0
        assert calls == 1
        await p_rel.aclose()

        # 5. Malformed X-RateLimit-Reset with remaining=0 falls back safely to 60s window cooldown
        scenario = "bad_headers"
        calls = 0
        p_bad = OpenRouteServiceTravelProvider(_settings(), client=client)
        assert (
            await p_bad.compute_route(origin_coords=DELHI_COORDS, destination_coords=JAIPUR_COORDS)
        ).status == "ok"
        r_bad2 = await p_bad.compute_route(
            origin_coords=(28.5, 77.1), destination_coords=(27.1, 78.0)
        )
        assert r_bad2.status == "failed"
        assert r_bad2.error_category == ProviderErrorCategory.RATE_LIMIT
        assert r_bad2.retry_after is not None and 55.0 <= r_bad2.retry_after <= 60.0
        assert calls == 1
        await p_bad.aclose()
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_ors_rejects_invalid_coordinates_and_excessive_distance() -> None:
    calls = 0

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_ors_json_success())

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    provider = OpenRouteServiceTravelProvider(_settings(), client=client)
    try:
        # Null island rejected before HTTP call
        null_res = await provider.compute_route(
            origin_coords=(0.0, 0.0),
            destination_coords=JAIPUR_COORDS,
        )
        assert null_res.status == "unavailable"
        assert calls == 0

        # Distance > 6,000 km (Delhi -> New York) rejected before HTTP call
        long_res = await provider.compute_route(
            origin_coords=DELHI_COORDS,
            destination_coords=(40.7128, -74.0060),
        )
        assert long_res.status == "unavailable"
        assert any(str(int(OPENROUTESERVICE_MAX_ROUTE_DISTANCE_KM)) in w for w in long_res.warnings)
        assert calls == 0

        # Unsupported travel category rejected by fetch()
        with pytest.raises(ProviderFailure) as exc_info:
            await provider.fetch(
                ProviderRequest(category=ProviderCategory.FLIGHTS, destination="Jaipur")
            )
        assert exc_info.value.category == ProviderErrorCategory.UNSUPPORTED_CATEGORY
        assert calls == 0
    finally:
        await provider.aclose()


def test_ors_never_overrides_task_1_6_1_evidence_validation() -> None:
    now = datetime.now(UTC)
    src = ResearchSource(
        id="s1",
        title="Unrelated general blog",
        url="https://example.com/blog",
        domain="example.com",
        category=SourceCategory.GUIDE,
        verification=VerificationStatus.ESTIMATED,
        retrieved_at=now,
        section="transportation",
    )
    ors_meta = RoadRoutingMetadata(
        provider_id="openrouteservice",
        routing_profile="driving-car",
        origin="New Delhi",
        destination="Jaipur",
        origin_coordinates=DELHI_COORDS,
        destination_coordinates=JAIPUR_COORDS,
        estimated_distance=281000.0,
        estimated_duration=17100.0,
        retrieved_at=now,
        freshness=FreshnessState.CURRENT.value,
        reliability=ReliabilityState.ESTIMATED.value,
        attribution=OPENROUTESERVICE_ATTRIBUTION,
    )
    route, removed = validate_and_normalize_route(
        TransportRouteOption(
            mode="Bus",
            departure_location="New Delhi",
            arrival_location="Jaipur",
            operator="Invented Express Bus",
            departure_time="08:00",
            arrival_time="13:00",
            price_amount=950.0,
            price_currency="INR",
            schedule_status=ScheduleStatus.VERIFIED,
            source_ids=["s1"],
        ),
        default_origin="New Delhi",
        default_destination="Jaipur",
        source_map={"s1": src},
        evidence=[{"url": src.url, "content": "A travel blog post with no route schedule."}],
        now=now,
        road_routes={("new delhi", "jaipur"): ors_meta},
    )
    assert not removed
    assert route is not None
    # Road routing attaches cleanly while Task 1.6.1 safeguards stay strict
    assert route.road_routing is not None
    assert route.road_routing.estimated_distance == pytest.approx(281000.0)
    assert route.feasibility_status == FeasibilityStatus.FEASIBLE
    assert route.route_support_status == RouteSupportStatus.UNVERIFIED
    assert route.schedule_status == ScheduleStatus.UNAVAILABLE
    assert route.price_status == BookingPriceStatus.UNAVAILABLE
    assert route.price_amount is None
    assert route.operator is None
    assert route.confidence_status == DataConfidence.UNKNOWN


@pytest_asyncio.fixture
async def ors_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


class _StubWeb:
    name = "tavily_stub"

    def validate_configuration(self) -> list[str]:
        return []

    async def search(
        self,
        *,
        query: str,
        max_results: int = 5,
        search_depth: str | None = None,
    ) -> WebSearchResponse:
        return WebSearchResponse(
            query=query,
            provider="tavily",
            results=[
                WebResult(
                    title="Delhi to Jaipur Road Info",
                    url="https://en.wikivoyage.org/wiki/Jaipur",
                    content="NH48 connects New Delhi and Jaipur.",
                    score=0.8,
                )
            ],
            retrieved_at=datetime.now(UTC),
        )

    async def aclose(self) -> None:
        return None


class _StubDraftLLM:
    name = "groq"
    model = "openai/gpt-oss-120b"

    def __init__(self, routes: list[TransportRouteOption]) -> None:
        self._routes = routes

    def validate_configuration(self) -> list[str]:
        return []

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        if kwargs.get("operation") == "research_pricing_recovery":
            return LLMCompletion(
                data={"budget": {"currency": "INR", "total_estimate": 25000, "breakdown": []}},
                provider=self.name,
                model=self.model,
            )
        if kwargs.get("operation") == "research_category_transportation":
            tp = Transportation(
                overview="Road, rail, and flight connections.",
                routes=self._routes,
            )
            return LLMCompletion(
                data={"transportation": tp.model_dump(mode="json"), "source_usage": []},
                provider=self.name,
                model=self.model,
            )
        draft = make_draft(
            destination="Jaipur",
            transportation=Transportation(
                overview="Road, rail, and flight connections.",
                routes=self._routes,
            ),
        )
        return LLMCompletion(
            data=draft.model_dump(mode="json"),
            provider=self.name,
            model=self.model,
        )

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_executor_attaches_ors_only_to_road_and_handles_missing_coords_and_errors(
    ors_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ors_requests: list[dict[str, Any]] = []
    fail_ors = False

    async def _ors_handler(request: httpx.Request) -> httpx.Response:
        ors_requests.append(json.loads(request.content.decode("utf-8")))
        if fail_ors:
            return httpx.Response(503, text="ORS temporary outage")
        return httpx.Response(200, json=_ors_json_success())

    async def _osm_handler(request: httpx.Request) -> httpx.Response:
        # Provide exact coordinates for New Delhi and Jaipur ONLY (not "Mystery Village")
        return httpx.Response(
            200,
            json={
                "version": 0.6,
                "elements": [
                    {
                        "type": "node",
                        "id": 1001,
                        "lat": DELHI_COORDS[0],
                        "lon": DELHI_COORDS[1],
                        "tags": {"place": "city", "name": "New Delhi"},
                    },
                    {
                        "type": "node",
                        "id": 1002,
                        "lat": JAIPUR_COORDS[0],
                        "lon": JAIPUR_COORDS[1],
                        "tags": {"place": "city", "name": "Jaipur"},
                    },
                ],
            },
        )

    ors_client = httpx.AsyncClient(transport=httpx.MockTransport(_ors_handler))
    osm_client = httpx.AsyncClient(transport=httpx.MockTransport(_osm_handler))
    req = TripRequirements(
        departure_location="New Delhi",
        destination="Jaipur",
        duration_days=3,
        travellers=1,
    )

    try:
        # 1. Mixed routes: Car (ROAD), Train (RAIL), Flight (AIR), Multimodal (Train + Road),
        #    plus an unresolvable ROAD origin ("Mystery Village") that MUST skip ORS.
        async with ors_session_factory() as session:
            trip = Trip(
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=req.model_dump(mode="json"),
            )
            session.add(trip)
            await session.flush()
            job = await ResearchJobRepository(session).create(trip_id=trip.id, max_attempts=2)
            await session.commit()
            job_id = job.id

        routes = [
            TransportRouteOption(
                mode="Car",
                departure_location="New Delhi",
                arrival_location="Jaipur",
            ),
            TransportRouteOption(
                mode="Train",
                departure_location="New Delhi",
                arrival_location="Jaipur",
            ),
            TransportRouteOption(
                mode="Flight",
                departure_location="New Delhi",
                arrival_location="Jaipur",
            ),
            TransportRouteOption(
                mode="Car",
                departure_location="Mystery Village",
                arrival_location="Jaipur",
            ),
            TransportRouteOption(
                mode="Multimodal",
                departure_location="New Delhi",
                arrival_location="Jaipur",
                segments=[
                    TransportSegment(mode="Flight", origin="New Delhi", destination="Jaipur"),
                    TransportSegment(mode="Taxi", origin="New Delhi", destination="Jaipur"),
                ],
            ),
        ]

        ors_provider = OpenRouteServiceTravelProvider(
            _settings(openrouteservice_cache_ttl_seconds=0),
            client=ors_client,
        )
        osm_provider = OpenStreetMapTravelProvider(
            _settings(openstreetmap_enabled=True, openstreetmap_cache_ttl_seconds=0),
            client=osm_client,
        )
        executor = ResearchExecutor(
            session_factory=ors_session_factory,
            settings=_settings(openstreetmap_enabled=True),
            web=_StubWeb(),
            llm=_StubDraftLLM(routes),
            providers=[ors_provider, osm_provider],
        )
        result = await executor.run(job_id, req)
        await executor.aclose()

        # Only ONE ORS call made (deduplicated across Car + Taxi multimodal segment;
        # Train/Flight skipped; Mystery Village skipped due to missing coords)
        assert len(ors_requests) == 1

        by_mode = [(r.mode.lower(), r) for r in result.transportation.routes]
        car_route = next(
            r for m, r in by_mode if m == "car" and r.departure_location == "New Delhi"
        )
        train_route = next(r for m, r in by_mode if m == "train")
        flight_route = next(r for m, r in by_mode if m == "flight")
        unresolved_route = next(
            r for m, r in by_mode if m == "car" and r.departure_location == "Mystery Village"
        )
        mm_route = next(r for m, r in by_mode if m == "multimodal")

        assert car_route.road_routing is not None
        assert car_route.road_routing.estimated_distance == pytest.approx(281450.5)
        assert car_route.route_support_status == RouteSupportStatus.UNVERIFIED
        assert train_route.road_routing is None
        assert flight_route.road_routing is None
        assert unresolved_route.road_routing is None
        assert mm_route.road_routing is None
        assert mm_route.segments[0].road_routing is None  # Flight segment
        assert mm_route.segments[1].road_routing is not None  # Taxi/Road segment

        # 2. ORS upstream failure does NOT crash research
        fail_ors = True
        async with ors_session_factory() as session:
            trip2 = Trip(
                guest_session_id=uuid.uuid4(),
                status=TripStatus.READY_FOR_RESEARCH,
                requirements=req.model_dump(mode="json"),
            )
            session.add(trip2)
            await session.flush()
            job2 = await ResearchJobRepository(session).create(trip_id=trip2.id, max_attempts=2)
            await session.commit()
            job2_id = job2.id

        executor2 = ResearchExecutor(
            session_factory=ors_session_factory,
            settings=_settings(openstreetmap_enabled=True),
            web=_StubWeb(),
            llm=_StubDraftLLM(
                [
                    TransportRouteOption(
                        mode="Car",
                        departure_location="New Delhi",
                        arrival_location="Jaipur",
                    )
                ]
            ),
            providers=[
                OpenRouteServiceTravelProvider(
                    _settings(openrouteservice_cache_ttl_seconds=0),
                    client=ors_client,
                ),
                OpenStreetMapTravelProvider(
                    _settings(openstreetmap_enabled=True, openstreetmap_cache_ttl_seconds=0),
                    client=osm_client,
                ),
            ],
        )
        res2 = await executor2.run(job2_id, req)
        await executor2.aclose()
        assert res2.transportation.routes
        assert all(r.road_routing is None for r in res2.transportation.routes)

        # 3. Category retry ("transportation") also attaches ORS road routing cleanly
        fail_ors = False
        ors_requests.clear()
        executor3 = ResearchExecutor(
            session_factory=ors_session_factory,
            settings=_settings(openstreetmap_enabled=True),
            web=_StubWeb(),
            llm=_StubDraftLLM(
                [
                    TransportRouteOption(
                        mode="Car",
                        departure_location="New Delhi",
                        arrival_location="Jaipur",
                    )
                ]
            ),
            providers=[
                OpenRouteServiceTravelProvider(
                    _settings(openrouteservice_cache_ttl_seconds=0),
                    client=ors_client,
                ),
                OpenStreetMapTravelProvider(
                    _settings(openstreetmap_enabled=True, openstreetmap_cache_ttl_seconds=0),
                    client=osm_client,
                ),
            ],
        )
        retry_res = await executor3.run(
            job2_id,
            req,
            run_type="category_retry",
            target_category="transportation",
            active_content=res2,
        )
        await executor3.aclose()
        assert len(ors_requests) == 1
        car_retry = next(r for r in retry_res.transportation.routes if r.mode.lower() == "car")
        assert car_retry.road_routing is not None
        assert car_retry.road_routing.estimated_distance == pytest.approx(281450.5)
    finally:
        await ors_client.aclose()
        await osm_client.aclose()
