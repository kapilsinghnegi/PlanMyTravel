"""Rail and train booking research, feasibility validation, and search links."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.transport_feasibility import (
    CanonicalTransportMode,
    assess_corridor_feasibility,
    classify_transport_mode,
    is_indian_rail_corridor,
    validate_and_normalize_route,
)
from planmytravel.core.config import Settings
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingCategoryState,
    BookingPriceStatus,
    CategoryResearchStatus,
    DataConfidence,
    ExternalLinkSchema,
    FeasibilityStatus,
    PriceScope,
    ResearchSource,
    RouteSupportStatus,
    ScheduleStatus,
    TransportRouteOption,
)


def _train_id(key: str) -> str:
    return f"train-{hashlib.sha256(key.encode()).hexdigest()[:12]}"


def build_train_search_queries(
    brief: ResearchBrief,
    requirements: TripRequirements,
    settings: Settings,
) -> list[tuple[str, str]]:
    """Build train research query only when continuous rail is not geographically infeasible."""
    origin = (requirements.departure_location or "").strip()
    destination = (requirements.destination or brief.destination).strip()
    if not origin or origin.lower() == destination.lower():
        return []
    feasibility = assess_corridor_feasibility(origin, destination, mode="rail")
    if feasibility.status == FeasibilityStatus.INFEASIBLE:
        return []
    year = date.today().year
    _ = settings
    if is_indian_rail_corridor(origin, destination):
        return [
            (
                "trains",
                f"trains from {origin} to {destination} timetable IRCTC Express "
                f"duration fare {year}",
            )
        ]
    return [
        (
            "trains",
            f"trains from {origin} to {destination} rail route operator duration fare {year}",
        )
    ]


def normalize_and_enrich_trains(
    routes: list[TransportRouteOption],
    *,
    requirements: TripRequirements,
    source_map: dict[str, ResearchSource],
    now: datetime,
    evidence: Sequence[dict[str, Any]] | None = None,
) -> tuple[list[TransportRouteOption], CategoryResearchStatus]:
    """Normalize rail options with strict geographic feasibility and evidence checks."""
    origin = (requirements.departure_location or "").strip() or None
    destination = (requirements.destination or "Destination").strip()
    travel_date = requirements.travel_dates.start_date if requirements.travel_dates else None

    if not origin or origin.lower() == destination.lower():
        return [], CategoryResearchStatus(
            category="trains",
            status=BookingCategoryState.SKIPPED,
            message="Departure location not specified or matches destination.",
            option_count=0,
            last_researched_at=now,
        )

    corridor_feasibility = assess_corridor_feasibility(origin, destination, mode="rail")
    if corridor_feasibility.status == FeasibilityStatus.INFEASIBLE:
        return [], CategoryResearchStatus(
            category="trains",
            status=BookingCategoryState.SKIPPED,
            message=(
                corridor_feasibility.reason
                or "No continuous passenger rail corridor exists between origin and destination."
            ),
            option_count=0,
            last_researched_at=now,
        )

    rail_routes = [
        r for r in routes if classify_transport_mode(r.mode) == CanonicalTransportMode.RAIL
    ]
    seen: set[str] = set()
    enriched: list[TransportRouteOption] = []

    for idx, route in enumerate(rail_routes):
        validated, _drop_reason = validate_and_normalize_route(
            route,
            default_origin=origin,
            default_destination=destination,
            source_map=source_map,
            now=now,
            evidence=evidence,
        )
        if validated is None:
            continue
        dep = (validated.departure_location or origin).strip()
        arr = (validated.arrival_location or destination).strip()
        dedupe_key = (
            f"{dep.lower()}:{arr.lower()}:{validated.train_number or validated.operator or idx}"
        )
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        indian_rail = is_indian_rail_corridor(dep, arr)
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
                origin=dep,
                destination=arr,
                mode="train",
                travel_date=travel_date,
                listing_url=validated.listing_url,
                provider_name=validated.operator or ("IRCTC / Rail" if indian_rail else "Rail"),
                include_indian_providers=indian_rail,
            )
        ][:6]

        enriched.append(
            validated.model_copy(
                update={
                    "id": validated.id or _train_id(dedupe_key),
                    "mode": "Train",
                    "booking_links": links,
                    "informational_links": info_links,
                }
            )
        )

    if not enriched:
        indian_rail = is_indian_rail_corridor(origin, destination)
        fallback_links = [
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
                destination=destination,
                mode="train",
                travel_date=travel_date,
                include_indian_providers=indian_rail,
            )
        ][:6]
        note = (
            corridor_feasibility.reason
            if corridor_feasibility.reason
            else "Check train availability, schedules, and fares directly on rail booking sites."
        )
        enriched.append(
            TransportRouteOption(
                id=_train_id(f"search:{origin}:{destination}"),
                mode="Train",
                departure_location=origin,
                arrival_location=destination,
                price_note=note[:200],
                price_status=BookingPriceStatus.UNAVAILABLE,
                price_scope=PriceScope.PER_PERSON,
                feasibility_status=corridor_feasibility.status,
                feasibility_note=corridor_feasibility.reason,
                route_support_status=RouteSupportStatus.UNAVAILABLE,
                schedule_status=ScheduleStatus.UNAVAILABLE,
                booking_links=fallback_links,
                last_researched_at=now,
                confidence_status=DataConfidence.UNKNOWN,
            )
        )
        return enriched, CategoryResearchStatus(
            category="trains",
            status=BookingCategoryState.PARTIAL,
            message=(
                "Rail feasibility checked; specific schedules and fares could not be verified."
            ),
            option_count=1,
            last_researched_at=now,
        )

    has_supported = any(r.route_support_status == RouteSupportStatus.SUPPORTED for r in enriched)
    return enriched, CategoryResearchStatus(
        category="trains",
        status=(BookingCategoryState.COMPLETED if has_supported else BookingCategoryState.PARTIAL),
        message=(
            f"Found {len(enriched)} rail option(s) with source attribution."
            if has_supported
            else "Rail route details and schedules could not be verified from sources."
        ),
        option_count=len(enriched),
        last_researched_at=now,
    )


__all__ = ["build_train_search_queries", "normalize_and_enrich_trains"]
