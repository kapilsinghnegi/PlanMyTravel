"""OpenStreetMap / Overpass API POI and geographic verification adapter.

Retrieves structured Points of Interest (accommodation, attractions, food, and
transport locations) via the Overpass API using bounded destination queries.
OpenStreetMap is community-maintained geographic data (ODbL); results are
always classified conservatively as ``ReliabilityState.ESTIMATED`` and never
treated as live inventory, availability, or pricing.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from planmytravel.ai.llm.errors import parse_duration
from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
)
from planmytravel.ai.research.providers.osm_ferry import (
    FerryTopologyAssessment,
    build_ferry_overpass_query,
    match_ferry_topology,
    parse_ferry_elements,
)
from planmytravel.ai.research.providers.reliability import (
    FreshnessState,
    ReliabilityState,
    evaluate_freshness,
)
from planmytravel.ai.research.sources import normalize_url
from planmytravel.core.config import Settings
from planmytravel.planning.geo.hierarchy import (
    parse_destination_location,
    sanitize_coordinates,
)
from planmytravel.schemas.evidence import EvidenceSourceType

logger = logging.getLogger(__name__)

OSM_LICENSE = "ODbL (OpenStreetMap contributors)"
OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"

_MAX_BBOX_SPAN_DEGREES = 2.0
_VALID_ELEMENT_TYPES = frozenset({"node", "way", "relation"})

_ACCOMMODATION_VALUES = (
    "hotel",
    "hostel",
    "guest_house",
    "motel",
    "apartment",
    "chalet",
    "resort",
)
_ATTRACTION_TOURISM_VALUES = (
    "attraction",
    "museum",
    "artwork",
    "viewpoint",
    "gallery",
    "theme_park",
    "zoo",
)
_FOOD_AMENITY_VALUES = (
    "restaurant",
    "cafe",
    "fast_food",
    "food_court",
    "bakery",
)
_LOCAL_TRANSPORT_RAILWAY = ("station", "halt", "tram_stop", "subway_entrance")
_LOCAL_TRANSPORT_AMENITY = ("bus_station", "ferry_terminal")
_INTERCITY_AMENITY = ("bus_station", "ferry_terminal")

# Maintainable mapping from ProviderCategory -> compact Overpass selector expressions.
# Selectors are formatted with ``{geo_filter}`` before union assembly.
OSM_CATEGORY_TAG_FILTERS: dict[ProviderCategory, tuple[str, ...]] = {
    ProviderCategory.ACCOMMODATION: (
        f'nwr["tourism"~"^({"|".join(_ACCOMMODATION_VALUES)})$"]{{geo_filter}};',
    ),
    ProviderCategory.ATTRACTIONS: (
        f'nwr["tourism"~"^({"|".join(_ATTRACTION_TOURISM_VALUES)})$"]{{geo_filter}};',
        'nwr["historic"]{geo_filter};',
        'nwr["leisure"~"^(park|garden)$"]{geo_filter};',
    ),
    ProviderCategory.RESTAURANTS: (
        f'nwr["amenity"~"^({"|".join(_FOOD_AMENITY_VALUES)})$"]{{geo_filter}};',
    ),
    ProviderCategory.LOCAL_TRANSPORT: (
        f'nwr["railway"~"^({"|".join(_LOCAL_TRANSPORT_RAILWAY)})$"]{{geo_filter}};',
        f'nwr["amenity"~"^({"|".join(_LOCAL_TRANSPORT_AMENITY)})$"]{{geo_filter}};',
        'nwr["public_transport"="station"]{geo_filter};',
    ),
    ProviderCategory.INTERCITY_TRANSPORT: (
        'nwr["railway"="station"]{geo_filter};',
        f'nwr["amenity"~"^({"|".join(_INTERCITY_AMENITY)})$"]{{geo_filter}};',
        'nwr["aeroway"="aerodrome"]{geo_filter};',
    ),
}
OSM_CATEGORY_TAG_FILTERS[ProviderCategory.DESTINATION] = (
    (
        f'nwr["tourism"~"^({"|".join(_ATTRACTION_TOURISM_VALUES + _ACCOMMODATION_VALUES)})$"]'
        "{geo_filter};"
    ),
    'nwr["historic"]{geo_filter};',
    f'nwr["amenity"~"^({"|".join(_FOOD_AMENITY_VALUES + _INTERCITY_AMENITY)})$"]{{geo_filter}};',
    'nwr["railway"="station"]{geo_filter};',
    'nwr["aeroway"="aerodrome"]{geo_filter};',
)
OSM_CATEGORY_TAG_FILTERS[ProviderCategory.GENERAL] = OSM_CATEGORY_TAG_FILTERS[
    ProviderCategory.DESTINATION
]

_PRESERVED_TAG_KEYS: tuple[str, ...] = (
    "tourism",
    "historic",
    "amenity",
    "leisure",
    "railway",
    "aeroway",
    "public_transport",
    "cuisine",
    "opening_hours",
    "website",
    "contact:website",
    "phone",
    "contact:phone",
    "email",
    "contact:email",
    "description",
    "wikidata",
    "wikipedia",
)


@dataclass(frozen=True, slots=True)
class OverpassQuerySpec:
    """Resolved bounded Overpass QL query and area key for caching."""

    query: str
    area_key: str
    boundary_mode: str  # "bbox" | "around" | "admin_area"


@dataclass
class _CacheEntry:
    result: ProviderResult
    expires_at: float


class OpenStreetMapCache:
    """Bounded in-memory TTL+LRU cache for successful Overpass responses."""

    def __init__(self, *, ttl_seconds: int = 86_400, max_entries: int = 256) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._stale_entries: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str) -> ProviderResult | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.monotonic():
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry.result

    def get_stale(self, key: str) -> Any | None:
        """Return the last valid cached value even after TTL expiry (for refresh fallback)."""
        val = self._stale_entries.get(key)
        if val is not None:
            self._stale_entries.move_to_end(key)
        return val

    def set(self, key: str, result: Any) -> None:
        if self.ttl_seconds <= 0:
            return
        self._entries[key] = _CacheEntry(
            result=result,
            expires_at=time.monotonic() + self.ttl_seconds,
        )
        self._entries.move_to_end(key)
        self._stale_entries[key] = result
        self._stale_entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
        while len(self._stale_entries) > self.max_entries:
            self._stale_entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()
        self._stale_entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


def _escape_overpass_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').strip()


def _parse_bbox(raw: Any) -> tuple[float, float, float, float] | None:
    """Validate an explicit (south, west, north, east) bounding box."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        vals = (raw.get("south"), raw.get("west"), raw.get("north"), raw.get("east"))
    elif isinstance(raw, (list, tuple)) and len(raw) == 4:
        vals = tuple(raw)
    else:
        return None

    nums: list[float] = []
    for item in vals:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return None
        val = float(item)
        if not math.isfinite(val):
            return None
        nums.append(val)

    south, west, north, east = nums
    if not (-90.0 <= south < north <= 90.0 and -180.0 <= west < east <= 180.0):
        return None
    if (north - south) > _MAX_BBOX_SPAN_DEGREES or (east - west) > _MAX_BBOX_SPAN_DEGREES:
        return None
    return round(south, 5), round(west, 5), round(north, 5), round(east, 5)


