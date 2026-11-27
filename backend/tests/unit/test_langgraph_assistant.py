from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
from planmytravel.ai.graph.checkpointer import (
    SQLAlchemyCheckpointSaver,
    build_owner_scope,
    build_trip_thread_id,
)
from planmytravel.ai.graph.classifier import deterministic_classify_and_extract
from planmytravel.ai.graph.state import AssistantIntent
from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.models.checkpoint import LangGraphCheckpoint
from planmytravel.models.research import (
    ResearchJob,
    ResearchJobStatus,
    ResearchResult,
    ResearchRunType,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.schemas.requirements import (
    Budget,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.services.research_freshness import build_all_category_snapshots
from planmytravel.services.research_service import ResearchService
from planmytravel.services.trip_service import TripService


class StubStructuredLLM:
    """Test LLMProvider returning queued structured JSON payloads or raising errors."""

    name = "stub-llm"
    model = "stub-model"

    def __init__(
        self,
        responses: list[dict[str, Any]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.responses = list(responses or [])
        self.error = error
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
                "messages": messages,
                "schema_name": schema_name,
                "operation": operation,
            }
        )
        if self.error is not None:
            raise self.error
        payload = self.responses.pop(0) if self.responses else {}
        return LLMCompletion(
            data=payload,
            provider=self.name,
            model=self.model,
        )

    async def stream_text(self, **kwargs: Any):  # pragma: no cover - not used here
        if False:
            yield ""

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


def _base_requirements() -> TripRequirements:
    return TripRequirements(
        destination="Jaipur",
        duration_days=4,
        duration_nights=3,
        travel_dates=TravelDates(precision=TravelDatePrecision.MONTH, month=12, year=2026),
        departure_location="Delhi",
        travellers=2,
        rooms=1,
        budget=Budget(amount=50_000, currency="INR"),
    )


async def _seed_ready_trip(
    db_session: AsyncSession,
    settings: Settings,
    provider: StubStructuredLLM | None,
    *,
    status: TripStatus = TripStatus.READY_FOR_RESEARCH,
    with_research: bool = False,
) -> tuple[TripService, Trip, RequestIdentity]:
    agent = TripAssistantAgent(provider)  # type: ignore[arg-type]
    service = TripService(session=db_session, agent=agent, settings=settings)
    user = User(
        auth_subject=f"sub-{uuid.uuid4()}",
        email="traveler@example.com",
        name="Traveler",
    )
    db_session.add(user)
    await db_session.flush()
    identity = RequestIdentity.for_user(user)
    created = await service.create_trip(identity)
    trip = await db_session.get(Trip, created.trip.id)
    assert trip is not None
    req = _base_requirements()
    trip.status = status
    trip.confirmed_at = datetime.now(UTC) if status != TripStatus.COLLECTING else None
    trip.requirements = req.model_dump(mode="json")

    if with_research:
        job = ResearchJob(
            trip_id=trip.id,
            status=ResearchJobStatus.COMPLETED,
            run_type=ResearchRunType.FULL,
            requirements_snapshot=req.model_dump(mode="json"),
        )
        db_session.add(job)
        await db_session.flush()
        result = ResearchResult(
            trip_id=trip.id,
            job_id=job.id,
            is_active=True,
            schema_version="2.0",
            requirements_snapshot=req.model_dump(mode="json"),
            result={
                "schema_version": "2.0",
                "destination": "Jaipur",
                "overview": "Royal city in Rajasthan.",
                "category_snapshots": build_all_category_snapshots(req),
                "category_statuses": [
                    {"category": "insights", "status": "completed"},
                    {"category": "attractions", "status": "completed"},
                    {"category": "accommodation", "status": "completed"},
                    {"category": "transportation", "status": "completed"},
                    {"category": "practical_info", "status": "completed"},
                    {"category": "pricing", "status": "completed"},
                ],
                "attractions": [
                    {
                        "id": "attr-amber",
                        "name": "Amber Fort",
                        "category": "fort",
                        "description": "Hilltop fort overlooking Maota Lake.",
                    }
                ],
                "transportation": {"overview": "Auto-rickshaws and taxis are readily available."},
                "accommodation": {
                    "overview": "Heritage havelis and boutique hotels across Jaipur."
                },
                "practical_info": {},
                "budget": {
                    "currency": "INR",
                    "total_estimate": 45000,
                    "per_person_estimate": 22500,
                    "breakdown": [],
                },
            },
        )
        db_session.add(result)

    await db_session.commit()
    return service, trip, identity


@pytest.mark.parametrize(
    ("message", "expected_intent", "field", "expected_substring"),
    [
        (
            "I'd prefer a more relaxed trip.",
            AssistantIntent.PREFERENCE_UPDATE,
            "travel_style",
            "relaxed",
        ),
        (
            "I don't like crowded tourist attractions.",
            AssistantIntent.PREFERENCE_UPDATE,
            "special_requirements",
            "crowded",
        ),
        (
            "Can we focus more on history and architecture?",
            AssistantIntent.PREFERENCE_UPDATE,
            "interests",
            "history",
        ),
        (
            "Let's reduce the hotel budget.",
            AssistantIntent.BUDGET_OR_STAY_UPDATE,
            "accommodation_preference",
            "budget-friendly",
        ),
        (
            "I prefer hotels near the city centre.",
            AssistantIntent.BUDGET_OR_STAY_UPDATE,
            "accommodation_preference",
            "city centre",
        ),
        (
            "I want fewer activities each day.",
            AssistantIntent.PREFERENCE_UPDATE,
            "special_requirements",
            "fewer activities",
        ),
        (
            "Can we avoid travelling long distances between attractions?",
            AssistantIntent.PREFERENCE_UPDATE,
            "special_requirements",
            "distance",
        ),
    ],
)
def test_natural_language_preference_extraction_examples(
    message: str,
    expected_intent: AssistantIntent,
    field: str,
    expected_substring: str,
) -> None:
    analysis = deterministic_classify_and_extract(
        message,
        current=_base_requirements(),
        has_active_research=True,
        has_active_itinerary=False,
    )
    assert analysis.intent is expected_intent
    value = getattr(analysis.requirements_patch, field)
    serialized = " ".join(value).lower() if isinstance(value, list) else str(value).lower()
    assert expected_substring in serialized


async def test_preference_update_persists_and_invalidates_only_affected_categories(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    llm = StubStructuredLLM(
        responses=[
            {
                "intent": "budget_or_stay_update",
                "requirements_patch": {"accommodation_preference": "city centre, budget-friendly"},
                "target_research_category": None,
                "attraction_name": None,
                "attraction_state": None,
                "clarification_question": None,
                "reply": "I'll update your hotel preference.",
            }
        ]
    )
    service, trip, identity = await _seed_ready_trip(db_session, settings, llm, with_research=True)

    state = await service.send_message(
        trip.id,
        identity,
        "I prefer cheaper hotels near the city centre",
        None,
    )

    assert state.trip.requirements.accommodation_preference == "city centre, budget-friendly"
    last_msg = state.messages[-1].content.lower()
    assert "accommodation preference" in last_msg
    assert "outdated" in last_msg
    assert "accommodation" in last_msg

    research_latest = await ResearchService(db_session, settings).latest(trip.id, identity)
    assert "accommodation" in research_latest.outdated_categories
    assert "pricing" in research_latest.outdated_categories
    assert "transportation" not in research_latest.outdated_categories
    assert "attractions" not in research_latest.outdated_categories


async def test_preference_change_vs_explicit_research_request(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    llm = StubStructuredLLM(
        responses=[
            {
                "intent": "budget_or_stay_update",
                "requirements_patch": {"accommodation_preference": "budget-friendly"},
                "target_research_category": None,
                "attraction_name": None,
                "attraction_state": None,
                "clarification_question": None,
                "reply": "I'll save that preference.",
            },
            {
                "intent": "research_request",
                "requirements_patch": {},
                "target_research_category": "accommodation",
                "attraction_name": None,
                "attraction_state": None,
                "clarification_question": None,
                "reply": "Searching accommodation now.",
            },
        ]
    )
    service, trip, identity = await _seed_ready_trip(db_session, settings, llm, with_research=True)

    pref_res = await service.send_message(trip.id, identity, "I prefer cheaper hotels", None)
    assert pref_res.trip.requirements.accommodation_preference == "budget-friendly"

    jobs_after_pref = (
        (await db_session.execute(select(ResearchJob).where(ResearchJob.trip_id == trip.id)))
        .scalars()
        .all()
    )
    assert len(jobs_after_pref) == 1  # Still only the seeded completed job

    action_res = await service.send_message(trip.id, identity, "Find cheaper hotels now", None)
    assert (
        "started refreshing your accommodation research" in action_res.messages[-1].content.lower()
    )

    jobs_after_action = (
        (await db_session.execute(select(ResearchJob).where(ResearchJob.trip_id == trip.id)))
        .scalars()
        .all()
    )
    assert len(jobs_after_action) == 2
    retry_job = next(j for j in jobs_after_action if j.run_type == ResearchRunType.CATEGORY_RETRY)
    assert retry_job.target_category == "accommodation"


async def test_ambiguous_request_and_repeated_message_avoid_generic_loop(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    llm = StubStructuredLLM(
        responses=[
            {
                "intent": "clarification_needed",
                "requirements_patch": {},
                "clarification_question": (
                    "Would you like me to lower your overall trip budget or look for "
                    "budget-friendly hotels?"
                ),
                "reply": (
                    "Would you like me to lower your overall trip budget or look for "
                    "budget-friendly hotels?"
                ),
            },
            {
                "intent": "clarification_needed",
                "requirements_patch": {},
                "clarification_question": None,
                "reply": (
                    "Would you like me to lower your overall trip budget or look for "
                    "budget-friendly hotels?"
                ),
            },
        ]
    )
    service, trip, identity = await _seed_ready_trip(db_session, settings, llm)

    first = await service.send_message(trip.id, identity, "make it cheaper", None)
    assert "overall trip budget" in first.messages[-1].content
    assert "budget-friendly hotels" in first.messages[-1].content

    second = await service.send_message(trip.id, identity, "change something", None)
    assert second.messages[-1].content != first.messages[-1].content


async def test_llm_failure_uses_safe_notice_and_never_claims_unpersisted_changes(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    failing_llm = StubStructuredLLM(
        error=LLMProviderFailure(
            "Rate limited",
            provider="groq",
            model="gpt-oss",
            category=LLMErrorCategory.RATE_LIMIT_RPM,
        )
    )
    service, trip, identity = await _seed_ready_trip(db_session, settings, failing_llm)

    res = await service.send_message(
        trip.id,
        identity,
        "Can you recommend hidden cafes in Jaipur?",
        None,
    )
    assert res.ai_notice is not None
    assert res.trip.requirements == _base_requirements()


async def test_checkpoint_persistence_resumption_and_owner_isolation(
    db_session: AsyncSession,
    settings: Settings,
) -> None:
    llm = StubStructuredLLM(
        responses=[
            {
                "intent": "research_request",
                "requirements_patch": {},
                "target_research_category": "accommodation",
                "reply": "Should I confirm your trip details and start research?",
            }
        ]
    )
    service, trip, owner_identity = await _seed_ready_trip(
        db_session, settings, llm, status=TripStatus.AWAITING_CONFIRMATION
    )

    # First turn asks for confirmation before research and checkpoints pending_confirmation
    ask = await service.send_message(trip.id, owner_identity, "Find hotels now", None)
    assert "confirm these trip details" in ask.messages[-1].content.lower()

    saver = SQLAlchemyCheckpointSaver(db_session)
    owner_scope = build_owner_scope(owner_identity)
    thread_id = build_trip_thread_id(trip.id, owner_identity)
    cp = await saver.aget_tuple(
        {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
                "trip_id": str(trip.id),
                "owner_scope": owner_scope,
            }
        }
    )
    assert cp is not None
    assert cp.checkpoint["channel_values"]["pending_confirmation"] == {
        "kind": "confirm_research",
        "category": "accommodation",
    }

    # Confirming in the next turn resumes checkpoint state and triggers research
    confirmed = await service.send_message(trip.id, owner_identity, "Yes, go ahead", None)
    assert confirmed.trip.status == TripStatus.READY_FOR_RESEARCH
    assert "started" in confirmed.messages[-1].content.lower()

    # Cross-user and guest isolation: another user or guest cannot access this checkpoint
    other_guest = RequestIdentity.for_guest(uuid.uuid4())
    with pytest.raises(PermissionError):
        await saver.aget_tuple(
            {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": "",
                    "trip_id": str(trip.id),
                    "owner_scope": build_owner_scope(other_guest),
                }
            }
        )

    rows = (
        (
            await db_session.execute(
                select(LangGraphCheckpoint).where(LangGraphCheckpoint.trip_id == trip.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) >= 2
    assert all("groq_api_key" not in str(row.checkpoint) for row in rows)
