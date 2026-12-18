"""Conservative transportation feasibility, evidence grounding, and segment validation.

Separates four independent claims across all travel routes:
1. Geographic feasibility (feasible, multimodal_required, seasonal_or_conditional,
   infeasible, or unknown — never guessed for unknown or cross-border corridors).
2. Route support (supported by retrieved sources whose content establishes the route
   and mode, vs unverified vs unavailable).
3. Schedule / availability verification (verified strictly from explicit departure and
   arrival times corroborated inside matched evidence text from an official,
   transport, or booking source).
4. Pricing and claim support (individual operator, service ID, duration, transfer,
   and monetary claims corroborated against matched evidence; uncorroborated claims
   are scrubbed independently).
"""

from __future__ import annotations

import enum
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from planmytravel.ai.research.providers.osm_ferry import FerryTopologyAssessment
from planmytravel.ai.research.sources import normalize_url
from planmytravel.planning.booking import classify_external_link_url, sanitize_external_url
from planmytravel.planning.geo.hierarchy import (
    NormalizedLocation,
    parse_destination_location,
)
from planmytravel.planning.money import (
    _PREFIX_RANGE_RE,
    _PREFIX_SINGLE_RE,
    _SUFFIX_RANGE_RE,
    _SUFFIX_SINGLE_RE,
    _parse_decimal,
    _resolve_currency_token,
    resolve_explicit_or_parsed_money,
)
from planmytravel.schemas.research import (
    BookingPriceStatus,
    DataConfidence,
    FeasibilityStatus,
    ResearchSource,
    RoadRoutingMetadata,
    RouteSupportStatus,
    ScheduleStatus,
    SourceCategory,
    TransportOption,
    TransportRouteOption,
    TransportSegment,
    VerificationStatus,
)


class CanonicalTransportMode(enum.StrEnum):
    AIR = "air"
    RAIL = "rail"
    ROAD = "road"
    WATER = "water"
    MULTIMODAL = "multimodal"
    LOCAL = "local"


@dataclass(frozen=True, slots=True)
class TransportPlaceGeo:
    """Geographic attributes of an origin or destination relevant to mode feasibility."""

    raw: str
    canonical_key: str
    country_code: str | None
    landmass: str | None
    is_island: bool = False
    no_passenger_rail: bool = False
    seasonal_mountain_road: bool = False
    landlocked: bool = False
    parsed: NormalizedLocation | None = None


@dataclass(frozen=True, slots=True)
class CorridorFeasibility:
    """Result of geographic corridor assessment for a transport mode."""

    mode: CanonicalTransportMode
    status: FeasibilityStatus
    reason: str | None = None
    requires_multimodal: bool = False
    is_seasonal_or_conditional: bool = False


def _geo(
    cc: str,
    landmass: str,
    *,
    is_island: bool = False,
    no_rail: bool = False,
    seasonal_road: bool = False,
    landlocked: bool = False,
) -> tuple[str, str, bool, bool, bool, bool]:
    return (cc, landmass, is_island, no_rail, seasonal_road, landlocked)


# Factual geographic hub lookup for well-known destinations/gateways.
# Unknown cities return landmass=None ("unknown") rather than inventing certainty.
_HUB_GEOGRAPHY: dict[str, tuple[str, str, bool, bool, bool, bool]] = {
    # India mainland
    "delhi": _geo("IN", "eurasia_mainland", landlocked=True),
    "new delhi": _geo("IN", "eurasia_mainland", landlocked=True),
    "mumbai": _geo("IN", "eurasia_mainland"),
    "bombay": _geo("IN", "eurasia_mainland"),
    "dehradun": _geo("IN", "eurasia_mainland", landlocked=True),
    "jaipur": _geo("IN", "eurasia_mainland", landlocked=True),
    "udaipur": _geo("IN", "eurasia_mainland", landlocked=True),
    "agra": _geo("IN", "eurasia_mainland", landlocked=True),
    "ahmedabad": _geo("IN", "eurasia_mainland", landlocked=True),
    "bengaluru": _geo("IN", "eurasia_mainland", landlocked=True),
    "bangalore": _geo("IN", "eurasia_mainland", landlocked=True),
    "chennai": _geo("IN", "eurasia_mainland"),
    "kolkata": _geo("IN", "eurasia_mainland"),
    "hyderabad": _geo("IN", "eurasia_mainland", landlocked=True),
    "pune": _geo("IN", "eurasia_mainland", landlocked=True),
    "goa": _geo("IN", "eurasia_mainland"),
    "kochi": _geo("IN", "eurasia_mainland"),
    "kerala": _geo("IN", "eurasia_mainland"),
    "rajasthan": _geo("IN", "eurasia_mainland", landlocked=True),
    "shimla": _geo("IN", "eurasia_mainland", landlocked=True),
    "manali": _geo("IN", "eurasia_mainland", landlocked=True),
    "srinagar": _geo("IN", "eurasia_mainland", landlocked=True),
    "varanasi": _geo("IN", "eurasia_mainland", landlocked=True),
    "amritsar": _geo("IN", "eurasia_mainland", landlocked=True),
    "haridwar": _geo("IN", "eurasia_mainland", landlocked=True),
    "rishikesh": _geo("IN", "eurasia_mainland", landlocked=True),
    "darjeeling": _geo("IN", "eurasia_mainland", landlocked=True),
    "gangtok": _geo("IN", "eurasia_mainland", no_rail=True, landlocked=True),
    # India high-altitude / island regions
    "leh": _geo("IN", "eurasia_mainland", no_rail=True, seasonal_road=True, landlocked=True),
    "ladakh": _geo("IN", "eurasia_mainland", no_rail=True, seasonal_road=True, landlocked=True),
    "spiti": _geo("IN", "eurasia_mainland", no_rail=True, seasonal_road=True, landlocked=True),
    "andaman": _geo("IN", "andaman", is_island=True, no_rail=True),
    "andaman and nicobar": _geo("IN", "andaman", is_island=True, no_rail=True),
    "port blair": _geo("IN", "andaman", is_island=True, no_rail=True),
    # Indonesia & Southeast Asia
    "bali": _geo("ID", "indonesia_bali", is_island=True, no_rail=True),
    "denpasar": _geo("ID", "indonesia_bali", is_island=True, no_rail=True),
    "ubud": _geo("ID", "indonesia_bali", is_island=True, no_rail=True, landlocked=True),
    "seminyak": _geo("ID", "indonesia_bali", is_island=True, no_rail=True),
    "kuta": _geo("ID", "indonesia_bali", is_island=True, no_rail=True),
    "lombok": _geo("ID", "indonesia_lombok", is_island=True, no_rail=True),
    "jakarta": _geo("ID", "indonesia_java", is_island=True),
    "surabaya": _geo("ID", "indonesia_java", is_island=True),
    "yogyakarta": _geo("ID", "indonesia_java", is_island=True, landlocked=True),
    "java": _geo("ID", "indonesia_java", is_island=True),
    "singapore": _geo("SG", "singapore_island", is_island=True),
    "bangkok": _geo("TH", "eurasia_mainland"),
    "chiang mai": _geo("TH", "eurasia_mainland", landlocked=True),
    "phuket": _geo("TH", "phuket_island", is_island=True, no_rail=True),
    "kuala lumpur": _geo("MY", "eurasia_mainland", landlocked=True),
    "hanoi": _geo("VN", "eurasia_mainland", landlocked=True),
    "ho chi minh city": _geo("VN", "eurasia_mainland"),
    "da nang": _geo("VN", "eurasia_mainland"),
    # East & South Asia
    "tokyo": _geo("JP", "japan_honshu", is_island=True),
    "osaka": _geo("JP", "japan_honshu", is_island=True),
    "kyoto": _geo("JP", "japan_honshu", is_island=True, landlocked=True),
    "yokohama": _geo("JP", "japan_honshu", is_island=True),
    "nagoya": _geo("JP", "japan_honshu", is_island=True),
    "hiroshima": _geo("JP", "japan_honshu", is_island=True),
    "nara": _geo("JP", "japan_honshu", is_island=True, landlocked=True),
    "hakone": _geo("JP", "japan_honshu", is_island=True, landlocked=True),
    "nikko": _geo("JP", "japan_honshu", is_island=True, landlocked=True),
    "kanazawa": _geo("JP", "japan_honshu", is_island=True),
    "sapporo": _geo("JP", "japan_hokkaido", is_island=True, landlocked=True),
    "hokkaido": _geo("JP", "japan_hokkaido", is_island=True),
    "fukuoka": _geo("JP", "japan_kyushu", is_island=True),
    "kyushu": _geo("JP", "japan_kyushu", is_island=True),
    "shikoku": _geo("JP", "japan_shikoku", is_island=True),
    "okinawa": _geo("JP", "japan_okinawa", is_island=True),
    "naha": _geo("JP", "japan_okinawa", is_island=True),
    "honshu": _geo("JP", "japan_honshu", is_island=True),
    "seoul": _geo("KR", "eurasia_mainland", landlocked=True),
    "busan": _geo("KR", "eurasia_mainland"),
    "jeju": _geo("KR", "korea_jeju", is_island=True, no_rail=True),
    "taipei": _geo("TW", "taiwan", is_island=True, landlocked=True),
    "hong kong": _geo("HK", "eurasia_mainland"),
    "colombo": _geo("LK", "sri_lanka", is_island=True),
    "kandy": _geo("LK", "sri_lanka", is_island=True, landlocked=True),
    "male": _geo("MV", "maldives", is_island=True, no_rail=True),
    "maldives": _geo("MV", "maldives", is_island=True, no_rail=True),
    "kathmandu": _geo("NP", "eurasia_mainland", no_rail=True, landlocked=True),
    "thimphu": _geo("BT", "eurasia_mainland", no_rail=True, landlocked=True),
    # Europe & UK
    "london": _geo("GB", "british_isles", is_island=True),
    "edinburgh": _geo("GB", "british_isles", is_island=True),
    "manchester": _geo("GB", "british_isles", is_island=True, landlocked=True),
    "scotland": _geo("GB", "british_isles", is_island=True),
    "dublin": _geo("IE", "ireland", is_island=True),
    "paris": _geo("FR", "eurasia_mainland", landlocked=True),
    "lyon": _geo("FR", "eurasia_mainland", landlocked=True),
    "nice": _geo("FR", "eurasia_mainland"),
    "amsterdam": _geo("NL", "eurasia_mainland"),
    "brussels": _geo("BE", "eurasia_mainland", landlocked=True),
    "berlin": _geo("DE", "eurasia_mainland", landlocked=True),
    "munich": _geo("DE", "eurasia_mainland", landlocked=True),
    "frankfurt": _geo("DE", "eurasia_mainland", landlocked=True),
    "zurich": _geo("CH", "eurasia_mainland", landlocked=True),
    "geneva": _geo("CH", "eurasia_mainland", landlocked=True),
    "rome": _geo("IT", "eurasia_mainland", landlocked=True),
    "milan": _geo("IT", "eurasia_mainland", landlocked=True),
    "venice": _geo("IT", "eurasia_mainland"),
    "florence": _geo("IT", "eurasia_mainland", landlocked=True),
    "sicily": _geo("IT", "sicily", is_island=True),
    "sardinia": _geo("IT", "sardinia", is_island=True),
    "madrid": _geo("ES", "eurasia_mainland", landlocked=True),
    "barcelona": _geo("ES", "eurasia_mainland"),
    "lisbon": _geo("PT", "eurasia_mainland"),
    "vienna": _geo("AT", "eurasia_mainland", landlocked=True),
    "prague": _geo("CZ", "eurasia_mainland", landlocked=True),
    "athens": _geo("GR", "eurasia_mainland"),
    "reykjavik": _geo("IS", "iceland", is_island=True, no_rail=True),
    "istanbul": _geo("TR", "eurasia_mainland"),
    # Middle East, Americas & Oceania
    "dubai": _geo("AE", "eurasia_mainland"),
    "abu dhabi": _geo("AE", "eurasia_mainland"),
    "doha": _geo("QA", "eurasia_mainland"),
    "cairo": _geo("EG", "africa_eurasia", landlocked=True),
    "new york": _geo("US", "north_america"),
    "boston": _geo("US", "north_america"),
    "washington": _geo("US", "north_america", landlocked=True),
    "chicago": _geo("US", "north_america", landlocked=True),
    "los angeles": _geo("US", "north_america"),
    "san francisco": _geo("US", "north_america"),
    "toronto": _geo("CA", "north_america", landlocked=True),
    "montreal": _geo("CA", "north_america", landlocked=True),
    "vancouver": _geo("CA", "north_america"),
    "sydney": _geo("AU", "australia_mainland", is_island=True),
    "melbourne": _geo("AU", "australia_mainland", is_island=True),
    "auckland": _geo("NZ", "nz_north", is_island=True),
    "queenstown": _geo("NZ", "nz_south", is_island=True, landlocked=True),
}

