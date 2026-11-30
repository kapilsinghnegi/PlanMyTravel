"""Hybrid attraction selection engine for itinerary generation.

Extracts normalized candidate attractions, experiences, and day trips from
structured destination research, enriches them with Google Images discovery
links and booking URLs, and ranks them against traveler preferences while
honoring human reviews ('must_visit', 'recommended', 'excluded').
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace
from typing import Any

from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.geo.hierarchy import sanitize_coordinates
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.interfaces import (
    AttractionCandidate,
    AttractionSelector,
    PlanningConstraints,
)
from planmytravel.planning.money import resolve_explicit_or_parsed_money
from planmytravel.planning.zones import (
    classify_geographic_zone,
    normalize_place_identity,
)


def _generate_candidate_id(name: str, category: str) -> str:
    """Generate a stable, deterministic ID from normalized name and category."""
    norm = normalize_place_identity(name) or name.strip().lower()
    raw = f"{norm}:{category.strip().lower()}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")[:24] or "place"
    return f"{slug}-{digest}"


def _parse_duration_minutes(duration_str: str | None, default: int = 90) -> int:
    """Parse text durations like '2 hours', '1-2 hours', '90 mins', 'half day' into minutes."""
    if not duration_str:
        return default
    text = duration_str.lower().strip()
    if "half day" in text or "half-day" in text:
        return 240
    if "full day" in text or "full-day" in text or "all day" in text:
        return 360  # Active sightseeing window within an excursion day (excludes transit)

    match_hr = re.findall(
        r"(\d+(?:\.\d+)?)\s*(?:[-\u2013]\s*(\d+(?:\.\d+)?))?\s*(?:hour|hr|h)", text
    )
    if match_hr:
        start_h, end_h = match_hr[0]
        val = (float(start_h) + float(end_h)) / 2.0 if end_h else float(start_h)
        return max(30, round(val * 60))

    match_min = re.findall(r"(\d+)\s*(?:[-\u2013]\s*(\d+))?\s*(?:minutes?|mins?|m)\b", text)
    if match_min:
        start_m, end_m = match_min[0]
        val = (int(start_m) + int(end_m)) / 2.0 if end_m else float(start_m)
        return max(15, round(val))

    return default


def _parse_cost_estimate(
    cost_str: str | None,
    *,
    context_text: str = "",
    context_currency: str | None = None,
) -> float | None:
    """Extract currency-anchored numeric cost estimate from text, returning None when unknown."""
    if not cost_str:
        return None
    parsed = resolve_explicit_or_parsed_money(
        explicit_amount=None,
        explicit_currency=None,
        note=cost_str,
        context_text=context_text,
        context_currency=context_currency,
    )
    return parsed.amount_float


class HybridAttractionSelector(AttractionSelector):
    """Selects and deduplicates attractions using research data, zones, and user choices."""

    def __init__(self, image_enricher: ImageEnricher | None = None) -> None:
        self.image_enricher = image_enricher or ImageEnricher(allow_category_fallback=False)

    def extract_candidates_from_research(
        self,
        research_data: dict[str, Any],
        evidence_list: list[dict[str, Any]] | None = None,
        user_selections: dict[str, str] | None = None,
        currency: str = "USD",
    ) -> list[AttractionCandidate]:
        """Convert researched attractions, experiences, and day trips into deduplicated items."""
        candidates: list[AttractionCandidate] = []
        seen_identities: set[str] = set()
        user_selections = user_selections or {}
        destination = str(research_data.get("destination") or "Destination")

        def _register_item(
            item: dict[str, Any],
            *,
            default_category: str,
            default_duration: int,
            is_experience: bool = False,
            force_day_trip: bool = False,
        ) -> None:
            name = str(item.get("name") or "").strip()
            if not name:
                return
            identity = normalize_place_identity(name)
            if not identity or identity in seen_identities:
                return
            seen_identities.add(identity)

            category = str(item.get("category") or default_category)
            desc = str(item.get("description") or "")
            raw_dur = item.get("estimated_duration") or item.get("recommended_duration")
            duration = item.get("estimated_duration_minutes") or _parse_duration_minutes(
                raw_dur, default=default_duration
            )

            raw_price_amt = item.get("price_amount")
            dollar_ctx = (
                currency
                if currency.upper() in {"USD", "CAD", "AUD", "SGD", "NZD", "HKD", "TWD"}
                else None
            )
            parsed = resolve_explicit_or_parsed_money(
                explicit_amount=(
                    float(raw_price_amt) if isinstance(raw_price_amt, (int, float)) else None
                ),
                explicit_currency=(
                    str(item.get("price_currency")) if item.get("price_currency") else None
                ),
                note=item.get("price_note"),
                context_text=destination,
                context_currency=dollar_ctx,
            )
            cost = parsed.amount_float
            item_currency = parsed.currency or (currency if cost == 0.0 else None) or currency
            candidate_id = str(item.get("id") or _generate_candidate_id(name, category))
            source_ids = list(item.get("source_ids") or [])
            norm_loc = (
                item.get("normalized_location")
                if isinstance(item.get("normalized_location"), dict)
                else {}
            )
            location_name = (
                item.get("location")
                or item.get("region")
                or norm_loc.get("city")
                or norm_loc.get("admin_region")
                or item.get("best_for")
            )
            clean_lat, clean_lon, _, _ = sanitize_coordinates(
                item.get("latitude"),
                item.get("longitude"),
                reject_null_island=True,
            )
            best_time = item.get("best_time")
            if not best_time and is_experience and "dinner" in desc.lower():
                best_time = "evening"

            zone = classify_geographic_zone(
                name=name,
                description=desc,
                location=item.get("location") or item.get("region"),
                explicit_zone=item.get("geographic_zone"),
                destination=destination,
                latitude=item.get("latitude"),
                longitude=item.get("longitude"),
                estimated_duration_minutes=duration,
                explicit_is_day_trip=bool(item.get("is_day_trip") or force_day_trip),
            )

            existing_img = item.get("image") or {}
            enriched_img = self.image_enricher.enrich(
                name,
                destination=destination,
                category=category,
                evidence=evidence_list,
                entity_type=(
                    "excursion"
                    if zone.is_excursion
                    else ("experience" if is_experience else "attraction")
                ),
                entity_id=candidate_id,
            )
            image_url = existing_img.get("image_url") or enriched_img.image_url
            image_search_url = existing_img.get("image_search_url") or enriched_img.image_search_url

            booking_links = list(item.get("booking_links") or [])
            if not booking_links:
                booking_links = [
                    {
                        "label": link.label,
                        "url": link.url,
                        "provider": link.provider,
                        "link_type": link.link_type,
                    }
                    for link in BookingLinkBuilder.experience_links(
                        name=name,
                        destination=destination,
                        category=category,
                    )
                ]

            selection_state = user_selections.get(candidate_id, "recommended")
            match_reason = (
                "Full-day excursion option"
                if zone.is_excursion
                else (
                    "Local experience and cultural discovery"
                    if is_experience
                    else "Major attraction from destination research"
                )
            )

            candidates.append(
                AttractionCandidate(
                    id=candidate_id,
                    name=name,
                    category=category,
                    description=desc,
                    latitude=clean_lat,
                    longitude=clean_lon,
                    estimated_duration_minutes=int(duration),
                    cost_estimate=cost,
                    currency=item_currency,
                    source_ids=source_ids,
                    evidence_refs=[
                        ref.model_dump(mode="json") if hasattr(ref, "model_dump") else dict(ref)
                        for ref in (item.get("evidence_refs") or [])
                        if isinstance(ref, dict) or hasattr(ref, "model_dump")
                    ],
                    tags=[category.lower(), "excursion" if zone.is_excursion else "city"],
                    location_name=location_name,
                    geographic_zone=zone.zone_name,
                    opening_hours=item.get("opening_hours"),
                    best_time_of_day=best_time,
                    is_day_trip=zone.is_excursion,
                    image_url=image_url,
                    image_search_url=image_search_url,
                    image_source_name=existing_img.get("source_name")
                    or enriched_img.image_source_name,
                    image_source_url=existing_img.get("source_url")
                    or enriched_img.image_source_url,
                    image_source_domain=existing_img.get("source_domain")
                    or enriched_img.source_domain,
                    image_alt_text=existing_img.get("alt_text") or enriched_img.alt_text,
                    image_attribution=existing_img.get("attribution")
                    or enriched_img.image_attribution,
                    image_license=existing_img.get("license") or enriched_img.image_license,
                    image_license_url=existing_img.get("license_url") or enriched_img.license_url,
                    image_reuse_status=existing_img.get("reuse_status")
                    or enriched_img.reuse_status,
                    image_width=existing_img.get("width") or enriched_img.width,
                    image_height=existing_img.get("height") or enriched_img.height,
                    booking_links=booking_links,
                    rating=item.get("rating"),
                    review_count=item.get("review_count"),
                    confidence_status=str(item.get("confidence_status") or "estimated"),
                    selection_state=selection_state,
                    match_reasons=[match_reason],
                )
            )

        for item in research_data.get("attractions", []):
            _register_item(item, default_category="Landmark", default_duration=90)

        for item in research_data.get("day_trips", []):
            _register_item(
                item,
                default_category="Excursion",
                default_duration=300,
                force_day_trip=True,
            )

        for item in research_data.get("local_experiences", []):
            _register_item(
                item,
                default_category="Experience",
                default_duration=90,
                is_experience=True,
            )

        return candidates

    async def select_attractions(
        self,
        candidates: list[AttractionCandidate],
        constraints: PlanningConstraints,
    ) -> list[AttractionCandidate]:
        """Rank and filter candidates: honor must_visit, exclude excluded, and deduplicate."""
        selected: list[AttractionCandidate] = []
        must_visits: list[AttractionCandidate] = []
        regular_candidates: list[tuple[float, AttractionCandidate]] = []
        seen_identities: set[str] = set()

        interests_lower = [i.lower() for i in constraints.interests]

        for cand in candidates:
            if cand.selection_state == "excluded":
                continue

            identity = normalize_place_identity(cand.name)
            if identity and identity in seen_identities:
                continue
            if identity:
                seen_identities.add(identity)

            if cand.selection_state == "must_visit":
                must_visits.append(cand)
                continue

            score = 1.0
            reasons = list(cand.match_reasons)
            cand_category_lower = cand.category.lower()
            cand_desc_lower = cand.description.lower()

            for interest in interests_lower:
                if interest in cand_category_lower or interest in cand_desc_lower:
                    score += 2.0
                    reason_msg = f"Aligns with interest in {interest}"
                    if reason_msg not in reasons:
                        reasons.append(reason_msg)

            if len(reasons) != len(cand.match_reasons):
                cand = replace(cand, match_reasons=reasons)

            regular_candidates.append((score, cand))

        regular_candidates.sort(key=lambda x: x[0], reverse=True)
        selected.extend(must_visits)
        selected.extend(c for _, c in regular_candidates)
        return selected