def build_overpass_query(
    request: ProviderRequest,
    *,
    max_results: int,
    timeout_seconds: float,
    default_radius_meters: int = 5000,
) -> OverpassQuerySpec | None:
    """Build a bounded Overpass QL query or return None if destination lacks safe scope."""
    selectors = OSM_CATEGORY_TAG_FILTERS.get(request.category)
    if not selectors:
        return None

    meta = request.metadata or {}
    bbox = _parse_bbox(meta.get("bbox"))
    anchor_lat, anchor_lon, _, _ = sanitize_coordinates(
        meta.get("latitude") if meta.get("latitude") is not None else meta.get("anchor_lat"),
        meta.get("longitude") if meta.get("longitude") is not None else meta.get("anchor_lon"),
        reject_null_island=True,
    )

    timeout_int = max(5, min(60, math.ceil(timeout_seconds)))
    limit = max(1, min(200, int(max_results)))
    preamble = f"[out:json][timeout:{timeout_int}];"

    if bbox is not None:
        s, w, n, e = bbox
        geo_filter = f"({s},{w},{n},{e})"
        union = "\n  ".join(sel.format(geo_filter=geo_filter) for sel in selectors)
        query = f"{preamble}\n(\n  {union}\n);\nout center tags qt {limit};"
        return OverpassQuerySpec(
            query=query,
            area_key=f"bbox:{s},{w},{n},{e}",
            boundary_mode="bbox",
        )

    if anchor_lat is not None and anchor_lon is not None:
        raw_radius = meta.get("radius_meters")
        radius = (
            int(raw_radius)
            if isinstance(raw_radius, (int, float)) and not isinstance(raw_radius, bool)
            else default_radius_meters
        )
        radius = max(500, min(25_000, radius))
        lat_r = round(anchor_lat, 5)
        lon_r = round(anchor_lon, 5)
        geo_filter = f"(around:{radius},{lat_r},{lon_r})"
        union = "\n  ".join(sel.format(geo_filter=geo_filter) for sel in selectors)
        query = f"{preamble}\n(\n  {union}\n);\nout center tags qt {limit};"
        return OverpassQuerySpec(
            query=query,
            area_key=f"around:{radius}:{lat_r},{lon_r}",
            boundary_mode="around",
        )

    # Without explicit coordinates or bbox, accept only city/locality/venue destinations
    # resolved by geographic hierarchy rules; never query an entire country or broad region.
    loc = parse_destination_location(request.destination)
    if loc is None or loc.location_type in ("country", "region"):
        return None

    city_name = _escape_overpass_string(loc.city or loc.locality or loc.name)
    if not city_name:
        return None

    area_def = (
        f'area["name"="{city_name}"]["boundary"="administrative"]'
        '["admin_level"~"^(6|7|8|9|10)$"]->.searchArea;'
    )
    union = "\n  ".join(sel.format(geo_filter="(area.searchArea)") for sel in selectors)
    query = f"{preamble}\n{area_def}\n(\n  {union}\n);\nout center tags qt {limit};"
    cc = (loc.country_code or "").lower()
    return OverpassQuerySpec(
        query=query,
        area_key=f"area:{cc}:{re.sub(r'\\s+', '_', city_name.lower())}",
        boundary_mode="admin_area",
    )