_COUNTRY_DEFAULT_LANDMASS: dict[str, tuple[str, bool, bool]] = {
    "ID": ("indonesia_archipelago", True, False),
    "JP": ("japan_archipelago", True, False),
    "GB": ("british_isles", True, False),
    "IE": ("ireland", True, False),
    "IS": ("iceland", True, True),
    "MV": ("maldives", True, True),
    "LK": ("sri_lanka", True, False),
    "AU": ("australia_mainland", True, False),
    "NZ": ("nz_archipelago", True, False),
    "PH": ("philippines", True, False),
    "TW": ("taiwan", True, False),
    "SG": ("singapore_island", True, False),
    "CU": ("cuba", True, False),
    "MG": ("madagascar", True, False),
    "MT": ("malta", True, True),
    "CY": ("cyprus", True, True),
    "BS": ("bahamas", True, True),
    "JM": ("jamaica", True, False),
    "FJ": ("fiji", True, True),
    "IN": ("eurasia_mainland", False, False),
    "FR": ("eurasia_mainland", False, False),
    "DE": ("eurasia_mainland", False, False),
    "NL": ("eurasia_mainland", False, False),
    "BE": ("eurasia_mainland", False, False),
    "CH": ("eurasia_mainland", False, False),
    "AT": ("eurasia_mainland", False, False),
    "CZ": ("eurasia_mainland", False, False),
    "PL": ("eurasia_mainland", False, False),
    "ES": ("eurasia_mainland", False, False),
    "PT": ("eurasia_mainland", False, False),
    "IT": ("eurasia_mainland", False, False),
    "TH": ("eurasia_mainland", False, False),
    "VN": ("eurasia_mainland", False, False),
    "KH": ("eurasia_mainland", False, False),
    "LA": ("eurasia_mainland", False, False),
    "KR": ("eurasia_mainland", False, False),
    "CN": ("eurasia_mainland", False, False),
    "AE": ("eurasia_mainland", False, False),
    "NP": ("eurasia_mainland", False, True),
    "BT": ("eurasia_mainland", False, True),
    "US": ("north_america", False, False),
    "CA": ("north_america", False, False),
    "MX": ("north_america", False, False),
}

# Documented cross-water fixed links within a single country or named bilateral crossing
_FIXED_SAME_COUNTRY_RAIL_LINKS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"japan_honshu", "japan_hokkaido"}),  # Seikan Tunnel
        frozenset({"japan_honshu", "japan_kyushu"}),  # Kanmon tunnels
        frozenset({"japan_honshu", "japan_shikoku"}),  # Seto Ohashi Bridge
    }
)

_FIXED_SAME_COUNTRY_ROAD_LINKS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"japan_honshu", "japan_kyushu"}),  # Kanmon Bridge / Tunnel
        frozenset({"japan_honshu", "japan_shikoku"}),  # Honshu-Shikoku bridges
    }
)

_CHANNEL_TUNNEL_CONTINENTAL_COUNTRIES: frozenset[str] = frozenset({"FR", "BE", "NL", "DE", "CH"})

_ADJACENT_FERRY_CORRIDORS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"british_isles", "ireland"}),
        frozenset({"indonesia_java", "indonesia_bali"}),
        frozenset({"indonesia_bali", "indonesia_lombok"}),
        frozenset({"japan_honshu", "japan_hokkaido"}),
        frozenset({"japan_honshu", "japan_shikoku"}),
        frozenset({"japan_honshu", "japan_kyushu"}),
        frozenset({"nz_north", "nz_south"}),
        frozenset({"eurasia_mainland", "phuket_island"}),
        frozenset({"eurasia_mainland", "sicily"}),
    }
)

