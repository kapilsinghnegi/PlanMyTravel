"""Unified itinerary editing, diffing, manual-edit protection, and validation engine.

Both manual UI edits and conversational AI change proposals route through
``apply_operations_to_snapshot`` and ``compare_snapshots`` so schedule constraints,
travel-time impact, geographic feasibility, field-level manual protections, and
budget reconciliation share one authoritative domain implementation.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from planmytravel.core.exceptions import (
    ItineraryActivityNotFoundError,
    ItineraryDayNotFoundError,
    ScheduleValidationError,
)
from planmytravel.models.itinerary import (
    ActivityType,
    EditOperationType,
    Itinerary,
)
from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.budget import SoftBudgetOptimizer
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import (
    DestinationScopeMode,
    parse_destination_location,
    sanitize_coordinates,
)
from planmytravel.planning.geo.travel_time import TransportMode, TravelTimeEstimator
from planmytravel.planning.interfaces import (
    ItineraryPlan,
    PlannedDay,
    PlanningConstraints,
    ScheduledActivity,
)
from planmytravel.planning.money import FXRateTable
from planmytravel.planning.scheduler import (
    _time_str_to_minutes,
    compute_day_feasibility_score,
)
from planmytravel.planning.validator import DefaultConstraintValidator
from planmytravel.schemas.itinerary import (
    BudgetImpactSchema,
    EditOperationSchema,
    FieldConflictDetailSchema,
    ManualEditConflictSchema,
    PreviewDayDiffSchema,
    PreviewDiffItemSchema,
    PreviewDiffSchema,
    TravelTimeImpactSchema,
    ValidationSummarySchema,
)

_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

_TRACKED_ACTIVITY_FIELDS = (
    "title",
    "description",
    "activity_type",
    "start_time",
    "end_time",
    "duration_minutes",
    "location_name",
    "location_address",
    "latitude",
    "longitude",
    "cost_amount",
    "currency",
    "is_must_visit",
    "day_number",
    "order_index",
)


@dataclass
class WorkingActivity:
    id: uuid.UUID
    order_index: int
    title: str
    description: str | None
    activity_type: ActivityType
    start_time: str | None
    end_time: str | None
    duration_minutes: int | None
    location_name: str | None
    location_address: str | None
    latitude: float | None
    longitude: float | None
    cost_amount: float | None
    currency: str | None
    source_evidence_ids: list[str] = field(default_factory=list)
    is_custom: bool = False
    is_manually_edited: bool = False
    manually_edited_fields: list[str] = field(default_factory=list)
    is_must_visit: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class WorkingDay:
    id: uuid.UUID
    day_number: int
    date: dt.date | None
    title: str
    description: str | None
    notes: str | None
    activities: list[WorkingActivity] = field(default_factory=list)


@dataclass
class WorkingItinerary:
    id: uuid.UUID
    trip_id: uuid.UUID
    version_number: int
    title: str
    description: str | None
    total_cost: float | None
    currency: str
    generation_metadata: dict[str, Any] = field(default_factory=dict)
    days: list[WorkingDay] = field(default_factory=list)


@dataclass
class EditOutcome:
    before: WorkingItinerary
    after: WorkingItinerary
    affected_days: list[int]
    preview_diff: PreviewDiffSchema
    budget_impact: BudgetImpactSchema
    travel_time_impact: TravelTimeImpactSchema
    validation_summary: ValidationSummarySchema
    manual_conflicts: list[ManualEditConflictSchema]
    summary_text: str


def _parse_hhmm(raw: str | None, *, field_label: str) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    match = _HHMM_RE.match(cleaned)
    if not match:
        raise ScheduleValidationError(
            f"{field_label} must be in HH:MM 24-hour format (got '{cleaned}')"
        )
    return f"{int(match.group(1)):02d}:{int(match.group(2)):02d}"


def _format_timing(act: WorkingActivity) -> str | None:
    if act.start_time and act.end_time:
        return f"{act.start_time} - {act.end_time}"
    if act.start_time:
        return act.start_time
    if act.end_time:
        return f"until {act.end_time}"
    if act.duration_minutes:
        return f"{act.duration_minutes} min"
    return None


def snapshot_from_itinerary(itinerary: Itinerary) -> WorkingItinerary:
    """Create an isolated deep-copied working snapshot from an Itinerary ORM tree."""
    return WorkingItinerary(
        id=itinerary.id,
        trip_id=itinerary.trip_id,
        version_number=itinerary.version_number,
        title=itinerary.title,
        description=itinerary.description,
        total_cost=itinerary.total_cost,
        currency=itinerary.currency,
        generation_metadata=copy.deepcopy(itinerary.generation_metadata or {}),
        days=[
            WorkingDay(
                id=d.id,
                day_number=d.day_number,
                date=d.date,
                title=d.title,
                description=d.description,
                notes=d.notes,
                activities=[
                    WorkingActivity(
                        id=a.id,
                        order_index=a.order_index,
                        title=a.title,
                        description=a.description,
                        activity_type=a.activity_type,
                        start_time=a.start_time,
                        end_time=a.end_time,
                        duration_minutes=a.duration_minutes,
                        location_name=a.location_name,
                        location_address=a.location_address,
                        latitude=a.latitude,
                        longitude=a.longitude,
                        cost_amount=a.cost_amount,
                        currency=a.currency,
                        source_evidence_ids=list(a.source_evidence_ids or []),
                        is_custom=bool(a.is_custom),
                        is_manually_edited=bool(a.is_manually_edited),
                        manually_edited_fields=list(a.manually_edited_fields or []),
                        is_must_visit=bool(a.is_must_visit),
                        metadata=copy.deepcopy(a.metadata_ or {}),
                    )
                    for a in sorted(d.activities, key=lambda item: item.order_index)
                ],
            )
            for d in sorted(itinerary.days, key=lambda day: day.day_number)
        ],
    )


def _working_to_plan(
    snap: WorkingItinerary,
    *,
    day_feasibility: dict[int, int] | None = None,
) -> ItineraryPlan:
    day_details = snap.generation_metadata.get("day_details") or {}
    planned_days: list[PlannedDay] = []
    for day in snap.days:
        dmeta = day_details.get(str(day.day_number)) or {}
        acts = [
            ScheduledActivity(
                order_index=idx,
                title=a.title,
                description=a.description,
                activity_type=a.activity_type.value,
                start_time=a.start_time,
                end_time=a.end_time,
                duration_minutes=a.duration_minutes,
                location_name=a.location_name,
                location_address=a.location_address,
                latitude=a.latitude,
                longitude=a.longitude,
                cost_amount=a.cost_amount,
                currency=a.currency,
                source_evidence_ids=list(a.source_evidence_ids),
                evidence_refs=list(a.metadata.get("evidence_refs") or []),
                travel_from_prev_duration_minutes=a.metadata.get(
                    "travel_from_prev_duration_minutes"
                ),
                travel_from_prev_distance_km=a.metadata.get("travel_from_prev_distance_km"),
                metadata=dict(a.metadata),
            )
            for idx, a in enumerate(day.activities)
        ]
        f_score = (day_feasibility or {}).get(day.day_number)
        planned_days.append(
            PlannedDay(
                day_number=day.day_number,
                date=day.date,
                title=day.title,
                description=day.description,
                notes=day.notes,
                activities=acts,
                geographic_zone=dmeta.get("geographic_zone"),
                theme=dmeta.get("theme"),
                feasibility_score=f_score,
                image_url=dmeta.get("image_url"),
                image_search_url=dmeta.get("image_search_url"),
            )
        )
    return ItineraryPlan(
        title=snap.title,
        description=snap.description,
        days=planned_days,
        total_cost=snap.total_cost,
        currency=snap.currency,
        metadata=dict(snap.generation_metadata),
    )


def _recompute_day_travel(day: WorkingDay, *, default_zone: str | None) -> int:
    estimator = TravelTimeEstimator()
    total_transit = 0
    prev_act: WorkingActivity | None = None

    for idx, act in enumerate(day.activities):
        act.order_index = idx
        # Normalize invalid coordinates cleanly instead of failing or computing junk
        a_lat, a_lon, _, _ = sanitize_coordinates(act.latitude, act.longitude)
        if a_lat is None or a_lon is None:
            act.latitude = None
            act.longitude = None
        if idx == 0 or prev_act is None:
            act.metadata.pop("travel_from_prev_duration_minutes", None)
            act.metadata.pop("travel_from_prev_distance_km", None)
            act.metadata.pop("travel_from_prev_straight_line_km", None)
            act.metadata.pop("travel_distance_basis", None)
            prev_act = act
            continue

        p_lat, p_lon, _, _ = sanitize_coordinates(prev_act.latitude, prev_act.longitude)
        dur_mins: int | None = act.metadata.get("travel_from_prev_duration_minutes")
        dist_km: float | None = None
        straight_km: float | None = None
        dist_basis: str | None = None
        mode: str | None = act.metadata.get("travel_mode")
        disclaimer: str | None = act.metadata.get("travel_disclaimer")

        if p_lat is not None and p_lon is not None and a_lat is not None and a_lon is not None:
            calc_dist = DistanceCalculator.haversine_distance(p_lat, p_lon, a_lat, a_lon)
            if calc_dist is not None:
                raw_mode = str(mode or "").lower().strip()
                if raw_mode in {m.value for m in TransportMode}:
                    selected_mode = TransportMode(raw_mode)
                elif calc_dist <= 1.2:
                    selected_mode = TransportMode.WALKING
                elif calc_dist >= 25.0:
                    selected_mode = TransportMode.INTERCITY
                else:
                    selected_mode = TransportMode.PUBLIC_TRANSPORT
                est = estimator.estimate(p_lat, p_lon, a_lat, a_lon, mode=selected_mode)
                if est is not None:
                    dur_mins = est.duration_minutes
                    straight_km = round(calc_dist, 2)
                    dist_km = (
                        round(est.estimated_route_distance_km, 2)
                        if est.estimated_route_distance_km is not None
                        else straight_km
                    )
                    dist_basis = "estimated_route_from_straight_line"
                    mode = est.mode.value
                    disclaimer = est.disclaimer
        else:
            # Clear stale coordinate-derived distance whenever coordinates are absent/invalid
            if act.metadata.get("travel_distance_basis") in {
                "estimated_route_from_straight_line",
                "straight_line",
            }:
                dur_mins = None
                act.metadata.pop("travel_from_prev_duration_minutes", None)
            act.metadata.pop("travel_from_prev_distance_km", None)
            act.metadata.pop("travel_from_prev_straight_line_km", None)
            act.metadata.pop("travel_distance_basis", None)
            z1 = str(
                prev_act.metadata.get("geographic_zone")
                or prev_act.location_name
                or default_zone
                or ""
            ).strip()
            z2 = str(
                act.metadata.get("geographic_zone") or act.location_name or default_zone or ""
            ).strip()
            loc1 = parse_destination_location(z1) if z1 else None
            loc2 = parse_destination_location(z2) if z2 else None
            is_broad_pair = bool(
                (loc1 and loc1.location_type == "country")
                or (loc2 and loc2.location_type == "country")
            )
            if is_broad_pair and not bool(act.metadata.get("is_excursion")):
                # Never fabricate transfer minutes from country-level centroids or labels
                dur_mins = None
                dist_basis = "unavailable"
                disclaimer = (
                    "Exact travel estimate unavailable for country-level stops without "
                    "city/venue coordinates."
                )
                act.metadata.pop("travel_from_prev_duration_minutes", None)
            elif dur_mins is None and (z1 or z2):
                est = estimator.estimate_zone_transfer(
                    origin_zone=z1 or None,
                    dest_zone=z2 or None,
                    is_excursion=bool(act.metadata.get("is_excursion")),
                )
                dur_mins = est.duration_minutes
                dist_basis = "zone_estimate"
                mode = est.mode.value
                disclaimer = est.disclaimer

        if isinstance(dur_mins, int) and dur_mins >= 0:
            act.metadata["travel_from_prev_duration_minutes"] = dur_mins
            total_transit += dur_mins
        if dist_km is not None:
            act.metadata["travel_from_prev_distance_km"] = dist_km
        if straight_km is not None:
            act.metadata["travel_from_prev_straight_line_km"] = straight_km
        if dist_basis:
            act.metadata["travel_distance_basis"] = dist_basis
        if disclaimer:
            act.metadata["travel_disclaimer"] = disclaimer
        if mode:
            act.metadata["travel_mode"] = mode

        prev_act = act
    return total_transit


def _total_transit_minutes(snap: WorkingItinerary) -> int:
    total = 0
    for day in snap.days:
        for act in day.activities:
            val = act.metadata.get("travel_from_prev_duration_minutes")
            if isinstance(val, (int, float)) and val > 0:
                total += int(val)
    return total


def _recalculate_budget_and_validation(
    snap: WorkingItinerary,
    *,
    constraints: PlanningConstraints,
    research_data: dict[str, Any] | None,
    fx_rates: FXRateTable | None = None,
) -> tuple[float, dict[str, Any], ValidationSummarySchema]:
    day_details = dict(snap.generation_metadata.get("day_details") or {})
    day_scores: dict[int, int] = {}
    for day in snap.days:
        default_zone = (day_details.get(str(day.day_number)) or {}).get("geographic_zone")
        _recompute_day_travel(day, default_zone=default_zone)
        acts_for_score = [
            ScheduledActivity(
                order_index=a.order_index,
                title=a.title,
                activity_type=a.activity_type.value,
                start_time=a.start_time,
                end_time=a.end_time,
                duration_minutes=a.duration_minutes,
                travel_from_prev_duration_minutes=a.metadata.get(
                    "travel_from_prev_duration_minutes"
                ),
                metadata=a.metadata,
            )
            for a in day.activities
        ]
        is_exc = any(bool(a.metadata.get("is_excursion")) for a in day.activities)
        score = compute_day_feasibility_score(activities=acts_for_score, is_excursion_day=is_exc)
        day_scores[day.day_number] = score
        detail = dict(day_details.get(str(day.day_number)) or {})
        detail["feasibility_score"] = score
        day_details[str(day.day_number)] = detail

    overall_feas = round(sum(day_scores.values()) / len(day_scores)) if day_scores else 0
    plan = _working_to_plan(snap, day_feasibility=day_scores)

    optimizer = SoftBudgetOptimizer()
    total_cost, analysis = optimizer.analyze_and_optimize(
        plan, constraints, research_data=research_data, fx_rates=fx_rates
    )
    snap.total_cost = total_cost
    plan_with_cost = ItineraryPlan(
        title=plan.title,
        description=plan.description,
        days=plan.days,
        total_cost=total_cost,
        currency=snap.currency,
        metadata=plan.metadata,
    )
    validation = DefaultConstraintValidator().validate(plan_with_cost, constraints)

    budget_meta = analysis.to_metadata()
    snap.generation_metadata["day_details"] = day_details
    snap.generation_metadata["budget_analysis"] = budget_meta
    snap.generation_metadata["feasibility_score"] = overall_feas
    snap.generation_metadata["validation"] = {
        "is_valid": validation.is_valid,
        "warnings": validation.warnings,
        "errors": validation.errors,
    }

    val_summary = ValidationSummarySchema(
        is_valid=validation.is_valid,
        warnings=list(validation.warnings),
        errors=list(validation.errors),
        feasibility_score_after=overall_feas,
    )
    return total_cost, budget_meta, val_summary


def compare_snapshots(
    before: WorkingItinerary,
    after: WorkingItinerary,
) -> tuple[PreviewDiffSchema, BudgetImpactSchema, TravelTimeImpactSchema, list[int]]:
    """Compute human-meaningful activity, day, timing, cost, and transit differences."""
    before_list: list[tuple[int, WorkingActivity]] = [
        (d.day_number, a) for d in before.days for a in d.activities
    ]
    after_list: list[tuple[int, WorkingActivity]] = [
        (d.day_number, a) for d in after.days for a in d.activities
    ]
    before_days: dict[int, WorkingDay] = {d.day_number: d for d in before.days}
    after_days: dict[int, WorkingDay] = {d.day_number: d for d in after.days}

    matched_pairs: list[tuple[tuple[int, WorkingActivity], tuple[int, WorkingActivity]]] = []
    used_b: set[int] = set()
    used_a: set[int] = set()

    # Pass 1: exact UUID match (same working snapshot or pre-clone operations)
    a_by_id = {a.id: idx for idx, (_, a) in enumerate(after_list)}
    for b_idx, (b_day, b_act) in enumerate(before_list):
        if b_act.id in a_by_id:
            a_idx = a_by_id[b_act.id]
            used_b.add(b_idx)
            used_a.add(a_idx)
            matched_pairs.append(((b_day, b_act), after_list[a_idx]))

    # Pass 2: normalized (title, day_number) match across major version clones
    for b_idx, (b_day, b_act) in enumerate(before_list):
        if b_idx in used_b:
            continue
        b_key = (b_act.title.strip().lower(), b_day)
        for a_idx, (a_day, a_act) in enumerate(after_list):
            if a_idx in used_a:
                continue
            if (a_act.title.strip().lower(), a_day) == b_key:
                used_b.add(b_idx)
                used_a.add(a_idx)
                matched_pairs.append(((b_day, b_act), (a_day, a_act)))
                break

    # Pass 3: normalized title match across days (detects cross-day moves between versions)
    for b_idx, (b_day, b_act) in enumerate(before_list):
        if b_idx in used_b:
            continue
        b_title = b_act.title.strip().lower()
        for a_idx, (a_day, a_act) in enumerate(after_list):
            if a_idx in used_a:
                continue
            if a_act.title.strip().lower() == b_title:
                used_b.add(b_idx)
                used_a.add(a_idx)
                matched_pairs.append(((b_day, b_act), (a_day, a_act)))
                break

    items: list[PreviewDiffItemSchema] = []
    affected: set[int] = set()

    # Additions
    for a_idx, (day_num, act) in enumerate(after_list):
        if a_idx not in used_a:
            affected.add(day_num)
            items.append(
                PreviewDiffItemSchema(
                    change_type="added",
                    day_number=day_num,
                    activity_id=act.id,
                    title=act.title,
                    after_timing=_format_timing(act),
                    after_location=act.location_name,
                    after_cost=act.cost_amount,
                    currency=act.currency or after.currency,
                )
            )

    # Removals
    for b_idx, (day_num, act) in enumerate(before_list):
        if b_idx not in used_b:
            affected.add(day_num)
            items.append(
                PreviewDiffItemSchema(
                    change_type="removed",
                    day_number=day_num,
                    activity_id=act.id,
                    title=act.title,
                    before_timing=_format_timing(act),
                    before_location=act.location_name,
                    before_cost=act.cost_amount,
                    currency=act.currency or before.currency,
                )
            )

    # Modifications, moves, and reorders
    for (b_day, b_act), (a_day, a_act) in matched_pairs:
        changed_fields: list[str] = []
        for fld in _TRACKED_ACTIVITY_FIELDS:
            if fld in {"day_number", "order_index"}:
                continue
            if getattr(b_act, fld) != getattr(a_act, fld):
                changed_fields.append(fld)

        moved_day = b_day != a_day
        reordered_only = (
            not moved_day and not changed_fields and b_act.order_index != a_act.order_index
        )
        if moved_day:
            affected.update({b_day, a_day})
            items.append(
                PreviewDiffItemSchema(
                    change_type="moved",
                    day_number=b_day,
                    target_day_number=a_day,
                    activity_id=a_act.id,
                    title=a_act.title,
                    before_timing=_format_timing(b_act),
                    after_timing=_format_timing(a_act),
                    before_location=b_act.location_name,
                    after_location=a_act.location_name,
                    before_cost=b_act.cost_amount,
                    after_cost=a_act.cost_amount,
                    currency=a_act.currency or after.currency,
                    changed_fields=["day_number", *changed_fields],
                )
            )
        elif changed_fields:
            affected.add(a_day)
            items.append(
                PreviewDiffItemSchema(
                    change_type="modified",
                    day_number=a_day,
                    activity_id=a_act.id,
                    title=a_act.title,
                    before_timing=_format_timing(b_act),
                    after_timing=_format_timing(a_act),
                    before_location=b_act.location_name,
                    after_location=a_act.location_name,
                    before_cost=b_act.cost_amount,
                    after_cost=a_act.cost_amount,
                    currency=a_act.currency or after.currency,
                    changed_fields=changed_fields,
                )
            )
        elif reordered_only:
            affected.add(a_day)
            items.append(
                PreviewDiffItemSchema(
                    change_type="reordered",
                    day_number=a_day,
                    activity_id=a_act.id,
                    title=a_act.title,
                    before_timing=_format_timing(b_act),
                    after_timing=_format_timing(a_act),
                    changed_fields=["order_index"],
                )
            )

    day_changes: list[PreviewDayDiffSchema] = []
    for day_num in sorted(set(before_days) | set(after_days)):
        bd = before_days.get(day_num)
        ad = after_days.get(day_num)
        if (
            bd
            and ad
            and (
                bd.title != ad.title
                or bd.date != ad.date
                or bd.description != ad.description
                or bd.notes != ad.notes
            )
        ):
            affected.add(day_num)
            day_changes.append(
                PreviewDayDiffSchema(
                    day_number=day_num,
                    before_title=bd.title,
                    after_title=ad.title,
                    before_date=bd.date,
                    after_date=ad.date,
                    before_description=bd.description,
                    after_description=ad.description,
                )
            )

    meta_changes: list[str] = []
    if before.title != after.title:
        meta_changes.append(f"Title updated to '{after.title}'")
    if before.description != after.description:
        meta_changes.append("Itinerary summary description updated")

    b_budget = (before.generation_metadata or {}).get("budget_analysis") or {}
    a_budget = (after.generation_metadata or {}).get("budget_analysis") or {}
    b_total = before.total_cost
    a_total = after.total_cost
    delta_cost = (
        round(a_total - b_total, 2) if (a_total is not None and b_total is not None) else None
    )

    budget_impact = BudgetImpactSchema(
        before_total=b_total,
        after_total=a_total,
        delta=delta_cost,
        currency=after.currency,
        budget_limit=a_budget.get("budget_limit") or b_budget.get("budget_limit"),
        within_budget_before=b_budget.get("is_within_budget"),
        within_budget_after=a_budget.get("is_within_budget"),
        completeness_status=str(a_budget.get("completeness_status") or "partial"),
        explanation=a_budget.get("explanation"),
    )

    b_transit = _total_transit_minutes(before)
    a_transit = _total_transit_minutes(after)
    travel_impact = TravelTimeImpactSchema(
        before_total_minutes=b_transit,
        after_total_minutes=a_transit,
        delta_minutes=a_transit - b_transit,
        affected_days=sorted(affected),
    )

    diff = PreviewDiffSchema(
        items=items,
        day_changes=day_changes,
        metadata_changes=meta_changes,
        content_changed=has_meaningful_content_change(before, after),
        has_metadata_only_changes=(
            not has_meaningful_content_change(before, after)
            and bool(items or day_changes or meta_changes or delta_cost or (a_transit - b_transit))
        ),
    )
    return diff, budget_impact, travel_impact, sorted(affected)


def normalize_snapshot_content(snap: WorkingItinerary) -> dict[str, Any]:
    """Produce a canonical snapshot representation stripping volatile IDs/timestamps."""
    return {
        "title": (snap.title or "").strip(),
        "description": (snap.description or "").strip() or None,
        "currency": (snap.currency or "USD").strip().upper(),
        "days": [
            {
                "day_number": d.day_number,
                "date": d.date.isoformat() if d.date else None,
                "title": (d.title or "").strip(),
                "description": (d.description or "").strip() or None,
                "notes": (d.notes or "").strip() or None,
                "activities": [
                    {
                        "order_index": idx,
                        "title": (a.title or "").strip(),
                        "description": (a.description or "").strip() or None,
                        "activity_type": (
                            a.activity_type.value
                            if hasattr(a.activity_type, "value")
                            else str(a.activity_type)
                        ),
                        "start_time": a.start_time or None,
                        "end_time": a.end_time or None,
                        "duration_minutes": a.duration_minutes,
                        "location_name": (a.location_name or "").strip() or None,
                        "location_address": (a.location_address or "").strip() or None,
                        "latitude": round(a.latitude, 6) if a.latitude is not None else None,
                        "longitude": round(a.longitude, 6) if a.longitude is not None else None,
                        "cost_amount": (
                            round(float(a.cost_amount), 2) if a.cost_amount is not None else None
                        ),
                        "currency": (a.currency or snap.currency or "USD").strip().upper(),
                        "is_custom": bool(a.is_custom),
                        "is_must_visit": bool(a.is_must_visit),
                    }
                    for idx, a in enumerate(d.activities)
                ],
            }
            for d in sorted(snap.days, key=lambda day: day.day_number)
        ],
    }


def has_meaningful_content_change(before: WorkingItinerary, after: WorkingItinerary) -> bool:
    """Return True only when normalized itinerary content differs meaningfully."""
    return normalize_snapshot_content(before) != normalize_snapshot_content(after)


def compute_change_stats(diff: PreviewDiffSchema) -> dict[str, int]:
    """Compute activity-level change counters from a PreviewDiffSchema."""
    return {
        "added": sum(1 for item in diff.items if item.change_type == "added"),
        "removed": sum(1 for item in diff.items if item.change_type == "removed"),
        "modified": sum(1 for item in diff.items if item.change_type == "modified"),
        "moved": sum(1 for item in diff.items if item.change_type == "moved"),
        "reordered": sum(1 for item in diff.items if item.change_type == "reordered"),
    }


def apply_operations_to_snapshot(
    snapshot: WorkingItinerary,
    operations: list[EditOperationSchema],
    *,
    respect_manual_edits: bool,
    constraints: PlanningConstraints,
    research_data: dict[str, Any] | None = None,
    strict_schedule: bool = False,
    conflict_resolutions: dict[str, str] | None = None,
    fx_rates: FXRateTable | None = None,
) -> EditOutcome:
    """Validate and apply canonical edit operations onto a cloned snapshot."""
    resolutions = dict(conflict_resolutions or {})
    before = copy.deepcopy(snapshot)
    working = copy.deepcopy(snapshot)

    day_map: dict[int, WorkingDay] = {d.day_number: d for d in working.days}
    act_index: dict[uuid.UUID, tuple[WorkingDay, WorkingActivity]] = {
        a.id: (d, a) for d in working.days for a in d.activities
    }
    conflicts: list[ManualEditConflictSchema] = []

    def _refresh_index() -> None:
        act_index.clear()
        for d in working.days:
            for idx, a in enumerate(d.activities):
                a.order_index = idx
                act_index[a.id] = (d, a)

    for op in operations:
        op_type = op.operation_type

        if op_type == EditOperationType.ADD_ACTIVITY:
            if op.day_number is None or op.day_number not in day_map:
                raise ItineraryDayNotFoundError(
                    f"Day {op.day_number} not found in itinerary version {working.version_number}"
                )
            if not op.title or not op.title.strip():
                raise ScheduleValidationError("New activity title cannot be empty")
            start_t = _parse_hhmm(op.start_time, field_label="Start time")
            end_t = _parse_hhmm(op.end_time, field_label="End time")
            if start_t and end_t and _time_str_to_minutes(start_t) > _time_str_to_minutes(end_t):
                raise ScheduleValidationError(
                    f"Activity '{op.title}' end time ({end_t}) cannot be before "
                    f"start time ({start_t})"
                )
            if op.cost_amount is not None and op.cost_amount < 0:
                raise ScheduleValidationError("Cost amount cannot be negative")

            dur = op.duration_minutes
            if dur is None and start_t and end_t:
                diff_m = _time_str_to_minutes(end_t) - _time_str_to_minutes(start_t)
                if diff_m > 0:
                    dur = diff_m

            day = day_map[op.day_number]
            meta = copy.deepcopy(op.metadata or {})
            dest_name = constraints.destination or ""
            if "image_search_url" not in meta and op.title:
                meta["image_search_url"] = BookingLinkBuilder.google_images_search_url(
                    op.title.strip(), destination=dest_name
                )
            if "geographic_zone" not in meta and op.location_name:
                meta["geographic_zone"] = op.location_name
            if not op.source_evidence_ids and (op.is_custom or not respect_manual_edits):
                meta["evidence_status"] = "user_provided"
                meta.setdefault("evidence_refs", [])

            add_lat, add_lon, _, _ = sanitize_coordinates(
                op.latitude, op.longitude, source="user", confidence="high"
            )
            new_act = WorkingActivity(
                id=uuid.uuid4(),
                order_index=len(day.activities),
                title=op.title.strip(),
                description=op.description,
                activity_type=op.activity_type or ActivityType.ACTIVITY,
                start_time=start_t,
                end_time=end_t,
                duration_minutes=dur,
                location_name=op.location_name,
                location_address=op.location_address,
                latitude=add_lat,
                longitude=add_lon,
                cost_amount=op.cost_amount,
                currency=op.currency or working.currency,
                source_evidence_ids=list(op.source_evidence_ids or []),
                is_custom=op.is_custom if op.is_custom is not None else (not respect_manual_edits),
                is_manually_edited=False,
                manually_edited_fields=[],
                is_must_visit=bool(op.is_must_visit),
                metadata=meta,
            )
            insert_at = (
                min(max(0, op.target_order_index), len(day.activities))
                if op.target_order_index is not None
                else len(day.activities)
            )
            day.activities.insert(insert_at, new_act)
            _refresh_index()

        elif op_type == EditOperationType.REMOVE_ACTIVITY:
            if op.activity_id is None or op.activity_id not in act_index:
                raise ItineraryActivityNotFoundError(f"Activity {op.activity_id} not found")
            day, act = act_index[op.activity_id]
            remove_key = f"{act.id}:remove"
            if (
                respect_manual_edits
                and (act.is_custom or act.is_must_visit or act.is_manually_edited)
                and resolutions.get(remove_key) != "allow_ai"
            ):
                protected = list(act.manually_edited_fields or [])
                if act.is_custom:
                    protected.append("is_custom")
                if act.is_must_visit:
                    protected.append("is_must_visit")
                conflicts.append(
                    ManualEditConflictSchema(
                        activity_id=act.id,
                        activity_title=act.title,
                        day_number=day.day_number,
                        conflicting_fields=sorted(set(protected)) or ["remove"],
                        field_conflicts=[
                            FieldConflictDetailSchema(
                                conflict_key=remove_key,
                                field="remove",
                                existing_value=(
                                    f"{act.title} ({_format_timing(act) or 'unscheduled'})"
                                ),
                                proposed_value="Remove activity",
                                resolution="preserve_manual",
                            )
                        ],
                        resolution="preserved_protected_activity",
                        message=(
                            f"Preserved '{act.title}' on Day {day.day_number} because it was "
                            "manually added, marked must-visit, or manually edited."
                        ),
                    )
                )
                continue
            day.activities = [item for item in day.activities if item.id != act.id]
            _refresh_index()

        elif op_type == EditOperationType.UPDATE_ACTIVITY:
            if op.activity_id is None or op.activity_id not in act_index:
                raise ItineraryActivityNotFoundError(f"Activity {op.activity_id} not found")
            day, act = act_index[op.activity_id]

            candidate_updates: dict[str, Any] = {}
            if op.title is not None:
                clean_title = op.title.strip()
                if not clean_title:
                    raise ScheduleValidationError("Activity title cannot be empty")
                candidate_updates["title"] = clean_title
            if op.description is not None:
                candidate_updates["description"] = op.description
            if op.activity_type is not None:
                candidate_updates["activity_type"] = op.activity_type
            if op.start_time is not None:
                candidate_updates["start_time"] = _parse_hhmm(
                    op.start_time, field_label="Start time"
                )
            if op.end_time is not None:
                candidate_updates["end_time"] = _parse_hhmm(op.end_time, field_label="End time")
            if op.duration_minutes is not None:
                candidate_updates["duration_minutes"] = op.duration_minutes
            if op.location_name is not None:
                candidate_updates["location_name"] = op.location_name
            if op.location_address is not None:
                candidate_updates["location_address"] = op.location_address
            if "latitude" in op.model_fields_set or "longitude" in op.model_fields_set:
                if op.latitude is None and op.longitude is None:
                    candidate_updates["latitude"] = None
                    candidate_updates["longitude"] = None
                else:
                    upd_lat, upd_lon, _, _ = sanitize_coordinates(
                        op.latitude if op.latitude is not None else act.latitude,
                        op.longitude if op.longitude is not None else act.longitude,
                        source="user",
                        confidence="high",
                    )
                    candidate_updates["latitude"] = upd_lat
                    candidate_updates["longitude"] = upd_lon
            if op.cost_amount is not None:
                if op.cost_amount < 0:
                    raise ScheduleValidationError("Cost amount cannot be negative")
                candidate_updates["cost_amount"] = op.cost_amount
            if op.currency is not None:
                candidate_updates["currency"] = op.currency
            if op.source_evidence_ids is not None:
                candidate_updates["source_evidence_ids"] = list(op.source_evidence_ids)
            if op.is_must_visit is not None:
                candidate_updates["is_must_visit"] = op.is_must_visit
            if op.is_custom is not None:
                candidate_updates["is_custom"] = op.is_custom

            protected_set = set(act.manually_edited_fields or [])
            blocked_fields: list[str] = []
            blocked_details: list[FieldConflictDetailSchema] = []
            applied_fields: list[str] = []

            for fld, val in candidate_updates.items():
                field_key = f"{act.id}:{fld}"
                existing_val = getattr(act, fld)
                if existing_val == val:
                    continue
                if (
                    respect_manual_edits
                    and fld in protected_set
                    and resolutions.get(field_key) != "allow_ai"
                ):
                    blocked_fields.append(fld)
                    blocked_details.append(
                        FieldConflictDetailSchema(
                            conflict_key=field_key,
                            field=fld,
                            existing_value=None if existing_val is None else str(existing_val),
                            proposed_value=None if val is None else str(val),
                            resolution="preserve_manual",
                        )
                    )
                    continue
                setattr(act, fld, val)
                applied_fields.append(fld)

            if (
                act.start_time
                and act.end_time
                and (_time_str_to_minutes(act.start_time) > _time_str_to_minutes(act.end_time))
            ):
                raise ScheduleValidationError(
                    f"Activity '{act.title}' end time ({act.end_time}) cannot precede "
                    f"start time ({act.start_time})"
                )
            if (
                ("start_time" in applied_fields or "end_time" in applied_fields)
                and "duration_minutes" not in applied_fields
                and act.start_time
                and act.end_time
                and (not respect_manual_edits or "duration_minutes" not in protected_set)
            ):
                act.duration_minutes = max(
                    1,
                    _time_str_to_minutes(act.end_time) - _time_str_to_minutes(act.start_time),
                )

            if op.metadata is not None:
                act.metadata.update(op.metadata)

            if blocked_fields:
                conflicts.append(
                    ManualEditConflictSchema(
                        activity_id=act.id,
                        activity_title=act.title,
                        day_number=day.day_number,
                        conflicting_fields=blocked_fields,
                        field_conflicts=blocked_details,
                        resolution="preserved_manual_edit",
                        message=(
                            f"Preserved manually edited field(s) ({', '.join(blocked_fields)}) "
                            f"on '{act.title}' (Day {day.day_number})."
                        ),
                    )
                )

            if not respect_manual_edits and applied_fields:
                act.is_manually_edited = True
                merged_fields = list(dict.fromkeys([*act.manually_edited_fields, *applied_fields]))
                act.manually_edited_fields = merged_fields
                if op.source_evidence_ids is None and any(
                    f
                    in {"title", "description", "cost_amount", "location_name", "location_address"}
                    for f in applied_fields
                ):
                    act.metadata["evidence_stale_after_edit"] = True

            # Optional day reassignment inside UPDATE_ACTIVITY
            if op.target_day_number is not None and op.target_day_number != day.day_number:
                if op.target_day_number not in day_map:
                    raise ItineraryDayNotFoundError(f"Target day {op.target_day_number} not found")
                day_key = f"{act.id}:day_number"
                if (
                    respect_manual_edits
                    and "day_number" in protected_set
                    and resolutions.get(day_key) != "allow_ai"
                ):
                    conflicts.append(
                        ManualEditConflictSchema(
                            activity_id=act.id,
                            activity_title=act.title,
                            day_number=day.day_number,
                            conflicting_fields=["day_number"],
                            field_conflicts=[
                                FieldConflictDetailSchema(
                                    conflict_key=day_key,
                                    field="day_number",
                                    existing_value=f"Day {day.day_number}",
                                    proposed_value=f"Day {op.target_day_number}",
                                    resolution="preserve_manual",
                                )
                            ],
                            resolution="preserved_manual_edit",
                            message=(
                                f"Kept '{act.title}' on manually assigned Day {day.day_number}."
                            ),
                        )
                    )
                else:
                    day.activities = [item for item in day.activities if item.id != act.id]
                    target_day = day_map[op.target_day_number]
                    target_day.activities.append(act)
                    if not respect_manual_edits:
                        act.is_manually_edited = True
                        if "day_number" not in act.manually_edited_fields:
                            act.manually_edited_fields.append("day_number")
                    _refresh_index()

        elif op_type == EditOperationType.MOVE_ACTIVITY:
            if op.activity_id is None or op.activity_id not in act_index:
                raise ItineraryActivityNotFoundError(f"Activity {op.activity_id} not found")
            if op.target_day_number is None or op.target_day_number not in day_map:
                raise ItineraryDayNotFoundError(
                    f"Target day {op.target_day_number} not found in itinerary"
                )
            src_day, act = act_index[op.activity_id]
            dest_day = day_map[op.target_day_number]

            protected_set = set(act.manually_edited_fields or [])
            move_key = f"{act.id}:day_number"
            if (
                respect_manual_edits
                and (
                    "day_number" in protected_set
                    or (act.is_custom and src_day.day_number != dest_day.day_number)
                )
                and resolutions.get(move_key) != "allow_ai"
            ):
                conflicts.append(
                    ManualEditConflictSchema(
                        activity_id=act.id,
                        activity_title=act.title,
                        day_number=src_day.day_number,
                        conflicting_fields=["day_number"],
                        field_conflicts=[
                            FieldConflictDetailSchema(
                                conflict_key=move_key,
                                field="day_number",
                                existing_value=f"Day {src_day.day_number}",
                                proposed_value=f"Day {dest_day.day_number}",
                                resolution="preserve_manual",
                            )
                        ],
                        resolution="preserved_manual_edit",
                        message=(
                            f"Preserved '{act.title}' on Day {src_day.day_number} due to manual "
                            "day placement."
                        ),
                    )
                )
                continue

            src_day.activities = [item for item in src_day.activities if item.id != act.id]
            if op.start_time is not None and not (
                respect_manual_edits and "start_time" in protected_set
            ):
                act.start_time = _parse_hhmm(op.start_time, field_label="Start time")
            if op.end_time is not None and not (
                respect_manual_edits and "end_time" in protected_set
            ):
                act.end_time = _parse_hhmm(op.end_time, field_label="End time")
            if (
                act.start_time
                and act.end_time
                and (_time_str_to_minutes(act.start_time) > _time_str_to_minutes(act.end_time))
            ):
                raise ScheduleValidationError(
                    f"Moved activity '{act.title}' has invalid time range "
                    f"({act.start_time} - {act.end_time})"
                )

            insert_at = (
                min(max(0, op.target_order_index), len(dest_day.activities))
                if op.target_order_index is not None
                else len(dest_day.activities)
            )
            dest_day.activities.insert(insert_at, act)
            if not respect_manual_edits:
                act.is_manually_edited = True
                for fld in ("day_number", "order_index"):
                    if fld not in act.manually_edited_fields:
                        act.manually_edited_fields.append(fld)
            _refresh_index()

        elif op_type == EditOperationType.REORDER_ACTIVITIES:
            if op.day_number is None or op.day_number not in day_map:
                raise ItineraryDayNotFoundError(f"Day {op.day_number} not found")
            day = day_map[op.day_number]
            req_ids = list(op.ordered_activity_ids or [])
            existing_map = {a.id: a for a in day.activities}
            if set(req_ids) != set(existing_map.keys()) or len(req_ids) != len(existing_map):
                raise ScheduleValidationError(
                    f"Provided activity IDs do not match activities in Day {day.day_number}"
                )
            day.activities = [existing_map[aid] for aid in req_ids]
            if not respect_manual_edits:
                for act in day.activities:
                    act.is_manually_edited = True
                    if "order_index" not in act.manually_edited_fields:
                        act.manually_edited_fields.append("order_index")
            _refresh_index()

        elif op_type == EditOperationType.UPDATE_DAY:
            if op.day_number is None or op.day_number not in day_map:
                raise ItineraryDayNotFoundError(f"Day {op.day_number} not found")
            day = day_map[op.day_number]
            if op.day_title is not None:
                clean = op.day_title.strip()
                if not clean:
                    raise ScheduleValidationError("Day title cannot be empty")
                day.title = clean
            if op.day_date is not None:
                day.date = op.day_date
            if op.day_description is not None:
                day.description = op.day_description
            if op.day_notes is not None:
                day.notes = op.day_notes

        elif op_type == EditOperationType.UPDATE_ITINERARY_METADATA:
            if op.itinerary_title is not None and op.itinerary_title.strip():
                working.title = op.itinerary_title.strip()
            if op.itinerary_description is not None:
                working.description = op.itinerary_description

    # Recalculate before & after validation/budget cleanly
    before_feas = (before.generation_metadata or {}).get("feasibility_score")
    _, _, val_summary = _recalculate_budget_and_validation(
        working,
        constraints=constraints,
        research_data=research_data,
        fx_rates=fx_rates,
    )
    val_summary.feasibility_score_before = (
        int(before_feas) if isinstance(before_feas, (int, float)) else None
    )
    if strict_schedule and not val_summary.is_valid:
        raise ScheduleValidationError("; ".join(val_summary.errors))

    diff, budget_impact, travel_impact, affected_days = compare_snapshots(before, working)

    # Human-readable summary
    parts: list[str] = []
    counts = {
        k: sum(1 for item in diff.items if item.change_type == k)
        for k in ("added", "removed", "modified", "moved", "reordered")
    }
    if counts["added"]:
        parts.append(f"+{counts['added']} added")
    if counts["modified"]:
        parts.append(f"{counts['modified']} updated")
    if counts["moved"]:
        parts.append(f"{counts['moved']} moved")
    if counts["reordered"]:
        parts.append(f"{counts['reordered']} reordered")
    if counts["removed"]:
        parts.append(f"-{counts['removed']} removed")
    if diff.day_changes:
        parts.append(f"{len(diff.day_changes)} day detail(s) updated")
    summary_text = ", ".join(parts) if parts else "Itinerary reviewed"

    return EditOutcome(
        before=before,
        after=working,
        affected_days=affected_days,
        preview_diff=diff,
        budget_impact=budget_impact,
        travel_time_impact=travel_impact,
        validation_summary=val_summary,
        manual_conflicts=conflicts,
        summary_text=summary_text,
    )


def parse_trip_constraints(
    requirements: dict[str, Any],
    *,
    research_data: dict[str, Any] | None = None,
) -> PlanningConstraints:
    """Extract PlanningConstraints domain object from trip requirements & research JSON."""
    destination = str(requirements.get("destination") or "Destination")
    duration = requirements.get("duration_days") or requirements.get("days_count") or 3
    try:
        days_count = max(1, int(duration))
    except (TypeError, ValueError):
        days_count = 3

    start_date = None
    end_date = None
    dates_val = requirements.get("travel_dates") or requirements.get("dates")
    if isinstance(dates_val, dict):
        if isinstance(dates_val.get("start_date"), str):
            try:
                start_date = dt.date.fromisoformat(dates_val["start_date"][:10])
            except ValueError:
                pass
        if isinstance(dates_val.get("end_date"), str):
            try:
                end_date = dt.date.fromisoformat(dates_val["end_date"][:10])
            except ValueError:
                pass
    elif isinstance(dates_val, str) and len(dates_val) >= 10:
        try:
            start_date = dt.date.fromisoformat(dates_val[:10])
        except ValueError:
            pass

    raw_nights = requirements.get("duration_nights")
    duration_nights = None
    if raw_nights is not None:
        try:
            duration_nights = max(1, int(raw_nights))
        except (TypeError, ValueError):
            pass

    raw_rooms = requirements.get("rooms")
    rooms = None
    if raw_rooms is not None:
        try:
            rooms = max(1, int(raw_rooms))
        except (TypeError, ValueError):
            pass

    budget_val = requirements.get("budget")
    budget_amount = None
    budget_currency = "USD"
    budget_basis = None
    if isinstance(budget_val, dict):
        budget_amount = budget_val.get("amount")
        budget_currency = str(budget_val.get("currency") or "USD").upper()
        budget_basis = budget_val.get("basis")
    elif isinstance(budget_val, (int, float)):
        budget_amount = float(budget_val)

    interests = requirements.get("interests") or []
    if isinstance(interests, str):
        interests = [i.strip() for i in interests.split(",") if i.strip()]

    pace = str(requirements.get("travel_style") or requirements.get("pace") or "moderate").lower()
    travellers = int(requirements.get("travellers") or requirements.get("group_size") or 1)
    special = requirements.get("special_requirements") or []
    if isinstance(special, str):
        special = [special]

    restaurants: list[dict[str, Any]] = []
    day_trips: list[dict[str, Any]] = []
    accommodations: list[dict[str, Any]] = []
    selected_accommodation: dict[str, Any] | None = None
    food_budget_amount: float | None = None
    if research_data:
        restaurants = list(research_data.get("restaurants") or [])
        day_trips = list(research_data.get("day_trips") or [])
        acc_block = research_data.get("accommodation")
        acc_hotels = acc_block.get("hotels") if isinstance(acc_block, dict) else None
        raw_acc = (
            acc_hotels
            or (research_data.get("booking_options") or {}).get("accommodations")
            or research_data.get("accommodations")
            or []
        )
        for hotel in raw_acc:
            if not isinstance(hotel, dict):
                continue
            cleaned_hotel = dict(hotel)
            h_lat, h_lon, _, _ = sanitize_coordinates(
                hotel.get("latitude"), hotel.get("longitude"), reject_null_island=True
            )
            cleaned_hotel["latitude"] = h_lat
            cleaned_hotel["longitude"] = h_lon
            accommodations.append(cleaned_hotel)
            if cleaned_hotel.get("is_selected") and selected_accommodation is None:
                selected_accommodation = cleaned_hotel

        budget_block = research_data.get("budget")
        raw_breakdown = (
            (budget_block.get("breakdown") if isinstance(budget_block, dict) else None)
            or research_data.get("budget_breakdown")
            or []
        )
        for b_item in raw_breakdown:
            if not isinstance(b_item, dict):
                continue
            cat = str(b_item.get("category") or "").strip().lower()
            if any(k in cat for k in ("food", "dining", "meal", "restaurant")):
                raw_food = (
                    b_item.get("converted_amount")
                    or b_item.get("amount")
                    or b_item.get("estimated_amount")
                )
                if isinstance(raw_food, (int, float)) and float(raw_food) > 0:
                    food_budget_amount = float(raw_food)
                    break

    raw_confirmed = requirements.get("confirmed_destinations") or []
    confirmed_destinations = (
        [str(c).strip() for c in raw_confirmed if str(c).strip()]
        if isinstance(raw_confirmed, list)
        else []
    )
    raw_scope = str(requirements.get("destination_scope_mode") or "auto").strip().lower()
    scope_mode: DestinationScopeMode = (
        raw_scope  # type: ignore[assignment]
        if raw_scope in {"auto", "multi_region", "country_wide"}
        else "auto"
    )

    return PlanningConstraints(
        days_count=days_count,
        destination=destination,
        start_date=start_date,
        end_date=end_date,
        duration_nights=duration_nights,
        departure_location=requirements.get("departure_location"),
        budget_amount=float(budget_amount) if budget_amount is not None else None,
        budget_currency=budget_currency,
        budget_basis=budget_basis,
        interests=list(interests),
        pace=pace,
        travellers=max(1, travellers),
        rooms=rooms,
        special_requirements=list(special),
        preferred_area=requirements.get("accommodation_preference"),
        confirmed_destinations=confirmed_destinations,
        destination_scope_mode=scope_mode,
        restaurants=restaurants,
        day_trips=day_trips,
        selected_accommodation=selected_accommodation,
        accommodations=accommodations,
        food_budget_amount=food_budget_amount,
        research_data=research_data,
    )


__all__ = [
    "EditOutcome",
    "WorkingActivity",
    "WorkingDay",
    "WorkingItinerary",
    "apply_operations_to_snapshot",
    "compare_snapshots",
    "compute_change_stats",
    "has_meaningful_content_change",
    "normalize_snapshot_content",
    "parse_trip_constraints",
    "snapshot_from_itinerary",
]
