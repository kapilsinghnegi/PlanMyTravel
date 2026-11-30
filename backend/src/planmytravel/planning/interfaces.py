"""Contracts and interfaces for the itinerary planning engine.

Keeps deterministic scheduling, geographic optimization, and constraint validation
independent of LLM orchestration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class AttractionCandidate:
    """An attraction from research or synthesis evaluated for itinerary scheduling."""

    id: str
    name: str
    category: str
    description: str
    latitude: float | None = None
    longitude: float | None = None
    estimated_duration_minutes: int | None = None
    cost_estimate: float | None = None
    currency: str = "USD"
    source_ids: list[str] = field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    location_name: str | None = None
    geographic_zone: str | None = None
    opening_hours: str | None = None
    best_time_of_day: str | None = None
    is_day_trip: bool = False
    image_url: str | None = None
    image_search_url: str | None = None
    image_source_name: str | None = None
    image_source_url: str | None = None
    image_source_domain: str | None = None
    image_alt_text: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None
    image_license_url: str | None = None
    image_reuse_status: str | None = None
    image_width: int | None = None
    image_height: int | None = None
    booking_links: list[dict[str, Any]] = field(default_factory=list)
    rating: float | None = None
    review_count: int | None = None
    confidence_status: str = "estimated"
    selection_state: str = "recommended"  # "recommended" | "must_visit" | "excluded"
    match_reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ScheduledActivity:
    """An individual activity planned within a single day."""

    order_index: int
    title: str
    description: str | None = None
    activity_type: str = "activity"
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = None
    location_name: str | None = None
    location_address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    cost_amount: float | None = None
    currency: str | None = "USD"
    source_evidence_ids: list[str] = field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = field(default_factory=list)
    travel_from_prev_duration_minutes: int | None = None
    travel_from_prev_distance_km: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlannedDay:
    """A single scheduled day within an itinerary plan."""

    day_number: int
    date: date | None
    title: str
    description: str | None
    notes: str | None
    activities: list[ScheduledActivity] = field(default_factory=list)
    geographic_zone: str | None = None
    theme: str | None = None
    feasibility_score: int | None = None
    image_url: str | None = None
    image_search_url: str | None = None
    image_source_name: str | None = None
    image_source_url: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None
    image_license_url: str | None = None
    image_alt_text: str | None = None
    accommodation_anchor: dict[str, Any] | None = None


@dataclass(frozen=True)
class PlanningConstraints:
    """Constraints derived from user trip requirements for itinerary building."""

    days_count: int
    destination: str
    start_date: date | None = None
    end_date: date | None = None
    duration_nights: int | None = None
    departure_location: str | None = None
    budget_amount: float | None = None
    budget_currency: str = "USD"
    budget_basis: str | None = None
    interests: list[str] = field(default_factory=list)
    pace: str = "moderate"
    travellers: int = 1
    rooms: int | None = None
    special_requirements: list[str] = field(default_factory=list)
    preferred_area: str | None = None
    confirmed_destinations: list[str] = field(default_factory=list)
    destination_scope_mode: Literal["auto", "multi_region", "country_wide"] = "auto"
    restaurants: list[dict[str, Any]] = field(default_factory=list)
    day_trips: list[dict[str, Any]] = field(default_factory=list)
    selected_accommodation: dict[str, Any] | None = None
    accommodations: list[dict[str, Any]] = field(default_factory=list)
    food_budget_amount: float | None = None
    fx_rates: Any = None
    research_data: dict[str, Any] | None = None


@dataclass(frozen=True)
class ItineraryPlan:
    """Complete multi-day itinerary proposal produced by the planning engine."""

    title: str
    description: str | None
    days: list[PlannedDay]
    total_cost: float | None
    currency: str = "USD"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of itinerary constraint validation."""

    is_valid: bool
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@runtime_checkable
class AttractionSelector(Protocol):
    """Selects and prioritizes the best attractions matching traveler preferences."""

    async def select_attractions(
        self,
        candidates: list[AttractionCandidate],
        constraints: PlanningConstraints,
    ) -> list[AttractionCandidate]:
        """Filter and rank candidate attractions based on interests, duration, and pacing."""
        ...


@runtime_checkable
class GeographicPlannerInterface(Protocol):
    """Clusters and orders attractions geographically to minimize travel backtracking."""

    def cluster_and_sequence(
        self,
        attractions: list[AttractionCandidate],
        num_days: int,
    ) -> list[list[AttractionCandidate]]:
        """Divide attractions into day buckets and sequence within each day."""
        ...


@runtime_checkable
class ScheduleBuilder(Protocol):
    """Constructs realistic time-slotted day schedules with meal and transit allocations."""

    def build_day_schedule(
        self,
        day_number: int,
        date: date | None,
        attractions: list[AttractionCandidate],
        constraints: PlanningConstraints,
    ) -> PlannedDay:
        """Create time-sequenced activities for one day."""
        ...


@runtime_checkable
class ConstraintValidator(Protocol):
    """Checks that an itinerary plan satisfies all trip requirements and physical limits."""

    def validate(
        self,
        plan: ItineraryPlan,
        constraints: PlanningConstraints,
    ) -> ValidationResult:
        """Validate budget limits, daily pacing, and duration bounds."""
        ...


@runtime_checkable
class ItineraryGenerator(Protocol):
    """High-level orchestrator that coordinates selection, planning, and scheduling."""

    async def generate_itinerary(
        self,
        candidates: list[AttractionCandidate],
        constraints: PlanningConstraints,
    ) -> ItineraryPlan:
        """Produce a complete validated itinerary plan."""
        ...
