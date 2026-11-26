from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.engine import assemble_research
from planmytravel.ai.research.visual import enrich_research_images
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebResult,
    WebSearchResponse,
)
from planmytravel.core.config import Settings
from planmytravel.db.base import Base, utcnow
from planmytravel.models.research import ResearchJobStatus, ResearchRunType
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    Attraction,
    BookingCategoryState,
    BudgetBreakdownItem,
    BudgetDraft,
    HotelOption,
    ImageMetadataSchema,
    ResearchCompletenessStatus,
    ResearchContent,
)
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.services.research_freshness import (
    build_all_category_snapshots,
    compute_outdated_categories,
)
from planmytravel.worker.runner import ResearchWorker, _user_safe_error
from tests.unit.test_research_engine import make_draft, make_source


@pytest_asyncio.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


def _requirements(**overrides: Any) -> TripRequirements:
    payload: dict[str, Any] = {
        "destination": "Jaipur",
        "duration_days": 3,
        "duration_nights": 2,
        "travel_dates": TravelDates(
            precision=TravelDatePrecision.EXACT,
            start_date=date(2027, 2, 10),
            end_date=date(2027, 2, 13),
        ),
        "departure_location": "Delhi",
        "travellers": 2,
        "rooms": 1,
        "budget": Budget(amount=25000, currency="INR", basis=BudgetBasis.TOTAL),
    }
    payload.update(overrides)
    return TripRequirements(**payload)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite://",
        direct_database_url="sqlite+aiosqlite://",
        groq_api_key=SecretStr("test-key"),
        llm_max_retries=0,
        tavily_max_results=3,
        research_evidence_max_chars=8_000,
        research_synthesis_max_completion_tokens=2_000,
    )


class _StubWeb:
    name = "tavily"

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search(
        self,
        *,
        query: str,
        max_results: int = 6,
        search_depth: str = "basic",
    ) -> WebSearchResponse:
        self.queries.append(query)
        return WebSearchResponse(
            provider="tavily",
            query=query,
            results=[
                WebResult(
                    title="Amer Fort & Hawa Mahal Jaipur Guide",
                    url=f"https://tourism.example.com/{abs(hash(query)) % 10000}",
                    content=(
                        "Visit Amer Fort, Hawa Mahal, and City Palace in Jaipur. "
                        "Jantar Mantar is near City Palace."
                    ),
                    score=0.95,
                )
            ],
            retrieved_at=utcnow(),
        )

    async def aclose(self) -> None:
        return None


class _TwoPhaseLLM:
    """Returns empty attractions on initial synthesis, then real places on recovery."""

    name = "groq"
    model = "openai/gpt-oss-120b"

    def __init__(self, *, recover_attractions: bool = True) -> None:
        self.recover_attractions = recover_attractions
        self.operations: list[str] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
        max_completion_tokens: int | None = None,
        reasoning_effort: str | None = None,
        operation: str = "synthesis",
    ) -> LLMCompletion:
        self.operations.append(operation)
        if operation in {"research_attraction_recovery", "research_category_attractions"}:
            if not self.recover_attractions:
                return LLMCompletion(
                    data={
                        "attractions": [],
                        "local_experiences": [],
                        "day_trips": [],
                        "restaurants": [],
                    },
                    provider=self.name,
                    model=self.model,
                )
            return LLMCompletion(
                data={
                    "attractions": [
                        {
                            "name": "Amer Fort",
                            "category": "landmark",
                            "description": "Hilltop fortress overlooking Maota Lake.",
                            "location": "Amer",
                            "opening_hours": None,
                            "estimated_duration": None,
                            "price_note": None,
                            "best_time": None,
                            "source_ids": [],
                        },
                        {
                            "name": "Hawa Mahal",
                            "category": "architecture",
                            "description": "Palace of Winds in Old City.",
                            "location": None,
                            "opening_hours": None,
                            "estimated_duration": None,
                            "price_note": None,
                            "best_time": None,
                            "source_ids": [],
                        },
                        {
                            "name": "City Palace",
                            "category": "palace",
                            "description": "Royal courtyard and museum complex.",
                            "location": "Old City",
                            "opening_hours": None,
                            "estimated_duration": None,
                            "price_note": None,
                            "best_time": None,
                            "source_ids": [],
                        },
                    ],
                    "local_experiences": [],
                    "day_trips": [],
                    "restaurants": [],
                },
                provider=self.name,
                model=self.model,
            )

        draft = make_draft(destination="Jaipur", attractions=[])
        return LLMCompletion(
            data=draft.model_dump(mode="json"),
            provider=self.name,
            model=self.model,
        )

    async def stream_text(self, **_: Any) -> Any:
        if False:
            yield ""

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


