"""Budget-aware, meal-suitable, diverse, and geographically grounded restaurant selection.

Operates cleanly on both normalized ``RestaurantRecommendation`` schemas and raw
research dictionaries stored in ``PlanningConstraints.restaurants``.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import (
    parse_destination_location,
    sanitize_coordinates,
)
from planmytravel.planning.money import FXRateTable
from planmytravel.planning.zones import normalize_place_identity

if TYPE_CHECKING:
    from planmytravel.schemas.requirements import TripRequirements

PriceTier = Literal["budget", "midrange", "premium", "unknown"]
AffordabilityStatus = Literal["within_budget", "above_budget", "unverified"]

_EXPLICIT_DIETARY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("vegan", "vegan"),
    ("vegetarian", "vegetarian"),
    ("plant-based", "vegan"),
    ("halal", "halal"),
    ("kosher", "kosher"),
    ("gluten-free", "gluten-free"),
    ("gluten free", "gluten-free"),
    ("seafood", "seafood"),
)

_TIME_24_RANGE_RE = re.compile(
    r"(\d{1,2}):(\d{2})\s*[-\u2013\u2014to]+\s*(\d{1,2}):(\d{2})",
    re.IGNORECASE,
)
_TIME_12_RANGE_RE = re.compile(
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*[-\u2013\u2014to]+\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)",
    re.IGNORECASE,
)


def _get(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def extract_explicit_dietary_tags(*texts: str | None) -> list[str]:
    """Extract only dietary labels explicitly evidenced in source texts."""
    blob = " ".join(str(t) for t in texts if t).lower()
    if not blob:
        return []
    tags: list[str] = []
    for needle, label in _EXPLICIT_DIETARY_KEYWORDS:
        if re.search(rf"\b{re.escape(needle)}\b", blob) and label not in tags:
            tags.append(label)
    return tags[:8]


def _required_dietary_terms(requirements: TripRequirements | None) -> list[str]:
    if requirements is None:
        return []
    raw_items = [
        *(requirements.special_requirements or []),
        *(requirements.interests or []),
    ]
    blob = " ".join(str(x).lower() for x in raw_items if x)
    required: list[str] = []
    for term in ("vegan", "vegetarian", "halal", "kosher", "gluten-free", "gluten free"):
        if re.search(rf"\b{re.escape(term)}\b", blob):
            canonical = "gluten-free" if term == "gluten free" else term
            if canonical not in required:
                required.append(canonical)
    return required


def resolve_per_meal_food_budget_values(
    *,
    budget_amount: float | None,
    budget_currency: str | None,
    budget_basis: str | None = None,
    days_count: int = 3,
    travellers: int = 1,
    food_breakdown_amount: float | None = None,
) -> tuple[float | None, str | None]:
    """Derive a conservative per-person per-meal food benchmark in the trip's budget currency."""
    currency = (budget_currency or "").strip().upper() or None
    if currency is None:
        return None, None
    days = max(1, days_count)
    pax = max(1, travellers)
    meals_total = max(1, days * 2)

    if food_breakdown_amount is not None and food_breakdown_amount > 0:
        return round(food_breakdown_amount / (pax * meals_total), 2), currency

    if budget_amount is None or budget_amount <= 0:
        return None, None
    basis_low = str(budget_basis or "").strip().lower()
    total_trip_budget = (
        budget_amount * pax if basis_low == "per_person" else budget_amount
    )
    # Conservative 20% benchmark of total trip budget allocated to food (~2 meals/day)
    per_meal = (total_trip_budget * 0.20) / (pax * meals_total)
    return round(per_meal, 2), currency


def resolve_per_meal_food_budget(
    requirements: TripRequirements | None,
    *,
    food_breakdown_amount: float | None = None,
) -> tuple[float | None, str | None]:
    """Derive a conservative per-person per-meal food benchmark in the trip's budget currency."""
    if requirements is None or requirements.budget is None:
        return None, None
    basis_val = (
        getattr(requirements.budget.basis, "value", requirements.budget.basis)
        if requirements.budget.basis is not None
        else None
    )
    return resolve_per_meal_food_budget_values(
        budget_amount=requirements.budget.amount,
        budget_currency=requirements.budget.currency,
        budget_basis=basis_val,
        days_count=requirements.duration_days or 3,
        travellers=requirements.travellers or 1,
        food_breakdown_amount=food_breakdown_amount,
    )


