from __future__ import annotations

import logging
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
from planmytravel.ai.research.visual import image_metadata_from_enriched
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.budget import (
    BudgetAggregationService,
    CanonicalBudgetCategory,
    StayParameters,
    classify_budget_category,
    normalize_line_item_amount,
    reconcile_macro_budget_items,
    resolve_stay_parameters,
)
from planmytravel.planning.image_validation import validate_remote_image_url
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    BookingCategoryState,
    BudgetBreakdownItem,
    BudgetCompleteness,
    BudgetDraft,
    BudgetEstimate,
    BudgetFitStatus,
    CategoryResearchStatus,
    HotelOption,
    ImageMetadataSchema,
    PracticalInfo,
    PriceScope,
    ResearchCompletenessStatus,
    ResearchContent,
    ResearchDraft,
    ResearchSource,
    StatedBudget,
    SynthesisStatus,
    Transportation,
    TransportRouteOption,
)
from planmytravel.services.research_freshness import (
    build_all_category_snapshots,
    extract_category_snapshot,
)

logger = logging.getLogger(__name__)


def assemble_research(
    draft: ResearchDraft,
    sources: list[ResearchSource],
    requirements: TripRequirements,
    *,
    synthesis_status: SynthesisStatus = SynthesisStatus.COMPLETE,
    research_notes: list[str] | None = None,
    cost_evidence: bool = True,
    evidence: list[dict[str, Any]] | None = None,
) -> ResearchContent:
    """Assemble only source-backed, schema-validated, normalized research output.

    This function is pure: it never calls external APIs and never touches the
    database, keeping assembly deterministic and straightforward to test.
    """
    now = datetime.now(UTC)
    valid_ids = {source.id for source in sources}
    source_map = {source.id: source for source in sources}
    _apply_source_usage(draft, sources)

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

    budget_currency = draft.budget.currency or (
        requirements.budget.currency if requirements.budget else None
    )

    normalized_attractions = normalize_attractions(
        filtered_attractions,
        destination=destination,
        source_map=source_map,
        evidence=evidence,
        default_currency=budget_currency,
        now=now,
        enricher=enricher,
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
    )
    normalized_restaurants = normalize_restaurants(
        filtered_restaurants,
        destination=destination,
        source_map=source_map,
        evidence=evidence,
        now=now,
        enricher=enricher,
    )
    normalized_day_trips = normalize_day_trips(
        filtered_day_trips,
        destination=destination,
        source_map=source_map,
        evidence=evidence,
        now=now,
        enricher=enricher,
    )

    filtered_areas = [
        area.model_copy(update={"source_ids": _filter_ids(area.source_ids, valid_ids)})
        for area in draft.accommodation.areas
    ][:8]
    filtered_hotels = [
        hotel.model_copy(update={"source_ids": _filter_ids(hotel.source_ids, valid_ids)})
        for hotel in draft.accommodation.hotels
    ][:8]
    filtered_options = [
        option.model_copy(update={"source_ids": _filter_ids(option.source_ids, valid_ids)})
        for option in draft.transportation.options
    ][:8]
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
        assembled_budget, hotels=tiered_hotels, tiers=tier_summaries, recommended_tier=rec_tier
    )

    provisional = ResearchContent(
        **payload,
        sources=sources,
        destination_image=destination_image,
        category_statuses=booking_bundle.category_statuses,
        booking_selection_note=selection_note,
        synthesis_status=synthesis_status,
        research_notes=[note for note in (research_notes or []) if note.strip()][:8],
        last_researched_at=now,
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
        draft.currency
        or (stated.currency if stated else None)
        or next((b.currency for b in draft.breakdown if b.currency), None)
        or next((h.price_currency for h in hotels if h.price_currency), None)
        or next((r.price_currency for r in routes if r.price_currency), None)
    )

    notes: list[str] = []
    notes.extend(_budget_consistency_notes(draft, stay=stay))

    has_explicit_hotel = any(h.is_selected for h in hotels)
    has_explicit_route = any(r.is_selected for r in routes)

    normalized_items, selection_notes, _ = reconcile_macro_budget_items(
        stay=stay,
        primary_currency=primary_currency,
        raw_breakdown=[b.model_dump(mode="python") for b in draft.breakdown],
        hotels=[h.model_dump(mode="python") for h in hotels],
        routes=[r.model_dump(mode="python") for r in routes],
        skip_activities=False,
        allow_routes_without_origin=True,
        departure_location=requirements.departure_location,
    )

    reconciled_breakdown: list[BudgetBreakdownItem] = []
    breakdown_sum = 0.0
    same_currency_count = 0

    for item in normalized_items:
        if (
            not item.is_missing
            and item.total_amount is not None
            and primary_currency
            and item.currency.upper() == primary_currency.upper()
        ):
            breakdown_sum += item.total_amount
            same_currency_count += 1

        try:
            item_scope = PriceScope(item.scope)
        except ValueError:
            item_scope = PriceScope.UNKNOWN if item.is_missing else PriceScope.FIXED_TOTAL

        reconciled_breakdown.append(
            BudgetBreakdownItem(
                category=item.label,
                amount=round(item.total_amount, 2)
                if (not item.is_missing and item.total_amount is not None)
                else None,
                currency=item.currency or primary_currency,
                scope=item_scope,
                is_missing=item.is_missing,
                note=item.note,
                pricing_basis=item.pricing_basis,
                unit_amount=(round(item.unit_amount, 2) if item.unit_amount is not None else None),
                nights=item.nights,
                rooms=item.rooms,
                travellers=item.travellers,
                price_source=item.price_source,
                calculation_label=item.calculation_label,
                assumption_note=item.assumption_note,
            )
        )

    # Reconcile total_estimate when multi-category breakdown sums cleanly or raw total is absent
    effective_total = draft.total_estimate
    if (has_explicit_hotel or has_explicit_route or same_currency_count >= 2) and breakdown_sum > 0:
        if effective_total is None or abs(effective_total - breakdown_sum) > 1.0:
            effective_total = round(breakdown_sum, 2)
    elif effective_total is None and same_currency_count >= 1 and breakdown_sum > 0:
        effective_total = round(breakdown_sum, 2)

    effective_per_person = draft.per_person_estimate
    if effective_total is not None and travellers > 0:
        if (
            has_explicit_hotel
            or has_explicit_route
            or same_currency_count >= 2
            or effective_per_person is None
        ):
            effective_per_person = round(effective_total / travellers, 2)

    # Run authoritative completeness analysis
    analysis = (
        BudgetAggregationService.aggregate(
            line_items=normalized_items,
            primary_currency=primary_currency or "USD",
            budget_limit=stated.amount
            if (stated and stated.currency == primary_currency)
            else None,
            budget_basis=stated.basis if stated else None,
            days=days,
            travellers=travellers,
            require_accommodation=True,
            require_arrival_transport=bool(requirements.departure_location),
        )
        if normalized_items and primary_currency
        else None
    )

    within_budget: bool | None = None
    completeness = (
        BudgetCompleteness(analysis.completeness_status)
        if analysis is not None
        else BudgetCompleteness.INCOMPLETE
    )
    missing_categories = list(analysis.missing_categories) if analysis else []
    remaining_budget: float | None = None

    if stated is not None and primary_currency == stated.currency:
        if effective_total is not None:
            allowed = stated.amount
            if stated.basis == "per_person":
                allowed *= travellers
            if effective_total > allowed:
                within_budget = False
                notes.append(
                    f"The estimated total of {effective_total:.0f} "
                    f"{primary_currency} is above your stated budget of "
                    f"{stated.amount:.0f} {stated.currency}. "
                    "Consider adjusting the scope, duration or accommodation level."
                )
            elif completeness == BudgetCompleteness.INCOMPLETE and len(draft.breakdown) >= 2:
                # Guard completeness when core lodging or dining categories are absent
                within_budget = None
                remaining_budget = None
                notes.append(
                    f"Cost estimate is incomplete (missing: {', '.join(missing_categories)}); "
                    "budget comparison cannot be fully verified yet."
                )
            else:
                within_budget = True
                remaining_budget = round(allowed - effective_total, 2)
    elif stated is not None and primary_currency is not None:
        notes.append(
            f"Estimates are in {primary_currency}, while your stated budget is in "
            f"{stated.currency}. Currency conversion was not applied, so the budget "
            "comparison is not exact."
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

    unconverted = analysis.unconverted_currencies if analysis else {}
    has_priced_items = any(not i.is_missing and i.amount is not None for i in reconciled_breakdown)
    shortfall: float | None = None
    if effective_total is None or not has_priced_items:
        fit_status = BudgetFitStatus.INSUFFICIENT_EVIDENCE
    elif within_budget is False and stated is not None and primary_currency == stated.currency:
        fit_status = BudgetFitStatus.OVER_BUDGET
        allowed_limit = stated.amount * (stay.travellers if stated.basis == "per_person" else 1)
        shortfall = max(0.0, round(effective_total - allowed_limit, 2))
    elif unconverted or completeness == BudgetCompleteness.INCOMPLETE:
        fit_status = BudgetFitStatus.INCOMPLETE_ESTIMATE
    elif within_budget is True and stated is not None and primary_currency == stated.currency:
        allowed_limit = stated.amount * (stay.travellers if stated.basis == "per_person" else 1)
        fit_status = (
            BudgetFitStatus.NEAR_BUDGET
            if allowed_limit > 0 and (effective_total / allowed_limit) >= 0.90
            else BudgetFitStatus.WITHIN_BUDGET
        )
    elif completeness == BudgetCompleteness.COMPLETE:
        fit_status = BudgetFitStatus.WITHIN_BUDGET
    else:
        fit_status = BudgetFitStatus.INCOMPLETE_ESTIMATE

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
) -> BudgetEstimate:
    selected_hotel = next(
        (h for h in hotels if h.is_selected and h.total_stay_price is not None), None
    )
    if selected_hotel is not None:
        return budget.model_copy(
            update={
                "accommodation_estimate": selected_hotel.total_stay_price,
                "accommodation_estimate_min": (
                    selected_hotel.total_stay_price_min or selected_hotel.total_stay_price
                ),
                "accommodation_estimate_max": (
                    selected_hotel.total_stay_price_max or selected_hotel.total_stay_price
                ),
            }
        )
    rec_summary = next((t for t in tiers if t.tier == recommended_tier), None)
    if rec_summary and rec_summary.total_stay_min is not None:
        stay_max = rec_summary.total_stay_max or rec_summary.total_stay_min
        return budget.model_copy(
            update={
                "accommodation_estimate": (
                    budget.accommodation_estimate or rec_summary.total_stay_min
                ),
                "accommodation_estimate_min": rec_summary.total_stay_min,
                "accommodation_estimate_max": stay_max,
            }
        )
    return budget


