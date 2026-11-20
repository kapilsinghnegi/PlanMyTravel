"""Category-isolated booking research orchestration across stay, flights, rail, and transfers."""

from __future__ import annotations

import logging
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
from planmytravel.core.config import Settings
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.images import ImageEnricher
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    AccommodationArea,
    BookingCategoryState,
    BookingPriceStatus,
    CategoryResearchStatus,
    DataConfidence,
    DayTripOption,
    ExternalLinkSchema,
    HotelOption,
    PriceScope,
    ResearchSource,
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

        # Preserve any bus/intercity non-flight/non-rail routes cleanly
        destination = (requirements.destination or "Destination").strip()
        travel_date = requirements.travel_dates.start_date if requirements.travel_dates else None
        for idx, route in enumerate(routes):
            mode_low = route.mode.lower()
            if any(
                k in mode_low
                for k in ("flight", "air", "train", "rail", "shatabdi", "vande", "express")
            ):
                continue
            origin = route.departure_location or requirements.departure_location
            arrival = route.arrival_location or destination
            links = [
                ExternalLinkSchema(
                    label=link.label,
                    url=link.url,
                    provider=link.provider,
                    link_type=link.link_type,
                    is_external=True,
                )
                for link in BookingLinkBuilder.transport_route_links(
                    origin=origin,
                    destination=arrival,
                    mode=route.mode,
                    travel_date=travel_date,
                    listing_url=route.listing_url,
                    provider_name=route.operator,
                )
            ][:6]
            out_routes.append(
                route.model_copy(
                    update={
                        "id": route.id or f"route-{idx}",
                        "departure_location": origin,
                        "arrival_location": arrival,
                        "price_scope": route.price_scope or PriceScope.ROUND_TRIP,
                        "price_status": (
                            BookingPriceStatus.SOURCED_INDICATIVE
                            if route.price_amount is not None
                            else BookingPriceStatus.UNAVAILABLE
                        ),
                        "booking_links": links,
                        "last_researched_at": now,
                        "confidence_status": (
                            DataConfidence.ESTIMATED if route.source_ids else DataConfidence.UNKNOWN
                        ),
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
