from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    InvalidStateTransitionError,
    ItineraryActivityNotFoundError,
    ScheduleValidationError,
    StaleProposalError,
)
from planmytravel.models.itinerary import (
    ActivityType,
    ItineraryStatus,
    ProposalStatus,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    ActivityMoveRequest,
    ActivityUpdateRequest,
    DayCreateRequest,
    DayUpdateRequest,
    ItineraryCreateRequest,
)
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.trip_service import TripService
from tests.conftest import FakeAgent


class ScriptedLLMProvider:
    """Mock LLM provider returning queued structured proposal payloads."""

    name = "mock"
    model = "mock-gpt-oss"

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
        max_completion_tokens: int | None = None,
        reasoning_effort: str | None = None,
        operation: str = "synthesis",
    ) -> LLMCompletion:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "messages": list(messages),
                "schema_name": schema_name,
            }
        )
        payload = self.responses.pop(0)
        return LLMCompletion(data=payload, provider=self.name, model=self.model)

    def stream_text(self, **kwargs: Any):  # pragma: no cover - unused in unit tests
        raise NotImplementedError

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


async def _seed_trip_and_itinerary(
    session: AsyncSession,
    settings: Settings,
    *,
    provider: ScriptedLLMProvider | None = None,
) -> tuple[Trip, ItineraryService, Any]:
    trip_service = TripService(
        session=session,
        agent=FakeAgent(turns=[]),
        settings=settings,
    )
    created = await trip_service.create_trip(None)
    trip = await session.get(Trip, created.trip.id)
    assert trip is not None
    trip.status = TripStatus.READY_FOR_RESEARCH
    trip.requirements = {
        "destination": "Tokyo",
        "duration_days": 2,
        "budget": {"amount": 400, "currency": "USD", "basis": "total"},
    }
    guest_id = trip.guest_session_id
    await session.flush()

    agent = ItineraryEditorAgent(provider) if provider is not None else None
    service = ItineraryService(session=session, settings=settings, editor_agent=agent)
    itinerary = await service.create_itinerary(
        trip.id,
        guest_id,
        ItineraryCreateRequest(
            title="Tokyo Weekend",
            currency="USD",
            total_cost=20.0,
            days=[
                DayCreateRequest(
                    day_number=1,
                    title="Asakusa Heritage",
                    activities=[
                        ActivityCreateRequest(
                            title="Senso-ji Temple",
                            activity_type=ActivityType.ATTRACTION,
                            start_time="09:00",
                            end_time="11:00",
                            location_name="Asakusa",
                            cost_amount=0.0,
                            currency="USD",
                        ),
                        ActivityCreateRequest(
                            title="Ramen Lunch",
                            activity_type=ActivityType.MEAL,
                            start_time="12:00",
                            end_time="13:00",
                            location_name="Asakusa",
                            cost_amount=20.0,
                            currency="USD",
                        ),
                    ],
                ),
                DayCreateRequest(
                    day_number=2,
                    title="Shibuya Modern",
                    activities=[
                        ActivityCreateRequest(
                            title="Meiji Jingu Shrine",
                            activity_type=ActivityType.ATTRACTION,
                            start_time="10:00",
                            end_time="11:30",
                            location_name="Harajuku",
                            cost_amount=0.0,
                            currency="USD",
                        ),
                    ],
                ),
            ],
        ),
    )
    await session.commit()
    return trip, service, itinerary


