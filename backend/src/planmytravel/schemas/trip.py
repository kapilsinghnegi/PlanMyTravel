import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from planmytravel.models.trip import TripLifecycleStatus, TripStatus
from planmytravel.schemas.evidence import EvidenceRef, EvidenceSource
from planmytravel.schemas.itinerary import ItineraryEditProposalResponse
from planmytravel.schemas.requirements import Budget, QuestionField, TravelDates, TripRequirements


class CreateTripRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TripLifecycleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lifecycle_status: TripLifecycleStatus


class TripResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_user_id: uuid.UUID | None = None
    guest_session_id: uuid.UUID | None = None
    ownership_mode: Literal["user", "guest"] = "guest"
    status: TripStatus
    lifecycle_status: TripLifecycleStatus = TripLifecycleStatus.ACTIVE
    display_name: str = "Untitled draft trip"
    requirements: TripRequirements
    missing_required_fields: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None = None
    guest_session_expires_at: datetime | None = None


class TripSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_user_id: uuid.UUID | None = None
    guest_session_id: uuid.UUID | None = None
    ownership_mode: Literal["user", "guest"] = "guest"
    display_name: str
    status: TripStatus
    lifecycle_status: TripLifecycleStatus
    departure_location: str | None = None
    destination: str | None = None
    travel_dates: TravelDates | None = None
    duration_days: int | None = None
    travellers: int | None = None
    budget: Budget | None = None
    destination_image_url: str | None = None
    has_research: bool = False
    has_itinerary: bool = False
    finalized_version_number: int | None = None
    created_at: datetime
    updated_at: datetime


class TripListResponse(BaseModel):
    trips: list[TripSummaryResponse] = Field(default_factory=list)
    total: int = 0
    active_count: int = 0
    older_count: int = 0


class DeleteTripResponse(BaseModel):
    deleted: bool = True
    trip_id: uuid.UUID


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    sources: list[EvidenceSource] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    created_at: datetime


class NextQuestion(BaseModel):
    field: QuestionField
    label: str
    question: str
    quick_replies: list[str] = Field(default_factory=list)
    type: Literal["text", "choice", "number"]


class AINotice(BaseModel):
    """A user-safe, non-fatal notice about the AI provider."""

    code: str
    message: str


class TripStateResponse(BaseModel):
    trip: TripResponse
    messages: list[MessageResponse]
    next_question: NextQuestion | None = None
    ai_notice: AINotice | None = None
    active_proposal: ItineraryEditProposalResponse | None = None
    suggested_replies: list[str] = Field(default_factory=list)


class MessagesResponse(BaseModel):
    messages: list[MessageResponse]


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=4000)
    client_message_id: uuid.UUID | None = None


class CreateTripResponse(BaseModel):
    trip: TripResponse
    conversation_id: uuid.UUID
    messages: list[MessageResponse] = Field(default_factory=list)
    next_question: NextQuestion | None = None
