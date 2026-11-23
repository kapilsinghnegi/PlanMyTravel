import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from planmytravel.models.trip import TripStatus
from planmytravel.schemas.itinerary import ItineraryEditProposalResponse
from planmytravel.schemas.requirements import QuestionField, TripRequirements


class CreateTripRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guest_session_id: uuid.UUID | None = None


class TripResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    guest_session_id: uuid.UUID
    status: TripStatus
    requirements: TripRequirements
    missing_required_fields: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None = None
    guest_session_expires_at: datetime


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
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
