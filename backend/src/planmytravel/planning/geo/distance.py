"""Haversine distance calculation and coordinate validation."""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0
EARTH_RADIUS_METERS = 6371000.0


class DistanceCalculator:
    """Calculates approximate straight-line geodesic distance between coordinates."""

    @staticmethod
    def is_valid_coordinate(lat: float | None, lon: float | None) -> bool:
        """Validate latitude and longitude values."""
        if lat is None or lon is None:
            return False
        if isinstance(lat, bool) or isinstance(lon, bool):
            return False
        if not (isinstance(lat, (int, float)) and isinstance(lon, (int, float))):
            return False
        if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
            return False
        return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0

    @classmethod
    def haversine_distance(
        cls,
        lat1: float | None,
        lon1: float | None,
        lat2: float | None,
        lon2: float | None,
    ) -> float | None:
        """Compute the great-circle distance between two points in kilometers.

        Returns None if any coordinate is missing, invalid, or out of range.
        """
        if not (cls.is_valid_coordinate(lat1, lon1) and cls.is_valid_coordinate(lat2, lon2)):
            return None

        # Coordinates are guaranteed valid floats here.
        phi1 = math.radians(lat1)  # type: ignore[arg-type]
        phi2 = math.radians(lat2)  # type: ignore[arg-type]
        delta_phi = math.radians(lat2 - lat1)  # type: ignore[operator]
        delta_lambda = math.radians(lon2 - lon1)  # type: ignore[operator]

        # Handle identical points
        if delta_phi == 0.0 and delta_lambda == 0.0:
            return 0.0

        a = (
            math.sin(delta_phi / 2.0) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
        )
        # Numerical guard for float precision near 1.0
        a = min(1.0, max(0.0, a))
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

        return EARTH_RADIUS_KM * c

    @classmethod
    def haversine_distance_meters(
        cls,
        lat1: float | None,
        lon1: float | None,
        lat2: float | None,
        lon2: float | None,
    ) -> float | None:
        """Compute the great-circle distance between two points in meters."""
        km = cls.haversine_distance(lat1, lon1, lat2, lon2)
        if km is None:
            return None
        return km * 1000.0

    @classmethod
    def total_path_distance_km(
        cls,
        coordinates: list[tuple[float | None, float | None]],
    ) -> float:
        """Compute the total sequential path distance along a list of coordinates.

        Skips any hop where one or both endpoints lack valid coordinates.
        """
        if len(coordinates) < 2:
            return 0.0

        total = 0.0
        for i in range(len(coordinates) - 1):
            lat1, lon1 = coordinates[i]
            lat2, lon2 = coordinates[i + 1]
            dist = cls.haversine_distance(lat1, lon1, lat2, lon2)
            if dist is not None:
                total += dist

        return total
