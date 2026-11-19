from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.ai.llm.errors import LLMProviderFailure
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.repositories.usage import AIUsageLogRepository

logger = logging.getLogger(__name__)


class UsageRecorder:
    """Writes AI usage records on a separate session.

    Usage logging must never break research, so failures are logged and ignored.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def record_completion(
        self,
        *,
        job_id: uuid.UUID,
        operation: str,
        completion: LLMCompletion,
    ) -> None:
        await self._write(
            job_id=job_id,
            provider=completion.provider,
            model=completion.model,
            operation=operation,
            usage=completion.usage,
            estimated_cost=completion.estimated_cost,
            status="success",
        )

    async def record_failure(
        self,
        *,
        job_id: uuid.UUID,
        operation: str,
        failure: LLMProviderFailure,
    ) -> None:
        await self._write(
            job_id=job_id,
            provider=failure.provider,
            model=failure.model,
            operation=operation,
            usage=TokenUsage(),
            estimated_cost=None,
            status="failed",
            error_category=failure.category.value,
        )

    async def _write(
        self,
        *,
        job_id: uuid.UUID,
        provider: str,
        model: str,
        operation: str,
        usage: TokenUsage,
        estimated_cost: float | None,
        status: str,
        error_category: str | None = None,
    ) -> None:
        try:
            async with self.session_factory() as session:
                repository = AIUsageLogRepository(session)
                await repository.add(
                    job_id=job_id,
                    provider=provider,
                    model=model,
                    operation=operation,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    total_tokens=usage.total_tokens,
                    estimated_cost=estimated_cost,
                    status=status,
                    error_category=error_category,
                )
                await session.commit()
        except Exception:
            logger.exception("Could not record AI usage for job %s", job_id)


__all__ = ["UsageRecorder"]
