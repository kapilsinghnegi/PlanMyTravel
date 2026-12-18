from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from planmytravel.ai.research.booking.accommodation_pricing import (
    classify_and_summarize_tiers,
)
from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
from planmytravel.ai.research.normalization import (
    normalize_attractions,
    normalize_day_trips,
    normalize_experiences,
    normalize_restaurants,
)
from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderItem,
    ProviderResult,
)
from planmytravel.ai.research.providers.matching import (
    DEFAULT_MAX_MATCH_DISTANCE_METERS,
    MatchedPlaceRecord,
    match_wikivoyage_and_osm,
)
from planmytravel.ai.research.sources import normalize_url, source_id_for_url
from planmytravel.ai.research.transport_feasibility import validate_transport_options
from planmytravel.ai.research.visual import image_metadata_from_enriched
from planmytravel.planning.booking import (
    BookingLinkBuilder,
    classify_external_link_url,
    sanitize_external_url,
)
from planmytravel.planning.budget import (
    BudgetAggregationService,
    CanonicalBudgetCategory,
    StayParameters,
    classify_budget_category,
    normalize_line_item_amount,
    reconcile_macro_budget_items,
    resolve_stay_parameters,
)
from planmytravel.planning.evidence import (
    build_entity_evidence_refs,
    canonical_source_id,
    coerce_evidence_source,
    index_evidence_snippets,
    normalize_evidence_url,
    resolve_valid_source_ids,
    validate_evidence_refs,
)
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import (
    ordered_destination_names,
    resolve_destination_scope,
    sanitize_coordinates,
)
from planmytravel.planning.image_validation import validate_remote_image_url
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.money import FXRateTable
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.schemas.evidence import (
    EvidenceClaimType,
    EvidenceCoverageStatus,
    EvidenceRef,
    EvidenceSource,
    EvidenceTrustLevel,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    Attraction,
    BookingCategoryState,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetCompleteness,
    BudgetDraft,
    BudgetEstimate,
    BudgetFitStatus,
    CategoryResearchStatus,
    DataConfidence,
    DestinationInsight,
    HotelOption,
    ImageMetadataSchema,
    LocalExperience,
    PracticalInfo,
    PriceScope,
    ResearchCompletenessStatus,
    ResearchContent,
    ResearchDraft,
    ResearchSource,
    RestaurantRecommendation,
    RouteSupportStatus,
    SourceCategory,
    SourceUsage,
    StatedBudget,
    SynthesisStatus,
    Transportation,
    TransportOption,
    TransportRouteOption,
    VerificationStatus,
)
from planmytravel.services.research_freshness import (
    build_all_category_snapshots,
    extract_category_snapshot,
)

logger = logging.getLogger(__name__)


def _append_source_id(existing: list[str], source_id: str | None, *, limit: int = 4) -> list[str]:
    if not source_id or source_id in existing or len(existing) >= limit:
        return list(existing)
    return [*existing, source_id]


def _append_source_url(existing: list[str], url: str | None, *, limit: int = 4) -> list[str]:
    cleaned = sanitize_external_url(url) if url else None
    if not cleaned or cleaned in existing or len(existing) >= limit:
        return list(existing)
    return [*existing, cleaned]


def _ensure_provider_source(
    updated_sources: list[ResearchSource],
    sources_by_url: dict[str, ResearchSource],
    *,
    raw_url: str | None,
    title: str | None,
    category: SourceCategory,
    retrieved_at: datetime,
    section: str = "overview",
) -> str | None:
    url = normalize_url(raw_url or "") if raw_url else None
    if url is None:
        return None
    if url in sources_by_url:
        return sources_by_url[url].id
    sid = source_id_for_url(url)
    domain = url.split("://", 1)[1].split("/", 1)[0].removeprefix("www.")
    new_src = ResearchSource(
        id=sid,
        title=(title or domain)[:300],
        url=url,
        domain=domain[:200],
        category=category,
        confidence=0.65,
        verification=VerificationStatus.ESTIMATED,
        retrieved_at=retrieved_at,
        section=section,
    )
    updated_sources.append(new_src)
    sources_by_url[url] = new_src
    return sid


def _coords_compatible(
    cur_lat: float | None,
    cur_lon: float | None,
    cand_lat: float | None,
    cand_lon: float | None,
) -> bool:
    """Reject OSM backfill when both records have coordinates farther than 350 m."""
    if cur_lat is None or cur_lon is None or cand_lat is None or cand_lon is None:
        return True
    dist = DistanceCalculator.haversine_distance_meters(cur_lat, cur_lon, cand_lat, cand_lon)
    return dist is not None and dist <= DEFAULT_MAX_MATCH_DISTANCE_METERS


