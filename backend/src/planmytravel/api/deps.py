from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.trip_assistant import TripAssistantAgent
from planmytravel.ai.providers.groq import GroqProvider
from planmytravel.core.config import Settings, get_settings
from planmytravel.core.exceptions import GuestSessionRequiredError
from planmytravel.db.session import get_session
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
def get_groq_provider() -> GroqProvider:
    return GroqProvider(get_settings())


def get_trip_agent() -> TripAssistantAgent:
    return TripAssistantAgent(get_groq_provider())


async def close_groq_provider() -> None:
    if get_groq_provider.cache_info().currsize:
        await get_groq_provider().aclose()
        get_groq_provider.cache_clear()


def get_trip_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    agent: Annotated[TripAssistantAgent, Depends(get_trip_agent)],
) -> TripService:
    return TripService(session=session, agent=agent, settings=settings)


GuestSessionId = Annotated[uuid.UUID, Depends(get_guest_session_id)]
TripServiceDep = Annotated[TripService, Depends(get_trip_service)]