def _extract_address(tags: dict[str, Any]) -> tuple[str | None, dict[str, str]]:
    """Extract normalized partial/full ``addr:*`` fields without inventing missing parts."""
    parts_map: dict[str, str] = {}
    for key, label in (
        ("addr:housenumber", "housenumber"),
        ("addr:street", "street"),
        ("addr:suburb", "suburb"),
        ("addr:neighbourhood", "neighbourhood"),
        ("addr:city", "city"),
        ("addr:town", "town"),
        ("addr:village", "village"),
        ("addr:postcode", "postcode"),
        ("addr:country", "country"),
    ):
        val = str(tags.get(key) or "").strip()
        if val:
            parts_map[label] = val

    full = str(tags.get("addr:full") or "").strip()
    if full:
        return full[:300], parts_map

    street_line = " ".join(p for p in (parts_map.get("housenumber"), parts_map.get("street")) if p)
    locality = parts_map.get("suburb") or parts_map.get("neighbourhood")
    city = parts_map.get("city") or parts_map.get("town") or parts_map.get("village")
    ordered = [
        p
        for p in (street_line, locality, city, parts_map.get("postcode"), parts_map.get("country"))
        if p
    ]
    formatted = ", ".join(ordered)[:300] if ordered else None
    return formatted, parts_map


