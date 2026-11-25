from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from planmytravel.core.config import Settings
from planmytravel.schemas.research import BudgetBreakdownItem, PriceScope, Transportation
from planmytravel.worker.runner import ItineraryWorker, ResearchWorker


async def test_research_worker_recovers_from_connection_reset_during_poll() -> None:
    settings = Settings(research_poll_interval=0.01)
    worker = ResearchWorker(
        settings=settings,
        session_factory=MagicMock(),
        executor=MagicMock(),
        worker_id="test-research-worker",
    )

    stop = asyncio.Event()
    attempts = 0

    async def fake_reap() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionResetError("Neon dropped idle TCP connection")
        stop.set()

    worker._reap_exhausted = fake_reap  # type: ignore[method-assign]
    worker._claim = AsyncMock(return_value=None)  # type: ignore[method-assign]

    await worker.run(stop=stop)

    assert attempts >= 2
    worker._claim.assert_awaited_once()


async def test_itinerary_worker_recovers_from_connection_reset_during_poll() -> None:
    settings = Settings(research_poll_interval=0.01)
    worker = ItineraryWorker(
        settings=settings,
        session_factory=MagicMock(),
        executor=MagicMock(),
        worker_id="test-itinerary-worker",
    )

    stop = asyncio.Event()
    attempts = 0

    async def fake_reap() -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionResetError("Connection reset by peer")
        stop.set()

    worker._reap_exhausted = fake_reap  # type: ignore[method-assign]
    worker._claim = AsyncMock(return_value=None)  # type: ignore[method-assign]

    await worker.run(stop=stop)

    assert attempts >= 2
    worker._claim.assert_awaited_once()


def test_transportation_empty_overview_and_budget_scope_aliases_normalize() -> None:
    transport = Transportation(overview="   ")
    assert len(transport.overview) >= 1

    item_total = BudgetBreakdownItem(category="Accommodation", amount=500, scope="total")  # type: ignore[arg-type]
    assert item_total.scope is PriceScope.FIXED_TOTAL

    item_unknown = BudgetBreakdownItem(category="Misc", amount=100, scope="variable_rate")  # type: ignore[arg-type]
    assert item_unknown.scope is PriceScope.UNKNOWN
