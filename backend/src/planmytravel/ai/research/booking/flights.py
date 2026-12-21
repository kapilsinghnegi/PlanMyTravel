"""Flight research queries, feasibility validation, evidence grounding, and search links."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.providers.ourairports import OurAirportsReferenceService
from planmytravel.ai.research.transport_feasibility import (
    CanonicalTransportMode,
    assess_corridor_feasibility,
    classify_transport_mode,
    is_indian_rail_corridor,
    validate_and_normalize_route,
)
from planmytravel.core.config import Settings
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.geo.hierarchy import ordered_destination_names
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


def _route_id(key: str) -> str:
    return f"flight-{hashlib.sha256(key.encode()).hexdigest()[:12]}"


def build_flight_search_queries(
    brief: ResearchBrief,
    requirements: TripRequirements,
    settings: Settings,
) -> list[tuple[str, str]]:
    """Build flight search query only when origin is known and differs from destination."""
    origin = (requirements.departure_location or "").strip()
    raw_dest = (requirements.destination or brief.destination).strip()
    dest_targets = ordered_destination_names(
        raw_dest,
        requirements.confirmed_destinations or brief.confirmed_destinations,
    )
    destination = dest_targets[0] if dest_targets else raw_dest
    if not origin or origin.lower() == destination.lower():
        return []
    year = date.today().year
    date_hint = ""
    if requirements.travel_dates and requirements.travel_dates.start_date:
        date_hint = requirements.travel_dates.start_date.isoformat()
    elif brief.travel_dates:
        date_hint = brief.travel_dates
    _ = settings
    return [
        (
            "flights",
            " ".join(
                p
                for p in (
                    f"flights from {origin} to {destination}",
                    date_hint,
                    "airlines duration non-stop fares",
                    str(year),
                )
                if p
            ),
        )
    ]


def _validate_airport_code_with_reference(
    code: str | None,
    location: str | None,
    *,
    route_supported: bool,
    airport_reference: OurAirportsReferenceService | None,
) -> str | None:
    """Validate an existing airport code conservatively or resolve missing IATA on supported routes.

    - Preserves existing codes when the reference dataset is unavailable, the code is
      unknown/unrecognized, the code is ambiguous, or the airport is a small airport.
    - Rejects an existing code ONLY when OurAirports positively confirms it is closed or
      an explicitly excluded non-passenger facility (e.g., heliport, seaplane_base).
    """
    if airport_reference is None or not airport_reference.is_available():
        return code
    if code:
        res = airport_reference.resolve_code(code, include_small=True)
        if res.status == "unavailable":
            return code
        if res.status == "resolved" and res.selected is not None:
            return res.selected.iata_code or res.selected.icao_code or code
        if res.status == "ambiguous":
            return code
        # Only reject when dataset provides positive evidence of a closed/excluded facility.
        if res.status == "unresolved" and res.excluded_matches:
            return None
        return code
    if route_supported and location:
        dest_res = airport_reference.resolve_destination(location)
        if dest_res.status == "resolved" and dest_res.selected is not None:
            return dest_res.selected.iata_code
    return None


def normalize_and_enrich_flights(
    routes: list[TransportRouteOption],
    *,
    requirements: TripRequirements,
    source_map: dict[str, ResearchSource],
    now: datetime,
    evidence: Sequence[dict[str, Any]] | None = None,
    airport_reference: OurAirportsReferenceService | None = None,
) -> tuple[list[TransportRouteOption], CategoryResearchStatus]:
    """Normalize researched flights with strict evidence grounding and search links."""
    origin = (requirements.departure_location or "").strip() or None
    raw_dest = (requirements.destination or "Destination").strip()
    dest_targets = ordered_destination_names(raw_dest, requirements.confirmed_destinations)
    destination = dest_targets[0] if dest_targets else raw_dest
    travel_date = requirements.travel_dates.start_date if requirements.travel_dates else None

    if not origin or origin.lower() == destination.lower():
        return [], CategoryResearchStatus(
            category="flights",
            status=BookingCategoryState.SKIPPED,
            message="Departure location not specified or matches destination.",
            option_count=0,
            last_researched_at=now,
        )

    air_feas = assess_corridor_feasibility(origin, destination, mode="flight")
    if air_feas.status == FeasibilityStatus.INFEASIBLE:
        return [], CategoryResearchStatus(
            category="flights",
            status=BookingCategoryState.SKIPPED,
            message=air_feas.reason or "Flights are not applicable for this route.",
            option_count=0,
            last_researched_at=now,
        )

    flight_routes = [
        r for r in routes if classify_transport_mode(r.mode) == CanonicalTransportMode.AIR
    ]
    seen: set[str] = set()
    enriched: list[TransportRouteOption] = []

    for idx, route in enumerate(flight_routes):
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
        is_supported = validated.route_support_status == RouteSupportStatus.SUPPORTED
        eff_origin_code = _validate_airport_code_with_reference(
            validated.origin_code,
            dep,
            route_supported=is_supported,
            airport_reference=airport_reference,
        )
        eff_dest_code = _validate_airport_code_with_reference(
            validated.destination_code,
            arr,
            route_supported=is_supported,
            airport_reference=airport_reference,
        )
        op_low = (validated.operator or "").lower()
        dedupe_key = f"{dep.lower()}:{arr.lower()}:{op_low}:{validated.departure_time or idx}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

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
                mode="flight",
                travel_date=travel_date,
                listing_url=validated.listing_url,
                provider_name=validated.operator,
                include_indian_providers=is_indian_rail_corridor(dep, arr),
            )
        ][:6]

        enriched.append(
            validated.model_copy(
                update={
                    "id": validated.id or _route_id(dedupe_key),
                    "mode": "Flight",
                    "origin_code": eff_origin_code,
                    "destination_code": eff_dest_code,
                    "booking_links": links,
                    "informational_links": info_links,
                }
            )
        )

    if not enriched:
        # Provide external search link without fabricating schedules or fares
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
                mode="flight",
                travel_date=travel_date,
                include_indian_providers=is_indian_rail_corridor(origin, destination),
            )
        ][:6]
        enriched.append(
            TransportRouteOption(
                id=_route_id(f"search:{origin}:{destination}"),
                mode="Flight",
                departure_location=origin,
                arrival_location=destination,
                price_note=(
                    "Live flight schedules and fares unavailable — search external booking links."
                ),
                price_status=BookingPriceStatus.UNAVAILABLE,
                price_scope=PriceScope.PER_PERSON,
                feasibility_status=air_feas.status,
                feasibility_note=air_feas.reason,
                route_support_status=RouteSupportStatus.UNAVAILABLE,
                schedule_status=ScheduleStatus.UNAVAILABLE,
                booking_links=fallback_links,
                last_researched_at=now,
                confidence_status=DataConfidence.UNKNOWN,
            )
        )
        return enriched, CategoryResearchStatus(
            category="flights",
            status=BookingCategoryState.PARTIAL,
            message="Live flight fares could not be verified; flight search links are provided.",
            option_count=1,
            last_researched_at=now,
        )

    has_supported = any(r.route_support_status == RouteSupportStatus.SUPPORTED for r in enriched)
    return enriched, CategoryResearchStatus(
        category="flights",
        status=(BookingCategoryState.COMPLETED if has_supported else BookingCategoryState.PARTIAL),
        message=(
            f"Found {len(enriched)} flight option(s) with comparison links."
            if has_supported
            else "Flight schedules and fares could not be verified from retrieved sources."
        ),
        option_count=len(enriched),
        last_researched_at=now,
    )


__all__ = ["build_flight_search_queries", "normalize_and_enrich_flights"]
