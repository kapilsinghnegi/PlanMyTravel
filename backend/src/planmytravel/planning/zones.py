"""Place identity normalization, geographic zone detection, and excursion separation.

Works deterministically across global destinations without hardcoding city rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import parse_destination_location, sanitize_coordinates

_PARENS_RE = re.compile(r"\([^)]*\)")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_KM_DISTANCE_RE = re.compile(r"(?:~|approx\.?|around|about)?\s*(\d+(?:\.\d+)?)\s*km\b", re.I)
_HOURS_DRIVE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?)?\s*hours?\s*(?:drive|away|from)", re.I
)

_NOISE_SUFFIXES = (
    "visit",
    "tour",
    "excursion",
    "day trip",
    "trip",
    "sightseeing",
)

EXCURSION_DISTANCE_THRESHOLD_KM = 28.0


def normalize_place_identity(name: str) -> str:
    """Normalize a place name into a canonical identity key for deduplication.

    Handles variants such as:
    - "Robber's Cave (Guchhupani)" vs "Robbers Cave"
    - "Tiger Falls Trek (near Chakrata)" vs "Tiger Falls"
    """
    base = _PARENS_RE.sub(" ", name.lower())
    base = base.replace("'", "").replace("\u2019", "")
    base = _NON_ALNUM_RE.sub(" ", base)
    tokens = [tok for tok in base.split() if tok]
    while tokens and tokens[-1] in _NOISE_SUFFIXES:
        tokens.pop()
    # Keep "trek" distinct only if it's the main noun, strip trailing "trek" for place identity
    if len(tokens) > 1 and tokens[-1] == "trek":
        tokens.pop()
    return " ".join(tokens)


def extract_mentioned_distance_km(text: str | None) -> float | None:
    """Extract an explicit kilometer distance mention such as '~90 km from Dehradun'."""
    if not text:
        return None
    matches = _KM_DISTANCE_RE.findall(text)
    if not matches:
        return None
    try:
        return max(float(m) for m in matches)
    except ValueError:
        return None


def _default_destination_zone(destination: str) -> str:
    """Return 'Central <City>' for city destinations, or the real region/country name if broad."""
    parsed = parse_destination_location(destination)
    if parsed is None:
        return destination.strip() or "Destination"
    if parsed.location_type in ("country", "region"):
        if parsed.location_type == "country":
            return parsed.country_name or parsed.name
        return parsed.name
    city_label = parsed.city or parsed.name
    return f"Central {city_label}"


def extract_zone_label(
    *,
    location: str | None,
    explicit_zone: str | None,
    destination: str,
) -> str:
    """Derive a clean, human-readable geographic zone label without promoting countries."""
    parsed_dest = parse_destination_location(destination)
    is_broad_dest = bool(parsed_dest and parsed_dest.location_type in ("country", "region"))
    dest_clean = destination.strip().lower()
    dest_city_clean = (
        (parsed_dest.city or parsed_dest.name).lower() if parsed_dest else dest_clean
    )

    if explicit_zone and explicit_zone.strip():
        clean_explicit = " ".join(explicit_zone.strip().split())
        # Guard against synthetic "Central <Country>" or "<Country> Surroundings" values
        if is_broad_dest and clean_explicit.lower() in {
            f"central {dest_clean}",
            f"{dest_clean} surroundings",
            f"central {dest_city_clean}",
            f"{dest_city_clean} surroundings",
        }:
            return _default_destination_zone(destination)
        return clean_explicit

    if not location or not location.strip():
        return _default_destination_zone(destination)

    raw = " ".join(location.strip().split())
    # Strip leading prepositions like "Near ", "South-west of "
    cleaned = re.sub(
        r"^(?:near|in|at|around|north|south|east|west|north-?east|north-?west|south-?east|south-?west)\s+(?:of\s+)?",
        "",
        raw,
        flags=re.I,
    )
    # Remove "~90 km from ..." suffixes
    cleaned = re.sub(
        r",?\s*(?:~|approx\.?)?\s*\d+(?:\.\d+)?\s*km\s+from\s+.*$", "", cleaned, flags=re.I
    )
    cleaned = cleaned.strip(" ,.-")
    if not cleaned:
        return _default_destination_zone(destination)

    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if len(parts) > 1 and parts[-1].lower() in {dest_clean, dest_city_clean}:
        parts = parts[:-1]

    zone = parts[0] if parts else cleaned
    if zone.lower() in {
        "city centre",
        "city center",
        "downtown",
        "centre",
        "center",
        dest_clean,
        dest_city_clean,
    }:
        return _default_destination_zone(destination)
    if (dest_clean in zone.lower() or dest_city_clean in zone.lower()) and (
        "outskirt" in zone.lower() or "city" in zone.lower()
    ):
        if is_broad_dest:
            return _default_destination_zone(destination)
        city_label = parsed_dest.city or parsed_dest.name if parsed_dest else destination.strip()
        return f"{city_label} Surroundings"
    return zone[:80]


@dataclass(frozen=True)
class ZoneClassification:
    """Geographic zone and excursion status for a research/itinerary entity."""

    zone_name: str
    is_excursion: bool
    distance_tier: str  # "city_core" | "suburban" | "excursion"
    estimated_distance_from_center_km: float | None = None


def classify_geographic_zone(
    *,
    name: str,
    description: str = "",
    location: str | None = None,
    explicit_zone: str | None = None,
    destination: str,
    latitude: float | None = None,
    longitude: float | None = None,
    city_center: tuple[float, float] | None = None,
    estimated_duration_minutes: int | None = None,
    explicit_is_day_trip: bool = False,
) -> ZoneClassification:
    """Classify an entity into a city zone, suburban zone, or distant day-trip excursion."""
    zone_name = extract_zone_label(
        location=location,
        explicit_zone=explicit_zone,
        destination=destination,
    )

    combined_raw = f"{name} {location or ''} {description}".lower()
    combined_text = re.sub(r"[\u2010-\u2015\u2212]", "-", combined_raw)
    mentioned_km = extract_mentioned_distance_km(combined_text)

    coord_km: float | None = None
    parsed_dest = parse_destination_location(destination)
    allow_center_dist = not (parsed_dest and parsed_dest.location_type in ("country", "region"))
    s_lat, s_lon, _, _ = sanitize_coordinates(latitude, longitude)
    if (
        allow_center_dist
        and city_center is not None
        and s_lat is not None
        and s_lon is not None
        and DistanceCalculator.is_valid_coordinate(city_center[0], city_center[1])
    ):
        coord_km = DistanceCalculator.haversine_distance(
            city_center[0], city_center[1], s_lat, s_lon
        )

    effective_km = coord_km if coord_km is not None else mentioned_km
    default_core = _default_destination_zone(destination).lower()

    is_excursion = bool(explicit_is_day_trip)
    if effective_km is not None and effective_km >= EXCURSION_DISTANCE_THRESHOLD_KM:
        is_excursion = True
    if estimated_duration_minutes is not None and estimated_duration_minutes >= 360:
        is_excursion = True
    if any(
        marker in combined_text
        for marker in (
            "day trip",
            "full day",
            "full-day",
            "overnight",
            "excursion",
            "hill-station",
            "hill station",
        )
    ):
        is_excursion = True
    if _HOURS_DRIVE_RE.search(combined_text):
        is_excursion = True

    if is_excursion:
        if zone_name.lower() == default_core and name.strip():
            excursion_label = re.sub(r"[\u2010-\u2015\u2212]", "-", name).strip()
            excursion_label = re.sub(
                r"\b(?:hill[- ]station|day[- ]?trip|excursion|visit|tour|trek)\b",
                "",
                excursion_label,
                flags=re.I,
            )
            excursion_label = " ".join(excursion_label.split()).strip(" ,.-")
            if excursion_label:
                zone_name = excursion_label[:60]
        tier = "excursion"
    elif (
        (effective_km is not None and effective_km >= 6.0)
        or any(
            k in combined_text for k in ("outskirts", "suburb", "clement town", "valley", "ridge")
        )
        or (
            zone_name.lower() != default_core
            and destination.lower() not in zone_name.lower()
            and not (parsed_dest and parsed_dest.location_type in ("country", "region"))
        )
    ):
        tier = "suburban"
    else:
        tier = "city_core"

    return ZoneClassification(
        zone_name=zone_name,
        is_excursion=is_excursion,
        distance_tier=tier,
        estimated_distance_from_center_km=round(effective_km, 1)
        if effective_km is not None
        else None,
    )


__all__ = [
    "EXCURSION_DISTANCE_THRESHOLD_KM",
    "ZoneClassification",
    "classify_geographic_zone",
    "extract_mentioned_distance_km",
    "extract_zone_label",
    "normalize_place_identity",
]