async def _make_trip(session: AsyncSession) -> Trip:
    trip = Trip(
        guest_session_id=uuid.uuid4(),
        status=TripStatus.READY_FOR_RESEARCH,
        requirements=_requirements().model_dump(mode="json"),
    )
    session.add(trip)
    await session.flush()
    return trip


async def test_category_job_concurrency_and_idempotency(db_session: AsyncSession) -> None:
    trip = await _make_trip(db_session)
    jobs = ResearchJobRepository(db_session)

    cat_a = await jobs.create(
        trip_id=trip.id,
        max_attempts=3,
        run_type=ResearchRunType.CATEGORY_RETRY,
        target_category="attractions",
        idempotency_key="retry-att-1",
    )
    cat_b = await jobs.create(
        trip_id=trip.id,
        max_attempts=3,
        run_type=ResearchRunType.CATEGORY_RETRY,
        target_category="accommodation",
    )
    await db_session.commit()

    assert cat_a.id != cat_b.id
    assert (await jobs.get_by_idempotency_key(trip.id, "retry-att-1")) is not None

    with pytest.raises(IntegrityError):
        await jobs.create(
            trip_id=trip.id,
            max_attempts=3,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="attractions",
        )
        await db_session.flush()
    await db_session.rollback()


async def test_optimistic_result_activation_blocks_older_stale_job(
    db_session: AsyncSession,
) -> None:
    trip = await _make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    results = ResearchResultRepository(db_session)

    older_job = await jobs.create(
        trip_id=trip.id,
        max_attempts=3,
        run_type=ResearchRunType.CATEGORY_RETRY,
        target_category="attractions",
    )
    older_job.created_at = utcnow() - timedelta(minutes=10)
    older_job.status = ResearchJobStatus.PROCESSING
    newer_job = await jobs.create(
        trip_id=trip.id,
        max_attempts=3,
        run_type=ResearchRunType.FULL,
    )
    newer_job.created_at = utcnow() - timedelta(minutes=1)
    await db_session.commit()

    newer_record = await results.add(
        job_id=newer_job.id,
        trip_id=trip.id,
        result={"destination": "Jaipur (Newest)"},
        sources=[],
        schema_version="2.0",
        is_active=True,
    )
    await db_session.commit()

    stale_record = await results.add(
        job_id=older_job.id,
        trip_id=trip.id,
        result={"destination": "Jaipur (Stale)"},
        sources=[],
        schema_version="2.0",
        is_active=True,
        min_job_created_at=older_job.created_at,
    )
    await db_session.commit()

    active = await results.get_active_for_trip(trip.id)
    assert active is not None
    assert active.id == newer_record.id
    assert stale_record.is_active is False


async def test_failed_refresh_preserves_previous_active_result(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        trip = await _make_trip(session)
        jobs = ResearchJobRepository(session)
        results = ResearchResultRepository(session)
        j1 = await jobs.create(trip_id=trip.id, max_attempts=1)
        await jobs.mark_completed(job=j1)
        r1 = await results.add(
            job_id=j1.id,
            trip_id=trip.id,
            result=assemble_research(
                make_draft(destination="Jaipur"),
                [make_source("s1")],
                _requirements(),
            ).model_dump(mode="json", exclude={"sources"}),
            sources=[],
            schema_version="2.0",
        )
        j2 = await jobs.create(
            trip_id=trip.id,
            max_attempts=1,
            run_type=ResearchRunType.FULL,
            previous_result_id=r1.id,
        )
        j2.status = ResearchJobStatus.PROCESSING
        j2.attempts = 1
        j2.locked_by = "w1"
        await session.commit()
        j2_id = j2.id
        r1_id = r1.id
        trip_id = trip.id

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_StubWeb(),
        llm=_TwoPhaseLLM(),
    )
    worker = ResearchWorker(
        settings=_settings(),
        session_factory=session_factory,
        executor=executor,
        worker_id="w1",
    )
    await worker._handle_failure(
        j2_id,
        WebResearchFailure(
            "Tavily secret failed",
            provider="tavily",
            category=WebErrorCategory.TIMEOUT,
        ),
    )

    async with session_factory() as session:
        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        failed_job = await session.get(type(j2), j2_id)
        assert active is not None
        assert active.id == r1_id
        assert active.is_active is True
        assert failed_job is not None
        assert failed_job.status == ResearchJobStatus.FAILED
        assert failed_job.safe_error is not None
        assert "tavily" not in failed_job.safe_error.lower()
        assert "secret" not in failed_job.safe_error.lower()


