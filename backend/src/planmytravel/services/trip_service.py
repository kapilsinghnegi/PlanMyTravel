from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    AIResponseValidationError,
    AppError,
    InvalidStateTransitionError,
    LLMProviderError,
    NotFoundError,
)
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.conversations import ConversationRepository
from planmytravel.repositories.itinerary import ItineraryProposalRepository, ItineraryRepository
from planmytravel.repositories.messages import MessageRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.itinerary import ItineraryEditProposalResponse
from planmytravel.schemas.requirements import RequirementsPatch, TripRequirements
from planmytravel.schemas.trip import (
    AINotice,
    CreateTripResponse,
    MessageResponse,
    MessagesResponse,
    NextQuestion,
    TripResponse,
    TripStateResponse,
)
from planmytravel.services import requirements as req_service
from planmytravel.services.access import ensure_guest_session_active, guest_session_expires_at

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


_ITINERARY_EDIT_RE = re.compile(
    r"\b("
    r"day\s*\d+|itinerary|schedule|activity|activities|relaxed|relax|"
    r"replace|swap|move|remove|delete|drop|add\s+(?:a|an|another|more|some)|"
    r"reschedule|reorder|cheaper|alternative|day[\s-]trip|excursion|"
    r"must[\s-]visit|restaurant|dining|reduce.*budget|accommodation\s+budget"
    r")\b",
    re.IGNORECASE,
)


def _is_itinerary_edit_intent(text: str) -> bool:
    return bool(_ITINERARY_EDIT_RE.search(text or ""))


