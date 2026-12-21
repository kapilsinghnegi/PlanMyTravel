"""Airport/railway transfers, local transport, rentals, and day-trip transport research."""

from __future__ import annotations

import hashlib
from datetime import datetime

from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.providers.ourairports import OurAirportsReferenceService
from planmytravel.ai.research.sources import normalize_url
from planmytravel.ai.research.transport_feasibility import destination_lacks_passenger_rail
from planmytravel.core.config import Settings
from planmytravel.planning.booking import BookingLinkBuilder, classify_external_link_url
from planmytravel.planning.geo.hierarchy import ordered_destination_names
from planmytravel.planning.geo.travel_time import TravelTimeEstimator
from planmytravel.planning.money import resolve_explicit_or_parsed_money
from planmytravel.planning.zones import _default_destination_zone, extract_mentioned_distance_km
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    BookingCategoryState,
    BookingPriceStatus,
    CategoryResearchStatus,
    DayTripOption,
    ExternalLinkSchema,
    PriceScope,
    ResearchSource,
    TransferOption,
)


def _transfer_id(key: str) -> str:
    return f"transfer-{hashlib.sha256(key.encode()).hexdigest()[:12]}"


def _infer_transfer_category(text: str) -> str:
    low = text.lower()
    if "airport" in low:
        return "airport_transfer"
    if "rail" in low or "station" in low or "train" in low:
        return "railway_transfer"
    if "rental" in low or "car hire" in low or "self drive" in low:
        return "rental_car"
    if "bus" in low or "metro" in low or "public" in low:
        return "public_transit"
    if "day trip" in low or "excursion" in low:
        return "day_trip_transport"
    if "taxi" in low or "cab" in low or "auto" in low or "uber" in low:
        return "local_taxi"
    return "intercity_transfer"


def build_transfer_search_queries(
    brief: ResearchBrief,
    requirements: TripRequirements,
    settings: Settings,
) -> list[tuple[str, str]]:
    """Build targeted airport/station transfer and local transport queries."""
    raw_dest = (requirements.destination or brief.destination).strip()
    dest_targets = ordered_destination_names(
        raw_dest,
        requirements.confirmed_destinations or brief.confirmed_destinations,
    )
    _ = settings
    if len(dest_targets) >= 2:
        return [
            (
                "transfers",
                f"{city} airport transfer railway station taxi car rental public transport",
            )
            for city in dest_targets[:4]
        ]
    destination = dest_targets[0] if dest_targets else raw_dest
    return [
        (
            "transfers",
            f"{destination} airport transfer railway station taxi car rental public transport",
        )
    ]