@pytest.mark.asyncio
async def test_ai_proposal_preview_reject_approve_and_duplicate_guard(
    db_session: AsyncSession, settings: Settings
) -> None:
    provider = ScriptedLLMProvider(
        responses=[
            {
                "explanation": "Add TeamLab Planets in Toyosu on Day 1 afternoon.",
                "operations": [
                    {
                        "operation_type": "ADD_ACTIVITY",
                        "day_number": 1,
                        "title": "TeamLab Planets TOKYO",
                        "activity_type": "attraction",
                        "start_time": "14:30",
                        "end_time": "16:30",
                        "location_name": "Toyosu",
                        "cost_amount": 32.0,
                        "currency": "USD",
                    }
                ],
            },
            {
                "explanation": "Add Skytree sunset visit on Day 2.",
                "operations": [
                    {
                        "operation_type": "ADD_ACTIVITY",
                        "day_number": 2,
                        "title": "Tokyo Skytree",
                        "activity_type": "attraction",
                        "start_time": "17:00",
                        "end_time": "19:00",
                        "location_name": "Sumida",
                        "cost_amount": 25.0,
                        "currency": "USD",
                    }
                ],
            },
        ]
    )
    trip, service, _v1 = await _seed_trip_and_itinerary(db_session, settings, provider=provider)
    guest_id = trip.guest_session_id

    # 1. Generating a proposal creates a preview WITHOUT mutating active v1.
    proposal1 = await service.create_ai_proposal(
        trip.id,
        guest_id,
        prompt="Add TeamLab Planets on Day 1 afternoon",
    )
    assert proposal1.status == ProposalStatus.PENDING
    assert proposal1.base_version_number == 1
    assert proposal1.affected_days == [1]
    assert proposal1.preview_diff.items[0].change_type == "added"
    assert proposal1.preview_diff.items[0].title == "TeamLab Planets TOKYO"
    assert proposal1.budget_impact.after_total is not None
    assert (proposal1.budget_impact.after_total or 0) > (proposal1.budget_impact.before_total or 0)

    active_still_v1 = await service.get_active_itinerary(trip.id, guest_id)
    assert active_still_v1 is not None
    assert active_still_v1.version_number == 1
    assert active_still_v1.activities_count == 3

    # 2. Rejecting proposal leaves v1 untouched.
    rejected = await service.reject_proposal(trip.id, guest_id, proposal1.id)
    assert rejected.status == ProposalStatus.REJECTED
    active_after_reject = await service.get_active_itinerary(trip.id, guest_id)
    assert active_after_reject is not None
    assert active_after_reject.version_number == 1
    assert active_after_reject.activities_count == 3

    # 3. Approving a fresh proposal creates major version v2 and preserves v1.
    proposal2 = await service.create_ai_proposal(
        trip.id,
        guest_id,
        prompt="Add Tokyo Skytree on Day 2 evening",
    )
    v2, approved_prop = await service.approve_proposal(trip.id, guest_id, proposal2.id)
    assert approved_prop.status == ProposalStatus.APPROVED
    assert approved_prop.resulting_itinerary_id == v2.id
    assert v2.version_number == 2
    assert v2.parent_version_number == 1
    assert v2.activities_count == 4
    assert any(a.title == "Tokyo Skytree" for a in v2.days[1].activities)

    versions = await service.list_versions(trip.id, guest_id)
    assert [v.version_number for v in versions] == [2, 1]
    assert versions[0].is_active is True
    assert versions[1].is_active is False

    # 4. Duplicate approval is blocked cleanly.
    with pytest.raises(InvalidStateTransitionError):
        await service.approve_proposal(trip.id, guest_id, proposal2.id)


@pytest.mark.asyncio
async def test_manual_edits_protection_and_conflicts_across_ai_proposal(
    db_session: AsyncSession, settings: Settings
) -> None:
    trip, service, v1 = await _seed_trip_and_itinerary(db_session, settings)
    guest_id = trip.guest_session_id
    sensoji_id = v1.days[0].activities[0].id
    lunch_id = v1.days[0].activities[1].id

    # Manual update on start_time and title marks those fields as manually protected.
    edited = await service.update_activity(
        trip.id,
        guest_id,
        v1.id,
        lunch_id,
        ActivityUpdateRequest(
            title="Manually Chosen Ramen Spot",
            start_time="12:30",
            end_time="13:30",
        ),
    )
    assert edited.is_manually_edited is True
    assert set(edited.manually_edited_fields) >= {"title", "start_time", "end_time"}

    # Add a custom activity (must start is_custom=True and stay protected).
    custom_act = await service.add_activity(
        trip.id,
        guest_id,
        v1.id,
        1,
        ActivityCreateRequest(
            title="Family Coffee Meetup",
            start_time="15:00",
            end_time="16:00",
            cost_amount=15.0,
            is_custom=True,
            is_must_visit=True,
        ),
    )
    assert custom_act.is_custom is True
    assert custom_act.is_must_visit is True

    # Attach an AI provider attempting to overwrite manual lunch & remove custom activity.
    service.editor_agent = ItineraryEditorAgent(
        ScriptedLLMProvider(
            responses=[
                {
                    "explanation": "Updated lunch description/time and adjusted schedule.",
                    "operations": [
                        {
                            "operation_type": "UPDATE_ACTIVITY",
                            "activity_id": str(lunch_id),
                            "title": "AI Overwritten Lunch",
                            "start_time": "11:45",
                            "description": "Added chef tasting tip from research.",
                        },
                        {
                            "operation_type": "REMOVE_ACTIVITY",
                            "activity_id": str(custom_act.id),
                            "reason": "Free up afternoon",
                        },
                        {
                            "operation_type": "UPDATE_ACTIVITY",
                            "activity_id": str(sensoji_id),
                            "description": "Visit Nakamise-dori early before crowds.",
                        },
                    ],
                }
            ]
        )
    )

    proposal = await service.create_ai_proposal(
        trip.id,
        guest_id,
        prompt="Optimize Day 1 timings and tips",
    )

    assert len(proposal.manual_conflicts) == 2
    conflict_titles = {c.activity_title for c in proposal.manual_conflicts}
    assert "Manually Chosen Ramen Spot" in conflict_titles
    assert "Family Coffee Meetup" in conflict_titles

    v2, _ = await service.approve_proposal(trip.id, guest_id, proposal.id)
    day1_acts = {a.title: a for a in v2.days[0].activities}

    # Protected fields remained untouched; non-conflicting field ("description") applied cleanly.
    assert day1_acts["Manually Chosen Ramen Spot"].start_time == "12:30"
    assert (
        day1_acts["Manually Chosen Ramen Spot"].description
        == "Added chef tasting tip from research."
    )
    # Custom + must-visit activity was NOT deleted by AI!
    assert "Family Coffee Meetup" in day1_acts


