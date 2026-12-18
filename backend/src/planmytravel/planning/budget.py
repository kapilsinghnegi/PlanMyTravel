"""Authoritative budget aggregation and soft-constraint optimization service.

Used uniformly across Research synthesis assembly, Itinerary generation, and
the Budget workspace view so category sums, totals, currency handling, and
completeness status never contradict each other.
"""

from __future__ import annotations

import datetime as dt
import enum
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from planmytravel.planning.interfaces import ItineraryPlan, PlanningConstraints
from planmytravel.planning.money import FX_INDICATIVE_DISCLAIMER, FXRateTable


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
    if any(k in low for k in ("local transport", "local transit")):
        return CanonicalBudgetCategory.LOCAL_TRANSPORT
    if any(k in low for k in ("airport", "intercity", "excursion", "day-trip", "day trip", "cab")):
        return CanonicalBudgetCategory.INTERCITY_TRANSPORT
    if any(k in low for k in ("transport", "taxi", "transit", "bus", "metro", "scooter")):
        return CanonicalBudgetCategory.LOCAL_TRANSPORT
    if any(k in low for k in ("experience", "tour", "trek", "safari", "workshop")):
        return CanonicalBudgetCategory.EXPERIENCES
    if any(k in low for k in ("activit", "attraction", "entry", "ticket", "museum", "sightseeing")):
        return CanonicalBudgetCategory.ACTIVITIES
    return CanonicalBudgetCategory.OTHER


_CURRENCY_SYMBOLS: dict[str, str] = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "KRW": "₩",
    "VND": "₫",
    "THB": "฿",
    "CAD": "C$",
    "AUD": "A$",
    "SGD": "S$",
    "CNY": "CN¥",
}


def format_currency_amount(amount: float | Decimal, currency: str) -> str:
    """Format an integer/decimal amount with currency symbol for calculation labels."""
    curr = (currency or "USD").upper()
    symbol = _CURRENCY_SYMBOLS.get(curr)
    dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rounded = float(dec)
    num_str = f"{round(rounded):,}" if rounded.is_integer() else f"{rounded:,.2f}"
    if symbol:
        return f"{symbol}{num_str}"
    return f"{curr} {num_str}"


def _coerce_iso_date(value: dt.date | str | None) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str) and len(value.strip()) >= 10:
        try:
            return dt.date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


@dataclass(frozen=True)
class StayParameters:
    """Authoritative resolved days, nights, travellers, and room counts with assumptions."""

    days: int
    nights: int
    nights_source: str  # "explicit_dates" | "explicit_nights" | "derived_from_days"
    nights_assumption: str | None
    travellers: int
    rooms: int
    rooms_source: str  # "explicit" | "default_assumption"
    rooms_assumption: str | None

    @property
    def assumptions(self) -> list[str]:
        return [a for a in (self.nights_assumption, self.rooms_assumption) if a]


