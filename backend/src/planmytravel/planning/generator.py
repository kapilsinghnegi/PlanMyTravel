"""Default implementation of the ItineraryGenerator orchestrator."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from planmytravel.core.exceptions import AppError
from planmytravel.models.itinerary import ActivityType
from planmytravel.planning.budget import SoftBudgetOptimizer
from planmytravel.planning.interfaces import (
    AttractionCandidate,
    ItineraryGenerator,
    ItineraryPlan,
    PlanningConstraints,
)
from planmytravel.planning.money import FXRateTable
from planmytravel.planning.scheduler import BalancedScheduleBuilder, compute_day_feasibility_score
from planmytravel.planning.selector import HybridAttractionSelector
from planmytravel.planning.validator import DefaultConstraintValidator

if TYPE_CHECKING:
    from planmytravel.schemas.itinerary import ItineraryCreateRequest


def _map_activity_type(raw_type: str) -> ActivityType:
    raw = raw_type.lower().strip()
    if raw in ("meal", "food", "dining", "restaurant"):
        return ActivityType.MEAL
    if raw in ("transport", "transit", "travel"):
        return ActivityType.TRANSPORT
    if raw in ("accommodation", "lodging", "hotel", "check-in"):
        return ActivityType.LODGING
    if raw in ("attraction",):
        return ActivityType.ATTRACTION
    if raw in ("relaxation", "rest", "leisure"):
        return ActivityType.RELAXATION
    return ActivityType.ACTIVITY


class DefaultItineraryGenerator(ItineraryGenerator):
    """End-to-end itinerary generator connecting selection, scheduling, budget, and validation."""

    def __init__(
        self,
        selector: HybridAttractionSelector | None = None,
        scheduler: BalancedScheduleBuilder | None = None,
        budget_optimizer: SoftBudgetOptimizer | None = None,
        validator: DefaultConstraintValidator | None = None,
    ) -> None:
        self.selector = selector or HybridAttractionSelector()
        self.scheduler = scheduler or BalancedScheduleBuilder()
        self.budget_optimizer = budget_optimizer or SoftBudgetOptimizer()
        self.validator = validator or DefaultConstraintValidator()

    async def generate_itinerary(
        self,
        candidates: list[AttractionCandidate],
        constraints: PlanningConstraints,
        *,
        fx_rates: FXRateTable | None = None,
    ) -> ItineraryPlan:
        """Produce a validated, geographically grouped, and financially reconciled plan."""
        effective_constraints = (
            replace(constraints, fx_rates=fx_rates)
            if fx_rates is not None and constraints.fx_rates is None
            else constraints
        )
        # 1. Select, deduplicate, and prioritize attractions
        selected_candidates = await self.selector.select_attractions(
            candidates, effective_constraints
        )

        # 2. Build multi-day schedule
        base_plan = self.scheduler.build_full_plan(selected_candidates, effective_constraints)

        # 3. Validate & auto-repair if infeasible (e.g. cap optional candidates if overloaded)
        validation = self.validator.validate(base_plan, effective_constraints)
        if not validation.is_valid and len(selected_candidates) > 1:
            # Trim excess optional candidates beyond daily capacity (keep must_visits)
            max_capacity = max(1, effective_constraints.days_count) * 3
            must_visits = [c for c in selected_candidates if c.selection_state == "must_visit"]
            others = [c for c in selected_candidates if c.selection_state != "must_visit"]
            trimmed = [*must_visits, *others][:max_capacity]
            base_plan = self.scheduler.build_full_plan(trimmed, effective_constraints)
            validation = self.validator.validate(base_plan, effective_constraints)

        if not validation.is_valid:
            raise AppError(
                f"Generated itinerary failed feasibility checks: {'; '.join(validation.errors)}",
                code="infeasible_itinerary",
            )

        # 4. Aggregate budget using authoritative service + research context
        total_cost, budget_analysis = self.budget_optimizer.analyze_and_optimize(
            base_plan,
            constraints,
            research_data=constraints.research_data,
            fx_rates=fx_rates,
        )

        # Re-run validation with finalized total_cost for budget warning check
        plan_with_cost = ItineraryPlan(
            title=base_plan.title,
            description=base_plan.description,
            days=base_plan.days,
            total_cost=total_cost,
            currency=constraints.budget_currency,
            metadata=base_plan.metadata,
        )
        validation = self.validator.validate(plan_with_cost, constraints)

        day_scores = [
            day.feasibility_score
            if day.feasibility_score is not None
            else compute_day_feasibility_score(
                activities=day.activities,
                is_excursion_day=any(bool(a.metadata.get("is_excursion")) for a in day.activities),
            )
            for day in base_plan.days
        ]
        overall_feasibility = round(sum(day_scores) / len(day_scores)) if day_scores else 0

        # 5. Assemble generation metadata
        metadata = dict(base_plan.metadata)
        metadata.update(
            {
                "budget_analysis": budget_analysis.to_metadata(),
                "feasibility_score": overall_feasibility,
                "validation": {
                    "is_valid": validation.is_valid,
                    "warnings": validation.warnings,
                    "errors": validation.errors,
                },
                "total_attractions_scheduled": sum(
                    len(
                        [
                            a
                            for a in d.activities
                            if a.activity_type in ("activity", "attraction")
                            and not a.metadata.get("is_free_assumption")
                        ]
                    )
                    for d in base_plan.days
                ),
            }
        )

        return ItineraryPlan(
            title=base_plan.title,
            description=base_plan.description,
            days=base_plan.days,
            total_cost=total_cost,
            currency=constraints.budget_currency,
            metadata=metadata,
        )

    @staticmethod
    def plan_to_create_request(plan: ItineraryPlan) -> ItineraryCreateRequest:
        """Convert domain ItineraryPlan into API schema ItineraryCreateRequest."""
        from planmytravel.schemas.itinerary import (
            ActivityCreateRequest,
            DayCreateRequest,
            ItineraryCreateRequest,
        )

        days_requests: list[DayCreateRequest] = []

        for day in plan.days:
            act_requests: list[ActivityCreateRequest] = []
            for act in day.activities:
                act_requests.append(
                    ActivityCreateRequest(
                        title=act.title,
                        description=act.description,
                        activity_type=_map_activity_type(act.activity_type),
                        start_time=act.start_time,
                        end_time=act.end_time,
                        duration_minutes=act.duration_minutes,
                        location_name=act.location_name,
                        location_address=act.location_address,
                        latitude=act.latitude,
                        longitude=act.longitude,
                        cost_amount=act.cost_amount,
                        currency=act.currency or plan.currency,
                        source_evidence_ids=act.source_evidence_ids,
                        is_custom=False,
                        metadata={
                            **act.metadata,
                            "evidence_refs": list(
                                act.evidence_refs or act.metadata.get("evidence_refs") or []
                            ),
                            "travel_from_prev_duration_minutes": (
                                act.travel_from_prev_duration_minutes
                            ),
                            "travel_from_prev_distance_km": act.travel_from_prev_distance_km,
                        },
                    )
                )

            day_meta_notes = day.notes
            days_requests.append(
                DayCreateRequest(
                    day_number=day.day_number,
                    date=day.date,
                    title=day.title,
                    description=day.description,
                    notes=day_meta_notes,
                    activities=act_requests,
                )
            )

        # Include day-level metadata (theme, zone, feasibility_score, image) in generation_metadata
        gen_meta = dict(plan.metadata)
        gen_meta["day_details"] = {
            str(day.day_number): {
                "geographic_zone": day.geographic_zone,
                "theme": day.theme,
                "feasibility_score": day.feasibility_score,
                "image_url": day.image_url,
                "image_search_url": day.image_search_url,
                "image_source_name": day.image_source_name,
                "image_source_url": day.image_source_url,
                "image_attribution": day.image_attribution,
                "image_license": day.image_license,
                "image_license_url": day.image_license_url,
                "image_alt_text": day.image_alt_text,
                "accommodation_anchor": day.accommodation_anchor,
            }
            for day in plan.days
        }

        return ItineraryCreateRequest(
            title=plan.title,
            description=plan.description,
            total_cost=plan.total_cost,
            currency=plan.currency,
            is_active=True,
            days=days_requests,
            generation_metadata=gen_meta,
        )
