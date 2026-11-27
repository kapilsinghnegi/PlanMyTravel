from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from fastapi import Response
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from planmytravel import models  # noqa: F401
from planmytravel.core.config import Settings
from planmytravel.core.guest_auth import issue_guest_session
from planmytravel.db.base import Base
from planmytravel.schemas.requirements import AssistantTurn, RequirementUpdate


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite://",
        direct_database_url="sqlite+aiosqlite://",
        groq_api_key=SecretStr("test-key"),
        secret_key=SecretStr("test-secret-key-for-signed-guest-sessions"),
        llm_max_retries=0,
        guest_session_expire_days=30,
        rate_limit_backend="memory",
    )


async def issue_test_guest_headers(
    db_session: AsyncSession,
    settings: Settings,
    guest_session_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, dict[str, str]]:
    """Issue a real server-signed guest session cookie + CSRF header for integration tests."""
    resp = Response()
    verified = await issue_guest_session(
        db_session,
        settings,
        resp,
        guest_session_id=guest_session_id,
    )
    await db_session.commit()
    cookie_val = ""
    for header_name, header_val in resp.raw_headers:
        if header_name.lower() == b"set-cookie":
            decoded = header_val.decode("latin-1")
            prefix = f"{settings.guest_cookie_name}="
            if decoded.startswith(prefix):
                cookie_val = decoded[len(prefix) :].split(";", 1)[0]
                break
    return verified.guest_session_id, {
        "Cookie": f"{settings.guest_cookie_name}={cookie_val}",
        "X-CSRF-Token": verified.csrf_token,
    }


def guest_headers_from_response(
    response: HttpxResponse,
    cookie_name: str = "pmt_guest",
) -> dict[str, str]:
    """Extract Cookie + X-CSRF-Token headers from a trip/guest-session HTTP response."""
    cookie_val = response.cookies.get(cookie_name, "")
    if not cookie_val:
        for raw_cookie in response.headers.get_list("set-cookie"):
            prefix = f"{cookie_name}="
            if raw_cookie.startswith(prefix):
                cookie_val = raw_cookie[len(prefix) :].split(";", 1)[0]
                break
    csrf_token = response.headers.get("x-csrf-token", "")
    headers: dict[str, str] = {}
    if cookie_val:
        headers["Cookie"] = f"{cookie_name}={cookie_val}"
    if csrf_token:
        headers["X-CSRF-Token"] = csrf_token
    return headers


def make_turn(
    *,
    reply: str = "Got it.",
    question_field: str | None = None,
    **requirement_fields: Any,
) -> AssistantTurn:
    return AssistantTurn(
        requirements=RequirementUpdate(**requirement_fields),
        reply=reply,
        question_field=question_field,
    )


class FakeAgent:
    def __init__(
        self,
        turns: list[AssistantTurn] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.turns = list(turns or [])
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def interpret(
        self,
        *,
        requirements,
        missing_fields,
        history,
        phase: str = "required",
    ) -> AssistantTurn:
        self.calls.append(
            {
                "requirements": requirements,
                "missing_fields": missing_fields,
                "history": history,
                "phase": phase,
            }
        )
        if self.error is not None:
            raise self.error
        if self.turns:
            return self.turns.pop(0)
        return AssistantTurn(reply="I have what I need.", question_field=None)
