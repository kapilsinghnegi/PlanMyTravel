"""Shared, strictly allowlisted trip snapshot assembly for PDF export and read-only sharing."""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from typing import Any

from pydantic import ValidationError

from planmytravel.core.exceptions import ItineraryNotFoundError
from planmytravel.models.booking import TripBooking
from planmytravel.models.itinerary import Itinerary, ItineraryStatus
from planmytravel.models.research import ResearchResult
from planmytravel.models.trip import Trip
from planmytravel.planning.booking import classify_external_link_url, sanitize_external_url
from planmytravel.planning.evidence import (
    build_booking_evidence_refs,
    build_source_lookup,
    coerce_evidence_source,
    validate_evidence_refs,
)
from planmytravel.planning.geo.hierarchy import resolve_destination_scope, sanitize_coordinates
from planmytravel.planning.money import FXRateTable
from planmytravel.repositories.bookings import TripBookingRepository
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.research import ResearchResultRepository
from planmytravel.schemas.evidence import (
    EvidenceClaimType,
    EvidenceCoverageStatus,
    EvidenceRef,
    EvidenceSource,
    EvidenceTrustLevel,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    RESEARCH_PRICING_DISCLAIMER,
    BookingPriceStatus,
    BudgetCompleteness,
    BudgetFitStatus,
    DataConfidence,
    PriceScope,
    ResearchContent,
    StatedBudget,
    VerificationStatus,
)
from planmytravel.schemas.sharing import (
    SharedAccommodation,
    SharedAccommodationTier,
    SharedBookingItem,
    SharedBookingReadinessSummary,
    SharedBudgetBreakdownItem,
    SharedExternalLink,
    SharedHotelOption,
    SharedItinerary,
    SharedItineraryActivity,
    SharedItineraryBudgetSummary,
    SharedItineraryDay,
    SharedPracticalInfo,
    SharedResearchBudgetSummary,
    SharedSource,
    SharedTripOverview,
    SharedTripResponse,
)
from planmytravel.services.booking_readiness import BookingReadinessService
from planmytravel.services.price_freshness import effective_booking_price_status

logger = logging.getLogger(__name__)


def _derive_display_name(req: TripRequirements) -> str:
    dep = (req.departure_location or "").strip()
    dest = (req.destination or "").strip()
    if dep and dest:
        return f"{dep} to {dest}"
    if dest:
        return dest
    if dep:
        return f"Trip from {dep}"
    return "Untitled Trip"


def _parse_requirements(trip: Trip) -> TripRequirements:
    raw = getattr(trip, "requirements", None) or {}
    try:
        return TripRequirements.model_validate(raw)
    except ValidationError:
        return TripRequirements()


def _parse_research_content(record: ResearchResult | None) -> ResearchContent | None:
    if record is None or not isinstance(record.result, dict):
        return None
    normalized_sources: list[dict[str, Any]] = []
    for raw_src in record.sources or []:
        canon = coerce_evidence_source(raw_src)
        if canon is None:
            continue
        normalized_sources.append(
            {
                "id": canon.id,
                "title": canon.title,
                "url": canon.url,
                "publisher": canon.publisher,
                "domain": canon.domain,
                "category": canon.category or "other",
                "source_type": canon.source_type,
                "trust_level": canon.trust_level,
                "confidence": canon.confidence,
                "verification": "verified" if canon.verification == "verified" else "unverified",
                "retrieved_at": canon.retrieved_at or record.updated_at or record.created_at,
                "published_at": canon.published_at,
                "section": (
                    str(raw_src.get("section") or "general")
                    if isinstance(raw_src, dict)
                    else "general"
                ),
                "content_hash": canon.content_hash,
            }
        )
    payload = {**record.result, "sources": normalized_sources}
    payload.setdefault("schema_version", record.schema_version)
    try:
        return ResearchContent.model_validate(payload)
    except ValidationError:
        logger.warning("Stored research result failed validation during snapshot assembly")
        return None


def _coerce_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _coerce_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _coerce_scope(value: Any) -> PriceScope:
    if isinstance(value, PriceScope):
        return value
    if isinstance(value, str):
        try:
            return PriceScope(value)
        except ValueError:
            return PriceScope.UNKNOWN
    return PriceScope.ONE_TIME


def _coerce_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return dt.date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _coerce_confidence(value: Any) -> DataConfidence | None:
    if isinstance(value, DataConfidence):
        return value
    if isinstance(value, str):
        try:
            return DataConfidence(value)
        except ValueError:
            return DataConfidence.UNKNOWN
    return None