class TripService:
    def __init__(
        self,
        session: AsyncSession,
        agent: TripAssistantAgent,
        settings: Settings,
        editor_agent: ItineraryEditorAgent | None = None,
    ) -> None:
        self.session = session
        self.agent = agent
        self.editor_agent = editor_agent
        self.settings = settings
        self.trips = TripRepository(session)
        self.conversations = ConversationRepository(session)
        self.messages = MessageRepository(session)
        self.itineraries = ItineraryRepository(session)
        self.proposals = ItineraryProposalRepository(session)
        self.ai_notice: AINotice | None = None
        self._active_proposal: ItineraryEditProposalResponse | None = None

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
        pending = await self.proposals.get_latest_pending(trip.id)
        if pending is not None:
            from planmytravel.services.itinerary_service import ItineraryService

            self._active_proposal = ItineraryService(
                self.session, self.settings, editor_agent=self.editor_agent
            )._proposal_to_response(pending)
        else:
            self._active_proposal = None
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
        self.ai_notice = None
        self._active_proposal = None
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

    async def send_message_stream(
        self,
        trip_id: uuid.UUID,
        guest_session_id: uuid.UUID,
        content: str,
        client_message_id: uuid.UUID | None,
    ) -> AsyncIterator[dict[str, Any]]:
        trip = await self.trips.get_for_guest(trip_id, guest_session_id, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        self.ai_notice = None
        self._active_proposal = None
        conversation = await self.conversations.get_by_trip_id(trip.id)
        if conversation is None:
            raise NotFoundError("Trip conversation not found")

        if client_message_id is not None:
            existing = await self.messages.get_by_client_message_id(
                conversation.id, client_message_id
            )
            if existing is not None:
                messages = await self.messages.list_by_conversation(conversation.id)
                last_assistant = next(
                    (m for m in reversed(messages) if m.role == MessageRole.ASSISTANT), None
                )
                state = self._state_response(trip, messages)
                assistant_id = last_assistant.id if last_assistant else uuid.uuid4()
                assistant_content = last_assistant.content if last_assistant else ""
                yield {
                    "event": "message.start",
                    "data": {"id": str(assistant_id), "role": "assistant"},
                }
                if assistant_content:
                    yield {
                        "event": "message.delta",
                        "data": {"delta": assistant_content},
                    }
                yield {
                    "event": "message.completed",
                    "data": {
                        "id": str(assistant_id),
                        "content": assistant_content,
                        "trip_state": state.model_dump(mode="json"),
                    },
                }
                return

        committed = False
        try:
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

            assistant_msg_id = uuid.uuid4()
            yield {
                "event": "message.start",
                "data": {"id": str(assistant_msg_id), "role": "assistant"},
            }

            chunks = re.findall(r"\S+\s*|\s+", assistant_text)
            for chunk in chunks:
                yield {
                    "event": "message.delta",
                    "data": {"delta": chunk},
                }
                await asyncio.sleep(0.015)

            assistant_msg = await self.messages.add(
                conversation_id=conversation.id,
                role=MessageRole.ASSISTANT,
                content=assistant_text,
            )
            await self.session.commit()
            committed = True
            await self.session.refresh(trip)
            messages = await self.messages.list_by_conversation(conversation.id)
            state_response = self._state_response(trip, messages, next_question=next_question)
            yield {
                "event": "message.completed",
                "data": {
                    "id": str(assistant_msg.id),
                    "content": assistant_text,
                    "trip_state": state_response.model_dump(mode="json"),
                },
            }
        except Exception as exc:
            if not committed:
                await self.session.rollback()
            logger.exception("Error during message streaming for trip %s", trip_id)
            code = getattr(exc, "public_code", "stream_error")
            msg = getattr(exc, "public_message", str(exc))
            yield {
                "event": "message.error",
                "data": {"error": msg, "code": code},
            }
        finally:
            if not committed:
                await self.session.rollback()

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

        # Trip Details edits are silent: they update canonical state without
        # injecting synthetic assistant messages into the conversation.
        if essential_changed:
            trip.confirmed_at = None
            trip.status = TripStatus.COLLECTING if missing else TripStatus.AWAITING_CONFIRMATION
        elif missing:
            trip.status = TripStatus.COLLECTING
        elif trip.status in {TripStatus.AWAITING_CONFIRMATION, TripStatus.COLLECTING_OPTIONAL}:
            pass
        elif trip.status in {TripStatus.CONFIRMED, TripStatus.READY_FOR_RESEARCH}:
            trip.status = TripStatus.READY_FOR_RESEARCH
            if trip.confirmed_at is None:
                trip.confirmed_at = _utcnow()
        else:
            trip.status = TripStatus.COLLECTING

        next_question = (
            req_service.next_question_for(missing[0])
            if missing and trip.status == TripStatus.COLLECTING
            else None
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

        if _is_itinerary_edit_intent(user_text):
            active_itinerary = await self.itineraries.get_active_for_trip(trip.id)
            if active_itinerary is not None:
                return await self._handle_itinerary_edit_turn(
                    trip=trip,
                    history=history,
                    user_text=user_text,
                )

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

    async def _handle_itinerary_edit_turn(
        self,
        *,
        trip: Trip,
        history: list[Message],
        user_text: str,
    ) -> tuple[str, NextQuestion | None]:
        from planmytravel.services.itinerary_service import ItineraryService

        itinerary_service = ItineraryService(
            self.session,
            self.settings,
            editor_agent=self.editor_agent,
        )
        history_payload = [{"role": m.role.value, "content": m.content} for m in history[-8:]]
        try:
            proposal = await itinerary_service.create_ai_proposal(
                trip.id,
                trip.guest_session_id,
                prompt=user_text,
                history=history_payload,
            )
            self._active_proposal = proposal
            days_note = (
                f"Affected: Day {', '.join(str(d) for d in proposal.affected_days)}."
                if proposal.affected_days
                else ""
            )
            conflict_note = (
                f" Note: {len(proposal.manual_conflicts)} manual edit protection(s) kept intact."
                if proposal.manual_conflicts
                else ""
            )
            return (
                f"{proposal.explanation}\n\n"
                f"{days_note}{conflict_note} Review the preview below and approve to apply "
                f"as a new itinerary version, or reject / ask me to revise it."
            ).strip(), None
        except InvalidStateTransitionError as exc:
            return exc.message, None
        except AIProviderNotConfiguredError as exc:
            self.ai_notice = AINotice(code=exc.code, message=exc.message)
            return (
                "I couldn't prepare itinerary edits because no AI provider key is configured.",
                None,
            )
        except (LLMProviderError, AIResponseValidationError) as exc:
            self.ai_notice = AINotice(
                code=getattr(exc, "public_code", "ai_provider_unavailable"),
                message=getattr(
                    exc,
                    "public_message",
                    "The AI assistant had trouble preparing that itinerary edit. Please try again.",
                ),
            )
            return (
                "I couldn't prepare a valid schedule change for that request—try rephrasing "
                "which day or activity you'd like adjusted.",
                None,
            )
        except AppError as exc:
            return f"Could not prepare itinerary changes: {exc.message}", None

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
        except AIProviderNotConfiguredError as exc:
            logger.info("Trip assistant AI provider is not configured")
            self.ai_notice = AINotice(code=exc.code, message=exc.message)
            return None, {}
        except LLMProviderError as exc:
            logger.warning("Trip assistant AI call failed; using deterministic fallback")
            self.ai_notice = AINotice(
                code=getattr(exc, "public_code", "ai_provider_unavailable"),
                message=getattr(
                    exc,
                    "public_message",
                    "The AI assistant is temporarily unavailable. Please try again shortly.",
                ),
            )
            return None, {}
        except AIResponseValidationError:
            logger.warning("Trip assistant AI response was invalid; using deterministic fallback")
            self.ai_notice = AINotice(
                code="ai_response_failed",
                message="The AI assistant returned an unexpected response. Please try again.",
            )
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
            ai_notice=self.ai_notice,
            active_proposal=self._active_proposal,
        )

    def _trip_response(self, trip: Trip) -> TripResponse:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        expires_at = guest_session_expires_at(trip, self.settings)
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
        ensure_guest_session_active(trip, self.settings)
