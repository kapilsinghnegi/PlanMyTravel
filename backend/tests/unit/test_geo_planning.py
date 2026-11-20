import pytest

from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.planner import GeographicPlanner, GeoLocation
from planmytravel.planning.geo.routing import StraightLineRoutingProvider
from planmytravel.planning.geo.travel_time import (
    TransportMode,
    TravelSpeedConfig,
    TravelTimeEstimator,
)


class TestDistanceCalculator:
    def test_haversine_known_distance(self) -> None:
        # Tokyo Station to Senso-ji (~4.3 - 4.5 km straight-line)
        tokyo_station = (35.681236, 139.767125)
        sensoji = (35.714765, 139.796655)

        dist = DistanceCalculator.haversine_distance(
            tokyo_station[0], tokyo_station[1], sensoji[0], sensoji[1]
        )
        assert dist is not None
        assert 4.3 <= dist <= 4.7

    def test_haversine_identical_points(self) -> None:
        dist = DistanceCalculator.haversine_distance(48.8566, 2.3522, 48.8566, 2.3522)
        assert dist == 0.0

    def test_haversine_distance_meters(self) -> None:
        dist_m = DistanceCalculator.haversine_distance_meters(35.6812, 139.7671, 35.6812, 139.7671)
        assert dist_m == 0.0

        dist_m = DistanceCalculator.haversine_distance_meters(0.0, 0.0, 1.0, 0.0)
        assert dist_m is not None
        assert 110_000 <= dist_m <= 112_000

    def test_missing_and_invalid_coordinates(self) -> None:
        # None values
        assert DistanceCalculator.haversine_distance(None, 139.7, 35.7, 139.8) is None
        assert DistanceCalculator.haversine_distance(35.6, None, 35.7, 139.8) is None
        assert DistanceCalculator.haversine_distance(35.6, 139.7, None, None) is None

        # NaN and Inf
        assert DistanceCalculator.haversine_distance(float("nan"), 139.7, 35.7, 139.8) is None
        assert DistanceCalculator.haversine_distance(35.6, float("inf"), 35.7, 139.8) is None

        # Out of geographic bounds
        assert DistanceCalculator.haversine_distance(91.0, 0.0, 0.0, 0.0) is None
        assert DistanceCalculator.haversine_distance(-90.1, 0.0, 0.0, 0.0) is None
        assert DistanceCalculator.haversine_distance(0.0, 180.1, 0.0, 0.0) is None
        assert DistanceCalculator.haversine_distance(0.0, -181.0, 0.0, 0.0) is None

    def test_total_path_distance(self) -> None:
        coords = [
            (35.6812, 139.7671),
            (35.7148, 139.7967),
            (None, None),  # Skipped
            (35.6586, 139.7454),
        ]
        total = DistanceCalculator.total_path_distance_km(coords)
        assert total > 0.0


class TestTravelTimeEstimator:
    def test_travel_time_modes(self) -> None:
        origin = (35.6812, 139.7671)  # Tokyo Station
        dest = (35.7148, 139.7967)  # Senso-ji (~4.4 km)

        estimator = TravelTimeEstimator()

        walk = estimator.estimate(origin[0], origin[1], dest[0], dest[1], TransportMode.WALKING)
        assert walk is not None
        assert walk.is_approximate is True
        assert "approximate" in walk.disclaimer.lower()
        # ~4.4km * 1.3 = ~5.7km / 4.5kmh ~= 76 mins
        assert 60 <= walk.duration_minutes <= 95

        drive = estimator.estimate(origin[0], origin[1], dest[0], dest[1], TransportMode.DRIVING)
        assert drive is not None
        # ~4.4km * 1.4 = ~6.16km / 28kmh ~= 13 mins
        assert 10 <= drive.duration_minutes <= 25

        transit = estimator.estimate(
            origin[0], origin[1], dest[0], dest[1], TransportMode.PUBLIC_TRANSPORT
        )
        assert transit is not None
        assert transit.duration_minutes >= 15  # Includes headway buffer

    def test_travel_time_missing_coordinates(self) -> None:
        estimator = TravelTimeEstimator()
        assert estimator.estimate(None, 139.7, 35.7, 139.8) is None
        assert estimator.estimate(35.6, 139.7, 35.7, None) is None

    def test_configurable_speed_assumptions(self) -> None:
        custom_cfg = TravelSpeedConfig(
            walking_speed_kmh=6.0,  # Brisk walk
            walking_circuity_factor=1.1,
        )
        fast_estimator = TravelTimeEstimator(custom_cfg)
        est = fast_estimator.estimate(35.68, 139.76, 35.71, 139.79, TransportMode.WALKING)
        assert est is not None
        assert est.duration_minutes < 65


