"""Deterministic requirement parsing, merging and conversation formatting."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from planmytravel.planning.budget import _CURRENCY_SYMBOLS as _CANONICAL_CURRENCY_SYMBOLS
from planmytravel.planning.geo.hierarchy import split_multi_destinations
from planmytravel.planning.money import _SYMBOL_PREFIX_MAP
from planmytravel.schemas.requirements import (
    OPTIONAL_FIELDS,
    REQUIRED_FIELDS,
    AssistantTurn,
    Budget,
    BudgetBasis,
    BudgetPreference,
    RequirementsPatch,
    RequirementUpdate,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.trip import NextQuestion

MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

MONTH_LOOKUP = {name.lower(): index + 1 for index, name in enumerate(MONTH_NAMES)} | {
    name[:3].lower(): index + 1 for index, name in enumerate(MONTH_NAMES)
}

FIELD_LABELS: dict[str, str] = {
    "destination": "Destination",
    "duration_days": "Duration",
    "travel_dates": "Travel dates",
    "departure_location": "Departure location",
    "travellers": "Travellers",
    "budget": "Budget",
    "interests": "Interests",
    "travel_style": "Travel style",
    "accommodation_preference": "Accommodation",
    "special_requirements": "Special requirements",
}

QUESTION_TEMPLATES: dict[str, tuple[str, str, str, list[str]]] = {
    "destination": (
        "Destination",
        "Where would you like to go?",
        "text",
        [],
    ),
    "duration_days": (
        "Duration",
        "How many days would you like to travel for?",
        "number",
        ["3 days", "5 days", "7 days", "10 days"],
    ),
    "travel_dates": (
        "Travel dates",
        "When are you thinking of travelling?",
        "text",
        ["Flexible", "Next month", "This summer", "Next winter"],
    ),
    "departure_location": (
        "Departure location",
        "Where will you be travelling from?",
        "text",
        [],
    ),
    "travellers": (
        "Travellers",
        "How many people will be travelling?",
        "choice",
        ["Solo", "Couple", "Family of 4", "Group of 6"],
    ),
    "budget": (
        "Budget",
        "What budget would you like to plan around?",
        "text",
        ["Under ₹50,000", "Under ₹1,00,000", "Under $1,000", "Flexible"],
    ),
}

_WEAK_ACKNOWLEDGEMENT = (
    r"ok|okay|sure|right|great|perfect|thanks|thank you|alright|all right|"
    r"got it|understood|cool|nice|awesome|fine"
)

_STRONG_CONFIRMATION = (
    r"yes|yeah|yep|yup|confirm|confirmed|correct|absolutely|exactly|"
    r"looks good|sounds good|all good|that works|that'?s right|go ahead|proceed|"
    r"let'?s go|do it|please confirm|start research(?:ing)?|start the research"
)

# A bare "okay" or "thanks" is an acknowledgement, not permission to confirm or
# start research. Confirmation requires a strong phrase, optionally wrapped in
# acknowledgement words ("okay, sounds good").
CONFIRMATION_PATTERN = re.compile(
    rf"^(?:(?:{_WEAK_ACKNOWLEDGEMENT})(?:[,\s]+))?"
    rf"(?:{_STRONG_CONFIRMATION})"
    rf"(?:[,\s]+(?:{_STRONG_CONFIRMATION}|{_WEAK_ACKNOWLEDGEMENT}|please|then|now))*"
    r"[.!]*$",
    re.IGNORECASE,
)

ACKNOWLEDGEMENT_PATTERN = re.compile(
    rf"^(?:{_WEAK_ACKNOWLEDGEMENT}|no problem|no worries|sounds good)"
    rf"(?:[,\s]+(?:{_WEAK_ACKNOWLEDGEMENT}|no problem|no worries|sounds good|"
    r"please|then|now))*[.!]*$",
    re.IGNORECASE,
)

START_RESEARCH_PATTERN = re.compile(
    r"\b(?:start|begin|proceed with|go ahead with|ready for|ready to start)\s+"
    r"(?:the\s+)?research(?:ing)?\b"
    r"|\b(?:start researching|begin researching|start the research|research now)\b"
    r"|\b(?:let'?s|i'?d like to|i want to)\s+(?:start|begin)\s+"
    r"(?:the\s+)?research(?:ing)?\b",
    re.IGNORECASE,
)

SKIP_PREFERENCES_PATTERN = re.compile(
    r"^(?:skip(?: the)? preferences|skip(?: them| this)?|no preferences?|"
    r"no optional preferences?|nothing else|that'?s all|that'?s it|i'?m done|"
    r"i am done|no more preferences|continue|move on|let'?s continue|next|"
    r"none|nothing|no thanks|no thank you)"
    r"(?:[,\s]+(?:please|thanks|thank you|then|now))*[.!]*$",
    re.IGNORECASE,
)

NONE_LIST_PATTERN = re.compile(
    r"^(?:none|nothing|no|n/?a|not applicable|no special requirements?|"
    r"no preferences?|nothing special|no requirements?)$",
    re.IGNORECASE,
)

NO_SPECIAL_REQUIREMENTS_PATTERN = re.compile(
    r"\b(?:no|none|nothing|not any|don'?t have any|do not have any|"
    r"doesn'?t have any|does not have any)\b[^.!?]*\b(?:special requirements?|"
    r"dietary requirements?|accessibility requirements?|requirements?)\b"
    r"|\bnothing special\b",
    re.IGNORECASE,
)

CHANGE_PATTERN = re.compile(
    r"\b(?:change|changes|modify|adjust|update|instead|actually|different|swap|replace|"
    r"add|remove|include|exclude|but|not|no|make it|rather|prefer)\b",
    re.IGNORECASE,
)

REJECTION_PATTERN = re.compile(
    r"^(?:no|nope|nah|not now|not yet|no thanks|don'?t|do not|cancel|hold on|wait)$",
    re.IGNORECASE,
)


def _clean_text(value: str | None, *, max_length: int = 160) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def _clean_list(values: list[str] | str | None) -> list[str] | None:
    if values is None:
        return None
    if isinstance(values, str):
        text = values.strip()
        if not text or NONE_LIST_PATTERN.fullmatch(text):
            return []
        parts = [part.strip() for part in text.split(",")]
    else:
        parts = [str(part).strip() for part in values]
    cleaned = [part for part in parts if part]
    if len(cleaned) == 1 and NONE_LIST_PATTERN.fullmatch(cleaned[0]):
        return []
    return list(dict.fromkeys(cleaned))


def _coerce_int(value: int | str | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    match = re.search(r"\d+", value)
    return int(match.group()) if match else None


def parse_duration_days(value: int | str | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 365 else None
    text = value.strip().lower()
    if not text:
        return None
    if "fortnight" in text:
        return 14
    if "weekend" in text:
        return 2
    match = re.search(r"(\d+)\s*(day|days|night|nights|week|weeks|month|months)?", text)
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2) or "day"
    if unit.startswith("week"):
        amount *= 7
    elif unit.startswith("month"):
        amount *= 30
    return amount if 1 <= amount <= 365 else None


def parse_duration_nights(value: int | str | None) -> int | None:
    parsed = _coerce_int(value)
    if parsed is None:
        return None
    return parsed if 1 <= parsed <= 365 else None


def parse_rooms(value: int | str | None) -> int | None:
    parsed = _coerce_int(value)
    if parsed is None:
        return None
    return parsed if 1 <= parsed <= 20 else None


def parse_travellers(value: int | str | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 100 else None
    text = value.strip().lower()
    if not text:
        return None
    if re.search(r"\b(?:solo|alone|just me|by myself|on my own)\b", text):
        return 1
    if re.search(r"\b(?:couple|my partner|two of us|both of us)\b", text):
        return 2
    match = re.search(r"(?:family|group)\s+of\s+(\d+)", text)
    if match:
        return int(match.group(1)) if 1 <= int(match.group(1)) <= 100 else None
    match = re.search(r"(\d+)\s*(?:people|persons?|travellers?|travelers?|adults?|guests?)", text)
    if match:
        return int(match.group(1)) if 1 <= int(match.group(1)) <= 100 else None
    if re.fullmatch(r"\d+", text):
        amount = int(text)
        return amount if 1 <= amount <= 100 else None
    return None


# Reuse canonical currency metadata from planning.money (single source of truth).
# Exclude ambiguous prose words like "try" (English verb) from free-text fallback matching.
_AMBIGUOUS_FREE_TEXT_CODES: frozenset[str] = frozenset({"try", "rm", "元"})

CURRENCY_SYMBOLS: dict[str, str] = {
    token: code
    for token, code in _SYMBOL_PREFIX_MAP.items()
    if len(token) == 1 and not token.isascii() and token not in _AMBIGUOUS_FREE_TEXT_CODES
} | {"$": "USD"}

CURRENCY_CODES: dict[str, str] = {
    token: code
    for token, code in _SYMBOL_PREFIX_MAP.items()
    if (len(token) > 1 or token.isascii())
    and token not in CURRENCY_SYMBOLS
    and token not in _AMBIGUOUS_FREE_TEXT_CODES
    and not token.endswith(".")
}

_BUDGET_PREFERENCE_LABELS: dict[BudgetPreference, str] = {
    BudgetPreference.LOW: "Low",
    BudgetPreference.MODERATE: "Moderate",
    BudgetPreference.HIGH: "High",
}

_BUDGET_PREFERENCE_PATTERNS: tuple[tuple[BudgetPreference, re.Pattern[str]], ...] = (
    (
        BudgetPreference.LOW,
        re.compile(
            r"\b(?:low(?:\s+budget)?|budget[\s-]?friendly|cheap|affordable|backpacker|"
            r"economical|economy)\b",
            re.IGNORECASE,
        ),
    ),
    (
        BudgetPreference.MODERATE,
        re.compile(
            r"\b(?:moderate(?:\s+budget)?|mid[\s-]?range|medium(?:\s+budget)?|"
            r"balanced|standard|comfortable)\b",
            re.IGNORECASE,
        ),
    ),
    (
        BudgetPreference.HIGH,
        re.compile(
            r"\b(?:high(?:\s+budget|[\s-]?end)?|luxury|upscale|premium|splurge)\b",
            re.IGNORECASE,
        ),
    ),
)

_CURRENCY_PREFIX_PATTERN = "|".join(
    sorted(
        {
            *(re.escape(sym) for sym in CURRENCY_SYMBOLS),
            *(re.escape(code) for code in CURRENCY_CODES),
            r"rs\.",
        },
        key=len,
        reverse=True,
    )
)


def parse_budget_preference(value: str | None) -> BudgetPreference | None:
    """Parse a qualitative budget preference without inventing a numeric amount."""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    for pref, pattern in _BUDGET_PREFERENCE_PATTERNS:
        if pattern.search(text):
            return pref
    return None


MAGNITUDES = {
    "k": 1_000,
    "thousand": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "cr": 10_000_000,
    "million": 1_000_000,
    "mn": 1_000_000,
    "billion": 1_000_000_000,
    "bn": 1_000_000_000,
}


def parse_budget_text(value: str | None) -> Budget | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    lower = text.lower()
    if re.fullmatch(r"(?:flexible|any budget|not sure|no budget)", lower):
        return None

    # Prefer multi-char currency prefixes (e.g. "S$", "US$", "A$", "HK$", "NT$", "CN¥")
    # before single-char symbols like "$".
    currency: str | None = None
    for token in sorted(CURRENCY_CODES, key=len, reverse=True):
        if "$" in token or "¥" in token:
            if token in lower:
                currency = CURRENCY_CODES[token]
                break
    if currency is None:
        for symbol, code in CURRENCY_SYMBOLS.items():
            if symbol in text:
                currency = code
                break
    if currency is None:
        for code_token in sorted(CURRENCY_CODES, key=len, reverse=True):
            if code_token.isalpha() and re.search(rf"\b{re.escape(code_token)}\b", lower):
                currency = CURRENCY_CODES[code_token]
                break

    basis: BudgetBasis | None = None
    if re.search(r"\b(?:per person|per head|each|pp)\b", lower):
        basis = BudgetBasis.PER_PERSON
    elif re.search(r"\b(?:total|altogether|for all|overall)\b", lower):
        basis = BudgetBasis.TOTAL

    preference = parse_budget_preference(text)

    match = re.search(
        rf"(?:({_CURRENCY_PREFIX_PATTERN})\s*)?"
        r"(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr|k|thousand|million|mn|billion|bn)?",
        text,
        re.IGNORECASE,
    )
    if not match:
        if preference is not None or currency is not None:
            return Budget(amount=None, currency=currency, basis=basis, preference=preference)
        return None
    raw_number = match.group(2).replace(",", "")
    try:
        amount = float(raw_number)
    except ValueError:
        if preference is not None or currency is not None:
            return Budget(amount=None, currency=currency, basis=basis, preference=preference)
        return None
    magnitude = (match.group(3) or "").lower()
    amount *= MAGNITUDES.get(magnitude, 1)
    if amount <= 0:
        return (
            Budget(amount=None, currency=currency, basis=basis, preference=preference)
            if preference
            else None
        )
    if currency is None and magnitude in {"lakh", "lakhs", "lac", "lacs", "crore", "crores", "cr"}:
        currency = "INR"

    return Budget(
        amount=round(amount, 2),
        currency=currency,
        basis=basis,
        preference=preference,
    )


def _month_from_token(token: str) -> int | None:
    return MONTH_LOOKUP.get(token.lower()[:3]) or MONTH_LOOKUP.get(token.lower())


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_travel_dates_text(
    value: str | None, *, reference: date | None = None
) -> TravelDates | None:
    if value is None:
        return None
    text = " ".join(value.split()).strip()
    if not text:
        return None
    lower = text.lower()
    if re.search(r"\b(?:flexible|any ?time|not sure|not decided|unsure)\b", lower):
        return TravelDates(precision=TravelDatePrecision.FLEXIBLE, description=text)

    iso_range = re.search(
        r"\b(\d{4})-(\d{2})-(\d{2})\b\s*(?:to|until|through|[-\u2013])\s*"
        r"\b(\d{4})-(\d{2})-(\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if iso_range:
        start = _safe_date(
            int(iso_range.group(1)), int(iso_range.group(2)), int(iso_range.group(3))
        )
        end = _safe_date(int(iso_range.group(4)), int(iso_range.group(5)), int(iso_range.group(6)))
        if start and end:
            return TravelDates(
                precision=TravelDatePrecision.RANGE,
                start_date=start,
                end_date=end,
                month=start.month,
                year=start.year,
                description=text,
            )

    iso_match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if iso_match:
        parsed = _safe_date(
            int(iso_match.group(1)),
            int(iso_match.group(2)),
            int(iso_match.group(3)),
        )
        if parsed:
            return TravelDates(
                precision=TravelDatePrecision.EXACT,
                start_date=parsed,
                month=parsed.month,
                year=parsed.year,
                description=text,
            )

    # 5 December 2026 to 10 December 2026
    two_dates = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})\s*"
        r"(?:to|until|through|[-\u2013])\s*"
        r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})",
        text,
        re.IGNORECASE,
    )
    if two_dates:
        start_month = _month_from_token(two_dates.group(2))
        end_month = _month_from_token(two_dates.group(5))
        if start_month and end_month:
            start = _safe_date(int(two_dates.group(3)), start_month, int(two_dates.group(1)))
            end = _safe_date(int(two_dates.group(6)), end_month, int(two_dates.group(4)))
            if start and end:
                return TravelDates(
                    precision=TravelDatePrecision.RANGE,
                    start_date=start,
                    end_date=end,
                    month=start.month,
                    year=start.year,
                    description=text,
                )

    # 5-10 December 2026
    range_match = re.search(
        r"\b(\d{1,2})\s*[-\u2013]\s*(\d{1,2})\s+([A-Za-z]+)(?:\s+(\d{4}))?", text
    )
    if range_match:
        month = _month_from_token(range_match.group(3))
        year = int(range_match.group(4)) if range_match.group(4) else None
        if month:
            start = _safe_date(year, month, int(range_match.group(1))) if year else None
            end = _safe_date(year, month, int(range_match.group(2))) if year else None
            return TravelDates(
                precision=TravelDatePrecision.RANGE,
                start_date=start,
                end_date=end,
                month=month,
                year=year,
                description=text,
            )

    # December 5-10, 2026
    range_match = re.search(
        r"\b([A-Za-z]+)\s+(\d{1,2})\s*[-\u2013]\s*(\d{1,2})(?:,?\s+(\d{4}))?", text
    )
    if range_match:
        month = _month_from_token(range_match.group(1))
        year = int(range_match.group(4)) if range_match.group(4) else None
        if month:
            start = _safe_date(year, month, int(range_match.group(2))) if year else None
            end = _safe_date(year, month, int(range_match.group(3))) if year else None
            return TravelDates(
                precision=TravelDatePrecision.RANGE,
                start_date=start,
                end_date=end,
                month=month,
                year=year,
                description=text,
            )

    day_month = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)(?:\s+(\d{4}))?", text)
    if day_month:
        month = _month_from_token(day_month.group(2))
        year = int(day_month.group(3)) if day_month.group(3) else None
        if month:
            parsed = _safe_date(year, month, int(day_month.group(1))) if year else None
            return TravelDates(
                precision=TravelDatePrecision.EXACT if parsed else TravelDatePrecision.UNKNOWN,
                start_date=parsed,
                month=month,
                year=year,
                description=text,
            )

    month_year = re.search(r"\b([A-Za-z]+)\s+(\d{4})\b", text)
    if month_year:
        month = _month_from_token(month_year.group(1))
        if month:
            return TravelDates(
                precision=TravelDatePrecision.MONTH_YEAR,
                month=month,
                year=int(month_year.group(2)),
                description=text,
            )

    month_only = re.search(r"\b([A-Za-z]+)\b", text)
    if month_only:
        month = _month_from_token(month_only.group(1))
        if month:
            return TravelDates(
                precision=TravelDatePrecision.MONTH,
                month=month,
                description=text,
            )

    year_only = re.search(r"\b(19\d{2}|20\d{2}|21\d{2})\b", text)
    if year_only:
        return TravelDates(
            precision=TravelDatePrecision.YEAR,
            year=int(year_only.group(1)),
            description=text,
        )

    return TravelDates(precision=TravelDatePrecision.UNKNOWN, description=text)


def _normalize_travel_dates(value: TravelDates | str | None) -> TravelDates | None:
    if value is None:
        return None
    if isinstance(value, str):
        return parse_travel_dates_text(value)
    data = value.model_dump()
    precision = value.precision
    if precision == TravelDatePrecision.UNKNOWN:
        if value.start_date and value.end_date:
            precision = TravelDatePrecision.RANGE
        elif value.start_date:
            precision = TravelDatePrecision.EXACT
        elif value.month and value.year:
            precision = TravelDatePrecision.MONTH_YEAR
        elif value.month:
            precision = TravelDatePrecision.MONTH
        elif value.year:
            precision = TravelDatePrecision.YEAR
    data["precision"] = precision
    return TravelDates.model_validate(data)


def _normalize_budget(value: Budget | str | None) -> Budget | None:
    if value is None:
        return None
    if isinstance(value, str):
        return parse_budget_text(value)
    amount = value.amount
    if amount is not None and amount <= 0:
        amount = None
    return Budget(
        amount=amount,
        currency=value.currency,
        basis=value.basis,
        preference=value.preference,
    )


def _derive_confirmed_destinations_from_text(destination: str | None) -> list[str] | None:
    """Derive ordered city names only when destination explicitly lists multiple cities."""
    parsed = split_multi_destinations(destination)
    if len(parsed) < 2:
        return None
    city_names = [
        loc.name
        for loc in parsed
        if loc.location_type in ("city", "locality", "venue") and loc.name
    ]
    return city_names if len(city_names) >= 2 else None


def normalize_update(update: RequirementUpdate) -> dict[str, Any]:
    """Normalize only fields that the model actually extracted."""
    result: dict[str, Any] = {}
    if update.destination is not None:
        result["destination"] = _clean_text(update.destination)
    if update.confirmed_destinations is not None:
        result["confirmed_destinations"] = _clean_list(update.confirmed_destinations) or []
    if update.destination_scope_mode is not None:
        result["destination_scope_mode"] = update.destination_scope_mode
    if update.duration_days is not None:
        duration = parse_duration_days(update.duration_days)
        if duration:
            result["duration_days"] = duration
    if update.duration_nights is not None:
        nights = parse_duration_nights(update.duration_nights)
        if nights:
            result["duration_nights"] = nights
    if update.travel_dates is not None:
        dates = _normalize_travel_dates(update.travel_dates)
        if dates:
            result["travel_dates"] = dates
    if update.departure_location is not None:
        result["departure_location"] = _clean_text(update.departure_location)
    if update.travellers is not None:
        travellers = parse_travellers(update.travellers)
        if travellers:
            result["travellers"] = travellers
    if update.rooms is not None:
        rooms = parse_rooms(update.rooms)
        if rooms:
            result["rooms"] = rooms
    if update.budget is not None:
        budget = _normalize_budget(update.budget)
        if budget and (
            budget.amount is not None
            or budget.currency is not None
            or budget.preference is not None
        ):
            result["budget"] = budget
    if update.interests is not None:
        result["interests"] = _clean_list(update.interests) or []
    if update.travel_style is not None:
        result["travel_style"] = _clean_text(update.travel_style, max_length=120)
    if update.accommodation_preference is not None:
        result["accommodation_preference"] = _clean_text(
            update.accommodation_preference, max_length=120
        )
    if update.special_requirements is not None:
        result["special_requirements"] = _clean_list(update.special_requirements) or []
    return result


def merge_requirements(
    current: TripRequirements, update: RequirementUpdate | dict[str, Any]
) -> TripRequirements:
    data = current.model_dump()
    normalized = update if isinstance(update, dict) else normalize_update(update)
    old_dest = (current.destination or "").strip().casefold()

    for field, value in normalized.items():
        if value is None:
            continue
        if field == "budget":
            incoming: Budget = value
            existing = current.budget
            if incoming.preference is not None and incoming.amount is None:
                # Explicit switch to qualitative preference clears stale numeric amount.
                amount = None
                preference = incoming.preference
            elif incoming.amount is not None and incoming.preference is None:
                # Explicit switch to numeric budget clears stale qualitative preference.
                amount = incoming.amount
                preference = None
            else:
                amount = (
                    incoming.amount
                    if incoming.amount is not None
                    else (existing.amount if existing else None)
                )
                preference = (
                    incoming.preference
                    if incoming.preference is not None
                    else (existing.preference if existing else None)
                )
            currency = incoming.currency or (existing.currency if existing else None)
            basis = (
                incoming.basis
                if incoming.basis is not None
                else (existing.basis if existing else None)
            )
            data["budget"] = Budget(
                amount=amount,
                currency=currency,
                basis=basis,
                preference=preference,
            ).model_dump()
        elif field == "travel_dates":
            incoming_dates: TravelDates = value
            if incoming_dates.precision == TravelDatePrecision.FLEXIBLE:
                data["travel_dates"] = incoming_dates.model_dump()
                continue
            existing = current.travel_dates
            if existing and incoming_dates.precision != TravelDatePrecision.RANGE:
                merged = existing.model_dump()
                for key, item in incoming_dates.model_dump().items():
                    if item is not None:
                        merged[key] = item
                if incoming_dates.precision != TravelDatePrecision.UNKNOWN:
                    merged["precision"] = incoming_dates.precision.value
                data["travel_dates"] = merged
            else:
                data["travel_dates"] = incoming_dates.model_dump()
        elif field in {"interests", "special_requirements"}:
            if not value:
                # An explicit empty list means "none", distinct from unknown.
                data[field] = []
            else:
                existing_values = data.get(field) or []
                data[field] = list(dict.fromkeys([*existing_values, *value]))
        elif field == "confirmed_destinations":
            data[field] = _clean_list(value) or []
        else:
            data[field] = value

    new_dest = (data.get("destination") or "").strip().casefold()
    if new_dest != old_dest:
        if "confirmed_destinations" not in normalized:
            data["confirmed_destinations"] = _derive_confirmed_destinations_from_text(
                data.get("destination")
            )
        if "destination_scope_mode" not in normalized:
            data["destination_scope_mode"] = None
    elif data.get("confirmed_destinations") is None and "confirmed_destinations" not in normalized:
        derived = _derive_confirmed_destinations_from_text(data.get("destination"))
        if derived:
            data["confirmed_destinations"] = derived

    return TripRequirements.model_validate(data)


def apply_patch(current: TripRequirements, patch: RequirementsPatch) -> TripRequirements:
    data = current.model_dump()
    old_dest = (current.destination or "").strip().casefold()
    for field in patch.model_fields_set:
        value = getattr(patch, field)
        if field == "duration_days":
            data[field] = parse_duration_days(value) if value is not None else None
        elif field == "duration_nights":
            data[field] = parse_duration_nights(value) if value is not None else None
        elif field == "travellers":
            data[field] = parse_travellers(value) if value is not None else None
        elif field == "rooms":
            data[field] = parse_rooms(value) if value is not None else None
        elif field == "budget":
            normalized = _normalize_budget(value) if value is not None else None
            data[field] = normalized.model_dump() if normalized else None
        elif field == "travel_dates":
            normalized = _normalize_travel_dates(value) if value is not None else None
            data[field] = normalized.model_dump() if normalized else None
        elif field in {"interests", "special_requirements", "confirmed_destinations"}:
            data[field] = _clean_list(value) if value is not None else None
        elif field in {
            "destination",
            "departure_location",
            "travel_style",
            "accommodation_preference",
        }:
            max_length = 120 if field in {"travel_style", "accommodation_preference"} else 160
            data[field] = _clean_text(value, max_length=max_length)
        else:
            data[field] = value
    new_dest = (data.get("destination") or "").strip().casefold()
    if new_dest != old_dest:
        if "confirmed_destinations" not in patch.model_fields_set:
            data["confirmed_destinations"] = _derive_confirmed_destinations_from_text(
                data.get("destination")
            )
        if "destination_scope_mode" not in patch.model_fields_set:
            data["destination_scope_mode"] = None
    return TripRequirements.model_validate(data)


def missing_required_fields(requirements: TripRequirements) -> list[str]:
    missing: list[str] = []
    for field in REQUIRED_FIELDS:
        value = getattr(requirements, field)
        if field == "budget":
            has_numeric = (
                value is not None and value.amount is not None and value.currency is not None
            )
            has_qualitative = value is not None and value.preference is not None
            if not (has_numeric or has_qualitative):
                missing.append(field)
        elif value is None:
            missing.append(field)
    return missing


def is_complete(requirements: TripRequirements) -> bool:
    return not missing_required_fields(requirements)


def essential_fields_changed(current: TripRequirements, updated: TripRequirements) -> bool:
    return any(getattr(current, field) != getattr(updated, field) for field in REQUIRED_FIELDS)


def diff_requirements(current: TripRequirements, updated: TripRequirements) -> dict[str, Any]:
    """Return only the fields whose values actually changed.

    The model may echo already-saved details in ``requirements``. Comparing the
    merged result against the current state keeps replies and state transitions
    deterministic and avoids re-announcing preferences the user did not change.
    """
    changed: dict[str, Any] = {}
    for field in (*REQUIRED_FIELDS, *OPTIONAL_FIELDS):
        value = getattr(updated, field)
        if getattr(current, field) != value:
            changed[field] = value
    return changed


def is_explicit_confirmation(text: str) -> bool:
    normalized = " ".join(text.lower().replace("\u2019", "'").split())
    if not normalized:
        return False
    if CHANGE_PATTERN.search(normalized) or REJECTION_PATTERN.search(normalized):
        return False
    return bool(CONFIRMATION_PATTERN.match(normalized))


def is_acknowledgement(text: str) -> bool:
    normalized = " ".join(text.lower().replace("\u2019", "'").split())
    if not normalized:
        return False
    return bool(ACKNOWLEDGEMENT_PATTERN.match(normalized))


def is_start_research(text: str) -> bool:
    normalized = " ".join(text.lower().replace("\u2019", "'").split())
    if not normalized:
        return False
    return bool(START_RESEARCH_PATTERN.search(normalized))


def is_skip_preferences(text: str) -> bool:
    normalized = " ".join(text.lower().replace("\u2019", "'").split())
    if not normalized:
        return False
    return bool(SKIP_PREFERENCES_PATTERN.match(normalized))


def is_no_special_requirements(text: str) -> bool:
    normalized = " ".join(text.lower().replace("\u2019", "'").split())
    return bool(normalized and NO_SPECIAL_REQUIREMENTS_PATTERN.search(normalized))


def apply_explicit_none_intents(text: str, updates: dict[str, Any]) -> dict[str, Any]:
    """Record deterministic "none" answers that the model may not have extracted."""
    result = dict(updates)
    if "special_requirements" not in result and is_no_special_requirements(text):
        result["special_requirements"] = []
    return result


def is_rejection(text: str) -> bool:
    normalized = " ".join(text.lower().replace("\u2019", "'").split())
    return bool(REJECTION_PATTERN.match(normalized))


def requests_change(text: str) -> bool:
    return bool(CHANGE_PATTERN.search(text.lower().replace("\u2019", "'")))


def is_repetitive(reply: str, previous_assistant_message: str | None) -> bool:
    if not previous_assistant_message:
        return False
    normalize = lambda value: re.sub(r"\s+", " ", value.strip().lower())  # noqa: E731
    return normalize(reply) == normalize(previous_assistant_message)


def next_question_for(field: str) -> NextQuestion:
    label, question, question_type, quick_replies = QUESTION_TEMPLATES.get(
        field,
        (
            FIELD_LABELS.get(field, field),
            f"Could you tell me your {FIELD_LABELS.get(field, field).lower()}?",
            "text",
            [],
        ),
    )
    return NextQuestion(
        field=field,  # type: ignore[arg-type]
        label=label,
        question=question,
        quick_replies=quick_replies,
        type=question_type,  # type: ignore[arg-type]
    )


def _format_amount(amount: float, currency: str | None) -> str:
    rounded = round(amount)
    if currency == "INR":
        text = str(rounded)
        if len(text) > 3:
            head, tail = text[:-3], text[-3:]
            groups = []
            while len(head) > 2:
                groups.insert(0, head[-2:])
                head = head[:-2]
            if head:
                groups.insert(0, head)
            return "₹" + ",".join([*groups, tail])
        return f"₹{text}"
    formatted = f"{rounded:,}"
    if currency in _CANONICAL_CURRENCY_SYMBOLS:
        return f"{_CANONICAL_CURRENCY_SYMBOLS[currency]}{formatted}"
    if currency:
        return f"{currency} {formatted}"
    return formatted


def format_budget(budget: Budget | None) -> str:
    if budget is None:
        return "Not specified"
    if budget.amount is None:
        if budget.preference is not None:
            label = _BUDGET_PREFERENCE_LABELS.get(
                budget.preference, budget.preference.value.title()
            )
            if budget.currency:
                label = f"{label} ({budget.currency})"
            if budget.basis == BudgetBasis.PER_PERSON:
                return f"{label} per person"
            if budget.basis == BudgetBasis.TOTAL:
                return f"{label} total"
            return label
        return budget.currency or "Not specified"
    text = _format_amount(budget.amount, budget.currency)
    if budget.basis == BudgetBasis.PER_PERSON:
        return f"{text} per person"
    if budget.basis == BudgetBasis.TOTAL:
        return f"{text} total"
    return text


def _format_date(value: date) -> str:
    return f"{value.day} {MONTH_NAMES[value.month - 1]} {value.year}"


def format_travel_dates(travel_dates: TravelDates | None) -> str:
    if travel_dates is None:
        return "Not specified"
    if travel_dates.precision == TravelDatePrecision.FLEXIBLE:
        return travel_dates.description or "Flexible"
    if travel_dates.start_date and travel_dates.end_date:
        return f"{_format_date(travel_dates.start_date)} to {_format_date(travel_dates.end_date)}"
    if travel_dates.start_date:
        return _format_date(travel_dates.start_date)
    if travel_dates.description:
        return travel_dates.description
    if travel_dates.month and travel_dates.year:
        return f"{MONTH_NAMES[travel_dates.month - 1]} {travel_dates.year}"
    if travel_dates.month:
        return MONTH_NAMES[travel_dates.month - 1]
    if travel_dates.year:
        return str(travel_dates.year)
    return "Not specified"


def format_field_value(field: str, value: Any) -> str:
    if value is None:
        return "Not specified"
    if field == "duration_days":
        return f"{value} day{'s' if value != 1 else ''}"
    if field == "travellers":
        return f"{value} traveller{'s' if value != 1 else ''}"
    if field == "budget":
        return format_budget(value if isinstance(value, Budget) else Budget.model_validate(value))
    if field == "travel_dates":
        return format_travel_dates(
            value if isinstance(value, TravelDates) else TravelDates.model_validate(value)
        )
    if field in {"interests", "special_requirements"}:
        values = value if isinstance(value, list) else [str(value)]
        return ", ".join(values) if values else "None"
    return str(value)


def describe_updates(update: RequirementUpdate | dict[str, Any]) -> list[str]:
    normalized = update if isinstance(update, dict) else normalize_update(update)
    notes: list[str] = []
    for field in (*REQUIRED_FIELDS, *OPTIONAL_FIELDS):
        if field not in normalized:
            continue
        value = normalized[field]
        if field == "destination":
            notes.append(f"destination: {value}")
        elif field == "departure_location":
            notes.append(f"departing from {value}")
        elif field == "duration_days":
            notes.append(f"duration: {format_field_value(field, value)}")
        elif field == "travel_dates":
            notes.append(f"travel dates: {format_field_value(field, value)}")
        elif field == "travellers":
            notes.append(format_field_value(field, value))
        elif field == "budget":
            notes.append(f"budget: {format_field_value(field, value)}")
        elif field in {"interests", "special_requirements"}:
            notes.append(f"{FIELD_LABELS[field].lower()}: {format_field_value(field, value)}")
        else:
            notes.append(f"{FIELD_LABELS[field].lower()}: {value}")
    return notes


def build_review_message(requirements: TripRequirements, *, intro: str | None = None) -> str:
    """Summarize only the essential details before asking for confirmation."""
    lines = [
        f"{FIELD_LABELS[field]}: {format_field_value(field, getattr(requirements, field))}"
        for field in REQUIRED_FIELDS
        if getattr(requirements, field) is not None
    ]
    heading = intro or "Here's what I have for your trip:"
    body = "\n".join(f"• {line}" for line in lines)
    return (
        f"{heading}\n\n{body}\n\n"
        'Does this look right? Reply "yes" to confirm, or tell me what you\'d like to change.'
    )


def build_optional_invitation_message() -> str:
    return (
        "Your essential trip details are confirmed! I can start researching with these details.\n\n"
        "Before I begin, would you like to add any optional preferences? You can share "
        "interests, travel style, accommodation or special requirements.\n\n"
        'These are optional — share as many as you like, say "Skip preferences", or '
        'say "Start researching" to continue.'
    )


def build_optional_saved_message(
    updates: dict[str, Any] | RequirementUpdate | None = None,
) -> str:
    notes = describe_updates(updates) if updates else []
    prefix = (
        "Got it — I've noted " + ", ".join(notes) + "." if notes else "Got it — I've saved that."
    )
    return (
        f"{prefix} You can share more preferences, or say "
        '"Start researching" when you\'re ready to continue.'
    )


def build_optional_saved_awaiting_message() -> str:
    return (
        "Got it — I've saved those preferences. Your essential details are unchanged, "
        "so just confirm whenever you're ready."
    )


def build_optional_saved_ready_message() -> str:
    return (
        "Got it — I've updated your preferences. Your essential details are still "
        "confirmed and your trip is ready for research."
    )


def build_optional_ack_message() -> str:
    return (
        "Got it. Share any preferences you'd like, or say \"Start researching\" when you're ready."
    )


def build_optional_ack_followup() -> str:
    return "No rush — I'm here whenever you'd like to add a preference or start researching."


def build_optional_prompt() -> str:
    return (
        "Feel free to share any interests, travel style, accommodation preference or "
        'special requirements — or say "Start researching" when you\'re ready.'
    )


def build_awaiting_ack_message() -> str:
    return (
        'Whenever you\'re ready, reply "yes" to confirm these details or tell me '
        "what you'd like to change."
    )


def build_awaiting_ack_followup() -> str:
    return (
        "Take your time — I'll keep your summary handy. Confirm whenever you're ready, "
        "or tell me what you'd like to change."
    )


def build_research_ready_message() -> str:
    return (
        "Perfect — your essential details are confirmed and your preferences are saved. "
        "Your trip is ready for the research step."
    )


def build_skipped_preferences_message() -> str:
    return (
        "No problem — I'll continue with your essential details. "
        "Your trip is ready for the research step."
    )


def build_ready_state_message() -> str:
    return (
        "Your essential details are confirmed and your preferences are saved. "
        "Your trip is ready for the research step."
    )


def build_ready_ack_message() -> str:
    return (
        "Your trip is all set. Your essential details are confirmed and your preferences are saved."
    )


def build_collection_reply(
    missing_field: str,
    updates: dict[str, Any] | RequirementUpdate | None = None,
    *,
    intro: str | None = None,
) -> str:
    question = next_question_for(missing_field)
    notes = describe_updates(updates) if updates else []
    if notes:
        prefix = intro or "Got it — I've noted " + ", ".join(notes) + "."
    else:
        prefix = intro or "Thanks for the detail."
    return f"{prefix} {question.question}"


def build_clarification_message(missing_field: str) -> str:
    question = next_question_for(missing_field)
    return f"I want to make sure I get this right. {question.question}"


def build_change_prompt() -> str:
    return (
        "Of course — what would you like to change? "
        "You can tell me here or edit any detail in the Trip Details panel."
    )


def build_ai_failure_message(missing_field: str | None) -> str:
    if missing_field:
        question = next_question_for(missing_field)
        return (
            "I'm having a little trouble understanding that right now. "
            f"Could you try rephrasing it? {question.question}"
        )
    return (
        "I'm having a little trouble understanding that right now. "
        "Could you try rephrasing your request?"
    )


def assistant_turn_from_model(
    turn: AssistantTurn, previous_assistant_message: str | None
) -> tuple[dict[str, Any], str, str | None]:
    """Validate an AI turn and return normalized updates, reply and asked field."""
    updates = normalize_update(turn.requirements)
    reply = turn.reply.strip()
    if is_repetitive(reply, previous_assistant_message):
        reply = ""
    return updates, reply, turn.question_field


def now_utc() -> datetime:
    return datetime.now().astimezone()