def _parse_raw_evidence_refs(raw_refs: Any) -> list[EvidenceRef]:
    parsed: list[EvidenceRef] = []
    if not isinstance(raw_refs, list):
        return parsed
    for entry in raw_refs:
        if isinstance(entry, EvidenceRef):
            parsed.append(entry)
        elif isinstance(entry, dict):
            try:
                parsed.append(EvidenceRef.model_validate(entry))
            except ValidationError:
                continue
    return parsed


def _resolve_entity_refs(
    raw_refs: Any,
    source_ids: Any,
    *,
    claim_type: EvidenceClaimType,
    claim_text: str | None,
    source_map: dict[str, EvidenceSource],
    aliases: dict[str, str] | None = None,
    is_custom: bool = False,
    is_missing: bool = False,
) -> list[EvidenceRef]:
    """Validate claim-level refs without synthesizing destination-wide fallback."""
    refs = _parse_raw_evidence_refs(raw_refs)
    valid = validate_evidence_refs(refs, source_map=source_map, aliases=aliases) if refs else []
    has_grounded = any(r.source_id in source_map for r in valid if r.source_id)

    if not has_grounded and not is_custom and not is_missing and isinstance(source_ids, list):
        built: list[EvidenceRef] = []
        seen_sids: set[str] = set()
        for raw_sid in source_ids:
            sid = str(raw_sid).strip() if raw_sid is not None else ""
            if aliases and sid in aliases:
                sid = aliases[sid]
            if not sid or sid in seen_sids or sid not in source_map:
                continue
            seen_sids.add(sid)
            src = source_map[sid]
            built.append(
                EvidenceRef(
                    claim_type=claim_type,
                    claim_key="overview",
                    claim_text=(claim_text or src.title)[:300],
                    source_id=sid,
                    status=(
                        EvidenceCoverageStatus.VERIFIED
                        if src.verification == "verified"
                        else EvidenceCoverageStatus.ESTIMATED
                    ),
                    trust_level=src.trust_level,
                    retrieved_at=src.retrieved_at,
                    published_at=src.published_at,
                )
            )
            if len(built) >= 3:
                break
        if built:
            valid = validate_evidence_refs([*built, *valid], source_map=source_map)

    if (
        is_custom
        and not any(r.source_id for r in valid)
        and not any(r.status == EvidenceCoverageStatus.UNVERIFIED for r in valid)
    ):
        valid.append(
            EvidenceRef(
                claim_type=claim_type,
                claim_key="user_provided",
                claim_text=(claim_text or "Custom item")[:300],
                source_id=None,
                status=EvidenceCoverageStatus.UNVERIFIED,
                trust_level=EvidenceTrustLevel.UNVERIFIED,
                note="User-added item without research backing.",
            )
        )
    return valid


class _SnapshotCitationLedger:
    """Assigns deterministic 1-based citation numbers shared across sections and bibliography."""

    def __init__(self, source_map: dict[str, EvidenceSource]) -> None:
        self._source_map = source_map
        self._sid_to_num: dict[str, int] = {}
        self._ordered_sids: list[str] = []

    def number_refs(self, refs: list[EvidenceRef]) -> tuple[list[EvidenceRef], list[int]]:
        updated: list[EvidenceRef] = []
        numbers: list[int] = []
        seen_nums: set[int] = set()
        for ref in refs:
            if not ref.source_id or ref.source_id not in self._source_map:
                updated.append(ref.model_copy(update={"citation_number": None}))
                continue
            num = self._sid_to_num.get(ref.source_id)
            if num is None:
                self._ordered_sids.append(ref.source_id)
                num = len(self._ordered_sids)
                self._sid_to_num[ref.source_id] = num
            updated.append(ref.model_copy(update={"citation_number": num}))
            if num not in seen_nums:
                seen_nums.add(num)
                numbers.append(num)
        return updated, numbers

    def finalize_sources(self, all_sources: list[EvidenceSource]) -> list[SharedSource]:
        for src in all_sources:
            if src.id in self._source_map and src.id not in self._sid_to_num:
                self._ordered_sids.append(src.id)
                self._sid_to_num[src.id] = len(self._ordered_sids)
        out: list[SharedSource] = []
        for idx, sid in enumerate(self._ordered_sids, start=1):
            src = self._source_map.get(sid)
            if src is None:
                continue
            try:
                ver = VerificationStatus(src.verification)
            except ValueError:
                ver = VerificationStatus.UNVERIFIED
            out.append(
                SharedSource(
                    id=src.id,
                    citation_number=idx,
                    title=src.title,
                    url=src.url,
                    publisher=src.publisher,
                    domain=src.domain,
                    source_type=src.source_type,
                    trust_level=src.trust_level,
                    verification=ver,
                    retrieved_at=src.retrieved_at,
                    published_at=src.published_at,
                )
            )
        return out


