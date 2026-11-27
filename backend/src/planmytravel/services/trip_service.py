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
from planmytravel.ai.graph import GraphRuntimeContext, run_conversational_turn
from planmytravel.core.auth import RequestIdentity, coerce_identity
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import SAFE_STREAM_ERROR_MESSAGE, AppError, NotFoundError
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.trip import Trip, TripLifecycleStatus, TripStatus
from planmytravel.repositories.conversations import ConversationRepository
from planmytravel.repositories.itinerary import ItineraryProposalRepository, ItineraryRepository
from planmytravel.repositories.messages import MessageRepository
from planmytravel.repositories.research import ResearchResultRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.itinerary import ItineraryEditProposalResponse
from planmytravel.schemas.requirements import RequirementsPatch, TripRequirements
from planmytravel.schemas.trip import (
    AINotice,
    CreateTripResponse,
    DeleteTripResponse,
    MessageResponse,
    MessagesResponse,
    NextQuestion,
    TripLifecycleUpdateRequest,
    TripListResponse,
    TripResponse,
    TripStateResponse,
    TripSummaryResponse,
)
from planmytravel.services import requirements as req_service
from planmytravel.services.access import ensure_guest_session_active, guest_session_expires_at

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _derive_trip_display_name(requirements: TripRequirements) -> str:
    dep = (requirements.departure_location or "").strip()
    dest = (requirements.destination or "").strip()
    if dep and dest:
        return f"{dep} to {dest}"
    if dest:
        return dest
    if dep:
        return f"Trip from {dep}"
    return "Untitled draft trip"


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
        self.research_results = ResearchResultRepository(session)
        self.ai_notice: AINotice | None = None
        self._active_proposal: ItineraryEditProposalResponse | None = None
        self._suggested_replies: list[str] = []

    async def create_trip(
        self,
        identity_or_guest_id: RequestIdentity | uuid.UUID | None = None,
    ) -> CreateTripResponse:
        requirements = TripRequirements()
        if isinstance(identity_or_guest_id, RequestIdentity):
            if identity_or_guest_id.is_authenticated and identity_or_guest_id.user_id is not None:
                trip = await self.trips.create(
                    owner_user_id=identity_or_guest_id.user_id,
                    requirements=requirements.model_dump(mode="json"),
                )
            else:
                trip = await self.trips.create(
                    guest_session_id=identity_or_guest_id.guest_session_id or uuid.uuid4(),
                    requirements=requirements.model_dump(mode="json"),
                )
        else:
            session_id = identity_or_guest_id or uuid.uuid4()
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

    async def list_trips(
        self,
        identity: RequestIdentity | uuid.UUID,
        *,
        lifecycle: Literal["all", "active", "older", "completed", "archived"] = "all",
        search: str | None = None,
        sort: Literal["updated_desc", "created_desc", "created_asc", "name_asc"] = "updated_desc",
        limit: int = 50,
        offset: int = 0,
    ) -> TripListResponse:
        resolved = coerce_identity(identity)
        raw_trips = await self.trips.list_for_identity(resolved)
        now = _utcnow()
        valid_trips = [
            trip
            for trip in raw_trips
            if trip.owner_user_id is not None
            or ((exp := guest_session_expires_at(trip, self.settings)) is not None and now <= exp)
        ]
        trip_ids = [trip.id for trip in valid_trips]
        research_summaries = await self.trips.get_research_summaries(trip_ids)
        itinerary_summaries = await self.trips.get_itinerary_summaries(trip_ids)

        active_count = 0
        older_count = 0
        all_summaries: list[TripSummaryResponse] = []
        search_norm = (search or "").strip().lower()

        for trip in valid_trips:
            lc = getattr(trip, "lifecycle_status", TripLifecycleStatus.ACTIVE)
            if lc == TripLifecycleStatus.ACTIVE:
                active_count += 1
            else:
                older_count += 1

            summary = self._trip_summary(
                trip,
                research_summaries=research_summaries,
                itinerary_summaries=itinerary_summaries,
            )

            if lifecycle == "active" and lc != TripLifecycleStatus.ACTIVE:
                continue
            if lifecycle == "older" and lc == TripLifecycleStatus.ACTIVE:
                continue
            if lifecycle == "completed" and lc != TripLifecycleStatus.COMPLETED:
                continue
            if lifecycle == "archived" and lc != TripLifecycleStatus.ARCHIVED:
                continue

            if search_norm:
                haystack = " ".join(
                    part
                    for part in (
                        summary.display_name,
                        summary.destination or "",
                        summary.departure_location or "",
                    )
                    if part
                ).lower()
                if search_norm not in haystack:
                    continue

            all_summaries.append(summary)

        def _sort_dt(value: datetime) -> datetime:
            return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

        if sort == "created_desc":
            all_summaries.sort(key=lambda t: _sort_dt(t.created_at), reverse=True)
        elif sort == "created_asc":
            all_summaries.sort(key=lambda t: _sort_dt(t.created_at))
        elif sort == "name_asc":
            all_summaries.sort(key=lambda t: t.display_name.lower())
        else:
            all_summaries.sort(key=lambda t: _sort_dt(t.updated_at), reverse=True)

        total = len(all_summaries)
        sliced = all_summaries[offset : offset + limit]
        return TripListResponse(
            trips=sliced,
            total=total,
            active_count=active_count,
            older_count=older_count,
        )

    async def update_lifecycle(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        payload: TripLifecycleUpdateRequest,
    ) -> TripSummaryResponse:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        trip.lifecycle_status = payload.lifecycle_status
        await self.session.commit()
        await self.session.refresh(trip)
        research_summaries = await self.trips.get_research_summaries([trip.id])
        itinerary_summaries = await self.trips.get_itinerary_summaries([trip.id])
        return self._trip_summary(
            trip,
            research_summaries=research_summaries,
            itinerary_summaries=itinerary_summaries,
        )

    async def delete_trip(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
    ) -> DeleteTripResponse:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        await self.trips.delete_trip(trip)
        await self.session.commit()
        return DeleteTripResponse(deleted=True, trip_id=trip_id)

    async def get_trip(
        self, trip_id: uuid.UUID, identity: RequestIdentity | uuid.UUID
    ) -> TripStateResponse:
        trip = await self.trips.get_for_identity(trip_id, identity)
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
        self, trip_id: uuid.UUID, identity: RequestIdentity | uuid.UUID
    ) -> MessagesResponse:
        trip = await self.trips.get_for_identity(trip_id, identity)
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
        identity: RequestIdentity | uuid.UUID,
        content: str,
        client_message_id: uuid.UUID | None,
    ) -> TripStateResponse:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        self.ai_notice = None
        self._active_proposal = None
        self._suggested_replies = []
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

        assistant_text, next_question = await self._process_turn(
            trip=trip,
            identity=coerce_identity(identity),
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
        identity: RequestIdentity | uuid.UUID,
        content: str,
        client_message_id: uuid.UUID | None,
    ) -> AsyncIterator[dict[str, Any]]:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
        if trip is None:
            raise NotFoundError("Trip not found")
        self._ensure_not_expired(trip)
        self.ai_notice = None
        self._active_proposal = None
        self._suggested_replies = []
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

            assistant_text, next_question = await self._process_turn(
                trip=trip,
                identity=coerce_identity(identity),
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
        except AppError as exc:
            if not committed:
                await self.session.rollback()
            logger.warning(
                "Application error during message streaming for trip %s: %s",
                trip_id,
                exc.code,
            )
            code = getattr(exc, "public_code", exc.code)
            msg = getattr(exc, "public_message", exc.message)
            yield {
                "event": "message.error",
                "data": {"error": msg, "code": code},
            }
        except Exception:
            if not committed:
                await self.session.rollback()
            logger.exception("Error during message streaming for trip %s", trip_id)
            yield {
                "event": "message.error",
                "data": {"error": SAFE_STREAM_ERROR_MESSAGE, "code": "stream_error"},
            }
        finally:
            if not committed:
                await self.session.rollback()

    async def patch_requirements(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        patch: RequirementsPatch,
    ) -> TripStateResponse:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=True)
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
        identity: RequestIdentity,
        history: list[Message],
        previous_assistant: str | None,
        user_text: str,
    ) -> tuple[str, NextQuestion | None]:
        active_research = await self.research_results.get_active_for_trip(trip.id)
        active_itinerary = await self.itineraries.get_active_for_trip(trip.id)
        runtime = GraphRuntimeContext(
            session=self.session,
            trip=trip,
            identity=identity,
            agent=self.agent,
            editor_agent=self.editor_agent,
            settings=self.settings,
            previous_assistant=previous_assistant,
            active_research=active_research,
            active_itinerary=active_itinerary,
        )
        result = await run_conversational_turn(
            runtime=runtime,
            history=history,
            user_text=user_text,
        )
        self.ai_notice = result.ai_notice
        self._active_proposal = result.active_proposal
        self._suggested_replies = result.suggested_replies
        return result.assistant_text, result.next_question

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
            suggested_replies=self._suggested_replies,
        )

    def _trip_response(self, trip: Trip) -> TripResponse:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        expires_at = guest_session_expires_at(trip, self.settings)
        lifecycle = getattr(trip, "lifecycle_status", TripLifecycleStatus.ACTIVE)
        ownership_mode = "user" if trip.owner_user_id is not None else "guest"
        return TripResponse(
            id=trip.id,
            owner_user_id=trip.owner_user_id,
            guest_session_id=trip.guest_session_id,
            ownership_mode=ownership_mode,
            status=trip.status,
            lifecycle_status=lifecycle,
            display_name=_derive_trip_display_name(requirements),
            requirements=requirements,
            missing_required_fields=req_service.missing_required_fields(requirements),
            created_at=trip.created_at,
            updated_at=trip.updated_at,
            confirmed_at=trip.confirmed_at,
            guest_session_expires_at=expires_at,
        )

    def _trip_summary(
        self,
        trip: Trip,
        *,
        research_summaries: dict[uuid.UUID, str | None],
        itinerary_summaries: dict[uuid.UUID, tuple[bool, int | None]],
    ) -> TripSummaryResponse:
        requirements = TripRequirements.model_validate(trip.requirements or {})
        has_research = trip.id in research_summaries
        destination_image_url = research_summaries.get(trip.id)
        has_itinerary, finalized_version = itinerary_summaries.get(trip.id, (False, None))
        lifecycle = getattr(trip, "lifecycle_status", TripLifecycleStatus.ACTIVE)
        ownership_mode = "user" if trip.owner_user_id is not None else "guest"
        return TripSummaryResponse(
            id=trip.id,
            owner_user_id=trip.owner_user_id,
            guest_session_id=trip.guest_session_id,
            ownership_mode=ownership_mode,
            display_name=_derive_trip_display_name(requirements),
            status=trip.status,
            lifecycle_status=lifecycle,
            departure_location=requirements.departure_location,
            destination=requirements.destination,
            travel_dates=requirements.travel_dates,
            duration_days=requirements.duration_days,
            travellers=requirements.travellers,
            budget=requirements.budget,
            destination_image_url=destination_image_url,
            has_research=has_research,
            has_itinerary=has_itinerary,
            finalized_version_number=finalized_version,
            created_at=trip.created_at,
            updated_at=trip.updated_at,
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