def _convert_amount(
    amount: float | None,
    source_currency: str | None,
    target_currency: str | None,
    fx_rates: FXRateTable | None,
) -> tuple[float | None, str]:
    if amount is None or not source_currency:
        return None, "missing"
    src = source_currency.strip().upper()
    if not target_currency:
        return float(amount), "no_target"
    tgt = target_currency.strip().upper()
    if src == tgt:
        return float(amount), "identity"
    if fx_rates is None:
        return None, "unavailable"
    conv = fx_rates.convert(Decimal(str(amount)), src, tgt)
    if conv.converted_amount is None or conv.conversion_status in ("unavailable", "failed"):
        return None, "unavailable"
    return float(conv.converted_amount), conv.conversion_status or "converted"


def classify_restaurant_pricing(
    *,
    price_amount: float | None,
    price_currency: str | None,
    target_currency: str | None,
    fx_rates: FXRateTable | None,
    per_meal_food_budget: float | None,
) -> tuple[PriceTier, AffordabilityStatus, float | None]:
    """Evaluate restaurant price tier and budget fit without cross-currency confusion."""
    converted, status = _convert_amount(price_amount, price_currency, target_currency, fx_rates)
    if (
        price_amount is None
        or price_currency is None
        or status == "unavailable"
        or converted is None
    ):
        return "unknown", "unverified", None

    # Compute price tier relative to food budget when present, else USD reference when possible
    tier: PriceTier = "unknown"
    if per_meal_food_budget is not None and per_meal_food_budget > 0:
        affordability: AffordabilityStatus = (
            "within_budget" if converted <= per_meal_food_budget * 1.15 else "above_budget"
        )
        if converted <= per_meal_food_budget * 0.65:
            tier = "budget"
        elif converted <= per_meal_food_budget * 1.30:
            tier = "midrange"
        else:
            tier = "premium"
        return tier, affordability, round(converted, 2)

    # No food budget specified: keep affordability unverified, estimate tier if USD-comparable
    usd_equiv, usd_status = _convert_amount(price_amount, price_currency, "USD", fx_rates)
    if usd_equiv is not None and usd_status != "unavailable":
        if usd_equiv <= 15.0:
            tier = "budget"
        elif usd_equiv <= 45.0:
            tier = "midrange"
        else:
            tier = "premium"
    return tier, "unverified", round(converted, 2)


def _to_24h_minutes(hour: int, minute: int, meridiem: str | None) -> int:
    h = hour % 24
    if meridiem:
        m_low = meridiem.lower()
        if m_low == "pm" and h < 12:
            h += 12
        elif m_low == "am" and h == 12:
            h = 0
    return h * 60 + max(0, min(59, minute))


def parse_opening_hours_windows(opening_hours: str | None) -> list[tuple[int, int]]:
    """Extract linear minute ranges from opening hours; empty means unparseable/unknown."""
    if not opening_hours or not isinstance(opening_hours, str):
        return []
    windows: list[tuple[int, int]] = []
    for m in _TIME_12_RANGE_RE.finditer(opening_hours):
        start_m = _to_24h_minutes(int(m.group(1)), int(m.group(2) or 0), m.group(3))
        end_m = _to_24h_minutes(int(m.group(4)), int(m.group(5) or 0), m.group(6))
        if end_m <= start_m:
            end_m += 24 * 60
        windows.append((start_m, end_m))
    if windows:
        return windows
    for m in _TIME_24_RANGE_RE.finditer(opening_hours):
        start_m = _to_24h_minutes(int(m.group(1)), int(m.group(2)), None)
        end_m = _to_24h_minutes(int(m.group(3)), int(m.group(4)), None)
        if end_m <= start_m:
            end_m += 24 * 60
        windows.append((start_m, end_m))
    return windows