def resolve_stay_parameters(
    *,
    days: int | None = None,
    start_date: dt.date | str | None = None,
    end_date: dt.date | str | None = None,
    explicit_nights: int | None = None,
    travellers: int | None = None,
    explicit_rooms: int | None = None,
) -> StayParameters:
    """Derive consistent days, nights, and rooms without silent arbitrary multipliers.

    Precedence for nights:
    1. Explicit check-in and check-out dates (``end_date > start_date``) -> exact calendar nights.
    2. Explicitly supplied ``duration_nights``.
    3. Documented fallback from ``duration_days``: ``max(1, days - 1)`` for multi-day trips,
       ``1`` for 1-day stays.

    Precedence for rooms:
    1. Explicitly supplied ``rooms``.
    2. Documented double-occupancy assumption: ``max(1, (travellers + 1) // 2)``.
    """
    parsed_start = _coerce_iso_date(start_date)
    parsed_end = _coerce_iso_date(end_date)
    travellers_count = max(1, int(travellers or 1))

    if parsed_start and parsed_end and parsed_end > parsed_start:
        resolved_nights = max(1, (parsed_end - parsed_start).days)
        nights_source = "explicit_dates"
        nights_assumption = None
        resolved_days = max(1, int(days)) if days and days > 0 else resolved_nights + 1
    elif explicit_nights is not None and int(explicit_nights) >= 1:
        resolved_nights = int(explicit_nights)
        nights_source = "explicit_nights"
        nights_assumption = None
        resolved_days = max(1, int(days)) if days and days > 0 else resolved_nights
    else:
        resolved_days = max(1, int(days or 3))
        resolved_nights = max(1, resolved_days - 1) if resolved_days > 1 else 1
        nights_source = "derived_from_days"
        nights_assumption = (
            f"Assumed {resolved_nights} night{'s' if resolved_nights != 1 else ''} "
            f"from {resolved_days}-day duration (no travel dates supplied)."
        )

    if explicit_rooms is not None and int(explicit_rooms) >= 1:
        resolved_rooms = int(explicit_rooms)
        rooms_source = "explicit"
        rooms_assumption = None
    else:
        resolved_rooms = max(1, (travellers_count + 1) // 2)
        rooms_source = "default_assumption"
        rooms_assumption = (
            f"Assumed {resolved_rooms} room{'s' if resolved_rooms != 1 else ''} "
            f"for {travellers_count} traveler{'s' if travellers_count != 1 else ''} "
            "(double-occupancy default)."
        )

    return StayParameters(
        days=resolved_days,
        nights=resolved_nights,
        nights_source=nights_source,
        nights_assumption=nights_assumption,
        travellers=travellers_count,
        rooms=resolved_rooms,
        rooms_source=rooms_source,
        rooms_assumption=rooms_assumption,
    )


def format_calculation_label(
    *,
    unit_amount: float | None,
    pricing_basis: str,
    currency: str,
    stay: StayParameters,
    rooms_override: int | None = None,
    nights_override: int | None = None,
) -> str | None:
    """Build a human-readable formula string explaining how a category total was computed."""
    if unit_amount is None:
        return None
    basis = (pricing_basis or "fixed_total").lower().strip()
    if basis in ("unknown", "unverified"):
        return "Price unverified"
    fmt_unit = format_currency_amount(unit_amount, currency)
    n = max(1, nights_override or stay.nights)
    r = max(1, rooms_override or stay.rooms)
    t = stay.travellers
    d = stay.days
    night_word = "night" if n == 1 else "nights"
    room_word = "room" if r == 1 else "rooms"
    day_word = "day" if d == 1 else "days"
    trav_word = "traveler" if t == 1 else "travelers"

    mul = "\u00d7"
    if basis == "per_room_per_night":
        return f"{fmt_unit} / room / night {mul} {n} {night_word} {mul} {r} {room_word}"
    if basis == "per_room_per_booking":
        return f"{fmt_unit} / room / booking {mul} {r} {room_word}"
    if basis == "per_person_per_night":
        return f"{fmt_unit} / person / night {mul} {n} {night_word} {mul} {t} {trav_word}"
    if basis in ("per_person", "round_trip"):
        return f"{fmt_unit} / person {mul} {t} {trav_word}"
    if basis == "daily":
        return f"{fmt_unit} / day {mul} {d} {day_word}"
    if basis == "per_booking":
        return f"{fmt_unit} per booking"
    if basis == "per_group":
        return f"{fmt_unit} group total"
    return f"{fmt_unit} fixed total"


def normalize_line_item_amount(
    *,
    amount: float | Decimal | None,
    scope: str,
    days: int,
    nights: int,
    travellers: int,
    rooms: int,
) -> float | None:
    """Normalize a scoped cost estimate into a total trip amount using Decimal precision.

    Unknown or unverified scopes return None and are excluded from totals.
    Per-room rates are NEVER multiplied by traveller count.
    """
    if amount is None:
        return None
    s = (scope or "one_time").lower().strip()
    if s in ("unknown", "unverified"):
        return None
    amt_dec = Decimal(str(amount))
    if s == "per_person":
        out = amt_dec * Decimal(max(1, travellers))
    elif s == "per_room_per_night":
        out = amt_dec * Decimal(max(1, rooms)) * Decimal(max(1, nights))
    elif s == "per_room_per_booking":
        out = amt_dec * Decimal(max(1, rooms))
    elif s == "per_person_per_night":
        out = amt_dec * Decimal(max(1, travellers)) * Decimal(max(1, nights))
    elif s == "daily":
        out = amt_dec * Decimal(max(1, days))
    elif s == "round_trip":
        # Per-traveller round-trip fare unless explicitly scoped per_booking / per_group
        out = amt_dec * Decimal(max(1, travellers))
    else:
        # "one_time", "per_group", "per_booking", "fixed_total", "total" represent full-trip totals
        out = amt_dec
    return float(out.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class BudgetLineItem:
    """Single normalized budget item with explicit currency, scope, and source status."""

    category: CanonicalBudgetCategory
    label: str
    unit_amount: float | None
    total_amount: float | None
    currency: str
    scope: str = "fixed_total"
    pricing_basis: str | None = None
    nights: int | None = None
    rooms: int | None = None
    travellers: int | None = None
    price_source: str = (
        "research_estimate"  # verified|research_estimate|user_entered|unverified|missing
    )
    calculation_label: str | None = None
    assumption_note: str | None = None
    is_missing: bool = False
    is_estimated: bool = True
    note: str | None = None
    original_amount: float | None = None
    original_currency: str | None = None
    fx_rate: float | None = None
    fx_rate_date: str | None = None
    fx_provider: str | None = None
    conversion_status: str | None = None
    source_ids: tuple[str, ...] = ()
    source_url: str | None = None


@dataclass(frozen=True)
class BudgetCategoryTotal:
    category: str
    amount: float
    percentage: float
    currency: str = "USD"
    scope: str = "fixed_total"
    pricing_basis: str | None = None
    unit_amount: float | None = None
    nights: int | None = None
    rooms: int | None = None
    travellers: int | None = None
    price_source: str | None = None
    calculation_label: str | None = None
    assumption_note: str | None = None
    is_missing: bool = False
    note: str | None = None
    original_amount: float | None = None
    original_currency: str | None = None
    converted_amount: float | None = None
    fx_rate: float | None = None
    fx_rate_date: str | None = None
    fx_provider: str | None = None
    conversion_status: str | None = None
    is_estimated: bool = True
    source_ids: tuple[str, ...] = ()
    source_url: str | None = None


@dataclass(frozen=True)
class BudgetAnalysis:
    """Detailed, scope-normalized financial breakdown and completeness evaluation."""

    total_cost: float
    budget_limit: float | None
    currency: str
    is_within_budget: bool | None
    deviation_amount: float
    deviation_percentage: float
    per_person_estimate: float | None = None
    nights: int | None = None
    rooms: int | None = None
    travellers: int = 1
    assumptions: list[str] = field(default_factory=list)
    completeness_status: str = "partial"  # "complete" | "partial" | "incomplete"
    missing_categories: list[str] = field(default_factory=list)
    remaining_budget: float | None = None
    unconverted_currencies: dict[str, float] = field(default_factory=dict)
    breakdown: list[BudgetCategoryTotal] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    explanation: str = ""
    verified_subtotal: float = 0.0
    estimated_subtotal: float = 0.0
    unpriced_categories: list[str] = field(default_factory=list)
    unconverted_categories: list[str] = field(default_factory=list)
    has_stale_fx: bool = False
    budget_fit_status: str = "incomplete_estimate"
    fx_disclaimer: str | None = None
    fx_rates_used: list[dict[str, Any]] = field(default_factory=list)

    def to_metadata(self) -> dict[str, Any]:
        has_priced_items = any(not item.is_missing for item in self.breakdown)
        return {
            "total_estimated_cost": (
                round(self.total_cost, 2) if has_priced_items else None
            ),
            "per_person_estimate": (
                round(self.per_person_estimate, 2) if self.per_person_estimate is not None else None
            ),
            "budget_limit": self.budget_limit,
            "currency": self.currency,
            "is_within_budget": self.is_within_budget,
            "budget_fit_status": self.budget_fit_status,
            "verified_subtotal": round(self.verified_subtotal, 2),
            "estimated_subtotal": round(self.estimated_subtotal, 2),
            "deviation_amount": round(self.deviation_amount, 2),
            "deviation_percentage": round(self.deviation_percentage, 1),
            "nights": self.nights,
            "rooms": self.rooms,
            "travellers": self.travellers,
            "assumptions": list(self.assumptions),
            "completeness_status": self.completeness_status,
            "missing_categories": self.missing_categories,
            "unpriced_categories": self.unpriced_categories,
            "unconverted_categories": self.unconverted_categories,
            "has_stale_fx": self.has_stale_fx,
            "fx_disclaimer": self.fx_disclaimer,
            "fx_rates_used": list(self.fx_rates_used),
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
                    "pricing_basis": b.pricing_basis,
                    "unit_amount": (round(b.unit_amount, 2) if b.unit_amount is not None else None),
                    "nights": b.nights,
                    "rooms": b.rooms,
                    "travellers": b.travellers,
                    "price_source": b.price_source,
                    "calculation_label": b.calculation_label,
                    "assumption_note": b.assumption_note,
                    "is_missing": b.is_missing,
                    "is_estimated": b.is_estimated,
                    "note": b.note,
                    "original_amount": b.original_amount,
                    "original_currency": b.original_currency,
                    "converted_amount": b.converted_amount,
                    "fx_rate": b.fx_rate,
                    "fx_rate_date": b.fx_rate_date,
                    "fx_provider": b.fx_provider,
                    "conversion_status": b.conversion_status,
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
        require_local_transport: bool = False,
        require_activities: bool = False,
        fx_rates: FXRateTable | None = None,
    ) -> BudgetAnalysis:
        """Aggregate scoped line items with Decimal FX conversion and strict completeness."""
        currency = (primary_currency or "USD").upper()
        travellers_count = max(1, travellers)
        days_count = max(1, days)

        totals_by_cat: dict[CanonicalBudgetCategory, Decimal] = {}
        verified_by_cat: dict[CanonicalBudgetCategory, Decimal] = {}
        estimated_by_cat: dict[CanonicalBudgetCategory, Decimal] = {}
        notes_by_cat: dict[CanonicalBudgetCategory, list[str]] = {}
        missing_by_cat: set[CanonicalBudgetCategory] = set()
        unconverted_cats: set[CanonicalBudgetCategory] = set()
        meta_by_cat: dict[CanonicalBudgetCategory, BudgetLineItem] = {}
        cat_fx_info: dict[CanonicalBudgetCategory, dict[str, Any]] = {}
        unconverted: dict[str, Decimal] = {}
        fx_rates_used_map: dict[tuple[str, str], dict[str, Any]] = {}
        has_stale_fx = False

        for item in line_items:
            item_curr = (item.currency or currency).upper()
            if item.is_missing or item.total_amount is None:
                missing_by_cat.add(item.category)
                meta_by_cat.setdefault(item.category, item)
                if item.note:
                    notes_by_cat.setdefault(item.category, []).append(item.note)
                continue

            orig_dec = Decimal(str(item.original_amount or item.total_amount)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            orig_curr = (item.original_currency or item_curr).upper()
            amt_dec = Decimal(str(item.total_amount)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

            if item_curr != currency:
                conv = (
                    fx_rates.convert(
                        amt_dec,
                        item_curr,
                        currency,
                        unit=item.pricing_basis,
                        scope=item.scope,
                        evidence_status=item.price_source,
                    )
                    if fx_rates is not None
                    else None
                )
                if conv is None or conv.converted_amount is None:
                    unconverted[item_curr] = unconverted.get(item_curr, Decimal("0")) + amt_dec
                    unconverted_cats.add(item.category)
                    meta_by_cat.setdefault(item.category, item)
                    notes_by_cat.setdefault(item.category, []).append(
                        f"Includes {format_currency_amount(amt_dec, item_curr)} "
                        f"({item_curr} -> {currency} rate unavailable)."
                    )
                    cat_fx_info[item.category] = {
                        "original_amount": float(orig_dec),
                        "original_currency": orig_curr,
                        "converted_amount": None,
                        "fx_rate": None,
                        "fx_rate_date": None,
                        "fx_provider": None,
                        "conversion_status": "unavailable",
                    }
                    continue

                converted_dec = conv.converted_amount
                is_stale_pair = conv.conversion_status == "stale"
                if is_stale_pair:
                    has_stale_fx = True
                totals_by_cat[item.category] = (
                    totals_by_cat.get(item.category, Decimal("0")) + converted_dec
                )
                # Converted research amounts are always indicative estimates, never verified.
                estimated_by_cat[item.category] = (
                    estimated_by_cat.get(item.category, Decimal("0")) + converted_dec
                )
                rate_date_str = conv.fx_rate_date.isoformat() if conv.fx_rate_date else None
                fx_rates_used_map[(item_curr, currency)] = {
                    "base_currency": item_curr,
                    "quote_currency": currency,
                    "rate": float(conv.fx_rate) if conv.fx_rate is not None else None,
                    "rate_date": rate_date_str,
                    "provider": conv.fx_provider,
                    "is_stale": is_stale_pair,
                }
                notes_by_cat.setdefault(item.category, []).append(
                    f"{format_currency_amount(amt_dec, item_curr)} converted to "
                    f"{format_currency_amount(converted_dec, currency)} "
                    f"(indicative rate{' [stale]' if is_stale_pair else ''}"
                    f"{f' on {rate_date_str}' if rate_date_str else ''})."
                )
                prev_fx = cat_fx_info.get(item.category)
                if prev_fx is None:
                    cat_fx_info[item.category] = {
                        "original_amount": float(orig_dec),
                        "original_currency": orig_curr,
                        "converted_amount": float(converted_dec),
                        "fx_rate": float(conv.fx_rate) if conv.fx_rate is not None else None,
                        "fx_rate_date": rate_date_str,
                        "fx_provider": conv.fx_provider,
                        "conversion_status": conv.conversion_status,
                    }
                elif prev_fx.get("original_currency") == orig_curr:
                    prev_fx["original_amount"] = round(
                        float(prev_fx["original_amount"] or 0) + float(orig_dec), 2
                    )
                    prev_fx["converted_amount"] = round(
                        float(prev_fx["converted_amount"] or 0) + float(converted_dec), 2
                    )
                if item.category not in meta_by_cat:
                    meta_by_cat[item.category] = item
                if item.note:
                    notes_by_cat.setdefault(item.category, []).append(item.note)
                continue

            totals_by_cat[item.category] = totals_by_cat.get(item.category, Decimal("0")) + amt_dec
            if item.price_source in ("verified", "user_entered") and (
                item.conversion_status in (None, "not_needed")
            ):
                verified_by_cat[item.category] = (
                    verified_by_cat.get(item.category, Decimal("0")) + amt_dec
                )
            else:
                estimated_by_cat[item.category] = (
                    estimated_by_cat.get(item.category, Decimal("0")) + amt_dec
                )
            if item.category not in meta_by_cat:
                meta_by_cat[item.category] = item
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

        if require_local_transport and CanonicalBudgetCategory.LOCAL_TRANSPORT not in totals_by_cat:
            label = CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.LOCAL_TRANSPORT]
            if label not in missing_labels:
                missing_labels.append(label)

        if require_activities and CanonicalBudgetCategory.ACTIVITIES not in totals_by_cat:
            label = CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.ACTIVITIES]
            if label not in missing_labels:
                missing_labels.append(label)

        if CanonicalBudgetCategory.FOOD not in totals_by_cat:
            label = CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.FOOD]
            if label not in missing_labels:
                missing_labels.append(label)

        unconverted_labels = [
            CATEGORY_DISPLAY_NAMES[c]
            for c in sorted(unconverted_cats, key=lambda cat: cat.value)
        ]

        grand_total_dec = sum(totals_by_cat.values(), Decimal("0")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        verified_sub_dec = sum(verified_by_cat.values(), Decimal("0")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        estimated_sub_dec = sum(estimated_by_cat.values(), Decimal("0")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        grand_total = float(grand_total_dec)
        verified_subtotal = float(verified_sub_dec)
        estimated_subtotal = float(estimated_sub_dec)

        # Determine completeness status
        major_missing = (
            (require_accommodation and CanonicalBudgetCategory.ACCOMMODATION not in totals_by_cat)
            or (require_arrival_transport and CanonicalBudgetCategory.FLIGHTS not in totals_by_cat)
            or (CanonicalBudgetCategory.FOOD not in totals_by_cat)
        )
        if major_missing or unconverted or has_stale_fx:
            completeness = "incomplete"
        elif missing_labels:
            completeness = "partial"
        else:
            completeness = "complete"

        # Build breakdown ordered consistently
        breakdown: list[BudgetCategoryTotal] = []
        sample_nights: int | None = None
        sample_rooms: int | None = None
        assumptions: list[str] = []

        for cat in CanonicalBudgetCategory:
            amt_dec = totals_by_cat.get(cat)
            cat_unconverted = cat in unconverted_cats and amt_dec is None
            cat_missing = (
                cat in missing_by_cat
                or cat_unconverted
                or (
                    cat == CanonicalBudgetCategory.ACCOMMODATION
                    and require_accommodation
                    and amt_dec is None
                )
                or (cat == CanonicalBudgetCategory.FOOD and amt_dec is None)
            )
            if amt_dec is None and not cat_missing:
                continue
            val = float(amt_dec) if amt_dec is not None else 0.0
            pct = (val / grand_total) * 100.0 if grand_total > 0 else 0.0
            cat_note = "; ".join(dict.fromkeys(notes_by_cat.get(cat, []))) or None
            rep = meta_by_cat.get(cat)
            fx_meta = cat_fx_info.get(cat) or {}
            if rep is not None:
                if rep.nights is not None and sample_nights is None:
                    sample_nights = rep.nights
                if rep.rooms is not None and sample_rooms is None:
                    sample_rooms = rep.rooms
                if rep.assumption_note and rep.assumption_note not in assumptions:
                    assumptions.append(rep.assumption_note)
            cat_is_est = (
                estimated_by_cat.get(cat, Decimal("0")) > Decimal("0")
                or bool(fx_meta)
                or (rep.is_estimated if rep else True)
            )
            breakdown.append(
                BudgetCategoryTotal(
                    category=CATEGORY_DISPLAY_NAMES[cat],
                    amount=round(val, 2),
                    percentage=round(pct, 1),
                    currency=currency,
                    scope="unknown" if cat_missing else "fixed_total",
                    pricing_basis=rep.pricing_basis if rep else None,
                    unit_amount=rep.unit_amount if rep else None,
                    nights=rep.nights if rep else None,
                    rooms=rep.rooms if rep else None,
                    travellers=rep.travellers if rep else travellers_count,
                    price_source=(
                        "missing"
                        if cat_missing and (rep is None or rep.price_source != "unverified")
                        else (rep.price_source if rep else None)
                    ),
                    calculation_label=(
                        None if cat_missing else (rep.calculation_label if rep else None)
                    ),
                    assumption_note=rep.assumption_note if rep else None,
                    is_missing=cat_missing,
                    is_estimated=cat_is_est,
                    note=cat_note,
                    original_amount=fx_meta.get(
                        "original_amount", rep.original_amount if rep else None
                    ),
                    original_currency=fx_meta.get(
                        "original_currency", rep.original_currency if rep else None
                    ),
                    converted_amount=fx_meta.get("converted_amount"),
                    fx_rate=fx_meta.get("fx_rate", rep.fx_rate if rep else None),
                    fx_rate_date=fx_meta.get("fx_rate_date", rep.fx_rate_date if rep else None),
                    fx_provider=fx_meta.get("fx_provider", rep.fx_provider if rep else None),
                    conversion_status=fx_meta.get(
                        "conversion_status", rep.conversion_status if rep else "not_needed"
                    ),
                    source_ids=rep.source_ids if rep else (),
                    source_url=rep.source_url if rep else None,
                )
            )

        per_person_est = round(grand_total / travellers_count, 2) if grand_total > 0 else 0.0
        fx_rates_used = list(fx_rates_used_map.values())
        fx_disclaimer = (
            FX_INDICATIVE_DISCLAIMER if (fx_rates_used or unconverted or has_stale_fx) else None
        )
        unconverted_floats = {k: float(v) for k, v in unconverted.items()}

        # Evaluate against stated budget
        effective_limit = budget_limit
        if effective_limit is not None and budget_basis == "per_person":
            effective_limit = effective_limit * travellers_count

        if effective_limit is None or effective_limit <= 0:
            if unconverted:
                explanation = (
                    f"Partial estimated spending is {grand_total:,.0f} {currency}; "
                    f"unconverted foreign expenses remain ({', '.join(unconverted_labels)})."
                )
                fit_status = "conversion_unavailable"
            elif has_stale_fx:
                explanation = (
                    f"Estimated total is {grand_total:,.0f} {currency} using stale exchange rates "
                    "older than 5 days; verify live pricing."
                )
                fit_status = "stale_fx"
            elif missing_labels:
                missing_str = ", ".join(missing_labels)
                explanation = (
                    f"Partial estimated spending is {grand_total:,.0f} {currency} across "
                    f"{days_count} day(s) for {travellers_count} traveler(s). "
                    f"Missing or unverified: {missing_str}."
                )
                fit_status = "incomplete_estimate"
            else:
                explanation = (
                    f"Estimated total trip spending is {grand_total:,.0f} {currency} across "
                    f"{days_count} day(s) for {travellers_count} traveler(s)."
                )
                fit_status = (
                    "within_budget"
                    if verified_subtotal > 0 and estimated_subtotal == 0
                    else "estimated_within_budget"
                )
            return BudgetAnalysis(
                total_cost=grand_total,
                per_person_estimate=per_person_est if grand_total > 0 else None,
                budget_limit=budget_limit,
                currency=currency,
                is_within_budget=None,
                deviation_amount=0.0,
                deviation_percentage=0.0,
                nights=sample_nights,
                rooms=sample_rooms,
                travellers=travellers_count,
                assumptions=assumptions,
                completeness_status=completeness,
                missing_categories=missing_labels,
                remaining_budget=None,
                unconverted_currencies=unconverted_floats,
                breakdown=breakdown,
                suggestions=[],
                explanation=explanation,
                verified_subtotal=verified_subtotal,
                estimated_subtotal=estimated_subtotal,
                unpriced_categories=missing_labels,
                unconverted_categories=unconverted_labels,
                has_stale_fx=has_stale_fx,
                budget_fit_status=fit_status,
                fx_disclaimer=fx_disclaimer,
                fx_rates_used=fx_rates_used,
            )

        deviation = round(grand_total - effective_limit, 2)
        dev_pct = round((deviation / effective_limit) * 100.0, 1)
        suggestions: list[str] = []

        if deviation > 0:
            is_within: bool | None = False
            remaining: float | None = None
            fit_status = "over_budget"
            explanation = (
                f"Known estimated cost ({grand_total:,.0f} {currency}) exceeds your target budget "
                f"({effective_limit:,.0f} {currency}) by approximately {deviation:,.0f} {currency} "
                f"(+{dev_pct:.1f}%)."
            )
            if missing_labels:
                explanation += f" Note: {', '.join(missing_labels)} remain unpriced."
            suggestions = cls._build_savings_suggestions(
                totals_by_cat={k: float(v) for k, v in totals_by_cat.items()},
                effective_limit=effective_limit,
            )
        elif unconverted:
            is_within = None
            remaining = None
            fit_status = "conversion_unavailable"
            explanation = (
                f"Partial estimate ({grand_total:,.0f} {currency}) excludes unconverted foreign "
                f"items ({', '.join(unconverted_labels)}). Budget fit cannot be confirmed."
            )
        elif has_stale_fx:
            is_within = None
            remaining = None
            fit_status = "stale_fx"
            explanation = (
                f"Estimated cost ({grand_total:,.0f} {currency}) relies on exchange rates older "
                "than 5 days. Verify live rates before confirming budget fit."
            )
        elif major_missing or missing_labels:
            # Strict rule: never report "within budget" while material categories are unpriced!
            is_within = None
            remaining = None
            fit_status = "incomplete_estimate"
            missing_str = ", ".join(missing_labels)
            explanation = (
                f"Partial estimate ({grand_total:,.0f} {currency}) is incomplete — "
                f"unpriced categories remain: {missing_str}. Budget fit cannot be confirmed yet."
            )
        else:
            is_within = True
            remaining = round(abs(deviation), 2)
            fit_status = (
                "within_budget"
                if (verified_subtotal > 0 and estimated_subtotal == 0)
                else "estimated_within_budget"
            )
            qualifier = (
                " (verified pricing)"
                if fit_status == "within_budget"
                else " (based on research estimates)"
            )
            explanation = (
                f"Estimated cost ({grand_total:,.0f} {currency}) is within your budget of "
                f"{effective_limit:,.0f} {currency}{qualifier}, leaving approximately "
                f"{remaining:,.0f} {currency} buffer."
            )

        return BudgetAnalysis(
            total_cost=grand_total,
            per_person_estimate=per_person_est if grand_total > 0 else None,
            budget_limit=effective_limit,
            currency=currency,
            is_within_budget=is_within,
            deviation_amount=deviation,
            deviation_percentage=dev_pct,
            nights=sample_nights,
            rooms=sample_rooms,
            travellers=travellers_count,
            assumptions=assumptions,
            completeness_status=completeness,
            missing_categories=missing_labels,
            remaining_budget=remaining,
            unconverted_currencies=unconverted_floats,
            breakdown=breakdown,
            suggestions=suggestions,
            explanation=explanation,
            verified_subtotal=verified_subtotal,
            estimated_subtotal=estimated_subtotal,
            unpriced_categories=missing_labels,
            unconverted_categories=unconverted_labels,
            has_stale_fx=has_stale_fx,
            budget_fit_status=fit_status,
            fx_disclaimer=fx_disclaimer,
            fx_rates_used=fx_rates_used,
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


def _price_source_from_status(raw_status: str | None) -> str:
    low = (raw_status or "").lower().strip()
    if low == "verified_offer" or low == "verified":
        return "verified"
    if low == "user_entered":
        return "user_entered"
    if low in ("unavailable", "missing"):
        return "missing"
    if low in ("unverified", "unknown"):
        return "unverified"
    return "research_estimate"


def resolve_hotel_line_item(
    *,
    hotels: list[dict[str, Any]],
    stay: StayParameters,
    primary_currency: str | None,
    fx_rates: FXRateTable | None = None,
) -> tuple[BudgetLineItem | None, str | None]:
    """Select at most one hotel option and compute its stay total once using StayParameters."""
    priced_hotels = [
        h
        for h in hotels
        if h.get("price_per_night") is not None
        and str(h.get("price_scope") or "per_room_per_night").lower()
        not in ("unknown", "unverified")
    ]
    if not priced_hotels:
        return None, None

    def _comparable_nightly(hotel: dict[str, Any]) -> float:
        amt = float(hotel["price_per_night"])
        curr = str(hotel.get("currency") or primary_currency or "").upper()
        if not primary_currency or not curr or curr == primary_currency.upper():
            return amt
        if fx_rates is not None:
            conv = fx_rates.convert(amt, curr, primary_currency)
            if conv.converted_amount is not None:
                return float(conv.converted_amount)
        return float("inf")

    selected_hotel = next((h for h in priced_hotels if h.get("is_selected")), None)
    is_selected = selected_hotel is not None
    if selected_hotel is None:
        convertible = [h for h in priced_hotels if _comparable_nightly(h) < float("inf")]
        candidates = convertible or priced_hotels
        budget_fit = [h for h in candidates if h.get("matches_budget") is True]
        pool = budget_fit or candidates
        selected_hotel = min(pool, key=_comparable_nightly)

    hotel_currency = (str(selected_hotel.get("currency") or primary_currency or "USD")).upper()
    nightly = float(selected_hotel["price_per_night"])
    hotel_scope = str(selected_hotel.get("price_scope") or "per_room_per_night")

    # Respect hotel-level explicit dates or rooms only when stay parameters used fallback defaults
    hotel_nights = stay.nights
    nights_assumption = stay.nights_assumption
    if stay.nights_source != "explicit_dates":
        h_in = _coerce_iso_date(selected_hotel.get("checkin_date"))
        h_out = _coerce_iso_date(selected_hotel.get("checkout_date"))
        if h_in and h_out and h_out > h_in:
            hotel_nights = max(1, (h_out - h_in).days)
            nights_assumption = None

    hotel_rooms = stay.rooms
    rooms_assumption = stay.rooms_assumption
    if stay.rooms_source != "explicit" and selected_hotel.get("rooms"):
        hotel_rooms = max(1, int(selected_hotel["rooms"]))
        if hotel_rooms != stay.rooms:
            rooms_assumption = f"Using {hotel_rooms} room(s) from selected stay."

    hotel_total = normalize_line_item_amount(
        amount=nightly,
        scope=hotel_scope,
        days=stay.days,
        nights=hotel_nights,
        travellers=stay.travellers,
        rooms=hotel_rooms,
    )
    if hotel_total is None:
        return None, None

    assumptions = [a for a in (nights_assumption, rooms_assumption) if a]
    assumption_note = "; ".join(assumptions) if assumptions else None
    calc_label = format_calculation_label(
        unit_amount=nightly,
        pricing_basis=hotel_scope,
        currency=hotel_currency,
        stay=stay,
        rooms_override=hotel_rooms,
        nights_override=hotel_nights,
    )
    src = _price_source_from_status(selected_hotel.get("price_status"))
    selection_kind = "Selected stay" if is_selected else "Baseline estimate"
    room_word = "room" if hotel_rooms == 1 else "rooms"
    night_word = "night" if hotel_nights == 1 else "nights"

    if is_selected:
        selection_note = (
            f"Accommodation uses your selected stay: {selected_hotel.get('name')} "
            f"({hotel_nights} {night_word} \u00d7 {hotel_rooms} {room_word})."
        )
    else:
        selection_note = (
            f"Accommodation estimate uses {selected_hotel.get('name')} "
            f"({hotel_nights} {night_word} \u00d7 {hotel_rooms} {room_word}); "
            "alternative hotels excluded."
        )

    return (
        BudgetLineItem(
            category=CanonicalBudgetCategory.ACCOMMODATION,
            label="Accommodation",
            unit_amount=nightly,
            total_amount=hotel_total,
            currency=hotel_currency,
            scope="fixed_total",
            pricing_basis=hotel_scope,
            nights=hotel_nights,
            rooms=hotel_rooms,
            travellers=stay.travellers,
            price_source=src,
            calculation_label=calc_label,
            assumption_note=assumption_note,
            is_missing=False,
            is_estimated=(src != "verified" and src != "user_entered"),
            note=f"{selection_kind}: {selected_hotel.get('name')} ({calc_label or ''}).".replace(
                " ()", ""
            ),
            original_amount=hotel_total,
            original_currency=hotel_currency,
            source_ids=tuple(str(s) for s in (selected_hotel.get("source_ids") or ()) if s)[:4],
            source_url=selected_hotel.get("listing_url")
            or next((str(u) for u in (selected_hotel.get("source_urls") or ()) if u), None),
        ),
        selection_note,
    )


def _describe_unpriced_hotel(
    *,
    hotels: list[dict[str, Any]],
    stay: StayParameters,
    primary_currency: str | None,
) -> tuple[BudgetLineItem | None, str | None]:
    """Preserve grounded hotel identity and sources when nightly pricing is unavailable."""
    named_hotels = [h for h in hotels if str(h.get("name") or "").strip()]
    if not named_hotels:
        return None, None
    selected = next((h for h in named_hotels if h.get("is_selected")), None)
    chosen = selected or named_hotels[0]
    is_selected = selected is not None
    name = str(chosen.get("name") or "").strip()
    hotel_nights = stay.nights
    if stay.nights_source != "explicit_dates":
        h_in = _coerce_iso_date(chosen.get("checkin_date"))
        h_out = _coerce_iso_date(chosen.get("checkout_date"))
        if h_in and h_out and h_out > h_in:
            hotel_nights = max(1, (h_out - h_in).days)
    hotel_rooms = stay.rooms
    if stay.rooms_source != "explicit" and chosen.get("rooms"):
        hotel_rooms = max(1, int(chosen["rooms"]))

    night_word = "night" if hotel_nights == 1 else "nights"
    room_word = "room" if hotel_rooms == 1 else "rooms"
    prefix = "Selected stay" if is_selected else "Researched stay"
    extra_count = len(named_hotels) - 1
    extra_suffix = (
        f" (+{extra_count} more researched option{'s' if extra_count != 1 else ''})"
        if not is_selected and extra_count > 0
        else ""
    )
    note = (
        f"{prefix}: {name}{extra_suffix} ({hotel_nights} {night_word}, {hotel_rooms} {room_word}) "
        "— nightly rate unavailable; verify pricing via external booking links."
    )
    selection_note = (
        f"Accommodation identifies {name} "
        f"({hotel_nights} {night_word} \u00d7 {hotel_rooms} {room_word}), "
        "but verified nightly pricing is unavailable — check external provider links."
    )
    item_currency = (str(chosen.get("currency") or primary_currency or "USD")).upper()
    return (
        BudgetLineItem(
            category=CanonicalBudgetCategory.ACCOMMODATION,
            label="Accommodation",
            unit_amount=None,
            total_amount=None,
            currency=item_currency,
            scope="unknown",
            pricing_basis="unknown",
            nights=hotel_nights,
            rooms=hotel_rooms,
            travellers=stay.travellers,
            price_source="missing",
            calculation_label=None,
            assumption_note=None,
            is_missing=True,
            is_estimated=True,
            note=note,
            original_amount=None,
            original_currency=None,
            source_ids=tuple(str(s) for s in (chosen.get("source_ids") or ()) if s)[:4],
            source_url=chosen.get("listing_url")
            or next((str(u) for u in (chosen.get("source_urls") or ()) if u), None),
        ),
        selection_note,
    )


def resolve_route_line_item(
    *,
    routes: list[dict[str, Any]],
    stay: StayParameters,
    primary_currency: str | None,
    fx_rates: FXRateTable | None = None,
) -> tuple[BudgetLineItem | None, str | None]:
    """Select at most one intercity route option and normalize its fare once."""
    priced_routes = [
        r
        for r in routes
        if r.get("price_amount") is not None
        and str(r.get("price_scope") or "round_trip").lower() not in ("unknown", "unverified")
    ]
    if not priced_routes:
        return None, None

    def _comparable_fare(route: dict[str, Any]) -> float:
        amt = float(route["price_amount"])
        curr = str(route.get("price_currency") or primary_currency or "").upper()
        if not primary_currency or not curr or curr == primary_currency.upper():
            return amt
        if fx_rates is not None:
            conv = fx_rates.convert(amt, curr, primary_currency)
            if conv.converted_amount is not None:
                return float(conv.converted_amount)
        return float("inf")

    selected_route = next((r for r in priced_routes if r.get("is_selected")), None)
    is_selected = selected_route is not None
    if selected_route is None:
        convertible = [r for r in priced_routes if _comparable_fare(r) < float("inf")]
        pool = convertible or priced_routes
        selected_route = min(pool, key=_comparable_fare)

    route_curr = (str(selected_route.get("price_currency") or primary_currency or "USD")).upper()
    fare = float(selected_route["price_amount"])
    route_scope = str(selected_route.get("price_scope") or "round_trip")
    route_total = normalize_line_item_amount(
        amount=fare,
        scope=route_scope,
        days=stay.days,
        nights=stay.nights,
        travellers=stay.travellers,
        rooms=stay.rooms,
    )
    if route_total is None:
        return None, None

    calc_label = format_calculation_label(
        unit_amount=fare,
        pricing_basis=route_scope,
        currency=route_curr,
        stay=stay,
    )
    src = _price_source_from_status(selected_route.get("price_status"))
    mode = str(selected_route.get("mode") or "Travel")
    dep_loc = str(selected_route.get("departure_location") or "")
    arr_loc = str(selected_route.get("arrival_location") or "")
    operator = selected_route.get("operator")

    if is_selected:
        selection_note = (
            f"Travel estimate uses your selected {mode} option"
            + (f" ({operator})" if operator else "")
            + "."
        )
    else:
        selection_note = (
            f"Travel estimate uses baseline {mode} option; alternative routes excluded."
        )

    return (
        BudgetLineItem(
            category=CanonicalBudgetCategory.FLIGHTS,
            label=CATEGORY_DISPLAY_NAMES[CanonicalBudgetCategory.FLIGHTS],
            unit_amount=fare,
            total_amount=route_total,
            currency=route_curr,
            scope="fixed_total",
            pricing_basis=route_scope,
            travellers=stay.travellers,
            price_source=src,
            calculation_label=calc_label,
            is_missing=False,
            is_estimated=(src != "verified" and src != "user_entered"),
            note=f"{mode}: {dep_loc} -> {arr_loc}".strip(),
            original_amount=route_total,
            original_currency=route_curr,
            source_ids=tuple(str(s) for s in (selected_route.get("source_ids") or ()) if s)[:4],
            source_url=selected_route.get("listing_url")
            or next((str(u) for u in (selected_route.get("source_urls") or ()) if u), None),
        ),
        selection_note,
    )


def reconcile_macro_budget_items(
    *,
    stay: StayParameters,
    primary_currency: str | None,
    raw_breakdown: list[dict[str, Any]],
    hotels: list[dict[str, Any]],
    routes: list[dict[str, Any]],
    skip_activities: bool = False,
    allow_routes_without_origin: bool = True,
    departure_location: str | None = None,
    fx_rates: FXRateTable | None = None,
) -> tuple[list[BudgetLineItem], list[str], set[CanonicalBudgetCategory]]:
    """Shared Research & Itinerary resolver eliminating double-counting and double-multiplication.

    Guarantees:
    - Each CanonicalBudgetCategory appears at most once.
    - User-entered costs (``price_source == "user_entered"``) are never overwritten by estimates.
    - Priced structured hotel/route selections take precedence over ambiguous raw breakdown rows.
    - Normalized items always output ``scope == "fixed_total"`` (or ``"unknown"`` when missing)
      alongside preserved ``pricing_basis``, ``unit_amount``, ``nights``, ``rooms``, and formula.
    """
    selection_notes: list[str] = []
    chosen_hotel, hotel_sel_note = resolve_hotel_line_item(
        hotels=hotels,
        stay=stay,
        primary_currency=primary_currency,
        fx_rates=fx_rates,
    )
    unpriced_hotel, unpriced_hotel_note = (
        (None, None)
        if chosen_hotel is not None
        else _describe_unpriced_hotel(
            hotels=hotels,
            stay=stay,
            primary_currency=primary_currency,
        )
    )
    chosen_route: BudgetLineItem | None = None
    route_sel_note: str | None = None
    if allow_routes_without_origin or departure_location:
        chosen_route, route_sel_note = resolve_route_line_item(
            routes=routes,
            stay=stay,
            primary_currency=primary_currency,
            fx_rates=fx_rates,
        )

    has_explicit_hotel = any(h.get("is_selected") for h in hotels)
    has_explicit_route = any(r.get("is_selected") for r in routes)
    fixed_scopes = {"fixed_total", "one_time", "per_group", "per_booking", "total"}

    items: list[BudgetLineItem] = []
    seen_cats: set[CanonicalBudgetCategory] = set()
    used_hotel_note = False
    used_unpriced_hotel_note = False
    used_route_note = False

    for raw in raw_breakdown:
        cat_str = str(raw.get("category") or "")
        cat = classify_budget_category(cat_str)
        if skip_activities and cat in (
            CanonicalBudgetCategory.ACTIVITIES,
            CanonicalBudgetCategory.EXPERIENCES,
        ):
            continue
        if cat in seen_cats:
            continue

        raw_price_source = str(raw.get("price_source") or "").lower().strip()
        is_user_entered = raw_price_source == "user_entered"
        raw_scope_low = str(raw.get("scope") or "fixed_total").lower().strip()
        is_fixed_entry = (
            raw_scope_low in fixed_scopes
            and raw.get("amount") is not None
            and not raw.get("is_missing")
        )

        if (
            cat == CanonicalBudgetCategory.ACCOMMODATION
            and not is_user_entered
            and chosen_hotel
            and (has_explicit_hotel or not is_fixed_entry)
        ):
            seen_cats.add(cat)
            items.append(chosen_hotel)
            used_hotel_note = True
            continue

        if (
            cat == CanonicalBudgetCategory.ACCOMMODATION
            and not is_user_entered
            and chosen_hotel is None
            and unpriced_hotel is not None
            and (bool(raw.get("is_missing")) or raw.get("amount") is None)
        ):
            seen_cats.add(cat)
            items.append(unpriced_hotel)
            used_unpriced_hotel_note = True
            continue

        if (
            cat == CanonicalBudgetCategory.FLIGHTS
            and not is_user_entered
            and chosen_route
            and (has_explicit_route or not is_fixed_entry)
        ):
            seen_cats.add(cat)
            items.append(chosen_route)
            used_route_note = True
            continue

        seen_cats.add(cat)
        raw_amt = raw.get("amount")
        scope_val = str(raw.get("scope") or "fixed_total")
        basis_val = str(raw.get("pricing_basis") or scope_val)
        unit_val = (
            float(raw["unit_amount"])
            if raw.get("unit_amount") is not None
            else (float(raw_amt) if raw_amt is not None else None)
        )
        item_curr = str(raw.get("currency") or primary_currency or "USD").upper()
        norm_total = normalize_line_item_amount(
            amount=float(raw_amt) if raw_amt is not None else None,
            scope=scope_val,
            days=stay.days,
            nights=stay.nights,
            travellers=stay.travellers,
            rooms=stay.rooms,
        )
        is_missing = (
            bool(raw.get("is_missing"))
            or norm_total is None
            or scope_val.lower() in ("unknown", "unverified")
        )
        src_val = raw_price_source or ("missing" if is_missing else "research_estimate")
        item_nights = (
            int(raw["nights"])
            if raw.get("nights") is not None
            else (
                stay.nights
                if basis_val in ("per_room_per_night", "per_person_per_night")
                or cat == CanonicalBudgetCategory.ACCOMMODATION
                else None
            )
        )
        item_rooms = (
            int(raw["rooms"])
            if raw.get("rooms") is not None
            else (
                stay.rooms
                if basis_val in ("per_room_per_night", "per_room_per_booking")
                or (cat == CanonicalBudgetCategory.ACCOMMODATION and not is_missing)
                else None
            )
        )
        calc_label = raw.get("calculation_label") or (
            None
            if is_missing
            else format_calculation_label(
                unit_amount=unit_val,
                pricing_basis=basis_val,
                currency=item_curr,
                stay=stay,
                rooms_override=item_rooms,
                nights_override=item_nights,
            )
        )
        assumption = raw.get("assumption_note")
        if assumption is None and cat == CanonicalBudgetCategory.ACCOMMODATION and not is_missing:
            parts = []
            if basis_val == "per_room_per_night" and stay.nights_assumption:
                parts.append(stay.nights_assumption)
            if (
                basis_val in ("per_room_per_night", "per_room_per_booking")
                and stay.rooms_assumption
            ):
                parts.append(stay.rooms_assumption)
            assumption = "; ".join(parts) if parts else None

        items.append(
            BudgetLineItem(
                category=cat,
                label=cat_str or CATEGORY_DISPLAY_NAMES[cat],
                unit_amount=unit_val,
                total_amount=None if is_missing else norm_total,
                currency=item_curr,
                scope="unknown" if is_missing else "fixed_total",
                pricing_basis=basis_val,
                nights=item_nights,
                rooms=item_rooms,
                travellers=stay.travellers,
                price_source=src_val,
                calculation_label=calc_label,
                assumption_note=assumption,
                is_missing=is_missing,
                is_estimated=src_val not in ("verified", "user_entered"),
                note=raw.get("note"),
                original_amount=(
                    float(raw["original_amount"])
                    if raw.get("original_amount") is not None
                    else (None if is_missing else norm_total)
                ),
                original_currency=str(raw.get("original_currency") or item_curr).upper(),
                source_ids=tuple(str(s) for s in (raw.get("source_ids") or ()) if s)[:4],
                source_url=str(raw["source_url"]) if raw.get("source_url") else None,
            )
        )

    if chosen_hotel is not None and CanonicalBudgetCategory.ACCOMMODATION not in seen_cats:
        seen_cats.add(CanonicalBudgetCategory.ACCOMMODATION)
        items.append(chosen_hotel)
        used_hotel_note = True
    elif unpriced_hotel is not None and CanonicalBudgetCategory.ACCOMMODATION not in seen_cats:
        seen_cats.add(CanonicalBudgetCategory.ACCOMMODATION)
        items.append(unpriced_hotel)
        used_unpriced_hotel_note = True

    if chosen_route is not None and CanonicalBudgetCategory.FLIGHTS not in seen_cats:
        seen_cats.add(CanonicalBudgetCategory.FLIGHTS)
        items.append(chosen_route)
        used_route_note = True

    if used_hotel_note and hotel_sel_note:
        selection_notes.append(hotel_sel_note)
    elif used_unpriced_hotel_note and unpriced_hotel_note:
        selection_notes.append(unpriced_hotel_note)
    if used_route_note and route_sel_note:
        selection_notes.append(route_sel_note)

    priced_cats = {
        item.category for item in items if not item.is_missing and item.total_amount is not None
    }
    return items, selection_notes, priced_cats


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
        fx_rates: FXRateTable | None = None,
    ) -> tuple[float, BudgetAnalysis]:
        """Reconcile scheduled itinerary items with researched travel/stay/food costs."""
        currency = (constraints.budget_currency or plan.currency or "USD").upper()
        stay = resolve_stay_parameters(
            days=max(1, len(plan.days)) if plan.days else constraints.days_count,
            start_date=constraints.start_date,
            end_date=constraints.end_date,
            explicit_nights=constraints.duration_nights,
            travellers=constraints.travellers,
            explicit_rooms=constraints.rooms,
        )

        line_items: list[BudgetLineItem] = []
        priced_cats: set[CanonicalBudgetCategory] = set()

        # 1. Extract non-activity macro expenses through the exact same shared Research resolver
        if research_data:
            budget_block = research_data.get("budget") or {}
            macro_currency = (budget_block.get("currency") or currency).upper()
            hotels = list((research_data.get("accommodation") or {}).get("hotels") or [])
            routes = list((research_data.get("transportation") or {}).get("routes") or [])
            macro_items, _, priced_cats = reconcile_macro_budget_items(
                stay=stay,
                primary_currency=currency or macro_currency,
                raw_breakdown=list(budget_block.get("breakdown") or []),
                hotels=hotels,
                routes=routes,
                skip_activities=True,
                allow_routes_without_origin=False,
                departure_location=constraints.departure_location,
                fx_rates=fx_rates,
            )
            line_items.extend(macro_items)

        research_has_food = CanonicalBudgetCategory.FOOD in priced_cats
        research_has_local_transport = CanonicalBudgetCategory.LOCAL_TRANSPORT in priced_cats
        research_has_flights = CanonicalBudgetCategory.FLIGHTS in priced_cats

        # 2. Aggregate scheduled itinerary activities, meals, and transfers
        unknown_activity_costs: list[str] = []
        scheduled_meals_by_curr: dict[str, Decimal] = {}
        scheduled_transit_by_curr: dict[str, Decimal] = {}

        for day in plan.days:
            for act in day.activities:
                act_curr = (act.currency or currency).upper()
                cost = act.cost_amount
                is_meal = act.activity_type == "meal" or bool(act.metadata.get("is_meal"))
                is_transport = act.activity_type == "transport"
                is_excursion = bool(act.metadata.get("is_excursion"))

                if is_meal:
                    if cost is not None and cost > 0:
                        scheduled_meals_by_curr[act_curr] = (
                            scheduled_meals_by_curr.get(act_curr, Decimal("0"))
                            + Decimal(str(cost)) * Decimal(stay.travellers)
                        )
                elif is_transport:
                    if cost is not None and cost > 0:
                        scheduled_transit_by_curr[act_curr] = (
                            scheduled_transit_by_curr.get(act_curr, Decimal("0"))
                            + Decimal(str(cost))
                        )
                elif act.activity_type in ("activity", "attraction", "relaxation", "custom"):
                    if cost is None:
                        if not act.metadata.get("is_free_assumption"):
                            unknown_activity_costs.append(act.title)
                    else:
                        cat = (
                            CanonicalBudgetCategory.EXPERIENCES
                            if is_excursion
                            else CanonicalBudgetCategory.ACTIVITIES
                        )
                        total_act = float(
                            (Decimal(str(cost)) * Decimal(stay.travellers)).quantize(
                                Decimal("0.01"), rounding=ROUND_HALF_UP
                            )
                        )
                        line_items.append(
                            BudgetLineItem(
                                category=cat,
                                label=act.title,
                                unit_amount=cost,
                                total_amount=total_act,
                                currency=act_curr,
                                scope="fixed_total",
                                pricing_basis="per_person",
                                travellers=stay.travellers,
                                price_source="research_estimate",
                                calculation_label=format_calculation_label(
                                    unit_amount=cost,
                                    pricing_basis="per_person",
                                    currency=act_curr,
                                    stay=stay,
                                ),
                                is_missing=False,
                                original_amount=total_act,
                                original_currency=act_curr,
                            )
                        )

        # Ensure food and local transport aren't double-counted if Research already estimated them
        if not research_has_food:
            if scheduled_meals_by_curr:
                for m_curr, m_sum in scheduled_meals_by_curr.items():
                    amt = float(m_sum.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
                    line_items.append(
                        BudgetLineItem(
                            category=CanonicalBudgetCategory.FOOD,
                            label="Food & Dining",
                            unit_amount=amt,
                            total_amount=amt,
                            currency=m_curr,
                            scope="fixed_total",
                            pricing_basis="fixed_total",
                            original_amount=amt,
                            original_currency=m_curr,
                        )
                    )
            elif self.daily_meal_estimate_usd is not None and currency == "USD":
                meal_total = round(self.daily_meal_estimate_usd * stay.days * stay.travellers, 2)
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.FOOD,
                        label="Food & Dining (Estimated)",
                        unit_amount=self.daily_meal_estimate_usd,
                        total_amount=meal_total,
                        currency="USD",
                        scope="fixed_total",
                        pricing_basis="daily",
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
                        scope="unknown",
                        price_source="missing",
                        is_missing=True,
                        note="Local dining cost estimate not yet verified.",
                    )
                )

        if not research_has_local_transport:
            if scheduled_transit_by_curr:
                for t_curr, t_sum in scheduled_transit_by_curr.items():
                    amt = float(t_sum.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
                    line_items.append(
                        BudgetLineItem(
                            category=CanonicalBudgetCategory.LOCAL_TRANSPORT,
                            label="Local Transport",
                            unit_amount=amt,
                            total_amount=amt,
                            currency=t_curr,
                            scope="fixed_total",
                            pricing_basis="fixed_total",
                            original_amount=amt,
                            original_currency=t_curr,
                        )
                    )
            elif self.daily_transit_estimate_usd is not None and currency == "USD":
                transit_total = round(
                    self.daily_transit_estimate_usd * stay.days * stay.travellers, 2
                )
                line_items.append(
                    BudgetLineItem(
                        category=CanonicalBudgetCategory.LOCAL_TRANSPORT,
                        label="Local Transport (Estimated)",
                        unit_amount=self.daily_transit_estimate_usd,
                        total_amount=transit_total,
                        currency="USD",
                        scope="fixed_total",
                        pricing_basis="daily",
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
                    scope="unknown",
                    price_source="unverified",
                    is_missing=True,
                    note=(
                        "Entry/tour pricing unverified for: "
                        f"{', '.join(unknown_activity_costs[:4])}"
                    ),
                )
            )

        require_accommodation = (
            stay.days > 1
            or (constraints.duration_nights or 0) >= 1
            or bool(constraints.preferred_area)
        )
        require_flights = bool(constraints.departure_location and not research_has_flights)
        analysis = BudgetAggregationService.aggregate(
            line_items=line_items,
            primary_currency=currency,
            budget_limit=constraints.budget_amount,
            budget_basis=constraints.budget_basis,
            days=stay.days,
            travellers=stay.travellers,
            require_accommodation=require_accommodation,
            require_arrival_transport=require_flights
            or bool(research_data and constraints.departure_location),
            fx_rates=fx_rates,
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
    "StayParameters",
    "classify_budget_category",
    "format_calculation_label",
    "format_currency_amount",
    "normalize_line_item_amount",
    "reconcile_macro_budget_items",
    "resolve_hotel_line_item",
    "resolve_route_line_item",
    "resolve_stay_parameters",
]
