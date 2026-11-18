from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    RequirementsPatch,
    RequirementUpdate,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.services import requirements as service


def test_parses_lakh_budget_without_assuming_per_person() -> None:
    budget = service.parse_budget_text("under 1 lakh rupees")

    assert budget is not None
    assert budget.amount == 100_000
    assert budget.currency == "INR"
    assert budget.basis is None


def test_parses_explicit_per_person_budget() -> None:
    budget = service.parse_budget_text("₹50,000 per person")

    assert budget is not None
    assert budget.amount == 50_000
    assert budget.currency == "INR"
    assert budget.basis == BudgetBasis.PER_PERSON


def test_does_not_infer_a_currency_from_unrelated_words() -> None:
    budget = service.parse_budget_text("5000 for 2 persons")

    assert budget is not None
    assert budget.amount == 5_000
    assert budget.currency is None
    assert budget.basis is None


def test_parses_decimal_magnitude_budget() -> None:
    budget = service.parse_budget_text("1.5 lakh INR")

    assert budget is not None
    assert budget.amount == 150_000
    assert budget.currency == "INR"


def test_keeps_destination_and_departure_location_separate() -> None:
    update = RequirementUpdate(
        destination="Japan",
        departure_location="India",
        duration_days=5,
        travellers=1,
    )
    merged = service.merge_requirements(TripRequirements(), update)

    assert merged.destination == "Japan"
    assert merged.departure_location == "India"
    assert merged.travellers == 1


def test_preserves_travel_date_precision_without_inventing_a_year() -> None:
    month = service.parse_travel_dates_text("December")
    month_year = service.parse_travel_dates_text("December 2026")
    exact = service.parse_travel_dates_text("5 December 2026")
    flexible = service.parse_travel_dates_text("flexible")

    assert month is not None
    assert month.precision == TravelDatePrecision.MONTH
    assert month.month == 12
    assert month.year is None
    assert month_year is not None
    assert month_year.precision == TravelDatePrecision.MONTH_YEAR
    assert month_year.year == 2026
    assert exact is not None
    assert exact.precision == TravelDatePrecision.EXACT
    assert exact.start_date is not None
    assert exact.start_date.isoformat() == "2026-12-05"
    assert flexible is not None
    assert flexible.precision == TravelDatePrecision.FLEXIBLE


def test_parses_date_ranges_from_panel_input() -> None:
    iso_range = service.parse_travel_dates_text("2026-12-05 \u2013 2026-12-10")
    full_range = service.parse_travel_dates_text("5 December 2026 to 10 December 2026")

    assert iso_range is not None
    assert iso_range.precision == TravelDatePrecision.RANGE
    assert iso_range.start_date is not None
    assert iso_range.start_date.isoformat() == "2026-12-05"
    assert iso_range.end_date is not None
    assert iso_range.end_date.isoformat() == "2026-12-10"

    assert full_range is not None
    assert full_range.precision == TravelDatePrecision.RANGE
    assert full_range.start_date is not None
    assert full_range.start_date.isoformat() == "2026-12-05"
    assert full_range.end_date is not None
    assert full_range.end_date.isoformat() == "2026-12-10"
    assert service.format_travel_dates(full_range) == "5 December 2026 to 10 December 2026"


def test_merging_preserves_unrelated_fields_and_corrects_budget() -> None:
    current = TripRequirements(
        destination="Japan",
        duration_days=5,
        departure_location="India",
        travellers=1,
        budget=Budget(amount=100_000, currency="INR"),
        interests=["Food"],
    )

    merged = service.merge_requirements(
        current,
        RequirementUpdate(budget=Budget(amount=200_000, currency="INR")),
    )

    assert merged.destination == "Japan"
    assert merged.duration_days == 5
    assert merged.departure_location == "India"
    assert merged.budget is not None
    assert merged.budget.amount == 200_000
    assert merged.interests == ["Food"]


def test_missing_required_fields_includes_budget_currency() -> None:
    requirements = TripRequirements(
        destination="Japan",
        duration_days=5,
        travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12),
        departure_location="India",
        travellers=1,
        budget=Budget(amount=100_000, currency=None),
    )

    assert service.missing_required_fields(requirements) == ["budget"]


def test_patch_parses_panel_strings_and_can_clear_a_field() -> None:
    current = TripRequirements(destination="Japan", duration_days=5)

    patched = service.apply_patch(
        current,
        RequirementsPatch(
            duration_days="7 days",
            budget="2 lakh INR total",
            travel_dates="December 2026",
            interests="Food, Culture",
            destination=None,
        ),
    )

    assert patched.destination is None
    assert patched.duration_days == 7
    assert patched.budget is not None
    assert patched.budget.amount == 200_000
    assert patched.budget.basis == BudgetBasis.TOTAL
    assert patched.travel_dates is not None
    assert patched.travel_dates.precision == TravelDatePrecision.MONTH_YEAR
    assert patched.interests == ["Food", "Culture"]