_PLACE_ALIAS_MAP: dict[str, tuple[str, ...]] = {
    "new delhi": ("new delhi", "delhi"),
    "delhi": ("delhi", "new delhi"),
    "mumbai": ("mumbai", "bombay"),
    "bombay": ("bombay", "mumbai"),
    "bengaluru": ("bengaluru", "bangalore"),
    "bangalore": ("bangalore", "bengaluru"),
    "bali": ("bali", "denpasar", "ngurah rai", "ubud"),
    "denpasar": ("denpasar", "bali"),
    "tokyo": ("tokyo", "narita", "haneda"),
    "osaka": ("osaka", "kansai", "shin osaka"),
    "london": ("london", "st pancras", "heathrow", "gatwick"),
    "paris": ("paris", "gare du nord", "charles de gaulle"),
    "leh": ("leh", "ladakh"),
    "ladakh": ("ladakh", "leh"),
}

_GENERIC_OPERATOR_TOKENS: frozenset[str] = frozenset(
    {
        "airline",
        "airlines",
        "airways",
        "air",
        "rail",
        "rails",
        "railway",
        "railways",
        "express",
        "line",
        "lines",
        "co",
        "company",
        "corp",
        "inc",
        "ltd",
        "group",
        "ferry",
        "ferries",
        "bus",
        "buses",
        "coach",
        "coaches",
        "travels",
        "travel",
        "transport",
        "service",
        "services",
        "limited",
    }
)

_STOPWORD_TOKENS: frozenset[str] = frozenset(
    {
        "from",
        "with",
        "that",
        "this",
        "then",
        "into",
        "onto",
        "near",
        "between",
        "direct",
        "only",
        "local",
        "port",
        "shuttle",
        "transfer",
    }
)

_OFFICIAL_TRANSPORT_DOMAINS = (
    "irctc.co.in",
    "indianrailways.gov.in",
    "indianrail.gov.in",
    "nationalrail.co.uk",
    "eurostar.com",
    "amtrak.com",
    "bahn.de",
    "sncf-connect.com",
    "jreast.co.jp",
    "jr-central.co.jp",
    "westjr.co.jp",
)

_TIME_CLAIM_RE = re.compile(
    r"^\s*(?P<h>\d{1,2})[:.](?P<m>\d{2})(?:\s*(?P<ampm>am|pm|a\.m\.|p\.m\.))?\s*$",
    re.IGNORECASE,
)
_DURATION_HM_RE = re.compile(
    r"(?:(?P<h>\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b)"
    r"(?:\s*(?P<m>\d+)\s*(?:m|min|mins|minute|minutes)\b)?",
    re.IGNORECASE,
)
_DURATION_M_ONLY_RE = re.compile(
    r"(?P<m>\d+)\s*(?:m|min|mins|minute|minutes)\b",
    re.IGNORECASE,
)


def _canonical_token(text: str) -> str:
    cleaned = re.sub(r"\([^)]*\)", "", text or "")
    return " ".join(re.sub(r"[^\w\s]", " ", cleaned.lower()).split())


def resolve_transport_place(raw: str | None) -> TransportPlaceGeo | None:
    """Resolve geographic attributes conservatively from place names/hierarchy."""
    text = " ".join((raw or "").split()).strip()
    if not text:
        return None
    parsed = parse_destination_location(text)
    candidates: list[str] = []
    for part in text.split(","):
        tok = _canonical_token(part)
        if tok:
            candidates.append(tok)
    if parsed is not None:
        for val in (parsed.locality, parsed.city, parsed.admin_region, parsed.name):
            tok = _canonical_token(val or "")
            if tok and tok not in candidates:
                candidates.insert(0, tok)
    full_key = _canonical_token(text)
    if full_key and full_key not in candidates:
        candidates.insert(0, full_key)

    parsed_cc = parsed.country_code if parsed is not None else None
    for cand in candidates:
        hit = _HUB_GEOGRAPHY.get(cand)
        if hit is not None:
            cc, landmass, is_island, no_rail, seasonal_road, landlocked = hit
            if parsed_cc and parsed_cc != cc:
                continue
            return TransportPlaceGeo(
                raw=text,
                canonical_key=cand,
                country_code=cc,
                landmass=landmass,
                is_island=is_island,
                no_passenger_rail=no_rail,
                seasonal_mountain_road=seasonal_road,
                landlocked=landlocked,
                parsed=parsed,
            )

    if parsed is not None and parsed.country_code:
        fallback = _COUNTRY_DEFAULT_LANDMASS.get(parsed.country_code)
        if fallback is not None:
            landmass, is_island, no_rail = fallback
            return TransportPlaceGeo(
                raw=text,
                canonical_key=full_key or parsed.country_code.lower(),
                country_code=parsed.country_code,
                landmass=landmass,
                is_island=is_island,
                no_passenger_rail=no_rail,
                parsed=parsed,
            )
        return TransportPlaceGeo(
            raw=text,
            canonical_key=full_key or parsed.country_code.lower(),
            country_code=parsed.country_code,
            landmass=None,
            parsed=parsed,
        )

    return TransportPlaceGeo(
        raw=text,
        canonical_key=full_key,
        country_code=None,
        landmass=None,
        parsed=parsed,
    )


def classify_transport_mode(mode: str | None) -> CanonicalTransportMode:
    low = (mode or "").strip().lower()
    if not low:
        return CanonicalTransportMode.ROAD
    has_air = any(k in low for k in ("flight", "air", "plane", "fly"))
    has_rail = any(
        k in low
        for k in ("train", "rail", "shinkansen", "eurostar", "tgv", "amtrak", "shatabdi", "vande")
    )
    has_water = any(k in low for k in ("ferry", "boat", "ship", "cruise", "catamaran"))
    has_road = any(k in low for k in ("bus", "coach", "car", "road", "drive", "taxi", "cab"))
    if "multimodal" in low or (sum((has_air, has_rail, has_water, has_road)) > 1):
        return CanonicalTransportMode.MULTIMODAL
    if has_air:
        return CanonicalTransportMode.AIR
    if has_rail:
        return CanonicalTransportMode.RAIL
    if has_water:
        return CanonicalTransportMode.WATER
    if any(k in low for k in ("metro", "subway", "tram", "walk", "local transit")):
        return CanonicalTransportMode.LOCAL
    if has_road:
        return CanonicalTransportMode.ROAD
    return CanonicalTransportMode.ROAD


def is_indian_rail_corridor(origin: str | None, destination: str | None) -> bool:
    """Return True strictly when IRCTC / Indian rail links are geographically relevant."""
    o_geo = resolve_transport_place(origin)
    d_geo = resolve_transport_place(destination)
    o_cc = o_geo.country_code if o_geo else None
    d_cc = d_geo.country_code if d_geo else None
    if o_cc is not None and o_cc != "IN":
        return False
    if d_cc is not None and d_cc != "IN":
        return False
    return o_cc == "IN" or d_cc == "IN"


def destination_lacks_passenger_rail(destination: str | None) -> bool:
    d_geo = resolve_transport_place(destination)
    return bool(d_geo is not None and d_geo.no_passenger_rail)


def _is_channel_tunnel_corridor(o_geo: TransportPlaceGeo, d_geo: TransportPlaceGeo) -> bool:
    """Return True strictly for GB <-> Western European continental Channel Tunnel pairs."""
    codes = {o_geo.country_code, d_geo.country_code}
    landmasses = {o_geo.landmass, d_geo.landmass}
    if "british_isles" not in landmasses or "eurasia_mainland" not in landmasses:
        return False
    if "GB" not in codes:
        return False
    other_cc = (codes - {"GB"}).pop() if len(codes) == 2 else None
    return other_cc in _CHANNEL_TUNNEL_CONTINENTAL_COUNTRIES


def _is_johor_causeway_corridor(o_geo: TransportPlaceGeo, d_geo: TransportPlaceGeo) -> bool:
    """Return True strictly for SG <-> MY fixed causeway/link."""
    return {o_geo.country_code, d_geo.country_code} == {"SG", "MY"}


