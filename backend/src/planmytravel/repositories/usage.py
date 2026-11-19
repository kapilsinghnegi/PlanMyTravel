from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.usage import AIUsageLog


class AIUsageLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        *,
        job_id: uuid.UUID,
        provider: str,
        model: str,
        operation: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int = 0,
        estimated_cost: float | None = None,
        status: str = "success",
        error_category: str | None = None,
    ) -> AIUsageLog:
        record = AIUsageLog(
            job_id=job_id,
            provider=provider,
            model=model,
            operation=operation,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            estimated_cost=estimated_cost,
            status=status,
            error_category=error_category,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def list_for_job(self, job_id: uuid.UUID) -> list[AIUsageLog]:
        result = await self.session.execute(
            select(AIUsageLog)
            .where(AIUsageLog.job_id == job_id)
            .order_by(AIUsageLog.created_at, AIUsageLog.id)
        )
        return list(result.scalars().all())
