import datetime as dt

import pytest

from planmytravel.planning.budget import SoftBudgetOptimizer
from planmytravel.planning.generator import DefaultItineraryGenerator
from planmytravel.planning.interfaces import (
    AttractionCandidate,
    PlanningConstraints,
)
from planmytravel.planning.scheduler import BalancedScheduleBuilder


def test_soft_budget_optimizer_within_budget() -> None:
    optimizer = SoftBudgetOptimizer()
    builder = BalancedScheduleBuilder()

    candidates = [
        AttractionCandidate(
            id="1",
            name="Museum",
            category="Museum",
            description="Museum visit",
            cost_estimate=20.0,
            currency="EUR",
        )
    ]
    research_data = {
        "budget": {
            "currency": "EUR",
            "breakdown": [
                {
                    "category": "Hotel (1 night)",
                    "amount": 120.0,
                    "currency": "EUR",
                    "scope": "one_time",
                },
                {
                    "category": "Food & drinks",
                    "amount": 90.0,
                    "currency": "EUR",
                    "scope": "one_time",
                },
                {
                    "category": "Local transport",
                    "amount": 25.0,
                    "currency": "EUR",
                    "scope": "one_time",
                },
            ],
        }
    }
    constraints = PlanningConstraints(
        days_count=2,
        destination="Paris",
        budget_amount=500.0,
        budget_currency="EUR",
        travellers=1,
        research_data=research_data,
    )

    plan = builder.build_full_plan(candidates, constraints)
    total_cost, analysis = optimizer.analyze_and_optimize(
        plan, constraints, research_data=research_data
    )

    assert analysis.is_within_budget is True
    assert analysis.completeness_status == "complete"
    assert total_cost == pytest.approx(255.0)
    assert analysis.remaining_budget == pytest.approx(245.0)
    assert "within your budget" in analysis.explanation.lower()
    assert len(analysis.suggestions) == 0


def test_soft_budget_optimizer_incomplete_never_claims_within_budget() -> None:
    optimizer = SoftBudgetOptimizer()
    builder = BalancedScheduleBuilder()

    candidates = [
        AttractionCandidate(
            id="1",
            name="Mindrolling Monastery",
            category="Landmark",
            description="Monastery visit",
            cost_estimate=None,  # unverified fee
            currency="INR",
        )
    ]
    constraints = PlanningConstraints(
        days_count=7,
        destination="Dehradun",
        budget_amount=50000.0,
        budget_currency="INR",
        travellers=1,
    )

    plan = builder.build_full_plan(candidates, constraints)
    _, analysis = optimizer.analyze_and_optimize(plan, constraints)

    assert analysis.completeness_status == "incomplete"
    assert analysis.is_within_budget is None
    assert analysis.remaining_budget is None
    assert "incomplete" in analysis.explanation.lower()
    assert "Accommodation" in analysis.missing_categories


def test_soft_budget_optimizer_soft_deviation_does_not_reject() -> None:
    optimizer = SoftBudgetOptimizer()
    builder = BalancedScheduleBuilder()

    candidates = [
        AttractionCandidate(
            id="1",
            name="Luxury Palace",
            category="Landmark",
            description="Exclusive tour",
            cost_estimate=250.0,
        )
    ]
    constraints = PlanningConstraints(
        days_count=3,
        destination="Dubai",
        budget_amount=200.0,  # Very low budget relative to 3 days of activities + meals
        budget_currency="USD",
        travellers=1,
    )

    plan = builder.build_full_plan(candidates, constraints)
    total_cost, analysis = optimizer.analyze_and_optimize(plan, constraints)

    # Soft constraint: deviation is flagged with suggestions but not rejected
    assert analysis.is_within_budget is False
    assert total_cost > 200.0
    assert analysis.deviation_amount > 0
    assert len(analysis.suggestions) > 0
    assert "exceeds your target budget" in analysis.explanation.lower()


def test_schedule_builder_pacing_and_meals() -> None:
    builder = BalancedScheduleBuilder()
    candidates = [
        AttractionCandidate(
            id="a1",
            name="Eiffel Tower",
            category="Landmark",
            description="Iconic landmark",
            latitude=48.8584,
            longitude=2.2945,
            estimated_duration_minutes=90,
        ),
        AttractionCandidate(
            id="a2",
            name="Louvre Museum",
            category="Museum",
            description="World famous museum",
            latitude=48.8606,
            longitude=2.3376,
            estimated_duration_minutes=120,
        ),
    ]

    constraints = PlanningConstraints(
        days_count=1,
        destination="Paris",
        start_date=dt.date(2026, 6, 1),
    )

    day = builder.build_day_schedule(
        day_number=1,
        day_date=constraints.start_date,
        attractions=candidates,
        constraints=constraints,
    )

    assert day.day_number == 1
    assert len(day.activities) >= 4  # Morning activity + Lunch + Afternoon activity + Dinner

    act_types = [a.activity_type for a in day.activities]
    assert "meal" in act_types
    assert any(t in ("activity", "attraction") for t in act_types)

    # Verify sequential times
    prev_end = "00:00"
    for act in day.activities:
        assert act.start_time is not None
        assert act.end_time is not None
        assert act.start_time >= prev_end
        assert act.end_time >= act.start_time
        prev_end = act.end_time


@pytest.mark.asyncio
async def test_default_itinerary_generator_end_to_end() -> None:
    generator = DefaultItineraryGenerator()
    candidates = [
        AttractionCandidate(
            id="c1",
            name="Senso-ji",
            category="Temple",
            description="Ancient temple",
            latitude=35.7148,
            longitude=139.7967,
            estimated_duration_minutes=90,
            cost_estimate=0.0,
            selection_state="must_visit",
        ),
        AttractionCandidate(
            id="c2",
            name="Tokyo Tower",
            category="Viewpoint",
            description="Communications tower",
            latitude=35.6586,
            longitude=139.7454,
            estimated_duration_minutes=75,
            cost_estimate=15.0,
            selection_state="recommended",
        ),
    ]

    constraints = PlanningConstraints(
        days_count=2,
        destination="Tokyo",
        interests=["Culture"],
        budget_amount=800.0,
        budget_currency="USD",
    )

    plan = await generator.generate_itinerary(candidates, constraints)

    assert len(plan.days) == 2
    assert plan.total_cost is not None
    assert "budget_analysis" in plan.metadata
    assert "validation" in plan.metadata
    assert plan.metadata["validation"]["is_valid"] is True

    # Convert to request
    req = DefaultItineraryGenerator.plan_to_create_request(plan)
    assert req.title == plan.title
    assert len(req.days) == 2
    assert req.is_active is True
