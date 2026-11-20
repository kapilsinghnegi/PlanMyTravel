"""Approximate travel time estimation based on distance, zone, and transport mode."""

from __future__ import annotations

import enum
from dataclasses import dataclass

from planmytravel.planning.geo.distance import DistanceCalculator

APPROXIMATE_DISCLAIMER = (
    "Approximate estimate; actual travel times and routes vary with road networks, "
    "mountain or urban traffic conditions, and live transit schedules."
)


class TransportMode(enum.StrEnum):
    WALKING = "walking"
    DRIVING = "driving"
    PUBLIC_TRANSPORT = "public_transport"
    INTERCITY = "intercity"


@dataclass(frozen=True)
class TravelSpeedConfig:
    """Configurable baseline speeds and route circuity assumptions."""

    walking_speed_kmh: float = 4.5
    driving_speed_kmh: float = 28.0
    transit_speed_kmh: float = 18.0
    intercity_speed_kmh: float = 34.0  # Conservative for regional/hill highways
    walking_circuity_factor: float = 1.30
    driving_circuity_factor: float = 1.40
    transit_circuity_factor: float = 1.50
    intercity_circuity_factor: float = 1.45
    transit_headway_buffer_minutes: float = 10.0
    min_duration_minutes: int = 5


@dataclass(frozen=True)
class TravelEstimate:
    """Estimated travel duration and distance between two stops or zones."""

    origin: tuple[float, float] | None
    destination: tuple[float, float] | None
    mode: TransportMode
    straight_line_distance_km: float | None
    estimated_route_distance_km: float | None
    duration_minutes: int
    is_approximate: bool = True
    disclaimer: str = APPROXIMATE_DISCLAIMER


class TravelTimeEstimator:
    """Estimates travel duration conservatively using coordinates or zone context."""

    def __init__(self, config: TravelSpeedConfig | None = None) -> None:
        self.config = config or TravelSpeedConfig()

    def estimate(
        self,
        origin_lat: float | None,
        origin_lon: float | None,
        dest_lat: float | None,
        dest_lon: float | None,
        mode: TransportMode = TransportMode.DRIVING,
    ) -> TravelEstimate | None:
        """Estimate travel duration between two coordinates.

        Returns None if any coordinate is missing or invalid.
        """
        dist_km = DistanceCalculator.haversine_distance(origin_lat, origin_lon, dest_lat, dest_lon)
        if (
            dist_km is None
            or origin_lat is None
            or origin_lon is None
            or dest_lat is None
            or dest_lon is None
        ):
            return None

        cfg = self.config
        effective_mode = mode
        if dist_km >= 25.0 and mode != TransportMode.INTERCITY:
            effective_mode = TransportMode.INTERCITY

        if effective_mode == TransportMode.WALKING:
            speed = cfg.walking_speed_kmh
            circuity = cfg.walking_circuity_factor
            buffer_min = 0.0
        elif effective_mode == TransportMode.PUBLIC_TRANSPORT:
            speed = cfg.transit_speed_kmh
            circuity = cfg.transit_circuity_factor
            buffer_min = cfg.transit_headway_buffer_minutes if dist_km > 0.3 else 0.0
        elif effective_mode == TransportMode.INTERCITY:
            speed = cfg.intercity_speed_kmh
            circuity = cfg.intercity_circuity_factor
            buffer_min = 10.0
        else:  # DRIVING
            speed = cfg.driving_speed_kmh
            circuity = cfg.driving_circuity_factor
            buffer_min = 0.0

        estimated_route_km = dist_km * circuity
        travel_hours = estimated_route_km / max(speed, 0.1)
        travel_minutes = (travel_hours * 60.0) + buffer_min
        duration_minutes = max(cfg.min_duration_minutes, round(travel_minutes))

        return TravelEstimate(
            origin=(origin_lat, origin_lon),
            destination=(dest_lat, dest_lon),
            mode=effective_mode,
            straight_line_distance_km=round(dist_km, 3),
            estimated_route_distance_km=round(estimated_route_km, 3),
            duration_minutes=duration_minutes,
            is_approximate=True,
            disclaimer=APPROXIMATE_DISCLAIMER,
        )

    def estimate_zone_transfer(
        self,
        *,
        origin_zone: str | None,
        dest_zone: str | None,
        is_excursion: bool = False,
        mentioned_distance_km: float | None = None,
    ) -> TravelEstimate:
        """Conservative zone-to-zone transfer estimate when exact coordinates are missing."""
        cfg = self.config

        if mentioned_distance_km is not None and mentioned_distance_km > 0:
            est_road_km = round(mentioned_distance_km * 1.25, 1)
            speed = (
                cfg.intercity_speed_kmh if mentioned_distance_km >= 20 else cfg.driving_speed_kmh
            )
            mins = max(20, round((est_road_km / speed) * 60.0))
            return TravelEstimate(
                origin=None,
                destination=None,
                mode=TransportMode.INTERCITY
                if mentioned_distance_km >= 20
                else TransportMode.DRIVING,
                straight_line_distance_km=round(mentioned_distance_km, 1),
                estimated_route_distance_km=est_road_km,
                duration_minutes=mins,
                is_approximate=True,
                disclaimer=(
                    f"Approximate transfer (~{est_road_km:.0f} km road estimate; verify route)."
                ),
            )

        if is_excursion:
            return TravelEstimate(
                origin=None,
                destination=None,
                mode=TransportMode.INTERCITY,
                straight_line_distance_km=None,
                estimated_route_distance_km=None,
                duration_minutes=150,
                is_approximate=True,
                disclaimer=(
                    "Approximate excursion transfer (verify exact travel time by road/rail)."
                ),
            )

        z1 = (origin_zone or "").strip().lower()
        z2 = (dest_zone or "").strip().lower()
        if z1 and z2 and z1 == z2:
            return TravelEstimate(
                origin=None,
                destination=None,
                mode=TransportMode.PUBLIC_TRANSPORT,
                straight_line_distance_km=None,
                estimated_route_distance_km=None,
                duration_minutes=20,
                is_approximate=True,
                disclaimer="Approximate local transfer within the same area; verify live traffic.",
            )

        return TravelEstimate(
            origin=None,
            destination=None,
            mode=TransportMode.DRIVING,
            straight_line_distance_km=None,
            estimated_route_distance_km=None,
            duration_minutes=35,
            is_approximate=True,
            disclaimer=(
                "Approximate cross-area transfer; actual travel time depends on local traffic."
            ),
        )