def _merge_provider_results_into_draft(
    draft: ResearchDraft,
    sources: list[ResearchSource],
    provider_results: Sequence[ProviderResult],
    *,
    now: datetime,
) -> tuple[ResearchDraft, list[ResearchSource]]:
    """Deterministically merge structured provider data without upgrading reliability.

    - Preserves Wikivoyage and OpenStreetMap source provenance independently.
    - Runs conservative Wikivoyage-OSM matching so matched entities receive OSM
      geographic metadata (coordinates, address, hours, OSM object URL) while
      retaining Wikivoyage's content and ``DataConfidence.ESTIMATED`` status.
    - Never invents prices or booking URLs from OpenStreetMap POIs.
    """
    updated_sources = list(sources)
    sources_by_url = {src.url: src for src in updated_sources}
    sid_by_provider_url: dict[str, str] = {}

    wv_items: list[ProviderItem] = []
    osm_items: list[ProviderItem] = []
    osm_retrieved_at = now

    for res in provider_results:
        if res.is_empty:
            continue
        is_osm = res.provider_id == "openstreetmap"
        if not is_osm and res.source_url:
            sid = _ensure_provider_source(
                updated_sources,
                sources_by_url,
                raw_url=res.source_url,
                title=res.source_title,
                category=SourceCategory.GUIDE,
                retrieved_at=res.retrieved_at or now,
            )
            if sid:
                sid_by_provider_url[res.provider_id] = sid
        for item in res.items:
            kind = str((item.data or {}).get("kind") or "")
            if is_osm or kind == "osm_poi":
                osm_items.append(item)
                if res.retrieved_at:
                    osm_retrieved_at = res.retrieved_at
            else:
                wv_items.append(item)

    match_by_wv_key: dict[int, MatchedPlaceRecord] = {}
    osm_to_merge: list[ProviderItem] = list(osm_items)
    if wv_items and osm_items:
        match_outcome = match_wikivoyage_and_osm(wv_items, osm_items)
        match_by_wv_key = {id(m.wikivoyage_item): m for m in match_outcome.matched}
        osm_to_merge = list(match_outcome.unmatched_osm)

    attractions = list(draft.attractions)
    experiences = list(draft.local_experiences)
    restaurants = list(draft.restaurants)
    hotels = list(draft.accommodation.hotels)
    insights = list(draft.insights)
    transport_options = list(draft.transportation.options)
    transport_overview = draft.transportation.overview
    safety_text = draft.practical_info.safety
    practical_sids = list(draft.practical_info.source_ids)

    attr_idx = {normalize_place_identity(a.name): i for i, a in enumerate(attractions)}
    exp_idx = {normalize_place_identity(e.name): i for i, e in enumerate(experiences)}
    rest_idx = {normalize_place_identity(r.name): i for i, r in enumerate(restaurants)}
    hotel_idx = {normalize_place_identity(h.name): i for i, h in enumerate(hotels)}

    for res in provider_results:
        if res.is_empty or res.provider_id == "openstreetmap":
            continue
        default_sid = sid_by_provider_url.get(res.provider_id)
        for item in res.items:
            item_url = normalize_url(item.source_url or "") if item.source_url else None
            item_sid = (
                sources_by_url[item_url].id
                if item_url and item_url in sources_by_url
                else default_sid
            )
            data = item.data or {}
            kind = str(data.get("kind") or "")

            if kind == "section":
                sec = str(data.get("section") or item.title or "").strip().lower()
                snippet = (item.summary or "").strip()
                if not snippet:
                    continue
                if sec == "stay safe" and not (safety_text and safety_text.strip()):
                    safety_text = snippet[:1200]
                    practical_sids = _append_source_id(practical_sids, item_sid, limit=6)
                elif sec in {"get in", "get around"}:
                    mode_label = (
                        "Arrival & intercity access" if sec == "get in" else "Local getting around"
                    )
                    if (
                        not any(opt.mode.lower() == mode_label.lower() for opt in transport_options)
                        and len(transport_options) < 8
                    ):
                        transport_options.append(
                            TransportOption(
                                mode=mode_label,
                                description=snippet[:1000],
                                source_ids=_append_source_id([], item_sid),
                            )
                        )
                    if transport_overview.startswith("Local and intercity transport options"):
                        transport_overview = snippet[:1200]
                elif sec == "understand" and len(insights) < 8:
                    if not any("wikivoyage" in ins.title.lower() for ins in insights):
                        insights.append(
                            DestinationInsight(
                                title="Destination context (Wikivoyage)",
                                detail=snippet[:1200],
                            )
                        )
                continue

            if kind != "listing":
                continue

            ltype = str(data.get("listing_type") or "").lower()
            name = str(data.get("name") or item.title or "").strip()[:160]
            key = normalize_place_identity(name)
            if not name or not key:
                continue

            matched = match_by_wv_key.get(id(item))
            osm_sid: str | None = None
            osm_url: str | None = None
            if matched is not None and matched.osm_url:
                osm_url = matched.osm_url
                osm_sid = _ensure_provider_source(
                    updated_sources,
                    sources_by_url,
                    raw_url=matched.osm_url,
                    title=matched.osm_item.source_title,
                    category=SourceCategory.OTHER,
                    retrieved_at=matched.osm_item.retrieved_at or osm_retrieved_at,
                )

            raw_lat = matched.latitude if matched else data.get("latitude")
            raw_lon = matched.longitude if matched else data.get("longitude")
            lat, lon, _, _ = sanitize_coordinates(raw_lat, raw_lon, reject_null_island=True)
            has_coords = lat is not None and lon is not None
            address = (
                str(
                    matched.address if matched and matched.address else data.get("address") or ""
                ).strip()[:300]
                or None
            )
            hours = (
                str(
                    matched.opening_hours
                    if matched and matched.opening_hours
                    else data.get("hours") or ""
                ).strip()[:200]
                or None
            )
            desc = str(data.get("description") or item.summary or address or "").strip()
            price_note = str(data.get("price_text") or "").strip()[:200] or None
            price_amount = data.get("price_amount")
            price_currency = data.get("price_currency")
            raw_site = matched.website if matched and matched.website else data.get("website")
            website = sanitize_external_url(raw_site) if raw_site else None

            if ltype == "see":
                if key in attr_idx:
                    cur = attractions[attr_idx[key]]
                    sids = _append_source_id(cur.source_ids, item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url(cur.source_urls, website)
                    surls = _append_source_url(surls, osm_url)
                    upd: dict[str, Any] = {"source_ids": sids, "source_urls": surls}
                    if not cur.address and address:
                        upd["address"] = address
                    if not cur.opening_hours and hours:
                        upd["opening_hours"] = hours
                    if cur.latitude is None and has_coords:
                        upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    if cur.price_amount is None and not cur.price_note and price_note:
                        upd["price_note"] = price_note
                        if isinstance(price_amount, (int, float)) and price_currency:
                            upd["price_amount"] = float(price_amount)
                            upd["price_currency"] = str(price_currency)[:8]
                    attractions[attr_idx[key]] = cur.model_copy(update=upd)
                elif len(attractions) < 14:
                    attr_idx[key] = len(attractions)
                    sids = _append_source_id([], item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url([], website)
                    surls = _append_source_url(surls, osm_url)
                    attractions.append(
                        Attraction(
                            name=name,
                            category="Sightseeing",
                            description=(desc or f"{name} in destination guide.")[:1200],
                            address=address,
                            latitude=lat,
                            longitude=lon,
                            coordinate_source="provider" if has_coords else "unknown",
                            coordinate_confidence="medium" if has_coords else "unknown",
                            opening_hours=hours,
                            price_note=price_note,
                            price_amount=float(price_amount)
                            if isinstance(price_amount, (int, float))
                            else None,
                            price_currency=str(price_currency)[:8] if price_currency else None,
                            source_ids=sids,
                            source_urls=surls,
                            confidence_status=DataConfidence.ESTIMATED,
                        )
                    )
            elif ltype == "do":
                if key in exp_idx:
                    cur_exp = experiences[exp_idx[key]]
                    sids = _append_source_id(cur_exp.source_ids, item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url(cur_exp.source_urls, website)
                    surls = _append_source_url(surls, osm_url)
                    exp_upd: dict[str, Any] = {"source_ids": sids, "source_urls": surls}
                    if not cur_exp.address and address:
                        exp_upd["address"] = address
                    if cur_exp.latitude is None and has_coords:
                        exp_upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    if cur_exp.price_amount is None and not cur_exp.price_note and price_note:
                        exp_upd["price_note"] = price_note
                    experiences[exp_idx[key]] = cur_exp.model_copy(update=exp_upd)
                elif len(experiences) < 8:
                    exp_idx[key] = len(experiences)
                    sids = _append_source_id([], item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url([], website)
                    surls = _append_source_url(surls, osm_url)
                    experiences.append(
                        LocalExperience(
                            name=name,
                            category="Local Activity",
                            description=(desc or f"{name} activity.")[:1200],
                            address=address,
                            latitude=lat,
                            longitude=lon,
                            coordinate_source="provider" if has_coords else "unknown",
                            coordinate_confidence="medium" if has_coords else "unknown",
                            price_note=price_note,
                            price_amount=float(price_amount)
                            if isinstance(price_amount, (int, float))
                            else None,
                            price_currency=str(price_currency)[:8] if price_currency else None,
                            source_ids=sids,
                            source_urls=surls,
                            confidence_status=DataConfidence.ESTIMATED,
                        )
                    )
            elif ltype == "eat":
                if key in rest_idx:
                    cur_rest = restaurants[rest_idx[key]]
                    sids = _append_source_id(cur_rest.source_ids, item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url(cur_rest.source_urls, website)
                    surls = _append_source_url(surls, osm_url)
                    rest_upd: dict[str, Any] = {"source_ids": sids, "source_urls": surls}
                    if not cur_rest.address and address:
                        rest_upd["address"] = address
                    if not cur_rest.opening_hours and hours:
                        rest_upd["opening_hours"] = hours
                    if cur_rest.latitude is None and has_coords:
                        rest_upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    if cur_rest.price_amount is None and not cur_rest.price_note and price_note:
                        rest_upd["price_note"] = price_note
                    restaurants[rest_idx[key]] = cur_rest.model_copy(update=rest_upd)
                elif len(restaurants) < 8:
                    rest_idx[key] = len(restaurants)
                    sids = _append_source_id([], item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url([], website)
                    surls = _append_source_url(surls, osm_url)
                    restaurants.append(
                        RestaurantRecommendation(
                            name=name,
                            address=address,
                            latitude=lat,
                            longitude=lon,
                            coordinate_source="provider" if has_coords else "unknown",
                            coordinate_confidence="medium" if has_coords else "unknown",
                            description=(desc or f"Listed dining option: {name}.")[:800],
                            opening_hours=hours,
                            price_note=price_note,
                            price_amount=float(price_amount)
                            if isinstance(price_amount, (int, float))
                            else None,
                            price_currency=str(price_currency)[:8] if price_currency else None,
                            source_ids=sids,
                            source_urls=surls,
                            confidence_status=DataConfidence.ESTIMATED,
                        )
                    )
            elif ltype == "sleep":
                actionable_listing_url = (
                    website
                    if website
                    and classify_external_link_url(website)
                    in ("direct_booking", "official_provider")
                    else None
                )
                if key in hotel_idx:
                    cur_hotel = hotels[hotel_idx[key]]
                    sids = _append_source_id(cur_hotel.source_ids, item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url(cur_hotel.source_urls, website)
                    surls = _append_source_url(surls, osm_url)
                    h_upd: dict[str, Any] = {"source_ids": sids, "source_urls": surls}
                    if not cur_hotel.address and address:
                        h_upd["address"] = address
                    if not cur_hotel.listing_url and actionable_listing_url:
                        h_upd["listing_url"] = actionable_listing_url
                    if cur_hotel.latitude is None and has_coords:
                        h_upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    hotels[hotel_idx[key]] = cur_hotel.model_copy(update=h_upd)
                elif len(hotels) < 8:
                    hotel_idx[key] = len(hotels)
                    has_parsed_price = isinstance(price_amount, (int, float)) and bool(
                        price_currency
                    )
                    sids = _append_source_id([], item_sid)
                    sids = _append_source_id(sids, osm_sid)
                    surls = _append_source_url([], website)
                    surls = _append_source_url(surls, osm_url)
                    hotels.append(
                        HotelOption(
                            name=name[:200],
                            address=address,
                            latitude=lat,
                            longitude=lon,
                            coordinate_source="provider" if has_coords else "unknown",
                            coordinate_confidence="medium" if has_coords else "unknown",
                            description=(desc[:800] if desc else None),
                            price_per_night=float(price_amount) if has_parsed_price else None,
                            currency=str(price_currency)[:8] if has_parsed_price else None,
                            price_note=price_note,
                            price_status=(
                                BookingPriceStatus.ESTIMATED
                                if has_parsed_price
                                else BookingPriceStatus.UNAVAILABLE
                            ),
                            listing_url=actionable_listing_url,
                            source_ids=sids,
                            source_urls=surls,
                            confidence_status=DataConfidence.ESTIMATED,
                        )
                    )

    # Merge unmatched OSM POIs conservatively (never invent prices or booking URLs).
    for osm in osm_to_merge:
        data = osm.data or {}
        if str(data.get("kind") or "") != "osm_poi":
            continue
        name = str(data.get("name") or osm.title or "").strip()[:160]
        key = normalize_place_identity(name)
        if not name or not key:
            continue
        osm_cat = str(data.get("category") or "").lower()
        osm_sub = str(data.get("osm_subtype") or "poi").replace("_", " ").title()
        lat, lon, _, _ = sanitize_coordinates(
            data.get("latitude"), data.get("longitude"), reject_null_island=True
        )
        has_coords = lat is not None and lon is not None
        address = str(data.get("address") or "").strip()[:300] or None
        hours = str(data.get("opening_hours") or "").strip()[:200] or None
        website = sanitize_external_url(data.get("website")) if data.get("website") else None
        cuisine = str(data.get("cuisine") or "").strip()[:100] or None
        acc_type = str(data.get("accommodation_type") or "").strip()[:80] or "Hotel"
        desc = str(data.get("description") or osm.summary or f"{name} ({osm_sub}).").strip()
        osm_url = osm.source_url or data.get("osm_url")

        def _register_osm_sid(
            url_val: object = osm_url,
            title_val: str | None = osm.source_title,
            ret_val: datetime | None = osm.retrieved_at,
        ) -> str | None:
            return _ensure_provider_source(
                updated_sources,
                sources_by_url,
                raw_url=str(url_val) if url_val else None,
                title=title_val,
                category=SourceCategory.OTHER,
                retrieved_at=ret_val or osm_retrieved_at,
            )

        if osm_cat == ProviderCategory.ATTRACTIONS.value:
            if key in attr_idx:
                cur = attractions[attr_idx[key]]
                if _coords_compatible(cur.latitude, cur.longitude, lat, lon):
                    osm_sid = _register_osm_sid()
                    upd = {
                        "source_ids": _append_source_id(cur.source_ids, osm_sid),
                        "source_urls": _append_source_url(
                            _append_source_url(cur.source_urls, website), osm_url
                        ),
                    }
                    if not cur.address and address:
                        upd["address"] = address
                    if not cur.opening_hours and hours:
                        upd["opening_hours"] = hours
                    if cur.latitude is None and has_coords:
                        upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    attractions[attr_idx[key]] = cur.model_copy(update=upd)
            elif len(attractions) < 14 and has_coords:
                osm_sid = _register_osm_sid()
                attr_idx[key] = len(attractions)
                attractions.append(
                    Attraction(
                        name=name,
                        category=osm_sub[:80],
                        description=desc[:1200],
                        address=address,
                        latitude=lat,
                        longitude=lon,
                        coordinate_source="provider",
                        coordinate_confidence="medium",
                        opening_hours=hours,
                        source_ids=_append_source_id([], osm_sid),
                        source_urls=_append_source_url(_append_source_url([], website), osm_url),
                        confidence_status=DataConfidence.ESTIMATED,
                    )
                )
        elif osm_cat == ProviderCategory.RESTAURANTS.value:
            if key in rest_idx:
                cur_r = restaurants[rest_idx[key]]
                if _coords_compatible(cur_r.latitude, cur_r.longitude, lat, lon):
                    osm_sid = _register_osm_sid()
                    r_upd: dict[str, Any] = {
                        "source_ids": _append_source_id(cur_r.source_ids, osm_sid),
                        "source_urls": _append_source_url(
                            _append_source_url(cur_r.source_urls, website), osm_url
                        ),
                    }
                    if not cur_r.address and address:
                        r_upd["address"] = address
                    if not cur_r.opening_hours and hours:
                        r_upd["opening_hours"] = hours
                    if cur_r.latitude is None and has_coords:
                        r_upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    restaurants[rest_idx[key]] = cur_r.model_copy(update=r_upd)
            elif len(restaurants) < 8 and has_coords:
                osm_sid = _register_osm_sid()
                rest_idx[key] = len(restaurants)
                restaurants.append(
                    RestaurantRecommendation(
                        name=name,
                        cuisine=cuisine or "Local Cuisine",
                        address=address,
                        latitude=lat,
                        longitude=lon,
                        coordinate_source="provider",
                        coordinate_confidence="medium",
                        description=desc[:800],
                        opening_hours=hours,
                        source_ids=_append_source_id([], osm_sid),
                        source_urls=_append_source_url(_append_source_url([], website), osm_url),
                        confidence_status=DataConfidence.ESTIMATED,
                    )
                )
        elif osm_cat == ProviderCategory.ACCOMMODATION.value:
            if key in hotel_idx:
                cur_h = hotels[hotel_idx[key]]
                if _coords_compatible(cur_h.latitude, cur_h.longitude, lat, lon):
                    osm_sid = _register_osm_sid()
                    h_upd = {
                        "source_ids": _append_source_id(cur_h.source_ids, osm_sid),
                        "source_urls": _append_source_url(
                            _append_source_url(cur_h.source_urls, website), osm_url
                        ),
                    }
                    if not cur_h.address and address:
                        h_upd["address"] = address
                    if cur_h.latitude is None and has_coords:
                        h_upd.update(
                            {
                                "latitude": lat,
                                "longitude": lon,
                                "coordinate_source": "provider",
                                "coordinate_confidence": "medium",
                            }
                        )
                    hotels[hotel_idx[key]] = cur_h.model_copy(update=h_upd)
            elif len(hotels) < 8 and has_coords:
                osm_sid = _register_osm_sid()
                hotel_idx[key] = len(hotels)
                hotels.append(
                    HotelOption(
                        name=name[:200],
                        address=address,
                        latitude=lat,
                        longitude=lon,
                        coordinate_source="provider",
                        coordinate_confidence="medium",
                        accommodation_type=acc_type,
                        description=desc[:800],
                        # Never invent OSM hotel prices or fabricate booking URLs.
                        price_status=BookingPriceStatus.UNAVAILABLE,
                        listing_url=None,
                        source_ids=_append_source_id([], osm_sid),
                        source_urls=_append_source_url(_append_source_url([], website), osm_url),
                        confidence_status=DataConfidence.ESTIMATED,
                    )
                )
        elif osm_cat in {
            ProviderCategory.LOCAL_TRANSPORT.value,
            ProviderCategory.INTERCITY_TRANSPORT.value,
        }:
            if len(transport_options) < 8 and not any(
                name.lower() in opt.mode.lower() or name.lower() in opt.description.lower()
                for opt in transport_options
            ):
                osm_sid = _register_osm_sid()
                hub_desc = f"{name} ({osm_sub})"
                if address:
                    hub_desc = f"{hub_desc} — {address}"
                transport_options.append(
                    TransportOption(
                        mode=f"{osm_sub}: {name}"[:80],
                        description=hub_desc[:1000],
                        source_ids=_append_source_id([], osm_sid),
                    )
                )

    updated_draft = draft.model_copy(
        update={
            "insights": insights[:8],
            "attractions": attractions[:14],
            "local_experiences": experiences[:8],
            "restaurants": restaurants[:8],
            "transportation": draft.transportation.model_copy(
                update={
                    "overview": transport_overview,
                    "options": transport_options[:8],
                }
            ),
            "accommodation": draft.accommodation.model_copy(update={"hotels": hotels[:8]}),
            "practical_info": draft.practical_info.model_copy(
                update={
                    "safety": safety_text,
                    "source_ids": practical_sids[:6],
                }
            ),
        }
    )
    return updated_draft, updated_sources


def assemble_research(
    draft: ResearchDraft,
    sources: list[ResearchSource],
    requirements: TripRequirements,
    *,
    synthesis_status: SynthesisStatus = SynthesisStatus.COMPLETE,
    research_notes: list[str] | None = None,
    cost_evidence: bool = True,
    evidence: list[dict[str, Any]] | None = None,
    fx_rates: FXRateTable | None = None,
    provider_results: Sequence[ProviderResult] | None = None,
    airport_reference: Any | None = None,
    ferry_topologies: Any | None = None,
    road_routes: Any | None = None,
) -> ResearchContent:
    """Assemble only source-backed, schema-validated, normalized research output.

    This function is pure: it never calls external APIs and never touches the
    database, keeping assembly deterministic and straightforward to test.
    """
    now = datetime.now(UTC)
    if provider_results:
        draft, sources = _merge_provider_results_into_draft(
            draft, sources, provider_results, now=now
        )
    valid_ids = {source.id for source in sources}
    _apply_source_usage(draft, sources)
    enriched_sources: list[ResearchSource] = []
    for src in sources:
        canon = coerce_evidence_source(src)
        if canon is not None:
            enriched_sources.append(
                src.model_copy(
                    update={
                        "publisher": canon.publisher,
                        "source_type": canon.source_type,
                        "trust_level": canon.trust_level,
                        "published_at": canon.published_at,
                        "content_hash": canon.content_hash,
                    }
                )
            )
        else:
            enriched_sources.append(src)
    sources = enriched_sources
    source_map = {source.id: source for source in sources}

    destination = requirements.destination or draft.destination
    enricher = ImageEnricher(allow_category_fallback=False)

    # Filter source IDs first
    filtered_attractions = [
        attraction.model_copy(update={"source_ids": _filter_ids(attraction.source_ids, valid_ids)})
        for attraction in draft.attractions
    ][:14]
    filtered_experiences = [
        experience.model_copy(update={"source_ids": _filter_ids(experience.source_ids, valid_ids)})
        for experience in draft.local_experiences
    ][:8]
    filtered_restaurants = [
        rest.model_copy(update={"source_ids": _filter_ids(rest.source_ids, valid_ids)})
        for rest in draft.restaurants
    ][:8]
    filtered_day_trips = [
        dt_opt.model_copy(update={"source_ids": _filter_ids(dt_opt.source_ids, valid_ids)})
        for dt_opt in draft.day_trips
    ][:6]

    budget_currency = (
        requirements.budget.currency if requirements.budget else None
    ) or draft.budget.currency

    normalized_attractions = normalize_attractions(
        filtered_attractions,
        destination=destination,
        source_map=source_map,
        evidence=evidence,
        default_currency=budget_currency,
        now=now,
        enricher=enricher,
        fx_rates=fx_rates,
    )
    attraction_identities = {normalize_place_identity(a.name) for a in normalized_attractions}
    normalized_experiences = normalize_experiences(
        filtered_experiences,
        destination=destination,
        existing_identities=attraction_identities,
        source_map=source_map,
        evidence=evidence,
        default_currency=budget_currency,
        now=now,
        enricher=enricher,
        fx_rates=fx_rates,
    )
    normalized_restaurants = normalize_restaurants(
        filtered_restaurants,
        destination=destination,
        source_map=source_map,
        evidence=evidence,
        default_currency=budget_currency,
        now=now,
        enricher=enricher,
        fx_rates=fx_rates,
        requirements=requirements,
    )
    normalized_day_trips = normalize_day_trips(
        filtered_day_trips,
        destination=destination,
        source_map=source_map,
        evidence=evidence,
        default_currency=budget_currency,
        now=now,
        enricher=enricher,
        fx_rates=fx_rates,
    )

    filtered_areas = [
        area.model_copy(update={"source_ids": _filter_ids(area.source_ids, valid_ids)})
        for area in draft.accommodation.areas
    ][:8]
    filtered_hotels = [
        hotel.model_copy(update={"source_ids": _filter_ids(hotel.source_ids, valid_ids)})
        for hotel in draft.accommodation.hotels
    ][:8]
    dest_targets = ordered_destination_names(destination, requirements.confirmed_destinations)
    primary_transport_dest = dest_targets[0] if dest_targets else destination
    filtered_options = validate_transport_options(
        [
            option.model_copy(update={"source_ids": _filter_ids(option.source_ids, valid_ids)})
            for option in draft.transportation.options
        ][:8],
        origin=requirements.departure_location,
        destination=primary_transport_dest,
    )
    filtered_routes = [
        route.model_copy(update={"source_ids": _filter_ids(route.source_ids, valid_ids)})
        for route in draft.transportation.routes
    ][:8]
    filtered_transfers = [
        transfer.model_copy(update={"source_ids": _filter_ids(transfer.source_ids, valid_ids)})
        for transfer in draft.transportation.transfers
    ][:6]

    booking_bundle = BookingResearchOrchestrator.normalize_all(
        hotels=filtered_hotels,
        areas=filtered_areas,
        routes=filtered_routes,
        transfers=filtered_transfers,
        day_trips=normalized_day_trips,
        requirements=requirements,
        source_map=source_map,
        evidence=evidence,
        now=now,
        enricher=enricher,
        airport_reference=airport_reference,
        ferry_topologies=ferry_topologies,
        road_routes=road_routes,
        fx_rates=fx_rates,
    )
    normalized_hotels = booking_bundle.hotels
    normalized_areas = booking_bundle.areas
    normalized_routes = booking_bundle.routes
    normalized_transfers = booking_bundle.transfers

    dest_img_meta = enricher.enrich(
        name=destination,
        destination=destination,
        category="destination",
        evidence=evidence,
        entity_type="destination",
        entity_id="destination",
    )
    destination_image = image_metadata_from_enriched(
        dest_img_meta,
        fallback_search_url=BookingLinkBuilder.google_images_search_url(
            destination, category="travel"
        ),
    )

    payload = draft.model_dump(
        exclude={
            "source_usage",
            "budget",
            "attractions",
            "local_experiences",
            "restaurants",
            "day_trips",
            "accommodation",
            "transportation",
            "practical_info",
        }
    )
    payload["destination"] = destination
    payload["highlights"] = [item.strip() for item in draft.highlights if item.strip()][:8]
    payload["insights"] = [
        insight.model_copy(update={"detail": insight.detail.strip()})
        for insight in draft.insights
        if insight.detail.strip()
    ][:8]
    payload["attractions"] = normalized_attractions
    payload["local_experiences"] = normalized_experiences
    payload["restaurants"] = normalized_restaurants
    payload["day_trips"] = normalized_day_trips
    payload["transportation"] = draft.transportation.model_copy(
        update={
            "options": filtered_options,
            "routes": normalized_routes,
            "transfers": normalized_transfers,
        }
    )
    payload["accommodation"] = draft.accommodation.model_copy(
        update={
            "areas": normalized_areas,
            "hotels": normalized_hotels,
        }
    )
    payload["practical_info"] = draft.practical_info.model_copy(
        update={"source_ids": _filter_ids(draft.practical_info.source_ids, valid_ids)}
    )
    assembled_budget, selection_note = _assemble_budget(
        draft.budget,
        requirements,
        has_cost_evidence=cost_evidence,
        hotels=normalized_hotels,
        routes=normalized_routes,
        fx_rates=fx_rates,
    )
    stay = resolve_stay_parameters(
        days=requirements.duration_days,
        start_date=requirements.travel_dates.start_date if requirements.travel_dates else None,
        end_date=requirements.travel_dates.end_date if requirements.travel_dates else None,
        explicit_nights=requirements.duration_nights,
        travellers=requirements.travellers,
        explicit_rooms=requirements.rooms,
    )
    other_total, core_other_ok = _non_accommodation_summary(assembled_budget, requirements)
    tiered_hotels, tier_summaries, rec_tier, tier_reason = classify_and_summarize_tiers(
        normalized_hotels,
        areas=normalized_areas,
        requirements=requirements,
        stay=stay,
        other_expenses_total=other_total,
        core_other_complete=core_other_ok,
        fx_rates=fx_rates,
    )
    payload["accommodation"] = draft.accommodation.model_copy(
        update={
            "areas": normalized_areas,
            "hotels": tiered_hotels,
            "tiers": tier_summaries,
            "recommended_tier": rec_tier,
            "tier_recommendation_reason": tier_reason,
        }
    )
    payload["budget"] = _attach_accommodation_range_to_budget(
        assembled_budget,
        hotels=tiered_hotels,
        tiers=tier_summaries,
        recommended_tier=rec_tier,
        fx_rates=fx_rates,
    )

    scope = resolve_destination_scope(
        destination,
        confirmed_destinations=requirements.confirmed_destinations,
        scope_mode=requirements.destination_scope_mode,
        research_data={
            "attractions": [item.model_dump() for item in normalized_attractions],
            "local_experiences": [item.model_dump() for item in normalized_experiences],
            "day_trips": [item.model_dump() for item in normalized_day_trips],
            "highlights": payload["highlights"],
        },
    )
    confirmed_names = [
        loc.name
        for loc in scope.confirmed_locations
        if loc.location_type in ("city", "locality", "venue")
    ]

    provisional = ResearchContent(
        **payload,
        sources=sources,
        destination_image=destination_image,
        category_statuses=booking_bundle.category_statuses,
        booking_selection_note=selection_note,
        synthesis_status=synthesis_status,
        research_notes=[note for note in (research_notes or []) if note.strip()][:8],
        last_researched_at=now,
        destination_hierarchy=scope.primary,
        confirmed_destinations=confirmed_names,
        suggested_destinations=scope.suggested_locations,
        requires_destination_specificity=scope.requires_specificity,
        specificity_message=scope.specificity_message,
        destination_scope_mode=scope.scope_mode,
    )
    provisional = attach_research_evidence_refs(
        provisional,
        evidence=evidence,
        source_usage=draft.source_usage,
    )
    full_statuses = compute_category_statuses(provisional, now=now)
    overall_completeness = compute_overall_completeness(
        full_statuses, synthesis_status=synthesis_status
    )
    return provisional.model_copy(
        update={
            "category_statuses": full_statuses,
            "completeness_status": overall_completeness,
            "category_snapshots": build_all_category_snapshots(requirements),
        }
    )


def build_incomplete_research(
    sources: list[ResearchSource],
    requirements: TripRequirements,
    *,
    reason: str,
) -> ResearchContent:
    """Return a factual, source-backed result when synthesis is unavailable."""
    destination = requirements.destination or "your destination"
    notes = [
        reason,
        "The sources below were retrieved successfully and remain available for reference.",
    ]
    now = datetime.now(UTC)
    stay = resolve_stay_parameters(
        days=requirements.duration_days,
        start_date=requirements.travel_dates.start_date if requirements.travel_dates else None,
        end_date=requirements.travel_dates.end_date if requirements.travel_dates else None,
        explicit_nights=requirements.duration_nights,
        travellers=requirements.travellers,
        explicit_rooms=requirements.rooms,
    )
    _, tier_summaries, rec_tier, tier_reason = classify_and_summarize_tiers(
        [],
        areas=[],
        requirements=requirements,
        stay=stay,
    )
    scope = resolve_destination_scope(
        destination,
        confirmed_destinations=requirements.confirmed_destinations,
        scope_mode=requirements.destination_scope_mode,
    )
    content = ResearchContent(
        destination=destination,
        overview=(
            f"We gathered source material for {destination}, but could not assemble the "
            "personalized summary right now. Review the sources below, or run the research "
            "again for a complete guide."
        ),
        highlights=[],
        insights=[],
        attractions=[],
        local_experiences=[],
        restaurants=[],
        day_trips=[],
        transportation=Transportation(
            overview=(
                "Transportation guidance could not be assembled from the retrieved sources yet."
            )
        ),
        accommodation=Accommodation(
            overview=(
                "Accommodation guidance could not be assembled from the retrieved sources yet."
            ),
            tiers=tier_summaries,
            recommended_tier=rec_tier,
            tier_recommendation_reason=tier_reason,
        ),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(
            completeness_status=BudgetCompleteness.INCOMPLETE,
            budget_fit=BudgetFitStatus.INSUFFICIENT_EVIDENCE,
            budget_fit_explanation=(
                "Budget estimates are not available until research synthesis completes."
            ),
            nights=stay.nights,
            rooms=stay.rooms,
            travellers=stay.travellers,
            assumptions=stay.assumptions,
            notes=["Budget estimates are not available until the summary is generated."],
        ),
        sources=sources,
        destination_image=ImageMetadataSchema(
            image_search_url=BookingLinkBuilder.google_images_search_url(
                destination, category="travel"
            )
        ),
        synthesis_status=SynthesisStatus.INCOMPLETE,
        completeness_status=ResearchCompletenessStatus.PARTIAL
        if sources
        else ResearchCompletenessStatus.FAILED,
        research_notes=notes[:8],
        last_researched_at=now,
        destination_hierarchy=scope.primary,
        confirmed_destinations=[
            loc.name
            for loc in scope.confirmed_locations
            if loc.location_type in ("city", "locality", "venue")
        ],
        suggested_destinations=scope.suggested_locations,
        requires_destination_specificity=scope.requires_specificity,
        specificity_message=scope.specificity_message,
        destination_scope_mode=scope.scope_mode,
    )
    statuses = compute_category_statuses(content, now=now)
    return content.model_copy(
        update={
            "category_statuses": statuses,
            "category_snapshots": build_all_category_snapshots(requirements),
        }
    )


def _filter_ids(source_ids: list[str], valid_ids: set[str]) -> list[str]:
    filtered: list[str] = []
    for source_id in source_ids:
        if source_id in valid_ids and source_id not in filtered:
            filtered.append(source_id)
    return filtered[:4]


def _apply_source_usage(draft: ResearchDraft, sources: list[ResearchSource]) -> None:
    usage = {item.source_id: item for item in draft.source_usage}
    section_by_source: dict[str, str] = {}
    for section, source_ids in (
        (
            "attractions",
            [item for attraction in draft.attractions for item in attraction.source_ids],
        ),
        (
            "local_experiences",
            [item for experience in draft.local_experiences for item in experience.source_ids],
        ),
        (
            "restaurants",
            [item for rest in draft.restaurants for item in rest.source_ids],
        ),
        (
            "day_trips",
            [item for dt_opt in draft.day_trips for item in dt_opt.source_ids],
        ),
        (
            "transportation",
            [
                *[item for option in draft.transportation.options for item in option.source_ids],
                *[item for route in draft.transportation.routes for item in route.source_ids],
                *[item for tr in draft.transportation.transfers for item in tr.source_ids],
            ],
        ),
        (
            "accommodation",
            [
                *[item for area in draft.accommodation.areas for item in area.source_ids],
                *[item for hotel in draft.accommodation.hotels for item in hotel.source_ids],
            ],
        ),
        ("practical_info", draft.practical_info.source_ids),
    ):
        for source_id in source_ids:
            section_by_source.setdefault(source_id, section)

    for source in sources:
        item = usage.get(source.id)
        if item is not None:
            source.category = item.category
            source.section = item.section or section_by_source.get(source.id, "general")
        elif source.id in section_by_source:
            source.section = section_by_source[source.id]


def _assemble_budget(
    draft: BudgetDraft,
    requirements: TripRequirements,
    *,
    has_cost_evidence: bool,
    hotels: list[HotelOption] = (),  # type: ignore[assignment]
    routes: list[TransportRouteOption] = (),  # type: ignore[assignment]
    fx_rates: FXRateTable | None = None,
) -> tuple[BudgetEstimate, str | None]:
    stated: StatedBudget | None = None
    if (
        requirements.budget is not None
        and requirements.budget.amount is not None
        and requirements.budget.currency is not None
    ):
        stated = StatedBudget(
            amount=requirements.budget.amount,
            currency=requirements.budget.currency,
            basis=(
                requirements.budget.basis.value if requirements.budget.basis is not None else None
            ),
        )

    stay = resolve_stay_parameters(
        days=requirements.duration_days,
        start_date=requirements.travel_dates.start_date if requirements.travel_dates else None,
        end_date=requirements.travel_dates.end_date if requirements.travel_dates else None,
        explicit_nights=requirements.duration_nights,
        travellers=requirements.travellers,
        explicit_rooms=requirements.rooms,
    )
    days = stay.days
    travellers = stay.travellers
    primary_currency = (
        (stated.currency if stated else None)
        or draft.currency
        or next((b.currency for b in draft.breakdown if b.currency), None)
        or next((h.currency for h in hotels if h.currency), None)
        or next((r.price_currency for r in routes if r.price_currency), None)
    )

    notes: list[str] = []
    notes.extend(_budget_consistency_notes(draft, stay=stay))

    raw_breakdown_dicts = [
        {**b.model_dump(mode="python"), "currency": b.currency or draft.currency}
        for b in draft.breakdown
    ]
    normalized_items, selection_notes, _ = reconcile_macro_budget_items(
        stay=stay,
        primary_currency=primary_currency,
        raw_breakdown=raw_breakdown_dicts,
        hotels=[h.model_dump(mode="python") for h in hotels],
        routes=[r.model_dump(mode="python") for r in routes],
        skip_activities=False,
        allow_routes_without_origin=True,
        departure_location=requirements.departure_location,
        fx_rates=fx_rates,
    )

    require_accommodation = (
        stay.days > 1
        or (requirements.duration_nights or 0) >= 1
        or bool(requirements.accommodation_preference)
        or any(h.is_selected for h in hotels)
    )
    analysis = (
        BudgetAggregationService.aggregate(
            line_items=normalized_items,
            primary_currency=primary_currency or "USD",
            budget_limit=stated.amount if stated else None,
            budget_basis=stated.basis if stated else None,
            days=days,
            travellers=travellers,
            require_accommodation=require_accommodation,
            require_arrival_transport=bool(requirements.departure_location),
            fx_rates=fx_rates,
        )
        if normalized_items and primary_currency
        else None
    )

    reconciled_breakdown: list[BudgetBreakdownItem] = []
    if analysis is not None:
        for b_cat in analysis.breakdown:
            try:
                b_scope = PriceScope(b_cat.scope)
            except ValueError:
                b_scope = PriceScope.UNKNOWN if b_cat.is_missing else PriceScope.FIXED_TOTAL
            reconciled_breakdown.append(
                BudgetBreakdownItem(
                    category=b_cat.category,
                    amount=round(b_cat.amount, 2) if not b_cat.is_missing else None,
                    currency=b_cat.currency,
                    scope=b_scope,
                    is_missing=b_cat.is_missing,
                    note=b_cat.note,
                    pricing_basis=b_cat.pricing_basis,
                    unit_amount=(
                        round(b_cat.unit_amount, 2) if b_cat.unit_amount is not None else None
                    ),
                    nights=b_cat.nights,
                    rooms=b_cat.rooms,
                    travellers=b_cat.travellers,
                    price_source=b_cat.price_source,
                    calculation_label=b_cat.calculation_label,
                    assumption_note=b_cat.assumption_note,
                    original_amount=b_cat.original_amount,
                    original_currency=b_cat.original_currency,
                    converted_amount=b_cat.converted_amount,
                    fx_rate=b_cat.fx_rate,
                    fx_rate_date=b_cat.fx_rate_date,
                    fx_provider=b_cat.fx_provider,
                    conversion_status=b_cat.conversion_status,
                    source_ids=list(b_cat.source_ids),
                    source_url=b_cat.source_url,
                )
            )
    elif normalized_items:
        for item in normalized_items:
            reconciled_breakdown.append(
                BudgetBreakdownItem(
                    category=item.label,
                    amount=round(item.total_amount, 2)
                    if not item.is_missing and item.total_amount is not None
                    else None,
                    currency=primary_currency or item.currency,
                    scope=PriceScope.UNKNOWN if item.is_missing else PriceScope.FIXED_TOTAL,
                    is_missing=item.is_missing,
                    note=item.note,
                    pricing_basis=item.pricing_basis,
                    unit_amount=item.unit_amount,
                    nights=item.nights,
                    rooms=item.rooms,
                    travellers=item.travellers,
                    price_source=item.price_source,
                    calculation_label=item.calculation_label,
                    assumption_note=item.assumption_note,
                    source_ids=list(item.source_ids),
                    source_url=item.source_url,
                )
            )

    has_priced_items = any(not i.is_missing and i.amount is not None for i in reconciled_breakdown)
    effective_total: float | None = (
        analysis.total_cost if analysis is not None and has_priced_items else None
    )
    effective_per_person: float | None = (
        round(effective_total / travellers, 2)
        if effective_total is not None and travellers > 0
        else None
    )

    within_budget: bool | None = analysis.is_within_budget if analysis else None
    completeness = (
        BudgetCompleteness(analysis.completeness_status)
        if analysis is not None
        else BudgetCompleteness.INCOMPLETE
    )
    missing_categories = (
        list(analysis.missing_categories)
        if analysis is not None
        else [item.category for item in reconciled_breakdown if item.is_missing]
    )
    remaining_budget: float | None = analysis.remaining_budget if analysis else None
    unconverted = analysis.unconverted_currencies if analysis else {}
    unconverted_cats = list(analysis.unconverted_categories) if analysis else []
    has_stale_fx = bool(analysis.has_stale_fx) if analysis else False

    shortfall: float | None = None
    if effective_total is None or not has_priced_items:
        fit_status = BudgetFitStatus.INSUFFICIENT_EVIDENCE
    elif analysis is not None:
        if analysis.budget_fit_status == "over_budget" and stated is not None:
            fit_status = BudgetFitStatus.OVER_BUDGET
            allowed_limit = stated.amount * (travellers if stated.basis == "per_person" else 1)
            shortfall = max(0.0, round(effective_total - allowed_limit, 2))
        elif analysis.budget_fit_status == "conversion_unavailable":
            fit_status = BudgetFitStatus.CONVERSION_UNAVAILABLE
        elif analysis.budget_fit_status == "stale_fx":
            fit_status = BudgetFitStatus.STALE_FX
        elif analysis.budget_fit_status == "incomplete_estimate":
            fit_status = BudgetFitStatus.INCOMPLETE_ESTIMATE
        elif analysis.budget_fit_status == "within_budget":
            if stated is not None:
                allowed_limit = stated.amount * (travellers if stated.basis == "per_person" else 1)
                fit_status = (
                    BudgetFitStatus.NEAR_BUDGET
                    if allowed_limit > 0 and (effective_total / allowed_limit) >= 0.90
                    else BudgetFitStatus.WITHIN_BUDGET
                )
            else:
                fit_status = BudgetFitStatus.WITHIN_BUDGET
        elif analysis.budget_fit_status == "estimated_within_budget":
            if stated is not None:
                allowed_limit = stated.amount * (travellers if stated.basis == "per_person" else 1)
                fit_status = (
                    BudgetFitStatus.NEAR_BUDGET
                    if allowed_limit > 0 and (effective_total / allowed_limit) >= 0.90
                    else BudgetFitStatus.ESTIMATED_WITHIN_BUDGET
                )
            else:
                fit_status = BudgetFitStatus.ESTIMATED_WITHIN_BUDGET
        else:
            fit_status = BudgetFitStatus.INCOMPLETE_ESTIMATE
    else:
        fit_status = BudgetFitStatus.INSUFFICIENT_EVIDENCE

    if unconverted:
        notes.append(
            "Currency conversion was not available for foreign amounts "
            f"({', '.join(sorted(unconverted))}); unconverted categories remain excluded from "
            "the trip-currency total."
        )

    if effective_total is None and draft.breakdown:
        notes.append(
            "A total estimate could not be verified from the retrieved sources. "
            "Review the category estimates and confirm current prices."
        )

    if not has_cost_evidence and _has_budget_figures(draft):
        notes.append(
            "Price figures could not be matched to retrieved cost sources, so treat "
            "them as rough estimates and confirm current prices before booking."
        )

    combined = [*notes, *draft.notes]
    deduped = list(dict.fromkeys(note.strip() for note in combined if note.strip()))
    budget_payload = draft.model_dump()
    budget_payload["currency"] = primary_currency
    budget_payload["total_estimate"] = effective_total
    budget_payload["per_person_estimate"] = effective_per_person
    budget_payload["breakdown"] = [item.model_dump() for item in reconciled_breakdown]
    budget_payload["notes"] = deduped[:8]

    acc_item = next(
        (
            item
            for item in reconciled_breakdown
            if classify_budget_category(item.category) == CanonicalBudgetCategory.ACCOMMODATION
            and not item.is_missing
            and item.amount is not None
        ),
        None,
    )
    acc_estimate = acc_item.amount if acc_item else None

    suggestions = list(analysis.suggestions[:6]) if analysis else []
    if fit_status == BudgetFitStatus.OVER_BUDGET and not suggestions:
        suggestions = [
            "Consider Budget-tier stays or neighborhoods slightly outside the city center.",
            "Adjust paid tours or intercity transport options to bring the total within budget.",
        ]
    fit_explanation = analysis.explanation[:500] if analysis and analysis.explanation else None
    assumptions = list(
        dict.fromkeys([*(analysis.assumptions if analysis else []), *stay.assumptions])
    )[:8]

    selection_note = " ".join(selection_notes)[:400] if selection_notes else None
    return (
        BudgetEstimate(
            **budget_payload,
            stated_budget=stated,
            within_budget=within_budget,
            completeness_status=completeness,
            missing_categories=missing_categories,
            remaining_budget=remaining_budget,
            shortfall_amount=shortfall,
            accommodation_estimate=acc_estimate,
            accommodation_estimate_min=acc_estimate,
            accommodation_estimate_max=acc_estimate,
            budget_fit=fit_status,
            budget_fit_explanation=fit_explanation,
            adjustment_suggestions=suggestions,
            assumptions=assumptions,
            nights=stay.nights,
            rooms=stay.rooms,
            travellers=stay.travellers,
            unconverted_currencies=unconverted,
            verified_subtotal=analysis.verified_subtotal if analysis else None,
            estimated_subtotal=analysis.estimated_subtotal if analysis else None,
            unpriced_categories=missing_categories,
            unconverted_categories=unconverted_cats,
            has_stale_fx=has_stale_fx,
            fx_disclaimer=analysis.fx_disclaimer if analysis else None,
            fx_rates_used=list(analysis.fx_rates_used) if analysis else [],
        ),
        selection_note,
    )


def _non_accommodation_summary(
    budget: BudgetEstimate,
    requirements: TripRequirements,
) -> tuple[float, bool]:
    other_total = round(
        sum(
            item.amount or 0.0
            for item in budget.breakdown
            if not item.is_missing
            and item.amount is not None
            and classify_budget_category(item.category) != CanonicalBudgetCategory.ACCOMMODATION
        ),
        2,
    )
    missing_set = set(budget.missing_categories or [])
    has_food = "Food & Dining" not in missing_set and any(
        classify_budget_category(i.category) == CanonicalBudgetCategory.FOOD and not i.is_missing
        for i in budget.breakdown
    )
    has_arrival = (not requirements.departure_location) or (
        "Flights & Rail" not in missing_set
        and any(
            classify_budget_category(i.category) == CanonicalBudgetCategory.FLIGHTS
            and not i.is_missing
            for i in budget.breakdown
        )
    )
    return other_total, (has_food and has_arrival)


def _attach_accommodation_range_to_budget(
    budget: BudgetEstimate,
    *,
    hotels: list[HotelOption],
    tiers: list[Any],
    recommended_tier: Any,
    fx_rates: FXRateTable | None = None,
) -> BudgetEstimate:
    target_curr = budget.currency

    def _to_target(val: float | None, curr: str | None) -> float | None:
        if val is None:
            return None
        if not target_curr or not curr or curr.upper() == target_curr.upper():
            return val
        if fx_rates is not None:
            conv = fx_rates.convert(val, curr, target_curr)
            if conv.converted_amount is not None:
                return float(conv.converted_amount)
        return None

    selected_hotel = next(
        (h for h in hotels if h.is_selected and h.total_stay_price is not None), None
    )
    if selected_hotel is not None:
        conv_stay = _to_target(selected_hotel.total_stay_price, selected_hotel.currency)
        conv_min = _to_target(
            selected_hotel.total_stay_price_min or selected_hotel.total_stay_price,
            selected_hotel.currency,
        )
        conv_max = _to_target(
            selected_hotel.total_stay_price_max or selected_hotel.total_stay_price,
            selected_hotel.currency,
        )
        if conv_stay is not None:
            return budget.model_copy(
                update={
                    "accommodation_estimate": conv_stay,
                    "accommodation_estimate_min": conv_min or conv_stay,
                    "accommodation_estimate_max": conv_max or conv_stay,
                }
            )
    rec_summary = next((t for t in tiers if t.tier == recommended_tier), None)
    if rec_summary and rec_summary.total_stay_min is not None:
        stay_min = _to_target(rec_summary.total_stay_min, rec_summary.currency)
        stay_max = _to_target(
            rec_summary.total_stay_max or rec_summary.total_stay_min,
            rec_summary.currency,
        )
        if stay_min is not None:
            return budget.model_copy(
                update={
                    "accommodation_estimate": (budget.accommodation_estimate or stay_min),
                    "accommodation_estimate_min": stay_min,
                    "accommodation_estimate_max": stay_max or stay_min,
                }
            )
    return budget


def apply_booking_selection(
    content: ResearchContent,
    requirements: TripRequirements,
    *,
    hotel_id: str | None = None,
    route_id: str | None = None,
    fx_rates: FXRateTable | None = None,
) -> ResearchContent:
    """Update selected hotel/route flags and recompute reconciled research budget cleanly."""
    updated_hotels = [
        h.model_copy(
            update={"is_selected": (h.id == hotel_id) if hotel_id is not None else h.is_selected}
        )
        for h in content.accommodation.hotels
    ]
    updated_routes = [
        r.model_copy(
            update={"is_selected": (r.id == route_id) if route_id is not None else r.is_selected}
        )
        for r in content.transportation.routes
    ]
    draft_budget = BudgetDraft(
        currency=content.budget.currency,
        total_estimate=content.budget.total_estimate,
        per_person_estimate=content.budget.per_person_estimate,
        breakdown=[
            BudgetBreakdownItem(
                category=item.category,
                amount=item.amount,
                amount_min=item.amount_min,
                amount_max=item.amount_max,
                currency=item.currency,
                scope=item.scope,
                is_missing=item.is_missing,
                note=item.note,
                pricing_basis=item.pricing_basis,
                unit_amount=item.unit_amount,
                nights=item.nights,
                rooms=item.rooms,
                travellers=item.travellers,
                price_source=item.price_source,
                confidence_status=item.confidence_status,
                source_url=item.source_url,
                source_ids=list(item.source_ids),
                evidence_refs=list(item.evidence_refs),
                calculation_label=item.calculation_label,
                assumption_note=item.assumption_note,
                original_amount=item.original_amount,
                original_currency=item.original_currency,
                converted_amount=item.converted_amount,
                fx_rate=item.fx_rate,
                fx_rate_date=item.fx_rate_date,
                fx_provider=item.fx_provider,
                conversion_status=item.conversion_status,
                canonical_money=item.canonical_money,
            )
            for item in content.budget.breakdown
        ],
        notes=list(content.budget.notes),
    )
    recomputed_budget, selection_note = _assemble_budget(
        draft_budget,
        requirements,
        has_cost_evidence=True,
        hotels=updated_hotels,
        routes=updated_routes,
        fx_rates=fx_rates,
    )
    stay = resolve_stay_parameters(
        days=requirements.duration_days,
        start_date=requirements.travel_dates.start_date if requirements.travel_dates else None,
        end_date=requirements.travel_dates.end_date if requirements.travel_dates else None,
        explicit_nights=requirements.duration_nights,
        travellers=requirements.travellers,
        explicit_rooms=requirements.rooms,
    )
    other_total, core_other_ok = _non_accommodation_summary(recomputed_budget, requirements)
    tiered_hotels, tier_summaries, rec_tier, tier_reason = classify_and_summarize_tiers(
        updated_hotels,
        areas=content.accommodation.areas,
        requirements=requirements,
        stay=stay,
        other_expenses_total=other_total,
        core_other_complete=core_other_ok,
        fx_rates=fx_rates,
    )
    recomputed_budget = _attach_accommodation_range_to_budget(
        recomputed_budget,
        hotels=tiered_hotels,
        tiers=tier_summaries,
        recommended_tier=rec_tier,
        fx_rates=fx_rates,
    )
    return attach_research_evidence_refs(
        content.model_copy(
            update={
                "accommodation": content.accommodation.model_copy(
                    update={
                        "hotels": tiered_hotels,
                        "tiers": tier_summaries,
                        "recommended_tier": rec_tier,
                        "tier_recommendation_reason": tier_reason,
                    }
                ),
                "transportation": content.transportation.model_copy(
                    update={"routes": updated_routes}
                ),
                "budget": recomputed_budget,
                "booking_selection_note": selection_note,
            }
        )
    )


def _has_budget_figures(draft: BudgetDraft) -> bool:
    return bool(
        draft.total_estimate is not None
        or draft.per_person_estimate is not None
        or any(item.amount is not None for item in draft.breakdown)
    )


def _budget_consistency_notes(
    draft: BudgetDraft,
    *,
    stay: StayParameters,
) -> list[str]:
    """Flag internally inconsistent estimates after normalizing scoped line items."""
    notes: list[str] = []
    breakdown_total = 0.0
    for item in draft.breakdown:
        scope_val = item.scope.value if isinstance(item.scope, PriceScope) else str(item.scope)
        norm = normalize_line_item_amount(
            amount=item.amount,
            scope=scope_val,
            days=stay.days,
            nights=stay.nights,
            travellers=stay.travellers,
            rooms=stay.rooms,
        )
        if norm is not None:
            breakdown_total += norm
    if draft.total_estimate and breakdown_total > 0:
        difference = abs(draft.total_estimate - breakdown_total)
        if difference / max(draft.total_estimate, breakdown_total) > 0.25:
            notes.append(
                "The estimated total differs from the sum of the category estimates, "
                "so treat the overall figure as approximate."
            )
    if draft.total_estimate and draft.per_person_estimate and stay.travellers > 0:
        expected = draft.per_person_estimate * stay.travellers
        difference = abs(draft.total_estimate - expected)
        if difference / max(draft.total_estimate, expected) > 0.25:
            notes.append(
                "The per-person and total estimates are not fully consistent; "
                "confirm the final cost before booking."
            )
    return notes


def _to_completeness(
    state: BookingCategoryState,
) -> ResearchCompletenessStatus:
    if state == BookingCategoryState.COMPLETED:
        return ResearchCompletenessStatus.COMPLETE
    if state == BookingCategoryState.PARTIAL:
        return ResearchCompletenessStatus.PARTIAL
    if state == BookingCategoryState.FAILED:
        return ResearchCompletenessStatus.FAILED
    return ResearchCompletenessStatus.NOT_APPLICABLE


def compute_category_statuses(
    content: ResearchContent, *, now: datetime | None = None
) -> list[CategoryResearchStatus]:
    """Compute normalized status + completeness entries for every user research category."""
    stamp = now or content.last_researched_at or datetime.now(UTC)
    existing_map = {item.category: item for item in content.category_statuses}

    has_insights = bool(content.overview.strip()) and (
        bool(content.highlights) or bool(content.insights)
    )
    insights_state = (
        BookingCategoryState.COMPLETED
        if has_insights
        else (
            BookingCategoryState.PARTIAL
            if bool(content.overview.strip())
            and content.synthesis_status == SynthesisStatus.COMPLETE
            else BookingCategoryState.FAILED
        )
    )
    insights_status = CategoryResearchStatus(
        category="insights",
        status=insights_state,
        completeness=_to_completeness(insights_state),
        message=(
            None
            if insights_state == BookingCategoryState.COMPLETED
            else "Destination highlights are sparse; retry Overview to refresh insights."
        ),
        option_count=len(content.insights) + len(content.highlights),
        last_researched_at=stamp,
        retryable=True,
    )

    attraction_count = len(content.attractions)
    if attraction_count >= 3:
        att_state = BookingCategoryState.COMPLETED
        att_msg = None
    elif attraction_count >= 1:
        att_state = BookingCategoryState.PARTIAL
        att_msg = (
            f"Found {attraction_count} attraction(s); retry Attractions to discover more options."
        )
    else:
        att_state = BookingCategoryState.FAILED
        att_msg = (
            "No verified attractions were found for this destination. "
            "Retry Attractions to search again."
        )
    attractions_status = CategoryResearchStatus(
        category="attractions",
        status=att_state,
        completeness=_to_completeness(att_state),
        message=att_msg,
        option_count=attraction_count,
        last_researched_at=stamp,
        retryable=True,
    )

    acc_existing = existing_map.get("accommodation")
    hotel_count = len(content.accommodation.hotels)
    area_count = len(content.accommodation.areas)
    if acc_existing is not None:
        acc_status = acc_existing.model_copy(
            update={
                "completeness": _to_completeness(acc_existing.status),
                "retryable": True,
                "last_researched_at": acc_existing.last_researched_at or stamp,
            }
        )
    else:
        acc_state = (
            BookingCategoryState.COMPLETED
            if hotel_count >= 1
            else (BookingCategoryState.PARTIAL if area_count >= 1 else BookingCategoryState.FAILED)
        )
        acc_status = CategoryResearchStatus(
            category="accommodation",
            status=acc_state,
            completeness=_to_completeness(acc_state),
            message=None if hotel_count >= 1 else "No hotel options compared yet.",
            option_count=hotel_count or area_count,
            last_researched_at=stamp,
            retryable=True,
        )

    fl_existing = existing_map.get("flights")
    tr_existing = existing_map.get("trains")
    xf_existing = existing_map.get("transfers")
    route_count = len(content.transportation.routes)
    transfer_count = len(content.transportation.transfers)
    option_count = len(content.transportation.options)
    has_supported_route = any(
        r.route_support_status == RouteSupportStatus.SUPPORTED
        for r in content.transportation.routes
    )
    has_sourced_transfer = any(bool(t.source_ids) for t in content.transportation.transfers)
    if has_supported_route or has_sourced_transfer:
        trans_state = BookingCategoryState.COMPLETED
        trans_msg = None
    elif (route_count > 0 or transfer_count > 0 or option_count > 0) and (
        content.synthesis_status == SynthesisStatus.COMPLETE
    ):
        trans_state = BookingCategoryState.PARTIAL
        trans_msg = (
            "Feasibility checked; specific transport schedules and fares could not be verified."
        )
    else:
        trans_state = BookingCategoryState.FAILED
        trans_msg = "Transportation routes could not be verified yet."
    transportation_status = CategoryResearchStatus(
        category="transportation",
        status=trans_state,
        completeness=_to_completeness(trans_state),
        message=trans_msg,
        option_count=route_count + transfer_count + option_count,
        last_researched_at=stamp,
        retryable=True,
    )

    practical_fields = (
        content.practical_info.visa,
        content.practical_info.safety,
        content.practical_info.health,
        content.practical_info.money,
        content.practical_info.connectivity,
        content.practical_info.local_customs,
        content.practical_info.best_time_to_visit,
        content.practical_info.packing,
    )
    populated_practical = sum(1 for val in practical_fields if val and val.strip())
    if populated_practical >= 3:
        prac_state = BookingCategoryState.COMPLETED
        prac_msg = None
    elif populated_practical >= 1:
        prac_state = BookingCategoryState.PARTIAL
        prac_msg = "Some practical travel tips are missing."
    else:
        prac_state = BookingCategoryState.FAILED
        prac_msg = "Practical travel guidance is incomplete."
    practical_status = CategoryResearchStatus(
        category="practical_info",
        status=prac_state,
        completeness=_to_completeness(prac_state),
        message=prac_msg,
        option_count=populated_practical,
        last_researched_at=stamp,
        retryable=True,
    )

    b_comp = content.budget.completeness_status
    has_figures = bool(
        content.budget.total_estimate is not None
        or any(not item.is_missing and item.amount is not None for item in content.budget.breakdown)
    )
    if b_comp == BudgetCompleteness.COMPLETE and has_figures:
        price_state = BookingCategoryState.COMPLETED
        price_msg = None
    elif has_figures:
        price_state = BookingCategoryState.PARTIAL
        missing_txt = ", ".join(content.budget.missing_categories[:3])
        price_msg = (
            f"Partial budget estimate (missing {missing_txt})."
            if missing_txt
            else "Partial cost breakdown; confirm missing items before booking."
        )
    else:
        price_state = BookingCategoryState.FAILED
        price_msg = "Budget estimates could not be calculated from available pricing."
    pricing_status = CategoryResearchStatus(
        category="pricing",
        status=price_state,
        completeness=_to_completeness(price_state),
        message=price_msg,
        option_count=sum(1 for item in content.budget.breakdown if not item.is_missing),
        last_researched_at=stamp,
        retryable=True,
    )

    verified_images = sum(
        1
        for meta in (
            content.destination_image,
            *[a.image for a in content.attractions],
            *[e.image for e in content.local_experiences],
            *[r.image for r in content.restaurants],
            *[d.image for d in content.day_trips],
            *[h.image for h in content.accommodation.hotels],
        )
        if meta is not None
        and meta.image_url is not None
        and validate_remote_image_url(meta.image_url) is not None
    )
    img_state = (
        BookingCategoryState.COMPLETED if verified_images >= 1 else BookingCategoryState.PARTIAL
    )
    images_status = CategoryResearchStatus(
        category="images",
        status=img_state,
        completeness=_to_completeness(img_state),
        message=(
            None
            if verified_images >= 1
            else "No verified photos loaded; discovery links remain available."
        ),
        option_count=verified_images,
        last_researched_at=stamp,
        retryable=True,
    )

    ordered: list[CategoryResearchStatus] = [
        insights_status,
        attractions_status,
        acc_status,
        transportation_status,
        practical_status,
        pricing_status,
        images_status,
    ]
    for sub in (fl_existing, tr_existing, xf_existing):
        if sub is not None:
            ordered.append(
                sub.model_copy(
                    update={
                        "completeness": _to_completeness(sub.status),
                        "retryable": True,
                        "last_researched_at": sub.last_researched_at or stamp,
                    }
                )
            )
    return ordered


def compute_overall_completeness(
    statuses: list[CategoryResearchStatus],
    *,
    synthesis_status: SynthesisStatus,
) -> ResearchCompletenessStatus:
    """Summarize overall research completeness across core user categories."""
    if synthesis_status == SynthesisStatus.INCOMPLETE:
        has_any_complete = any(
            item.status == BookingCategoryState.COMPLETED
            for item in statuses
            if item.category in {"insights", "attractions", "accommodation", "transportation"}
        )
        return (
            ResearchCompletenessStatus.PARTIAL
            if has_any_complete
            else ResearchCompletenessStatus.FAILED
        )

    core = {
        item.category: item
        for item in statuses
        if item.category
        in {
            "insights",
            "attractions",
            "accommodation",
            "transportation",
            "practical_info",
            "pricing",
        }
    }
    if not core:
        return ResearchCompletenessStatus.COMPLETE
    if any(
        item.status in {BookingCategoryState.FAILED, BookingCategoryState.PARTIAL}
        for item in core.values()
    ):
        return ResearchCompletenessStatus.PARTIAL
    return ResearchCompletenessStatus.COMPLETE


def merge_sources(
    existing: list[ResearchSource],
    new_sources: list[ResearchSource],
    *,
    max_sources: int = 40,
) -> tuple[list[ResearchSource], dict[str, str]]:
    """Merge new sources with existing sources cleanly, remapping new ``S#`` IDs."""
    merged: list[ResearchSource] = list(existing)
    by_url: dict[str, str] = {src.url: src.id for src in existing}
    existing_ids: set[str] = {src.id for src in existing}
    next_num = 1
    for src in existing:
        if src.id.startswith("S") and src.id[1:].isdigit():
            next_num = max(next_num, int(src.id[1:]) + 1)

    id_map: dict[str, str] = {}
    for src in new_sources:
        if src.url in by_url:
            id_map[src.id] = by_url[src.url]
            continue
        if len(merged) >= max_sources:
            id_map[src.id] = src.id
            continue
        if (
            src.id
            and src.id not in existing_ids
            and not (src.id.startswith("S") and src.id[1:].isdigit())
        ):
            assigned_id = src.id
        else:
            assigned_id = f"S{next_num}"
            next_num += 1
        existing_ids.add(assigned_id)
        by_url[src.url] = assigned_id
        id_map[src.id] = assigned_id
        merged.append(src.model_copy(update={"id": assigned_id}))
    return merged, id_map


def remap_content_source_ids(content: ResearchContent, id_map: dict[str, str]) -> ResearchContent:
    """Remap source_ids and EvidenceRef.source_id cleanly after source merging."""
    if not id_map:
        return content

    def _map_ids(ids: list[str]) -> list[str]:
        out: list[str] = []
        for sid in ids:
            mapped = id_map.get(sid, sid)
            if mapped not in out:
                out.append(mapped)
        return out

    def _map_refs(refs: list[EvidenceRef]) -> list[EvidenceRef]:
        return [
            r.model_copy(update={"source_id": id_map.get(r.source_id, r.source_id)})
            if r.source_id
            else r
            for r in refs
        ]

    return content.model_copy(
        update={
            "attractions": [
                a.model_copy(
                    update={
                        "source_ids": _map_ids(a.source_ids),
                        "evidence_refs": _map_refs(a.evidence_refs),
                    }
                )
                for a in content.attractions
            ],
            "local_experiences": [
                e.model_copy(
                    update={
                        "source_ids": _map_ids(e.source_ids),
                        "evidence_refs": _map_refs(e.evidence_refs),
                    }
                )
                for e in content.local_experiences
            ],
            "restaurants": [
                r.model_copy(
                    update={
                        "source_ids": _map_ids(r.source_ids),
                        "evidence_refs": _map_refs(r.evidence_refs),
                    }
                )
                for r in content.restaurants
            ],
            "day_trips": [
                d.model_copy(
                    update={
                        "source_ids": _map_ids(d.source_ids),
                        "evidence_refs": _map_refs(d.evidence_refs),
                    }
                )
                for d in content.day_trips
            ],
            "transportation": content.transportation.model_copy(
                update={
                    "options": [
                        o.model_copy(
                            update={
                                "source_ids": _map_ids(o.source_ids),
                                "evidence_refs": _map_refs(o.evidence_refs),
                            }
                        )
                        for o in content.transportation.options
                    ],
                    "routes": [
                        r.model_copy(
                            update={
                                "source_ids": _map_ids(r.source_ids),
                                "evidence_refs": _map_refs(r.evidence_refs),
                            }
                        )
                        for r in content.transportation.routes
                    ],
                    "transfers": [
                        t.model_copy(
                            update={
                                "source_ids": _map_ids(t.source_ids),
                                "evidence_refs": _map_refs(t.evidence_refs),
                            }
                        )
                        for t in content.transportation.transfers
                    ],
                }
            ),
            "accommodation": content.accommodation.model_copy(
                update={
                    "areas": [
                        a.model_copy(
                            update={
                                "source_ids": _map_ids(a.source_ids),
                                "evidence_refs": _map_refs(a.evidence_refs),
                            }
                        )
                        for a in content.accommodation.areas
                    ],
                    "hotels": [
                        h.model_copy(
                            update={
                                "source_ids": _map_ids(h.source_ids),
                                "evidence_refs": _map_refs(h.evidence_refs),
                            }
                        )
                        for h in content.accommodation.hotels
                    ],
                }
            ),
            "practical_info": content.practical_info.model_copy(
                update={
                    "source_ids": _map_ids(content.practical_info.source_ids),
                    "evidence_refs": _map_refs(content.practical_info.evidence_refs),
                }
            ),
            "budget": content.budget.model_copy(
                update={
                    "breakdown": [
                        b.model_copy(
                            update={
                                "source_ids": _map_ids(b.source_ids),
                                "evidence_refs": _map_refs(b.evidence_refs),
                            }
                        )
                        for b in content.budget.breakdown
                    ]
                }
            ),
            "evidence_refs": _map_refs(content.evidence_refs),
        }
    )


def attach_research_evidence_refs(
    content: ResearchContent,
    *,
    evidence: list[dict[str, Any]] | None = None,
    source_usage: list[SourceUsage] | None = None,
) -> ResearchContent:
    """Attach and validate claim-level EvidenceRefs across all research sections."""
    ev_source_map: dict[str, EvidenceSource] = {}
    enriched_sources: list[ResearchSource] = []
    for src in content.sources:
        canon = coerce_evidence_source(src)
        if canon is not None:
            ev_source_map[src.id] = canon.model_copy(update={"id": src.id})
            enriched_sources.append(
                src.model_copy(
                    update={
                        "publisher": src.publisher or canon.publisher,
                        "source_type": canon.source_type
                        if src.source_type.value == "unknown"
                        else src.source_type,
                        "trust_level": canon.trust_level
                        if src.trust_level.value == "unverified"
                        else src.trust_level,
                        "published_at": src.published_at or canon.published_at,
                        "content_hash": src.content_hash or canon.content_hash,
                    }
                )
            )
        else:
            enriched_sources.append(src)

    url_map = {src.url: sid for sid, src in ev_source_map.items()}
    ev_by_sid = index_evidence_snippets(evidence)
    # Resolve snippets for synthetic/legacy IDs (e.g. "S1", "S2") or trailing-slash
    # URL variants by matching through canonical normalized evidence URLs.
    for sid, src in ev_source_map.items():
        norm_src_url = normalize_evidence_url(src.url)
        if not norm_src_url:
            continue
        url_map.setdefault(norm_src_url, sid)
        if sid not in ev_by_sid:
            canon_sid = canonical_source_id(norm_src_url)
            if canon_sid in ev_by_sid:
                ev_by_sid[sid] = ev_by_sid[canon_sid]

    attractions = [
        a.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=a.name,
                    source_ids=resolve_valid_source_ids(
                        a.source_ids, a.source_urls, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(a.price_amount is not None or a.price_note),
                    price_text=a.price_note,
                    price_is_estimated=a.confidence_status != DataConfidence.VERIFIED,
                    opening_hours=a.opening_hours,
                    has_location=bool(a.address or a.location or a.latitude is not None),
                    location_text=a.address or a.location,
                    coordinate_source=a.coordinate_source,
                )
            }
        )
        for a in content.attractions
    ]
    experiences = [
        e.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=e.name,
                    source_ids=resolve_valid_source_ids(
                        e.source_ids, e.source_urls, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(e.price_amount is not None or e.price_note),
                    price_text=e.price_note,
                    price_is_estimated=e.confidence_status != DataConfidence.VERIFIED,
                    has_location=bool(e.address or e.location or e.latitude is not None),
                    location_text=e.address or e.location,
                    coordinate_source=e.coordinate_source,
                )
            }
        )
        for e in content.local_experiences
    ]
    restaurants = [
        r.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=r.name,
                    source_ids=resolve_valid_source_ids(
                        r.source_ids, r.source_urls, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(r.price_amount is not None or r.price_note),
                    price_text=r.price_note,
                    price_is_estimated=r.confidence_status != DataConfidence.VERIFIED,
                    opening_hours=r.opening_hours,
                    has_location=bool(r.address or r.area or r.latitude is not None),
                    location_text=r.address or r.area,
                    coordinate_source=r.coordinate_source,
                    primary_claim_type=EvidenceClaimType.RECOMMENDATION,
                )
            }
        )
        for r in content.restaurants
    ]
    day_trips = [
        d.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=d.name,
                    source_ids=resolve_valid_source_ids(
                        d.source_ids, None, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(d.price_amount is not None or d.price_note),
                    price_text=d.price_note,
                    price_is_estimated=d.confidence_status != DataConfidence.VERIFIED,
                    has_location=bool(d.address or d.region or d.latitude is not None),
                    location_text=d.address or d.region,
                    coordinate_source=d.coordinate_source,
                )
            }
        )
        for d in content.day_trips
    ]
    options = [
        o.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=o.mode,
                    source_ids=resolve_valid_source_ids(
                        o.source_ids, None, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(o.cost_estimate),
                    price_text=o.cost_estimate,
                    price_is_estimated=True,
                    primary_claim_type=EvidenceClaimType.TRANSPORT_ROUTE,
                )
            }
        )
        for o in content.transportation.options
    ]
    routes = [
        r.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=(
                        f"{r.mode} {r.departure_location or ''} -> {r.arrival_location or ''}"
                    ).strip(),
                    source_ids=resolve_valid_source_ids(
                        r.source_ids, r.source_urls, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(r.price_amount is not None or r.price_note),
                    price_text=r.price_note,
                    price_is_estimated=r.price_status != BookingPriceStatus.VERIFIED_OFFER,
                    price_is_unavailable=r.price_status == BookingPriceStatus.UNAVAILABLE,
                    listing_url=r.listing_url,
                    url_map=url_map,
                    primary_claim_type=EvidenceClaimType.TRANSPORT_ROUTE,
                )
            }
        )
        for r in content.transportation.routes
    ]
    transfers = [
        t.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=t.name,
                    source_ids=resolve_valid_source_ids(
                        t.source_ids, t.source_urls, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(t.price_amount is not None or t.price_note),
                    price_text=t.price_note,
                    price_is_estimated=bool(
                        t.is_approximate or t.price_status != BookingPriceStatus.VERIFIED_OFFER
                    ),
                    price_is_unavailable=t.price_status == BookingPriceStatus.UNAVAILABLE,
                    listing_url=getattr(t, "listing_url", None)
                    or next(
                        (
                            link.url
                            for link in t.booking_links
                            if link.link_type in {"direct_booking", "official_provider"}
                        ),
                        None,
                    ),
                    url_map=url_map,
                    primary_claim_type=EvidenceClaimType.TRANSPORT_ROUTE,
                )
            }
        )
        for t in content.transportation.transfers
    ]
    areas = [
        a.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=a.name,
                    source_ids=resolve_valid_source_ids(
                        a.source_ids, None, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(a.price_range),
                    price_text=a.price_range,
                    price_is_estimated=True,
                    primary_claim_type=EvidenceClaimType.ACCOMMODATION,
                )
            }
        )
        for a in content.accommodation.areas
    ]
    hotels = [
        h.model_copy(
            update={
                "evidence_refs": build_entity_evidence_refs(
                    entity_name=h.name,
                    source_ids=resolve_valid_source_ids(
                        h.source_ids, h.source_urls, source_map=ev_source_map, url_map=url_map
                    ),
                    source_map=ev_source_map,
                    evidence_by_sid=ev_by_sid,
                    has_price=bool(
                        h.price_per_night is not None
                        or h.total_stay_price is not None
                        or h.price_note
                    ),
                    price_text=h.price_note,
                    price_is_estimated=(
                        h.price_status != BookingPriceStatus.VERIFIED_OFFER
                        and h.confidence_status != DataConfidence.VERIFIED
                    ),
                    price_is_unavailable=h.price_status == BookingPriceStatus.UNAVAILABLE,
                    has_location=bool(h.address or h.area or h.latitude is not None),
                    location_text=h.address or h.area,
                    coordinate_source=h.coordinate_source,
                    listing_url=h.listing_url,
                    url_map=url_map,
                    primary_claim_type=EvidenceClaimType.ACCOMMODATION,
                )
            }
        )
        for h in content.accommodation.hotels
    ]
    insights = [
        ins.model_copy(
            update={
                "source_ids": (
                    ins_sids := resolve_valid_source_ids(
                        ins.source_ids, None, source_map=ev_source_map, url_map=url_map
                    )
                ),
                "evidence_refs": (
                    build_entity_evidence_refs(
                        entity_name=ins.title,
                        source_ids=ins_sids,
                        source_map=ev_source_map,
                        evidence_by_sid=ev_by_sid,
                        primary_claim_type=EvidenceClaimType.FACT,
                    )
                    if ins_sids
                    else ins.evidence_refs
                ),
            }
        )
        for ins in content.insights
    ]
    practical_sids = resolve_valid_source_ids(
        content.practical_info.source_ids, None, source_map=ev_source_map, url_map=url_map, limit=6
    )
    practical_info = content.practical_info.model_copy(
        update={
            "evidence_refs": build_entity_evidence_refs(
                entity_name=f"{content.destination} Practical Info",
                source_ids=practical_sids,
                source_map=ev_source_map,
                evidence_by_sid=ev_by_sid,
                primary_claim_type=EvidenceClaimType.PRACTICAL_INFO,
            )
        }
    )

    budget_items: list[BudgetBreakdownItem] = []
    for item in content.budget.breakdown:
        item_sids = resolve_valid_source_ids(
            item.source_ids,
            [item.source_url] if item.source_url else None,
            source_map=ev_source_map,
            url_map=url_map,
        )
        is_converted = bool(
            item.original_currency and item.currency and item.original_currency != item.currency
        )
        if item.is_missing or item.amount is None:
            b_ref = EvidenceRef(
                claim_type=EvidenceClaimType.BUDGET_ESTIMATE,
                claim_key=item.category,
                claim_text=f"{item.category}: pricing unavailable",
                source_id=item_sids[0] if item_sids else None,
                status=EvidenceCoverageStatus.UNAVAILABLE,
                trust_level=ev_source_map[item_sids[0]].trust_level
                if item_sids
                else EvidenceTrustLevel.UNVERIFIED,
                note=item.note or "Pricing unavailable from retrieved sources.",
            )
        elif item_sids:
            src = ev_source_map[item_sids[0]]
            is_ver = (
                item.price_source == "verified"
                and not is_converted
                and item.conversion_status != "stale"
            )
            b_ref = EvidenceRef(
                claim_type=EvidenceClaimType.BUDGET_ESTIMATE,
                claim_key=item.category,
                claim_text=f"{item.category}: {item.currency or ''} {item.amount}".strip(),
                source_id=item_sids[0],
                status=EvidenceCoverageStatus.VERIFIED
                if is_ver
                else EvidenceCoverageStatus.ESTIMATED,
                trust_level=src.trust_level,
                retrieved_at=src.retrieved_at,
                published_at=src.published_at,
                note=item.calculation_label or item.assumption_note,
            )
        else:
            b_ref = EvidenceRef(
                claim_type=EvidenceClaimType.BUDGET_ESTIMATE,
                claim_key=item.category,
                claim_text=f"{item.category}: {item.currency or ''} {item.amount}".strip(),
                source_id=None,
                status=EvidenceCoverageStatus.ESTIMATED
                if item.price_source == "research_estimate"
                else EvidenceCoverageStatus.UNVERIFIED,
                trust_level=EvidenceTrustLevel.UNVERIFIED,
                note=item.note or "No direct cost source matched; treat as indicative estimate.",
            )
        budget_items.append(
            item.model_copy(
                update={
                    "source_ids": item_sids,
                    "source_url": ev_source_map[item_sids[0]].url if item_sids else item.source_url,
                    "evidence_refs": validate_evidence_refs([b_ref], source_map=ev_source_map),
                }
            )
        )

    usage_refs: list[EvidenceRef] = list(content.evidence_refs)
    if source_usage:
        usage_refs = [
            EvidenceRef(
                claim_type=EvidenceClaimType.FACT,
                claim_key=u.section[:120],
                claim_text=(
                    ev_source_map[u.source_id].title[:300]
                    if u.source_id in ev_source_map
                    else u.section[:300]
                ),
                source_id=u.source_id,
                status=EvidenceCoverageStatus.VERIFIED
                if u.source_id in ev_source_map
                else EvidenceCoverageStatus.UNVERIFIED,
            )
            for u in source_usage
        ]
    validated_top_refs = validate_evidence_refs(usage_refs, source_map=ev_source_map, limit=30)

    return content.model_copy(
        update={
            "sources": enriched_sources,
            "insights": insights,
            "attractions": attractions,
            "local_experiences": experiences,
            "restaurants": restaurants,
            "day_trips": day_trips,
            "transportation": content.transportation.model_copy(
                update={"options": options, "routes": routes, "transfers": transfers}
            ),
            "accommodation": content.accommodation.model_copy(
                update={"areas": areas, "hotels": hotels}
            ),
            "practical_info": practical_info,
            "budget": content.budget.model_copy(update={"breakdown": budget_items}),
            "evidence_refs": validated_top_refs,
        }
    )