def check_meal_suitability(
    restaurant: Any,
    *,
    meal_type: str,
    target_start_minutes: int | None = None,
    target_end_minutes: int | None = None,
    day_date: date | None = None,
) -> tuple[bool, float, bool]:
    """Return (is_eligible, suitability_bonus, opening_hours_verified)."""
    meal_low = (meal_type or "lunch").strip().lower()
    opening_hours = _get(restaurant, "opening_hours")
    hours_text = str(opening_hours or "").lower()
    desc_text = f"{_get(restaurant, 'name', '')} {_get(restaurant, 'description', '')}".lower()
    raw_types = [str(t).strip().lower() for t in (_get(restaurant, "meal_types") or []) if t]

    hours_verified = False
    if hours_text:
        if "permanently closed" in hours_text or hours_text.strip() == "closed":
            return False, -10.0, True
        if day_date is not None:
            weekday = day_date.strftime("%A").lower()
            short_day = weekday[:3]
            if re.search(rf"\bclosed\s+(?:on\s+)?(?:{weekday}s?|{short_day}s?)\b", hours_text):
                return False, -10.0, True
        if "dinner only" in hours_text and meal_low in {"breakfast", "lunch", "cafe", "snack"}:
            return False, -10.0, True
        if "lunch only" in hours_text and meal_low in {"dinner", "breakfast"}:
            return False, -10.0, True
        if "breakfast only" in hours_text and meal_low in {"lunch", "dinner"}:
            return False, -10.0, True

        windows = parse_opening_hours_windows(opening_hours)
        if windows:
            hours_verified = True
            if target_start_minutes is not None and target_end_minutes is not None:
                # Require at least 20 minutes of open overlap for the planned meal
                overlaps = any(
                    min(w_end, target_end_minutes) - max(w_start, target_start_minutes) >= 20
                    for w_start, w_end in windows
                )
                if not overlaps:
                    return False, -10.0, True

    # Meal-type affinity
    bonus = 0.0
    if raw_types:
        if meal_low in raw_types or (meal_low == "breakfast" and "brunch" in raw_types):
            bonus += 3.0
        elif meal_low in {"cafe", "snack"} and any(
            t in raw_types for t in ("cafe", "bakery", "snack", "breakfast", "dessert")
        ):
            bonus += 2.0
        elif meal_low == "dinner" and raw_types == ["breakfast"]:
            return False, -8.0, hours_verified
        elif meal_low == "breakfast" and raw_types == ["dinner"]:
            return False, -8.0, hours_verified
    elif meal_low == "breakfast" and any(k in desc_text for k in ("bar ", "nightclub", "izakaya")):
        bonus -= 2.5

    return True, bonus, hours_verified


def _geo_relevance_score(
    restaurant: Any,
    *,
    destination: str,
    zone: str | None,
    anchor_lat: float | None,
    anchor_lon: float | None,
) -> tuple[float, float | None]:
    """Compute proximity bonus without comparing country-level or invalid coordinates."""
    parsed_dest = parse_destination_location(destination)
    is_broad = bool(parsed_dest and parsed_dest.location_type in ("country", "region"))

    r_lat, r_lon, _, _ = sanitize_coordinates(
        _get(restaurant, "latitude"),
        _get(restaurant, "longitude"),
        reject_null_island=True,
    )
    a_lat, a_lon, _, _ = sanitize_coordinates(anchor_lat, anchor_lon, reject_null_island=True)

    distance_km: float | None = None
    if (
        not is_broad
        and r_lat is not None
        and r_lon is not None
        and a_lat is not None
        and a_lon is not None
    ):
        distance_km = DistanceCalculator.haversine_distance(a_lat, a_lon, r_lat, r_lon)
        if distance_km is not None:
            if distance_km <= 2.0:
                return 4.0, round(distance_km, 2)
            if distance_km <= 6.0:
                return 2.5, round(distance_km, 2)
            if distance_km <= 15.0:
                return 1.0, round(distance_km, 2)
            return -1.5, round(distance_km, 2)

    if zone:
        zone_low = zone.strip().lower()
        raw_rest_zone = _get(restaurant, "geographic_zone") or _get(restaurant, "area") or ""
        rest_zone = str(raw_rest_zone).lower()
        if zone_low and rest_zone and (zone_low in rest_zone or rest_zone in zone_low):
            return 2.5, None
    return 0.0, None


