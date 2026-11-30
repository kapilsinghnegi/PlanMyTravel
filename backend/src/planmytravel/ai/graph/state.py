from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from planmytravel.schemas.evidence import EvidenceRef, EvidenceSource
from planmytravel.schemas.itinerary import ItineraryEditProposalResponse
from planmytravel.schemas.requirements import RequirementUpdate
from planmytravel.schemas.trip import AINotice, NextQuestion

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
    from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
    from planmytravel.core.auth import RequestIdentity
    from planmytravel.core.config import Settings
    from planmytravel.models.itinerary import Itinerary
    from planmytravel.models.research import ResearchResult
    from planmytravel.models.trip import Trip


class AssistantIntent(enum.StrEnum):
    GENERAL_CONVERSATION = "general_conversation"
    PREFERENCE_UPDATE = "preference_update"
    BUDGET_OR_STAY_UPDATE = "budget_or_stay_update"
    RESEARCH_REQUEST = "research_request"
    ATTRACTION_SELECTION = "attraction_selection"
    ITINERARY_GENERATION = "itinerary_generation"
    ITINERARY_MODIFICATION = "itinerary_modification"
    BUDGET_QUESTION = "budget_question"
    CLARIFICATION_NEEDED = "clarification_needed"
    UNSUPPORTED = "unsupported"


ResearchCategoryTarget = Literal[
    "full",
    "insights",
    "attractions",
    "accommodation",
    "transportation",
    "flights",
    "trains",
    "practical_info",
    "pricing",
]

AttractionStateTarget = Literal["must_visit", "selected", "excluded", "recommended"]


class ConversationalAnalysis(BaseModel):
    """Structured LLM output for intent classification and preference extraction."""

    model_config = ConfigDict(extra="forbid")

    intent: AssistantIntent
    requirements_patch: RequirementUpdate = Field(default_factory=RequirementUpdate)
    target_research_category: ResearchCategoryTarget | None = None
    attraction_name: str | None = Field(default=None, max_length=160)
    attraction_state: AttractionStateTarget | None = None
    clarification_question: str | None = Field(default=None, max_length=320)
    reply: str = Field(min_length=1, max_length=1200)


class TripGraphState(TypedDict, total=False):
    """Serializable LangGraph state persisted per trip and owner."""

    trip_id: str
    owner_scope: str
    thread_id: str
    trip_status: str
    user_message: str
    previous_assistant_message: str | None
    history: list[dict[str, str]]
    requirements: dict[str, Any]
    missing_required_fields: list[str]
    has_active_research: bool
    has_active_itinerary: bool
    intent: str
    extracted_patch: dict[str, Any]
    target_research_category: str | None
    attraction_name: str | None
    attraction_state: str | None
    clarification_question: str | None
    draft_reply: str
    action_kind: str
    operation_result: dict[str, Any]
    pending_confirmation: dict[str, Any] | None
    next_question: dict[str, Any] | None
    suggested_replies: list[str]
    final_response: str
    sources: list[dict[str, Any]]
    evidence_refs: list[dict[str, Any]]
    ai_notice: dict[str, str] | None
    error: str | None


@dataclass(slots=True)
class GraphRuntimeContext:
    """Non-serialized runtime dependencies passed via RunnableConfig['configurable']."""

    session: AsyncSession
    trip: Trip
    identity: RequestIdentity
    agent: TripAssistantAgent
    editor_agent: ItineraryEditorAgent | None
    settings: Settings
    previous_assistant: str | None = None
    active_research: ResearchResult | None = None
    active_itinerary: Itinerary | None = None
    active_proposal: ItineraryEditProposalResponse | None = None


@dataclass(slots=True)
class GraphTurnResult:
    """Typed output returned from LangGraph execution back to TripService."""

    assistant_text: str
    next_question: NextQuestion | None = None
    ai_notice: AINotice | None = None
    active_proposal: ItineraryEditProposalResponse | None = None
    suggested_replies: list[str] = field(default_factory=list)
    operation_result: dict[str, Any] = field(default_factory=dict)
    sources: list[EvidenceSource] = field(default_factory=list)
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