def recompute_pricing_only(
    content: ResearchContent,
    requirements: TripRequirements,
    *,
    now: datetime | None = None,
    fx_rates: FXRateTable | None = None,
) -> ResearchContent:
    """Re-run shared budget assembly cleanly without fabrication."""
    stamp = now or datetime.now(UTC)
    recomputed = apply_booking_selection(content, requirements, fx_rates=fx_rates)
    recomputed = attach_research_evidence_refs(recomputed)
    snapshots = dict(recomputed.category_snapshots or {})
    snapshots["pricing"] = extract_category_snapshot(requirements, "pricing")
    temp = recomputed.model_copy(
        update={
            "last_researched_at": stamp,
            "category_snapshots": snapshots,
        }
    )
    statuses = compute_category_statuses(temp, now=stamp)
    return temp.model_copy(
        update={
            "category_statuses": statuses,
            "completeness_status": compute_overall_completeness(
                statuses, synthesis_status=temp.synthesis_status
            ),
        }
    )


__all__ = [
    "apply_booking_selection",
    "assemble_research",
    "attach_research_evidence_refs",
    "build_incomplete_research",
    "compute_category_statuses",
    "compute_overall_completeness",
    "merge_sources",
    "recompute_pricing_only",
    "remap_content_source_ids",
]