@pytest.mark.asyncio
async def test_stale_proposal_detection_and_revision_flow(
    db_session: AsyncSession, settings: Settings
) -> None:
    provider = ScriptedLLMProvider(
        responses=[
            {
                "explanation": "Update Senso-ji timing.",
                "operations": [
                    {
                        "operation_type": "UPDATE_ACTIVITY",
                        "activity_id": "00000000-0000-0000-0000-000000000000",
                    }
                ],
            }
        ]
    )
    trip, service, v1 = await _seed_trip_and_itinerary(db_session, settings, provider=provider)
    guest_id = trip.guest_session_id
    sensoji_id = v1.days[0].activities[0].id

    provider.responses = [
        {
            "explanation": "Shift Senso-ji start time to 08:30.",
            "operations": [
                {
                    "operation_type": "UPDATE_ACTIVITY",
                    "activity_id": str(sensoji_id),
                    "start_time": "08:30",
                    "end_time": "10:30",
                }
            ],
        },
        {
            "explanation": "Revised for latest version: add Imperial Palace Gardens on Day 2.",
            "operations": [
                {
                    "operation_type": "ADD_ACTIVITY",
                    "day_number": 2,
                    "title": "Imperial Palace East Gardens",
                    "start_time": "14:00",
                    "end_time": "15:30",
                }
            ],
        },
    ]

    proposal = await service.create_ai_proposal(
        trip.id, guest_id, prompt="Start Senso-ji earlier at 08:30"
    )
    assert proposal.base_version_number == 1

    # Advance active version via manual checkpoint -> proposal becomes stale!
    v2 = await service.create_checkpoint(trip.id, guest_id, v1.id, summary="v2 snapshot")
    assert v2.version_number == 2

    with pytest.raises(StaleProposalError):
        await service.approve_proposal(trip.id, guest_id, proposal.id)

    listed = await service.list_proposals(trip.id, guest_id)
    assert listed[0].status == ProposalStatus.EXPIRED

    # Revising creates a fresh Pending proposal anchored to latest v2.
    revised = await service.revise_proposal(
        trip.id,
        guest_id,
        proposal.id,
        feedback="Keep Day 1 as-is and add Imperial Palace Gardens to Day 2 instead",
    )
    assert revised.status == ProposalStatus.PENDING
    assert revised.base_version_number == 2
    v3, approved = await service.approve_proposal(trip.id, guest_id, revised.id)
    assert approved.status == ProposalStatus.APPROVED
    assert v3.version_number == 3


@pytest.mark.asyncio
async def test_invalid_ai_activity_reference_and_schedule_validation(
    db_session: AsyncSession, settings: Settings
) -> None:
    missing_id = uuid.uuid4()
    provider = ScriptedLLMProvider(
        responses=[
            {
                "explanation": "Remove unknown activity",
                "operations": [
                    {
                        "operation_type": "REMOVE_ACTIVITY",
                        "activity_id": str(missing_id),
                    }
                ],
            }
        ]
    )
    trip, service, v1 = await _seed_trip_and_itinerary(db_session, settings, provider=provider)
    guest_id = trip.guest_session_id

    with pytest.raises(ItineraryActivityNotFoundError):
        await service.create_ai_proposal(trip.id, guest_id, prompt="Remove nonexistent stop")

    with pytest.raises(ScheduleValidationError):
        await service.add_activity(
            trip.id,
            guest_id,
            v1.id,
            1,
            ActivityCreateRequest(
                title="Inverted Time",
                start_time="15:00",
                end_time="12:00",
            ),
        )


