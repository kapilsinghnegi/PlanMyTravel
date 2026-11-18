from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from planmytravel import models  # noqa: F401
from planmytravel.core.config import Settings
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
        llm_max_retries=0,
        guest_session_expire_days=30,
    )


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