async def test_attraction_recovery_and_empty_attractions_completeness(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        trip = await _make_trip(session)
        jobs = ResearchJobRepository(session)
        j1 = await jobs.create(trip_id=trip.id, max_attempts=2)
        await session.commit()
        j1_id = j1.id

    # 1. Empty initial attractions triggers recovery pass and tolerates missing optional fields
    exec_ok = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_StubWeb(),
        llm=_TwoPhaseLLM(recover_attractions=True),
    )
    res_ok = await exec_ok.run(j1_id, _requirements())
    assert len(res_ok.attractions) == 3
    assert res_ok.attractions[0].opening_hours is None
    att_status = next(s for s in res_ok.category_statuses if s.category == "attractions")
    assert att_status.status == BookingCategoryState.COMPLETED

    # 2. Zero places returned by evidence marks attractions FAILED & overall completeness PARTIAL
    async with session_factory() as session:
        trip = await _make_trip(session)
        j2 = await ResearchJobRepository(session).create(trip_id=trip.id, max_attempts=2)
        await session.commit()
        j2_id = j2.id

    exec_empty = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_StubWeb(),
        llm=_TwoPhaseLLM(recover_attractions=False),
    )
    res_empty = await exec_empty.run(j2_id, _requirements())
    assert res_empty.attractions == []
    empty_status = next(s for s in res_empty.category_statuses if s.category == "attractions")
    assert empty_status.status == BookingCategoryState.FAILED
    assert empty_status.completeness == ResearchCompletenessStatus.FAILED
    assert res_empty.completeness_status == ResearchCompletenessStatus.PARTIAL


async def test_category_retry_attractions_pricing_and_image_preservation(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    base = assemble_research(
        make_draft(
            destination="Jaipur",
            attractions=[
                Attraction(
                    name="Old Shrine",
                    category="Culture",
                    description="Saved sight",
                    source_ids=["s1"],
                )
            ],
            accommodation={
                "overview": "Central stay",
                "areas": [],
                "hotels": [
                    HotelOption(
                        id="hotel-1",
                        name="Palace Inn",
                        price_per_night=5000,
                        currency="INR",
                        is_selected=True,
                        source_ids=["s1"],
                        image=ImageMetadataSchema(
                            image_url="https://upload.wikimedia.org/wikipedia/commons/a/a1/Valid_Hotel.jpg",
                            image_search_url="https://www.google.com/search?tbm=isch&q=Palace+Inn",
                        ),
                    )
                ],
            },
            budget=BudgetDraft(
                currency="INR",
                total_estimate=15000,
                per_person_estimate=7500,
                breakdown=[
                    BudgetBreakdownItem(
                        category="Accommodation",
                        amount=10000,
                        currency="INR",
                    )
                ],
            ),
        ),
        [make_source("s1")],
        req,
    )

    async with session_factory() as session:
        trip = await _make_trip(session)
        job = await ResearchJobRepository(session).create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="attractions",
        )
        await session.commit()
        job_id = job.id

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_StubWeb(),
        llm=_TwoPhaseLLM(recover_attractions=True),
    )
    updated_att = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="attractions",
        active_content=base,
    )
    assert len(updated_att.attractions) == 3
    assert updated_att.accommodation.hotels[0].name == "Palace Inn"
    assert updated_att.accommodation.hotels[0].is_selected is True

    # Pricing retry updates shared budget cleanly for updated nights/rooms
    updated_req = _requirements(duration_days=4, duration_nights=3, rooms=1)
    pricing_retried = await executor.run(
        job_id,
        updated_req,
        run_type="category_retry",
        target_category="pricing",
        active_content=updated_att,
    )
    acc_line = next(
        b
        for b in pricing_retried.budget.breakdown
        if any(k in b.category.lower() for k in ("accommodation", "lodging", "hotel", "stay"))
    )
    assert acc_line.amount == 15000.0

    # Image retry keeps existing valid hotel photo intact without overwriting
    assert isinstance(base, ResearchContent)
    img_preserved = await enrich_research_images(updated_att)
    assert (
        img_preserved.accommodation.hotels[0].image is not None
        and img_preserved.accommodation.hotels[0].image.image_url
        == "https://upload.wikimedia.org/wikipedia/commons/a/a1/Valid_Hotel.jpg"
    )


