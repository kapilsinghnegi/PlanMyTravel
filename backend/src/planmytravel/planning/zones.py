"""Place identity normalization, geographic zone detection, and excursion separation.

Works deterministically across global destinations without hardcoding city rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from planmytravel.planning.geo.distance import DistanceCalculator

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


def extract_zone_label(
    *,
    location: str | None,
    explicit_zone: str | None,
    destination: str,
) -> str:
    """Derive a clean, human-readable geographic zone label."""
    if explicit_zone and explicit_zone.strip():
        return " ".join(explicit_zone.strip().split())

    dest_clean = destination.strip().lower()
    if not location or not location.strip():
        return f"Central {destination.strip()}"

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
        return f"Central {destination.strip()}"

    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if len(parts) > 1 and parts[-1].lower() == dest_clean:
        parts = parts[:-1]

    zone = parts[0] if parts else cleaned
    if zone.lower() in {"city centre", "city center", "downtown", "centre", "center", dest_clean}:
        return f"Central {destination.strip()}"
    if dest_clean in zone.lower() and ("outskirt" in zone.lower() or "city" in zone.lower()):
        return f"{destination.strip()} Surroundings"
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
    if (
        city_center is not None
        and DistanceCalculator.is_valid_coordinate(latitude, longitude)
        and DistanceCalculator.is_valid_coordinate(city_center[0], city_center[1])
    ):
        coord_km = DistanceCalculator.haversine_distance(
            city_center[0], city_center[1], latitude, longitude
        )

    effective_km = coord_km if coord_km is not None else mentioned_km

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
        if zone_name.lower() == f"central {destination.strip().lower()}" and name.strip():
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
            zone_name.lower() != f"central {destination.strip().lower()}"
            and destination.lower() not in zone_name.lower()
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