def _map_itinerary_budget_analysis(
    raw_meta: dict[str, Any] | None,
    *,
    source_map: dict[str, EvidenceSource] | None = None,
    aliases: dict[str, str] | None = None,
) -> SharedItineraryBudgetSummary | None:
    if not isinstance(raw_meta, dict):
        return None
    raw_budget = raw_meta.get("budget_analysis")
    if not isinstance(raw_budget, dict):
        return None

    breakdown: list[SharedBudgetBreakdownItem] = []
    for item in raw_budget.get("breakdown") or []:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category") or "").strip()
        if not category:
            continue
        breakdown.append(
            SharedBudgetBreakdownItem(
                category=category,
                amount=_coerce_float(item.get("amount")),
                amount_min=_coerce_float(item.get("amount_min")),
                amount_max=_coerce_float(item.get("amount_max")),
                currency=str(item.get("currency")).strip() if item.get("currency") else None,
                original_amount=_coerce_float(item.get("original_amount")),
                original_currency=(
                    str(item.get("original_currency")).strip()
                    if item.get("original_currency")
                    else None
                ),
                converted_amount=_coerce_float(item.get("converted_amount")),
                fx_rate=_coerce_float(item.get("fx_rate")),
                fx_rate_date=_coerce_date(item.get("fx_rate_date")),
                conversion_status=(
                    str(item.get("conversion_status")).strip()
                    if item.get("conversion_status")
                    else None
                ),
                scope=_coerce_scope(item.get("scope")),
                pricing_basis=(
                    str(item.get("pricing_basis")).strip() if item.get("pricing_basis") else None
                ),
                price_source=(
                    str(item.get("price_source")).strip() if item.get("price_source") else None
                ),
                confidence_status=_coerce_confidence(item.get("confidence_status")),
                calculation_label=(
                    str(item.get("calculation_label")).strip()
                    if item.get("calculation_label")
                    else None
                ),
                assumption_note=(
                    str(item.get("assumption_note")).strip()
                    if item.get("assumption_note")
                    else None
                ),
                is_missing=bool(item.get("is_missing", False)),
                note=str(item.get("note")).strip() if item.get("note") else None,
                evidence_refs=_resolve_entity_refs(
                    item.get("evidence_refs"),
                    item.get("source_ids"),
                    claim_type=EvidenceClaimType.BUDGET_ESTIMATE,
                    claim_text=category,
                    source_map=source_map or {},
                    aliases=aliases,
                    is_missing=bool(item.get("is_missing", False)),
                ),
            )
        )

    is_within = raw_budget.get("is_within_budget")
    return SharedItineraryBudgetSummary(
        total_estimated_cost=_coerce_float(raw_budget.get("total_estimated_cost")),
        verified_subtotal=_coerce_float(raw_budget.get("verified_subtotal")),
        estimated_subtotal=_coerce_float(raw_budget.get("estimated_subtotal")),
        per_person_estimate=_coerce_float(raw_budget.get("per_person_estimate")),
        budget_limit=_coerce_float(raw_budget.get("budget_limit")),
        currency=str(raw_budget.get("currency") or "USD"),
        completeness_status=str(raw_budget.get("completeness_status") or "partial"),
        is_within_budget=bool(is_within) if isinstance(is_within, bool) else None,
        budget_fit_status=(
            str(raw_budget.get("budget_fit_status")).strip()
            if raw_budget.get("budget_fit_status")
            else None
        ),
        deviation_amount=_coerce_float(raw_budget.get("deviation_amount")) or 0.0,
        remaining_budget=_coerce_float(raw_budget.get("remaining_budget")),
        nights=_coerce_int(raw_budget.get("nights")),
        rooms=_coerce_int(raw_budget.get("rooms")),
        travellers=max(1, _coerce_int(raw_budget.get("travellers")) or 1),
        assumptions=[str(a) for a in (raw_budget.get("assumptions") or []) if a],
        missing_categories=[str(c) for c in (raw_budget.get("missing_categories") or []) if c],
        unconverted_categories=[
            str(c) for c in (raw_budget.get("unconverted_categories") or []) if c
        ],
        has_stale_fx=bool(raw_budget.get("has_stale_fx", False)),
        fx_disclaimer=(
            str(raw_budget.get("fx_disclaimer")).strip()
            if raw_budget.get("fx_disclaimer")
            else None
        ),
        explanation=(
            str(raw_budget.get("explanation")).strip() if raw_budget.get("explanation") else None
        ),
        suggestions=[str(s) for s in (raw_budget.get("suggestions") or []) if s],
        breakdown=breakdown,
    )