def _is_near_duplicate(name_a: str, name_b: str) -> bool:
    norm_a = normalize_place_identity(name_a)
    norm_b = normalize_place_identity(name_b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    toks_a = set(norm_a.split())
    toks_b = set(norm_b.split())
    if min(len(toks_a), len(toks_b)) >= 2:
        overlap = len(toks_a & toks_b) / max(len(toks_a), len(toks_b))
        return overlap >= 0.85
    return False


def _confidence_weight(raw_conf: Any) -> float:
    val = str(getattr(raw_conf, "value", raw_conf) or "").lower()
    return {
        "verified": 3.0,
        "estimated": 1.2,
        "outdated_possible": 0.4,
        "unknown": 0.0,
    }.get(val, 0.0)


def score_and_rank_restaurants(
    restaurants: list[Any],
    *,
    destination: str,
    requirements: TripRequirements | None = None,
    fx_rates: FXRateTable | None = None,
    food_budget_amount: float | None = None,
    anchor_lat: float | None = None,
    anchor_lon: float | None = None,
    preferred_zone: str | None = None,
) -> list[Any]:
    """Deduplicate, enrich affordability/dietary metadata, and rank restaurants for diversity."""
    if not restaurants:
        return []

    target_currency = (
        requirements.budget.currency
        if requirements and requirements.budget and requirements.budget.currency
        else None
    )
    per_meal_cap, _ = resolve_per_meal_food_budget(
        requirements, food_breakdown_amount=food_budget_amount
    )
    dietary_needs = _required_dietary_terms(requirements)

    scored: list[tuple[float, str, Any]] = []
    seen_names: list[str] = []

    for item in restaurants:
        name = str(_get(item, "name") or "").strip()
        if not name or any(_is_near_duplicate(name, prev) for prev in seen_names):
            continue
        seen_names.append(name)

        cuisine = str(_get(item, "cuisine") or "Local Cuisine")
        desc = str(_get(item, "description") or "")
        dietary_tags = list(_get(item, "dietary_tags") or []) or extract_explicit_dietary_tags(
            desc, cuisine
        )
        tier, affordability, _ = classify_restaurant_pricing(
            price_amount=_get(item, "price_amount"),
            price_currency=_get(item, "price_currency"),
            target_currency=target_currency,
            fx_rates=fx_rates,
            per_meal_food_budget=per_meal_cap,
        )

        # Conservative base score: verified & affordable first; unknown NEVER assumed affordable
        score = _confidence_weight(_get(item, "confidence_status"))
        if affordability == "within_budget":
            score += 4.5
        elif affordability == "unverified":
            score += 0.5
        else:
            score -= 2.5

        rating = _get(item, "rating")
        if isinstance(rating, (int, float)):
            score += min(2.5, max(0.0, float(rating) - 2.5))

        if dietary_needs:
            if any(need in dietary_tags for need in dietary_needs):
                score += 3.0

        geo_bonus, _ = _geo_relevance_score(
            item,
            destination=destination,
            zone=preferred_zone,
            anchor_lat=anchor_lat,
            anchor_lon=anchor_lon,
        )
        score += geo_bonus

        updated = item
        if hasattr(item, "model_copy"):
            updated = item.model_copy(
                update={
                    "price_tier": tier,
                    "affordability_status": affordability,
                    "dietary_tags": dietary_tags,
                }
            )
        elif isinstance(item, dict):
            updated = {
                **item,
                "price_tier": tier,
                "affordability_status": affordability,
                "dietary_tags": dietary_tags,
            }
        scored.append((score, cuisine.strip().lower(), updated))

    # Greedy re-ranking pass to promote cuisine diversity near the top when alternatives exist
    scored.sort(key=lambda row: row[0], reverse=True)
    remaining = list(scored)
    ranked: list[Any] = []
    cuisine_counts: dict[str, int] = {}
    while remaining:
        best_idx = 0
        best_adjusted = float("-inf")
        for idx, (base_score, cuisine_key, _) in enumerate(remaining):
            penalty = cuisine_counts.get(cuisine_key, 0) * 2.25
            adjusted = base_score - penalty
            if adjusted > best_adjusted:
                best_adjusted = adjusted
                best_idx = idx
        _, chosen_cuisine, chosen_item = remaining.pop(best_idx)
        cuisine_counts[chosen_cuisine] = cuisine_counts.get(chosen_cuisine, 0) + 1
        ranked.append(chosen_item)

    return ranked


def pick_best_restaurant_for_slot(
    restaurants: list[dict[str, Any]],
    *,
    meal_type: str,
    target_start_minutes: int,
    target_end_minutes: int,
    destination: str,
    zone: str | None = None,
    anchor_lat: float | None = None,
    anchor_lon: float | None = None,
    day_date: date | None = None,
    target_currency: str | None = None,
    per_meal_food_budget: float | None = None,
    dietary_needs: list[str] | None = None,
    used_identities: set[str] | None = None,
    recent_cuisines: list[str] | None = None,
    fx_rates: FXRateTable | None = None,
) -> tuple[dict[str, Any] | None, float | None, bool]:
    """Select the strongest unique, open, budget- and location-suitable restaurant.

    Returns ``(restaurant_dict | None, straight_line_distance_km | None, hours_verified)``.
    Never repeats an already-used restaurant across the itinerary.
    """
    if not restaurants:
        return None, None, False

    used = used_identities if used_identities is not None else set()
    recent = [c.strip().lower() for c in (recent_cuisines or []) if c]
    needs = dietary_needs or []

    best_score = float("-inf")
    best_item: dict[str, Any] | None = None
    best_dist_km: float | None = None
    best_hours_verified = False

    for item in restaurants:
        name = str(item.get("name") or "").strip()
        ident = normalize_place_identity(name)
        if not ident or ident in used:
            continue
        if any(_is_near_duplicate(name, prev) for prev in used):
            continue

        eligible, meal_bonus, hours_verified = check_meal_suitability(
            item,
            meal_type=meal_type,
            target_start_minutes=target_start_minutes,
            target_end_minutes=target_end_minutes,
            day_date=day_date,
        )
        if not eligible:
            continue

        _, affordability, _ = classify_restaurant_pricing(
            price_amount=item.get("price_amount"),
            price_currency=item.get("price_currency"),
            target_currency=target_currency,
            fx_rates=fx_rates,
            per_meal_food_budget=per_meal_food_budget,
        )
        geo_bonus, dist_km = _geo_relevance_score(
            item,
            destination=destination,
            zone=zone,
            anchor_lat=anchor_lat,
            anchor_lon=anchor_lon,
        )
        cuisine_low = str(item.get("cuisine") or "Local Cuisine").strip().lower()
        cuisine_penalty = 0.0
        if recent and recent[-1] == cuisine_low:
            cuisine_penalty = 2.5
        elif recent.count(cuisine_low) >= 2:
            cuisine_penalty = 1.5

        score = _confidence_weight(item.get("confidence_status")) + meal_bonus + geo_bonus
        if affordability == "within_budget":
            score += 4.0
        elif affordability == "above_budget":
            score -= 2.5

        tags = list(item.get("dietary_tags") or []) or extract_explicit_dietary_tags(
            item.get("description"), item.get("cuisine")
        )
        if needs and any(need in tags for need in needs):
            score += 3.0

        rating = item.get("rating")
        if isinstance(rating, (int, float)):
            score += min(2.0, max(0.0, float(rating) - 3.0))

        score -= cuisine_penalty
        if score > best_score:
            best_score = score
            best_item = item
            best_dist_km = dist_km
            best_hours_verified = hours_verified

    if best_item is not None:
        used.add(normalize_place_identity(str(best_item.get("name") or "")))
        cuisine_val = str(best_item.get("cuisine") or "").strip().lower()
        if recent_cuisines is not None and cuisine_val:
            recent_cuisines.append(cuisine_val)

    return best_item, best_dist_km, best_hours_verified


__all__ = [
    "AffordabilityStatus",
    "PriceTier",
    "check_meal_suitability",
    "classify_restaurant_pricing",
    "extract_explicit_dietary_tags",
    "parse_opening_hours_windows",
    "pick_best_restaurant_for_slot",
    "resolve_per_meal_food_budget",
    "resolve_per_meal_food_budget_values",
    "score_and_rank_restaurants",
]