def assess_corridor_feasibility(
    origin: str | None,
    destination: str | None,
    *,
    mode: str,
    ferry_topology: FerryTopologyAssessment | None = None,
) -> CorridorFeasibility:
    """Conservatively assess whether a transport mode is feasible for origin -> destination."""
    canon_mode = classify_transport_mode(mode)
    o_geo = resolve_transport_place(origin)
    d_geo = resolve_transport_place(destination)

    if o_geo is None or d_geo is None:
        if (
            canon_mode == CanonicalTransportMode.RAIL
            and d_geo is not None
            and d_geo.no_passenger_rail
        ):
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.INFEASIBLE,
                reason=f"No continuous passenger railway operates to {d_geo.raw}.",
            )
        return CorridorFeasibility(
            mode=canon_mode,
            status=FeasibilityStatus.UNKNOWN,
            reason="Origin or destination is unspecified; mode feasibility is unverified.",
        )

    if o_geo.canonical_key and o_geo.canonical_key == d_geo.canonical_key:
        if canon_mode in {CanonicalTransportMode.AIR, CanonicalTransportMode.RAIL}:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.INFEASIBLE,
                reason="Origin and destination resolve to the same location.",
            )
        return CorridorFeasibility(mode=canon_mode, status=FeasibilityStatus.FEASIBLE)

    if canon_mode == CanonicalTransportMode.AIR:
        return CorridorFeasibility(
            mode=canon_mode,
            status=FeasibilityStatus.FEASIBLE,
            reason=(
                "Air travel is geographically feasible; schedules and fares require verification."
            ),
        )

    if canon_mode == CanonicalTransportMode.LOCAL:
        if o_geo.country_code and d_geo.country_code and o_geo.country_code != d_geo.country_code:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.INFEASIBLE,
                reason="Local transit cannot cross international borders.",
            )
        return CorridorFeasibility(mode=canon_mode, status=FeasibilityStatus.UNKNOWN)

    same_country = bool(o_geo.country_code is not None and o_geo.country_code == d_geo.country_code)

    if canon_mode == CanonicalTransportMode.RAIL:
        if d_geo.no_passenger_rail or o_geo.no_passenger_rail:
            target_label = d_geo.raw if d_geo.no_passenger_rail else o_geo.raw
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.INFEASIBLE,
                reason=f"No continuous passenger railway operates into {target_label}.",
            )
        if o_geo.landmass is None or d_geo.landmass is None:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.UNKNOWN,
                reason="Geographic connectivity could not be established from endpoint names.",
            )
        if o_geo.landmass == d_geo.landmass:
            if o_geo.landmass.endswith("_archipelago"):
                return CorridorFeasibility(
                    mode=canon_mode,
                    status=FeasibilityStatus.UNKNOWN,
                    reason=(
                        f"{o_geo.raw} and {d_geo.raw} lie within an archipelago where inter-island "
                        "rail continuity cannot be assumed without specific route evidence."
                    ),
                )
            if not same_country:
                return CorridorFeasibility(
                    mode=canon_mode,
                    status=FeasibilityStatus.UNKNOWN,
                    reason=(
                        f"Cross-border rail continuity between {o_geo.raw} and {d_geo.raw} "
                        "cannot be assumed from landmass alone without retrieved route evidence."
                    ),
                )
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.FEASIBLE,
                reason=(
                    "Same-country landmass connectivity is plausible; operating rail "
                    "infrastructure, specific services, and fares still require evidence."
                ),
            )

        if _is_channel_tunnel_corridor(o_geo, d_geo) or _is_johor_causeway_corridor(o_geo, d_geo):
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.FEASIBLE,
                reason=(
                    "Cross-water rail corridor is connected by a documented fixed rail link; "
                    "specific service and schedules require evidence."
                ),
            )
        pair = frozenset({o_geo.landmass, d_geo.landmass})
        if same_country and pair in _FIXED_SAME_COUNTRY_RAIL_LINKS:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.FEASIBLE,
                reason=(
                    "Cross-water rail corridor is connected by a documented fixed rail link; "
                    "specific service and schedules require evidence."
                ),
            )
        return CorridorFeasibility(
            mode=canon_mode,
            status=FeasibilityStatus.INFEASIBLE,
            reason=(
                f"No continuous rail connection spans the water barrier between "
                f"{o_geo.raw} and {d_geo.raw}; use flights or multimodal connections."
            ),
        )

    if canon_mode == CanonicalTransportMode.ROAD:
        if o_geo.landmass is None or d_geo.landmass is None:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.UNKNOWN,
                reason="Geographic road connectivity could not be established reliably.",
            )
        if o_geo.landmass == d_geo.landmass:
            if o_geo.landmass.endswith("_archipelago"):
                return CorridorFeasibility(
                    mode=canon_mode,
                    status=FeasibilityStatus.UNKNOWN,
                    reason=(
                        "Archipelago endpoints may require ferries or flights between islands."
                    ),
                )
            if not same_country:
                return CorridorFeasibility(
                    mode=canon_mode,
                    status=FeasibilityStatus.UNKNOWN,
                    reason=(
                        f"Cross-border road connectivity between {o_geo.raw} and {d_geo.raw} "
                        "depends on border crossings and infrastructure and cannot be assumed "
                        "without retrieved route evidence."
                    ),
                )
            if o_geo.seasonal_mountain_road or d_geo.seasonal_mountain_road:
                return CorridorFeasibility(
                    mode=canon_mode,
                    status=FeasibilityStatus.SEASONAL_OR_CONDITIONAL,
                    is_seasonal_or_conditional=True,
                    reason=(
                        f"Road access between {o_geo.raw} and {d_geo.raw} uses high-altitude "
                        "mountain routes that depend on season and pass status; verify live "
                        "operating conditions before travel."
                    ),
                )
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.FEASIBLE,
                reason=(
                    "Connected same-country landmass; road service availability and travel time "
                    "require verification."
                ),
            )

        if _is_johor_causeway_corridor(o_geo, d_geo):
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.FEASIBLE,
                reason="Connected by a documented fixed road causeway/link.",
            )
        if _is_channel_tunnel_corridor(o_geo, d_geo):
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.MULTIMODAL_REQUIRED,
                requires_multimodal=True,
                reason=(
                    f"Road travel between {o_geo.raw} and {d_geo.raw} requires a vehicle "
                    "shuttle or ferry crossing rather than continuous driving alone."
                ),
            )
        pair = frozenset({o_geo.landmass, d_geo.landmass})
        if same_country and pair in _FIXED_SAME_COUNTRY_ROAD_LINKS:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.FEASIBLE,
                reason="Connected by a documented road bridge or tunnel corridor.",
            )
        if same_country and pair == frozenset({"japan_honshu", "japan_hokkaido"}):
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.MULTIMODAL_REQUIRED,
                requires_multimodal=True,
                reason=(
                    f"Road travel between {o_geo.raw} and {d_geo.raw} requires a vehicle "
                    "ferry crossing rather than continuous driving alone."
                ),
            )
        return CorridorFeasibility(
            mode=canon_mode,
            status=FeasibilityStatus.INFEASIBLE,
            reason=(
                f"No continuous road-only journey connects {o_geo.raw} and {d_geo.raw} across "
                "open water; air travel or multimodal transfers are required."
            ),
        )

    if canon_mode == CanonicalTransportMode.WATER:
        if o_geo.landmass == d_geo.landmass and (o_geo.landlocked or d_geo.landlocked):
            inland_hub = o_geo.raw if o_geo.landlocked else d_geo.raw
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.INFEASIBLE,
                reason=f"Direct water/ferry transport does not serve inland hub {inland_hub}.",
            )
        if ferry_topology is not None and ferry_topology.status == "supported":
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.SEASONAL_OR_CONDITIONAL,
                is_seasonal_or_conditional=True,
                reason=(
                    "Mapped OpenStreetMap ferry topology connects this corridor; actual passenger "
                    "service, seasonal schedules, and fares require external source verification."
                ),
            )
        if ferry_topology is not None and ferry_topology.status == "ambiguous":
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.UNKNOWN,
                reason=(
                    "Multiple mapped OpenStreetMap ferry routes match this corridor; specific "
                    "route connectivity and passenger service require external verification."
                ),
            )
        if ferry_topology is not None and ferry_topology.status in {
            "terminal_only",
            "insufficient",
        }:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.UNKNOWN,
                reason=(
                    "OpenStreetMap ferry terminals or incomplete geometry exist without a verified "
                    "mapped route connection; passenger ferry service requires external evidence."
                ),
            )
        if o_geo.landmass is None or d_geo.landmass is None:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.UNKNOWN,
                reason="Maritime ferry connectivity could not be established reliably.",
            )
        pair = frozenset({o_geo.landmass, d_geo.landmass})
        if pair in _ADJACENT_FERRY_CORRIDORS or _is_channel_tunnel_corridor(o_geo, d_geo):
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.SEASONAL_OR_CONDITIONAL,
                is_seasonal_or_conditional=True,
                reason="Sea crossing depends on specific port links, ferry operators, and weather.",
            )
        if o_geo.landmass != d_geo.landmass:
            return CorridorFeasibility(
                mode=canon_mode,
                status=FeasibilityStatus.INFEASIBLE,
                reason=(
                    f"No direct passenger ferry connects {o_geo.raw} and {d_geo.raw}; "
                    "an air leg plus local sea or ground transfer is required."
                ),
            )
        return CorridorFeasibility(
            mode=canon_mode,
            status=FeasibilityStatus.UNKNOWN,
            reason="Coastal ferry availability could not be established without route evidence.",
        )

    # Multimodal
    if (
        o_geo.landmass is not None
        and d_geo.landmass is not None
        and o_geo.landmass != d_geo.landmass
    ):
        extra_ferry = ""
        if ferry_topology is not None and ferry_topology.status == "supported":
            extra_ferry = (
                " Mapped OpenStreetMap ferry topology supports the geographical water crossing; "
                "schedules and fares require verification."
            )
        elif ferry_topology is not None and ferry_topology.status == "ambiguous":
            extra_ferry = (
                " Mapped OpenStreetMap ferry topology is ambiguous across multiple routes; "
                "the water crossing requires external verification."
            )
        return CorridorFeasibility(
            mode=canon_mode,
            status=FeasibilityStatus.MULTIMODAL_REQUIRED,
            requires_multimodal=True,
            reason=(
                f"Journey between {o_geo.raw} and {d_geo.raw} spans separate landmasses and "
                f"requires separate air/sea and ground segments.{extra_ferry}"
            ),
        )
    return CorridorFeasibility(
        mode=canon_mode,
        status=FeasibilityStatus.FEASIBLE,
        requires_multimodal=True,
        reason="Multimodal journey across separate segments; each segment requires verification.",
    )