def _map_itinerary(
    itinerary: Itinerary | None,
    *,
    source_map: dict[str, EvidenceSource] | None = None,
    aliases: dict[str, str] | None = None,
) -> SharedItinerary | None:
    if itinerary is None:
        return None
    raw_meta = itinerary.generation_metadata
    gen_meta = raw_meta if isinstance(raw_meta, dict) else {}
    raw_day_details = gen_meta.get("day_details")
    day_details = raw_day_details if isinstance(raw_day_details, dict) else {}
    raw_validation = gen_meta.get("validation")
    validation = raw_validation if isinstance(raw_validation, dict) else {}
    warnings = [str(w) for w in (validation.get("warnings") or []) if w]

    sorted_days = sorted(itinerary.days or [], key=lambda d: d.day_number)
    days: list[SharedItineraryDay] = []
    for day in sorted_days:
        detail = day_details.get(str(day.day_number))
        detail_dict = detail if isinstance(detail, dict) else {}
        sorted_activities = sorted(day.activities or [], key=lambda a: a.order_index)
        activities: list[SharedItineraryActivity] = []
        for act in sorted_activities:
            act_meta = act.metadata_ if isinstance(act.metadata_, dict) else {}
            clean_lat, clean_lon, _, _ = sanitize_coordinates(
                act.latitude, act.longitude, reject_null_island=True
            )
            travel_mins = _coerce_int(act_meta.get("travel_from_prev_duration_minutes"))
            travel_dist = _coerce_float(act_meta.get("travel_from_prev_distance_km"))
            raw_basis = act_meta.get("travel_distance_basis")
            travel_basis = str(raw_basis) if raw_basis else None
            activities.append(
                SharedItineraryActivity(
                    order_index=act.order_index,
                    title=act.title,
                    description=act.description,
                    activity_type=act.activity_type,
                    start_time=act.start_time,
                    end_time=act.end_time,
                    duration_minutes=act.duration_minutes,
                    location_name=act.location_name,
                    location_address=act.location_address,
                    latitude=clean_lat,
                    longitude=clean_lon,
                    travel_from_prev_duration_minutes=travel_mins,
                    travel_from_prev_distance_km=travel_dist,
                    travel_distance_basis=travel_basis,
                    cost_amount=act.cost_amount,
                    currency=act.currency,
                    price_tier=(
                        str(act_meta.get("price_tier")) if act_meta.get("price_tier") else None
                    ),
                    affordability_status=(
                        str(act_meta.get("affordability_status"))
                        if act_meta.get("affordability_status")
                        else None
                    ),
                    opening_hours_verified=(
                        bool(act_meta["opening_hours_verified"])
                        if "opening_hours_verified" in act_meta
                        else None
                    ),
                    evidence_refs=_resolve_entity_refs(
                        act_meta.get("evidence_refs"),
                        act.source_evidence_ids,
                        claim_type=EvidenceClaimType.ITINERARY_ITEM,
                        claim_text=act.title,
                        source_map=source_map or {},
                        aliases=aliases,
                        is_custom=bool(act.is_custom),
                    ),
                )
            )
        anchor_detail = detail_dict.get("accommodation_anchor")
        anchor_dict = anchor_detail if isinstance(anchor_detail, dict) else {}
        days.append(
            SharedItineraryDay(
                day_number=day.day_number,
                date=day.date,
                title=day.title,
                description=day.description,
                notes=day.notes,
                theme=str(detail_dict.get("theme")).strip() if detail_dict.get("theme") else None,
                geographic_zone=(
                    str(detail_dict.get("geographic_zone")).strip()
                    if detail_dict.get("geographic_zone")
                    else None
                ),
                accommodation_anchor_name=(
                    str(anchor_dict.get("name")).strip() if anchor_dict.get("name") else None
                ),
                accommodation_anchor_neighborhood=(
                    str(anchor_dict.get("neighborhood")).strip()
                    if anchor_dict.get("neighborhood")
                    else None
                ),
                activities=activities,
            )
        )

    return SharedItinerary(
        version_number=itinerary.version_number,
        status=itinerary.status,
        title=itinerary.title,
        description=itinerary.description,
        total_cost=itinerary.total_cost,
        currency=itinerary.currency or "USD",
        finalized_at=itinerary.finalized_at,
        days=days,
        budget_analysis=_map_itinerary_budget_analysis(
            gen_meta, source_map=source_map, aliases=aliases
        ),
        warnings=warnings,
    )