def _classify_osm_element(
    tags: dict[str, Any],
) -> tuple[ProviderCategory, str, str, str | None]:
    """Classify OSM tags into (ProviderCategory, osm_category, osm_subtype, accommodation_type)."""
    tourism = str(tags.get("tourism") or "").strip().lower()
    historic = str(tags.get("historic") or "").strip().lower()
    amenity = str(tags.get("amenity") or "").strip().lower()
    leisure = str(tags.get("leisure") or "").strip().lower()
    railway = str(tags.get("railway") or "").strip().lower()
    aeroway = str(tags.get("aeroway") or "").strip().lower()
    pub_trans = str(tags.get("public_transport") or "").strip().lower()

    if tourism in _ACCOMMODATION_VALUES:
        acc_label = tourism.replace("_", " ").title()
        return ProviderCategory.ACCOMMODATION, "tourism", tourism, acc_label
    if amenity in _FOOD_AMENITY_VALUES:
        return ProviderCategory.RESTAURANTS, "amenity", amenity, None
    if tourism in _ATTRACTION_TOURISM_VALUES:
        return ProviderCategory.ATTRACTIONS, "tourism", tourism, None
    if historic:
        return ProviderCategory.ATTRACTIONS, "historic", historic, None
    if leisure in {"park", "garden"}:
        return ProviderCategory.ATTRACTIONS, "leisure", leisure, None
    if aeroway == "aerodrome" or amenity == "ferry_terminal":
        key = "aeroway" if aeroway else "amenity"
        sub = aeroway or amenity
        return ProviderCategory.INTERCITY_TRANSPORT, key, sub, None
    if railway in _LOCAL_TRANSPORT_RAILWAY or amenity == "bus_station" or pub_trans == "station":
        if railway:
            return ProviderCategory.LOCAL_TRANSPORT, "railway", railway, None
        if amenity:
            return ProviderCategory.LOCAL_TRANSPORT, "amenity", amenity, None
        return ProviderCategory.LOCAL_TRANSPORT, "public_transport", pub_trans, None
    return ProviderCategory.GENERAL, "osm", "poi", None


