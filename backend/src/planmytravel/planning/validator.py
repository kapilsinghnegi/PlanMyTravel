"""Constraint and feasibility validation for generated itinerary plans."""

from __future__ import annotations

from planmytravel.planning.interfaces import (
    ConstraintValidator,
    ItineraryPlan,
    PlanningConstraints,
    ValidationResult,
)
from planmytravel.planning.scheduler import _time_str_to_minutes, compute_day_feasibility_score


class DefaultConstraintValidator(ConstraintValidator):
    """Validates physical, chronological, capacity, and feasibility constraints."""

    def validate(
        self,
        plan: ItineraryPlan,
        constraints: PlanningConstraints,
    ) -> ValidationResult:
        """Validate pacing, day coverage, non-overlapping timing, and feasibility score."""
        errors: list[str] = []
        warnings: list[str] = []

        if not plan.days:
            errors.append("Itinerary contains no scheduled days.")
            return ValidationResult(is_valid=False, warnings=warnings, errors=errors)

        if len(plan.days) != constraints.days_count:
            warnings.append(
                f"Planned day count ({len(plan.days)}) differs from "
                f"requested duration ({constraints.days_count} days)."
            )

        day_scores: list[int] = []
        seen_attractions: dict[str, int] = {}

        for day in plan.days:
            if not day.activities:
                errors.append(f"Day {day.day_number} has no scheduled activities.")
                continue

            is_excursion = any(bool(a.metadata.get("is_excursion")) for a in day.activities)
            sightseeing_count = 0
            prev_end_min = -1

            for act in day.activities:
                if act.cost_amount is not None and act.cost_amount < 0:
                    errors.append(
                        f"Activity '{act.title}' on Day {day.day_number} has negative cost."
                    )

                if act.duration_minutes is not None and act.duration_minutes < 0:
                    errors.append(
                        f"Activity '{act.title}' on Day {day.day_number} has negative duration."
                    )

                start = act.start_time or "00:00"
                end = act.end_time or "00:00"
                start_m = _time_str_to_minutes(start)
                end_m = _time_str_to_minutes(end)

                if start_m > end_m:
                    errors.append(
                        f"Activity '{act.title}' on Day {day.day_number} crosses midnight or ends "
                        f"before it starts ({start} - {end})."
                    )

                if start_m < prev_end_min:
                    errors.append(
                        f"Activity '{act.title}' on Day {day.day_number} starts at {start} "
                        f"before previous activity ended."
                    )
                prev_end_min = max(prev_end_min, end_m)

                if act.activity_type in ("activity", "attraction"):
                    sightseeing_count += 1
                    key = act.title.strip().lower()
                    if key in seen_attractions and not act.metadata.get("is_free_assumption"):
                        warnings.append(
                            f"Attraction '{act.title}' appears on both Day {seen_attractions[key]} "
                            f"and Day {day.day_number}."
                        )
                    else:
                        seen_attractions[key] = day.day_number

            if sightseeing_count > 5:
                errors.append(
                    f"Day {day.day_number} is overloaded ({sightseeing_count} sightseeing items)."
                )
            elif sightseeing_count > 4:
                warnings.append(
                    f"Day {day.day_number} schedules {sightseeing_count} items; consider pacing."
                )

            day_score = day.feasibility_score
            if day_score is None:
                day_score = compute_day_feasibility_score(
                    activities=day.activities,
                    is_excursion_day=is_excursion,
                )
            day_scores.append(day_score)
            if day_score < 50:
                errors.append(
                    f"Day {day.day_number} failed schedule feasibility (score {day_score}/100)."
                )

        # Soft budget check
        budget_limit = constraints.budget_amount
        if budget_limit and constraints.budget_basis == "per_person":
            budget_limit = budget_limit * max(1, constraints.travellers)
        if budget_limit and plan.total_cost is not None and plan.total_cost > budget_limit:
            excess = plan.total_cost - budget_limit
            warnings.append(
                f"Estimated cost ({plan.total_cost:,.0f} {plan.currency}) exceeds "
                f"budget ({budget_limit:,.0f} {plan.currency}) by {excess:,.0f} {plan.currency}."
            )

        is_valid = len(errors) == 0
        return ValidationResult(is_valid=is_valid, warnings=warnings, errors=errors)
