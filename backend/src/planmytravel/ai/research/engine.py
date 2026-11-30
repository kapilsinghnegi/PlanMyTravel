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
from planmytravel.planning.evidence import (
    build_entity_evidence_refs,
    coerce_evidence_source,
    index_evidence_snippets,
    resolve_valid_source_ids,
    validate_evidence_refs,
)
from planmytravel.planning.geo.hierarchy import resolve_destination_scope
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
    BookingCategoryState,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetCompleteness,
    BudgetDraft,
    BudgetEstimate,
    BudgetFitStatus,
    CategoryResearchStatus,
    DataConfidence,
    HotelOption,
    ImageMetadataSchema,
    PracticalInfo,
    PriceScope,
    ResearchCompletenessStatus,
    ResearchContent,
    ResearchDraft,
    ResearchSource,
    SourceUsage,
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
    fx_rates: FXRateTable | None = None,
) -> ResearchContent:
    """Assemble only source-backed, schema-validated, normalized research output.

    This function is pure: it never calls external APIs and never touches the
    database, keeping assembly deterministic and straightforward to test.
    """
    now = datetime.now(UTC)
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

    has_priced_items = any(not i.is_missing and i.amount is not None for i in reconciled_breakdown)
    effective_total: float | None = (
        analysis.total_cost if analysis is not None and has_priced_items else None
    )
    if effective_total is None and draft.total_estimate is not None:
        if primary_currency == draft.currency:
            effective_total = draft.total_estimate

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
    missing_categories = list(analysis.missing_categories) if analysis else []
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
                        f"{r.mode} {r.departure_location or ''} "
                        f"-> {r.arrival_location or ''}"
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
