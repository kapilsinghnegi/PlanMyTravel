"""Rail and train booking research, official source grounding, and search links."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.sources import normalize_url
from planmytravel.core.config import Settings
from planmytravel.planning.booking import (
    BookingLinkBuilder,
    classify_external_link_url,
    sanitize_external_url,
)
from planmytravel.planning.money import resolve_explicit_or_parsed_money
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

_OFFICIAL_RAIL_DOMAINS = (
    "irctc.co.in",
    "indianrailways.gov.in",
    "indianrail.gov.in",
    "nationalrail.co.uk",
    "amtrak.com",
    "bahn.de",
    "sncf-connect.com",
    "jreast.co.jp",
)


def _train_id(key: str) -> str:
    return f"train-{hashlib.sha256(key.encode()).hexdigest()[:12]}"


def build_train_search_queries(
    brief: ResearchBrief,
    requirements: TripRequirements,
    settings: Settings,
) -> list[tuple[str, str]]:
    """Build train research query when origin and destination differ."""
    origin = (requirements.departure_location or "").strip()
    destination = (requirements.destination or brief.destination).strip()
    if not origin or origin.lower() == destination.lower():
        return []
    year = date.today().year
    _ = settings
    return [
        (
            "trains",
            f"trains from {origin} to {destination} timetable IRCTC Express duration fare {year}",
        )
    ]


def normalize_and_enrich_trains(
    routes: list[TransportRouteOption],
    *,
    requirements: TripRequirements,
    source_map: dict[str, ResearchSource],
    now: datetime,
) -> tuple[list[TransportRouteOption], CategoryResearchStatus]:
    """Normalize rail options without fabricating times or seat availability."""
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

    rail_routes = [
        r
        for r in routes
        if any(k in r.mode.lower() for k in ("train", "rail", "shatabdi", "vande", "express"))
    ]
    seen: set[str] = set()
    enriched: list[TransportRouteOption] = []

    for idx, route in enumerate(rail_routes):
        dep = (route.departure_location or origin).strip()
        arr = (route.arrival_location or destination).strip()
        dedupe_key = f"{dep.lower()}:{arr.lower()}:{(route.train_number or route.operator or idx)}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        matched = [source_map[sid] for sid in route.source_ids if sid in source_map]
        raw_listing = sanitize_external_url(route.listing_url)
        listing_url = (
            raw_listing
            if raw_listing
            and classify_external_link_url(raw_listing) in ("direct_booking", "official_provider")
            else None
        )
        if not listing_url:
            for src in matched:
                if any(
                    dom in src.domain.lower() for dom in _OFFICIAL_RAIL_DOMAINS
                ) or src.category in (
                    SourceCategory.OFFICIAL,
                    SourceCategory.TRANSPORT,
                    SourceCategory.BOOKING,
                ):
                    cand_url = sanitize_external_url(src.url)
                    if cand_url and classify_external_link_url(cand_url) in (
                        "direct_booking",
                        "official_provider",
                    ):
                        listing_url = cand_url
                        break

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
                [*(s.url for s in matched), *([raw_listing] if raw_listing else [])]
            )
        ]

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
                mode="train",
                travel_date=travel_date,
                listing_url=listing_url,
                provider_name=route.operator or "IRCTC / Rail",
            )
        ][:6]

        is_official = any(
            any(dom in s.domain.lower() for dom in _OFFICIAL_RAIL_DOMAINS)
            or s.category == SourceCategory.OFFICIAL
            for s in matched
        )
        parsed_money = resolve_explicit_or_parsed_money(
            explicit_amount=route.price_amount,
            explicit_currency=route.price_currency,
            note=route.price_note,
            context_text=f"{dep} {arr}",
            context_currency=None,
            default_scope=(route.price_scope.value if route.price_scope else "round_trip"),
        )
        eff_amount = (
            float(parsed_money.amount) if parsed_money.amount is not None else route.price_amount
        )
        eff_currency = parsed_money.currency or route.price_currency
        price_status = BookingPriceStatus.UNAVAILABLE
        if eff_amount is not None:
            price_status = (
                BookingPriceStatus.SOURCED_INDICATIVE if matched else BookingPriceStatus.ESTIMATED
            )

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
            elif is_official or any(s.verification == VerificationStatus.VERIFIED for s in matched):
                confidence = DataConfidence.VERIFIED
            else:
                confidence = DataConfidence.ESTIMATED

        enriched.append(
            route.model_copy(
                update={
                    "id": route.id or _train_id(dedupe_key),
                    "mode": "Train",
                    "departure_location": dep,
                    "arrival_location": arr,
                    "listing_url": listing_url,
                    "price_amount": eff_amount,
                    "price_currency": eff_currency,
                    "price_min": (
                        float(parsed_money.amount_min)
                        if parsed_money.amount_min is not None
                        else route.price_min
                    ),
                    "price_max": (
                        float(parsed_money.amount_max)
                        if parsed_money.amount_max is not None
                        else route.price_max
                    ),
                    "price_status": price_status,
                    "price_scope": route.price_scope or PriceScope.ROUND_TRIP,
                    "booking_links": links,
                    "informational_links": info_links,
                    "last_researched_at": route.last_researched_at or now,
                    "confidence_status": confidence,
                    "source_urls": [u for u in (normalize_url(s.url) for s in matched) if u][:4],
                }
            )
        )

    if not enriched:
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
                mode="train",
                travel_date=travel_date,
            )
        ][:6]
        enriched.append(
            TransportRouteOption(
                id=_train_id(f"search:{origin}:{destination}"),
                mode="Train",
                departure_location=origin,
                arrival_location=destination,
                price_note=(
                    "Check train availability, schedules, and fares directly on rail booking sites."
                ),
                price_status=BookingPriceStatus.UNAVAILABLE,
                price_scope=PriceScope.PER_PERSON,
                booking_links=fallback_links,
                last_researched_at=now,
                confidence_status=DataConfidence.UNKNOWN,
            )
        )
        return enriched, CategoryResearchStatus(
            category="trains",
            status=BookingCategoryState.PARTIAL,
            message=(
                "Train schedules and fares could not be verified; official rail links provided."
            ),
            option_count=1,
            last_researched_at=now,
        )

    return enriched, CategoryResearchStatus(
        category="trains",
        status=BookingCategoryState.COMPLETED,
        message=f"Found {len(enriched)} rail option(s) with booking links.",
        option_count=len(enriched),
        last_researched_at=now,
    )


__all__ = ["build_train_search_queries", "normalize_and_enrich_trains"]
