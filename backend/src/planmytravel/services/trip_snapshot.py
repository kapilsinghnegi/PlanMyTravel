"""Shared, strictly allowlisted trip snapshot assembly for PDF export and read-only sharing."""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from typing import Any

from pydantic import ValidationError

from planmytravel.core.exceptions import ItineraryNotFoundError
from planmytravel.models.itinerary import Itinerary, ItineraryStatus
from planmytravel.models.research import ResearchResult
from planmytravel.models.trip import Trip
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.research import ResearchResultRepository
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
    payload = {**record.result, "sources": record.sources or []}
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


def _coerce_confidence(value: Any) -> DataConfidence | None:
    if isinstance(value, DataConfidence):
        return value
    if isinstance(value, str):
        try:
            return DataConfidence(value)
        except ValueError:
            return DataConfidence.UNKNOWN
    return None


def _map_itinerary_budget_analysis(
    raw_meta: dict[str, Any] | None,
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
                scope=_coerce_scope(item.get("scope")),
                pricing_basis=(
                    str(item.get("pricing_basis")).strip()
                    if item.get("pricing_basis")
                    else None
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
            )
        )

    is_within = raw_budget.get("is_within_budget")
    return SharedItineraryBudgetSummary(
        total_estimated_cost=_coerce_float(raw_budget.get("total_estimated_cost")),
        per_person_estimate=_coerce_float(raw_budget.get("per_person_estimate")),
        budget_limit=_coerce_float(raw_budget.get("budget_limit")),
        currency=str(raw_budget.get("currency") or "USD"),
        completeness_status=str(raw_budget.get("completeness_status") or "partial"),
        is_within_budget=bool(is_within) if isinstance(is_within, bool) else None,
        deviation_amount=_coerce_float(raw_budget.get("deviation_amount")) or 0.0,
        remaining_budget=_coerce_float(raw_budget.get("remaining_budget")),
        nights=_coerce_int(raw_budget.get("nights")),
        rooms=_coerce_int(raw_budget.get("rooms")),
        travellers=max(1, _coerce_int(raw_budget.get("travellers")) or 1),
        assumptions=[str(a) for a in (raw_budget.get("assumptions") or []) if a],
        missing_categories=[str(c) for c in (raw_budget.get("missing_categories") or []) if c],
        explanation=(
            str(raw_budget.get("explanation")).strip()
            if raw_budget.get("explanation")
            else None
        ),
        suggestions=[str(s) for s in (raw_budget.get("suggestions") or []) if s],
        breakdown=breakdown,
    )


def _map_itinerary(itinerary: Itinerary | None) -> SharedItinerary | None:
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
        activities = [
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
                cost_amount=act.cost_amount,
                currency=act.currency,
            )
            for act in sorted_activities
        ]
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
        budget_analysis=_map_itinerary_budget_analysis(gen_meta),
        warnings=warnings,
    )


def _map_links(links: list[Any]) -> list[SharedExternalLink]:
    return [
        SharedExternalLink(label=link.label, url=link.url, provider=link.provider)
        for link in links
        if getattr(link, "url", None)
    ]


def _map_research_budget(content: ResearchContent) -> SharedResearchBudgetSummary:
    budget = content.budget
    stated: StatedBudget | None = budget.stated_budget
    return SharedResearchBudgetSummary(
        currency=budget.currency,
        total_estimate=budget.total_estimate,
        per_person_estimate=budget.per_person_estimate,
        stated_budget=stated,
        within_budget=budget.within_budget,
        completeness_status=budget.completeness_status,
        missing_categories=list(budget.missing_categories),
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
                scope=item.scope,
                pricing_basis=item.pricing_basis,
                price_source=item.price_source,
                confidence_status=item.confidence_status,
                calculation_label=item.calculation_label,
                assumption_note=item.assumption_note,
                is_missing=item.is_missing,
                note=item.note,
            )
            for item in budget.breakdown
        ],
        notes=list(budget.notes),
    )


def _map_accommodation(content: ResearchContent) -> SharedAccommodation:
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
                confidence_status=h.confidence_status,
                is_selected=h.is_selected,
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
        finalized = await itinerary_repo.get_by_id(
            trip.finalized_itinerary_id, trip_id=trip.id
        )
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


async def assemble_trip_snapshot(
    *,
    trip: Trip,
    itinerary_repo: ItineraryRepository,
    research_repo: ResearchResultRepository,
    itinerary_id: uuid.UUID | None = None,
    prefer_finalized: bool = False,
    shared_at: dt.datetime | None = None,
    expires_at: dt.datetime | None = None,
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

    overview = SharedTripOverview(
        display_name=_derive_display_name(req),
        destination=req.destination,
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

    mapped_itinerary = _map_itinerary(itinerary)
    mapped_budget = _map_research_budget(content) if content is not None else None
    mapped_accommodation = _map_accommodation(content) if content is not None else None
    mapped_practical = _map_practical_info(content) if content is not None else None
    mapped_sources = (
        [
            SharedSource(
                title=src.title,
                url=src.url,
                domain=src.domain,
                verification=src.verification,
            )
            for src in content.sources
        ]
        if content is not None
        else []
    )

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
