"""OpenStreetMap ferry topology parsing and conservative origin/destination matching.

Uses OpenStreetMap ``route=ferry`` relations/ways and ``amenity=ferry_terminal``
objects strictly as *geographic topology* evidence.

Explicit boundaries:
- Proves only that a mapped ferry route or terminal exists in OSM (ODbL).
- Does NOT establish active passenger service, schedules, frequency, duration,
  fares, operators, or booking availability.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from planmytravel.ai.research.providers.reliability import FreshnessState, ReliabilityState
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import sanitize_coordinates

OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
OSM_LICENSE = "ODbL (OpenStreetMap contributors)"

# Conservative spatial matching thresholds (documented in Task 1.9 delivery report).
ENDPOINT_MAX_DISTANCE_KM = 25.0
MIN_ENDPOINT_SEPARATION_KM = 0.5
_MAX_FERRY_BBOX_SPAN_DEGREES = 2.5
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _norm_text(value: str | None) -> str:
    if not value:
        return ""
    cleaned = _NON_ALNUM_RE.sub(" ", value.lower()).strip()
    return " ".join(cleaned.split())


def _text_matches_place(place_name: str, candidate_text: str | None) -> bool:
    p = _norm_text(place_name)
    c = _norm_text(candidate_text)
    if not p or not c:
        return False
    if p == c:
        return True
    p_tokens = [tok for tok in p.split() if len(tok) >= 3]
    if not p_tokens:
        return False
    return all(re.search(rf"\b{re.escape(tok)}\b", c) for tok in p_tokens)


class FerryEndpoint(BaseModel):
    """Terminal or route endpoint extracted from an OSM ferry object."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    osm_type: str | None = None
    osm_id: int | None = None
    name: str | None = None
    role: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    source: Literal["relation_member", "tag_from_to", "way_endpoint", "terminal_poi"]


class FerryTopologyObject(BaseModel):
    """Normalized OSM ferry route relation, ferry way, or ferry terminal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    osm_type: Literal["relation", "way", "node"]
    osm_id: int = Field(gt=0)
    osm_url: str
    object_kind: Literal["ferry_route_relation", "ferry_route_way", "ferry_terminal"]
    name: str | None = None
    ref: str | None = None
    directionality: Literal["bidirectional", "oneway", "unknown"] = "unknown"
    carriage_tags: dict[str, str] = Field(default_factory=dict)
    geometry: list[tuple[float, float]] = Field(default_factory=list)
    endpoints: list[FerryEndpoint] = Field(default_factory=list)
    member_way_ids: list[int] = Field(default_factory=list)
    has_complete_geometry: bool = False
    attribution: str = OSM_ATTRIBUTION
    license: str = OSM_LICENSE


class FerryTopologyAssessment(BaseModel):
    """Conservative corridor-level OSM ferry topology assessment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    origin: str
    destination: str
    status: Literal[
        "supported", "ambiguous", "terminal_only", "insufficient", "none", "unavailable"
    ]
    topology_evidence_status: Literal[
        "mapped_route",
        "ambiguous_route",
        "terminal_only",
        "incomplete_route",
        "none",
        "unavailable",
    ]
    matched_routes: list[FerryTopologyObject] = Field(default_factory=list)
    candidate_terminals_origin: list[FerryTopologyObject] = Field(default_factory=list)
    candidate_terminals_destination: list[FerryTopologyObject] = Field(default_factory=list)
    reliability: ReliabilityState = ReliabilityState.UNAVAILABLE
    freshness: FreshnessState = FreshnessState.UNKNOWN
    retrieved_at: datetime | None = None
    attribution: str = OSM_ATTRIBUTION
    license: str = OSM_LICENSE
    warnings: list[str] = Field(default_factory=list)