def test_requirements_freshness_invalidates_only_affected_categories() -> None:
    baseline = _requirements()
    snapshots = build_all_category_snapshots(baseline)

    # Budget-only change invalidates accommodation & pricing, not unrelated sections
    budget_changed = _requirements(
        budget=Budget(amount=18000, currency="INR", basis=BudgetBasis.TOTAL)
    )
    outdated = compute_outdated_categories(
        budget_changed,
        result_snapshot=baseline.model_dump(mode="json"),
        category_snapshots=snapshots,
    )
    assert "accommodation" in outdated
    assert "pricing" in outdated
    assert "insights" not in outdated
    assert "practical_info" not in outdated
    assert "attractions" not in outdated
    assert "images" not in outdated

    # Destination change invalidates every category
    dest_changed = _requirements(destination="Udaipur")
    all_outdated = compute_outdated_categories(
        dest_changed,
        result_snapshot=baseline.model_dump(mode="json"),
        category_snapshots=snapshots,
    )
    for cat in (
        "insights",
        "attractions",
        "accommodation",
        "transportation",
        "practical_info",
        "pricing",
        "images",
    ):
        assert cat in all_outdated


def test_user_safe_error_hides_internal_providers_and_keys() -> None:
    msg = _user_safe_error(
        WebResearchFailure(
            "tavily key xyz failed",
            provider="tavily",
            category=WebErrorCategory.TIMEOUT,
        )
    )
    assert "tavily" not in msg.lower()
    assert "xyz" not in msg.lower()


async def test_pricing_retry_recovers_missing_budget_from_evidence(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    empty_budget_content = assemble_research(
        make_draft(
            destination="Jaipur",
            budget=BudgetDraft(currency="INR", total_estimate=None, breakdown=[], notes=[]),
        ),
        [make_source("s1")],
        req,
    )
    pricing_before = next(
        s for s in empty_budget_content.category_statuses if s.category == "pricing"
    )
    assert pricing_before.status == BookingCategoryState.FAILED

    class _PricingLLM:
        name = "stub-groq"
        model = "stub-model"

        async def complete_json(self, *, schema_name: str, **kwargs: object) -> LLMCompletion:
            assert schema_name == "pricing_recovery_draft"
            return LLMCompletion(
                provider=self.name,
                model=self.model,
                data={
                    "budget": {
                        "currency": "INR",
                        "total_estimate": 24000,
                        "per_person_estimate": 12000,
                        "breakdown": [
                            {
                                "category": "Accommodation",
                                "amount": 12000,
                                "currency": "INR",
                                "scope": "fixed_total",
                                "is_missing": False,
                            },
                            {
                                "category": "Food & Dining",
                                "amount": 6000,
                                "currency": "INR",
                                "scope": "fixed_total",
                                "is_missing": False,
                            },
                            {
                                "category": "Local Transport",
                                "amount": 3000,
                                "currency": "INR",
                                "scope": "fixed_total",
                                "is_missing": False,
                            },
                            {
                                "category": "Activities & Entry Fees",
                                "amount": 3000,
                                "currency": "INR",
                                "scope": "fixed_total",
                                "is_missing": False,
                            },
                        ],
                        "notes": ["Grounded in Jaipur hotel and dining cost findings."],
                    }
                },
            )

        async def aclose(self) -> None:
            return None

    async with session_factory() as session:
        trip = await _make_trip(session)
        job = await ResearchJobRepository(session).create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="pricing",
        )
        await session.commit()
        job_id = job.id

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_StubWeb(),
        llm=_PricingLLM(),  # type: ignore[arg-type]
    )
    retried = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="pricing",
        active_content=empty_budget_content,
    )

    assert retried.budget.total_estimate == 24000.0
    assert retried.budget.currency == "INR"
    assert len([b for b in retried.budget.breakdown if not b.is_missing]) >= 4
    pricing_after = next(s for s in retried.category_statuses if s.category == "pricing")
    assert pricing_after.status != BookingCategoryState.FAILED
