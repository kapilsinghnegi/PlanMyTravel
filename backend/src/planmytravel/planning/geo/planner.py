"""Geographic grouping and sequencing for attraction itineraries."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from planmytravel.planning.geo.distance import DistanceCalculator


@dataclass(frozen=True)
class GeoLocation:
    """An item with optional geographic coordinates and zone tag."""

    id: str
    name: str
    latitude: float | None = None
    longitude: float | None = None
    zone: str | None = None
    is_excursion: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def has_coordinates(self) -> bool:
        return DistanceCalculator.is_valid_coordinate(self.latitude, self.longitude)


@dataclass(frozen=True)
class GeoCluster:
    """A geographically grouped and sequenced collection of items."""

    cluster_id: str
    items: list[GeoLocation]
    zone_name: str | None = None
    is_excursion: bool = False
    center_lat: float | None = None
    center_lon: float | None = None
    total_distance_km: float = 0.0
    is_optimized: bool = True


def _safe_dist(
    lat1: float | None,
    lon1: float | None,
    lat2: float | None,
    lon2: float | None,
    default: float = float("inf"),
) -> float:
    d = DistanceCalculator.haversine_distance(lat1, lon1, lat2, lon2)
    return d if d is not None else default


class GeographicPlanner:
    """Groups and sequences attractions to minimize geographic backtracking."""

    @classmethod
    def sequence_locations(
        cls,
        locations: list[GeoLocation],
        start_coord: tuple[float, float] | None = None,
    ) -> tuple[list[GeoLocation], float]:
        """Sequence a list of locations using a deterministic Nearest Neighbor heuristic."""
        valid = [loc for loc in locations if loc.has_coordinates]
        invalid = [loc for loc in locations if not loc.has_coordinates]

        if not valid:
            # Group unlocated items stably by zone so nearby area items stay adjacent
            ordered = sorted(
                invalid,
                key=lambda loc: ((loc.zone or "").lower(), loc.id),
            )
            return ordered, 0.0

        unvisited = sorted(
            valid, key=lambda loc: (loc.latitude or 0.0, loc.longitude or 0.0, loc.id)
        )

        if start_coord is not None and DistanceCalculator.is_valid_coordinate(*start_coord):
            current_lat, current_lon = start_coord
            first_idx = min(
                range(len(unvisited)),
                key=lambda i: (
                    _safe_dist(
                        current_lat, current_lon, unvisited[i].latitude, unvisited[i].longitude
                    ),
                    unvisited[i].id,
                ),
            )
            current = unvisited.pop(first_idx)
        else:
            current = unvisited.pop(0)

        sequenced: list[GeoLocation] = [current]
        total_dist = 0.0

        while unvisited:
            next_idx = min(
                range(len(unvisited)),
                key=lambda i: (
                    _safe_dist(
                        current.latitude,
                        current.longitude,
                        unvisited[i].latitude,
                        unvisited[i].longitude,
                    ),
                    unvisited[i].id,
                ),
            )
            next_loc = unvisited.pop(next_idx)
            leg_dist = DistanceCalculator.haversine_distance(
                current.latitude, current.longitude, next_loc.latitude, next_loc.longitude
            )
            if leg_dist is not None:
                total_dist += leg_dist
            current = next_loc
            sequenced.append(current)

        sequenced.extend(invalid)
        return sequenced, round(total_dist, 3)

    @classmethod
    def group_and_sequence(
        cls,
        items: list[GeoLocation],
        num_groups: int,
        *,
        max_per_city_day: int = 3,
    ) -> list[GeoCluster]:
        """Partition items into day-feasible clusters, isolating excursions from city days.

        Unlike naive coordinate-only clustering, unlocated items are grouped by zone
        and balanced into <= max_per_city_day clusters rather than dumped into one day.
        """
        if num_groups < 1:
            num_groups = 1
        max_per_day = max(1, max_per_city_day)

        excursion_items = [item for item in items if item.is_excursion]
        city_items = [item for item in items if not item.is_excursion]

        clusters: list[GeoCluster] = []

        # 1. Isolate distant excursions into dedicated clusters (grouped by zone when adjacent)
        excursion_by_zone: dict[str, list[GeoLocation]] = {}
        for ex in excursion_items:
            zkey = (ex.zone or ex.name).strip()
            excursion_by_zone.setdefault(zkey, []).append(ex)

        for zkey, z_items in excursion_by_zone.items():
            # At most 2 tightly related excursion items in one day-trip cluster
            for chunk_idx in range(0, len(z_items), 2):
                chunk = z_items[chunk_idx : chunk_idx + 2]
                seq, dist = cls.sequence_locations(chunk)
                clusters.append(
                    GeoCluster(
                        cluster_id=f"excursion_{len(clusters) + 1}",
                        items=seq,
                        zone_name=zkey,
                        is_excursion=True,
                        total_distance_km=dist,
                        is_optimized=all(i.has_coordinates for i in chunk),
                    )
                )

        if not city_items:
            return clusters

        # Calculate how many city days remain after reserving excursion days
        remaining_city_slots = max(1, num_groups - len(clusters))

        valid_city = sorted(
            [item for item in city_items if item.has_coordinates],
            key=lambda it: (it.latitude or 0.0, it.longitude or 0.0, it.id),
        )
        unlocated_city = [item for item in city_items if not item.has_coordinates]

        # 2. Cluster coordinate-bearing city items
        if valid_city:
            target_groups = max(
                min(remaining_city_slots, len(valid_city)),
                (len(valid_city) + max_per_day - 1) // max_per_day,
            )
            seeds: list[GeoLocation] = [valid_city[0]]
            while len(seeds) < target_groups:
                best_cand: GeoLocation | None = None
                best_dist = -1.0
                for cand in valid_city:
                    if cand in seeds:
                        continue
                    min_dist_to_seeds = min(
                        _safe_dist(
                            cand.latitude, cand.longitude, s.latitude, s.longitude, default=0.0
                        )
                        for s in seeds
                    )
                    if min_dist_to_seeds > best_dist:
                        best_dist = min_dist_to_seeds
                        best_cand = cand
                    elif min_dist_to_seeds == best_dist and (
                        best_cand is None or cand.id < best_cand.id
                    ):
                        best_cand = cand
                if best_cand:
                    seeds.append(best_cand)
                else:
                    break

            grouped_buckets: dict[int, list[GeoLocation]] = {i: [] for i in range(len(seeds))}
            for item in valid_city:
                closest_idx = min(
                    range(len(seeds)),
                    key=lambda idx: (
                        _safe_dist(
                            item.latitude, item.longitude, seeds[idx].latitude, seeds[idx].longitude
                        ),
                        idx,
                    ),
                )
                grouped_buckets[closest_idx].append(item)

            for idx in sorted(grouped_buckets.keys()):
                bucket = grouped_buckets[idx]
                if not bucket:
                    continue
                seq, dist = cls.sequence_locations(bucket)
                # Split oversized coordinate bucket if > max_per_day
                for start in range(0, len(seq), max_per_day):
                    chunk = seq[start : start + max_per_day]
                    avg_lat = sum(it.latitude or 0.0 for it in chunk) / len(chunk)
                    avg_lon = sum(it.longitude or 0.0 for it in chunk) / len(chunk)
                    zone_label = next((it.zone for it in chunk if it.zone), None)
                    clusters.append(
                        GeoCluster(
                            cluster_id=f"group_{len(clusters) + 1}",
                            items=chunk,
                            zone_name=zone_label,
                            is_excursion=False,
                            center_lat=round(avg_lat, 6),
                            center_lon=round(avg_lon, 6),
                            total_distance_km=dist if start == 0 else 0.0,
                            is_optimized=True,
                        )
                    )

        # 3. Group unlocated city items by zone and distribute across day-sized chunks
        if unlocated_city:
            zone_groups: dict[str, list[GeoLocation]] = {}
            for item in unlocated_city:
                zkey = (item.zone or "City Highlights").strip()
                zone_groups.setdefault(zkey, []).append(item)

            # Determine desired number of chunks so days are balanced (never 6 items on Day 1)
            needed_min_chunks = (len(unlocated_city) + max_per_day - 1) // max_per_day
            city_clusters_target = max(
                needed_min_chunks,
                min(len(unlocated_city), max(1, remaining_city_slots)),
            )

            ordered_unlocated: list[GeoLocation] = []
            for zkey in sorted(zone_groups.keys()):
                ordered_unlocated.extend(zone_groups[zkey])

            if len(ordered_unlocated) <= city_clusters_target:
                for item in ordered_unlocated:
                    clusters.append(
                        GeoCluster(
                            cluster_id=f"zone_{len(clusters) + 1}",
                            items=[item],
                            zone_name=item.zone,
                            is_excursion=False,
                            is_optimized=False,
                        )
                    )
            else:
                # Partition sequentially in zone-sorted order into balanced chunks <= max_per_day
                chunk_size = max(
                    1,
                    min(
                        max_per_day,
                        (len(ordered_unlocated) + city_clusters_target - 1) // city_clusters_target,
                    ),
                )
                for start in range(0, len(ordered_unlocated), chunk_size):
                    chunk = ordered_unlocated[start : start + chunk_size]
                    zone_label = next((it.zone for it in chunk if it.zone), None)
                    clusters.append(
                        GeoCluster(
                            cluster_id=f"zone_{len(clusters) + 1}",
                            items=chunk,
                            zone_name=zone_label,
                            is_excursion=False,
                            is_optimized=False,
                        )
                    )

        return clusters
