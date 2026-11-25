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
from planmytravel.core.auth import NeonJWTVerifier, RequestIdentity
from planmytravel.core.config import Settings, get_settings
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    AuthenticationRequiredError,
    ConfigurationError,
    GuestSessionRequiredError,
    InvalidTokenError,
)
from planmytravel.db.session import get_session
from planmytravel.models.user import User
from planmytravel.repositories.users import UserRepository
from planmytravel.services.auth_service import AuthService
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.research_service import ResearchService
from planmytravel.services.trip_service import TripService


@lru_cache
def get_jwt_verifier() -> NeonJWTVerifier:
    return NeonJWTVerifier(get_settings())


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    stripped = authorization.strip()
    if not stripped:
        raise InvalidTokenError("Invalid Authorization header")
    scheme, _, token = stripped.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise InvalidTokenError("Authorization header must use Bearer token")
    return token.strip()


def parse_optional_guest_session_id(raw: str | None) -> uuid.UUID | None:
    if not raw or not raw.strip():
        return None
    try:
        return uuid.UUID(raw.strip())
    except ValueError as exc:
        raise GuestSessionRequiredError("The guest session is invalid") from exc


async def get_guest_session_id(
    x_guest_session_id: Annotated[str | None, Header(alias="X-Guest-Session-Id")] = None,
) -> uuid.UUID:
    if not x_guest_session_id:
        raise GuestSessionRequiredError("A guest session is required")
    try:
        return uuid.UUID(x_guest_session_id)
    except ValueError as exc:
        raise GuestSessionRequiredError("The guest session is invalid") from exc


async def get_optional_current_user(
    session: Annotated[AsyncSession, Depends(get_session)],
    verifier: Annotated[NeonJWTVerifier, Depends(get_jwt_verifier)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> User | None:
    token = _extract_bearer_token(authorization)
    if token is None:
        return None
    claims = await verifier.verify_token(token)
    users = UserRepository(session)
    user = await users.get_or_create_from_claims(claims)
    await session.commit()
    return user


async def get_current_user(
    user: Annotated[User | None, Depends(get_optional_current_user)],
) -> User:
    if user is None:
        raise AuthenticationRequiredError("Authentication is required")
    return user


async def require_authenticated_user(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    return user


async def get_request_identity(
    session: Annotated[AsyncSession, Depends(get_session)],
    verifier: Annotated[NeonJWTVerifier, Depends(get_jwt_verifier)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_guest_session_id: Annotated[str | None, Header(alias="X-Guest-Session-Id")] = None,
) -> RequestIdentity:
    """Resolve authoritative request identity: verified JWT user OR explicit guest session.

    If an Authorization header is supplied, it MUST verify cleanly — an invalid bearer
    token raises 401 and never falls back to X-Guest-Session-Id.
    """
    token = _extract_bearer_token(authorization)
    if token is not None:
        claims = await verifier.verify_token(token)
        users = UserRepository(session)
        user = await users.get_or_create_from_claims(claims)
        await session.commit()
        return RequestIdentity.for_user(user)

    guest_id = parse_optional_guest_session_id(x_guest_session_id)
    if guest_id is None:
        raise GuestSessionRequiredError("Authentication or a guest session is required")
    return RequestIdentity.for_guest(guest_id)


async def get_optional_request_identity(
    session: Annotated[AsyncSession, Depends(get_session)],
    verifier: Annotated[NeonJWTVerifier, Depends(get_jwt_verifier)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_guest_session_id: Annotated[str | None, Header(alias="X-Guest-Session-Id")] = None,
) -> RequestIdentity | None:
    token = _extract_bearer_token(authorization)
    if token is not None:
        claims = await verifier.verify_token(token)
        users = UserRepository(session)
        user = await users.get_or_create_from_claims(claims)
        await session.commit()
        return RequestIdentity.for_user(user)

    guest_id = parse_optional_guest_session_id(x_guest_session_id)
    if guest_id is not None:
        return RequestIdentity.for_guest(guest_id)
    return None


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


def get_auth_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    return AuthService(session=session, settings=settings)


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
CurrentUser = Annotated[User, Depends(require_authenticated_user)]
OptionalCurrentUser = Annotated[User | None, Depends(get_optional_current_user)]
CurrentIdentity = Annotated[RequestIdentity, Depends(get_request_identity)]
OptionalIdentity = Annotated[RequestIdentity | None, Depends(get_optional_request_identity)]

AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
TripServiceDep = Annotated[TripService, Depends(get_trip_service)]
ResearchServiceDep = Annotated[ResearchService, Depends(get_research_service)]
ItineraryServiceDep = Annotated[ItineraryService, Depends(get_itinerary_service)]