def _map_links(links: list[Any], *, allow_informational: bool = False) -> list[SharedExternalLink]:
    out: list[SharedExternalLink] = []
    for link in links:
        raw_url = getattr(link, "url", None)
        safe = sanitize_external_url(raw_url)
        if not safe:
            continue
        canonical = classify_external_link_url(
            safe,
            link_type=getattr(link, "link_type", None),
            provider=getattr(link, "provider", None),
            is_search_link=bool(getattr(link, "is_search_link", False)),
        )
        if canonical == "unavailable":
            continue
        if canonical == "informational" and not allow_informational:
            continue
        out.append(
            SharedExternalLink(
                label=link.label,
                url=safe,
                provider=link.provider,
                link_type=canonical,
            )
        )
    return out


def _map_research_budget(
    content: ResearchContent,
    *,
    source_map: dict[str, EvidenceSource] | None = None,
    aliases: dict[str, str] | None = None,
) -> SharedResearchBudgetSummary:
    budget = content.budget
    stated: StatedBudget | None = budget.stated_budget
    return SharedResearchBudgetSummary(
        currency=budget.currency,
        total_estimate=budget.total_estimate,
        verified_subtotal=budget.verified_subtotal,
        estimated_subtotal=budget.estimated_subtotal,
        per_person_estimate=budget.per_person_estimate,
        stated_budget=stated,
        within_budget=budget.within_budget,
        completeness_status=budget.completeness_status,
        missing_categories=list(budget.missing_categories),
        unpriced_categories=list(budget.unpriced_categories),
        unconverted_categories=list(budget.unconverted_categories),
        has_stale_fx=budget.has_stale_fx,
        fx_disclaimer=budget.fx_disclaimer,
        remaining_budget=budget.remaining_budget,
        shortfall_amount=budget.shortfall_amount,
        accommodation_estimate=budget.accommodation_estimate,
        accommodation_estimate_min=budget.accommodation_estimate_min,
        accommodation_estimate_max=budget.accommodation_estimate_max,
        budget_fit=budget.budget_fit,
        budget_fit_explanation=budget.budget_fit_explanation,
        adjustment_suggestions=list(budget.adjustment_suggestions),
        assumptions=list(budget.assumptions),
        nights=budget.nights,
        rooms=budget.rooms,
        travellers=budget.travellers,
        breakdown=[
            SharedBudgetBreakdownItem(
                category=item.category,
                amount=item.amount,
                amount_min=item.amount_min,
                amount_max=item.amount_max,
                currency=item.currency,
                original_amount=item.original_amount,
                original_currency=item.original_currency,
                converted_amount=item.converted_amount,
                fx_rate=item.fx_rate,
                fx_rate_date=item.fx_rate_date,
                conversion_status=item.conversion_status,
                scope=item.scope,
                pricing_basis=item.pricing_basis,
                price_source=item.price_source,
                confidence_status=item.confidence_status,
                calculation_label=item.calculation_label,
                assumption_note=item.assumption_note,
                is_missing=item.is_missing,
                note=item.note,
                evidence_refs=_resolve_entity_refs(
                    item.evidence_refs,
                    item.source_ids,
                    claim_type=EvidenceClaimType.BUDGET_ESTIMATE,
                    claim_text=item.category,
                    source_map=source_map or {},
                    aliases=aliases,
                    is_missing=item.is_missing,
                ),
            )
            for item in budget.breakdown
        ],
        notes=list(budget.notes),
    )


