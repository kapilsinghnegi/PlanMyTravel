"""Routing provider abstraction for point-to-point and multi-stop journeys."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from planmytravel.planning.geo.travel_time import (
    TransportMode,
    TravelSpeedConfig,
    TravelTimeEstimator,
)


@dataclass(frozen=True)
class RouteLeg:
    """A single segment connecting two waypoints."""

    origin: tuple[float, float]
    destination: tuple[float, float]
    distance_km: float
    duration_minutes: int
    mode: TransportMode
    is_approximate: bool = True
    disclaimer: str = ""


@dataclass(frozen=True)
class RouteEstimate:
    """Complete route estimation across one or more legs."""

    legs: list[RouteLeg]
    total_distance_km: float
    total_duration_minutes: int
    provider_name: str
    is_approximate: bool = True
    disclaimer: str = ""


@runtime_checkable
class RoutingProvider(Protocol):
    """Protocol for routing and travel time estimation providers."""

    @property
    def provider_name(self) -> str:
        """Name of the routing provider (e.g. 'straight_line', 'osrm', 'mapbox')."""
        ...

    async def estimate_route(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
        mode: TransportMode = TransportMode.DRIVING,
    ) -> RouteEstimate | None:
        """Estimate travel metrics between origin and destination."""
        ...

    async def estimate_multi_stop(
        self,
        waypoints: list[tuple[float, float]],
        mode: TransportMode = TransportMode.DRIVING,
    ) -> RouteEstimate | None:
        """Estimate sequential multi-stop travel across waypoints."""
        ...


class StraightLineRoutingProvider:
    """Default offline routing provider using Haversine distance and configurable circuity.

    Requires zero external API keys or network requests.
    """

    def __init__(self, config: TravelSpeedConfig | None = None) -> None:
        self.estimator = TravelTimeEstimator(config)

    @property
    def provider_name(self) -> str:
        return "straight_line_heuristic"

    async def estimate_route(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
        mode: TransportMode = TransportMode.DRIVING,
    ) -> RouteEstimate | None:
        est = self.estimator.estimate(
            origin[0], origin[1], destination[0], destination[1], mode=mode
        )
        if est is None:
            return None

        leg = RouteLeg(
            origin=est.origin,
            destination=est.destination,
            distance_km=est.estimated_route_distance_km,
            duration_minutes=est.duration_minutes,
            mode=est.mode,
            is_approximate=est.is_approximate,
            disclaimer=est.disclaimer,
        )

        return RouteEstimate(
            legs=[leg],
            total_distance_km=leg.distance_km,
            total_duration_minutes=leg.duration_minutes,
            provider_name=self.provider_name,
            is_approximate=True,
            disclaimer=leg.disclaimer,
        )

    async def estimate_multi_stop(
        self,
        waypoints: list[tuple[float, float]],
        mode: TransportMode = TransportMode.DRIVING,
    ) -> RouteEstimate | None:
        if len(waypoints) < 2:
            return None

        legs: list[RouteLeg] = []
        total_dist = 0.0
        total_time = 0
        disclaimer = ""

        for i in range(len(waypoints) - 1):
            est = self.estimator.estimate(
                waypoints[i][0],
                waypoints[i][1],
                waypoints[i + 1][0],
                waypoints[i + 1][1],
                mode=mode,
            )
            if est is None:
                continue

            leg = RouteLeg(
                origin=est.origin,
                destination=est.destination,
                distance_km=est.estimated_route_distance_km,
                duration_minutes=est.duration_minutes,
                mode=est.mode,
                is_approximate=est.is_approximate,
                disclaimer=est.disclaimer,
            )
            legs.append(leg)
            total_dist += leg.distance_km
            total_time += leg.duration_minutes
            disclaimer = leg.disclaimer

        return RouteEstimate(
            legs=legs,
            total_distance_km=round(total_dist, 3),
            total_duration_minutes=total_time,
            provider_name=self.provider_name,
            is_approximate=True,
            disclaimer=disclaimer,
        )
