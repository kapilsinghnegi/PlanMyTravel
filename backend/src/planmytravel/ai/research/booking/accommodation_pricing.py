"""Evidence-based accommodation pricing normalization, 3-tier grouping, and total-trip fit."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.budget import (
    StayParameters,
    format_currency_amount,
    normalize_line_item_amount,
)
from planmytravel.planning.money import FXRateTable, normalize_currency_code, parse_monetary_text
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    AccommodationArea,
    AccommodationTier,
    AccommodationTierSummary,
    BookingPriceStatus,
    BudgetFitStatus,
    DataConfidence,
    ExternalLinkSchema,
    HotelOption,
    PriceScope,
    ResearchSource,
    SourceCategory,
    TaxesStatus,
    VerificationStatus,
)

_STALE_PRICE_DAYS = 14
_OUTDATED_CONFIDENCE_DAYS = 90

_CURRENCY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?:₹|rs\.?|inr)", re.IGNORECASE), "INR"),
    (re.compile(r"(?:\$|usd)", re.IGNORECASE), "USD"),
    (re.compile(r"(?:€|eur)", re.IGNORECASE), "EUR"),
    (re.compile(r"(?:£|gbp)", re.IGNORECASE), "GBP"),
    (re.compile(r"(?:¥|jpy)", re.IGNORECASE), "JPY"),
)

_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

_TIER_ORDER: tuple[tuple[AccommodationTier, str], ...] = (
    (AccommodationTier.BUDGET, "Budget"),
    (AccommodationTier.MIDRANGE, "Midrange"),
    (AccommodationTier.PREMIUM, "Premium"),
)

_BUDGET_TYPE_KEYWORDS = (
    "hostel",
    "guesthouse",
    "guest house",
    "homestay",
    "dorm",
    "budget",
    "lodge",
    "inn",
)
_PREMIUM_TYPE_KEYWORDS = (
    "luxury",
    "5-star",
    "5 star",
    "five star",
    "palace",
    "boutique resort",
    "resort",
    "villa",
    "heritage",
    "executive",
)


@dataclass(frozen=True, slots=True)
class ParsedPriceNote:
    unit_min: float | None
    unit_max: float | None
    currency: str | None
    scope: PriceScope
    is_starting_price: bool
    taxes_included: bool | None
    taxes_status: TaxesStatus


def _parse_currency(text: str, *, context_text: str = "") -> str | None:
    parsed = parse_monetary_text(text, context_text=context_text)
    if parsed.currency:
        return parsed.currency
    for pattern, code in _CURRENCY_PATTERNS:
        if code in ("USD", "JPY"):
            continue
        if pattern.search(text):
            return code
    return None


def _parse_taxes_status(text: str) -> tuple[bool | None, TaxesStatus]:
    low = text.lower()
    if any(
        k in low
        for k in (
            "taxes included",
            "incl. taxes",
            "including taxes",
            "incl taxes",
            "tax included",
            "gst included",
            "all-inclusive",
        )
    ):
        return True, TaxesStatus.INCLUDED
    if any(
        k in low
        for k in (
            "plus taxes",
            "+ taxes",
            "+ tax",
            "excl. tax",
            "excluding tax",
            "excl tax",
            "before tax",
            "excl. gst",
            "plus gst",
            "taxes extra",
        )
    ):
        return False, TaxesStatus.EXCLUDED
    return None, TaxesStatus.UNKNOWN


def _infer_scope_from_text(text: str, current_scope: PriceScope) -> PriceScope:
    low = text.lower()
    if any(
        k in low
        for k in (
            "per person per night",
            "per guest per night",
            "pp/night",
            "per person/night",
            "/person/night",
        )
    ):
        return PriceScope.PER_PERSON_PER_NIGHT
    if "per person" in low or "/person" in low:
        return PriceScope.PER_PERSON
    if any(
        k in low
        for k in (
            "total stay",
            "for the stay",
            "entire stay",
            "whole stay",
            "for full stay",
            "fixed total",
            "per stay",
        )
    ):
        return PriceScope.FIXED_TOTAL
    if "per room per booking" in low:
        return PriceScope.PER_ROOM_PER_BOOKING
    if any(k in low for k in ("per night", "/night", "nightly", "per room/night")):
        return PriceScope.PER_ROOM_PER_NIGHT
    return current_scope or PriceScope.PER_ROOM_PER_NIGHT


def parse_price_note_details(
    note: str | None,
    *,
    fallback_currency: str | None = None,
    default_scope: PriceScope = PriceScope.PER_ROOM_PER_NIGHT,
    context_text: str = "",
) -> ParsedPriceNote:
    """Extract currency-anchored numeric bounds, currency, unit scope, and tax cues."""
    text = (note or "").strip()
    if not text:
        return ParsedPriceNote(
            unit_min=None,
            unit_max=None,
            currency=normalize_currency_code(fallback_currency),
            scope=default_scope,
            is_starting_price=False,
            taxes_included=None,
            taxes_status=TaxesStatus.UNKNOWN,
        )

    parsed = parse_monetary_text(
        text,
        context_text=context_text,
        context_currency=fallback_currency,
        default_scope=default_scope.value,
    )
    currency = (
        None
        if parsed.is_ambiguous
        else (parsed.currency or normalize_currency_code(fallback_currency))
    )
    scope = _infer_scope_from_text(text, default_scope)
    low = text.lower()
    is_starting = parsed.is_starting_price or any(
        k in low for k in ("from ", "starting", "onwards", "approx", "~", "+")
    )
    taxes_included, taxes_status = _parse_taxes_status(text)

    unit_min: float | None = (
        float(parsed.amount_min)
        if parsed.amount_min is not None and parsed.amount_min > 0
        else None
    )
    unit_max: float | None = (
        float(parsed.amount_max)
        if parsed.amount_max is not None and parsed.amount_max > 0
        else unit_min
    )

    return ParsedPriceNote(
        unit_min=unit_min,
        unit_max=unit_max,
        currency=currency,
        scope=scope,
        is_starting_price=is_starting,
        taxes_included=taxes_included,
        taxes_status=taxes_status,
    )


def _pricing_unit_label(scope: PriceScope) -> str:
    if scope == PriceScope.PER_PERSON_PER_NIGHT:
        return "per_person_per_night"
    if scope == PriceScope.PER_PERSON:
        return "per_person"
    if scope == PriceScope.PER_ROOM_PER_BOOKING:
        return "per_room_per_booking"
    if scope in (
        PriceScope.FIXED_TOTAL,
        PriceScope.PER_BOOKING,
        PriceScope.PER_GROUP,
        PriceScope.ONE_TIME,
    ):
        return "total_stay"
    if scope == PriceScope.UNKNOWN:
        return "unknown"
    return "per_room_per_night"


def _compute_normalized_hotel_stay(
    *,
    amount: float,
    scope: PriceScope,
    stay: StayParameters,
    hotel_nights: int,
    hotel_rooms: int,
) -> tuple[float | None, float | None]:
    """Return ``(room_nightly_equivalent, total_stay_price)`` without double-multiplying."""
    if scope == PriceScope.UNKNOWN:
        return None, None
    total = normalize_line_item_amount(
        amount=amount,
        scope=scope.value,
        days=stay.days,
        nights=hotel_nights,
        travellers=stay.travellers,
        rooms=hotel_rooms,
    )
    if total is None:
        return None, None
    denom = max(1, hotel_nights * hotel_rooms)
    room_nightly = round(total / denom, 2)
    return room_nightly, round(total, 2)


def normalize_hotel_pricing(
    hotel: HotelOption,
    *,
    stay: StayParameters,
    trip_currency: str | None,
    matched_sources: list[ResearchSource],
    listing_url: str | None,
    now: datetime,
) -> HotelOption:
    """Normalize price unit, occupancy, stay total, tax cues, and evidence freshness."""
    combined_note = " ".join(
        p for p in (hotel.price_note or "", hotel.taxes_note or "", hotel.room_info or "") if p
    )
    parsed = parse_price_note_details(
        hotel.price_note,
        fallback_currency=hotel.currency or trip_currency,
        default_scope=hotel.price_scope or PriceScope.PER_ROOM_PER_NIGHT,
    )
    fallback_tax_included, fallback_tax_status = _parse_taxes_status(combined_note)
    taxes_included = (
        hotel.taxes_included
        if hotel.taxes_included is not None
        else (
            parsed.taxes_included
            if parsed.taxes_included is not None
            else fallback_tax_included
        )
    )
    taxes_status = (
        hotel.taxes_status
        if hotel.taxes_status != TaxesStatus.UNKNOWN
        else (
            parsed.taxes_status
            if parsed.taxes_status != TaxesStatus.UNKNOWN
            else fallback_tax_status
        )
    )
    if taxes_included is True:
        taxes_status = TaxesStatus.INCLUDED
    elif taxes_included is False:
        taxes_status = TaxesStatus.EXCLUDED

    raw_scope = (
        hotel.price_scope
        if hotel.price_scope and hotel.price_scope != PriceScope.PER_ROOM_PER_NIGHT
        else parsed.scope
    )
    source_currency = (
        hotel.source_currency or hotel.currency or parsed.currency or ""
    ).upper() or None
    raw_amount = hotel.source_amount if hotel.source_amount is not None else hotel.price_per_night

    # Only adopt range numbers from price_note when explicit price_per_night wasn't supplied
    range_min_raw = hotel.price_range_min
    range_max_raw = hotel.price_range_max
    if raw_amount is None and parsed.unit_min is not None:
        range_min_raw = parsed.unit_min
        range_max_raw = parsed.unit_max or parsed.unit_min
        raw_amount = round((range_min_raw + range_max_raw) / 2.0, 2)
    elif (
        raw_amount is not None
        and range_min_raw is None
        and parsed.unit_min
        and parsed.unit_max
        and parsed.unit_max > parsed.unit_min
    ):
        range_min_raw = parsed.unit_min
        range_max_raw = parsed.unit_max

    hotel_nights = max(1, hotel.nights or stay.nights)
    hotel_rooms = max(1, hotel.rooms or stay.rooms)
    guests = max(1, hotel.guests or stay.travellers)

    # Preserve source_currency; avoid guessed cross-currency conversion
    display_currency = source_currency or (trip_currency.upper() if trip_currency else None)
    if raw_amount is not None and raw_scope != PriceScope.UNKNOWN:
        room_nightly, total_stay = _compute_normalized_hotel_stay(
            amount=raw_amount,
            scope=raw_scope,
            stay=stay,
            hotel_nights=hotel_nights,
            hotel_rooms=hotel_rooms,
        )
    else:
        room_nightly, total_stay = None, None

    total_min: float | None = None
    total_max: float | None = None
    nightly_min: float | None = None
    nightly_max: float | None = None
    if range_min_raw is not None and range_max_raw is not None and raw_scope != PriceScope.UNKNOWN:
        n_min, t_min = _compute_normalized_hotel_stay(
            amount=range_min_raw,
            scope=raw_scope,
            stay=stay,
            hotel_nights=hotel_nights,
            hotel_rooms=hotel_rooms,
        )
        n_max, t_max = _compute_normalized_hotel_stay(
            amount=range_max_raw,
            scope=raw_scope,
            stay=stay,
            hotel_nights=hotel_nights,
            hotel_rooms=hotel_rooms,
        )
        nightly_min, nightly_max = n_min, n_max
        total_min, total_max = t_min, t_max
    elif room_nightly is not None and total_stay is not None:
        nightly_min = nightly_max = room_nightly
        total_min = total_max = total_stay

    # Evidence freshness & price verification status
    oldest_days: int | None = None
    if matched_sources:
        oldest_days = max(
            max(
                0,
                (
                    now
                    - (
                        src.retrieved_at.replace(tzinfo=UTC)
                        if src.retrieved_at.tzinfo is None
                        else src.retrieved_at
                    )
                ).days,
            )
            for src in matched_sources
        )
    elif hotel.last_checked_at is not None:
        checked_at = (
            hotel.last_checked_at.replace(tzinfo=UTC)
            if hotel.last_checked_at.tzinfo is None
            else hotel.last_checked_at
        )
        oldest_days = max(0, (now - checked_at).days)

    confidence = DataConfidence.UNKNOWN
    if matched_sources:
        if oldest_days is not None and oldest_days > _OUTDATED_CONFIDENCE_DAYS:
            confidence = DataConfidence.OUTDATED_POSSIBLE
        elif any(
            src.verification == VerificationStatus.VERIFIED
            or src.category
            in (SourceCategory.OFFICIAL, SourceCategory.TOURISM, SourceCategory.BOOKING)
            for src in matched_sources
        ):
            confidence = DataConfidence.VERIFIED
        else:
            confidence = DataConfidence.ESTIMATED
    elif room_nightly is not None:
        confidence = DataConfidence.ESTIMATED

    is_starting = hotel.is_starting_price or parsed.is_starting_price
    is_range = nightly_min is not None and nightly_max is not None and nightly_max > nightly_min
    is_stale = oldest_days is not None and oldest_days > _STALE_PRICE_DAYS

    if room_nightly is None:
        price_status = BookingPriceStatus.UNAVAILABLE
    elif is_stale or is_starting or is_range:
        price_status = (
            BookingPriceStatus.SOURCED_INDICATIVE
            if matched_sources
            else BookingPriceStatus.ESTIMATED
        )
    elif (
        matched_sources
        and listing_url
        and hotel.checkin_date
        and hotel.checkout_date
        and any(s.verification == VerificationStatus.VERIFIED for s in matched_sources)
        and any(
            s.category
            in (SourceCategory.BOOKING, SourceCategory.ACCOMMODATION, SourceCategory.OFFICIAL)
            for s in matched_sources
        )
    ):
        price_status = BookingPriceStatus.VERIFIED_OFFER
    elif matched_sources:
        price_status = BookingPriceStatus.SOURCED_INDICATIVE
    else:
        price_status = BookingPriceStatus.ESTIMATED

    taxes_note = hotel.taxes_note
    if taxes_status == TaxesStatus.EXCLUDED and not taxes_note:
        taxes_note = "Excludes taxes and local fees"
    elif taxes_status == TaxesStatus.UNKNOWN and not taxes_note:
        taxes_note = "Taxes and fees unknown — total may exclude local taxes"
    elif taxes_status == TaxesStatus.INCLUDED and not taxes_note:
        taxes_note = "Taxes included"

    source_name = (
        hotel.source_name
        or hotel.provider
        or (matched_sources[0].domain if matched_sources else None)
    )

    return hotel.model_copy(
        update={
            "price_per_night": room_nightly,
            "currency": display_currency,
            "price_scope": raw_scope,
            "pricing_unit": _pricing_unit_label(raw_scope),
            "source_amount": raw_amount,
            "source_currency": source_currency,
            "price_range_min": nightly_min,
            "price_range_max": nightly_max,
            "total_stay_price": total_stay,
            "total_stay_price_min": total_min,
            "total_stay_price_max": total_max,
            "nights": hotel_nights,
            "rooms": hotel_rooms,
            "guests": guests,
            "taxes_included": taxes_included,
            "taxes_status": taxes_status,
            "taxes_note": taxes_note,
            "is_starting_price": is_starting,
            "price_status": price_status,
            "confidence_status": confidence,
            "source_name": source_name,
        }
    )


def _infer_hotel_tier(
    hotel: HotelOption,
    *,
    p33: float | None,
    p67: float | None,
    comparable_nightly: float | None = None,
) -> AccommodationTier:
    """Classify a property using destination price distribution first, then category signals."""
    if hotel.tier is not None:
        return hotel.tier

    text = f"{hotel.accommodation_type} {hotel.name} {hotel.description or ''}".lower()
    nightly_cmp = comparable_nightly if comparable_nightly is not None else hotel.price_per_night
    if nightly_cmp is not None and p33 is not None and p67 is not None and p67 > p33:
        if nightly_cmp <= p33:
            return AccommodationTier.BUDGET
        if nightly_cmp <= p67:
            return AccommodationTier.MIDRANGE
        return AccommodationTier.PREMIUM

    if any(k in text for k in _BUDGET_TYPE_KEYWORDS):
        return AccommodationTier.BUDGET
    if any(k in text for k in _PREMIUM_TYPE_KEYWORDS):
        return AccommodationTier.PREMIUM
    if (
        hotel.rating is not None
        and hotel.rating >= 4.5
        and nightly_cmp is not None
        and p67 is not None
        and nightly_cmp >= p67
    ):
        return AccommodationTier.PREMIUM
    return AccommodationTier.MIDRANGE


def _evaluate_total_budget_fit(
    *,
    total_stay_min: float | None,
    total_stay_max: float | None,
    stay_currency: str | None,
    total_trip_budget: float | None,
    trip_currency: str | None,
    other_expenses_total: float,
    core_other_complete: bool,
    fx_rates: FXRateTable | None = None,
) -> tuple[BudgetFitStatus, str | None]:
    """Evaluate accommodation fit against the complete trip budget minus other trip costs."""
    if total_stay_min is None and total_stay_max is None:
        return (
            BudgetFitStatus.INSUFFICIENT_EVIDENCE,
            "Insufficient pricing evidence to check fit against your total trip budget.",
        )

    representative_stay = total_stay_max or total_stay_min or 0.0
    if total_trip_budget is None or total_trip_budget <= 0 or not trip_currency:
        if not core_other_complete:
            return (
                BudgetFitStatus.INCOMPLETE_ESTIMATE,
                "Other core trip costs are still unverified; compare stay total "
                "against your overall budget.",
            )
        return (
            BudgetFitStatus.INCOMPLETE_ESTIMATE,
            "No target trip budget is set yet.",
        )

    fx_note: str | None = None
    if stay_currency and stay_currency.upper() != trip_currency.upper():
        if fx_rates is None:
            return (
                BudgetFitStatus.CONVERSION_UNAVAILABLE,
                f"Rates are in {stay_currency}; exchange rate to {trip_currency} unavailable.",
            )
        conv = fx_rates.convert(representative_stay, stay_currency, trip_currency)
        if conv.converted_amount is None:
            return (
                BudgetFitStatus.CONVERSION_UNAVAILABLE,
                f"Rates are in {stay_currency}; exchange rate to {trip_currency} unavailable.",
            )
        representative_stay = float(conv.converted_amount)
        if conv.conversion_status == "stale":
            return (
                BudgetFitStatus.STALE_FX,
                f"Converted from {stay_currency} using a stale reference FX rate "
                f"({conv.fx_rate_date}); verify live rates.",
            )
        fx_note = (
            f"Indicatively converted from {stay_currency} at reference rate "
            f"({conv.fx_rate_date})."
        )

    projected_total = representative_stay + other_expenses_total
    fmt_limit = format_currency_amount(total_trip_budget, trip_currency)
    if not core_other_complete:
        if projected_total > total_trip_budget * 1.05:
            shortfall = round(projected_total - total_trip_budget, 2)
            fmt_short = format_currency_amount(shortfall, trip_currency)
            return (
                BudgetFitStatus.OVER_BUDGET,
                f"Combined stay and known costs exceed your {fmt_limit} "
                f"total budget by {fmt_short}.",
            )
        msg = "Some non-accommodation expenses remain unverified; confirm before booking."
        return (
            BudgetFitStatus.INCOMPLETE_ESTIMATE,
            f"{msg} {fx_note}".strip() if fx_note else msg,
        )

    ratio = projected_total / max(1.0, total_trip_budget)
    if ratio <= 0.92:
        buffer_amt = round(total_trip_budget - projected_total, 2)
        fmt_buf = format_currency_amount(buffer_amt, trip_currency)
        msg = f"Fits total trip budget with ~{fmt_buf} remaining."
        return (
            BudgetFitStatus.WITHIN_BUDGET,
            f"{msg} {fx_note}".strip() if fx_note else msg,
        )
    if ratio <= 1.05:
        msg = "Near your total trip budget once food, transport, and activities are included."
        return (
            BudgetFitStatus.NEAR_BUDGET,
            f"{msg} {fx_note}".strip() if fx_note else msg,
        )
    shortfall = round(projected_total - total_trip_budget, 2)
    fmt_short = format_currency_amount(shortfall, trip_currency)
    return (
        BudgetFitStatus.OVER_BUDGET,
        f"Projected trip total exceeds your {fmt_limit} budget by ~{fmt_short}.",
    )


def _convert_hotel_amount(
    amount: float | None,
    hotel_currency: str | None,
    target_currency: str | None,
    fx_rates: FXRateTable | None,
) -> float | None:
    if amount is None:
        return None
    if (
        not target_currency
        or not hotel_currency
        or hotel_currency.upper() == target_currency.upper()
    ):
        return float(amount)
    if fx_rates is None:
        return None
    conv = fx_rates.convert(amount, hotel_currency, target_currency)
    return float(conv.converted_amount) if conv.converted_amount is not None else None


def classify_and_summarize_tiers(
    hotels: list[HotelOption],
    *,
    areas: list[AccommodationArea],
    requirements: TripRequirements,
    stay: StayParameters,
    other_expenses_total: float = 0.0,
    core_other_complete: bool = False,
    fx_rates: FXRateTable | None = None,
) -> tuple[list[HotelOption], list[AccommodationTierSummary], AccommodationTier | None, str]:
    """Assign destination-aware tiers, build 3-tier summaries, and pick best-fit tier."""
    destination = (requirements.destination or "Destination").strip()
    checkin = requirements.travel_dates.start_date if requirements.travel_dates else None
    checkout = requirements.travel_dates.end_date if requirements.travel_dates else None
    total_trip_budget: float | None = None
    trip_currency: str | None = None
    if (
        requirements.budget
        and requirements.budget.amount is not None
        and requirements.budget.currency
    ):
        trip_currency = requirements.budget.currency.upper()
        total_trip_budget = float(requirements.budget.amount)
        if requirements.budget.basis and requirements.budget.basis.value == "per_person":
            total_trip_budget *= stay.travellers

    same_currency_prices = sorted(
        conv
        for h in hotels
        if (conv := _convert_hotel_amount(h.price_per_night, h.currency, trip_currency, fx_rates))
        is not None
    )
    p33: float | None = None
    p67: float | None = None
    if len(same_currency_prices) >= 3:
        p33 = same_currency_prices[max(0, (len(same_currency_prices) - 1) // 3)]
        p67 = same_currency_prices[
            min(len(same_currency_prices) - 1, (2 * (len(same_currency_prices) - 1)) // 3)
        ]
    elif (
        len(same_currency_prices) == 2 and same_currency_prices[1] > same_currency_prices[0] * 1.35
    ):
        p33 = same_currency_prices[0]
        p67 = same_currency_prices[1] * 0.99

    classified_hotels: list[HotelOption] = []
    for hotel in hotels:
        comparable_nightly = _convert_hotel_amount(
            hotel.price_per_night, hotel.currency, trip_currency, fx_rates
        )
        tier = _infer_hotel_tier(
            hotel,
            p33=p33,
            p67=p67,
            comparable_nightly=comparable_nightly,
        )
        fit_status, fit_note = _evaluate_total_budget_fit(
            total_stay_min=hotel.total_stay_price_min or hotel.total_stay_price,
            total_stay_max=hotel.total_stay_price_max or hotel.total_stay_price,
            stay_currency=hotel.currency,
            total_trip_budget=total_trip_budget,
            trip_currency=trip_currency,
            other_expenses_total=other_expenses_total,
            core_other_complete=core_other_complete,
            fx_rates=fx_rates,
        )
        canon_hotel = (
            fx_rates.convert(
                hotel.total_stay_price or hotel.price_per_night,
                hotel.currency,
                trip_currency,
                unit=hotel.pricing_unit,
                scope=hotel.price_scope.value if hotel.price_scope else "per_room_per_night",
                evidence_status=hotel.price_status.value,
            )
            if (
                fx_rates is not None
                and (hotel.total_stay_price or hotel.price_per_night) is not None
            )
            else None
        )
        if fit_status in (BudgetFitStatus.WITHIN_BUDGET, BudgetFitStatus.NEAR_BUDGET):
            matches: bool | None = True
        elif fit_status == BudgetFitStatus.OVER_BUDGET:
            matches = False
        else:
            matches = hotel.matches_budget
        classified_hotels.append(
            hotel.model_copy(
                update={
                    "tier": tier,
                    "budget_fit": fit_status,
                    "budget_fit_note": fit_note,
                    "matches_budget": matches,
                    "canonical_money": canon_hotel,
                }
            )
        )

    # Collect area evidence prices (destination-specific) without forcing trip_currency on bare text
    area_ranges: list[tuple[float, float, str]] = []
    for area in areas:
        parsed_area = parse_price_note_details(
            area.price_range,
            fallback_currency=None,
            context_text=destination,
        )
        if parsed_area.unit_min is not None and parsed_area.currency:
            conv_min = _convert_hotel_amount(
                parsed_area.unit_min, parsed_area.currency, trip_currency, fx_rates
            )
            conv_max = _convert_hotel_amount(
                parsed_area.unit_max or parsed_area.unit_min,
                parsed_area.currency,
                trip_currency,
                fx_rates,
            )
            if conv_min is not None and trip_currency:
                area_ranges.append((conv_min, conv_max or conv_min, trip_currency))
            else:
                area_ranges.append(
                    (
                        parsed_area.unit_min,
                        parsed_area.unit_max or parsed_area.unit_min,
                        parsed_area.currency,
                    )
                )

    destination_median: float | None = None
    destination_currency: str | None = trip_currency
    if same_currency_prices:
        destination_median = same_currency_prices[len(same_currency_prices) // 2]
        if not destination_currency:
            destination_currency = next((h.currency for h in classified_hotels if h.currency), None)
    elif area_ranges:
        mids = sorted((r[0] + r[1]) / 2.0 for r in area_ranges)
        destination_median = mids[len(mids) // 2]
        destination_currency = area_ranges[0][2]

    tier_summaries: list[AccommodationTierSummary] = []
    for tier_enum, label in _TIER_ORDER:
        tier_hotels = [h for h in classified_hotels if h.tier == tier_enum]
        priced = [
            h for h in tier_hotels if h.price_range_min is not None or h.price_per_night is not None
        ]
        tier_links = [
            ExternalLinkSchema(
                label=lnk.label,
                url=lnk.url,
                provider=lnk.provider,
                link_type=lnk.link_type,
                is_external=True,
                is_search_link=lnk.is_search_link,
                availability_note=lnk.availability_note,
            )
            for lnk in BookingLinkBuilder.hotel_search_links(
                destination=destination,
                checkin=checkin,
                checkout=checkout,
                guests=stay.travellers,
                rooms=stay.rooms,
                tier=tier_enum.value,
            )[:4]
        ]

        if priced:
            converted_rows: list[tuple[float, float, float, float]] = []
            if trip_currency and fx_rates is not None:
                for h in priced:
                    c_n_min = _convert_hotel_amount(
                        h.price_range_min or h.price_per_night, h.currency, trip_currency, fx_rates
                    )
                    c_n_max = _convert_hotel_amount(
                        h.price_range_max or h.price_per_night, h.currency, trip_currency, fx_rates
                    )
                    c_t_min = _convert_hotel_amount(
                        h.total_stay_price_min or h.total_stay_price,
                        h.currency,
                        trip_currency,
                        fx_rates,
                    )
                    c_t_max = _convert_hotel_amount(
                        h.total_stay_price_max or h.total_stay_price,
                        h.currency,
                        trip_currency,
                        fx_rates,
                    )
                    if (
                        c_n_min is not None
                        and c_n_max is not None
                        and c_t_min is not None
                        and c_t_max is not None
                    ):
                        converted_rows.append((c_n_min, c_n_max, c_t_min, c_t_max))
            if len(converted_rows) == len(priced) and trip_currency:
                n_mins = [r[0] for r in converted_rows]
                n_maxs = [r[1] for r in converted_rows]
                t_mins = [r[2] for r in converted_rows]
                t_maxs = [r[3] for r in converted_rows]
                tier_curr: str | None = trip_currency
            else:
                primary_curr = next(
                    (h.currency for h in priced if h.currency), destination_currency
                )
                same_curr_priced = [h for h in priced if h.currency == primary_curr] or priced
                n_mins = [
                    float(h.price_range_min or h.price_per_night or 0.0) for h in same_curr_priced
                ]
                n_maxs = [
                    float(h.price_range_max or h.price_per_night or 0.0) for h in same_curr_priced
                ]
                t_mins = [
                    float(h.total_stay_price_min or h.total_stay_price or 0.0)
                    for h in same_curr_priced
                ]
                t_maxs = [
                    float(h.total_stay_price_max or h.total_stay_price or 0.0)
                    for h in same_curr_priced
                ]
                tier_curr = primary_curr
            nightly_min = round(min(n_mins), 2)
            nightly_max = round(max(n_maxs), 2)
            total_min = round(min(t_mins), 2)
            total_max = round(max(t_maxs), 2)
            best_opt = max(priced, key=lambda h: h.rank_score or 0.0)
            has_verified = any(h.price_status == BookingPriceStatus.VERIFIED_OFFER for h in priced)
            has_indicative = any(
                h.price_status == BookingPriceStatus.SOURCED_INDICATIVE for h in priced
            )
            price_status = (
                BookingPriceStatus.VERIFIED_OFFER
                if has_verified
                else (
                    BookingPriceStatus.SOURCED_INDICATIVE
                    if has_indicative
                    else BookingPriceStatus.ESTIMATED
                )
            )
            conf = (
                DataConfidence.VERIFIED
                if any(h.confidence_status == DataConfidence.VERIFIED for h in priced)
                else DataConfidence.ESTIMATED
            )
            is_est = not has_verified
            explanation = (
                f"{len(tier_hotels)} researched {label.lower()} option(s) in {destination} "
                f"across {stay.nights} night(s) and {stay.rooms} room(s)."
            )
            if is_est:
                explanation += (
                    " Prices shown are indicative source figures or estimates, "
                    "not live confirmed quotes."
                )
        elif destination_median and destination_currency and len(same_currency_prices) >= 1:
            # Destination-derived indicative range only when destination rates actually exist
            ratio_map = {
                AccommodationTier.BUDGET: (0.45, 0.7),
                AccommodationTier.MIDRANGE: (0.85, 1.25),
                AccommodationTier.PREMIUM: (1.55, 2.3),
            }
            lo_f, hi_f = ratio_map[tier_enum]
            nightly_min = round(destination_median * lo_f, -1 if destination_median >= 1000 else 0)
            nightly_max = round(destination_median * hi_f, -1 if destination_median >= 1000 else 0)
            total_min = round(nightly_min * stay.nights * stay.rooms, 2)
            total_max = round(nightly_max * stay.nights * stay.rooms, 2)
            tier_curr = destination_currency
            best_opt = None
            price_status = BookingPriceStatus.ESTIMATED
            conf = DataConfidence.ESTIMATED
            is_est = True
            explanation = (
                f"No direct {label.lower()} properties were retrieved; indicative range derived "
                f"from other researched {destination} accommodation rates "
                "(estimate, not a confirmed booking price)."
            )
        else:
            nightly_min = nightly_max = total_min = total_max = None
            tier_curr = destination_currency
            best_opt = tier_hotels[0] if tier_hotels else None
            price_status = BookingPriceStatus.UNAVAILABLE
            conf = DataConfidence.UNKNOWN
            is_est = True
            explanation = (
                f"Reliable {label.lower()} rates could not be verified from retrieved sources for "
                f"{destination}. Use external search links to check live rates for your dates."
            )

        fit_status, fit_note = _evaluate_total_budget_fit(
            total_stay_min=total_min,
            total_stay_max=total_max,
            stay_currency=tier_curr,
            total_trip_budget=total_trip_budget,
            trip_currency=trip_currency,
            other_expenses_total=other_expenses_total,
            core_other_complete=core_other_complete,
            fx_rates=fx_rates,
        )
        if fit_note and fit_note not in explanation:
            explanation = f"{explanation} {fit_note}".strip()

        assumptions = list(stay.assumptions)
        if is_est and total_min is not None:
            assumptions.append(
                "Estimate based on retrieved destination figures, excluding taxes unless stated."
            )

        tier_summaries.append(
            AccommodationTierSummary(
                tier=tier_enum,
                label=label,
                nightly_min=nightly_min,
                nightly_max=nightly_max,
                total_stay_min=total_min,
                total_stay_max=total_max,
                currency=tier_curr,
                nights=stay.nights,
                rooms=stay.rooms,
                guests=stay.travellers,
                price_status=price_status,
                confidence_status=conf,
                option_count=len(tier_hotels),
                recommended_option_id=best_opt.id if best_opt else None,
                recommended_option_name=best_opt.name if best_opt else None,
                is_recommended_tier=False,
                budget_fit=fit_status,
                is_estimated=is_est,
                explanation=explanation,
                assumptions=assumptions[:6],
                booking_links=tier_links,
            )
        )

    # Choose recommended tier considering overall trip budget, quality/options, and fit
    recommended_tier, reason = _pick_recommended_tier(
        tier_summaries,
        total_trip_budget=total_trip_budget,
        trip_currency=trip_currency,
        other_expenses_total=other_expenses_total,
        preferred_style=(requirements.travel_style or "").lower(),
        fx_rates=fx_rates,
    )
    if recommended_tier is not None:
        tier_summaries = [
            ts.model_copy(update={"is_recommended_tier": ts.tier == recommended_tier})
            for ts in tier_summaries
        ]

    return classified_hotels, tier_summaries, recommended_tier, reason


def _pick_recommended_tier(
    tiers: list[AccommodationTierSummary],
    *,
    total_trip_budget: float | None,
    trip_currency: str | None,
    other_expenses_total: float,
    preferred_style: str,
    fx_rates: FXRateTable | None = None,
) -> tuple[AccommodationTier | None, str]:
    priced_tiers = [t for t in tiers if t.total_stay_min is not None]
    if not priced_tiers:
        if "luxury" in preferred_style or "premium" in preferred_style:
            fallback_order = [
                AccommodationTier.PREMIUM,
                AccommodationTier.MIDRANGE,
                AccommodationTier.BUDGET,
            ]
        elif "budget" in preferred_style or "backpack" in preferred_style:
            fallback_order = [
                AccommodationTier.BUDGET,
                AccommodationTier.MIDRANGE,
                AccommodationTier.PREMIUM,
            ]
        else:
            fallback_order = [
                AccommodationTier.MIDRANGE,
                AccommodationTier.BUDGET,
                AccommodationTier.PREMIUM,
            ]
        by_tier = {t.tier: t for t in tiers}
        populated_tier = next(
            (
                tier_key
                for tier_key in fallback_order
                if by_tier.get(tier_key) is not None and by_tier[tier_key].option_count > 0
            ),
            None,
        )
        if populated_tier is not None:
            chosen_summary = by_tier[populated_tier]
            return (
                populated_tier,
                f"Verified nightly rates are unavailable; {chosen_summary.label} is highlighted "
                f"because researched options were found in this tier "
                f"({chosen_summary.option_count}).",
            )
        return (
            AccommodationTier.MIDRANGE,
            "Reliable nightly rates could not be verified across tiers; "
            "Midrange search links are highlighted as a balanced starting point.",
        )

    fitting = [
        t
        for t in priced_tiers
        if t.budget_fit in (BudgetFitStatus.WITHIN_BUDGET, BudgetFitStatus.NEAR_BUDGET)
    ]

    if fitting:
        # Prefer Midrange or style-aligned tier when it fits comfortably AND has researched options
        if "luxury" in preferred_style or "premium" in preferred_style:
            order = [
                AccommodationTier.PREMIUM,
                AccommodationTier.MIDRANGE,
                AccommodationTier.BUDGET,
            ]
        elif "budget" in preferred_style or "backpack" in preferred_style:
            order = [
                AccommodationTier.BUDGET,
                AccommodationTier.MIDRANGE,
                AccommodationTier.PREMIUM,
            ]
        else:
            order = [
                AccommodationTier.MIDRANGE,
                AccommodationTier.BUDGET,
                AccommodationTier.PREMIUM,
            ]

        # Prioritize tiers with actual researched options when multiple tiers fit comfortably
        with_options = [t for t in fitting if t.option_count > 0]
        pool = with_options or fitting
        by_tier = {t.tier: t for t in pool}
        chosen = next((by_tier[k] for k in order if k in by_tier), pool[0])
        budget_fmt_curr = trip_currency or chosen.currency or ""
        if total_trip_budget and budget_fmt_curr:
            fmt_total = format_currency_amount(total_trip_budget, budget_fmt_curr)
            return (
                chosen.tier,
                f"{chosen.label} tier offers the strongest comfort-to-cost balance within "
                f"your {fmt_total} total trip budget (after non-accommodation expenses).",
            )
        return (
            chosen.tier,
            f"{chosen.label} tier provides balanced comfort, location, and pricing evidence.",
        )

    # Otherwise recommend lowest-cost option and explain shortfall clearly
    cheapest = min(priced_tiers, key=lambda t: t.total_stay_min or float("inf"))
    if cheapest.budget_fit == BudgetFitStatus.OVER_BUDGET and total_trip_budget and trip_currency:
        raw_stay_cost = cheapest.total_stay_max or cheapest.total_stay_min or 0.0
        stay_cost = (
            _convert_hotel_amount(raw_stay_cost, cheapest.currency, trip_currency, fx_rates)
            or raw_stay_cost
        )
        shortfall = max(0.0, round(stay_cost + other_expenses_total - total_trip_budget, 2))
        fmt_short = format_currency_amount(shortfall, trip_currency)
        fmt_total = format_currency_amount(total_trip_budget, trip_currency)
        return (
            cheapest.tier,
            f"Even {cheapest.label} stays push the trip total ~{fmt_short} above your "
            f"{fmt_total} budget. Consider shorter dates, off-center areas, "
            "or trimming other trip spending.",
        )
    return (
        cheapest.tier,
        f"{cheapest.label} tier keeps accommodation costs manageable while "
        "remaining trip expenses are finalized.",
    )