def build_ferry_overpass_query(
    *,
    origin_coords: tuple[float, float] | None = None,
    destination_coords: tuple[float, float] | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    radius_meters: int = 25_000,
    timeout_seconds: float = 20.0,
) -> tuple[str, str] | None:
    """Build a bounded Overpass QL query for ``route=ferry`` and ``amenity=ferry_terminal``."""
    timeout_int = max(5, min(60, math.ceil(timeout_seconds)))
    rad = max(1_000, min(50_000, int(radius_meters)))

    if bbox is not None:
        s, w, n, e = bbox
        if not (-90.0 <= s < n <= 90.0 and -180.0 <= w < e <= 180.0):
            return None
        if (n - s) > _MAX_FERRY_BBOX_SPAN_DEGREES or (e - w) > _MAX_FERRY_BBOX_SPAN_DEGREES:
            return None
        s, w, n, e = round(s, 5), round(w, 5), round(n, 5), round(e, 5)
        geo_filter = f"({s},{w},{n},{e})"
        query = (
            f"[out:json][timeout:{timeout_int}];\n"
            f"(\n"
            f'  relation["route"="ferry"]{geo_filter};\n'
            f'  way["route"="ferry"]{geo_filter};\n'
            f'  nwr["amenity"="ferry_terminal"]{geo_filter};\n'
            f");\n"
            f"out geom center tags qt 100;"
        )
        return query, f"ferry:bbox:{s},{w},{n},{e}"

    o_lat, o_lon, _, _ = (
        sanitize_coordinates(origin_coords[0], origin_coords[1], reject_null_island=True)
        if origin_coords is not None
        else (None, None, None, None)
    )
    d_lat, d_lon, _, _ = (
        sanitize_coordinates(destination_coords[0], destination_coords[1], reject_null_island=True)
        if destination_coords is not None
        else (None, None, None, None)
    )

    filters: list[str] = []
    key_parts: list[str] = []
    if o_lat is not None and o_lon is not None:
        o_lat_r, o_lon_r = round(o_lat, 5), round(o_lon, 5)
        filters.append(f"(around:{rad},{o_lat_r},{o_lon_r})")
        key_parts.append(f"{o_lat_r},{o_lon_r}")
    if d_lat is not None and d_lon is not None:
        d_lat_r, d_lon_r = round(d_lat, 5), round(d_lon, 5)
        filters.append(f"(around:{rad},{d_lat_r},{d_lon_r})")
        key_parts.append(f"{d_lat_r},{d_lon_r}")

    if not filters:
        return None

    lines: list[str] = []
    for fexpr in filters:
        lines.append(f'  relation["route"="ferry"]{fexpr};')
        lines.append(f'  way["route"="ferry"]{fexpr};')
        lines.append(f'  nwr["amenity"="ferry_terminal"]{fexpr};')

    query = (
        f"[out:json][timeout:{timeout_int}];\n"
        f"(\n" + "\n".join(lines) + "\n);\n" + "out geom center tags qt 100;"
    )
    return query, f"ferry:around:{rad}:{'|'.join(key_parts)}"


def _extract_geom_points(raw_geom: Any) -> list[tuple[float, float]]:
    if not isinstance(raw_geom, list):
        return []
    pts: list[tuple[float, float]] = []
    for pt in raw_geom:
        if not isinstance(pt, dict):
            continue
        lat, lon, _, _ = sanitize_coordinates(pt.get("lat"), pt.get("lon"), reject_null_island=True)
        if lat is not None and lon is not None:
            pts.append((lat, lon))
    return pts


def _directionality(tags: dict[str, Any]) -> Literal["bidirectional", "oneway", "unknown"]:
    oneway = str(tags.get("oneway") or "").strip().lower()
    if oneway in {"yes", "true", "1"}:
        return "oneway"
    if oneway in {"no", "false", "0"}:
        return "bidirectional"
    return "unknown"