def is_unresolved_cross_border_rail_corridor(
    origin: str | None,
    destination: str | None,
) -> bool:
    """Return True for resolved cross-border rail corridors lacking crossing evidence.

    Such corridors assess as UNKNOWN (not INFEASIBLE) because a rail link may exist,
    but without retrieved route evidence we must not issue rail searches or emit a
    fallback Train card. Unresolved endpoints and documented cross-border links
    remain untouched.
    """
    o_geo = resolve_transport_place(origin)
    d_geo = resolve_transport_place(destination)
    if o_geo is None or d_geo is None:
        return False
    if not o_geo.country_code or not d_geo.country_code:
        return False
    if o_geo.country_code == d_geo.country_code:
        return False
    return (
        assess_corridor_feasibility(origin, destination, mode="rail").status
        == FeasibilityStatus.UNKNOWN
    )


def _collect_matched_evidence_text(
    matched_sources: list[ResearchSource],
    evidence: Sequence[dict[str, Any]] | None,
) -> tuple[str | None, bool]:
    """Return (matched_snippet_text, has_explicit_evidence).

    - ``evidence is None`` returns ``(None, False)`` for legacy direct-fixture callers.
    - ``evidence == []`` or unmatched/empty snippets returns ``("", True)`` so empty
      evidence collections NEVER establish route support or corroborate claims.
    """
    if evidence is None:
        return None, False
    if not matched_sources or not evidence:
        return "", True

    matched_urls: set[str] = set()
    for s in matched_sources:
        if s.url:
            matched_urls.add(s.url)
            norm = normalize_url(s.url)
            if norm:
                matched_urls.add(norm)

    snippets: list[str] = []
    for ev in evidence:
        ev_url = str(ev.get("url") or "").strip()
        if not ev_url:
            continue
        ev_norm = normalize_url(ev_url)
        if ev_url in matched_urls or (ev_norm and ev_norm in matched_urls):
            content = str(ev.get("content") or "").strip()
            if content:
                snippets.append(content)

    return " ".join(snippets).strip(), True


def _place_aliases(place: str | None) -> tuple[str, ...]:
    raw = (place or "").strip()
    if not raw:
        return ()
    aliases: list[str] = []
    full = _canonical_token(raw)
    if full:
        aliases.append(full)
        if full in _PLACE_ALIAS_MAP:
            aliases.extend(_PLACE_ALIAS_MAP[full])
    first_part = _canonical_token(raw.split(",", 1)[0])
    if first_part and first_part not in aliases:
        aliases.append(first_part)
        if first_part in _PLACE_ALIAS_MAP:
            aliases.extend(_PLACE_ALIAS_MAP[first_part])
    # Deduplicate preserving longest/most specific first, ignoring trivial short tokens
    deduped = list(dict.fromkeys(a for a in aliases if len(a) >= 3))
    return tuple(deduped)


def _text_mentions_place(place: str | None, text_lower: str) -> bool:
    aliases = _place_aliases(place)
    if not aliases:
        return True
    for alias in aliases:
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", text_lower):
            return True
    return False


def _mode_keywords(canon_mode: CanonicalTransportMode) -> tuple[str, ...]:
    return {
        CanonicalTransportMode.AIR: (
            "flight",
            "flights",
            "air",
            "airline",
            "airlines",
            "airport",
            "fly",
        ),
        CanonicalTransportMode.RAIL: (
            "train",
            "trains",
            "rail",
            "railway",
            "railways",
            "shinkansen",
            "eurostar",
            "tgv",
            "amtrak",
            "irctc",
            "shatabdi",
            "vande bharat",
        ),
        CanonicalTransportMode.ROAD: (
            "bus",
            "buses",
            "coach",
            "coaches",
            "drive",
            "driving",
            "car",
            "road",
            "highway",
            "taxi",
        ),
        CanonicalTransportMode.WATER: ("ferry", "ferries", "boat", "ship", "catamaran", "crossing"),
        CanonicalTransportMode.MULTIMODAL: (
            "multimodal",
            "flight",
            "ferry",
            "train",
            "bus",
            "transfer",
        ),
        CanonicalTransportMode.LOCAL: ("metro", "subway", "tram", "bus", "taxi", "transit"),
    }.get(canon_mode, ("transport", "route"))


def _snippet_supports_route(
    snippet_text: str,
    *,
    mode: str,
    origin: str | None,
    destination: str | None,
) -> bool:
    low = snippet_text.lower()
    if not low.strip():
        return False
    canon = classify_transport_mode(mode)
    kws = _mode_keywords(canon)
    if not any(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low) for kw in kws):
        return False
    if destination and not _text_mentions_place(destination, low):
        return False
    if origin and not _text_mentions_place(origin, low):
        return False
    return True


def _source_supports_transport_route(
    matched_sources: list[ResearchSource],
    *,
    route: TransportRouteOption,
    dep: str | None,
    arr: str,
    snippet_text: str | None,
    has_explicit_evidence: bool,
) -> bool:
    """Confirm source provenance and (when evidence is supplied) actual route context."""
    if not matched_sources:
        return False
    if not has_explicit_evidence:
        # Legacy direct-fixture compatibility (evidence is None)
        return True
    if not snippet_text or not snippet_text.strip():
        # Explicitly empty evidence or empty snippets must NEVER establish route support.
        return False
    return _snippet_supports_route(
        snippet_text,
        mode=route.mode,
        origin=dep,
        destination=arr,
    )


def _claim_time_in_text(raw_time: str | None, text: str) -> bool:
    if not raw_time or not text:
        return False
    cleaned = raw_time.strip()
    m = _TIME_CLAIM_RE.match(cleaned)
    if not m:
        return bool(
            re.search(rf"(?<![a-z0-9]){re.escape(cleaned.lower())}(?![a-z0-9])", text.lower())
        )
    hour = int(m.group("h"))
    minute = int(m.group("m"))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return False
    ampm = (m.group("ampm") or "").lower().replace(".", "")
    candidates: list[tuple[int, int, str | None]] = [(hour, minute, ampm or None)]
    if not ampm and hour >= 13:
        candidates.append((hour - 12, minute, "pm"))
    elif not ampm and 1 <= hour <= 11:
        candidates.append((hour, minute, "am"))
    elif ampm == "pm" and 1 <= hour <= 11:
        candidates.append((hour + 12, minute, None))
    elif ampm == "am" and hour == 12:
        candidates.append((0, minute, None))

    low = text.lower()
    for ch, cm, cap in candidates:
        h_pat = f"0?{ch}" if ch < 10 else str(ch)
        base = rf"(?<!\d){h_pat}[:.]{cm:02d}(?!\d)"
        if cap:
            pat = rf"{base}(?:\s*{cap[0]}\.?{cap[1]}\.?)?"
        else:
            pat = base
        if re.search(pat, low):
            return True
    return False


