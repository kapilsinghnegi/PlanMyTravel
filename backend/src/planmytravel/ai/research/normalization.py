"""Deterministic normalization, deduplication, and enrichment for research entities."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from planmytravel.ai.research.visual import image_metadata_from_enriched
from planmytravel.planning.booking import BookingLink, BookingLinkBuilder
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.zones import (
    classify_geographic_zone,
    extract_zone_label,
    normalize_place_identity,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    AccommodationArea,
    Attraction,
    DataConfidence,
    DayTripOption,
    ExternalLinkSchema,
    HotelOption,
    ImageMetadataSchema,
    LocalExperience,
    ResearchSource,
    RestaurantRecommendation,
    SourceCategory,
    TransportRouteOption,
    VerificationStatus,
)


def _stable_id(prefix: str, normalized_name: str) -> str:
    digest = hashlib.sha256(f"{prefix}:{normalized_name}".encode()).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "-", normalized_name).strip("-")[:24] or prefix
    return f"{prefix}-{slug}-{digest}"


def _parse_duration_minutes(duration_str: str | None) -> int | None:
    if not duration_str:
        return None
    low = duration_str.lower().strip()
    if "half day" in low or "half-day" in low:
        return 240
    if "full day" in low or "full-day" in low or "all day" in low:
        return 480
    hr_matches = re.findall(
        r"(\d+(?:\.\d+)?)\s*(?:[-\u2013]\s*(\d+(?:\.\d+)?))?\s*(?:hour|hr|h)", low
    )
    if hr_matches:
        start_h, end_h = hr_matches[0]
        val = (float(start_h) + float(end_h)) / 2.0 if end_h else float(start_h)
        return max(15, round(val * 60))
    min_matches = re.findall(r"(\d+)\s*(?:[-\u2013]\s*(\d+))?\s*(?:minutes?|mins?|m)\b", low)
    if min_matches:
        start_m, end_m = min_matches[0]
        val = (int(start_m) + int(end_m)) / 2.0 if end_m else float(start_m)
        return max(10, round(val))
    return None


def _parse_price_amount(price_note: str | None) -> float | None:
    if not price_note:
        return None
    low = price_note.lower()
    if "free" in low or "no entry fee" in low or "no major entry fee" in low:
        return 0.0
    m = re.search(r"(?:inr|rs\.?|₹|\$|€|£|usd|eur|gbp)?\s*(\d[\d,]*(?:\.\d+)?)", low)
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            return None
    return None


def _links_to_schema(links: list[BookingLink]) -> list[ExternalLinkSchema]:
    return [
        ExternalLinkSchema(
            label=link.label,
            url=link.url,
            provider=link.provider,
            link_type=link.link_type,
        )
        for link in links
    ][:6]


def _confidence_from_sources(
    source_ids: list[str],
    source_map: dict[str, ResearchSource],
    *,
    now: datetime,
) -> DataConfidence:
    matched = [source_map[sid] for sid in source_ids if sid in source_map]
    if not matched:
        return DataConfidence.UNKNOWN

    # Check staleness (> 90 days)
    oldest_days = max(
        (
            now
            - (
                src.retrieved_at.replace(tzinfo=UTC)
                if src.retrieved_at.tzinfo is None
                else src.retrieved_at
            )
        ).days
        for src in matched
    )
    if oldest_days > 90:
        return DataConfidence.OUTDATED_POSSIBLE

    if any(
        src.verification == VerificationStatus.VERIFIED
        or src.category in (SourceCategory.OFFICIAL, SourceCategory.TOURISM)
        for src in matched
    ):
        return DataConfidence.VERIFIED

    if any(src.verification == VerificationStatus.ESTIMATED for src in matched):
        return DataConfidence.ESTIMATED

    return DataConfidence.ESTIMATED


def _build_image_schema(
    *,
    name: str,
    destination: str,
    category: str | None,
    evidence: list[dict[str, Any]] | None,
    enricher: ImageEnricher,
    entity_type: str | None = None,
    entity_id: str | None = None,
) -> ImageMetadataSchema:
    img = enricher.enrich(
        name=name,
        destination=destination,
        category=category,
        evidence=evidence,
        entity_type=entity_type,
        entity_id=entity_id,
    )
    return image_metadata_from_enriched(img)


def normalize_attractions(
    attractions: list[Attraction],
    *,
    destination: str,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    default_currency: str | None,
    now: datetime,
    enricher: ImageEnricher,
) -> list[Attraction]:
    """Deduplicate by normalized place identity and enrich zone, links, and confidence."""
    deduped: list[Attraction] = []
    seen_identities: set[str] = set()

    for att in attractions:
        norm = normalize_place_identity(att.name)
        if not norm or norm in seen_identities:
            continue
        seen_identities.add(norm)

        dur_mins = att.estimated_duration_minutes or _parse_duration_minutes(att.estimated_duration)
        zone = classify_geographic_zone(
            name=att.name,
            description=att.description,
            location=att.location,
            explicit_zone=att.geographic_zone,
            destination=destination,
            latitude=att.latitude,
            longitude=att.longitude,
            estimated_duration_minutes=dur_mins,
            explicit_is_day_trip=att.is_day_trip,
        )
        price_amt = att.price_amount
        if price_amt is None:
            price_amt = _parse_price_amount(att.price_note)
        price_curr = att.price_currency or (default_currency if price_amt is not None else None)

        matched_urls = [source_map[sid].url for sid in att.source_ids if sid in source_map]
        official_url = matched_urls[0] if matched_urls else None
        links = _links_to_schema(
            BookingLinkBuilder.experience_links(
                name=att.name,
                destination=destination,
                official_url=official_url,
                category=att.category,
            )
        )
        attr_id = att.id or _stable_id("attr", norm)
        image = att.image or _build_image_schema(
            name=att.name,
            destination=destination,
            category=att.category,
            evidence=evidence,
            enricher=enricher,
            entity_type="attraction",
            entity_id=attr_id,
        )
        confidence = _confidence_from_sources(att.source_ids, source_map, now=now)

        deduped.append(
            att.model_copy(
                update={
                    "id": attr_id,
                    "geographic_zone": zone.zone_name,
                    "is_day_trip": zone.is_excursion,
                    "estimated_duration_minutes": dur_mins,
                    "price_amount": price_amt,
                    "price_currency": price_curr,
                    "source_urls": matched_urls[:4],
                    "booking_links": links,
                    "image": image,
                    "last_researched_at": att.last_researched_at or now,
                    "confidence_status": confidence,
                }
            )
        )
    return deduped


def normalize_experiences(
    experiences: list[LocalExperience],
    *,
    destination: str,
    existing_identities: set[str],
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    default_currency: str | None,
    now: datetime,
    enricher: ImageEnricher,
) -> list[LocalExperience]:
    deduped: list[LocalExperience] = []
    seen = set(existing_identities)

    for exp in experiences:
        norm = normalize_place_identity(exp.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        dur_mins = _parse_duration_minutes(exp.estimated_duration)
        zone = classify_geographic_zone(
            name=exp.name,
            description=exp.description,
            location=exp.location,
            explicit_zone=exp.geographic_zone,
            destination=destination,
            estimated_duration_minutes=dur_mins,
            explicit_is_day_trip=exp.is_day_trip,
        )
        price_amt = exp.price_amount
        if price_amt is None:
            price_amt = _parse_price_amount(exp.price_note)
        price_curr = exp.price_currency or (default_currency if price_amt is not None else None)
        matched_urls = [source_map[sid].url for sid in exp.source_ids if sid in source_map]
        links = _links_to_schema(
            BookingLinkBuilder.experience_links(
                name=exp.name,
                destination=destination,
                official_url=matched_urls[0] if matched_urls else None,
                category=exp.category,
            )
        )
        exp_id = exp.id or _stable_id("exp", norm)
        image = exp.image or _build_image_schema(
            name=exp.name,
            destination=destination,
            category=exp.category,
            evidence=evidence,
            enricher=enricher,
            entity_type="experience",
            entity_id=exp_id,
        )
        confidence = _confidence_from_sources(exp.source_ids, source_map, now=now)

        deduped.append(
            exp.model_copy(
                update={
                    "id": exp_id,
                    "geographic_zone": zone.zone_name,
                    "is_day_trip": zone.is_excursion,
                    "price_amount": price_amt,
                    "price_currency": price_curr,
                    "source_urls": matched_urls[:4],
                    "booking_links": links,
                    "image": image,
                    "last_researched_at": exp.last_researched_at or now,
                    "confidence_status": confidence,
                }
            )
        )
    return deduped


def normalize_restaurants(
    restaurants: list[RestaurantRecommendation],
    *,
    destination: str,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    now: datetime,
    enricher: ImageEnricher,
) -> list[RestaurantRecommendation]:
    out: list[RestaurantRecommendation] = []
    seen: set[str] = set()
    for rest in restaurants:
        norm = normalize_place_identity(rest.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        zone_name = extract_zone_label(
            location=rest.area,
            explicit_zone=rest.geographic_zone,
            destination=destination,
        )
        matched_urls = [source_map[sid].url for sid in rest.source_ids if sid in source_map]
        links = _links_to_schema(
            BookingLinkBuilder.experience_links(
                name=rest.name,
                destination=destination,
                official_url=matched_urls[0] if matched_urls else None,
                category="restaurant",
            )
        )
        rest_id = rest.id or _stable_id("rest", norm)
        image = rest.image or _build_image_schema(
            name=rest.name,
            destination=destination,
            category="restaurant",
            evidence=evidence,
            enricher=enricher,
            entity_type="restaurant",
            entity_id=rest_id,
        )
        out.append(
            rest.model_copy(
                update={
                    "id": rest_id,
                    "geographic_zone": zone_name,
                    "booking_links": links,
                    "image": image,
                    "confidence_status": _confidence_from_sources(
                        rest.source_ids, source_map, now=now
                    ),
                }
            )
        )
    return out


def normalize_day_trips(
    day_trips: list[DayTripOption],
    *,
    destination: str,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    now: datetime,
    enricher: ImageEnricher,
) -> list[DayTripOption]:
    out: list[DayTripOption] = []
    seen: set[str] = set()
    for trip in day_trips:
        norm = normalize_place_identity(trip.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        matched_urls = [source_map[sid].url for sid in trip.source_ids if sid in source_map]
        links = _links_to_schema(
            BookingLinkBuilder.experience_links(
                name=trip.name,
                destination=destination,
                official_url=matched_urls[0] if matched_urls else None,
                category="day trip",
            )
        )
        trip_id = trip.id or _stable_id("trip", norm)
        image = trip.image or _build_image_schema(
            name=trip.name,
            destination=destination,
            category="day trip",
            evidence=evidence,
            enricher=enricher,
            entity_type="day_trip",
            entity_id=trip_id,
        )
        out.append(
            trip.model_copy(
                update={
                    "id": trip_id,
                    "booking_links": links,
                    "image": image,
                    "confidence_status": _confidence_from_sources(
                        trip.source_ids, source_map, now=now
                    ),
                }
            )
        )
    return out


def normalize_hotels(
    hotels: list[HotelOption],
    *,
    areas: list[AccommodationArea],
    requirements: TripRequirements,
    destination: str,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    now: datetime,
    enricher: ImageEnricher,
) -> tuple[list[HotelOption], list[AccommodationArea]]:
    checkin = requirements.travel_dates.start_date if requirements.travel_dates else None
    checkout = requirements.travel_dates.end_date if requirements.travel_dates else None
    guests = requirements.travellers or 1
    rooms = max(1, (guests + 1) // 2)
    nights = max(1, (requirements.duration_days or 3) - 1)

    budget_amount = requirements.budget.amount if requirements.budget else None
    budget_currency = requirements.budget.currency if requirements.budget else None
    # Soft benchmark: ~55% of total trip budget allocated for lodging
    nightly_budget_cap = (
        (budget_amount * 0.55) / (nights * rooms) if budget_amount and budget_amount > 0 else None
    )

    out_hotels: list[HotelOption] = []
    seen: set[str] = set()
    for hotel in hotels:
        norm = normalize_place_identity(hotel.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        listing_url = hotel.listing_url
        if not listing_url and hotel.source_ids:
            for sid in hotel.source_ids:
                if sid in source_map and source_map[sid].category in (
                    SourceCategory.BOOKING,
                    SourceCategory.ACCOMMODATION,
                    SourceCategory.OFFICIAL,
                ):
                    listing_url = source_map[sid].url
                    break

        links = _links_to_schema(
            BookingLinkBuilder.hotel_search_links(
                destination=destination,
                hotel_name=hotel.name,
                area=hotel.area,
                checkin=checkin,
                checkout=checkout,
                guests=guests,
                rooms=rooms,
                listing_url=listing_url,
                provider_name=hotel.provider,
            )
        )
        image = hotel.image or _build_image_schema(
            name=hotel.name,
            destination=destination,
            category=hotel.accommodation_type,
            evidence=evidence,
            enricher=enricher,
        )
        matches_budget: bool | None = None
        if (
            hotel.price_per_night is not None
            and nightly_budget_cap is not None
            and hotel.currency
            and budget_currency
            and hotel.currency.upper() == budget_currency.upper()
        ):
            matches_budget = hotel.price_per_night <= nightly_budget_cap

        out_hotels.append(
            hotel.model_copy(
                update={
                    "id": hotel.id or _stable_id("hotel", norm),
                    "booking_links": links,
                    "image": image,
                    "last_checked_at": hotel.last_checked_at or now,
                    "matches_budget": matches_budget,
                    "confidence_status": _confidence_from_sources(
                        hotel.source_ids, source_map, now=now
                    ),
                }
            )
        )

    # Prioritize budget-matching hotels first
    out_hotels.sort(
        key=lambda h: (
            0 if h.matches_budget is True else (1 if h.matches_budget is None else 2),
            h.price_per_night if h.price_per_night is not None else float("inf"),
        )
    )

    out_areas: list[AccommodationArea] = []
    for area in areas:
        area_links = _links_to_schema(
            BookingLinkBuilder.hotel_search_links(
                destination=destination,
                area=area.name,
                checkin=checkin,
                checkout=checkout,
                guests=guests,
                rooms=rooms,
            )
        )
        out_areas.append(area.model_copy(update={"booking_links": area_links}))

    return out_hotels, out_areas


def normalize_routes(
    routes: list[TransportRouteOption],
    *,
    requirements: TripRequirements,
    destination: str,
    source_map: dict[str, ResearchSource],
    now: datetime,
) -> list[TransportRouteOption]:
    travel_date = requirements.travel_dates.start_date if requirements.travel_dates else None
    default_origin = requirements.departure_location
    out: list[TransportRouteOption] = []

    for idx, route in enumerate(routes):
        origin = route.departure_location or default_origin
        arrival = route.arrival_location or destination
        links = _links_to_schema(
            BookingLinkBuilder.transport_route_links(
                origin=origin,
                destination=arrival,
                mode=route.mode,
                travel_date=travel_date,
                listing_url=route.listing_url,
                provider_name=route.operator,
            )
        )
        out.append(
            route.model_copy(
                update={
                    "id": route.id
                    or _stable_id("route", f"{route.mode}-{origin or ''}-{arrival}-{idx}"),
                    "departure_location": origin,
                    "arrival_location": arrival,
                    "booking_links": links,
                    "confidence_status": _confidence_from_sources(
                        route.source_ids, source_map, now=now
                    ),
                }
            )
        )

    # Always provide an outbound flight/train search option when departure is known
    if not out and default_origin:
        out.append(
            TransportRouteOption(
                id=_stable_id("route", f"{default_origin}-{destination}"),
                mode="Flights & Trains",
                departure_location=default_origin,
                arrival_location=destination,
                price_note="Compare live fares and schedules on booking providers.",
                booking_links=_links_to_schema(
                    BookingLinkBuilder.transport_route_links(
                        origin=default_origin,
                        destination=destination,
                        mode="flight train",
                        travel_date=travel_date,
                    )
                ),
                confidence_status=DataConfidence.UNKNOWN,
            )
        )
    return out


__all__ = [
    "normalize_attractions",
    "normalize_day_trips",
    "normalize_experiences",
    "normalize_hotels",
    "normalize_restaurants",
    "normalize_routes",
]