def _map_accommodation(
    content: ResearchContent,
    *,
    source_map: dict[str, EvidenceSource] | None = None,
    aliases: dict[str, str] | None = None,
) -> SharedAccommodation:
    acc = content.accommodation
    return SharedAccommodation(
        overview=acc.overview,
        recommended_tier=acc.recommended_tier,
        tier_recommendation_reason=acc.tier_recommendation_reason,
        tiers=[
            SharedAccommodationTier(
                tier=t.tier,
                label=t.label,
                nightly_min=t.nightly_min,
                nightly_max=t.nightly_max,
                total_stay_min=t.total_stay_min,
                total_stay_max=t.total_stay_max,
                currency=t.currency,
                nights=t.nights,
                rooms=t.rooms,
                guests=t.guests,
                price_status=t.price_status,
                confidence_status=t.confidence_status,
                option_count=t.option_count,
                recommended_option_name=t.recommended_option_name,
                is_recommended_tier=t.is_recommended_tier,
                budget_fit=t.budget_fit,
                is_estimated=t.is_estimated,
                explanation=t.explanation,
                assumptions=list(t.assumptions),
                booking_links=_map_links(t.booking_links),
            )
            for t in acc.tiers
        ],
        hotels=[
            SharedHotelOption(
                name=h.name,
                area=h.area,
                address=h.address,
                latitude=sanitize_coordinates(h.latitude, h.longitude, reject_null_island=True)[0],
                longitude=sanitize_coordinates(h.latitude, h.longitude, reject_null_island=True)[1],
                accommodation_type=h.accommodation_type,
                description=h.description,
                room_info=h.room_info,
                price_per_night=h.price_per_night,
                currency=h.currency,
                price_range_min=h.price_range_min,
                price_range_max=h.price_range_max,
                total_stay_price=h.total_stay_price,
                total_stay_price_min=h.total_stay_price_min,
                total_stay_price_max=h.total_stay_price_max,
                nights=h.nights,
                price_status=h.price_status,
                price_note=h.price_note,
                taxes_note=h.taxes_note,
                tier=h.tier,
                budget_fit=h.budget_fit,
                budget_fit_note=h.budget_fit_note,
                rating=h.rating,
                review_count=h.review_count,
                provider=h.provider,
                listing_url=h.listing_url,
                booking_links=_map_links(h.booking_links),
                informational_links=_map_links(
                    getattr(h, "informational_links", []), allow_informational=True
                ),
                confidence_status=h.confidence_status,
                is_selected=h.is_selected,
                evidence_refs=_resolve_entity_refs(
                    h.evidence_refs,
                    h.source_ids,
                    claim_type=EvidenceClaimType.ACCOMMODATION,
                    claim_text=h.name,
                    source_map=source_map or {},
                    aliases=aliases,
                ),
            )
            for h in acc.hotels
        ],
    )


def _map_practical_info(content: ResearchContent) -> SharedPracticalInfo | None:
    p = content.practical_info
    if not any(
        (
            p.visa,
            p.safety,
            p.health,
            p.money,
            p.connectivity,
            p.local_customs,
            p.best_time_to_visit,
            p.packing,
        )
    ):
        return None
    return SharedPracticalInfo(
        visa=p.visa,
        safety=p.safety,
        health=p.health,
        money=p.money,
        connectivity=p.connectivity,
        local_customs=p.local_customs,
        best_time_to_visit=p.best_time_to_visit,
        packing=p.packing,
    )


async def select_itinerary_for_trip(
    itinerary_repo: ItineraryRepository,
    trip: Trip,
    *,
    itinerary_id: uuid.UUID | None = None,
    prefer_finalized: bool = False,
) -> Itinerary | None:
    """Resolve the authoritative itinerary version for export or read-only sharing."""
    if itinerary_id is not None:
        itinerary = await itinerary_repo.get_by_id(itinerary_id, trip_id=trip.id)
        if itinerary is None:
            raise ItineraryNotFoundError(f"Itinerary {itinerary_id} not found")
        return itinerary

    if prefer_finalized and trip.finalized_itinerary_id is not None:
        finalized = await itinerary_repo.get_by_id(trip.finalized_itinerary_id, trip_id=trip.id)
        if finalized is not None and finalized.status == ItineraryStatus.FINALIZED:
            return finalized

    active = await itinerary_repo.get_active_for_trip(trip.id)
    if active is not None:
        return active

    for fallback_id in (trip.finalized_itinerary_id, trip.published_itinerary_id):
        if fallback_id is not None:
            found = await itinerary_repo.get_by_id(fallback_id, trip_id=trip.id)
            if found is not None:
                return found
    return None


