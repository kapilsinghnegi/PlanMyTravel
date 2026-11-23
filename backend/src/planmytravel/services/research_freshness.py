"""Per-category research requirements snapshotting and staleness detection."""

from __future__ import annotations

from typing import Any

from planmytravel.schemas.requirements import TripRequirements

CATEGORY_REQUIREMENT_FIELDS: dict[str, tuple[str, ...]] = {
    "insights": ("destination", "interests", "travel_style"),
    "attractions": ("destination", "interests", "travel_style", "special_requirements"),
    "accommodation": (
        "destination",
        "travel_dates",
        "duration_days",
        "duration_nights",
        "travellers",
        "rooms",
        "budget",
        "accommodation_preference",
        "special_requirements",
    ),
    "transportation": (
        "destination",
        "departure_location",
        "travel_dates",
        "duration_days",
        "duration_nights",
        "travellers",
    ),
    "flights": (
        "destination",
        "departure_location",
        "travel_dates",
        "duration_days",
        "duration_nights",
        "travellers",
    ),
    "trains": (
        "destination",
        "departure_location",
        "travel_dates",
        "duration_days",
        "duration_nights",
        "travellers",
    ),
    "transfers": ("destination", "departure_location", "travellers"),
    "practical_info": ("destination", "travel_dates", "special_requirements"),
    "pricing": (
        "destination",
        "departure_location",
        "travel_dates",
        "duration_days",
        "duration_nights",
        "travellers",
        "rooms",
        "budget",
        "accommodation_preference",
    ),
    "images": ("destination",),
}

_FIELD_REASON_LABELS: dict[str, str] = {
    "destination": "Destination changed",
    "departure_location": "Departure location changed",
    "travel_dates": "Travel dates changed",
    "duration_days": "Trip duration changed",
    "duration_nights": "Trip duration changed",
    "travellers": "Traveller count changed",
    "rooms": "Room count changed",
    "budget": "Trip budget changed",
    "accommodation_preference": "Accommodation preference changed",
    "interests": "Interests changed",
    "travel_style": "Travel style changed",
    "special_requirements": "Special requirements changed",
}


def _canonical_field_value(raw: Any) -> Any:
    """Normalize requirement field representations for reliable equality checks."""
    if isinstance(raw, list):
        return [str(item).strip().lower() for item in raw if str(item).strip()]
    if isinstance(raw, dict):
        return {k: _canonical_field_value(v) for k, v in sorted(raw.items()) if v is not None}
    if isinstance(raw, str):
        return raw.strip().lower() or None
    return raw


def extract_category_snapshot(req: TripRequirements, category: str) -> dict[str, Any]:
    """Extract only the canonical requirement fields that govern ``category``."""
    dumped = req.model_dump(mode="json")
    fields = CATEGORY_REQUIREMENT_FIELDS.get(category, tuple(dumped.keys()))
    return {field: _canonical_field_value(dumped.get(field)) for field in fields}


def build_all_category_snapshots(req: TripRequirements) -> dict[str, dict[str, Any]]:
    """Build per-category requirement snapshots across all known research categories."""
    return {
        category: extract_category_snapshot(req, category)
        for category in CATEGORY_REQUIREMENT_FIELDS
    }


def compute_outdated_categories(
    current: TripRequirements,
    *,
    result_snapshot: dict[str, Any] | None,
    category_snapshots: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Return ``{category: reason}`` only for categories affected by requirement edits.

    Returns an empty mapping if neither ``result_snapshot`` nor ``category_snapshots``
    exists (for backward compatibility with pre-5.4.2 persisted research results).
    """
    if not result_snapshot and not category_snapshots:
        return {}

    baseline_req: TripRequirements | None = None
    if result_snapshot:
        try:
            baseline_req = TripRequirements.model_validate(result_snapshot)
        except Exception:
            baseline_req = None

    current_dumped = current.model_dump(mode="json")
    outdated: dict[str, str] = {}

    for category, fields in CATEGORY_REQUIREMENT_FIELDS.items():
        saved_slice: dict[str, Any] | None = None
        if category_snapshots and isinstance(category_snapshots.get(category), dict):
            saved_slice = category_snapshots[category]
        elif baseline_req is not None:
            saved_slice = extract_category_snapshot(baseline_req, category)

        if saved_slice is None:
            continue

        reasons: list[str] = []
        for field in fields:
            cur_val = _canonical_field_value(current_dumped.get(field))
            old_val = _canonical_field_value(saved_slice.get(field))
            if cur_val != old_val:
                label = _FIELD_REASON_LABELS.get(field, "Trip details changed")
                if label not in reasons:
                    reasons.append(label)
        if reasons:
            outdated[category] = "; ".join(reasons[:2])

    return outdated
