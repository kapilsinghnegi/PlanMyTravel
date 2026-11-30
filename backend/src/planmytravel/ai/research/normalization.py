"""Deterministic normalization, deduplication, and enrichment for research entities."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from planmytravel.ai.research.visual import image_metadata_from_enriched
from planmytravel.planning.booking import (
    BookingLink,
    BookingLinkBuilder,
    classify_external_link_url,
    sanitize_external_url,
)
from planmytravel.planning.evidence import (
    build_entity_evidence_refs,
    coerce_evidence_source,
    index_evidence_snippets,
)
from planmytravel.planning.geo.hierarchy import normalize_entity_location, sanitize_coordinates
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.money import (
    FXRateTable,
    parse_monetary_text,
    resolve_explicit_or_parsed_money,
)
from planmytravel.planning.restaurants import (
    extract_explicit_dietary_tags,
    score_and_rank_restaurants,
)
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


def _resolve_entity_geo(
    *,
    name: str,
    location_text: str | None,
    geographic_zone: str | None,
    address: str | None,
    destination: str,
    latitude: float | None,
    longitude: float | None,
    coordinate_source: str | None,
    coordinate_confidence: str | None,
) -> dict[str, Any]:
    clean_lat, clean_lon, _, _ = sanitize_coordinates(
        latitude, longitude, reject_null_island=True
    )
    has_coords = clean_lat is not None and clean_lon is not None
    coord_src = (
        coordinate_source
        if has_coords and coordinate_source and coordinate_source != "unknown"
        else ("research_evidence" if has_coords else "unknown")
    )
    coord_conf = (
        coordinate_confidence
        if has_coords and coordinate_confidence and coordinate_confidence != "unknown"
        else ("medium" if has_coords else "unknown")
    )
    norm_loc = normalize_entity_location(
        name=name,
        location_text=location_text,
        geographic_zone=geographic_zone,
        address=address,
        parent_destination=destination,
        latitude=clean_lat,
        longitude=clean_lon,
        coordinate_source=coord_src,  # type: ignore[arg-type]
        coordinate_confidence=coord_conf,  # type: ignore[arg-type]
    )
    return {
        "latitude": clean_lat,
        "longitude": clean_lon,
        "coordinate_source": coord_src,
        "coordinate_confidence": coord_conf,
        "normalized_location": norm_loc,
    }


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


def _parse_price_amount(
    price_note: str | None,
    *,
    context_text: str = "",
    context_currency: str | None = None,
) -> float | None:
    parsed = parse_monetary_text(
        price_note,
        context_text=context_text,
        context_currency=context_currency,
    )
    return parsed.amount_float


def _attach_norm_evidence(
    *,
    entity_name: str,
    source_ids: list[str],
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    has_price: bool = False,
    price_text: str | None = None,
    price_is_estimated: bool = True,
    price_is_unavailable: bool = False,
    opening_hours: str | None = None,
    has_location: bool = False,
    location_text: str | None = None,
    coordinate_source: str | None = None,
    listing_url: str | None = None,
    primary_claim_type: Any = None,
) -> list[Any]:
    from planmytravel.schemas.evidence import EvidenceClaimType

    ev_sources = {
        sid: canon
        for sid, src in source_map.items()
        if (canon := coerce_evidence_source(src)) is not None
    }
    url_map = {src.url: sid for sid, src in ev_sources.items()}
    ev_by_sid = index_evidence_snippets(evidence)
    return build_entity_evidence_refs(
        entity_name=entity_name,
        source_ids=source_ids,
        source_map=ev_sources,
        evidence_by_sid=ev_by_sid,
        has_price=has_price,
        price_text=price_text,
        price_is_estimated=price_is_estimated,
        price_is_unavailable=price_is_unavailable,
        opening_hours=opening_hours,
        has_location=has_location,
        location_text=location_text,
        coordinate_source=coordinate_source,
        listing_url=listing_url,
        url_map=url_map,
        primary_claim_type=primary_claim_type or EvidenceClaimType.FACT,
    )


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


def _resolve_entity_pricing(
    *,
    explicit_amount: float | None,
    explicit_currency: str | None,
    price_note: str | None,
    default_scope: str,
    destination: str,
    target_currency: str | None,
    fx_rates: FXRateTable | None,
    confidence: DataConfidence,
) -> dict[str, Any]:
    parsed = resolve_explicit_or_parsed_money(
        explicit_amount=explicit_amount,
        explicit_currency=explicit_currency,
        note=price_note,
        context_text=destination,
        context_currency=None,
        default_scope=default_scope,
    )
    if parsed.amount is None:
        return {
            "price_amount": None,
            "price_min": None,
            "price_max": None,
            "price_currency": None,
            "canonical_money": None,
        }
    amt_float = float(parsed.amount)
    curr = parsed.currency
    if amt_float == 0.0:
        curr = curr or target_currency
    ev_status = (
        "verified"
        if confidence == DataConfidence.VERIFIED
        else ("estimated" if curr else "unverified")
    )
    canon = (
        fx_rates.convert(
            parsed.amount,
            curr,
            target_currency,
            scope=parsed.scope or default_scope,
            evidence_status=ev_status,
        )
        if fx_rates is not None and curr
        else None
    )
    return {
        "price_amount": amt_float,
        "price_min": float(parsed.amount_min) if parsed.amount_min is not None else amt_float,
        "price_max": float(parsed.amount_max) if parsed.amount_max is not None else amt_float,
        "price_currency": curr,
        "canonical_money": canon,
    }


def normalize_attractions(
    attractions: list[Attraction],
    *,
    destination: str,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    default_currency: str | None,
    now: datetime,
    enricher: ImageEnricher,
    fx_rates: FXRateTable | None = None,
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
        geo = _resolve_entity_geo(
            name=att.name,
            location_text=att.location,
            geographic_zone=att.geographic_zone,
            address=att.address,
            destination=destination,
            latitude=att.latitude,
            longitude=att.longitude,
            coordinate_source=att.coordinate_source,
            coordinate_confidence=att.coordinate_confidence,
        )
        zone = classify_geographic_zone(
            name=att.name,
            description=att.description,
            location=att.location,
            explicit_zone=att.geographic_zone,
            destination=destination,
            latitude=geo["latitude"],
            longitude=geo["longitude"],
            estimated_duration_minutes=dur_mins,
            explicit_is_day_trip=att.is_day_trip,
        )
        confidence = _confidence_from_sources(att.source_ids, source_map, now=now)
        pricing = _resolve_entity_pricing(
            explicit_amount=att.price_amount,
            explicit_currency=att.price_currency,
            price_note=att.price_note,
            default_scope=att.price_scope.value if att.price_scope else "per_person",
            destination=destination,
            target_currency=default_currency,
            fx_rates=fx_rates,
            confidence=confidence,
        )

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
        info_links = _links_to_schema(
            BookingLinkBuilder.informational_links_for_urls(matched_urls)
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

        deduped.append(
            att.model_copy(
                update={
                    "id": attr_id,
                    "geographic_zone": zone.zone_name,
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "coordinate_source": geo["coordinate_source"],
                    "coordinate_confidence": geo["coordinate_confidence"],
                    "normalized_location": geo["normalized_location"],
                    "is_day_trip": zone.is_excursion,
                    "estimated_duration_minutes": dur_mins,
                    "price_amount": pricing["price_amount"],
                    "price_min": (
                        att.price_min if att.price_min is not None else pricing["price_min"]
                    ),
                    "price_max": (
                        att.price_max if att.price_max is not None else pricing["price_max"]
                    ),
                    "price_currency": pricing["price_currency"],
                    "canonical_money": pricing["canonical_money"],
                    "source_urls": matched_urls[:4],
                    "booking_links": links,
                    "informational_links": info_links,
                    "image": image,
                    "last_researched_at": att.last_researched_at or now,
                    "confidence_status": confidence,
                    "evidence_refs": _attach_norm_evidence(
                        entity_name=att.name,
                        source_ids=att.source_ids,
                        source_map=source_map,
                        evidence=evidence,
                        has_price=bool(pricing["price_amount"] is not None or att.price_note),
                        price_text=att.price_note,
                        price_is_estimated=confidence != DataConfidence.VERIFIED,
                        opening_hours=att.opening_hours,
                        has_location=bool(
                            att.address or att.location or geo["latitude"] is not None
                        ),
                        location_text=att.address or att.location,
                        coordinate_source=geo["coordinate_source"],
                    ),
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
    fx_rates: FXRateTable | None = None,
) -> list[LocalExperience]:
    deduped: list[LocalExperience] = []
    seen = set(existing_identities)

    for exp in experiences:
        norm = normalize_place_identity(exp.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        dur_mins = _parse_duration_minutes(exp.estimated_duration)
        geo = _resolve_entity_geo(
            name=exp.name,
            location_text=exp.location,
            geographic_zone=exp.geographic_zone,
            address=exp.address,
            destination=destination,
            latitude=exp.latitude,
            longitude=exp.longitude,
            coordinate_source=exp.coordinate_source,
            coordinate_confidence=exp.coordinate_confidence,
        )
        zone = classify_geographic_zone(
            name=exp.name,
            description=exp.description,
            location=exp.location,
            explicit_zone=exp.geographic_zone,
            destination=destination,
            latitude=geo["latitude"],
            longitude=geo["longitude"],
            estimated_duration_minutes=dur_mins,
            explicit_is_day_trip=exp.is_day_trip,
        )
        confidence = _confidence_from_sources(exp.source_ids, source_map, now=now)
        pricing = _resolve_entity_pricing(
            explicit_amount=exp.price_amount,
            explicit_currency=exp.price_currency,
            price_note=exp.price_note,
            default_scope=exp.price_scope.value if exp.price_scope else "per_person",
            destination=destination,
            target_currency=default_currency,
            fx_rates=fx_rates,
            confidence=confidence,
        )
        matched_urls = [source_map[sid].url for sid in exp.source_ids if sid in source_map]
        links = _links_to_schema(
            BookingLinkBuilder.experience_links(
                name=exp.name,
                destination=destination,
                official_url=matched_urls[0] if matched_urls else None,
                category=exp.category,
            )
        )
        info_links = _links_to_schema(
            BookingLinkBuilder.informational_links_for_urls(matched_urls)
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

        deduped.append(
            exp.model_copy(
                update={
                    "id": exp_id,
                    "geographic_zone": zone.zone_name,
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "coordinate_source": geo["coordinate_source"],
                    "coordinate_confidence": geo["coordinate_confidence"],
                    "normalized_location": geo["normalized_location"],
                    "is_day_trip": zone.is_excursion,
                    "price_amount": pricing["price_amount"],
                    "price_min": (
                        exp.price_min if exp.price_min is not None else pricing["price_min"]
                    ),
                    "price_max": (
                        exp.price_max if exp.price_max is not None else pricing["price_max"]
                    ),
                    "price_currency": pricing["price_currency"],
                    "canonical_money": pricing["canonical_money"],
                    "source_urls": matched_urls[:4],
                    "booking_links": links,
                    "informational_links": info_links,
                    "image": image,
                    "last_researched_at": exp.last_researched_at or now,
                    "confidence_status": confidence,
                    "evidence_refs": _attach_norm_evidence(
                        entity_name=exp.name,
                        source_ids=exp.source_ids,
                        source_map=source_map,
                        evidence=evidence,
                        has_price=bool(pricing["price_amount"] is not None or exp.price_note),
                        price_text=exp.price_note,
                        price_is_estimated=confidence != DataConfidence.VERIFIED,
                        has_location=bool(
                            exp.address or exp.location or geo["latitude"] is not None
                        ),
                        location_text=exp.address or exp.location,
                        coordinate_source=geo["coordinate_source"],
                    ),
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
    default_currency: str | None = None,
    now: datetime,
    enricher: ImageEnricher,
    fx_rates: FXRateTable | None = None,
    requirements: TripRequirements | None = None,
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
        geo = _resolve_entity_geo(
            name=rest.name,
            location_text=rest.area,
            geographic_zone=zone_name,
            address=rest.address,
            destination=destination,
            latitude=rest.latitude,
            longitude=rest.longitude,
            coordinate_source=rest.coordinate_source,
            coordinate_confidence=rest.coordinate_confidence,
        )
        confidence = _confidence_from_sources(rest.source_ids, source_map, now=now)
        pricing = _resolve_entity_pricing(
            explicit_amount=rest.price_amount,
            explicit_currency=rest.price_currency,
            price_note=rest.price_note,
            default_scope=rest.price_scope.value if rest.price_scope else "per_person",
            destination=destination,
            target_currency=default_currency,
            fx_rates=fx_rates,
            confidence=confidence,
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
        info_links = _links_to_schema(
            BookingLinkBuilder.informational_links_for_urls(matched_urls)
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
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "coordinate_source": geo["coordinate_source"],
                    "coordinate_confidence": geo["coordinate_confidence"],
                    "normalized_location": geo["normalized_location"],
                    "price_amount": pricing["price_amount"],
                    "price_min": (
                        rest.price_min if rest.price_min is not None else pricing["price_min"]
                    ),
                    "price_max": (
                        rest.price_max if rest.price_max is not None else pricing["price_max"]
                    ),
                    "price_currency": pricing["price_currency"],
                    "canonical_money": pricing["canonical_money"],
                    "dietary_tags": rest.dietary_tags
                    or extract_explicit_dietary_tags(rest.description, rest.cuisine),
                    "source_urls": matched_urls[:4],
                    "booking_links": links,
                    "informational_links": info_links,
                    "image": image,
                    "confidence_status": confidence,
                    "evidence_refs": _attach_norm_evidence(
                        entity_name=rest.name,
                        source_ids=rest.source_ids,
                        source_map=source_map,
                        evidence=evidence,
                        has_price=bool(pricing["price_amount"] is not None or rest.price_note),
                        price_text=rest.price_note,
                        price_is_estimated=confidence != DataConfidence.VERIFIED,
                        opening_hours=rest.opening_hours,
                        has_location=bool(rest.address or rest.area or geo["latitude"] is not None),
                        location_text=rest.address or rest.area,
                        coordinate_source=geo["coordinate_source"],
                    ),
                }
            )
        )
    return score_and_rank_restaurants(
        out,
        destination=destination,
        requirements=requirements,
        fx_rates=fx_rates,
    )


def normalize_day_trips(
    day_trips: list[DayTripOption],
    *,
    destination: str,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    default_currency: str | None = None,
    now: datetime,
    enricher: ImageEnricher,
    fx_rates: FXRateTable | None = None,
) -> list[DayTripOption]:
    out: list[DayTripOption] = []
    seen: set[str] = set()
    for trip in day_trips:
        norm = normalize_place_identity(trip.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        confidence = _confidence_from_sources(trip.source_ids, source_map, now=now)
        pricing = _resolve_entity_pricing(
            explicit_amount=trip.price_amount,
            explicit_currency=trip.price_currency,
            price_note=trip.price_note,
            default_scope=trip.price_scope.value if trip.price_scope else "per_group",
            destination=destination,
            target_currency=default_currency,
            fx_rates=fx_rates,
            confidence=confidence,
        )
        matched_urls = [source_map[sid].url for sid in trip.source_ids if sid in source_map]
        links = _links_to_schema(
            BookingLinkBuilder.experience_links(
                name=trip.name,
                destination=destination,
                official_url=matched_urls[0] if matched_urls else None,
                category="day trip",
            )
        )
        info_links = _links_to_schema(
            BookingLinkBuilder.informational_links_for_urls(matched_urls)
        )
        trip_id = trip.id or _stable_id("trip", norm)
        geo = _resolve_entity_geo(
            name=trip.name,
            location_text=trip.region,
            geographic_zone=trip.region,
            address=trip.address,
            destination=destination,
            latitude=trip.latitude,
            longitude=trip.longitude,
            coordinate_source=trip.coordinate_source,
            coordinate_confidence=trip.coordinate_confidence,
        )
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
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "coordinate_source": geo["coordinate_source"],
                    "coordinate_confidence": geo["coordinate_confidence"],
                    "normalized_location": geo["normalized_location"],
                    "price_amount": pricing["price_amount"],
                    "price_min": (
                        trip.price_min if trip.price_min is not None else pricing["price_min"]
                    ),
                    "price_max": (
                        trip.price_max if trip.price_max is not None else pricing["price_max"]
                    ),
                    "price_currency": pricing["price_currency"],
                    "canonical_money": pricing["canonical_money"],
                    "booking_links": links,
                    "informational_links": info_links,
                    "image": image,
                    "confidence_status": confidence,
                    "evidence_refs": _attach_norm_evidence(
                        entity_name=trip.name,
                        source_ids=trip.source_ids,
                        source_map=source_map,
                        evidence=evidence,
                        has_price=bool(pricing["price_amount"] is not None or trip.price_note),
                        price_text=trip.price_note,
                        price_is_estimated=confidence != DataConfidence.VERIFIED,
                        has_location=bool(
                            trip.address or trip.region or geo["latitude"] is not None
                        ),
                        location_text=trip.address or trip.region,
                        coordinate_source=geo["coordinate_source"],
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

        matched_urls = [source_map[sid].url for sid in hotel.source_ids if sid in source_map]
        raw_listing = sanitize_external_url(hotel.listing_url)
        listing_url = (
            raw_listing
            if raw_listing
            and classify_external_link_url(raw_listing) in ("direct_booking", "official_provider")
            else None
        )
        if not listing_url and hotel.source_ids:
            for sid in hotel.source_ids:
                if sid in source_map and source_map[sid].category in (
                    SourceCategory.BOOKING,
                    SourceCategory.ACCOMMODATION,
                    SourceCategory.OFFICIAL,
                ):
                    cand_url = sanitize_external_url(source_map[sid].url)
                    if cand_url and classify_external_link_url(cand_url) in (
                        "direct_booking",
                        "official_provider",
                    ):
                        listing_url = cand_url
                        break
        info_links = _links_to_schema(
            BookingLinkBuilder.informational_links_for_urls(
                [*matched_urls, *([raw_listing] if raw_listing else [])]
            )
        )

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

        geo = _resolve_entity_geo(
            name=hotel.name,
            location_text=hotel.area,
            geographic_zone=hotel.area,
            address=hotel.address,
            destination=destination,
            latitude=hotel.latitude,
            longitude=hotel.longitude,
            coordinate_source=hotel.coordinate_source,
            coordinate_confidence=hotel.coordinate_confidence,
        )
        out_hotels.append(
            hotel.model_copy(
                update={
                    "id": hotel.id or _stable_id("hotel", norm),
                    "latitude": geo["latitude"],
                    "longitude": geo["longitude"],
                    "coordinate_source": geo["coordinate_source"],
                    "coordinate_confidence": geo["coordinate_confidence"],
                    "normalized_location": geo["normalized_location"],
                    "booking_links": links,
                    "informational_links": info_links,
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
        matched_urls = [source_map[sid].url for sid in route.source_ids if sid in source_map]
        raw_listing = sanitize_external_url(route.listing_url)
        clean_listing = (
            raw_listing
            if raw_listing
            and classify_external_link_url(raw_listing) in ("direct_booking", "official_provider")
            else None
        )
        links = _links_to_schema(
            BookingLinkBuilder.transport_route_links(
                origin=origin,
                destination=arrival,
                mode=route.mode,
                travel_date=travel_date,
                listing_url=clean_listing,
                provider_name=route.operator,
            )
        )
        info_links = _links_to_schema(
            BookingLinkBuilder.informational_links_for_urls(
                [*matched_urls, *([raw_listing] if raw_listing else [])]
            )
        )
        out.append(
            route.model_copy(
                update={
                    "id": route.id
                    or _stable_id("route", f"{route.mode}-{origin or ''}-{arrival}-{idx}"),
                    "departure_location": origin,
                    "arrival_location": arrival,
                    "listing_url": clean_listing,
                    "booking_links": links,
                    "informational_links": info_links,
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