def _carriage_tags(tags: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key in ("foot", "motorcar", "bicycle", "hgv", "vehicle"):
        val = tags.get(key)
        if val is not None and str(val).strip():
            out[key] = str(val).strip().lower()[:24]
    return out


def parse_ferry_elements(elements: list[dict[str, Any]]) -> list[FerryTopologyObject]:
    """Parse raw Overpass elements into deduplicated ``FerryTopologyObject`` records."""
    seen: set[tuple[str, int]] = set()
    node_coords: dict[int, tuple[float, float]] = {}
    node_names: dict[int, str] = {}
    for el in elements:
        if not isinstance(el, dict):
            continue
        if el.get("type") == "node" and isinstance(el.get("id"), int):
            lat, lon, _, _ = sanitize_coordinates(
                el.get("lat"), el.get("lon"), reject_null_island=True
            )
            if lat is not None and lon is not None:
                node_coords[el["id"]] = (lat, lon)
            tags = el.get("tags") if isinstance(el.get("tags"), dict) else {}
            nm = str(tags.get("name") or tags.get("name:en") or "").strip()
            if nm:
                node_names[el["id"]] = nm

    parsed: list[FerryTopologyObject] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        el_type = str(el.get("type") or "").strip().lower()
        el_id = el.get("id")
        if el_type not in {"relation", "way", "node"}:
            continue
        if isinstance(el_id, bool) or not isinstance(el_id, int) or el_id <= 0:
            continue
        key = (el_type, el_id)
        if key in seen:
            continue

        tags = el.get("tags")
        if not isinstance(tags, dict):
            continue

        route_tag = str(tags.get("route") or "").strip().lower()
        amenity_tag = str(tags.get("amenity") or "").strip().lower()
        ferry_tag = str(tags.get("ferry") or "").strip().lower()

        is_route_rel = el_type == "relation" and route_tag == "ferry"
        is_route_way = el_type == "way" and route_tag == "ferry"
        is_terminal = amenity_tag == "ferry_terminal" or (
            el_type == "node" and ferry_tag == "yes" and str(tags.get("public_transport") or "")
        )
        if not (is_route_rel or is_route_way or is_terminal):
            continue

        seen.add(key)
        name = str(tags.get("name") or tags.get("name:en") or "").strip()[:160] or None
        ref = str(tags.get("ref") or "").strip()[:40] or None
        osm_url = f"https://www.openstreetmap.org/{el_type}/{el_id}"
        endpoints: list[FerryEndpoint] = []
        geometry: list[tuple[float, float]] = []
        member_way_ids: list[int] = []

        from_tag = str(tags.get("from") or "").strip()[:120] or None
        to_tag = str(tags.get("to") or "").strip()[:120] or None
        if from_tag:
            endpoints.append(FerryEndpoint(name=from_tag, role="from", source="tag_from_to"))
        if to_tag:
            endpoints.append(FerryEndpoint(name=to_tag, role="to", source="tag_from_to"))

        if is_route_rel:
            members = el.get("members") if isinstance(el.get("members"), list) else []
            for mem in members:
                if not isinstance(mem, dict):
                    continue
                mtype = str(mem.get("type") or "").strip().lower()
                mid = mem.get("ref")
                mrole = str(mem.get("role") or "").strip().lower() or None
                if mtype == "way" and isinstance(mid, int) and mid > 0:
                    member_way_ids.append(mid)
                    geometry.extend(_extract_geom_points(mem.get("geometry")))
                elif mtype == "node" and isinstance(mid, int) and mid > 0:
                    lat, lon, _, _ = sanitize_coordinates(
                        mem.get("lat"), mem.get("lon"), reject_null_island=True
                    )
                    if (lat is None or lon is None) and mid in node_coords:
                        lat, lon = node_coords[mid]
                    if (lat is not None and lon is not None) or mid in node_names:
                        endpoints.append(
                            FerryEndpoint(
                                osm_type="node",
                                osm_id=mid,
                                name=node_names.get(mid),
                                role=mrole,
                                latitude=lat,
                                longitude=lon,
                                source="relation_member",
                            )
                        )
            if len(geometry) >= 2:
                endpoints.append(
                    FerryEndpoint(
                        role="start",
                        latitude=geometry[0][0],
                        longitude=geometry[0][1],
                        source="way_endpoint",
                    )
                )
                endpoints.append(
                    FerryEndpoint(
                        role="end",
                        latitude=geometry[-1][0],
                        longitude=geometry[-1][1],
                        source="way_endpoint",
                    )
                )
            has_geom = len(geometry) >= 2
            parsed.append(
                FerryTopologyObject(
                    osm_type="relation",
                    osm_id=el_id,
                    osm_url=osm_url,
                    object_kind="ferry_route_relation",
                    name=name,
                    ref=ref,
                    directionality=_directionality(tags),
                    carriage_tags=_carriage_tags(tags),
                    geometry=geometry,
                    endpoints=endpoints,
                    member_way_ids=member_way_ids,
                    has_complete_geometry=has_geom,
                )
            )
            continue

        if is_route_way:
            geometry = _extract_geom_points(el.get("geometry"))
            if len(geometry) >= 2:
                endpoints.append(
                    FerryEndpoint(
                        role="start",
                        latitude=geometry[0][0],
                        longitude=geometry[0][1],
                        source="way_endpoint",
                    )
                )
                endpoints.append(
                    FerryEndpoint(
                        role="end",
                        latitude=geometry[-1][0],
                        longitude=geometry[-1][1],
                        source="way_endpoint",
                    )
                )
            parsed.append(
                FerryTopologyObject(
                    osm_type="way",
                    osm_id=el_id,
                    osm_url=osm_url,
                    object_kind="ferry_route_way",
                    name=name,
                    ref=ref,
                    directionality=_directionality(tags),
                    carriage_tags=_carriage_tags(tags),
                    geometry=geometry,
                    endpoints=endpoints,
                    has_complete_geometry=len(geometry) >= 2,
                )
            )
            continue

        # Terminal node / way
        raw_lat = el.get("lat") if el_type == "node" else (el.get("center") or {}).get("lat")
        raw_lon = el.get("lon") if el_type == "node" else (el.get("center") or {}).get("lon")
        lat, lon, _, _ = sanitize_coordinates(raw_lat, raw_lon, reject_null_island=True)
        if lat is not None and lon is not None:
            geometry = [(lat, lon)]
            endpoints.append(
                FerryEndpoint(
                    osm_type=el_type,
                    osm_id=el_id,
                    name=name,
                    role="terminal",
                    latitude=lat,
                    longitude=lon,
                    source="terminal_poi",
                )
            )
        parsed.append(
            FerryTopologyObject(
                osm_type=el_type,  # type: ignore[arg-type]
                osm_id=el_id,
                osm_url=osm_url,
                object_kind="ferry_terminal",
                name=name,
                ref=ref,
                carriage_tags=_carriage_tags(tags),
                geometry=geometry,
                endpoints=endpoints,
                has_complete_geometry=bool(geometry),
            )
        )

    return parsed


def _endpoint_matches(
    ep: FerryEndpoint,
    *,
    place_name: str,
    place_coords: tuple[float, float] | None,
    max_distance_km: float,
    other_place_name: str | None = None,
    other_place_coords: tuple[float, float] | None = None,
) -> bool:
    if (
        other_place_name
        and ep.name
        and _text_matches_place(other_place_name, ep.name)
        and not _text_matches_place(place_name, ep.name)
    ):
        return False
    if place_coords is not None and ep.latitude is not None and ep.longitude is not None:
        dist = DistanceCalculator.haversine_distance(
            place_coords[0], place_coords[1], ep.latitude, ep.longitude
        )
        if dist is not None and dist <= max_distance_km:
            if other_place_coords is not None:
                other_dist = DistanceCalculator.haversine_distance(
                    other_place_coords[0], other_place_coords[1], ep.latitude, ep.longitude
                )
                if other_dist is not None and dist > other_dist:
                    return False
            return True
    if ep.name and _text_matches_place(place_name, ep.name):
        return True
    return False


def _endpoints_distinct(a: FerryEndpoint, b: FerryEndpoint) -> bool:
    if a is b:
        return False
    if (
        a.latitude is not None
        and a.longitude is not None
        and b.latitude is not None
        and b.longitude is not None
    ):
        dist = DistanceCalculator.haversine_distance(
            a.latitude, a.longitude, b.latitude, b.longitude
        )
        if dist is not None:
            return dist >= MIN_ENDPOINT_SEPARATION_KM
    if a.name and b.name:
        return _norm_text(a.name) != _norm_text(b.name)
    return a.role != b.role


def _route_matches_corridor(
    route: FerryTopologyObject,
    *,
    origin: str,
    destination: str,
    origin_coords: tuple[float, float] | None,
    destination_coords: tuple[float, float] | None,
    max_distance_km: float,
) -> tuple[bool, bool]:
    """Return ``(matched, incomplete_geometry)`` conservatively for a ferry route."""
    if not route.has_complete_geometry and len(route.endpoints) < 2:
        return False, True

    orig_eps = [
        ep
        for ep in route.endpoints
        if _endpoint_matches(
            ep,
            place_name=origin,
            place_coords=origin_coords,
            max_distance_km=max_distance_km,
            other_place_name=destination,
            other_place_coords=destination_coords,
        )
    ]
    dest_eps = [
        ep
        for ep in route.endpoints
        if _endpoint_matches(
            ep,
            place_name=destination,
            place_coords=destination_coords,
            max_distance_km=max_distance_km,
            other_place_name=origin,
            other_place_coords=origin_coords,
        )
    ]
    if not orig_eps or not dest_eps:
        return False, False

    for o_ep in orig_eps:
        for d_ep in dest_eps:
            if not _endpoints_distinct(o_ep, d_ep):
                continue
            if route.directionality == "oneway":
                if o_ep.role in {"to", "end"} or d_ep.role in {"from", "start"}:
                    continue
            return True, False
    return False, False


def match_ferry_topology(
    objects: list[FerryTopologyObject],
    *,
    origin: str,
    destination: str,
    origin_coords: tuple[float, float] | None = None,
    destination_coords: tuple[float, float] | None = None,
    max_distance_km: float = ENDPOINT_MAX_DISTANCE_KM,
    retrieved_at: datetime | None = None,
    freshness: FreshnessState = FreshnessState.UNKNOWN,
) -> FerryTopologyAssessment:
    """Conservatively match parsed OSM ferry objects against an origin/destination pair."""
    routes = [
        obj for obj in objects if obj.object_kind in {"ferry_route_relation", "ferry_route_way"}
    ]
    terminals = [obj for obj in objects if obj.object_kind == "ferry_terminal"]

    # Exclude member ways already covered by a matched relation to avoid false ambiguity.
    relations = [r for r in routes if r.object_kind == "ferry_route_relation"]
    member_ways_covered: set[int] = set()
    matched_relations: list[FerryTopologyObject] = []
    saw_incomplete = False

    for rel in relations:
        ok, incomplete = _route_matches_corridor(
            rel,
            origin=origin,
            destination=destination,
            origin_coords=origin_coords,
            destination_coords=destination_coords,
            max_distance_km=max_distance_km,
        )
        if ok:
            matched_relations.append(rel)
            member_ways_covered.update(rel.member_way_ids)
        elif incomplete:
            saw_incomplete = True

    matched_ways: list[FerryTopologyObject] = []
    for way in routes:
        if way.object_kind != "ferry_route_way" or way.osm_id in member_ways_covered:
            continue
        ok, incomplete = _route_matches_corridor(
            way,
            origin=origin,
            destination=destination,
            origin_coords=origin_coords,
            destination_coords=destination_coords,
            max_distance_km=max_distance_km,
        )
        if ok:
            matched_ways.append(way)
        elif incomplete:
            saw_incomplete = True

    matched_routes = [*matched_relations, *matched_ways]

    orig_terms = [
        t
        for t in terminals
        if any(
            _endpoint_matches(
                ep,
                place_name=origin,
                place_coords=origin_coords,
                max_distance_km=max_distance_km,
            )
            for ep in t.endpoints
        )
    ]
    dest_terms = [
        t
        for t in terminals
        if any(
            _endpoint_matches(
                ep,
                place_name=destination,
                place_coords=destination_coords,
                max_distance_km=max_distance_km,
            )
            for ep in t.endpoints
        )
    ]

    if len(matched_routes) == 1:
        return FerryTopologyAssessment(
            origin=origin,
            destination=destination,
            status="supported",
            topology_evidence_status="mapped_route",
            matched_routes=matched_routes,
            candidate_terminals_origin=orig_terms,
            candidate_terminals_destination=dest_terms,
            reliability=ReliabilityState.ESTIMATED,
            freshness=freshness,
            retrieved_at=retrieved_at,
            warnings=[
                "OpenStreetMap ferry topology indicates a mapped route only; it does not verify "
                "active seasonal service, schedules, or ticket prices."
            ],
        )
    if len(matched_routes) > 1:
        return FerryTopologyAssessment(
            origin=origin,
            destination=destination,
            status="ambiguous",
            topology_evidence_status="ambiguous_route",
            matched_routes=matched_routes,
            candidate_terminals_origin=orig_terms,
            candidate_terminals_destination=dest_terms,
            reliability=ReliabilityState.ESTIMATED,
            freshness=freshness,
            retrieved_at=retrieved_at,
            warnings=[
                "Multiple mapped OpenStreetMap ferry routes match this corridor; explicit "
                "route selection and schedule verification are required."
            ],
        )
    if orig_terms and dest_terms:
        return FerryTopologyAssessment(
            origin=origin,
            destination=destination,
            status="terminal_only",
            topology_evidence_status="terminal_only",
            candidate_terminals_origin=orig_terms,
            candidate_terminals_destination=dest_terms,
            reliability=ReliabilityState.ESTIMATED,
            freshness=freshness,
            retrieved_at=retrieved_at,
            warnings=[
                "Ferry terminals exist near both endpoints, but no mapped OSM ferry route "
                "connects them directly."
            ],
        )
    if saw_incomplete:
        return FerryTopologyAssessment(
            origin=origin,
            destination=destination,
            status="insufficient",
            topology_evidence_status="incomplete_route",
            candidate_terminals_origin=orig_terms,
            candidate_terminals_destination=dest_terms,
            reliability=ReliabilityState.ESTIMATED,
            freshness=freshness,
            retrieved_at=retrieved_at,
            warnings=["Incomplete OSM ferry geometry; corridor connectivity remains unknown."],
        )
    return FerryTopologyAssessment(
        origin=origin,
        destination=destination,
        status="none",
        topology_evidence_status="none",
        candidate_terminals_origin=orig_terms,
        candidate_terminals_destination=dest_terms,
        reliability=ReliabilityState.UNAVAILABLE,
        freshness=freshness,
        retrieved_at=retrieved_at,
    )


__all__ = [
    "ENDPOINT_MAX_DISTANCE_KM",
    "MIN_ENDPOINT_SEPARATION_KM",
    "OSM_ATTRIBUTION",
    "OSM_LICENSE",
    "FerryEndpoint",
    "FerryTopologyAssessment",
    "FerryTopologyObject",
    "build_ferry_overpass_query",
    "match_ferry_topology",
    "parse_ferry_elements",
]
