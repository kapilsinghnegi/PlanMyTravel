"""Flight research queries, evidence grounding, and external search URLs."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.sources import normalize_url
from planmytravel.core.config import Settings
from planmytravel.planning.booking import BookingLinkBuilder, sanitize_external_url
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingCategoryState,
    BookingPriceStatus,
    CategoryResearchStatus,
    DataConfidence,
    ExternalLinkSchema,
    PriceScope,
    ResearchSource,
    SourceCategory,
    TransportRouteOption,
    VerificationStatus,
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
    destination = (requirements.destination or brief.destination).strip()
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


def normalize_and_enrich_flights(
    routes: list[TransportRouteOption],
    *,
    requirements: TripRequirements,
    source_map: dict[str, ResearchSource],
    now: datetime,
) -> tuple[list[TransportRouteOption], CategoryResearchStatus]:
    """Normalize researched flights and ensure safe external flight search links."""
    origin = (requirements.departure_location or "").strip() or None
    destination = (requirements.destination or "Destination").strip()
    travel_date = requirements.travel_dates.start_date if requirements.travel_dates else None

    if not origin or origin.lower() == destination.lower():
        return [], CategoryResearchStatus(
            category="flights",
            status=BookingCategoryState.SKIPPED,
            message="Departure location not specified or matches destination.",
            option_count=0,
            last_researched_at=now,
        )

    flight_routes = [r for r in routes if "flight" in r.mode.lower() or "air" in r.mode.lower()]
    seen: set[str] = set()
    enriched: list[TransportRouteOption] = []

    for idx, route in enumerate(flight_routes):
        dep = (route.departure_location or origin).strip()
        arr = (route.arrival_location or destination).strip()
        op_low = (route.operator or "").lower()
        dedupe_key = f"{dep.lower()}:{arr.lower()}:{op_low}:{route.departure_time or idx}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        matched = [source_map[sid] for sid in route.source_ids if sid in source_map]
        listing_url = sanitize_external_url(route.listing_url)
        if not listing_url:
            for src in matched:
                if src.category in (
                    SourceCategory.BOOKING,
                    SourceCategory.TRANSPORT,
                    SourceCategory.OFFICIAL,
                ):
                    listing_url = sanitize_external_url(src.url)
                    break

        links = [
            ExternalLinkSchema(
                label=link.label,
                url=link.url,
                provider=link.provider,
                link_type=link.link_type,
                is_external=True,
            )
            for link in BookingLinkBuilder.transport_route_links(
                origin=dep,
                destination=arr,
                mode="flight",
                travel_date=travel_date,
                listing_url=listing_url,
                provider_name=route.operator,
            )
        ][:6]

        price_status = BookingPriceStatus.UNAVAILABLE
        if route.price_amount is not None:
            if listing_url and any(s.verification == VerificationStatus.VERIFIED for s in matched):
                price_status = BookingPriceStatus.SOURCED_INDICATIVE
            elif matched:
                price_status = BookingPriceStatus.SOURCED_INDICATIVE
            else:
                price_status = BookingPriceStatus.ESTIMATED

        confidence = DataConfidence.UNKNOWN
        if matched:
            oldest = max(
                (
                    now
                    - (
                        s.retrieved_at.replace(tzinfo=UTC)
                        if s.retrieved_at.tzinfo is None
                        else s.retrieved_at
                    )
                ).days
                for s in matched
            )
            if oldest > 90:
                confidence = DataConfidence.OUTDATED_POSSIBLE
            elif any(s.verification == VerificationStatus.VERIFIED for s in matched):
                confidence = DataConfidence.VERIFIED
            else:
                confidence = DataConfidence.ESTIMATED

        enriched.append(
            route.model_copy(
                update={
                    "id": route.id or _route_id(dedupe_key),
                    "mode": "Flight",
                    "departure_location": dep,
                    "arrival_location": arr,
                    "listing_url": listing_url,
                    "price_status": price_status,
                    "price_scope": route.price_scope or PriceScope.ROUND_TRIP,
                    "booking_links": links,
                    "last_researched_at": route.last_researched_at or now,
                    "confidence_status": confidence,
                    "source_urls": [u for u in (normalize_url(s.url) for s in matched) if u][:4],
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
            )
            for link in BookingLinkBuilder.transport_route_links(
                origin=origin,
                destination=destination,
                mode="flight",
                travel_date=travel_date,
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

    return enriched, CategoryResearchStatus(
        category="flights",
        status=BookingCategoryState.COMPLETED,
        message=f"Found {len(enriched)} flight option(s) with comparison links.",
        option_count=len(enriched),
        last_researched_at=now,
    )


__all__ = ["build_flight_search_queries", "normalize_and_enrich_flights"]