def test_confirmation_detection_is_explicit_and_rejects_change_requests() -> None:
    assert service.is_explicit_confirmation("yes")
    assert service.is_explicit_confirmation("Yes, go ahead")
    assert service.is_explicit_confirmation("okay, sounds good")
    assert service.is_explicit_confirmation("sounds good")
    assert not service.is_explicit_confirmation("yes but change the budget")
    assert not service.is_explicit_confirmation("maybe later")
    assert not service.is_explicit_confirmation("no")


def test_review_message_contains_summary_and_confirmation_prompt() -> None:
    requirements = TripRequirements(
        destination="Japan",
        duration_days=5,
        travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12),
        departure_location="India",
        travellers=1,
        budget=Budget(amount=100_000, currency="INR"),
    )

    message = service.build_review_message(requirements)

    assert "Destination: Japan" in message
    assert "Budget: ₹1,00,000" in message
    assert "Does this look right?" in message
    assert "research" not in message.lower()


def test_review_message_is_essential_only() -> None:
    requirements = TripRequirements(
        destination="Japan",
        duration_days=5,
        travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12),
        departure_location="India",
        travellers=1,
        budget=Budget(amount=100_000, currency="INR"),
        interests=["Food"],
        travel_style="Relaxed",
        accommodation_preference="Boutique hotels",
        special_requirements=["Vegetarian meals"],
    )

    message = service.build_review_message(requirements)

    assert "Destination: Japan" in message
    assert "Interests" not in message
    assert "Travel style" not in message
    assert "Accommodation" not in message
    assert "Special requirements" not in message


def test_bare_acknowledgements_are_not_confirmations() -> None:
    for text in (
        "okay",
        "ok",
        "thanks",
        "thank you",
        "sure",
        "perfect",
        "great",
        "right",
        "got it",
    ):
        assert not service.is_explicit_confirmation(text)

    assert service.is_explicit_confirmation("okay, sounds good")
    assert service.is_explicit_confirmation("yes, go ahead")
    assert service.is_explicit_confirmation("sounds good, thanks")

    assert service.is_acknowledgement("No problem")
    assert service.is_acknowledgement("Okay, thanks")
    assert not service.is_acknowledgement("Okay, change the budget")


def test_start_and_skip_intents_are_explicit() -> None:
    assert service.is_start_research("Start researching")
    assert service.is_start_research("Let's start research")
    assert service.is_start_research("I'd like to begin researching")
    assert not service.is_start_research("okay")
    assert not service.is_start_research("sounds good")

    assert service.is_skip_preferences("Skip preferences")
    assert service.is_skip_preferences("No preferences")
    assert service.is_skip_preferences("That's all")
    assert service.is_skip_preferences("None")
    assert not service.is_skip_preferences("No special requirements")


def test_explicit_none_lists_are_preserved() -> None:
    assert service._clean_list("None") == []
    assert service._clean_list("no special requirements") == []
    assert service._clean_list([]) == []
    assert service._clean_list("Food, Culture") == ["Food", "Culture"]

    normalized = service.normalize_update(RequirementUpdate(special_requirements=[]))
    assert normalized["special_requirements"] == []

    current = TripRequirements(interests=["Food"], special_requirements=["Vegetarian"])
    merged = service.merge_requirements(current, RequirementUpdate(special_requirements=[]))
    assert merged.special_requirements == []
    assert merged.interests == ["Food"]
    assert TripRequirements(interests=[]).interests == []


def test_optional_updates_do_not_count_as_essential_changes() -> None:
    current = TripRequirements(
        destination="Japan",
        duration_days=5,
        travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12),
        departure_location="India",
        travellers=1,
        budget=Budget(amount=100_000, currency="INR"),
    )

    optional_change = current.model_copy(update={"interests": ["Food"]})
    essential_change = current.model_copy(update={"duration_days": 7})

    assert not service.essential_fields_changed(current, optional_change)
    assert service.essential_fields_changed(current, essential_change)


def test_diff_requirements_ignores_echoed_values() -> None:
    current = TripRequirements(
        destination="Japan",
        duration_days=5,
        travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12),
        departure_location="India",
        travellers=1,
        budget=Budget(amount=100_000, currency="INR"),
        interests=["Food"],
        special_requirements=[],
    )

    assert service.diff_requirements(current, current.model_copy()) == {}

    changed = current.model_copy(update={"interests": ["Food", "Culture"]})
    assert service.diff_requirements(current, changed) == {"interests": ["Food", "Culture"]}


def test_no_special_requirements_intent_is_deterministic() -> None:
    assert service.is_no_special_requirements("No special requirements")
    assert service.is_no_special_requirements("Nothing special, thanks")
    assert service.is_no_special_requirements("I don't have any special requirements")
    assert not service.is_no_special_requirements("Skip preferences")

    updates = service.apply_explicit_none_intents("No special requirements", {})
    assert updates["special_requirements"] == []
