"""Authoritative budget aggregation and soft-constraint optimization service.

Used uniformly across Research synthesis assembly, Itinerary generation, and
the Budget workspace view so category sums, totals, currency handling, and
completeness status never contradict each other.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any

from planmytravel.planning.interfaces import ItineraryPlan, PlanningConstraints


class CanonicalBudgetCategory(enum.StrEnum):
    FLIGHTS = "flights"
    ACCOMMODATION = "accommodation"
    FOOD = "food"
    LOCAL_TRANSPORT = "local_transport"
    INTERCITY_TRANSPORT = "intercity_transport"
    ACTIVITIES = "activities"
    EXPERIENCES = "experiences"
    OTHER = "other"


CATEGORY_DISPLAY_NAMES: dict[CanonicalBudgetCategory, str] = {
    CanonicalBudgetCategory.FLIGHTS: "Flights & Rail",
    CanonicalBudgetCategory.ACCOMMODATION: "Accommodation",
    CanonicalBudgetCategory.FOOD: "Food & Dining",
    CanonicalBudgetCategory.LOCAL_TRANSPORT: "Local Transport",
    CanonicalBudgetCategory.INTERCITY_TRANSPORT: "Intercity & Day-Trip Transfers",
    CanonicalBudgetCategory.ACTIVITIES: "Activities & Entry Fees",
    CanonicalBudgetCategory.EXPERIENCES: "Experiences & Tours",
    CanonicalBudgetCategory.OTHER: "Other Expenses",
}


def classify_budget_category(raw_category: str) -> CanonicalBudgetCategory:
    """Normalize free-form category labels into canonical budget categories."""
    low = raw_category.lower()
    if any(k in low for k in ("flight", "airfare", "air ticket", "rail", "train")):
        return CanonicalBudgetCategory.FLIGHTS
    if any(k in low for k in ("hotel", "stay", "lodging", "accommodation", "resort", "hostel")):
        return CanonicalBudgetCategory.ACCOMMODATION
    if any(k in low for k in ("food", "meal", "dining", "restaurant", "drink", "cafe")):
        return CanonicalBudgetCategory.FOOD
    if any(k in low for k in ("airport", "intercity", "excursion", "day-trip", "day trip", "cab")):
        return CanonicalBudgetCategory.INTERCITY_TRANSPORT
    if any(k in low for k in ("transport", "taxi", "transit", "bus", "metro", "scooter")):
        return CanonicalBudgetCategory.LOCAL_TRANSPORT
    if any(k in low for k in ("experience", "tour", "trek", "safari", "workshop")):
        return CanonicalBudgetCategory.EXPERIENCES
    if any(k in low for k in ("activit", "attraction", "entry", "ticket", "museum", "sightseeing")):
        return CanonicalBudgetCategory.ACTIVITIES
    return CanonicalBudgetCategory.OTHER


def normalize_line_item_amount(
    *,
    amount: float | None,
    scope: str,
    days: int,
    nights: int,
    travellers: int,
    rooms: int,
) -> float | None:
    """Normalize a scoped cost estimate into a total trip amount.

    Unknown price scopes are excluded from definitive totals and return None.
    """
    if amount is None:
        return None
    s = (scope or "one_time").lower().strip()
    if s == "unknown":
        return None
    if s == "per_person":
        return amount * max(1, travellers)
    if s == "per_room_per_night":
        return amount * max(1, rooms) * max(1, nights)
    if s == "daily":
        return amount * max(1, days)
    if s == "round_trip":
        # Per-traveller round-trip fare unless explicitly scoped per_group
        return amount * max(1, travellers)
    # "one_time", "per_group", "total" represent full-trip / vehicle amounts
    return amount


@dataclass(frozen=True)
class BudgetLineItem:
    """Single normalized budget item with explicit currency, scope, and source status."""

    category: CanonicalBudgetCategory
    label: str
    unit_amount: float | None
    total_amount: float | None
    currency: str
    scope: str = "one_time"
    is_missing: bool = False
    is_estimated: bool = True
    note: str | None = None


@dataclass(frozen=True)
class BudgetCategoryTotal:
    category: str
    amount: float
    percentage: float
    currency: str = "USD"
    scope: str = "total"
    is_missing: bool = False
    note: str | None = None


@dataclass(frozen=True)
class BudgetAnalysis:
    """Detailed, scope-normalized financial breakdown and completeness evaluation."""

    total_cost: float
    budget_limit: float | None
    currency: str
    is_within_budget: bool | None
    deviation_amount: float
    deviation_percentage: float
    completeness_status: str = "partial"  # "complete" | "partial" | "incomplete"
    missing_categories: list[str] = field(default_factory=list)
    remaining_budget: float | None = None
    unconverted_currencies: dict[str, float] = field(default_factory=dict)
    breakdown: list[BudgetCategoryTotal] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    explanation: str = ""

    def to_metadata(self) -> dict[str, Any]:
        return {
            "total_estimated_cost": round(self.total_cost, 2),
            "budget_limit": self.budget_limit,
            "currency": self.currency,
            "is_within_budget": self.is_within_budget,
            "deviation_amount": round(self.deviation_amount, 2),
            "deviation_percentage": round(self.deviation_percentage, 1),
            "completeness_status": self.completeness_status,
            "missing_categories": self.missing_categories,
            "remaining_budget": (
                round(self.remaining_budget, 2) if self.remaining_budget is not None else None
            ),
            "unconverted_currencies": {
                k: round(v, 2) for k, v in self.unconverted_currencies.items()
            },
            "breakdown": [
                {
                    "category": b.category,
                    "amount": round(b.amount, 2),
                    "percentage": round(b.percentage, 1),
                    "currency": b.currency,
                    "scope": b.scope,
                    "is_missing": b.is_missing,
                    "note": b.note,
                }
                for b in self.breakdown
            ],
            "suggestions": self.suggestions,
            "explanation": self.explanation,
        }


class BudgetAggregationService:
    """Single source of truth for trip budget calculation across Research and Itinerary."""

    @classmethod
    def aggregate(
        cls,
        *,
        line_items: list[BudgetLineItem],
        primary_currency: str,
        budget_limit: float | None,
        budget_basis: str | None,
        days: int,
        travellers: int,
        require_accommodation: bool = True,
        require_arrival_transport: bool = False,
    ) -> BudgetAnalysis:
        """Aggregate scoped line items without currency mixing or hiding missing expenses."""
        currency = (primary_currency or "USD").upper()
        travellers_count = max(1, travellers)
        days_count = max(1, days)

        totals_by_cat: dict[CanonicalBudgetCategory, float] = {}
        notes_by_cat: dict[CanonicalBudgetCategory, list[str]] = {}
        missing_by_cat: set[CanonicalBudgetCategory] = set()
        unconverted: dict[str, float] = {}

        for item in line_items:
            item_curr = (item.currency or currency).upper()
            if item.is_missing or item.total_amount is None:
                missing_by_cat.add(item.category)
                if item.note:
                    notes_by_cat.setdefault(item.category, []).append(item.note)
                continue

            if item_curr != currency:
                unconverted[item_curr] = unconverted.get(item_curr, 0.0) + item.total_amount
                notes_by_cat.setdefault(item.category, []).append(
                    f"Includes {item.total_amount:.0f} {item_curr} (not converted)."
                )
                continue

            totals_by_cat[item.category] = totals_by_cat.get(item.category, 0.0) + item.total_amount
            if item.note:
                notes_by_cat.setdefault(item.category, []).append(item.note)

        # Check core completeness requirements
        missing_labels: list[str] = []
        for cat in sorted(missing_by_cat, key=lambda c: c.value):
            missing_labels.append(CATEGORY_DISPLAY_NAMES[cat])

        if require_accommodation and CanonicalBudgetCategory.ACCOMMODATION not in totals_by_cat:
            label = CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.ACCOMMODATION]
            if label not in missing_labels:
                missing_labels.append(label)

        if require_arrival_transport and CanonicalBudgetCategory.FLIGHTS not in totals_by_cat:
            label = CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.FLIGHTS]
            if label not in missing_labels:
                missing_labels.append(label)

        if CanonicalBudgetCategory.FOOD not in totals_by_cat:
            label = CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.FOOD]
            if label not in missing_labels:
                missing_labels.append(label)

        grand_total = round(sum(totals_by_cat.values()), 2)

        # Determine completeness status
        major_missing = (
            (require_accommodation and CanonicalBudgetCategory.ACCOMMODATION not in totals_by_cat)
            or (require_arrival_transport and CanonicalBudgetCategory.FLIGHTS not in totals_by_cat)
            or (CanonicalBudgetCategory.FOOD not in totals_by_cat)
        )
        if major_missing or unconverted:
            completeness = "incomplete"
        elif missing_labels:
            completeness = "partial"
        else:
            completeness = "complete"

        # Build breakdown ordered consistently
        breakdown: list[BudgetCategoryTotal] = []
        for cat in CanonicalBudgetCategory:
            amt = totals_by_cat.get(cat)
            cat_missing = (
                cat in missing_by_cat
                or (
                    cat == CanonicalBudgetCategory.ACCOMMODATION
                    and require_accommodation
                    and amt is None
                )
                or (cat == CanonicalBudgetCategory.FOOD and amt is None)
            )
            if amt is None and not cat_missing:
                continue
            val = amt or 0.0
            pct = (val / grand_total) * 100.0 if grand_total > 0 else 0.0
            cat_note = "; ".join(dict.fromkeys(notes_by_cat.get(cat, []))) or None
            breakdown.append(
                BudgetCategoryTotal(
                    category=CATEGORY_DISPLAY_NAMES[cat],
                    amount=round(val, 2),
                    percentage=round(pct, 1),
                    currency=currency,
                    scope="total",
                    is_missing=cat_missing,
                    note=cat_note,
                )
            )

        # Evaluate against stated budget
        effective_limit = budget_limit
        if effective_limit is not None and budget_basis == "per_person":
            effective_limit = effective_limit * travellers_count

        if effective_limit is None or effective_limit <= 0:
            if completeness == "incomplete":
                missing_str = ", ".join(missing_labels)
                explanation = (
                    f"Partial estimated spending is {grand_total:,.0f} {currency} across "
                    f"{days_count} day(s) for {travellers_count} traveler(s). "
                    f"Missing or unverified: {missing_str}."
                )
            else:
                explanation = (
                    f"Estimated total trip spending is {grand_total:,.0f} {currency} across "
                    f"{days_count} day(s) for {travellers_count} traveler(s)."
                )
            return BudgetAnalysis(
                total_cost=grand_total,
                budget_limit=budget_limit,
                currency=currency,
                is_within_budget=None,
                deviation_amount=0.0,
                deviation_percentage=0.0,
                completeness_status=completeness,
                missing_categories=missing_labels,
                remaining_budget=None,
                unconverted_currencies=unconverted,
                breakdown=breakdown,
                suggestions=[],
                explanation=explanation,
            )

        deviation = round(grand_total - effective_limit, 2)
        dev_pct = round((deviation / effective_limit) * 100.0, 1)
        suggestions: list[str] = []

        if deviation > 0:
            is_within: bool | None = False
            remaining: float | None = None
            explanation = (
                f"Estimated cost ({grand_total:,.0f} {currency}) exceeds your target budget "
                f"({effective_limit:,.0f} {currency}) by approximately {deviation:,.0f} {currency} "
                f"(+{dev_pct:.1f}%)."
            )
            if missing_labels:
                explanation += f" Note: {', '.join(missing_labels)} remain unpriced."
            suggestions = cls._build_savings_suggestions(
                totals_by_cat=totals_by_cat, effective_limit=effective_limit
            )
        elif completeness == "incomplete":
            # Never claim "within budget" or show a misleading buffer when major items are missing!
            is_within = None
            remaining = None
            missing_str = ", ".join(missing_labels)
            explanation = (
                f"Partial estimate ({grand_total:,.0f} {currency}) is incomplete — "
                f"missing {missing_str}. Budget fit cannot be confirmed until all major expenses "
                f"are estimated."
            )
        else:
            is_within = True
            remaining = round(abs(deviation), 2)
            qualifier = " (some minor entry fees unverified)" if missing_labels else ""
            explanation = (
                f"Estimated cost ({grand_total:,.0f} {currency}) is within your budget of "
                f"{effective_limit:,.0f} {currency}{qualifier}, leaving approximately "
                f"{remaining:,.0f} {currency} buffer."
            )

        return BudgetAnalysis(
            total_cost=grand_total,
            budget_limit=effective_limit,
            currency=currency,
            is_within_budget=is_within,
            deviation_amount=deviation,
            deviation_percentage=dev_pct,
            completeness_status=completeness,
            missing_categories=missing_labels,
            remaining_budget=remaining,
            unconverted_currencies=unconverted,
            breakdown=breakdown,
            suggestions=suggestions,
            explanation=explanation,
        )

    @staticmethod
    def _build_savings_suggestions(
        *,
        totals_by_cat: dict[CanonicalBudgetCategory, float],
        effective_limit: float,
    ) -> list[str]:
        suggestions: list[str] = []
        if totals_by_cat.get(CanonicalBudgetCategory.ACCOMMODATION, 0.0) > effective_limit * 0.45:
            suggestions.append(
                "Compare guesthouses, homestays, or slightly off-center stays "
                "to trim nightly lodging costs."
            )
        if (
            totals_by_cat.get(CanonicalBudgetCategory.ACTIVITIES, 0.0)
            + totals_by_cat.get(CanonicalBudgetCategory.EXPERIENCES, 0.0)
            > effective_limit * 0.3
        ):
            suggestions.append(
                "Consider city attraction passes or mix paid tours with free walks and parks."
            )
        if totals_by_cat.get(CanonicalBudgetCategory.FOOD, 0.0) > effective_limit * 0.35:
            suggestions.append(
                "Balance sit-down dining with popular local markets and neighborhood cafés."
            )
        if (
            totals_by_cat.get(CanonicalBudgetCategory.LOCAL_TRANSPORT, 0.0)
            + totals_by_cat.get(CanonicalBudgetCategory.INTERCITY_TRANSPORT, 0.0)
            > effective_limit * 0.2
        ):
            suggestions.append(
                "Use shared taxis, state buses, or transit passes instead of private charters."
            )
        if not suggestions:
            suggestions.append(
                "Adjust accommodation tier or prioritize top must-visit spots "
                "to align with your target budget."
            )
        return suggestions


class SoftBudgetOptimizer:
    """Analyzes itinerary + research costs with unified scope-aware aggregation."""

    def __init__(
        self,
        daily_meal_estimate_usd: float | None = None,
        daily_transit_estimate_usd: float | None = None,
    ) -> None:
        self.daily_meal_estimate_usd = daily_meal_estimate_usd
        self.daily_transit_estimate_usd = daily_transit_estimate_usd

    def analyze_and_optimize(
        self,
        plan: ItineraryPlan,
        constraints: PlanningConstraints,
        *,
        research_data: dict[str, Any] | None = None,
    ) -> tuple[float, BudgetAnalysis]:
        """Reconcile scheduled itinerary items with researched travel/stay/food costs."""
        currency = (constraints.budget_currency or plan.currency or "USD").upper()
        travellers = max(1, constraints.travellers)
        num_days = max(1, len(plan.days))
        nights = max(1, num_days - 1) if num_days > 1 else 1
        rooms = max(1, (travellers + 1) // 2)

        line_items: list[BudgetLineItem] = []

        # 1. Extract non-activity macro expenses from Research (flights, hotels, transfers, food)
        research_has_food = False
        research_has_local_transport = False
        research_has_accommodation = False
        research_has_flights = False

        if research_data:
            budget_block = research_data.get("budget") or {}
            research_curr = (budget_block.get("currency") or currency).upper()
            for raw_item in budget_block.get("breakdown") or []:
                cat_str = str(raw_item.get("category") or "")
                cat = classify_budget_category(cat_str)
                # Activities are computed directly from the scheduled itinerary below
                if cat in (
                    CanonicalBudgetCategory.ACTIVITIES,
                    CanonicalBudgetCategory.EXPERIENCES,
                ):
                    continue
                raw_amt = raw_item.get("amount")
                item_curr = (raw_item.get("currency") or research_curr).upper()
                scope = str(raw_item.get("scope") or "one_time")
                norm_amt = normalize_line_item_amount(
                    amount=float(raw_amt) if raw_amt is not None else None,
                    scope=scope,
                    days=num_days,
                    nights=nights,
                    travellers=travellers,
                    rooms=rooms,
                )
                is_missing = bool(raw_item.get("is_missing")) or norm_amt is None
                if cat == CanonicalBudgetCategory.FOOD and not is_missing:
                    research_has_food = True
                elif cat == CanonicalBudgetCategory.LOCAL_TRANSPORT and not is_missing:
                    research_has_local_transport = True
                elif cat == CanonicalBudgetCategory.ACCOMMODATION and not is_missing:
                    research_has_accommodation = True
                elif cat == CanonicalBudgetCategory.FLIGHTS and not is_missing:
                    research_has_flights = True

                line_items.append(
                    BudgetLineItem(
                        category=cat,
                        label=cat_str or CATEGORY_DISPLAY_NAMES[cat],
                        unit_amount=float(raw_amt) if raw_amt is not None else None,
                        total_amount=norm_amt,
                        currency=item_curr,
                        scope=scope,
                        is_missing=is_missing,
                        note=raw_item.get("note"),
                    )
                )

            # Fallback to selected or lowest-cost hotel when breakdown lacks accommodation
            if not research_has_accommodation:
                hotels = (research_data.get("accommodation") or {}).get("hotels") or []
                priced_hotels = [
                    h
                    for h in hotels
                    if h.get("price_per_night") is not None
                    and (h.get("currency") or currency).upper() == currency
                    and str(h.get("price_scope") or "per_room_per_night").lower() != "unknown"
                ]
                if priced_hotels:
                    chosen_hotel = next(
                        (h for h in priced_hotels if h.get("is_selected")),
                        None,
                    ) or min(priced_hotels, key=lambda h: float(h["price_per_night"]))
                    nightly = float(chosen_hotel["price_per_night"])
                    hotel_scope = str(chosen_hotel.get("price_scope") or "per_room_per_night")
                    hotel_total = normalize_line_item_amount(
                        amount=nightly,
                        scope=hotel_scope,
                        days=num_days,
                        nights=nights,
                        travellers=travellers,
                        rooms=rooms,
                    )
                    if hotel_total is not None:
                        selection_kind = (
                            "Selected" if chosen_hotel.get("is_selected") else "Baseline"
                        )
                        line_items.append(
                            BudgetLineItem(
                                category=CanonicalBudgetCategory.ACCOMMODATION,
                                label=f"Hotel ({nights} nights)",
                                unit_amount=nightly,
                                total_amount=hotel_total,
                                currency=currency,
                                scope=hotel_scope,
                                note=(
                                    f"{selection_kind} stay: {chosen_hotel.get('name')} "
                                    f"(~{nightly:.0f} {currency}/{hotel_scope.replace('_', ' ')})."
                                ),
                            )
                        )
                        research_has_accommodation = True

            # Fallback to selected or baseline researched route when breakdown lacks flights/rail
            if not research_has_flights and constraints.departure_location:
                routes = (research_data.get("transportation") or {}).get("routes") or []
                priced_routes = [
                    r
                    for r in routes
                    if r.get("price_amount") is not None
                    and (r.get("price_currency") or currency).upper() == currency
                    and str(r.get("price_scope") or "round_trip").lower() != "unknown"
                ]
                if priced_routes:
                    chosen_route = next(
                        (r for r in priced_routes if r.get("is_selected")),
                        None,
                    ) or min(priced_routes, key=lambda r: float(r["price_amount"]))
                    fare = float(chosen_route["price_amount"])
                    route_scope = str(chosen_route.get("price_scope") or "round_trip")
                    route_total = normalize_line_item_amount(
                        amount=fare,
                        scope=route_scope,
                        days=num_days,
                        nights=nights,
                        travellers=travellers,
                        rooms=rooms,
                    )
                    if route_total is not None:
                        selection_kind = (
                            "Selected" if chosen_route.get("is_selected") else "Baseline"
                        )
                        dep_loc = chosen_route.get("departure_location", "")
                        arr_loc = chosen_route.get("arrival_location", "")
                        line_items.append(
                            BudgetLineItem(
                                category=CanonicalBudgetCategory.FLIGHTS,
                                label=(
                                    f"{chosen_route.get('mode', 'Travel')} "
                                    f"({dep_loc} -> {arr_loc})"
                                ),
                                unit_amount=fare,
                                total_amount=route_total,
                                currency=currency,
                                scope=route_scope,
                                note=(
                                    f"{selection_kind} transport option; "
                                    "alternatives excluded from total."
                                ),
                            )
                        )
                        research_has_flights = True

        # 2. Aggregate scheduled itinerary activities, meals, and transfers
        unknown_activity_costs: list[str] = []
        scheduled_meals_sum = 0.0
        scheduled_meals_has_price = False
        scheduled_transit_sum = 0.0
        scheduled_transit_has_price = False

        for day in plan.days:
            for act in day.activities:
                act_curr = (act.currency or currency).upper()
                cost = act.cost_amount
                is_meal = act.activity_type == "meal" or bool(act.metadata.get("is_meal"))
                is_transport = act.activity_type == "transport"
                is_excursion = bool(act.metadata.get("is_excursion"))

                if is_meal:
                    if cost is not None and cost > 0 and act_curr == currency:
                        scheduled_meals_sum += cost * travellers
                        scheduled_meals_has_price = True
                elif is_transport:
                    if cost is not None and cost > 0 and act_curr == currency:
                        scheduled_transit_sum += cost
                        scheduled_transit_has_price = True
                elif act.activity_type in ("activity", "attraction", "relaxation"):
                    if cost is None:
                        # Do not silently count unknown paid entry fees as 0
                        if not act.metadata.get("is_free_assumption"):
                            unknown_activity_costs.append(act.title)
                    else:
                        cat = (
                            CanonicalBudgetCategory.EXPERIENCES
                            if is_excursion
                            else CanonicalBudgetCategory.ACTIVITIES
                        )
                        line_items.append(
                            BudgetLineItem(
                                category=cat,
                                label=act.title,
                                unit_amount=cost,
                                total_amount=cost * travellers,
                                currency=act_curr,
                                scope="per_person",
                                is_missing=False,
                            )
                        )

        # Ensure food and local transport aren't double-counted if Research already estimated them
        if not research_has_food:
            if scheduled_meals_has_price:
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.FOOD,
                        label="Food & Dining",
                        unit_amount=scheduled_meals_sum,
                        total_amount=scheduled_meals_sum,
                        currency=currency,
                        scope="one_time",
                    )
                )
            elif self.daily_meal_estimate_usd is not None and currency == "USD":
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.FOOD,
                        label="Food & Dining (Estimated)",
                        unit_amount=self.daily_meal_estimate_usd,
                        total_amount=self.daily_meal_estimate_usd * num_days * travellers,
                        currency="USD",
                        scope="daily",
                    )
                )
            else:
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.FOOD,
                        label="Food & Dining",
                        unit_amount=None,
                        total_amount=None,
                        currency=currency,
                        is_missing=True,
                        note="Local dining cost estimate not yet verified.",
                    )
                )

        if not research_has_local_transport:
            if scheduled_transit_has_price:
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.LOCAL_TRANSPORT,
                        label="Local Transport",
                        unit_amount=scheduled_transit_sum,
                        total_amount=scheduled_transit_sum,
                        currency=currency,
                        scope="one_time",
                    )
                )
            elif self.daily_transit_estimate_usd is not None and currency == "USD":
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.LOCAL_TRANSPORT,
                        label="Local Transport (Estimated)",
                        unit_amount=self.daily_transit_estimate_usd,
                        total_amount=self.daily_transit_estimate_usd * num_days * travellers,
                        currency="USD",
                        scope="daily",
                    )
                )

        if unknown_activity_costs:
            line_items.append(
                BudgetLineItem(
                    category=CanonicalBudgetCategory.ACTIVITIES,
                    label="Unpriced activities",
                    unit_amount=None,
                    total_amount=None,
                    currency=currency,
                    is_missing=True,
                    note=(
                        "Entry/tour pricing unverified for: "
                        f"{', '.join(unknown_activity_costs[:4])}"
                    ),
                )
            )

        require_flights = bool(constraints.departure_location and not research_has_flights)
        analysis = BudgetAggregationService.aggregate(
            line_items=line_items,
            primary_currency=currency,
            budget_limit=constraints.budget_amount,
            budget_basis=constraints.budget_basis,
            days=num_days,
            travellers=travellers,
            require_accommodation=True,
            require_arrival_transport=require_flights
            or bool(research_data and constraints.departure_location),
        )
        return analysis.total_cost, analysis


__all__ = [
    "CATEGORY_DISPLAY_NAMES",
    "BudgetAggregationService",
    "BudgetAnalysis",
    "BudgetCategoryTotal",
    "BudgetLineItem",
    "CanonicalBudgetCategory",
    "SoftBudgetOptimizer",
    "classify_budget_category",
    "normalize_line_item_amount",
]