def _map_bookings(
    trip: Trip,
    items: list[TripBooking],
    *,
    target_currency: str | None = None,
    fx_rates: FXRateTable | None = None,
    source_map: dict[str, EvidenceSource] | None = None,
    url_map: dict[str, str] | None = None,
) -> tuple[SharedBookingReadinessSummary | None, list[SharedBookingItem]]:
    if not items:
        return None, []
    now = dt.datetime.now(dt.UTC)
    readiness = BookingReadinessService.calculate(trip.id, items, now=now)
    readiness_summary = SharedBookingReadinessSummary(
        readiness_state=readiness.readiness_state,
        status_label=readiness.status_label,
        summary=readiness.summary,
        total_items=readiness.total_items,
        required_count=readiness.required_count,
        booked_count=readiness.booked_count,
        pending_count=readiness.pending_count,
        skipped_count=readiness.skipped_count,
        not_required_count=readiness.not_required_count,
        needs_review_count=readiness.needs_review_count,
        outstanding_categories=[c.value for c in readiness.outstanding_categories],
    )
    mapped_items: list[SharedBookingItem] = []
    for item in items:
        safe_alt: list[SharedExternalLink] = []
        for alt in item.alternative_links or []:
            if not isinstance(alt, dict):
                continue
            alt_url = sanitize_external_url(alt.get("url"))
            if not alt_url:
                continue
            alt_lt = classify_external_link_url(
                alt_url,
                link_type=alt.get("link_type"),
                provider=alt.get("provider"),
            )
            if alt_lt in ("informational", "unavailable") and not item.is_manual:
                continue
            safe_alt.append(
                SharedExternalLink(
                    label=str(alt.get("label") or "External link")[:120],
                    url=alt_url,
                    provider=str(alt.get("provider") or "Provider")[:80],
                    link_type=alt_lt,
                )
            )
        safe_url = sanitize_external_url(item.external_booking_url)
        primary_link_type = "unavailable"
        if safe_url:
            primary_link_type = classify_external_link_url(
                safe_url, provider=item.external_provider_name
            )
            if primary_link_type in ("informational", "unavailable") and not item.is_manual:
                safe_url = None
                primary_link_type = "unavailable"
                if safe_alt:
                    safe_url = safe_alt[0].url
                    primary_link_type = safe_alt[0].link_type
        elif safe_alt:
            primary_link_type = safe_alt[0].link_type
        p_status = effective_booking_price_status(item, now=now).value
        conv_amt: float | None = None
        disp_curr: str | None = target_currency.upper() if target_currency else None
        fx_date: dt.date | None = None
        conv_status: str | None = None
        if item.price_amount is not None and item.currency:
            if fx_rates is not None and target_currency:
                canon = fx_rates.convert(
                    item.price_amount,
                    item.currency,
                    target_currency,
                    unit=item.price_unit,
                    evidence_status=p_status,
                )
                conv_amt = (
                    float(canon.converted_amount) if canon.converted_amount is not None else None
                )
                disp_curr = canon.display_currency or disp_curr
                fx_date = canon.fx_rate_date
                conv_status = canon.conversion_status
            elif target_currency and item.currency.upper() == target_currency.upper():
                conv_amt = float(item.price_amount)
                disp_curr = target_currency.upper()
                conv_status = "not_needed"
            elif target_currency:
                conv_status = "unavailable"
        safe_price_url = sanitize_external_url(getattr(item, "price_source_url", None))
        booking_refs = (
            build_booking_evidence_refs(
                title=item.title,
                price_amount=item.price_amount,
                currency=item.currency,
                price_status_value=p_status,
                is_manual=item.is_manual,
                safe_primary_url=safe_url,
                primary_link_type=primary_link_type,
                safe_price_url=safe_price_url,
                price_source_name=item.price_source_name,
                price_retrieved_at=item.price_retrieved_at,
                price_assumptions=getattr(item, "price_assumptions", None),
                external_provider_name=item.external_provider_name,
                conv_status=conv_status,
                source_map=source_map,
                url_map=url_map,
            )
            if source_map is not None and url_map is not None
            else []
        )
        mapped_items.append(
            SharedBookingItem(
                category=item.category,
                title=item.title,
                description=item.description,
                booking_status=item.booking_status,
                travel_dates_label=item.travel_dates_label,
                external_provider_name=item.external_provider_name,
                external_booking_url=safe_url,
                primary_link_type=primary_link_type,
                alternative_links=safe_alt,
                price_amount=item.price_amount,
                currency=item.currency,
                price_unit=item.price_unit,
                converted_amount=conv_amt,
                display_currency=disp_curr,
                fx_rate_date=fx_date,
                conversion_status=conv_status,
                price_status=p_status,
                price_source_name=item.price_source_name,
                price_retrieved_at=item.price_retrieved_at,
                evidence_refs=booking_refs,
            )
        )
    return readiness_summary, mapped_items