def normalize_osm_element(
    element: dict[str, Any],
    *,
    retrieved_at: datetime,
    freshness: FreshnessState,
) -> ProviderItem | None:
    """Normalize a single Overpass ``node``, ``way``, or ``relation`` into ``ProviderItem``."""
    el_type = str(element.get("type") or "").strip().lower()
    if el_type not in _VALID_ELEMENT_TYPES:
        return None
    raw_id = element.get("id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
        return None

    tags = element.get("tags")
    if not isinstance(tags, dict):
        return None

    raw_name = str(tags.get("name") or tags.get("name:en") or "").strip()
    if not raw_name:
        return None
    name_en = str(tags.get("name:en") or "").strip() or None

    # Nodes carry direct coordinates; ways/relations use Overpass-provided center.
    raw_lat: Any = None
    raw_lon: Any = None
    if el_type == "node":
        raw_lat = element.get("lat")
        raw_lon = element.get("lon")
    else:
        center = element.get("center")
        if isinstance(center, dict):
            raw_lat = center.get("lat")
            raw_lon = center.get("lon")

    lat, lon, _, _ = sanitize_coordinates(raw_lat, raw_lon, reject_null_island=True)

    category, osm_cat, osm_sub, acc_type = _classify_osm_element(tags)
    address, address_parts = _extract_address(tags)

    raw_website = str(tags.get("website") or tags.get("contact:website") or "").strip()
    website = normalize_url(raw_website) if raw_website else None
    phone = str(tags.get("phone") or tags.get("contact:phone") or "").strip()[:80] or None
    email = str(tags.get("email") or tags.get("contact:email") or "").strip()[:120] or None
    opening_hours = str(tags.get("opening_hours") or "").strip()[:200] or None
    cuisine = str(tags.get("cuisine") or "").strip()[:120] or None
    raw_desc = str(tags.get("description") or "").strip() or None

    osm_url = f"https://www.openstreetmap.org/{el_type}/{raw_id}"

    subtype_label = osm_sub.replace("_", " ")
    summary_parts = [raw_desc] if raw_desc else [f"OpenStreetMap {subtype_label}"]
    if address:
        summary_parts.append(address)
    if cuisine:
        summary_parts.append(f"Cuisine: {cuisine}")
    if opening_hours:
        summary_parts.append(f"Hours tag: {opening_hours}")
    summary = " — ".join(p for p in summary_parts if p)[:1000]

    preserved_tags = {
        k: str(tags[k]).strip()[:200]
        for k in _PRESERVED_TAG_KEYS
        if tags.get(k) is not None and str(tags.get(k)).strip()
    }

    return ProviderItem(
        title=raw_name[:300],
        summary=summary,
        data={
            "kind": "osm_poi",
            "osm_type": el_type,
            "osm_id": raw_id,
            "osm_url": osm_url,
            "name": raw_name[:160],
            "name_en": name_en[:160] if name_en else None,
            "category": category.value,
            "osm_category": osm_cat,
            "osm_subtype": osm_sub,
            "accommodation_type": acc_type,
            "cuisine": cuisine,
            "description": raw_desc[:800] if raw_desc else None,
            "address": address,
            "address_parts": address_parts,
            "latitude": lat,
            "longitude": lon,
            "coordinate_source": "provider" if lat is not None and lon is not None else "unknown",
            "coordinate_confidence": "medium" if lat is not None and lon is not None else "unknown",
            "website": website,
            "phone": phone,
            "email": email,
            "opening_hours": opening_hours,
            "tags": preserved_tags,
            "attribution": OSM_ATTRIBUTION,
            "license": OSM_LICENSE,
        },
        source_url=osm_url,
        source_title=f"{raw_name[:250]} — OpenStreetMap",
        source_type=EvidenceSourceType.UNKNOWN,
        # Community-maintained geographic data must remain ESTIMATED.
        reliability=ReliabilityState.ESTIMATED,
        freshness=freshness,
        retrieved_at=retrieved_at,
        expires_at=None,
        score=0.68,
        license=OSM_LICENSE,
        warnings=[
            "OpenStreetMap tags are community-maintained and do not establish live "
            "availability, prices, or current open-now hours."
        ],
    )


class OpenStreetMapTravelProvider:
    """OpenStreetMap Overpass API POI provider implementing ``TravelDataProvider``."""

    provider_id = "openstreetmap"
    supported_categories: frozenset[ProviderCategory] = frozenset(
        {
            ProviderCategory.DESTINATION,
            ProviderCategory.ACCOMMODATION,
            ProviderCategory.ATTRACTIONS,
            ProviderCategory.RESTAURANTS,
            ProviderCategory.LOCAL_TRANSPORT,
            ProviderCategory.INTERCITY_TRANSPORT,
            ProviderCategory.GENERAL,
        }
    )

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        cache: OpenStreetMapCache | None = None,
        overpass_url: str | None = None,
        user_agent: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.settings = settings
        self._overpass_url = (
            overpass_url if overpass_url is not None else settings.openstreetmap_overpass_url
        ).strip()
        self._user_agent = (
            user_agent if user_agent is not None else settings.openstreetmap_user_agent
        ).strip()
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.openstreetmap_timeout_seconds
        )
        self._cache = (
            cache
            if cache is not None
            else OpenStreetMapCache(
                ttl_seconds=settings.openstreetmap_cache_ttl_seconds,
                max_entries=settings.openstreetmap_cache_max_entries,
            )
        )
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=self._timeout_seconds,
            headers={
                "User-Agent": self._user_agent,
                "Accept": "application/json",
            },
        )

    def is_configured(self) -> bool:
        return not self.validate_configuration()

    def validate_configuration(self) -> list[str]:
        issues: list[str] = []
        if not self.settings.openstreetmap_enabled:
            issues.append("OpenStreetMap provider is disabled")
        if not self._overpass_url or not self._overpass_url.startswith(("http://", "https://")):
            issues.append("OPENSTREETMAP_OVERPASS_URL must be an HTTP(S) URL")
        if not self._user_agent:
            issues.append("OPENSTREETMAP_USER_AGENT must be a non-empty User-Agent string")
        return issues

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _post_overpass(self, query: str) -> dict[str, Any]:
        headers = {
            "User-Agent": self._user_agent,
            "Accept": "application/json",
        }
        try:
            response = await self._client.post(
                self._overpass_url,
                data={"data": query},
                headers=headers,
                timeout=self._timeout_seconds,
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise ProviderFailure(
                "OpenStreetMap Overpass request timed out",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.TIMEOUT,
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderFailure(
                f"OpenStreetMap Overpass network error: {type(exc).__name__}",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNAVAILABLE,
            ) from exc

        if response.status_code == 429:
            retry_after = parse_duration(response.headers.get("retry-after"))
            raise ProviderFailure(
                "OpenStreetMap Overpass rate limit exceeded",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.RATE_LIMIT,
                retry_after=retry_after,
                status_code=429,
            )
        if response.status_code in {401, 403}:
            raise ProviderFailure(
                f"OpenStreetMap Overpass rejected request ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.AUTH,
                status_code=response.status_code,
            )
        if response.status_code >= 500:
            raise ProviderFailure(
                f"OpenStreetMap Overpass server error ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNAVAILABLE,
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise ProviderFailure(
                f"OpenStreetMap Overpass HTTP error ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
                status_code=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderFailure(
                "OpenStreetMap Overpass returned malformed JSON",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            ) from exc

        if not isinstance(payload, dict):
            raise ProviderFailure(
                "OpenStreetMap Overpass returned unexpected non-object JSON",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )

        elements = payload.get("elements")
        if not isinstance(elements, list):
            remark = payload.get("remark")
            detail = f": {remark}" if isinstance(remark, str) and remark.strip() else ""
            raise ProviderFailure(
                f"OpenStreetMap Overpass response missing 'elements' list{detail}",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )
        return payload

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        if request.category not in self.supported_categories:
            raise ProviderFailure(
                f"OpenStreetMap does not support category '{request.category.value}'",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNSUPPORTED_CATEGORY,
            )
        if not self.is_configured():
            issues = self.validate_configuration()
            raise ProviderFailure(
                "; ".join(issues) or "OpenStreetMap provider is not configured",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.NOT_CONFIGURED,
            )

        limit = min(self.settings.openstreetmap_max_results, max(request.max_results * 5, 15))
        spec = build_overpass_query(
            request,
            max_results=limit,
            timeout_seconds=self._timeout_seconds,
            default_radius_meters=self.settings.openstreetmap_search_radius_meters,
        )
        if spec is None:
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="empty",
                items=[],
                retrieved_at=datetime.now(UTC),
                expires_at=None,
                freshness=FreshnessState.UNKNOWN,
                reliability=ReliabilityState.UNAVAILABLE,
                limitations=[
                    f"Destination '{request.destination}' lacks a bounded city area, "
                    "bounding box, or anchor coordinates for a safe Overpass query."
                ],
            )

        cache_key = f"{self._overpass_url}|{spec.area_key}|{request.category.value}|{limit}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        payload = await self._post_overpass(spec.query)
        retrieved_at = datetime.now(UTC)
        freshness = evaluate_freshness(
            retrieved_at,
            expires_at=None,
            max_age_days=self.settings.research_evidence_max_age_days,
        )

        items: list[ProviderItem] = []
        seen_osm: set[tuple[str, int]] = set()
        for raw_el in payload["elements"]:
            if not isinstance(raw_el, dict):
                continue
            item = normalize_osm_element(
                raw_el,
                retrieved_at=retrieved_at,
                freshness=freshness,
            )
            if item is None:
                continue
            osm_key = (str(item.data["osm_type"]), int(item.data["osm_id"]))
            if osm_key in seen_osm:
                continue
            seen_osm.add(osm_key)
            items.append(item)
            if len(items) >= limit:
                break

        if not items:
            empty_result = ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="empty",
                data={
                    "boundary_mode": spec.boundary_mode,
                    "area_key": spec.area_key,
                    "attribution": OSM_ATTRIBUTION,
                    "license": OSM_LICENSE,
                },
                items=[],
                source_url="https://www.openstreetmap.org/",
                source_title=f"OpenStreetMap — {request.destination}",
                retrieved_at=retrieved_at,
                expires_at=None,
                freshness=freshness,
                reliability=ReliabilityState.UNAVAILABLE,
                limitations=[
                    f"No named OpenStreetMap POIs matched '{request.destination}' "
                    f"({request.category.value})."
                ],
            )
            self._cache.set(cache_key, empty_result)
            return empty_result

        result = ProviderResult(
            provider_id=self.provider_id,
            category=request.category,
            status="ok",
            data={
                "boundary_mode": spec.boundary_mode,
                "area_key": spec.area_key,
                "poi_count": len(items),
                "attribution": OSM_ATTRIBUTION,
                "license": OSM_LICENSE,
            },
            items=items,
            source_url=items[0].source_url,
            source_title=f"OpenStreetMap POIs — {request.destination}",
            retrieved_at=retrieved_at,
            expires_at=None,
            freshness=freshness,
            reliability=ReliabilityState.ESTIMATED,
            warnings=[
                "OpenStreetMap data is community-maintained (ODbL); confirm current opening "
                "hours, prices, and availability independently."
            ],
            limitations=[
                "OSM POI tags do not verify live room availability, ticket prices, or current "
                "open/closed status."
            ],
        )
        self._cache.set(cache_key, result)
        return result

    async def fetch_ferry_topology(
        self,
        origin: str,
        destination: str,
        *,
        origin_coords: tuple[float, float] | None = None,
        destination_coords: tuple[float, float] | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        radius_meters: int = 25_000,
    ) -> FerryTopologyAssessment:
        """Query bounded Overpass ferry topology and match conservatively against corridor.

        Reuses ``_post_overpass``, ``_cache``, and stale-fallback on refresh failures.
        Never raises on Overpass/config failure; returns ``unavailable`` or stale cache.
        """
        if not self.is_configured():
            return FerryTopologyAssessment(
                origin=origin,
                destination=destination,
                status="unavailable",
                topology_evidence_status="unavailable",
                warnings=["OpenStreetMap provider is not configured or disabled."],
            )

        spec = build_ferry_overpass_query(
            origin_coords=origin_coords,
            destination_coords=destination_coords,
            bbox=bbox,
            radius_meters=radius_meters,
            timeout_seconds=self._timeout_seconds,
        )
        if spec is None:
            return FerryTopologyAssessment(
                origin=origin,
                destination=destination,
                status="unavailable",
                topology_evidence_status="unavailable",
                warnings=[
                    "Ferry topology lookup requires bounded coordinates or a valid bounding box."
                ],
            )

        query, area_key = spec
        cache_key = (
            f"{self._overpass_url}|{area_key}|"
            f"{origin.strip().lower()}|{destination.strip().lower()}"
        )
        cached = self._cache.get(cache_key)
        if isinstance(cached, FerryTopologyAssessment):
            return cached

        try:
            payload = await self._post_overpass(query)
        except ProviderFailure as exc:
            stale = self._cache.get_stale(cache_key)
            if isinstance(stale, FerryTopologyAssessment):
                return stale.model_copy(
                    update={
                        "freshness": FreshnessState.STALE,
                        "warnings": [
                            *stale.warnings,
                            f"Using cached ferry topology after Overpass error: {exc}",
                        ],
                    }
                )
            return FerryTopologyAssessment(
                origin=origin,
                destination=destination,
                status="unavailable",
                topology_evidence_status="unavailable",
                warnings=[str(exc)],
            )

        retrieved_at = datetime.now(UTC)
        freshness = evaluate_freshness(
            retrieved_at,
            expires_at=None,
            max_age_days=self.settings.research_evidence_max_age_days,
        )
        objects = parse_ferry_elements(payload.get("elements") or [])
        assessment = match_ferry_topology(
            objects,
            origin=origin,
            destination=destination,
            origin_coords=origin_coords,
            destination_coords=destination_coords,
            retrieved_at=retrieved_at,
            freshness=freshness,
        )
        self._cache.set(cache_key, assessment)
        return assessment


__all__ = [
    "OSM_ATTRIBUTION",
    "OSM_CATEGORY_TAG_FILTERS",
    "OSM_LICENSE",
    "OpenStreetMapCache",
    "OpenStreetMapTravelProvider",
    "OverpassQuerySpec",
    "build_overpass_query",
    "normalize_osm_element",
]