@pytest.mark.asyncio
async def test_restore_compare_and_reversible_finalization(
    db_session: AsyncSession, settings: Settings
) -> None:
    trip, service, v1 = await _seed_trip_and_itinerary(db_session, settings)
    guest_id = trip.guest_session_id

    v2 = await service.create_checkpoint(trip.id, guest_id, v1.id, summary="Before move")
    v2_sensoji_id = v2.days[0].activities[0].id
    moved = await service.move_activity(
        trip.id,
        guest_id,
        v2.id,
        v2_sensoji_id,
        ActivityMoveRequest(target_day_number=2, target_order_index=0),
    )
    assert any(a.title == "Senso-ji Temple" for a in moved.days[1].activities)

    await service.update_day(
        trip.id,
        guest_id,
        moved.id,
        1,
        DayUpdateRequest(title="Updated Day 1 Theme", notes="Relaxed pace"),
    )

    comparison = await service.compare_versions(trip.id, guest_id, base_id=v1.id, target_id=v2.id)
    assert any(
        item.change_type == "moved" and item.title == "Senso-ji Temple"
        for item in comparison.diff.items
    )
    assert comparison.diff.day_changes[0].after_title == "Updated Day 1 Theme"

    # Restoring v1 creates v3 without deleting v2!
    v3 = await service.restore_version(trip.id, guest_id, v1.id)
    assert v3.version_number == 3
    assert v3.source_version_id == v1.id
    assert v3.parent_version_number == 1
    assert any(a.title == "Senso-ji Temple" for a in v3.days[0].activities)

    versions = await service.list_versions(trip.id, guest_id)
    assert [v.version_number for v in versions] == [3, 2, 1]

    # Finalize -> mutations rejected -> Reopen -> mutations allowed -> Finalize again
    finalized = await service.finalize_itinerary(trip.id, guest_id, v3.id)
    assert finalized.status == ItineraryStatus.FINALIZED
    assert finalized.finalized_at is not None

    with pytest.raises(InvalidStateTransitionError):
        await service.add_activity(
            trip.id,
            guest_id,
            finalized.id,
            1,
            ActivityCreateRequest(title="Blocked while finalized"),
        )

    reopened = await service.reopen_itinerary(trip.id, guest_id, finalized.id)
    assert reopened.status == ItineraryStatus.REOPENED
    assert reopened.reopened_at is not None

    added = await service.add_activity(
        trip.id,
        guest_id,
        reopened.id,
        1,
        ActivityCreateRequest(title="Evening Walk", start_time="18:00", end_time="19:00"),
    )
    assert added.title == "Evening Walk"

    re_finalized = await service.finalize_itinerary(trip.id, guest_id, reopened.id)
    assert re_finalized.status == ItineraryStatus.FINALIZED


@pytest.mark.asyncio
async def test_trip_chat_turn_creates_proposal_preview_for_itinerary_edit(
    db_session: AsyncSession, settings: Settings
) -> None:
    provider = ScriptedLLMProvider(
        responses=[
            {
                "explanation": "Added an evening cruise on Day 2.",
                "operations": [
                    {
                        "operation_type": "ADD_ACTIVITY",
                        "day_number": 2,
                        "title": "Tokyo Bay Night Cruise",
                        "activity_type": "activity",
                        "start_time": "19:00",
                        "end_time": "21:00",
                        "cost_amount": 45.0,
                        "currency": "USD",
                    }
                ],
            }
        ]
    )
    trip, _, v1 = await _seed_trip_and_itinerary(db_session, settings, provider=provider)
    trip_service = TripService(
        session=db_session,
        agent=FakeAgent(turns=[]),
        settings=settings,
        editor_agent=ItineraryEditorAgent(provider),
    )

    state = await trip_service.send_message(
        trip.id,
        trip.guest_session_id,
        "Add an evening cruise to Day 2 of the itinerary",
        client_message_id=uuid.uuid4(),
    )
    assert state.active_proposal is not None
    assert state.active_proposal.status == ProposalStatus.PENDING
    assert state.active_proposal.base_itinerary_id == v1.id
    assert state.active_proposal.preview_diff.items[0].title == "Tokyo Bay Night Cruise"
    assert "Added an evening cruise on Day 2." in state.messages[-1].content
    assert "review" in state.messages[-1].content.lower()

    # Non-edit chat question in READY_FOR_RESEARCH still replies normally without creating proposal.
    state2 = await trip_service.send_message(
        trip.id,
        trip.guest_session_id,
        "What should I pack for Tokyo weather?",
        client_message_id=uuid.uuid4(),
    )
    assert state2.messages[-1].role == "assistant"
