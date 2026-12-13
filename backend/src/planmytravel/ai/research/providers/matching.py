"""Conservative multi-signal entity matching between Wikivoyage listings and OSM POIs.

Matches are intentionally strict to avoid false merges across chain branches,
common generic names, or incompatible categories. Geographic enrichment never
upgrades reliability beyond ``ReliabilityState.ESTIMATED`` and always preserves
attribution for both sources.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from planmytravel.ai.research.providers.contracts import ProviderCategory, ProviderItem
from planmytravel.ai.research.sources import normalize_url
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import sanitize_coordinates
from planmytravel.planning.zones import normalize_place_identity

DEFAULT_MAX_MATCH_DISTANCE_METERS = 350.0
DEFAULT_FUZZY_DISTANCE_METERS = 150.0

# Generic category words stripped when checking name specificity so two
# distinct places named "Hotel Royal" vs "Hotel Grand" never match on "hotel".
_GENERIC_PLACE_WORDS = frozenset(
    {
        "hotel",
        "hostel",
        "inn",
        "resort",
        "guest",
        "guesthouse",
        "house",
        "apartment",
        "restaurant",
        "cafe",
        "coffee",
        "shop",
        "bar",
        "pub",
        "bistro",
        "kitchen",
        "temple",
        "shrine",
        "museum",
        "park",
        "garden",
        "palace",
        "castle",
        "station",
        "market",
        "center",
        "centre",
        "the",
        "and",
        "of",
        "in",
        "at",
    }
)
_ADDRESS_STOPWORDS = frozenset({"st", "street", "rd", "road", "ave", "avenue", "ku", "chome"})

_WIKIVOYAGE_CATEGORY_COMPATIBILITY: dict[str, frozenset[ProviderCategory]] = {
    "see": frozenset({ProviderCategory.ATTRACTIONS}),
    "do": frozenset({ProviderCategory.ATTRACTIONS}),
    "eat": frozenset({ProviderCategory.RESTAURANTS}),
    "sleep": frozenset({ProviderCategory.ACCOMMODATION}),
}


@dataclass(frozen=True, slots=True)
class MatchedPlaceRecord:
    """A high-confidence match linking a Wikivoyage item and an OSM POI."""

    wikivoyage_item: ProviderItem
    osm_item: ProviderItem
    match_confidence: float
    distance_meters: float | None
    signals: tuple[str, ...]
    # Enriched attributes preserving Wikivoyage's original content & reliability
    latitude: float | None
    longitude: float | None
    address: str | None
    opening_hours: str | None
    website: str | None
    wikivoyage_url: str | None
    osm_url: str | None


@dataclass(frozen=True, slots=True)
class EntityMatchResult:
    """Outcome of conservative Wikivoyage-to-OSM entity matching."""

    matched: tuple[MatchedPlaceRecord, ...] = field(default_factory=tuple)
    unmatched_wikivoyage: tuple[ProviderItem, ...] = field(default_factory=tuple)
    unmatched_osm: tuple[ProviderItem, ...] = field(default_factory=tuple)
    rejected_ambiguous: int = 0


def _normalized_tokens(text: str | None, *, strip_generic: bool = True) -> set[str]:
    if not text:
        return set()
    raw_tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not strip_generic:
        return {tok for tok in raw_tokens if len(tok) >= 2}
    specific = {tok for tok in raw_tokens if len(tok) >= 2 and tok not in _GENERIC_PLACE_WORDS}
    return specific or {tok for tok in raw_tokens if len(tok) >= 2}


def _name_similarity(name_a: str, name_b: str) -> tuple[bool, float]:
    """Return (exact_match, similarity_score in [0, 1])."""
    norm_a = normalize_place_identity(name_a)
    norm_b = normalize_place_identity(name_b)
    if not norm_a or not norm_b:
        return False, 0.0
    if norm_a == norm_b:
        return True, 1.0

    toks_a = _normalized_tokens(name_a, strip_generic=True)
    toks_b = _normalized_tokens(name_b, strip_generic=True)
    if not toks_a or not toks_b:
        return False, 0.0

    overlap = toks_a & toks_b
    if not overlap:
        return False, 0.0
    union = toks_a | toks_b
    jaccard = len(overlap) / len(union)
    # Prevent "Starbucks Shinjuku" matching "Starbucks Shibuya" when distinguishing tokens differ.
    if toks_a != toks_b and len(toks_a) >= 2 and len(toks_b) >= 2:
        diff_a = toks_a - toks_b
        diff_b = toks_b - toks_a
        if diff_a and diff_b and jaccard < 0.75:
            return False, jaccard * 0.5
    return False, jaccard


def _website_key(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = normalize_url(url)
    if not cleaned:
        return None
    parts = urlsplit(cleaned)
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if not host:
        return None
    return f"{host}{path}"


def _address_overlap(addr_a: str | None, addr_b: str | None) -> bool:
    if not addr_a or not addr_b:
        return False
    toks_a = {
        t for t in _normalized_tokens(addr_a, strip_generic=False) if t not in _ADDRESS_STOPWORDS
    }
    toks_b = {
        t for t in _normalized_tokens(addr_b, strip_generic=False) if t not in _ADDRESS_STOPWORDS
    }
    if not toks_a or not toks_b:
        return False
    shared = toks_a & toks_b
    # Require >= 2 shared address tokens or a shared numeric/street identifier
    if len(shared) >= 2:
        return True
    return any(tok.isdigit() or len(tok) >= 5 for tok in shared) and len(shared) >= 1


def _are_categories_compatible(wv_item: ProviderItem, osm_item: ProviderItem) -> bool:
    wv_ltype = str((wv_item.data or {}).get("listing_type") or "").lower().strip()
    osm_cat_raw = str((osm_item.data or {}).get("category") or "").lower().strip()
    if not wv_ltype or not osm_cat_raw:
        return False
    allowed = _WIKIVOYAGE_CATEGORY_COMPATIBILITY.get(wv_ltype)
    if not allowed:
        return False
    try:
        osm_cat = ProviderCategory(osm_cat_raw)
    except ValueError:
        return False
    return osm_cat in allowed


def _item_coords(item: ProviderItem) -> tuple[float | None, float | None]:
    data = item.data or {}
    lat, lon, _, _ = sanitize_coordinates(
        data.get("latitude"), data.get("longitude"), reject_null_island=True
    )
    return lat, lon


def _score_candidate_pair(
    wv_item: ProviderItem,
    osm_item: ProviderItem,
    *,
    max_distance_meters: float,
    fuzzy_distance_meters: float,
) -> tuple[float, float | None, tuple[str, ...]] | None:
    """Evaluate a candidate Wikivoyage-OSM pair, returning None if unsafe."""
    if not _are_categories_compatible(wv_item, osm_item):
        return None

    wv_data = wv_item.data or {}
    osm_data = osm_item.data or {}

    wv_name = str(wv_data.get("name") or wv_item.title or "").strip()
    osm_name = str(osm_data.get("name") or osm_item.title or "").strip()
    osm_name_en = str(osm_data.get("name_en") or "").strip()

    exact, name_sim = _name_similarity(wv_name, osm_name)
    if osm_name_en:
        en_exact, en_sim = _name_similarity(wv_name, osm_name_en)
        exact = exact or en_exact
        name_sim = max(name_sim, en_sim)

    if not exact and name_sim < 0.72:
        return None

    wv_lat, wv_lon = _item_coords(wv_item)
    osm_lat, osm_lon = _item_coords(osm_item)
    has_wv_coords = wv_lat is not None and wv_lon is not None
    has_osm_coords = osm_lat is not None and osm_lon is not None

    distance_m: float | None = None
    if has_wv_coords and has_osm_coords:
        distance_m = DistanceCalculator.haversine_distance_meters(wv_lat, wv_lon, osm_lat, osm_lon)
        if distance_m is None:
            return None
        dist_cap = max_distance_meters if exact else fuzzy_distance_meters
        if distance_m > dist_cap:
            return None

    wv_site = _website_key(wv_data.get("website"))
    osm_site = _website_key(osm_data.get("website"))
    same_site = bool(
        wv_site
        and osm_site
        and (wv_site == osm_site or wv_site.split("/")[0] == osm_site.split("/")[0])
    )
    same_addr = _address_overlap(wv_data.get("address"), osm_data.get("address"))

    signals: list[str] = ["category_compatible"]
    signals.append("exact_name" if exact else "similar_name")
    if distance_m is not None:
        signals.append("nearby_coordinates")
    if same_site:
        signals.append("website_match")
    if same_addr:
        signals.append("address_match")

    # Conservative multi-signal rule:
    # - With coordinates on both: require category + name + nearby distance.
    # - When coordinates are missing on one or both: require exact name + category +
    #   at least one corroborating identifier (website or address overlap) so two
    #   same-named venues in different areas are never merged on name alone.
    if distance_m is None and not (exact and (same_site or same_addr)):
        return None

    score = 0.0
    score += 0.45 if exact else 0.30 * name_sim
    if distance_m is not None:
        score += 0.35 * max(0.0, 1.0 - (distance_m / max_distance_meters))
    if same_site:
        score += 0.25
    if same_addr:
        score += 0.15

    return round(min(1.0, score), 4), distance_m, tuple(signals)


def match_wikivoyage_and_osm(
    wikivoyage_items: Sequence[ProviderItem],
    osm_items: Sequence[ProviderItem],
    *,
    max_distance_meters: float = DEFAULT_MAX_MATCH_DISTANCE_METERS,
    fuzzy_distance_meters: float = DEFAULT_FUZZY_DISTANCE_METERS,
) -> EntityMatchResult:
    """Deterministically match Wikivoyage listings against deduplicated OSM POIs."""
    wv_listings = [
        item for item in wikivoyage_items if str((item.data or {}).get("kind") or "") == "listing"
    ]
    # Deduplicate OSM elements deterministically by (osm_type, osm_id)
    deduped_osm: list[ProviderItem] = []
    seen_osm_ids: set[tuple[str, str]] = set()
    for osm in osm_items:
        data = osm.data or {}
        if str(data.get("kind") or "") != "osm_poi":
            continue
        key = (str(data.get("osm_type") or ""), str(data.get("osm_id") or ""))
        if key[0] and key[1]:
            if key in seen_osm_ids:
                continue
            seen_osm_ids.add(key)
        deduped_osm.append(osm)

    # First pass: collect viable OSM candidates per Wikivoyage listing and detect ambiguity.
    candidates_by_wv: dict[int, list[tuple[int, float, float | None, tuple[str, ...]]]] = {}
    rejected_ambiguous = 0

    for w_idx, wv_item in enumerate(wv_listings):
        scored: list[tuple[int, float, float | None, tuple[str, ...]]] = []
        for o_idx, osm_item in enumerate(deduped_osm):
            res = _score_candidate_pair(
                wv_item,
                osm_item,
                max_distance_meters=max_distance_meters,
                fuzzy_distance_meters=fuzzy_distance_meters,
            )
            if res is not None:
                score, dist_m, signals = res
                scored.append((o_idx, score, dist_m, signals))
        if not scored:
            continue
        scored.sort(key=lambda row: (-row[1], row[2] if row[2] is not None else float("inf")))
        # Reject ambiguous matches when top two OSM candidates are nearly tied
        if len(scored) >= 2 and (scored[0][1] - scored[1][1]) < 0.08:
            rejected_ambiguous += 1
            continue
        candidates_by_wv[w_idx] = scored

    # Second pass: resolve one-to-one globally best pairs (detecting reverse ambiguity too).
    candidates_by_osm: dict[int, list[tuple[int, float]]] = {}
    for w_idx, scored in candidates_by_wv.items():
        o_idx, score, _, _ = scored[0]
        candidates_by_osm.setdefault(o_idx, []).append((w_idx, score))

    matched_records: list[MatchedPlaceRecord] = []
    used_wv: set[int] = set()
    used_osm: set[int] = set()

    ranked_pairs = sorted(
        (
            (w_idx, scored[0][0], scored[0][1], scored[0][2], scored[0][3])
            for w_idx, scored in candidates_by_wv.items()
        ),
        key=lambda row: -row[2],
    )

    for w_idx, o_idx, score, dist_m, signals in ranked_pairs:
        if w_idx in used_wv or o_idx in used_osm:
            continue
        # If multiple Wikivoyage listings tie closely for the same OSM object, reject as ambiguous
        contenders = sorted(candidates_by_osm.get(o_idx, []), key=lambda x: -x[1])
        if len(contenders) >= 2 and (contenders[0][1] - contenders[1][1]) < 0.08:
            rejected_ambiguous += 1
            continue

        wv_item = wv_listings[w_idx]
        osm_item = deduped_osm[o_idx]
        wv_lat, wv_lon = _item_coords(wv_item)
        osm_lat, osm_lon = _item_coords(osm_item)
        # Never overwrite valid Wikivoyage coordinates; backfill only when missing.
        final_lat = wv_lat if (wv_lat is not None and wv_lon is not None) else osm_lat
        final_lon = wv_lon if (wv_lat is not None and wv_lon is not None) else osm_lon

        wv_data = wv_item.data or {}
        osm_data = osm_item.data or {}

        matched_records.append(
            MatchedPlaceRecord(
                wikivoyage_item=wv_item,
                osm_item=osm_item,
                match_confidence=score,
                distance_meters=round(dist_m, 1) if dist_m is not None else None,
                signals=signals,
                latitude=final_lat,
                longitude=final_lon,
                address=wv_data.get("address") or osm_data.get("address"),
                opening_hours=wv_data.get("hours") or osm_data.get("opening_hours"),
                website=wv_data.get("website") or osm_data.get("website"),
                wikivoyage_url=wv_item.source_url,
                osm_url=osm_item.source_url,
            )
        )
        used_wv.add(w_idx)
        used_osm.add(o_idx)

    unmatched_wv = tuple(item for idx, item in enumerate(wv_listings) if idx not in used_wv)
    unmatched_osm = tuple(item for idx, item in enumerate(deduped_osm) if idx not in used_osm)

    return EntityMatchResult(
        matched=tuple(matched_records),
        unmatched_wikivoyage=unmatched_wv,
        unmatched_osm=unmatched_osm,
        rejected_ambiguous=rejected_ambiguous,
    )


__all__ = [
    "DEFAULT_FUZZY_DISTANCE_METERS",
    "DEFAULT_MAX_MATCH_DISTANCE_METERS",
    "EntityMatchResult",
    "MatchedPlaceRecord",
    "match_wikivoyage_and_osm",
]
