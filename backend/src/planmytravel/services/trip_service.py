from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    AIResponseValidationError,
    GuestSessionExpiredError,
    LLMProviderError,
    NotFoundError,
)
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.conversations import ConversationRepository
from planmytravel.repositories.messages import MessageRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.requirements import RequirementsPatch, TripRequirements
from planmytravel.schemas.trip import (
    CreateTripResponse,
    MessageResponse,
    MessagesResponse,
    NextQuestion,
    TripResponse,
    TripStateResponse,
)
from planmytravel.services import requirements as req_service

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class TripService:
    def __init__(
        self,
        session: AsyncSession,
        agent: TripAssistantAgent,
        settings: Settings,
    ) -> None:
        self.session = session
        self.agent = agent
        self.settings = settings
        self.trips = TripRepository(session)
        self.conversations = ConversationRepository(session)
        self.messages = MessageRepository(session)

    async def create_trip(self, guest_session_id: uuid.UUID | None) -> CreateTripResponse:
        session_id = guest_session_id or uuid.uuid4()
        requirements = TripRequirements()
        trip = await self.trips.create(
            guest_session_id=session_id,
            requirements=requirements.model_dump(mode="json"),
        )
        conversation = await self.conversations.create(trip_id=trip.id)
        await self.session.commit()
        await self.session.refresh(trip)
        return CreateTripResponse(
            trip=self._trip_response(trip),
            conversation_id=conversation.id,
            messages=[],
            next_question=None,
        )

    async def get_trip(self, trip_id: uuid.UUID, guest_session_id: uuid.UUID) -> TripStateResponse:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        conversation = await self.conversations.get_by_trip_id(trip.id)
        if conversation is None:
            raise NotFoundError("Trip conversation not found")
        messages = await self.messages.list_by_conversation(conversation.id)
        return self._state_response(trip, messages)

    async def get_messages(
        self, trip_id: uuid.UUID, guest_session_id: uuid.UUID
    ) -> MessagesResponse:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        conversation = await self.conversations.get_by_trip_id(trip.id)
        if conversation is None:
            raise NotFoundError("Trip conversation not found")
        messages = await self.messages.list_by_conversation(conversation.id)
        return MessagesResponse(messages=[self._message_response(m) for m in messages])

    async def send_message(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        content: str,
        client_message_id: uuid.UUID | None,
    ) -> TripStateResponse:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        conversation = await self.conversations.get_by_trip_id(trip.id)
        if conversation is None:
            raise NotFoundError("Trip conversation not found")

        if client_message_id is not None:
            existing = await self.messages.get_by_client_message_id(
                conversation.id, client_message_id
            )
            if existing is not None:
                messages = await self.messages.list_by_conversation(conversation.id)
                return self._state_response(trip, messages)

        await self.messages.add(
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content=content.strip(),
            client_message_id=client_message_id,
        )
        history = await self.messages.list_by_conversation(conversation.id)
        previous_assistant = next(
            (
                message.content
                for message in reversed(history[:-1])
                if message.role == MessageRole.ASSISTANT
            ),
            None,
        )

        current = TripRequirements.model_validate(trip.requirements or {})
        missing = req_service.missing_required_fields(current)
        assistant_text, next_question = await self._process_turn(
            trip=trip,
            current=current,
            missing=missing,
            history=history,
            previous_assistant=previous_assistant,
            user_text=content,
        )

        await self.messages.add(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=assistant_text,
        )
        await self.session.commit()
        await self.session.refresh(trip)
        messages = await self.messages.list_by_conversation(conversation.id)
        return self._state_response(trip, messages, next_question=next_question)

    async def patch_requirements(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        patch: RequirementsPatch,
    ) -> TripStateResponse:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        conversation = await self.conversations.get_by_trip_id(trip.id)
        if conversation is None:
            raise NotFoundError("Trip conversation not found")

        current = TripRequirements.model_validate(trip.requirements or {})
        updated = req_service.apply_patch(current, patch)
        trip.requirements = updated.model_dump(mode="json")

        essential_changed = req_service.essential_fields_changed(current, updated)
        missing = req_service.missing_required_fields(updated)

        if essential_changed:
            trip.confirmed_at = None
            if missing:
                trip.status = TripStatus.COLLECTING
                assistant_text = req_service.build_collection_reply(
                    missing[0],
                    intro="Thanks — I've updated your Trip Details.",
                )
                next_question: NextQuestion | None = req_service.next_question_for(missing[0])
            else:
                trip.status = TripStatus.AWAITING_CONFIRMATION
                assistant_text = req_service.build_review_message(
                    updated,
                    intro="Thanks — I've updated your Trip Details. Here's the revised plan:",
                )
                next_question = None
        elif missing:
            trip.status = TripStatus.COLLECTING
            assistant_text = req_service.build_collection_reply(
                missing[0],
                intro="Thanks — I've updated your Trip Details.",
            )
            next_question = req_service.next_question_for(missing[0])
        elif trip.status == TripStatus.AWAITING_CONFIRMATION:
            assistant_text = req_service.build_optional_saved_awaiting_message()
            next_question = None
        elif trip.status == TripStatus.COLLECTING_OPTIONAL:
            assistant_text = req_service.build_optional_saved_message()
            next_question = None
        elif trip.status in {TripStatus.CONFIRMED, TripStatus.READY_FOR_RESEARCH}:
            trip.status = TripStatus.READY_FOR_RESEARCH
            if trip.confirmed_at is None:
                trip.confirmed_at = _utcnow()
            assistant_text = req_service.build_optional_saved_ready_message()
            next_question = None
        else:
            trip.status = TripStatus.COLLECTING
            assistant_text = "Thanks — I've updated your Trip Details."
            next_question = None

        await self.messages.add(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=assistant_text,
        )
        await self.session.commit()
        await self.session.refresh(trip)
        messages = await self.messages.list_by_conversation(conversation.id)
        return self._state_response(trip, messages, next_question=next_question)

    async def _process_turn(
        self,
        *,
        trip: Trip,
        current: TripRequirements,
        missing: list[str],
        history: list[Message],
        previous_assistant: str | None,
        user_text: str,
    ) -> tuple[str, NextQuestion | None]:
        if trip.status == TripStatus.AWAITING_CONFIRMATION:
            return await self._handle_confirmation(
                trip, current, history, previous_assistant, user_text
            )
        if trip.status == TripStatus.COLLECTING_OPTIONAL:
            return await self._handle_optional(
                trip, current, history, previous_assistant, user_text
            )
        if trip.status in {TripStatus.CONFIRMED, TripStatus.READY_FOR_RESEARCH}:
            return await self._handle_ready(trip, current, history, previous_assistant, user_text)
        return await self._handle_collecting(
            trip, current, history, previous_assistant, user_text, missing
        )

    async def _handle_collecting(
        self,
        trip: Trip,
        current: TripRequirements,
        history: list[Message],
        previous_assistant: str | None,
        user_text: str,
        missing: list[str],
    ) -> tuple[str, NextQuestion | None]:
        turn, updates = await self._interpret_safely(current, missing, history, phase="required")
        merged = req_service.merge_requirements(current, updates) if updates else current
        trip.requirements = merged.model_dump(mode="json")
        remaining = req_service.missing_required_fields(merged)

        if not remaining:
            trip.status = TripStatus.AWAITING_CONFIRMATION
            return (
                req_service.build_review_message(
                    merged,
                    intro=(
                        "Thanks — I have everything I need for now. "
                        "Here's what I have for your trip:"
                    ),
                ),
                None,
            )

        trip.status = TripStatus.COLLECTING
        expected = remaining[0]
        reply = turn.reply if turn else ""
        if (
            not reply
            or turn is None
            or turn.question_field != expected
            or req_service.is_repetitive(reply, previous_assistant)
        ):
            reply = req_service.build_collection_reply(expected, updates)
        return reply, req_service.next_question_for(expected)

    async def _handle_confirmation(
        self,
        trip: Trip,
        current: TripRequirements,
        history: list[Message],
        previous_assistant: str | None,
        user_text: str,
    ) -> tuple[str, NextQuestion | None]:
        if req_service.is_start_research(user_text):
            if req_service.is_complete(current):
                trip.status = TripStatus.READY_FOR_RESEARCH
                trip.confirmed_at = _utcnow()
                return req_service.build_research_ready_message(), None
            first_missing = req_service.missing_required_fields(current)[0]
            trip.status = TripStatus.COLLECTING
            return (
                req_service.build_collection_reply(
                    first_missing,
                    intro="I still need a few details before research can start.",
                ),
                req_service.next_question_for(first_missing),
            )

        if req_service.is_explicit_confirmation(user_text):
            if req_service.is_complete(current):
                trip.status = TripStatus.COLLECTING_OPTIONAL
                trip.confirmed_at = _utcnow()
                return req_service.build_optional_invitation_message(), None
            # Confirmation is never accepted while required details are missing.
            first_missing = req_service.missing_required_fields(current)[0]
            trip.status = TripStatus.COLLECTING
            return (
                req_service.build_collection_reply(
                    first_missing,
                    intro="I still need a couple of details before I can confirm.",
                ),
                req_service.next_question_for(first_missing),
            )

        if req_service.is_rejection(user_text):
            return req_service.build_change_prompt(), None

        if req_service.is_acknowledgement(user_text):
            ack = req_service.build_awaiting_ack_message()
            if req_service.is_repetitive(ack, previous_assistant):
                ack = req_service.build_awaiting_ack_followup()
            return ack, None

        turn, updates = await self._interpret_safely(current, [], history, phase="required")
        updates = req_service.apply_explicit_none_intents(user_text, updates)
        merged = req_service.merge_requirements(current, updates) if updates else current
        changed = req_service.diff_requirements(current, merged)

        if changed:
            trip.requirements = merged.model_dump(mode="json")

            if not req_service.essential_fields_changed(current, merged):
                # Optional preferences never invalidate the essential confirmation.
                trip.status = TripStatus.AWAITING_CONFIRMATION
                trip.confirmed_at = None
                return req_service.build_optional_saved_awaiting_message(), None

            trip.confirmed_at = None
            missing = req_service.missing_required_fields(merged)
            if missing:
                trip.status = TripStatus.COLLECTING
                return (
                    req_service.build_collection_reply(missing[0], updates),
                    req_service.next_question_for(missing[0]),
                )

            trip.status = TripStatus.AWAITING_CONFIRMATION
            return (
                req_service.build_review_message(
                    merged,
                    intro="Thanks — I've updated those details. Here's the revised plan:",
                ),
                None,
            )

        if req_service.is_no_special_requirements(user_text):
            ack = req_service.build_awaiting_ack_message()
            if req_service.is_repetitive(ack, previous_assistant):
                ack = req_service.build_awaiting_ack_followup()
            return ack, None
        if req_service.requests_change(user_text):
            return req_service.build_change_prompt(), None
        missing = req_service.missing_required_fields(current)
        if missing:
            trip.status = TripStatus.COLLECTING
            return (
                req_service.build_clarification_message(missing[0]),
                req_service.next_question_for(missing[0]),
            )
        reply = turn.reply if turn else ""
        if not reply or req_service.is_repetitive(reply, previous_assistant):
            reply = req_service.build_awaiting_ack_message()
            if req_service.is_repetitive(reply, previous_assistant):
                reply = req_service.build_awaiting_ack_followup()
        return reply, None

    async def _handle_optional(
        self,
        trip: Trip,
        current: TripRequirements,
        history: list[Message],
        previous_assistant: str | None,
        user_text: str,
    ) -> tuple[str, NextQuestion | None]:
        if req_service.is_start_research(user_text):
            trip.status = TripStatus.READY_FOR_RESEARCH
            trip.confirmed_at = trip.confirmed_at or _utcnow()
            return req_service.build_research_ready_message(), None

        if req_service.is_skip_preferences(user_text):
            trip.status = TripStatus.READY_FOR_RESEARCH
            trip.confirmed_at = trip.confirmed_at or _utcnow()
            return req_service.build_skipped_preferences_message(), None

        if req_service.is_acknowledgement(user_text):
            ack = req_service.build_optional_ack_message()
            if req_service.is_repetitive(ack, previous_assistant):
                ack = req_service.build_optional_ack_followup()
            return ack, None

        if req_service.is_no_special_requirements(user_text) and current.special_requirements == []:
            ack = req_service.build_optional_ack_message()
            if req_service.is_repetitive(ack, previous_assistant):
                ack = req_service.build_optional_ack_followup()
            return ack, None

        turn, updates = await self._interpret_safely(current, [], history, phase="optional")
        updates = req_service.apply_explicit_none_intents(user_text, updates)
        merged = req_service.merge_requirements(current, updates) if updates else current
        changed = req_service.diff_requirements(current, merged)

        if changed:
            trip.requirements = merged.model_dump(mode="json")

            if req_service.essential_fields_changed(current, merged):
                trip.confirmed_at = None
                missing = req_service.missing_required_fields(merged)
                if missing:
                    trip.status = TripStatus.COLLECTING
                    return (
                        req_service.build_collection_reply(missing[0], updates),
                        req_service.next_question_for(missing[0]),
                    )
                trip.status = TripStatus.AWAITING_CONFIRMATION
                return (
                    req_service.build_review_message(
                        merged,
                        intro=(
                            "Thanks — that changes your essential details, "
                            "so I've reopened them for review:"
                        ),
                    ),
                    None,
                )

            trip.status = TripStatus.COLLECTING_OPTIONAL
            return req_service.build_optional_saved_message(changed), None

        if req_service.requests_change(user_text):
            return req_service.build_change_prompt(), None

        reply = turn.reply if turn else ""
        if not reply or req_service.is_repetitive(reply, previous_assistant):
            reply = req_service.build_optional_prompt()
        return reply, None

    async def _handle_ready(
        self,
        trip: Trip,
        current: TripRequirements,
        history: list[Message],
        previous_assistant: str | None,
        user_text: str,
    ) -> tuple[str, NextQuestion | None]:
        if req_service.is_start_research(user_text):
            return req_service.build_ready_state_message(), None

        if req_service.is_skip_preferences(user_text):
            return req_service.build_ready_state_message(), None

        if req_service.is_acknowledgement(user_text):
            return req_service.build_ready_ack_message(), None

        if req_service.is_no_special_requirements(user_text) and current.special_requirements == []:
            return req_service.build_ready_ack_message(), None

        turn, updates = await self._interpret_safely(current, [], history, phase="optional")
        updates = req_service.apply_explicit_none_intents(user_text, updates)
        merged = req_service.merge_requirements(current, updates) if updates else current
        changed = req_service.diff_requirements(current, merged)

        if changed:
            trip.requirements = merged.model_dump(mode="json")

            if req_service.essential_fields_changed(current, merged):
                trip.confirmed_at = None
                missing = req_service.missing_required_fields(merged)
                if missing:
                    trip.status = TripStatus.COLLECTING
                    return (
                        req_service.build_collection_reply(missing[0], updates),
                        req_service.next_question_for(missing[0]),
                    )
                trip.status = TripStatus.AWAITING_CONFIRMATION
                return (
                    req_service.build_review_message(
                        merged,
                        intro=(
                            "Thanks — that changes your confirmed details, "
                            "so I've reopened them for review:"
                        ),
                    ),
                    None,
                )

            # Optional-only changes keep the essential confirmation intact.
            trip.status = TripStatus.READY_FOR_RESEARCH
            if trip.confirmed_at is None:
                trip.confirmed_at = _utcnow()
            return req_service.build_optional_saved_ready_message(), None

        if req_service.is_rejection(user_text) or req_service.requests_change(user_text):
            return req_service.build_change_prompt(), None
        reply = turn.reply if turn else ""
        if not reply or req_service.is_repetitive(reply, previous_assistant):
            reply = req_service.build_ready_state_message()
        return reply, None

    async def _interpret_safely(
        self,
        current: TripRequirements,
        missing: list[str],
        history: list[Message],
        *,
        phase: Literal["required", "optional"] = "required",
    ):
        history_payload = [
            {"role": message.role.value, "content": message.content} for message in history
        ]
        try:
            turn = await self.agent.interpret(
                requirements=current,
                missing_fields=missing,
                history=history_payload,
                phase=phase,
            )
            updates = req_service.normalize_update(turn.requirements)
            return turn, updates
        except (LLMProviderError, AIResponseValidationError):
            logger.warning("Trip assistant AI call failed; using deterministic fallback")
            return None, {}

    def _state_response(
        self,
        trip: Trip,
        messages: list[Message],
        *,
        next_question: NextQuestion | None = None,
    ) -> TripStateResponse:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        missing = req_service.missing_required_fields(requirements)
        if next_question is None and trip.status == TripStatus.COLLECTING and missing:
            next_question = req_service.next_question_for(missing[0])
        return TripStateResponse(
            trip=self._trip_response(trip),
            messages=[self._message_response(message) for message in messages],
            next_question=next_question,
        )

    def _trip_response(self, trip: Trip) -> TripResponse:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        expires_at = _as_aware(trip.created_at) + timedelta(
            days=self.settings.guest_session_expire_days
        )
        return TripResponse(
            id=trip.id,
            guest_session_id=trip.guest_session_id,
            status=trip.status,
            requirements=requirements,
            missing_required_fields=req_service.missing_required_fields(requirements),
            created_at=trip.created_at,
            updated_at=trip.updated_at,
            confirmed_at=trip.confirmed_at,
            guest_session_expires_at=expires_at,
        )

    def _message_response(self, message: Message) -> MessageResponse:
        return MessageResponse(
            id=message.id,
            role=message.role.value,
            content=message.content,
            created_at=message.created_at,
        )

    def _ensure_not_expired(self, trip: Trip) -> None:
        expires_at = _as_aware(trip.created_at) + timedelta(
            days=self.settings.guest_session_expire_days
        )
        if _utcnow() > expires_at:
            raise GuestSessionExpiredError("This guest session has expired")
