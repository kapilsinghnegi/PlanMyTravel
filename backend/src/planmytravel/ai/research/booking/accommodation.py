"""Accommodation booking research, criteria extraction, ranking, and area guidance."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from planmytravel.ai.research.booking.accommodation_pricing import (
    classify_and_summarize_tiers,
    normalize_hotel_pricing,
)
from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.sources import normalize_url
from planmytravel.ai.research.visual import image_metadata_from_enriched
from planmytravel.core.config import Settings
from planmytravel.planning.booking import (
    BookingLinkBuilder,
    classify_external_link_url,
    sanitize_external_url,
)
from planmytravel.planning.budget import resolve_stay_parameters
from planmytravel.planning.geo.hierarchy import ordered_destination_names
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.money import FXRateTable
from planmytravel.planning.zones import _default_destination_zone, normalize_place_identity
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    AccommodationArea,
    BookingCategoryState,
    CategoryResearchStatus,
    DataConfidence,
    ExternalLinkSchema,
    HotelOption,
    ResearchSource,
    SourceCategory,
)

_KNOWN_AMENITIES = (
    "wifi",
    "free wifi",
    "breakfast",
    "pool",
    "parking",
    "spa",
    "gym",
    "airport shuttle",
    "air conditioning",
    "restaurant",
    "mountain view",
    "balcony",
)


@dataclass(frozen=True, slots=True)
class AccommodationSearchCriteria:
    destination: str
    preferred_area: str | None
    checkin_date: date | None
    checkout_date: date | None
    nights: int
    guests: int
    rooms: int
    max_nightly_budget: float | None
    currency: str | None
    accommodation_type: str | None


def derive_accommodation_criteria(requirements: TripRequirements) -> AccommodationSearchCriteria:
    """Extract hotel search parameters from confirmed requirements without fabricating dates."""
    destination = (requirements.destination or "Destination").strip()
    checkin = requirements.travel_dates.start_date if requirements.travel_dates else None
    checkout = requirements.travel_dates.end_date if requirements.travel_dates else None
    stay = resolve_stay_parameters(
        days=requirements.duration_days,
        start_date=checkin,
        end_date=checkout,
        explicit_nights=requirements.duration_nights,
        travellers=requirements.travellers,
        explicit_rooms=requirements.rooms,
    )
    guests = stay.travellers
    rooms = stay.rooms
    nights = stay.nights

    budget_amount = requirements.budget.amount if requirements.budget else None
    currency = requirements.budget.currency if requirements.budget else None
    if budget_amount and requirements.budget and requirements.budget.basis:
        if requirements.budget.basis.value == "per_person":
            budget_amount = budget_amount * guests
    # Soft benchmark: ~55% of total trip budget allocated to accommodation
    max_nightly = (
        round((budget_amount * 0.55) / (nights * rooms), 2)
        if budget_amount and budget_amount > 0
        else None
    )

    pref = requirements.accommodation_preference
    acc_type: str | None = None
    preferred_area: str | None = None
    if pref:
        low = pref.lower()
        for kind in ("resort", "hostel", "guesthouse", "homestay", "villa", "boutique", "hotel"):
            if kind in low:
                acc_type = kind.title()
                break
        preferred_area = pref.strip()

    return AccommodationSearchCriteria(
        destination=destination,
        preferred_area=preferred_area,
        checkin_date=checkin,
        checkout_date=checkout,
        nights=nights,
        guests=guests,
        rooms=rooms,
        max_nightly_budget=max_nightly,
        currency=currency,
        accommodation_type=acc_type,
    )


def build_accommodation_search_queries(
    brief: ResearchBrief,
    requirements: TripRequirements,
    settings: Settings,
) -> list[tuple[str, str]]:
    """Build targeted hotel listing queries spanning budget, midrange, and premium tiers."""
    criteria = derive_accommodation_criteria(requirements)
    _ = settings.tavily_search_depth or "basic"
    year = date.today().year
    pref_str = criteria.preferred_area or criteria.accommodation_type or ""
    date_str = (
        criteria.checkin_date.isoformat() if criteria.checkin_date else (brief.travel_dates or "")
    )
    occupancy = f"for {criteria.guests} guests {criteria.rooms} room"

    dest_targets = ordered_destination_names(
        criteria.destination,
        requirements.confirmed_destinations or brief.confirmed_destinations,
    )
    if len(dest_targets) >= 2:
        return [
            (
                "accommodation",
                " ".join(
                    p
                    for p in (
                        "budget midrange luxury hotels guesthouses in",
                        city,
                        pref_str,
                        occupancy,
                        date_str,
                        "price per night",
                        str(year),
                    )
                    if p
                ),
            )
            for city in dest_targets[:4]
        ]

    queries: list[tuple[str, str]] = [
        (
            "accommodation",
            " ".join(
                p
                for p in (
                    "budget midrange luxury hotels hostels guesthouses in",
                    criteria.destination,
                    pref_str,
                    occupancy,
                    date_str,
                    "price per night",
                )
                if p
            ),
        ),
        (
            "accommodation",
            " ".join(
                p
                for p in (
                    criteria.destination,
                    "best areas to stay budget and premium hotels nightly room rates reviews",
                    str(year),
                )
                if p
            ),
        ),
    ]
    return queries


def _stable_hotel_id(norm_name: str) -> str:
    import hashlib

    digest = hashlib.sha256(f"hotel:{norm_name}".encode()).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "-", norm_name).strip("-")[:24] or "hotel"
    return f"hotel-{slug}-{digest}"


def _extract_grounded_amenities(
    hotel: HotelOption, evidence: list[dict[str, Any]] | None
) -> list[str]:
    if hotel.amenities:
        return list(dict.fromkeys(a.strip() for a in hotel.amenities if a.strip()))[:8]
    corpus = f"{hotel.description or ''} {hotel.price_note or ''}".lower()
    if evidence:
        name_low = hotel.name.lower()
        for item in evidence:
            content = str(item.get("content") or "")
            if name_low in content.lower():
                corpus += " " + content.lower()
    found: list[str] = []
    for amenity in _KNOWN_AMENITIES:
        if amenity in corpus:
            label = amenity.title()
            if label not in found:
                found.append(label)
    return found[:6]


def _to_external_links(links: list[Any]) -> list[ExternalLinkSchema]:
    return [
        ExternalLinkSchema(
            label=link.label,
            url=link.url,
            provider=link.provider,
            link_type=link.link_type,
            is_external=True,
            is_search_link=getattr(link, "is_search_link", link.link_type == "search"),
            availability_note=getattr(link, "availability_note", None),
        )
        for link in links
    ][:6]


def _score_hotel(
    hotel: HotelOption,
    *,
    criteria: AccommodationSearchCriteria,
    confidence: DataConfidence,
) -> float:
    score = 0.0
    # 1. Budget suitability (0-35)
    if hotel.matches_budget is True:
        score += 35.0
        if criteria.max_nightly_budget and hotel.price_per_night is not None:
            headroom = max(
                0.0, 1.0 - (hotel.price_per_night / max(1.0, criteria.max_nightly_budget))
            )
            score += min(5.0, headroom * 10.0)
    elif hotel.matches_budget is None:
        score += 14.0
    else:
        score += 2.0

    # 2. Location suitability (0-20)
    area_text = f"{hotel.area or ''} {hotel.address or ''} {hotel.description or ''}".lower()
    if criteria.preferred_area and criteria.preferred_area.lower() in area_text:
        score += 20.0
    elif any(
        k in area_text for k in ("central", "city center", "city centre", "downtown", "rajpur")
    ):
        score += 14.0
    elif hotel.area or hotel.address:
        score += 8.0

    # 3. Rating and review evidence (0-25, ONLY when sourced)
    if hotel.rating is not None:
        score += min(20.0, (hotel.rating / 5.0) * 20.0)
    if hotel.review_count is not None and hotel.review_count > 0:
        score += min(5.0, math.log10(hotel.review_count + 1) * 1.5)

    # 4. Preference & amenity match (0-10)
    if (
        criteria.accommodation_type
        and criteria.accommodation_type.lower() in hotel.accommodation_type.lower()
    ):
        score += 6.0
    score += min(4.0, len(hotel.amenities) * 1.0)

    # 5. Source reliability & freshness (0-10)
    if confidence == DataConfidence.VERIFIED:
        score += 10.0
    elif confidence == DataConfidence.ESTIMATED:
        score += 5.0
    elif confidence == DataConfidence.OUTDATED_POSSIBLE:
        score += 2.0

    return round(min(100.0, score), 1)


def rank_and_enrich_hotels(
    hotels: list[HotelOption],
    *,
    areas: list[AccommodationArea],
    requirements: TripRequirements,
    source_map: dict[str, ResearchSource],
    evidence: list[dict[str, Any]] | None,
    now: datetime,
    enricher: ImageEnricher,
    other_expenses_total: float = 0.0,
    core_other_complete: bool = False,
    fx_rates: FXRateTable | None = None,
) -> tuple[list[HotelOption], list[AccommodationArea], CategoryResearchStatus]:
    """Deduplicate, normalize units/freshness, score, rank, label, and link hotels and areas."""
    criteria = derive_accommodation_criteria(requirements)
    stay = resolve_stay_parameters(
        days=requirements.duration_days,
        start_date=criteria.checkin_date,
        end_date=criteria.checkout_date,
        explicit_nights=requirements.duration_nights,
        travellers=requirements.travellers,
        explicit_rooms=requirements.rooms,
    )
    enriched: list[HotelOption] = []
    seen: set[str] = set()

    for hotel in hotels:
        norm = normalize_place_identity(hotel.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)

        matched_sources = [source_map[sid] for sid in hotel.source_ids if sid in source_map]
        raw_listing = sanitize_external_url(hotel.listing_url)
        listing_url = (
            raw_listing
            if raw_listing
            and classify_external_link_url(raw_listing) in ("direct_booking", "official_provider")
            else None
        )
        rating_source = hotel.rating_source
        if not listing_url:
            for src in matched_sources:
                if src.category in (
                    SourceCategory.BOOKING,
                    SourceCategory.ACCOMMODATION,
                    SourceCategory.OFFICIAL,
                ):
                    cand_url = sanitize_external_url(src.url)
                    if cand_url and classify_external_link_url(cand_url) in (
                        "direct_booking",
                        "official_provider",
                    ):
                        listing_url = cand_url
                        rating_source = rating_source or src.domain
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
                [*(s.url for s in matched_sources), *([raw_listing] if raw_listing else [])]
            )
        ]
        if not rating_source and hotel.rating is not None and matched_sources:
            rating_source = matched_sources[0].domain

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
            for link in BookingLinkBuilder.hotel_search_links(
                destination=criteria.destination,
                hotel_name=hotel.name,
                area=hotel.area,
                checkin=criteria.checkin_date,
                checkout=criteria.checkout_date,
                guests=criteria.guests,
                rooms=criteria.rooms,
                listing_url=listing_url,
                provider_name=hotel.provider,
            )
        ][:6]

        img_meta = hotel.image
        if img_meta is None:
            img = enricher.enrich(
                name=hotel.name,
                destination=criteria.destination,
                category=hotel.accommodation_type,
                evidence=evidence,
                entity_type="hotel",
                entity_id=hotel.id or f"hotel-{norm[:24]}",
            )
            img_meta = image_metadata_from_enriched(img)

        amenities = _extract_grounded_amenities(hotel, evidence)
        checkin_str = hotel.checkin_date or (
            criteria.checkin_date.isoformat() if criteria.checkin_date else None
        )
        checkout_str = hotel.checkout_date or (
            criteria.checkout_date.isoformat() if criteria.checkout_date else None
        )
        pre_norm = hotel.model_copy(
            update={
                "id": hotel.id or _stable_hotel_id(norm),
                "amenities": amenities,
                "checkin_date": checkin_str,
                "checkout_date": checkout_str,
                "guests": hotel.guests or criteria.guests,
                "rooms": hotel.rooms or criteria.rooms,
                "rating_source": rating_source,
                "listing_url": listing_url,
                "booking_links": links,
                "informational_links": info_links,
                "image": img_meta,
                "last_checked_at": hotel.last_checked_at or now,
                "source_urls": [
                    u for u in (normalize_url(src.url) for src in matched_sources) if u
                ][:4],
            }
        )
        normalized_hotel = normalize_hotel_pricing(
            pre_norm,
            stay=stay,
            trip_currency=criteria.currency,
            matched_sources=matched_sources,
            listing_url=listing_url,
            now=now,
        )
        matches_budget: bool | None = normalized_hotel.matches_budget
        if (
            matches_budget is None
            and normalized_hotel.price_per_night is not None
            and criteria.max_nightly_budget is not None
            and normalized_hotel.currency
            and criteria.currency
            and normalized_hotel.currency.upper() == criteria.currency.upper()
        ):
            matches_budget = normalized_hotel.price_per_night <= criteria.max_nightly_budget

        candidate = normalized_hotel.model_copy(update={"matches_budget": matches_budget})
        rank_score = _score_hotel(
            candidate,
            criteria=criteria,
            confidence=candidate.confidence_status,
        )
        enriched.append(candidate.model_copy(update={"rank_score": rank_score}))

    # Classify tiers and compute total-trip fit early so sorting & recommendations reflect fit
    enriched, _, _, _ = classify_and_summarize_tiers(
        enriched,
        areas=areas,
        requirements=requirements,
        stay=stay,
        other_expenses_total=other_expenses_total,
        core_other_complete=core_other_complete,
        fx_rates=fx_rates,
    )

    enriched.sort(
        key=lambda h: (
            -(h.rank_score or 0.0),
            0 if h.matches_budget is True else (1 if h.matches_budget is None else 2),
            h.price_per_night if h.price_per_night is not None else float("inf"),
        )
    )

    # Assign earned recommendation labels without fabricating scores/ratings
    if enriched:
        best_value_id: str | None = None
        budget_friendly_id: str | None = None
        best_rated_id: str | None = None
        best_location_id: str | None = None

        budget_candidates = [
            h for h in enriched if h.matches_budget is True and h.price_per_night is not None
        ]
        if budget_candidates:
            cheapest = min(budget_candidates, key=lambda h: h.price_per_night or float("inf"))
            budget_friendly_id = cheapest.id
            rated_budget = [h for h in budget_candidates if (h.rating or 0.0) >= 3.8]
            if rated_budget:
                best_value_id = max(rated_budget, key=lambda h: h.rank_score or 0.0).id

        rated_candidates = [h for h in enriched if (h.rating or 0.0) >= 4.0]
        if rated_candidates:
            best_rated_id = max(
                rated_candidates,
                key=lambda h: ((h.rating or 0.0), (h.review_count or 0)),
            ).id

        if criteria.preferred_area:
            pref_low = criteria.preferred_area.lower()
            for h in enriched:
                if pref_low in f"{h.area or ''} {h.address or ''}".lower():
                    best_location_id = h.id
                    break

        updated_labeled: list[HotelOption] = []
        for h in enriched:
            label = h.recommendation_label
            if not label:
                if h.id == best_value_id:
                    label = "Best value"
                elif h.id == best_rated_id:
                    label = "Best rated"
                elif h.id == budget_friendly_id:
                    label = "Budget friendly"
                elif h.id == best_location_id:
                    label = "Best location"
            updated_labeled.append(h.model_copy(update={"recommendation_label": label}))
        enriched = updated_labeled

    out_areas: list[AccommodationArea] = []
    for area in areas:
        area_links = _to_external_links(
            BookingLinkBuilder.hotel_search_links(
                destination=criteria.destination,
                area=area.name,
                checkin=criteria.checkin_date,
                checkout=criteria.checkout_date,
                guests=criteria.guests,
                rooms=criteria.rooms,
            )
        )
        out_areas.append(area.model_copy(update={"booking_links": area_links}))

    # Fallback area search card when neither named hotels nor areas were discovered
    if not enriched and not out_areas:
        area_name = criteria.preferred_area or _default_destination_zone(criteria.destination)
        area_links = _to_external_links(
            BookingLinkBuilder.hotel_search_links(
                destination=criteria.destination,
                area=criteria.preferred_area,
                checkin=criteria.checkin_date,
                checkout=criteria.checkout_date,
                guests=criteria.guests,
                rooms=criteria.rooms,
            )
        )
        out_areas.append(
            AccommodationArea(
                name=area_name,
                description=(
                    f"Stay near {area_name} for convenient sightseeing access. "
                    "Use external provider links below with your dates to compare rates."
                ),
                price_range=(
                    f"Target under {criteria.currency} {int(criteria.max_nightly_budget)}/night"
                    if criteria.max_nightly_budget and criteria.currency
                    else None
                ),
                best_for="Convenient transit and attraction access",
                booking_links=area_links,
            )
        )

    if enriched:
        status = CategoryResearchStatus(
            category="accommodation",
            status=BookingCategoryState.COMPLETED,
            message=f"Found {len(enriched)} accommodation option(s) with comparison links.",
            option_count=len(enriched),
            last_researched_at=now,
        )
    else:
        status = CategoryResearchStatus(
            category="accommodation",
            status=BookingCategoryState.PARTIAL,
            message=(
                "Exact hotel inventory was unavailable from sources; "
                "recommended stay areas and external search links are provided."
            ),
            option_count=len(out_areas),
            last_researched_at=now,
        )

    return enriched, out_areas, status


__all__ = [
    "AccommodationSearchCriteria",
    "build_accommodation_search_queries",
    "derive_accommodation_criteria",
    "rank_and_enrich_hotels",
]