class TestGeographicPlanner:
    def test_sequence_locations_minimizes_backtracking(self) -> None:
        # Point A, B, C along a line
        loc_a = GeoLocation(id="a", name="Point A", latitude=35.0, longitude=139.0)
        loc_b = GeoLocation(id="b", name="Point B", latitude=35.1, longitude=139.0)
        loc_c = GeoLocation(id="c", name="Point C", latitude=35.2, longitude=139.0)

        # Scrambled input: A, C, B
        sequenced, dist = GeographicPlanner.sequence_locations([loc_a, loc_c, loc_b])
        names = [item.name for item in sequenced]
        # Should sequence sequentially A -> B -> C or C -> B -> A, never backtracking A -> C -> B
        assert names in (["Point A", "Point B", "Point C"], ["Point C", "Point B", "Point A"])
        assert dist > 0.0

    def test_group_and_sequence_clusters(self) -> None:
        # Two geographic regions: Shibuya (West) and Asakusa (East)
        shibuya_1 = GeoLocation(
            id="s1", name="Shibuya Crossing", latitude=35.6595, longitude=139.7005
        )
        shibuya_2 = GeoLocation(id="s2", name="Meiji Shrine", latitude=35.6764, longitude=139.6993)
        asakusa_1 = GeoLocation(id="a1", name="Senso-ji", latitude=35.7148, longitude=139.7967)
        asakusa_2 = GeoLocation(id="a2", name="Tokyo Skytree", latitude=35.7101, longitude=139.8107)

        # One without coordinates
        mystery = GeoLocation(id="m1", name="Secret Tea House", latitude=None, longitude=None)

        items = [shibuya_1, asakusa_1, mystery, shibuya_2, asakusa_2]

        clusters = GeographicPlanner.group_and_sequence(items, num_groups=2)

        # Should produce 2 optimized clusters + 1 unoptimized cluster
        assert len(clusters) == 3

        optimized_clusters = [c for c in clusters if c.is_optimized]
        unoptimized_clusters = [c for c in clusters if not c.is_optimized]

        assert len(optimized_clusters) == 2
        assert len(unoptimized_clusters) == 1
        assert unoptimized_clusters[0].items[0].name == "Secret Tea House"

        # Verify Shibuya items stayed together and Asakusa stayed together
        c1_names = {item.name for item in optimized_clusters[0].items}
        c2_names = {item.name for item in optimized_clusters[1].items}

        assert (
            c1_names == {"Shibuya Crossing", "Meiji Shrine"}
            and c2_names == {"Senso-ji", "Tokyo Skytree"}
        ) or (
            c2_names == {"Shibuya Crossing", "Meiji Shrine"}
            and c1_names == {"Senso-ji", "Tokyo Skytree"}
        )

    def test_deterministic_output(self) -> None:
        items = [
            GeoLocation(id="3", name="Loc 3", latitude=35.1, longitude=139.1),
            GeoLocation(id="1", name="Loc 1", latitude=35.0, longitude=139.0),
            GeoLocation(id="2", name="Loc 2", latitude=35.2, longitude=139.2),
        ]
        run1 = GeographicPlanner.group_and_sequence(items, num_groups=2)
        run2 = GeographicPlanner.group_and_sequence(items, num_groups=2)

        ids1 = [[item.id for item in c.items] for c in run1]
        ids2 = [[item.id for item in c.items] for c in run2]
        assert ids1 == ids2


class TestStraightLineRoutingProvider:
    @pytest.mark.asyncio
    async def test_estimate_route(self) -> None:
        provider = StraightLineRoutingProvider()
        route = await provider.estimate_route((35.6812, 139.7671), (35.7148, 139.7967))
        assert route is not None
        assert route.total_distance_km > 0
        assert route.total_duration_minutes > 0
        assert route.is_approximate is True
        assert len(route.legs) == 1

    @pytest.mark.asyncio
    async def test_estimate_multi_stop(self) -> None:
        provider = StraightLineRoutingProvider()
        waypoints = [
            (35.6812, 139.7671),
            (35.7148, 139.7967),
            (35.6586, 139.7454),
        ]
        multi = await provider.estimate_multi_stop(waypoints)
        assert multi is not None
        assert len(multi.legs) == 2
        assert multi.total_distance_km > 0
