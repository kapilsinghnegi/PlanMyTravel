from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.models.fx_rate import FXRateRecord
from planmytravel.planning.money import FXRate


class FXRateRepository:
    """Persistence repository for cached FX reference exchange rates."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_pair(self, base_currency: str, quote_currency: str) -> FXRateRecord | None:
        stmt = select(FXRateRecord).where(
            FXRateRecord.base_currency == base_currency.upper(),
            FXRateRecord.quote_currency == quote_currency.upper(),
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_all(self) -> list[FXRateRecord]:
        result = await self.session.execute(select(FXRateRecord))
        return list(result.scalars().all())

    async def upsert_rate(self, fx_rate: FXRate) -> FXRateRecord:
        base = fx_rate.base_currency.upper()
        quote = fx_rate.quote_currency.upper()
        existing = await self.get_pair(base, quote)
        if existing is not None:
            existing.rate = fx_rate.rate
            existing.rate_date = fx_rate.rate_date
            existing.provider = fx_rate.provider
            existing.retrieved_at = fx_rate.retrieved_at
            await self.session.flush()
            return existing

        record = FXRateRecord(
            base_currency=base,
            quote_currency=quote,
            rate=fx_rate.rate,
            rate_date=fx_rate.rate_date,
            provider=fx_rate.provider,
            retrieved_at=fx_rate.retrieved_at,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(record)
                await self.session.flush()
            return record
        except IntegrityError:
            existing = await self.get_pair(base, quote)
            if existing is not None:
                existing.rate = fx_rate.rate
                existing.rate_date = fx_rate.rate_date
                existing.provider = fx_rate.provider
                existing.retrieved_at = fx_rate.retrieved_at
                await self.session.flush()
                return existing
            raise
