"""Structured travel booking research modules for PlanMyTravel."""

from planmytravel.ai.research.booking.accommodation import (
    AccommodationSearchCriteria,
    build_accommodation_search_queries,
    derive_accommodation_criteria,
    rank_and_enrich_hotels,
)
from planmytravel.ai.research.booking.flights import (
    build_flight_search_queries,
    normalize_and_enrich_flights,
)
from planmytravel.ai.research.booking.orchestrator import (
    BookingResearchBundle,
    BookingResearchOrchestrator,
)
from planmytravel.ai.research.booking.trains import (
    build_train_search_queries,
    normalize_and_enrich_trains,
)
from planmytravel.ai.research.booking.transfers import (
    build_transfer_search_queries,
    normalize_and_enrich_transfers,
)

__all__ = [
    "AccommodationSearchCriteria",
    "BookingResearchBundle",
    "BookingResearchOrchestrator",
    "build_accommodation_search_queries",
    "build_flight_search_queries",
    "build_train_search_queries",
    "build_transfer_search_queries",
    "derive_accommodation_criteria",
    "normalize_and_enrich_flights",
    "normalize_and_enrich_trains",
    "normalize_and_enrich_transfers",
    "rank_and_enrich_hotels",
]