def apply_booking_selection(
    content: ResearchContent,
    requirements: TripRequirements,
    *,
    hotel_id: str | None = None,
    route_id: str | None = None,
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
                calculation_label=item.calculation_label,
                assumption_note=item.assumption_note,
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
    )
    recomputed_budget = _attach_accommodation_range_to_budget(
        recomputed_budget,
        hotels=tiered_hotels,
        tiers=tier_summaries,
        recommended_tier=rec_tier,
    )
    return content.model_copy(
        update={
            "accommodation": content.accommodation.model_copy(
                update={
                    "hotels": tiered_hotels,
                    "tiers": tier_summaries,
                    "recommended_tier": rec_tier,
                    "tier_recommendation_reason": tier_reason,
                }
            ),
            "transportation": content.transportation.model_copy(update={"routes": updated_routes}),
            "budget": recomputed_budget,
            "booking_selection_note": selection_note,
        }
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
    if route_count > 0 or transfer_count > 0:
        trans_state = BookingCategoryState.COMPLETED
        trans_msg = None
    elif option_count > 0 and content.synthesis_status == SynthesisStatus.COMPLETE:
        trans_state = BookingCategoryState.PARTIAL
        trans_msg = "General transport advice available; retry Transportation for specific routes."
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
        assigned_id = f"S{next_num}"
        next_num += 1
        by_url[src.url] = assigned_id
        id_map[src.id] = assigned_id
        merged.append(src.model_copy(update={"id": assigned_id}))
    return merged, id_map


def recompute_pricing_only(
    content: ResearchContent,
    requirements: TripRequirements,
    *,
    now: datetime | None = None,
) -> ResearchContent:
    """Re-run shared budget assembly cleanly without fabrication."""
    stamp = now or datetime.now(UTC)
    recomputed = apply_booking_selection(content, requirements)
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
    "build_incomplete_research",
    "compute_category_statuses",
    "compute_overall_completeness",
    "merge_sources",
    "recompute_pricing_only",
]