def _claim_operator_in_text(operator: str | None, text: str) -> bool:
    if not operator or not text:
        return False
    low = text.lower()
    canon_op = _canonical_token(operator)
    if not canon_op:
        return False
    if re.search(rf"(?<![a-z0-9]){re.escape(canon_op)}(?![a-z0-9])", low):
        return True
    tokens = [t for t in canon_op.split() if len(t) >= 2 and t not in _GENERIC_OPERATOR_TOKENS]
    if not tokens:
        return False
    return all(re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", low) for tok in tokens)


def _claim_service_id_in_text(service_id: str | None, text: str) -> bool:
    if not service_id or not text:
        return False
    cleaned = service_id.strip().lstrip("#")
    if not cleaned:
        return False
    compact = re.sub(r"[\s-]+", "", cleaned.lower())
    low = text.lower()
    if re.search(rf"(?<![a-z0-9]){re.escape(cleaned.lower())}(?![a-z0-9])", low):
        return True
    if compact != cleaned.lower():
        compact_text = re.sub(r"[\s-]+", "", low)
        return compact in compact_text
    return False


def _parse_duration_minutes(duration_note: str | None) -> int | None:
    if not duration_note:
        return None
    low = duration_note.lower()
    m_hm = _DURATION_HM_RE.search(low)
    if m_hm:
        hours = float(m_hm.group("h"))
        mins = int(m_hm.group("m") or 0)
        return round(hours * 60) + mins
    m_only = _DURATION_M_ONLY_RE.search(low)
    if m_only:
        return int(m_only.group("m"))
    return None


def _claim_duration_in_text(duration_note: str | None, text: str) -> bool:
    if not duration_note or not text:
        return False
    cleaned = " ".join(duration_note.lower().split()).strip()
    low = " ".join(text.lower().split())
    if re.search(rf"(?<![a-z0-9]){re.escape(cleaned)}(?![a-z0-9])", low):
        return True
    claim_mins = _parse_duration_minutes(cleaned)
    if claim_mins is None or claim_mins <= 0:
        return False
    for match in _DURATION_HM_RE.finditer(low):
        span_mins = round(float(match.group("h")) * 60) + int(match.group("m") or 0)
        if span_mins == claim_mins:
            return True
    for match in _DURATION_M_ONLY_RE.finditer(low):
        if int(match.group("m")) == claim_mins:
            return True
    return False


def _claim_transfer_details_in_text(details: str | None, text: str) -> bool:
    if not details or not text:
        return False
    low = text.lower()
    canon = _canonical_token(details)
    if canon and re.search(rf"(?<![a-z0-9]){re.escape(canon)}(?![a-z0-9])", low):
        return True
    tokens = [
        t
        for t in canon.split()
        if len(t) >= 4 and t not in _STOPWORD_TOKENS and t not in _GENERIC_OPERATOR_TOKENS
    ]
    if not tokens:
        return False
    hits = sum(1 for tok in tokens if re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", low))
    required = len(tokens) if len(tokens) <= 2 else max(2, math.ceil(len(tokens) * 0.6))
    return hits >= required


def _claim_token_in_text(value: str | None, text: str) -> bool:
    if not value or not text:
        return False
    cleaned = " ".join(value.lower().split()).strip()
    if not cleaned:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(cleaned)}(?![a-z0-9])", text.lower()))


def _extract_monetary_candidates(
    text: str,
    *,
    context_text: str = "",
) -> list[tuple[float, str | None]]:
    """Extract all currency-anchored numeric prices/range bounds from evidence text."""
    candidates: list[tuple[float, str | None]] = []
    for regex in (_PREFIX_RANGE_RE, _SUFFIX_RANGE_RE):
        for match in regex.finditer(text):
            gd = match.groupdict()
            c_tok = gd.get("c1") or gd.get("c2")
            curr, amb = _resolve_currency_token(
                c_tok or "",
                full_text=text,
                context_text=context_text,
                context_currency=None,
            )
            eff_curr = None if amb else curr
            v1 = _parse_decimal(gd["n1"], gd.get("m1"))
            v2 = _parse_decimal(gd["n2"], gd.get("m2"))
            if v1 is not None:
                candidates.append((float(v1), eff_curr))
            if v2 is not None:
                candidates.append((float(v2), eff_curr))
            if v1 is not None and v2 is not None:
                candidates.append((float((v1 + v2) / Decimal("2")), eff_curr))

    for regex in (_PREFIX_SINGLE_RE, _SUFFIX_SINGLE_RE):
        for match in regex.finditer(text):
            gd = match.groupdict()
            curr, amb = _resolve_currency_token(
                gd["c"],
                full_text=text,
                context_text=context_text,
                context_currency=None,
            )
            eff_curr = None if amb else curr
            val = _parse_decimal(gd["num"], gd.get("mult"))
            if val is not None:
                candidates.append((float(val), eff_curr))
    return candidates


def _claim_price_in_text(
    amount: float | None,
    currency: str | None,
    text: str,
    *,
    context_text: str = "",
) -> bool:
    if amount is None or not text:
        return False
    target_curr = currency.upper() if currency else None
    candidates = _extract_monetary_candidates(text, context_text=context_text)
    for cand_amt, cand_curr in candidates:
        if math.isclose(cand_amt, float(amount), rel_tol=0.0, abs_tol=0.01):
            if target_curr and cand_curr and cand_curr != target_curr:
                continue
            return True
    return False


def _has_verified_schedule_evidence(
    *,
    dep_time: str | None,
    arr_time: str | None,
    matched_sources: list[ResearchSource],
    snippet_text: str | None,
    has_explicit_evidence: bool,
) -> bool:
    """Require official/transport/booking source AND explicit times corroborated in evidence."""
    if not has_explicit_evidence or not snippet_text:
        return False
    if not (dep_time and arr_time):
        return False
    has_sched_source = any(
        s.category in (SourceCategory.OFFICIAL, SourceCategory.TRANSPORT, SourceCategory.BOOKING)
        or any(dom in (s.domain or "").lower() for dom in _OFFICIAL_TRANSPORT_DOMAINS)
        for s in matched_sources
    )
    if not has_sched_source:
        return False
    return _claim_time_in_text(dep_time, snippet_text) and _claim_time_in_text(
        arr_time, snippet_text
    )


def _lookup_ferry_topology(
    dep: str | None,
    arr: str | None,
    *,
    ferry_topology: FerryTopologyAssessment | None = None,
    ferry_topologies: Mapping[tuple[str, str], FerryTopologyAssessment] | None = None,
) -> FerryTopologyAssessment | None:
    if ferry_topology is not None:
        return ferry_topology
    if not ferry_topologies or not dep or not arr:
        return None
    key = (" ".join(dep.lower().split()), " ".join(arr.lower().split()))
    return ferry_topologies.get(key)


def _lookup_road_routing(
    dep: str | None,
    arr: str | None,
    *,
    mode: str | None,
    road_routing: RoadRoutingMetadata | None = None,
    road_routes: Mapping[tuple[str, str], RoadRoutingMetadata] | None = None,
) -> RoadRoutingMetadata | None:
    if classify_transport_mode(mode) != CanonicalTransportMode.ROAD:
        return None
    if road_routing is not None:
        return road_routing
    if not road_routes or not dep or not arr:
        return None
    key = (" ".join(dep.lower().split()), " ".join(arr.lower().split()))
    return road_routes.get(key)


def _normalize_segments(
    route: TransportRouteOption,
    *,
    dep: str,
    arr: str,
    source_map: dict[str, ResearchSource],
    evidence: Sequence[dict[str, Any]] | None,
    ferry_topologies: Mapping[tuple[str, str], FerryTopologyAssessment] | None = None,
    road_routes: Mapping[tuple[str, str], RoadRoutingMetadata] | None = None,
) -> list[TransportSegment]:
    if not route.segments:
        return []
    out: list[TransportSegment] = []
    for seg in route.segments[:6]:
        seg_dep = (seg.origin or dep or "").strip() or None
        seg_arr = (seg.destination or arr or "").strip() or None
        seg_ferry = _lookup_ferry_topology(seg_dep, seg_arr, ferry_topologies=ferry_topologies)
        seg_feas = assess_corridor_feasibility(
            seg_dep,
            seg_arr,
            mode=seg.mode,
            ferry_topology=seg_ferry,
        )
        if seg_feas.status == FeasibilityStatus.INFEASIBLE:
            continue
        seg_matched = [source_map[sid] for sid in seg.source_ids if sid in source_map]
        seg_snippet, has_explicit = _collect_matched_evidence_text(seg_matched, evidence)

        if has_explicit:
            seg_supported = bool(
                seg_matched
                and seg_snippet
                and _snippet_supports_route(
                    seg_snippet,
                    mode=seg.mode,
                    origin=seg_dep,
                    destination=seg_arr,
                )
            )
        else:
            seg_supported = bool(seg_matched)

        seg_road = seg.road_routing or _lookup_road_routing(
            seg_dep,
            seg_arr,
            mode=seg.mode,
            road_routes=road_routes,
        )
        if not seg_supported:
            out.append(
                seg.model_copy(
                    update={
                        "origin": seg_dep,
                        "destination": seg_arr,
                        "operator": None,
                        "duration_note": None,
                        "transfer_details": None,
                        "schedule_status": ScheduleStatus.UNAVAILABLE,
                        "price_amount": None,
                        "price_currency": None,
                        "price_status": BookingPriceStatus.UNAVAILABLE,
                        "road_routing": seg_road,
                        "source_ids": [],
                        "source_urls": [],
                    }
                )
            )
            continue

        if has_explicit and seg_snippet is not None:
            seg_op = seg.operator if _claim_operator_in_text(seg.operator, seg_snippet) else None
            seg_dur = (
                seg.duration_note
                if _claim_duration_in_text(seg.duration_note, seg_snippet)
                else None
            )
            seg_tx = (
                seg.transfer_details
                if _claim_transfer_details_in_text(seg.transfer_details, seg_snippet)
                else None
            )
            price_ok = _claim_price_in_text(
                seg.price_amount,
                seg.price_currency,
                seg_snippet,
                context_text=f"{seg_dep or ''} {seg_arr or ''}".strip(),
            )
            seg_price_amt = seg.price_amount if price_ok else None
            seg_price_curr = seg.price_currency if seg_price_amt is not None else None
            has_sched_src = any(
                s.category
                in (SourceCategory.OFFICIAL, SourceCategory.TRANSPORT, SourceCategory.BOOKING)
                or any(dom in (s.domain or "").lower() for dom in _OFFICIAL_TRANSPORT_DOMAINS)
                for s in seg_matched
            )
            time_pairs = re.findall(r"(?<!\d)\d{1,2}[:.]\d{2}(?!\d)", seg_snippet)
            seg_schedule = (
                ScheduleStatus.VERIFIED
                if seg.schedule_status == ScheduleStatus.VERIFIED
                and has_sched_src
                and len(time_pairs) >= 2
                else ScheduleStatus.UNAVAILABLE
            )
        else:
            seg_op = seg.operator
            seg_dur = seg.duration_note
            seg_tx = seg.transfer_details
            seg_price_amt = seg.price_amount
            seg_price_curr = seg.price_currency if seg_price_amt is not None else None
            seg_schedule = ScheduleStatus.UNAVAILABLE

        seg_price_status = (
            BookingPriceStatus.SOURCED_INDICATIVE
            if seg_price_amt is not None
            else BookingPriceStatus.UNAVAILABLE
        )
        out.append(
            seg.model_copy(
                update={
                    "origin": seg_dep,
                    "destination": seg_arr,
                    "operator": seg_op,
                    "duration_note": seg_dur,
                    "transfer_details": seg_tx,
                    "schedule_status": seg_schedule,
                    "price_amount": seg_price_amt,
                    "price_currency": seg_price_curr,
                    "price_status": seg_price_status,
                    "road_routing": seg_road,
                    "source_ids": [s.id for s in seg_matched][:4],
                    "source_urls": [s.url for s in seg_matched if s.url][:4],
                }
            )
        )
    return out


def validate_and_normalize_route(
    route: TransportRouteOption,
    *,
    default_origin: str | None,
    default_destination: str,
    source_map: dict[str, ResearchSource],
    now: datetime,
    evidence: Sequence[dict[str, Any]] | None = None,
    ferry_topology: FerryTopologyAssessment | None = None,
    ferry_topologies: Mapping[tuple[str, str], FerryTopologyAssessment] | None = None,
    road_routing: RoadRoutingMetadata | None = None,
    road_routes: Mapping[tuple[str, str], RoadRoutingMetadata] | None = None,
) -> tuple[TransportRouteOption | None, str | None]:
    """Validate corridor feasibility and corroborate individual route/segment claims."""
    dep = (route.departure_location or default_origin or "").strip() or None
    arr = (route.arrival_location or default_destination or "").strip()
    eff_ferry = _lookup_ferry_topology(
        dep,
        arr,
        ferry_topology=ferry_topology,
        ferry_topologies=ferry_topologies,
    )
    feasibility = assess_corridor_feasibility(
        dep,
        arr,
        mode=route.mode,
        ferry_topology=eff_ferry,
    )

    if feasibility.status == FeasibilityStatus.INFEASIBLE:
        return None, feasibility.reason

    matched = [source_map[sid] for sid in route.source_ids if sid in source_map]
    snippet_text, has_explicit = _collect_matched_evidence_text(matched, evidence)
    route_supported = _source_supports_transport_route(
        matched,
        route=route,
        dep=dep,
        arr=arr,
        snippet_text=snippet_text,
        has_explicit_evidence=has_explicit,
    )

    raw_listing = sanitize_external_url(route.listing_url)
    listing_url = (
        raw_listing
        if route_supported
        and raw_listing
        and classify_external_link_url(raw_listing) in ("direct_booking", "official_provider")
        else None
    )
    if route_supported and not listing_url:
        for src in matched:
            if any(dom in (src.domain or "").lower() for dom in _OFFICIAL_TRANSPORT_DOMAINS) or (
                src.category
                in (SourceCategory.OFFICIAL, SourceCategory.TRANSPORT, SourceCategory.BOOKING)
            ):
                cand_url = sanitize_external_url(src.url)
                if cand_url and classify_external_link_url(cand_url) in (
                    "direct_booking",
                    "official_provider",
                ):
                    listing_url = cand_url
                    break

    if not route_supported:
        # Never preserve fabricated operators, train numbers, times, or URLs without support.
        # Only legacy direct-fixture callers (evidence is None) preserve explicit price_amount.
        preserve_explicit_estimate = (not has_explicit) and route.price_amount is not None
        eff_unverified_amount = route.price_amount if preserve_explicit_estimate else None
        eff_unverified_currency = (
            route.price_currency if preserve_explicit_estimate and route.price_currency else None
        )
        eff_unverified_price_status = (
            BookingPriceStatus.ESTIMATED
            if preserve_explicit_estimate
            else BookingPriceStatus.UNAVAILABLE
        )
        cleaned_segments = _normalize_segments(
            route,
            dep=dep or "",
            arr=arr,
            source_map=source_map,
            evidence=evidence,
            ferry_topologies=ferry_topologies,
            road_routes=road_routes,
        )
        eff_road = route.road_routing or _lookup_road_routing(
            dep,
            arr,
            mode=route.mode,
            road_routing=road_routing,
            road_routes=road_routes,
        )
        return (
            route.model_copy(
                update={
                    "departure_location": dep,
                    "arrival_location": arr,
                    "origin_code": None,
                    "destination_code": None,
                    "operator": None,
                    "train_number": None,
                    "departure_time": None,
                    "arrival_time": None,
                    "duration_note": None,
                    "stops": None,
                    "cabin_or_class": None,
                    "price_amount": eff_unverified_amount,
                    "price_min": None,
                    "price_max": None,
                    "price_currency": eff_unverified_currency,
                    "price_note": (
                        feasibility.reason
                        or "Specific route details, schedules, and fares could not be verified "
                        "from retrieved sources."
                    )[:200],
                    "price_status": eff_unverified_price_status,
                    "feasibility_status": feasibility.status,
                    "feasibility_note": feasibility.reason,
                    "route_support_status": RouteSupportStatus.UNVERIFIED,
                    "schedule_status": ScheduleStatus.UNAVAILABLE,
                    "segments": cleaned_segments,
                    "road_routing": eff_road,
                    "listing_url": None,
                    "source_ids": [],
                    "source_urls": [],
                    "confidence_status": DataConfidence.UNKNOWN,
                    "last_researched_at": route.last_researched_at or now,
                }
            ),
            None,
        )

    parsed_money = resolve_explicit_or_parsed_money(
        explicit_amount=route.price_amount,
        explicit_currency=route.price_currency,
        note=route.price_note,
        context_text=f"{dep or ''} {arr}".strip(),
        context_currency=None,
        default_scope=(route.price_scope.value if route.price_scope else "round_trip"),
    )
    eff_amount = (
        float(parsed_money.amount) if parsed_money.amount is not None else route.price_amount
    )
    eff_min = (
        float(parsed_money.amount_min) if parsed_money.amount_min is not None else route.price_min
    )
    eff_max = (
        float(parsed_money.amount_max) if parsed_money.amount_max is not None else route.price_max
    )
    eff_currency = parsed_money.currency or route.price_currency

    if has_explicit and snippet_text is not None:
        # Independently verify every claim against matched evidence snippet text.
        eff_operator = (
            route.operator if _claim_operator_in_text(route.operator, snippet_text) else None
        )
        eff_train_number = (
            route.train_number
            if _claim_service_id_in_text(route.train_number, snippet_text)
            else None
        )
        eff_duration = (
            route.duration_note
            if _claim_duration_in_text(route.duration_note, snippet_text)
            else None
        )
        eff_dep_time = (
            route.departure_time
            if _claim_time_in_text(route.departure_time, snippet_text)
            else None
        )
        eff_arr_time = (
            route.arrival_time if _claim_time_in_text(route.arrival_time, snippet_text) else None
        )
        eff_origin_code = (
            route.origin_code if _claim_token_in_text(route.origin_code, snippet_text) else None
        )
        eff_dest_code = (
            route.destination_code
            if _claim_token_in_text(route.destination_code, snippet_text)
            else None
        )
        eff_cabin = (
            route.cabin_or_class
            if _claim_token_in_text(route.cabin_or_class, snippet_text)
            else None
        )
        eff_stops = route.stops
        if eff_stops is not None:
            low_snip = snippet_text.lower()
            if eff_stops == 0:
                if not any(k in low_snip for k in ("non-stop", "nonstop", "direct")):
                    eff_stops = None
            elif not re.search(rf"\b{eff_stops}\s*stop", low_snip):
                eff_stops = None

        ctx = f"{dep or ''} {arr}".strip()
        if eff_amount is not None and not _claim_price_in_text(
            eff_amount, eff_currency, snippet_text, context_text=ctx
        ):
            eff_amount = None
            eff_min = None
            eff_max = None
            eff_currency = None
        else:
            if eff_min is not None and not _claim_price_in_text(
                eff_min, eff_currency, snippet_text, context_text=ctx
            ):
                eff_min = None
            if eff_max is not None and not _claim_price_in_text(
                eff_max, eff_currency, snippet_text, context_text=ctx
            ):
                eff_max = None

        schedule_status = (
            ScheduleStatus.VERIFIED
            if _has_verified_schedule_evidence(
                dep_time=eff_dep_time,
                arr_time=eff_arr_time,
                matched_sources=matched,
                snippet_text=snippet_text,
                has_explicit_evidence=True,
            )
            else ScheduleStatus.UNAVAILABLE
        )
        if schedule_status != ScheduleStatus.VERIFIED:
            if eff_dep_time and not eff_arr_time:
                eff_dep_time = None
            if eff_arr_time and not eff_dep_time:
                eff_arr_time = None
        eff_price_note = (
            route.price_note
            if eff_amount is not None
            else ("Fare not verified in retrieved sources." if route.price_note else None)
        )
    else:
        eff_operator = route.operator
        eff_train_number = route.train_number
        eff_duration = route.duration_note
        eff_dep_time = route.departure_time
        eff_arr_time = route.arrival_time
        eff_origin_code = route.origin_code
        eff_dest_code = route.destination_code
        eff_cabin = route.cabin_or_class
        eff_stops = route.stops
        eff_price_note = route.price_note
        schedule_status = ScheduleStatus.UNAVAILABLE

    price_status = (
        BookingPriceStatus.SOURCED_INDICATIVE
        if eff_amount is not None
        else BookingPriceStatus.UNAVAILABLE
    )

    oldest = max(
        (
            now
            - (
                s.retrieved_at.replace(tzinfo=UTC)
                if s.retrieved_at.tzinfo is None
                else s.retrieved_at
            )
        ).days
        for s in matched
    )
    has_official_or_transport = any(
        any(dom in (s.domain or "").lower() for dom in _OFFICIAL_TRANSPORT_DOMAINS)
        or s.category in (SourceCategory.OFFICIAL, SourceCategory.TRANSPORT)
        for s in matched
    )
    has_verified_source = any(s.verification == VerificationStatus.VERIFIED for s in matched)

    if oldest > 90:
        confidence = DataConfidence.OUTDATED_POSSIBLE
    elif feasibility.status == FeasibilityStatus.UNKNOWN:
        confidence = DataConfidence.ESTIMATED
    elif (has_official_or_transport or has_verified_source) and (
        schedule_status == ScheduleStatus.VERIFIED
        or (price_status == BookingPriceStatus.SOURCED_INDICATIVE and listing_url is not None)
    ):
        confidence = DataConfidence.VERIFIED
    else:
        # Guide-only routes or routes lacking verified schedules/fares stay ESTIMATED.
        confidence = DataConfidence.ESTIMATED

    cleaned_segments = _normalize_segments(
        route,
        dep=dep or "",
        arr=arr,
        source_map=source_map,
        evidence=evidence,
        ferry_topologies=ferry_topologies,
        road_routes=road_routes,
    )
    eff_road = route.road_routing or _lookup_road_routing(
        dep,
        arr,
        mode=route.mode,
        road_routing=road_routing,
        road_routes=road_routes,
    )

    return (
        route.model_copy(
            update={
                "departure_location": dep,
                "arrival_location": arr,
                "origin_code": eff_origin_code,
                "destination_code": eff_dest_code,
                "operator": eff_operator,
                "train_number": eff_train_number,
                "departure_time": eff_dep_time,
                "arrival_time": eff_arr_time,
                "duration_note": eff_duration,
                "stops": eff_stops,
                "cabin_or_class": eff_cabin,
                "listing_url": listing_url,
                "price_amount": eff_amount,
                "price_currency": eff_currency,
                "price_min": eff_min,
                "price_max": eff_max,
                "price_note": eff_price_note,
                "price_status": price_status,
                "feasibility_status": feasibility.status,
                "feasibility_note": feasibility.reason,
                "route_support_status": RouteSupportStatus.SUPPORTED,
                "schedule_status": schedule_status,
                "segments": cleaned_segments,
                "road_routing": eff_road,
                "confidence_status": confidence,
                "last_researched_at": route.last_researched_at or now,
                "source_ids": [s.id for s in matched][:4],
                "source_urls": [s.url for s in matched if s.url][:4],
            }
        ),
        None,
    )


def validate_transport_options(
    options: list[TransportOption],
    *,
    origin: str | None,
    destination: str,
) -> list[TransportOption]:
    """Filter impossible cross-water continuous options and annotate feasibility honestly."""
    out: list[TransportOption] = []
    for opt in options:
        mode_low = opt.mode.lower()
        is_local = any(
            k in mode_low
            for k in (
                "local",
                "getting around",
                "station",
                "bus_station",
                "airport",
                "taxi",
                "metro",
                "ferry_terminal",
            )
        )
        if is_local or not origin:
            d_geo = resolve_transport_place(destination)
            if (
                not origin
                and d_geo is not None
                and d_geo.no_passenger_rail
                and classify_transport_mode(opt.mode) == CanonicalTransportMode.RAIL
                and not is_local
            ):
                continue
            out.append(
                opt.model_copy(
                    update={
                        "feasibility_status": (
                            FeasibilityStatus.FEASIBLE if is_local else FeasibilityStatus.UNKNOWN
                        )
                    }
                )
            )
            continue

        feasibility = assess_corridor_feasibility(origin, destination, mode=opt.mode)
        if feasibility.status == FeasibilityStatus.INFEASIBLE:
            canon = classify_transport_mode(opt.mode)
            if canon in {
                CanonicalTransportMode.RAIL,
                CanonicalTransportMode.ROAD,
                CanonicalTransportMode.WATER,
            }:
                desc_low = opt.description.lower()
                if canon == CanonicalTransportMode.RAIL and any(
                    w in desc_low for w in ("flight", "airport", "fly", "air ")
                ):
                    out.append(
                        opt.model_copy(
                            update={
                                "feasibility_status": FeasibilityStatus.MULTIMODAL_REQUIRED,
                                "feasibility_note": feasibility.reason,
                            }
                        )
                    )
                    continue
                continue

        out.append(
            opt.model_copy(
                update={
                    "feasibility_status": feasibility.status,
                    "feasibility_note": feasibility.reason,
                }
            )
        )
    return out


__all__ = [
    "CanonicalTransportMode",
    "CorridorFeasibility",
    "TransportPlaceGeo",
    "assess_corridor_feasibility",
    "classify_transport_mode",
    "destination_lacks_passenger_rail",
    "is_indian_rail_corridor",
    "is_unresolved_cross_border_rail_corridor",
    "resolve_transport_place",
    "validate_and_normalize_route",
    "validate_transport_options",
]
