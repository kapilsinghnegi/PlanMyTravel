from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
from planmytravel.ai.research.normalization import (
    normalize_attractions,
    normalize_day_trips,
    normalize_experiences,
    normalize_restaurants,
)
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.budget import (
    BudgetAggregationService,
    BudgetLineItem,
    CanonicalBudgetCategory,
    classify_budget_category,
    normalize_line_item_amount,
)
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    BudgetBreakdownItem,
    BudgetCompleteness,
    BudgetDraft,
    BudgetEstimate,
    HotelOption,
    ImageMetadataSchema,
    PracticalInfo,
    PriceScope,
    ResearchContent,
    ResearchDraft,
    ResearchSource,
    StatedBudget,
    SynthesisStatus,
    Transportation,
    TransportRouteOption,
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
    )
    destination_image = ImageMetadataSchema(
        image_url=dest_img_meta.image_url,
        image_search_url=dest_img_meta.image_search_url
        or BookingLinkBuilder.google_images_search_url(destination, category="travel"),
        source_name=dest_img_meta.image_source_name,
        source_url=dest_img_meta.image_source_url,
        attribution=dest_img_meta.image_attribution,
        license=dest_img_meta.image_license,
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
    payload["budget"] = assembled_budget
    return ResearchContent(
        **payload,
        sources=sources,
        destination_image=destination_image,
        category_statuses=booking_bundle.category_statuses,
        booking_selection_note=selection_note,
        synthesis_status=synthesis_status,
        research_notes=[note for note in (research_notes or []) if note.strip()][:8],
        last_researched_at=now,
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
    return ResearchContent(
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
            overview="Accommodation guidance could not be assembled from the retrieved sources yet."
        ),
        practical_info=PracticalInfo(),
        budget=BudgetEstimate(
            completeness_status=BudgetCompleteness.INCOMPLETE,
            notes=["Budget estimates are not available until the summary is generated."],
        ),
        sources=sources,
        destination_image=ImageMetadataSchema(
            image_search_url=BookingLinkBuilder.google_images_search_url(
                destination, category="travel"
            )
        ),
        synthesis_status=SynthesisStatus.INCOMPLETE,
        research_notes=notes[:8],
        last_researched_at=datetime.now(UTC),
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


def _pick_single_option_cost(
    *,
    hotels: list[HotelOption],
    routes: list[TransportRouteOption],
    primary_currency: str | None,
    days: int,
    nights: int,
    travellers: int,
    rooms: int,
) -> tuple[BudgetBreakdownItem | None, BudgetBreakdownItem | None, list[str]]:
    """Resolve at most one hotel and one route for budget aggregation (no double counting)."""
    notes: list[str] = []
    hotel_item: BudgetBreakdownItem | None = None
    priced_hotels = [
        h
        for h in hotels
        if h.price_per_night is not None
        and h.price_scope != PriceScope.UNKNOWN
        and (
            not primary_currency or not h.currency or h.currency.upper() == primary_currency.upper()
        )
    ]
    if priced_hotels:
        selected_hotel = next((h for h in priced_hotels if h.is_selected), None)
        if selected_hotel is None:
            budget_fit = [h for h in priced_hotels if h.matches_budget is True]
            pool = budget_fit or priced_hotels
            selected_hotel = min(pool, key=lambda h: h.price_per_night or float("inf"))
            notes.append(
                f"Accommodation estimate uses {selected_hotel.name} "
                f"({nights} nights x {rooms} room(s)); alternative hotels excluded."
            )
        else:
            notes.append(
                f"Accommodation uses your selected stay: {selected_hotel.name} "
                f"({nights} nights x {rooms} room(s))."
            )
        total_h = normalize_line_item_amount(
            amount=selected_hotel.price_per_night,
            scope=selected_hotel.price_scope.value,
            days=days,
            nights=nights,
            travellers=travellers,
            rooms=rooms,
        )
        if total_h is not None:
            hotel_item = BudgetBreakdownItem(
                category="Accommodation",
                amount=selected_hotel.price_per_night,
                currency=selected_hotel.currency or primary_currency,
                scope=selected_hotel.price_scope,
                is_missing=False,
                note=f"{selected_hotel.name} (~{selected_hotel.price_per_night:.0f}/night)",
            )

    route_item: BudgetBreakdownItem | None = None
    priced_routes = [
        r
        for r in routes
        if r.price_amount is not None
        and r.price_scope != PriceScope.UNKNOWN
        and (
            not primary_currency
            or not r.price_currency
            or r.price_currency.upper() == primary_currency.upper()
        )
    ]
    if priced_routes:
        selected_route = next((r for r in priced_routes if r.is_selected), None)
        if selected_route is None:
            selected_route = min(priced_routes, key=lambda r: r.price_amount or float("inf"))
            notes.append(
                f"Travel estimate uses baseline {selected_route.mode} option; "
                "alternative routes excluded."
            )
        else:
            notes.append(
                f"Travel estimate uses your selected {selected_route.mode} option"
                + (f" ({selected_route.operator})" if selected_route.operator else "")
                + "."
            )
        total_r = normalize_line_item_amount(
            amount=selected_route.price_amount,
            scope=selected_route.price_scope.value,
            days=days,
            nights=nights,
            travellers=travellers,
            rooms=rooms,
        )
        if total_r is not None:
            route_dep = selected_route.departure_location or ""
            route_arr = selected_route.arrival_location or ""
            route_item = BudgetBreakdownItem(
                category="Flights & Rail",
                amount=selected_route.price_amount,
                currency=selected_route.price_currency or primary_currency,
                scope=selected_route.price_scope,
                is_missing=False,
                note=f"{selected_route.mode}: {route_dep} -> {route_arr}".strip(),
            )
    return hotel_item, route_item, notes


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

    days = max(1, requirements.duration_days or 3)
    nights = max(1, days - 1) if days > 1 else 1
    travellers = max(1, requirements.travellers or 1)
    rooms = max(1, (travellers + 1) // 2)
    primary_currency = draft.currency or (stated.currency if stated else None)

    notes: list[str] = []
    notes.extend(_budget_consistency_notes(draft, travellers=requirements.travellers))

    chosen_hotel_item, chosen_route_item, selection_notes = _pick_single_option_cost(
        hotels=list(hotels),
        routes=list(routes),
        primary_currency=primary_currency,
        days=days,
        nights=nights,
        travellers=travellers,
        rooms=rooms,
    )
    has_explicit_hotel = any(h.is_selected for h in hotels)
    has_explicit_route = any(r.is_selected for r in routes)

    # Normalize breakdown items via BudgetAggregationService
    normalized_items: list[BudgetLineItem] = []
    reconciled_breakdown: list[BudgetBreakdownItem] = []
    breakdown_sum = 0.0
    same_currency_count = 0
    seen_cats: set[CanonicalBudgetCategory] = set()

    for item in draft.breakdown:
        cat = classify_budget_category(item.category)
        if (
            cat == CanonicalBudgetCategory.ACCOMMODATION
            and chosen_hotel_item
            and (has_explicit_hotel or item.amount is None or item.is_missing)
        ):
            item = chosen_hotel_item
            chosen_hotel_item = None
        elif (
            cat == CanonicalBudgetCategory.FLIGHTS
            and chosen_route_item
            and (has_explicit_route or item.amount is None or item.is_missing)
        ):
            item = chosen_route_item
            chosen_route_item = None

        seen_cats.add(cat)
        item_curr = (item.currency or primary_currency or "USD").upper()
        scope_val = item.scope.value if isinstance(item.scope, PriceScope) else str(item.scope)
        norm_total = normalize_line_item_amount(
            amount=item.amount,
            scope=scope_val,
            days=days,
            nights=nights,
            travellers=travellers,
            rooms=rooms,
        )
        is_missing = item.is_missing or norm_total is None or scope_val == PriceScope.UNKNOWN.value

        if norm_total is not None and primary_currency and item_curr == primary_currency.upper():
            breakdown_sum += norm_total
            same_currency_count += 1

        normalized_items.append(
            BudgetLineItem(
                category=cat,
                label=item.category,
                unit_amount=item.amount,
                total_amount=norm_total,
                currency=item_curr,
                scope=scope_val,
                is_missing=is_missing,
                note=item.note,
            )
        )
        reconciled_breakdown.append(
            item.model_copy(
                update={
                    "currency": item.currency or primary_currency,
                    "is_missing": is_missing,
                    "amount": round(norm_total, 2) if norm_total is not None else None,
                }
            )
        )

    for extra_cat, extra_item in (
        (CanonicalBudgetCategory.ACCOMMODATION, chosen_hotel_item),
        (CanonicalBudgetCategory.FLIGHTS, chosen_route_item),
    ):
        if extra_item is not None and extra_cat not in seen_cats:
            item_curr = (extra_item.currency or primary_currency or "USD").upper()
            extra_total = normalize_line_item_amount(
                amount=extra_item.amount,
                scope=extra_item.scope.value,
                days=days,
                nights=nights,
                travellers=travellers,
                rooms=rooms,
            )
            if (
                extra_total is not None
                and primary_currency
                and item_curr == primary_currency.upper()
            ):
                breakdown_sum += extra_total
                same_currency_count += 1
            normalized_items.append(
                BudgetLineItem(
                    category=extra_cat,
                    label=extra_item.category,
                    unit_amount=extra_item.amount,
                    total_amount=extra_total,
                    currency=item_curr,
                    scope=extra_item.scope.value,
                    is_missing=extra_total is None,
                    note=extra_item.note,
                )
            )
            reconciled_breakdown.append(
                extra_item.model_copy(
                    update={
                        "amount": round(extra_total, 2) if extra_total is not None else None,
                        "is_missing": extra_total is None,
                    }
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
    budget_payload["total_estimate"] = effective_total
    budget_payload["per_person_estimate"] = effective_per_person
    budget_payload["breakdown"] = [item.model_dump() for item in reconciled_breakdown]
    budget_payload["notes"] = deduped[:8]

    selection_note = " ".join(selection_notes)[:400] if selection_notes else None
    return (
        BudgetEstimate(
            **budget_payload,
            stated_budget=stated,
            within_budget=within_budget,
            completeness_status=completeness,
            missing_categories=missing_categories,
            remaining_budget=remaining_budget,
            unconverted_currencies=analysis.unconverted_currencies if analysis else {},
        ),
        selection_note,
    )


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
                currency=item.currency,
                scope=PriceScope.ONE_TIME,
                is_missing=item.is_missing,
                note=item.note,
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
    return content.model_copy(
        update={
            "accommodation": content.accommodation.model_copy(update={"hotels": updated_hotels}),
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
    travellers: int | None,
) -> list[str]:
    """Flag internally inconsistent estimates instead of trusting them blindly."""
    notes: list[str] = []
    breakdown_total = sum(item.amount for item in draft.breakdown if item.amount is not None)
    if draft.total_estimate and breakdown_total > 0:
        difference = abs(draft.total_estimate - breakdown_total)
        if difference / max(draft.total_estimate, breakdown_total) > 0.25:
            notes.append(
                "The estimated total differs from the sum of the category estimates, "
                "so treat the overall figure as approximate."
            )
    if draft.total_estimate and draft.per_person_estimate and travellers and travellers > 0:
        expected = draft.per_person_estimate * travellers
        difference = abs(draft.total_estimate - expected)
        if difference / max(draft.total_estimate, expected) > 0.25:
            notes.append(
                "The per-person and total estimates are not fully consistent; "
                "confirm the final cost before booking."
            )
    return notes


__all__ = ["apply_booking_selection", "assemble_research", "build_incomplete_research"]
