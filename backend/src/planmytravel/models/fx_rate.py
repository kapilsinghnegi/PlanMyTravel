from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from planmytravel.db.base import Base, TimestampMixin


class FXRateRecord(TimestampMixin, Base):
    """Persistent cache of reference FX exchange rates for reproducible conversions."""

    __tablename__ = "fx_rates"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    base_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8, asdecimal=True), nullable=False)
    rate_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="frankfurter")
    retrieved_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("base_currency", "quote_currency", name="uq_fx_rates_pair"),
        CheckConstraint("rate > 0", name="ck_fx_rates_positive_rate"),
        Index("ix_fx_rates_base_quote", "base_currency", "quote_currency"),
    )


__all__ = ["FXRateRecord"]
