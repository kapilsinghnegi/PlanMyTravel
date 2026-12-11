"""Lifecycle tests for the continuous worker (signals, drain, dispose)."""

from __future__ import annotations

import asyncio
import base64
import os
import signal
import uuid
from collections.abc import AsyncIterator, Callable
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from planmytravel.core.config import Settings
from planmytravel.db.base import Base
from planmytravel.models.itinerary import ItineraryGenerationJob, ItineraryJobStatus
from planmytravel.models.research import ResearchJob, ResearchJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.user import User
from planmytravel.worker import main as worker_main
from planmytravel.worker.runner import (
    ItineraryWorker,
    install_stop_signal_handlers,
)
from tests.unit.test_research_worker import (
    StubExecutor,
    make_settings,
    make_trip_and_job,
    make_worker,
)


@pytest_asyncio.fixture
async def lifecycle_session_factory(
    tmp_path,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # File-backed (not :memory:) so the database survives connection pool
    # turnover while worker/renew-loop tasks check sessions in and out.
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'lifecycle.db').as_posix()}"
    engine = create_async_engine(db_url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


async def _wait_until(predicate: Callable[[], bool], budget_seconds: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget_seconds
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not met within timeout")


# --- Signal handler installation -------------------------------------------


class _RecordingLoop:
    def __init__(self) -> None:
        self.handlers: dict[int, object] = {}

    def add_signal_handler(self, sig: int, callback: object) -> None:
        self.handlers[sig] = callback


async def test_install_stop_signal_handlers_registers_sigint_and_sigterm() -> None:
    stop = asyncio.Event()
    loop = _RecordingLoop()

    install_stop_signal_handlers(stop, loop=loop)  # type: ignore[arg-type]

    assert set(loop.handlers) == {signal.SIGINT, signal.SIGTERM}
    loop.handlers[signal.SIGTERM]()  # type: ignore[operator]
    assert stop.is_set()


class _UnsupportedLoop(_RecordingLoop):
    def add_signal_handler(self, sig: int, callback: object) -> None:
        raise NotImplementedError("no loop signal support")

    def call_soon_threadsafe(self, callback: object, *args: object) -> None:
        callback(*args)  # type: ignore[operator]


async def test_install_stop_signal_handlers_falls_back_to_signal_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    installed: dict[int, object] = {}

    def fake_signal(sig: int, handler: object) -> None:
        installed[sig] = handler

    monkeypatch.setattr(signal, "signal", fake_signal)
    install_stop_signal_handlers(stop, loop=_UnsupportedLoop())  # type: ignore[arg-type]

    assert set(installed) == {signal.SIGINT, signal.SIGTERM}
    installed[signal.SIGINT](signal.SIGINT, None)  # type: ignore[operator]
    assert stop.is_set()


# --- Graceful drain of in-flight jobs ---------------------------------------


async def test_research_worker_drains_inflight_job_on_stop(
    lifecycle_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _trip_id, job_id = await make_trip_and_job(lifecycle_session_factory)
    executor = StubExecutor(delay=2.0)
    worker = make_worker(lifecycle_session_factory, executor)
    # Shorten the lease so the renew loop wakes (1s) before the job finishes
    # (2s): on stop the job must still complete instead of being cancelled
    # and released when a renew wake-up observes the stop event.
    worker.settings.research_lease_seconds = 3

    stop = asyncio.Event()
    run_task = asyncio.create_task(worker.run(stop=stop))
    await _wait_until(lambda: bool(executor.calls))
    stop.set()
    await asyncio.wait_for(run_task, timeout=10)

    async with lifecycle_session_factory() as session:
        job = await session.get(ResearchJob, job_id)
        assert job is not None
        assert job.status == ResearchJobStatus.COMPLETED
        assert job.locked_by is None
    assert executor.calls == [job_id]


class _DelayedItineraryExecutor:
    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.started: list[uuid.UUID] = []
        self.finished: list[uuid.UUID] = []

    async def execute_job(self, job_id: uuid.UUID, worker_id: str) -> None:
        self.started.append(job_id)
        await asyncio.sleep(self.delay)
        self.finished.append(job_id)


async def test_itinerary_worker_drains_inflight_job_on_stop(
    lifecycle_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with lifecycle_session_factory() as session:
        user = User(auth_subject=f"sub-{uuid.uuid4()}", email="owner@example.com", name="Owner")
        session.add(user)
        await session.flush()
        trip = Trip(
            owner_user_id=user.id,
            guest_session_id=None,
            status=TripStatus.READY_FOR_RESEARCH,
            requirements={
                "destination": "Jaipur",
                "duration_days": 2,
                "duration_nights": 1,
                "travellers": 2,
                "rooms": 1,
                "budget": {"amount": 30000, "currency": "INR"},
            },
        )
        session.add(trip)
        await session.flush()
        job = ItineraryGenerationJob(
            trip_id=trip.id,
            status=ItineraryJobStatus.QUEUED,
            shortlist=[],
            user_selections={},
        )
        session.add(job)
        await session.commit()
        job_id = job.id

    executor = _DelayedItineraryExecutor(delay=2.0)
    worker = ItineraryWorker(
        settings=make_settings(),
        session_factory=lifecycle_session_factory,
        executor=executor,  # type: ignore[arg-type]
        worker_id="itin-lifecycle-test",
    )
    worker.settings.research_lease_seconds = 3

    stop = asyncio.Event()
    run_task = asyncio.create_task(worker.run(stop=stop))
    await _wait_until(lambda: bool(executor.started))
    stop.set()
    await asyncio.wait_for(run_task, timeout=10)

    assert executor.finished == [job_id]
    async with lifecycle_session_factory() as session:
        refreshed = await session.get(ItineraryGenerationJob, job_id)
        assert refreshed is not None
        # Not released/cancelled by the shutdown: the lease was kept while
        # the in-flight job drained (the fake executor owns completion).
        assert refreshed.locked_by == "itin-lifecycle-test"
        assert refreshed.attempts == 1


# --- Continuous-mode orchestration in worker/main.py -------------------------


async def test_await_workers_drains_peers_when_one_worker_fails() -> None:
    stop = asyncio.Event()
    peer_saw_stop = False

    async def failing() -> None:
        raise RuntimeError("boom")

    async def peer() -> None:
        nonlocal peer_saw_stop
        await stop.wait()
        peer_saw_stop = True

    tasks = [asyncio.create_task(failing()), asyncio.create_task(peer())]
    with pytest.raises(RuntimeError, match="boom"):
        await worker_main._await_workers(tasks, stop)

    assert stop.is_set()
    assert peer_saw_stop


async def test_await_workers_returns_when_tasks_finish_on_stop() -> None:
    stop = asyncio.Event()

    async def waiter() -> None:
        await stop.wait()

    task = asyncio.create_task(
        worker_main._await_workers(
            [asyncio.create_task(waiter()), asyncio.create_task(waiter())],
            stop,
        )
    )
    await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, timeout=2)


async def test_checkpoint_maintenance_exits_on_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prune = AsyncMock(return_value=0)
    monkeypatch.setattr(worker_main, "prune_checkpoints", prune)

    class _Ctx:
        async def __aenter__(self) -> AsyncMock:
            return AsyncMock()

        async def __aexit__(self, *args: object) -> bool:
            return False

    def fake_factory() -> _Ctx:
        return _Ctx()

    settings = Settings(_env_file=None, checkpoint_prune_interval_seconds=3600)
    stop = asyncio.Event()
    task = asyncio.create_task(
        worker_main._run_checkpoint_maintenance(
            session_factory=fake_factory,
            settings=settings,
            stop=stop,
        )
    )
    await _wait_until(lambda: prune.await_count >= 1)
    stop.set()
    await asyncio.wait_for(task, timeout=2)


# --- run_worker wiring: --check / --run-once / continuous --------------------


class _FakeEngine:
    def __init__(self) -> None:
        self.dispose = AsyncMock()


class _FakeSessionCtx:
    def __init__(self, session: AsyncMock) -> None:
        self._session = session

    async def __aenter__(self) -> AsyncMock:
        return self._session

    async def __aexit__(self, *args: object) -> bool:
        return False


def _fake_session_factory(session: AsyncMock):  # type: ignore[no-untyped-def]
    def factory() -> _FakeSessionCtx:
        return _FakeSessionCtx(session)

    return factory


def _worker_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr(""),
        "tavily_api_key": SecretStr(""),
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _patch_run_worker_globals(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    engine: _FakeEngine,
) -> AsyncMock:
    session = AsyncMock()
    monkeypatch.setattr(worker_main, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_main, "create_engine", lambda _settings: engine)
    monkeypatch.setattr(
        worker_main,
        "create_session_factory",
        lambda _engine: _fake_session_factory(session),
    )
    return session


async def test_run_worker_check_only_disposes_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    encryption_key = base64.urlsafe_b64encode(os.urandom(32)).decode()
    settings = _worker_settings(provider_encryption_key=SecretStr(encryption_key))
    engine = _FakeEngine()
    _patch_run_worker_globals(monkeypatch, settings, engine)

    await worker_main.run_worker(check_only=True)

    assert engine.dispose.await_count == 1


async def test_run_worker_run_once_processes_both_queues_and_disposes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _worker_settings()
    engine = _FakeEngine()
    _patch_run_worker_globals(monkeypatch, settings, engine)
    prune = AsyncMock(return_value=0)
    monkeypatch.setattr(worker_main, "prune_checkpoints", prune)

    research_instances: list[object] = []
    itinerary_instances: list[object] = []

    class FakeResearchWorker:
        def __init__(self, **kwargs: object) -> None:
            self.run_once = AsyncMock(return_value=True)
            research_instances.append(self)

    class FakeItineraryWorker:
        def __init__(self, **kwargs: object) -> None:
            self.run_once = AsyncMock(return_value=True)
            itinerary_instances.append(self)

    monkeypatch.setattr(worker_main, "ResearchWorker", FakeResearchWorker)
    monkeypatch.setattr(worker_main, "ItineraryWorker", FakeItineraryWorker)

    await worker_main.run_worker(run_once=True)

    assert research_instances[0].run_once.await_count == 1  # type: ignore[attr-defined]
    assert itinerary_instances[0].run_once.await_count == 1  # type: ignore[attr-defined]
    assert prune.await_count == 1
    assert engine.dispose.await_count == 1


async def test_run_worker_continuous_wires_signal_stop_and_disposes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _worker_settings()
    engine = _FakeEngine()
    _patch_run_worker_globals(monkeypatch, settings, engine)
    monkeypatch.setattr(worker_main, "prune_checkpoints", AsyncMock(return_value=0))

    captured: dict[str, asyncio.Event] = {}

    def fake_install(stop_event: asyncio.Event) -> None:
        captured["stop"] = stop_event

    monkeypatch.setattr(worker_main, "install_stop_signal_handlers", fake_install)

    instances: list[FakeContinuousWorker] = []

    class FakeContinuousWorker:
        def __init__(self, **kwargs: object) -> None:
            self.saw_stop = False
            instances.append(self)

        async def run(self, *, stop: asyncio.Event) -> None:
            await stop.wait()
            self.saw_stop = True

    monkeypatch.setattr(worker_main, "ResearchWorker", FakeContinuousWorker)
    monkeypatch.setattr(worker_main, "ItineraryWorker", FakeContinuousWorker)

    task = asyncio.create_task(worker_main.run_worker())
    await _wait_until(lambda: "stop" in captured)
    captured["stop"].set()
    await asyncio.wait_for(task, timeout=5)

    assert len(instances) == 2
    assert all(instance.saw_stop for instance in instances)
    assert engine.dispose.await_count == 1