def normalize_and_enrich_transfers(
    transfers: list[TransferOption],
    *,
    day_trips: list[DayTripOption],
    requirements: TripRequirements,
    source_map: dict[str, ResearchSource],
    now: datetime,
    airport_reference: OurAirportsReferenceService | None = None,
) -> tuple[list[TransferOption], CategoryResearchStatus]:
    """Normalize transfers, link providers, and reuse Task 5.3A geographic estimates cleanly."""
    raw_dest = (requirements.destination or "Destination").strip()
    dest_targets = ordered_destination_names(raw_dest, requirements.confirmed_destinations)
    primary_destination = dest_targets[0] if dest_targets else raw_dest
    destination = primary_destination
    estimator = TravelTimeEstimator()
    seen: set[str] = set()
    enriched: list[TransferOption] = []

    for tr in transfers:
        key = tr.name.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)

        matched = [source_map[sid] for sid in tr.source_ids if sid in source_map]
        category = tr.transfer_category
        if category == "transfer":
            category = _infer_transfer_category(f"{tr.name} {tr.description}")

        # Resolve per-transfer city on multi-city trips instead of combined destination string.
        tr_text = f"{tr.name} {tr.description} {tr.route or ''}".lower()
        destination = next(
            (city for city in dest_targets if city.lower() in tr_text),
            primary_destination,
        )

        origin_hint: str | None = None
        if category == "airport_transfer":
            if airport_reference is not None and airport_reference.is_available():
                ap_res = airport_reference.resolve_destination(destination)
                if ap_res.status == "resolved" and ap_res.selected is not None:
                    ap = ap_res.selected
                    origin_hint = f"{ap.name} ({ap.iata_code})" if ap.iata_code else ap.name
            else:
                origin_hint = f"{destination} Airport"
        elif category == "railway_transfer":
            origin_hint = f"{destination} Railway Station"

        cand_url = matched[0].url if matched else None
        listing_url = (
            cand_url
            if cand_url
            and classify_external_link_url(cand_url) in ("direct_booking", "official_provider")
            else None
        )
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
            for link in BookingLinkBuilder.informational_links_for_urls([s.url for s in matched])
        ]
        links = [
            ExternalLinkSchema(
                label=link.label,
                url=link.url,
                provider=link.provider,
                link_type=link.link_type,
                is_external=True,
            )
            for link in BookingLinkBuilder.transfer_links(
                origin=origin_hint,
                destination=destination,
                transfer_type=category,
                listing_url=listing_url,
                provider_name=tr.provider,
            )
        ][:6]

        parsed_money = resolve_explicit_or_parsed_money(
            explicit_amount=tr.price_amount,
            explicit_currency=tr.price_currency,
            note=tr.price_note,
            context_text=f"{destination} {tr.route or ''} {tr.name}",
            context_currency=None,
            default_scope=(tr.price_scope.value if tr.price_scope else "one_time"),
        )
        eff_amount = (
            float(parsed_money.amount) if parsed_money.amount is not None else tr.price_amount
        )
        eff_currency = parsed_money.currency or tr.price_currency
        price_status = BookingPriceStatus.UNAVAILABLE
        if eff_amount is not None:
            price_status = (
                BookingPriceStatus.SOURCED_INDICATIVE if matched else BookingPriceStatus.ESTIMATED
            )

        enriched.append(
            tr.model_copy(
                update={
                    "id": tr.id or _transfer_id(key),
                    "transfer_category": category,
                    "route": tr.route
                    or (f"{origin_hint} to {destination}" if origin_hint else None),
                    "price_amount": eff_amount,
                    "price_currency": eff_currency,
                    "price_scope": tr.price_scope or PriceScope.ONE_TIME,
                    "price_status": price_status,
                    "is_approximate": True,
                    "booking_links": links,
                    "informational_links": info_links,
                    "last_researched_at": tr.last_researched_at or now,
                    "source_urls": [u for u in (normalize_url(s.url) for s in matched) if u][:4],
                }
            )
        )

    # Reset to primary destination for day-trip / default transfer fallbacks.
    destination = primary_destination
    # Reuse Task 5.3A TravelTimeEstimator for day-trip transport (flagged approximate)
    for dt_opt in day_trips[:3]:
        dt_key = f"day-trip transfer to {dt_opt.name}".lower()
        if dt_key in seen:
            continue
        seen.add(dt_key)
        region = dt_opt.region or dt_opt.name
        mentioned_km = extract_mentioned_distance_km(
            f"{dt_opt.distance_note or ''} {dt_opt.description}"
        )
        est = estimator.estimate_zone_transfer(
            origin_zone=destination,
            dest_zone=region,
            is_excursion=True,
            mentioned_distance_km=mentioned_km,
        )
        duration_label = (
            dt_opt.travel_time_note
            or f"~{max(1, est.duration_minutes // 60)}h+ each way ({est.disclaimer})"
        )
        links = [
            ExternalLinkSchema(
                label=link.label,
                url=link.url,
                provider=link.provider,
                link_type=link.link_type,
                is_external=True,
            )
            for link in BookingLinkBuilder.transfer_links(
                origin=destination,
                destination=region,
                transfer_type="day_trip_transport",
            )
        ][:6]
        enriched.append(
            TransferOption(
                id=_transfer_id(dt_key),
                transfer_category="day_trip_transport",
                name=f"Excursion transport: {destination} to {region}",
                route=f"{destination} -> {region} (round trip)",
                description=f"Road/intercity transfer for {dt_opt.name}. {est.disclaimer}",
                duration_note=duration_label,
                price_note=dt_opt.price_note or "Confirm local cab or bus rates locally.",
                price_amount=dt_opt.price_amount,
                price_currency=dt_opt.price_currency,
                price_scope=PriceScope.PER_GROUP,
                price_status=(
                    BookingPriceStatus.ESTIMATED
                    if dt_opt.price_amount is not None
                    else BookingPriceStatus.UNAVAILABLE
                ),
                is_approximate=True,
                booking_links=links,
                last_researched_at=now,
            )
        )

    if not enriched:
        # Provide safe map/comparison transfer defaults when no transfer text returned
        default_transfers: list[tuple[str, str, str]] = [
            (f"{destination} Airport Transfer", "airport_transfer", f"{destination} Airport"),
        ]
        if not destination_lacks_passenger_rail(destination):
            default_transfers.append(
                (
                    f"{destination} Railway Station & Local Taxi",
                    "railway_transfer",
                    f"{destination} Railway Station",
                )
            )
        for label, cat, origin in default_transfers:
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
                for link in BookingLinkBuilder.transfer_links(
                    origin=origin,
                    destination=_default_destination_zone(destination),
                    transfer_type=cat,
                )
            ][:6]
            enriched.append(
                TransferOption(
                    id=_transfer_id(label.lower()),
                    transfer_category=cat,
                    name=label,
                    route=f"{origin} -> {_default_destination_zone(destination)}",
                    description=(
                        "Estimated local taxi, shuttle, or transit option; live fares unavailable."
                    ),
                    price_note="Confirm metered taxi or app cab fares on arrival.",
                    price_status=BookingPriceStatus.UNAVAILABLE,
                    is_approximate=True,
                    booking_links=links,
                    last_researched_at=now,
                )
            )
        return enriched, CategoryResearchStatus(
            category="transfers",
            status=BookingCategoryState.PARTIAL,
            message=("Transfer providers could not be verified; route comparison links provided."),
            option_count=len(enriched),
            last_researched_at=now,
        )

    return enriched, CategoryResearchStatus(
        category="transfers",
        status=BookingCategoryState.COMPLETED,
        message=f"Prepared {len(enriched)} transfer and local transport option(s).",
        option_count=len(enriched),
        last_researched_at=now,
    )


__all__ = ["build_transfer_search_queries", "normalize_and_enrich_transfers"]
