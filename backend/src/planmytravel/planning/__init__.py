"""Domain interfaces and core engines for itinerary planning, scheduling, and routing."""

from planmytravel.planning.booking import BookingLink, BookingLinkBuilder
from planmytravel.planning.budget import (
    BudgetAggregationService,
    BudgetAnalysis,
    BudgetCategoryTotal,
    BudgetLineItem,
    SoftBudgetOptimizer,
)
from planmytravel.planning.generator import DefaultItineraryGenerator
from planmytravel.planning.geo import (
    DistanceCalculator,
    GeoCluster,
    GeographicPlanner,
    GeoLocation,
    RouteEstimate,
    RouteLeg,
    RoutingProvider,
    StraightLineRoutingProvider,
    TransportMode,
    TravelEstimate,
    TravelSpeedConfig,
    TravelTimeEstimator,
)
from planmytravel.planning.images import EnrichedImage, ImageEnricher
from planmytravel.planning.interfaces import (
    AttractionCandidate,
    AttractionSelector,
    ConstraintValidator,
    GeographicPlannerInterface,
    ItineraryGenerator,
    ItineraryPlan,
    PlannedDay,
    PlanningConstraints,
    ScheduleBuilder,
    ScheduledActivity,
    ValidationResult,
)
from planmytravel.planning.scheduler import BalancedScheduleBuilder
from planmytravel.planning.selector import HybridAttractionSelector
from planmytravel.planning.validator import DefaultConstraintValidator
from planmytravel.planning.zones import (
    ZoneClassification,
    classify_geographic_zone,
    normalize_place_identity,
)

__all__ = [
    "AttractionCandidate",
    "AttractionSelector",
    "BalancedScheduleBuilder",
    "BookingLink",
    "BookingLinkBuilder",
    "BudgetAggregationService",
    "BudgetAnalysis",
    "BudgetCategoryTotal",
    "BudgetLineItem",
    "ConstraintValidator",
    "DefaultConstraintValidator",
    "DefaultItineraryGenerator",
    "DistanceCalculator",
    "EnrichedImage",
    "GeoCluster",
    "GeoLocation",
    "GeographicPlanner",
    "GeographicPlannerInterface",
    "HybridAttractionSelector",
    "ImageEnricher",
    "ItineraryGenerator",
    "ItineraryPlan",
    "PlannedDay",
    "PlanningConstraints",
    "RouteEstimate",
    "RouteLeg",
    "RoutingProvider",
    "ScheduleBuilder",
    "ScheduledActivity",
    "SoftBudgetOptimizer",
    "StraightLineRoutingProvider",
    "TransportMode",
    "TravelEstimate",
    "TravelSpeedConfig",
    "TravelTimeEstimator",
    "ValidationResult",
    "ZoneClassification",
    "classify_geographic_zone",
    "normalize_place_identity",
]