async def assemble_trip_snapshot(
    *,
    trip: Trip,
    itinerary_repo: ItineraryRepository,
    research_repo: ResearchResultRepository,
    booking_repo: TripBookingRepository | None = None,
    itinerary_id: uuid.UUID | None = None,
    prefer_finalized: bool = False,
    shared_at: dt.datetime | None = None,
    expires_at: dt.datetime | None = None,
    fx_rates: FXRateTable | None = None,
) -> SharedTripResponse:
    """Assemble a strictly allowlisted trip snapshot from persisted backend state."""
    req = _parse_requirements(trip)
    itinerary = await select_itinerary_for_trip(
        itinerary_repo,
        trip,
        itinerary_id=itinerary_id,
        prefer_finalized=prefer_finalized,
    )
    research_record = await research_repo.get_active_for_trip(trip.id)
    content = _parse_research_content(research_record)

    raw_sources: list[Any] = []
    if research_record is not None and isinstance(research_record.sources, list):
        raw_sources.extend(research_record.sources)
    if content is not None:
        raw_sources.extend(content.sources or [])
    if itinerary is not None and isinstance(itinerary.generation_metadata, dict):
        raw_sources.extend(itinerary.generation_metadata.get("evidence_sources") or [])
    source_map, url_map, aliases = build_source_lookup(raw_sources)

    booking_items: list[TripBooking] = []
    repo_for_bookings = booking_repo
    if repo_for_bookings is None and getattr(itinerary_repo, "session", None) is not None:
        repo_for_bookings = TripBookingRepository(itinerary_repo.session)
    if repo_for_bookings is not None:
        booking_items = await repo_for_bookings.list_for_trip(trip.id)
    target_curr = (
        (req.budget.currency if req.budget else None)
        or (content.budget.currency if content is not None else None)
        or (itinerary.currency if itinerary is not None else None)
    )
    mapped_readiness, mapped_bookings = _map_bookings(
        trip,
        booking_items,
        target_currency=target_curr,
        fx_rates=fx_rates,
        source_map=source_map,
        url_map=url_map,
    )

    scope = resolve_destination_scope(
        req.destination or "",
        confirmed_destinations=req.confirmed_destinations,
        scope_mode=req.destination_scope_mode,
        research_data=content.model_dump() if content is not None else None,
    )

    overview = SharedTripOverview(
        display_name=_derive_display_name(req),
        destination=req.destination,
        destination_hierarchy=scope.primary if req.destination else None,
        confirmed_destinations=[
            loc.name
            for loc in scope.confirmed_locations
            if loc.location_type in ("city", "locality", "venue")
        ],
        destination_scope_mode=scope.scope_mode,
        departure_location=req.departure_location,
        duration_days=req.duration_days,
        duration_nights=req.duration_nights,
        travel_dates=req.travel_dates,
        travellers=req.travellers,
        rooms=req.rooms,
        travel_style=req.travel_style,
        accommodation_preference=req.accommodation_preference,
        interests=list(req.interests or []),
        special_requirements=list(req.special_requirements or []),
        stated_budget=req.budget,
    )

    mapped_itinerary = _map_itinerary(itinerary, source_map=source_map, aliases=aliases)
    mapped_budget = (
        _map_research_budget(content, source_map=source_map, aliases=aliases)
        if content is not None
        else None
    )
    mapped_accommodation = (
        _map_accommodation(content, source_map=source_map, aliases=aliases)
        if content is not None
        else None
    )
    mapped_practical = _map_practical_info(content) if content is not None else None

    ledger = _SnapshotCitationLedger(source_map)
    if mapped_itinerary and mapped_itinerary.budget_analysis:
        for b_item in mapped_itinerary.budget_analysis.breakdown:
            b_item.evidence_refs, b_item.citation_numbers = ledger.number_refs(b_item.evidence_refs)
    if mapped_budget is not None:
        for b_item in mapped_budget.breakdown:
            b_item.evidence_refs, b_item.citation_numbers = ledger.number_refs(b_item.evidence_refs)
    if mapped_accommodation is not None:
        for hotel in mapped_accommodation.hotels:
            hotel.evidence_refs, hotel.citation_numbers = ledger.number_refs(hotel.evidence_refs)
    if mapped_itinerary is not None:
        for day in mapped_itinerary.days:
            for act in day.activities:
                act.evidence_refs, act.citation_numbers = ledger.number_refs(act.evidence_refs)
    for booking in mapped_bookings:
        booking.evidence_refs, booking.citation_numbers = ledger.number_refs(booking.evidence_refs)

    all_ordered = list(source_map.values())
    mapped_sources = ledger.finalize_sources(all_ordered)

    return SharedTripResponse(
        is_read_only=True,
        shared_at=shared_at or dt.datetime.now(dt.UTC),
        expires_at=expires_at,
        overview=overview,
        research_overview=content.overview if content is not None else None,
        highlights=list(content.highlights) if content is not None else [],
        budget=mapped_budget,
        accommodation=mapped_accommodation,
        itinerary=mapped_itinerary,
        booking_readiness=mapped_readiness,
        bookings=mapped_bookings,
        practical_info=mapped_practical,
        research_notes=list(content.research_notes) if content is not None else [],
        sources=mapped_sources,
        last_researched_at=content.last_researched_at if content is not None else None,
        pricing_disclaimer=(
            content.pricing_disclaimer if content is not None else RESEARCH_PRICING_DISCLAIMER
        ),
    )


__all__ = [
    "BookingPriceStatus",
    "BudgetCompleteness",
    "BudgetFitStatus",
    "VerificationStatus",
    "assemble_trip_snapshot",
    "select_itinerary_for_trip",
]
