"""Category-isolated booking research orchestration across stay, flights, rail, and transfers."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from planmytravel.ai.research.booking.accommodation import (
    build_accommodation_search_queries,
    rank_and_enrich_hotels,
)
from planmytravel.ai.research.booking.flights import (
    build_flight_search_queries,
    normalize_and_enrich_flights,
)
from planmytravel.ai.research.booking.trains import (
    build_train_search_queries,
    normalize_and_enrich_trains,
)
from planmytravel.ai.research.booking.transfers import (
    build_transfer_search_queries,
    normalize_and_enrich_transfers,
)
from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.providers.osm_ferry import FerryTopologyAssessment
from planmytravel.ai.research.providers.ourairports import OurAirportsReferenceService
from planmytravel.ai.research.transport_feasibility import (
    CanonicalTransportMode,
    classify_transport_mode,
    is_indian_rail_corridor,
    validate_and_normalize_route,
)
from planmytravel.core.config import Settings
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.geo.hierarchy import ordered_destination_names
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.money import FXRateTable
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    AccommodationArea,
    BookingCategoryState,
    CategoryResearchStatus,
    DayTripOption,
    ExternalLinkSchema,
    HotelOption,
    PriceScope,
    ResearchSource,
    RoadRoutingMetadata,
    TransferOption,
    TransportRouteOption,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BookingResearchBundle:
    hotels: list[HotelOption] = field(default_factory=list)
    areas: list[AccommodationArea] = field(default_factory=list)
    routes: list[TransportRouteOption] = field(default_factory=list)
    transfers: list[TransferOption] = field(default_factory=list)
    category_statuses: list[CategoryResearchStatus] = field(default_factory=list)


class BookingResearchOrchestrator:
    """Coordinates independent category-scoped booking research and normalization."""

    @staticmethod
    def build_category_queries(
        brief: ResearchBrief,
        requirements: TripRequirements,
        settings: Settings,
    ) -> list[tuple[str, str]]:
        """Build deduplicated category-specific search queries for booking options."""
        entries: list[tuple[str, str]] = []
        entries.extend(build_accommodation_search_queries(brief, requirements, settings))
        entries.extend(build_flight_search_queries(brief, requirements, settings))
        entries.extend(build_train_search_queries(brief, requirements, settings))
        entries.extend(build_transfer_search_queries(brief, requirements, settings))
        return entries

    @staticmethod
    def normalize_all(
        *,
        hotels: list[HotelOption],
        areas: list[AccommodationArea],
        routes: list[TransportRouteOption],
        transfers: list[TransferOption],
        day_trips: list[DayTripOption],
        requirements: TripRequirements,
        source_map: dict[str, ResearchSource],
        evidence: list[dict[str, Any]] | None,
        now: datetime,
        enricher: ImageEnricher,
        airport_reference: OurAirportsReferenceService | None = None,
        ferry_topologies: Mapping[tuple[str, str], FerryTopologyAssessment] | None = None,
        road_routes: Mapping[tuple[str, str], RoadRoutingMetadata] | None = None,
        fx_rates: FXRateTable | None = None,
    ) -> BookingResearchBundle:
        """Run each booking category normalization independently so errors stay isolated."""
        statuses: list[CategoryResearchStatus] = []
        out_hotels: list[HotelOption] = []
        out_areas: list[AccommodationArea] = list(areas)
        out_routes: list[TransportRouteOption] = []
        out_transfers: list[TransferOption] = []

        try:
            out_hotels, out_areas, acc_status = rank_and_enrich_hotels(
                hotels,
                areas=areas,
                requirements=requirements,
                source_map=source_map,
                evidence=evidence,
                now=now,
                enricher=enricher,
                fx_rates=fx_rates,
            )
            statuses.append(acc_status)
        except Exception as exc:
            logger.warning("Accommodation booking normalization failed cleanly: %s", exc)
            statuses.append(
                CategoryResearchStatus(
                    category="accommodation",
                    status=BookingCategoryState.FAILED,
                    message="Accommodation comparison temporarily unavailable.",
                    option_count=0,
                    last_researched_at=now,
                )
            )

        try:
            flights, fl_status = normalize_and_enrich_flights(
                routes,
                requirements=requirements,
                source_map=source_map,
                now=now,
                evidence=evidence,
                airport_reference=airport_reference,
            )
            out_routes.extend(flights)
            statuses.append(fl_status)
        except Exception as exc:
            logger.warning("Flight booking normalization failed cleanly: %s", exc)
            statuses.append(
                CategoryResearchStatus(
                    category="flights",
                    status=BookingCategoryState.FAILED,
                    message="Flight options temporarily unavailable.",
                    option_count=0,
                    last_researched_at=now,
                )
            )

        try:
            trains, tr_status = normalize_and_enrich_trains(
                routes,
                requirements=requirements,
                source_map=source_map,
                now=now,
                evidence=evidence,
            )
            out_routes.extend(trains)
            statuses.append(tr_status)
        except Exception as exc:
            logger.warning("Train booking normalization failed cleanly: %s", exc)
            statuses.append(
                CategoryResearchStatus(
                    category="trains",
                    status=BookingCategoryState.FAILED,
                    message="Train options temporarily unavailable.",
                    option_count=0,
                    last_researched_at=now,
                )
            )

        # Validate non-flight/non-rail intercity routes (bus, coach, ferry, multimodal)
        raw_dest = (requirements.destination or "Destination").strip()
        dest_targets = ordered_destination_names(raw_dest, requirements.confirmed_destinations)
        destination = dest_targets[0] if dest_targets else raw_dest
        default_origin = (requirements.departure_location or "").strip() or None
        travel_date = requirements.travel_dates.start_date if requirements.travel_dates else None
        for idx, route in enumerate(routes):
            canon_mode = classify_transport_mode(route.mode)
            if canon_mode in {CanonicalTransportMode.AIR, CanonicalTransportMode.RAIL}:
                continue
            validated, _drop_reason = validate_and_normalize_route(
                route,
                default_origin=default_origin,
                default_destination=destination,
                source_map=source_map,
                now=now,
                evidence=evidence,
                ferry_topologies=ferry_topologies,
                road_routes=road_routes,
            )
            if validated is None:
                continue
            origin = validated.departure_location or default_origin
            arrival = validated.arrival_location or destination
            links = [
                ExternalLinkSchema(
                    label=link.label,
                    url=link.url,
                    provider=link.provider,
                    link_type=link.link_type,
                    is_external=True,
                    is_search_link=link.is_search_link,
                    availability_note=link.availability_note,
                )
                for link in BookingLinkBuilder.transport_route_links(
                    origin=origin,
                    destination=arrival,
                    mode=validated.mode,
                    travel_date=travel_date,
                    listing_url=validated.listing_url,
                    provider_name=validated.operator,
                    include_indian_providers=is_indian_rail_corridor(origin, arrival),
                )
            ][:6]
            info_links = [
                ExternalLinkSchema(
                    label=link.label,
                    url=link.url,
                    provider=link.provider,
                    link_type=link.link_type,
                    is_external=link.is_external,
                    is_search_link=link.is_search_link,
                    availability_note=link.availability_note,
                )
                for link in BookingLinkBuilder.informational_links_for_urls(
                    [
                        *(validated.source_urls or []),
                        *([route.listing_url] if route.listing_url else []),
                    ]
                )
            ]
            out_routes.append(
                validated.model_copy(
                    update={
                        "id": validated.id or f"route-{idx}",
                        "price_scope": validated.price_scope or PriceScope.ROUND_TRIP,
                        "booking_links": links,
                        "informational_links": info_links,
                    }
                )
            )

        try:
            out_transfers, tx_status = normalize_and_enrich_transfers(
                transfers,
                day_trips=day_trips,
                requirements=requirements,
                source_map=source_map,
                now=now,
                airport_reference=airport_reference,
            )
            statuses.append(tx_status)
        except Exception as exc:
            logger.warning("Transfer normalization failed cleanly: %s", exc)
            statuses.append(
                CategoryResearchStatus(
                    category="transfers",
                    status=BookingCategoryState.FAILED,
                    message="Transfer options temporarily unavailable.",
                    option_count=0,
                    last_researched_at=now,
                )
            )

        return BookingResearchBundle(
            hotels=out_hotels,
            areas=out_areas,
            routes=out_routes,
            transfers=out_transfers,
            category_statuses=statuses,
        )


__all__ = ["BookingResearchBundle", "BookingResearchOrchestrator"]
