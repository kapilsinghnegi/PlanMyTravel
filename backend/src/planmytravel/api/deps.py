from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.factory import build_llm_router
from planmytravel.ai.llm.router import LLMRouter
from planmytravel.core.config import Settings, get_settings
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    ConfigurationError,
    GuestSessionRequiredError,
)
from planmytravel.db.session import get_session
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.research_service import ResearchService
from planmytravel.services.trip_service import TripService


async def get_guest_session_id(
    x_guest_session_id: Annotated[str | None, Header(alias="X-Guest-Session-Id")] = None,
) -> uuid.UUID:
    if not x_guest_session_id:
        raise GuestSessionRequiredError("A guest session is required")
    try:
        return uuid.UUID(x_guest_session_id)
    except ValueError as exc:
        raise GuestSessionRequiredError("The guest session is invalid") from exc


@lru_cache
def get_llm_router() -> LLMRouter:
    return build_llm_router(get_settings())


def get_trip_agent() -> TripAssistantAgent:
    """Build the assistant with the shared router when AI is configured.

    A missing key is not fatal: the service records a user-safe notice and
    falls back to deterministic requirement questions so the conversation and
    trip state are preserved.
    """
    provider: LLMProvider | None
    try:
        provider = get_llm_router()
    except (AIProviderNotConfiguredError, ConfigurationError):
        provider = None
    return TripAssistantAgent(provider)


async def close_llm_router() -> None:
    if get_llm_router.cache_info().currsize:
        await get_llm_router().aclose()
        get_llm_router.cache_clear()


# Backwards-compatible alias for older imports.
close_groq_provider = close_llm_router


def get_itinerary_editor_agent() -> ItineraryEditorAgent:
    provider: LLMProvider | None
    try:
        provider = get_llm_router()
    except (AIProviderNotConfiguredError, ConfigurationError):
        provider = None
    return ItineraryEditorAgent(provider)


def get_trip_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    agent: Annotated[TripAssistantAgent, Depends(get_trip_agent)],
    editor_agent: Annotated[ItineraryEditorAgent, Depends(get_itinerary_editor_agent)],
) -> TripService:
    return TripService(session=session, agent=agent, settings=settings, editor_agent=editor_agent)


def get_research_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ResearchService:
    return ResearchService(session=session, settings=settings)


def get_itinerary_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    editor_agent: Annotated[ItineraryEditorAgent, Depends(get_itinerary_editor_agent)],
) -> ItineraryService:
    return ItineraryService(session=session, settings=settings, editor_agent=editor_agent)


GuestSessionId = Annotated[uuid.UUID, Depends(get_guest_session_id)]
TripServiceDep = Annotated[TripService, Depends(get_trip_service)]
ResearchServiceDep = Annotated[ResearchService, Depends(get_research_service)]
ItineraryServiceDep = Annotated[ItineraryService, Depends(get_itinerary_service)]
