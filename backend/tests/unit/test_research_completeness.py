from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.engine import apply_booking_selection, assemble_research
from planmytravel.ai.research.visual import enrich_research_images
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.db.base import Base, utcnow
from planmytravel.models.research import ResearchJobStatus, ResearchRunType
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.images import _DISCOVERY_CACHE, WikimediaImageDiscovery
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    AccommodationTier,
    Attraction,
    BookingCategoryState,
    BudgetBreakdownItem,
    BudgetCompleteness,
    BudgetDraft,
    HotelOption,
    ResearchContent,
)
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.worker.runner import ResearchWorker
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
        wikivoyage_enabled=False,
        openstreetmap_enabled=False,
    )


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
        "travellers": 1,
        "rooms": 1,
        "budget": Budget(amount=50000, currency="INR", basis=BudgetBasis.TOTAL),
    }
    payload.update(overrides)
    return TripRequirements(**payload)


def test_unpriced_hotels_flow_into_budget_and_tier_recommendation() -> None:
    req = _requirements(travel_style="budget")
    draft = make_draft(
        destination="Jaipur",
        accommodation={
            "overview": "Budget heritage stays.",
            "areas": [],
            "hotels": [
                HotelOption(
                    id="h-zostel",
                    name="Zostel Jaipur",
                    accommodation_type="hostel",
                    source_ids=["s1"],
                    source_urls=["https://en.wikivoyage.org/wiki/Jaipur"],
                )
            ],
        },
        budget=BudgetDraft(currency="INR", total_estimate=None, breakdown=[]),
    )
    assembled = assemble_research(draft, [make_source("s1")], req)

    acc_row = next(
        (b for b in assembled.budget.breakdown if "accommodation" in b.category.lower()),
        None,
    )
    assert acc_row is not None
    assert acc_row.is_missing is True
    assert acc_row.amount is None
    assert acc_row.price_source == "missing"
    assert acc_row.note is not None and "Zostel Jaipur" in acc_row.note
    assert acc_row.source_ids == ["s1"]
    assert assembled.booking_selection_note is not None
    assert "Zostel Jaipur" in assembled.booking_selection_note
    # Tier recommender chooses the populated tier instead of empty Midrange
    assert assembled.accommodation.recommended_tier == AccommodationTier.BUDGET

    # Selecting an unpriced hotel updates the note cleanly without inventing a price
    selected = apply_booking_selection(assembled, req, hotel_id="h-zostel")
    sel_row = next(b for b in selected.budget.breakdown if "accommodation" in b.category.lower())
    assert sel_row.amount is None
    assert sel_row.is_missing is True
    assert sel_row.note is not None and sel_row.note.startswith("Selected stay: Zostel Jaipur")


def test_unpriced_hotel_preserves_budget_breakdown_even_without_currency() -> None:
    req = _requirements(budget=None)
    draft = make_draft(
        destination="Jaipur",
        accommodation={
            "overview": "Stays found.",
            "areas": [],
            "hotels": [
                HotelOption(
                    id="h1",
                    name="Pearl Palace Hotel",
                    source_ids=["s1"],
                )
            ],
        },
        budget=BudgetDraft(currency=None, total_estimate=None, breakdown=[]),
    )
    assembled = assemble_research(draft, [make_source("s1")], req)
    assert len(assembled.budget.breakdown) == 1
    assert assembled.budget.breakdown[0].category == "Accommodation"
    assert assembled.budget.breakdown[0].note is not None
    assert "Pearl Palace Hotel" in assembled.budget.breakdown[0].note
    assert "Accommodation" in assembled.budget.missing_categories


class _StubCostWeb:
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
                    title="Jaipur Travel Cost & Hotel Rates",
                    url=f"https://costs.example.com/{len(self.queries)}",
                    content=(
                        "Budget hotels in Jaipur average INR 2,500 per night. "
                        "Delhi to Jaipur flights cost INR 4,500 round trip."
                    ),
                    score=0.92,
                )
            ],
            retrieved_at=utcnow(),
        )

    async def aclose(self) -> None:
        return None


class _PricingAndAttractionLLM:
    name = "groq"
    model = "openai/gpt-oss-120b"

    def __init__(self) -> None:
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
        if operation == "research_pricing_recovery":
            return LLMCompletion(
                data={
                    "budget": {
                        "currency": "INR",
                        "total_estimate": 9500,
                        "per_person_estimate": 9500,
                        "breakdown": [
                            {
                                "category": "Accommodation",
                                "amount": 2500,
                                "currency": "INR",
                                "scope": "per_room_per_night",
                                "is_missing": False,
                            },
                            {
                                "category": "Flights",
                                "amount": 4500,
                                "currency": "INR",
                                "scope": "round_trip",
                                "is_missing": False,
                            },
                        ],
                        "notes": ["Recovered from pricing evidence."],
                    }
                },
                provider=self.name,
                model=self.model,
            )
        if operation in {"research_attraction_recovery", "research_category_attractions"}:
            return LLMCompletion(
                data={
                    "attractions": [
                        {
                            "name": "Amer Fort",
                            "category": "Fort",
                            "description": "Hilltop fort in Jaipur.",
                            "source_ids": [],
                        }
                    ],
                    "local_experiences": [],
                    "day_trips": [],
                    "restaurants": [],
                },
                provider=self.name,
                model=self.model,
            )
        draft = make_draft(destination="Jaipur")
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


@pytest.mark.asyncio
async def test_pricing_retry_on_partial_budget_runs_recovery_and_merges_categories(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    partial_base = assemble_research(
        make_draft(
            destination="Jaipur",
            budget=BudgetDraft(
                currency="INR",
                total_estimate=3000,
                per_person_estimate=3000,
                breakdown=[
                    BudgetBreakdownItem(
                        category="Food & Dining",
                        amount=1000,
                        currency="INR",
                        scope="daily",
                    )
                ],
            ),
        ),
        [make_source("s1")],
        req,
    )
    assert partial_base.budget.completeness_status == BudgetCompleteness.INCOMPLETE
    pricing_status = next(c for c in partial_base.category_statuses if c.category == "pricing")
    assert pricing_status.status == BookingCategoryState.PARTIAL

    async with session_factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.READY_FOR_RESEARCH,
            requirements=req.model_dump(mode="json"),
        )
        session.add(trip)
        await session.flush()
        job = await ResearchJobRepository(session).create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="pricing",
        )
        await session.commit()
        job_id = job.id

    web = _StubCostWeb()
    llm = _PricingAndAttractionLLM()
    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=web,
        llm=llm,
    )
    retried = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="pricing",
        active_content=partial_base,
    )
    assert "research_pricing_recovery" in llm.operations
    assert len(web.queries) >= 2
    cats = {b.category: b for b in retried.budget.breakdown if not b.is_missing}
    # Preserved existing Food & Dining while filling Accommodation and Flights & Rail
    assert cats["Food & Dining"].amount == 3000.0
    assert cats["Accommodation"].amount == 7500.0
    assert cats["Flights & Rail"].amount == 4500.0
    assert retried.budget.completeness_status == BudgetCompleteness.COMPLETE
    retried_pricing_status = next(c for c in retried.category_statuses if c.category == "pricing")
    assert retried_pricing_status.status == BookingCategoryState.COMPLETED


@pytest.mark.asyncio
async def test_attractions_retry_preserves_prior_attractions_when_recovery_is_small(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    base = assemble_research(
        make_draft(
            destination="Jaipur",
            attractions=[
                Attraction(
                    name="Hawa Mahal",
                    category="Palace",
                    description="Iconic sandstone facade.",
                    source_ids=["s1"],
                ),
                Attraction(
                    name="Jantar Mantar",
                    category="Observatory",
                    description="UNESCO astronomical instruments.",
                    source_ids=["s1"],
                ),
            ],
        ),
        [make_source("s1")],
        req,
    )
    async with session_factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.READY_FOR_RESEARCH,
            requirements=req.model_dump(mode="json"),
        )
        session.add(trip)
        await session.flush()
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
        web=_StubCostWeb(),
        llm=_PricingAndAttractionLLM(),
    )
    retried = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="attractions",
        active_content=base,
    )
    names = [a.name for a in retried.attractions]
    assert names == ["Amer Fort", "Hawa Mahal", "Jantar Mantar"]
    att_status = next(c for c in retried.category_statuses if c.category == "attractions")
    assert att_status.status == BookingCategoryState.COMPLETED


@pytest.mark.asyncio
async def test_concurrent_category_retries_merge_instead_of_dropping_second_result(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    r1_content = assemble_research(make_draft(destination="Jaipur"), [make_source("s1")], req)
    async with session_factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.READY_FOR_RESEARCH,
            requirements=req.model_dump(mode="json"),
        )
        session.add(trip)
        await session.flush()
        jobs = ResearchJobRepository(session)
        results = ResearchResultRepository(session)
        full_job = await jobs.create(trip_id=trip.id, max_attempts=2)
        await jobs.mark_completed(job=full_job)
        payload = r1_content.model_dump(mode="json")
        sources = payload.pop("sources", [])
        r1 = await results.add(
            job_id=full_job.id,
            trip_id=trip.id,
            result=payload,
            sources=sources,
            schema_version=r1_content.schema_version,
            is_active=True,
        )
        job_att = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="attractions",
            previous_result_id=r1.id,
        )
        await asyncio.sleep(0.01)
        job_price = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="pricing",
            previous_result_id=r1.id,
        )
        # Claim both leases as worker_id="w1"
        job_att.status = ResearchJobStatus.PROCESSING
        job_att.locked_by = "w1"
        job_price.status = ResearchJobStatus.PROCESSING
        job_price.locked_by = "w1"
        await session.commit()
        trip_id, job_att_id, job_price_id = trip.id, job_att.id, job_price.id

    worker = ResearchWorker(settings=_settings(), session_factory=session_factory, worker_id="w1")

    r2_att = r1_content.model_copy(
        update={
            "attractions": [
                Attraction(
                    name="Nahargarh Fort",
                    category="Fort",
                    description="Ridge fort.",
                    source_ids=["s1"],
                )
            ]
        }
    )
    r2_price = r1_content.model_copy(
        update={
            "budget": r1_content.budget.model_copy(
                update={"total_estimate": 22000.0, "per_person_estimate": 22000.0}
            )
        }
    )

    await worker._complete(job_att_id, r2_att)
    await worker._complete(job_price_id, r2_price)

    async with session_factory() as session:
        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        assert active is not None
        merged = ResearchContent.model_validate({**active.result, "sources": active.sources})
        # Both category retries survived on the active snapshot!
        assert any(a.name == "Nahargarh Fort" for a in merged.attractions)
        assert merged.budget.total_estimate == 22000.0


@pytest.mark.asyncio
async def test_wikimedia_destination_comma_match_and_transient_error_not_cached() -> None:
    _DISCOVERY_CACHE.clear()
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, text="Rate limited")
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:Tokyo Tower twilight.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1200,
                                    "height": 800,
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/1/11/Tokyo_Tower.jpg",
                                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Tokyo_Tower.jpg",
                                    "extmetadata": {
                                        "LicenseShortName": {"value": "CC BY 4.0"},
                                        "ImageDescription": {"value": "Twilight skyline view"},
                                    },
                                }
                            ],
                        }
                    }
                }
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        first = await WikimediaImageDiscovery.search(
            name="Tokyo, Japan",
            destination="Tokyo, Japan",
            entity_type="destination",
            search_url="https://www.google.com/search?tbm=isch&q=Tokyo",
            client=client,
        )
        second = await WikimediaImageDiscovery.search(
            name="Tokyo, Japan",
            destination="Tokyo, Japan",
            entity_type="destination",
            search_url="https://www.google.com/search?tbm=isch&q=Tokyo",
            client=client,
        )

    assert first == []
    assert len(second) == 1
    assert (
        second[0].image_url == "https://upload.wikimedia.org/wikipedia/commons/1/11/Tokyo_Tower.jpg"
    )
    assert calls == 2


@pytest.mark.asyncio
async def test_initial_executor_run_updates_images_status_after_enrichment(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req = _requirements()

    async def _fake_enrich(content: ResearchContent, **_: Any) -> ResearchContent:
        return content.model_copy(
            update={
                "destination_image": content.destination_image.model_copy(
                    update={
                        "image_url": "https://upload.wikimedia.org/wikipedia/commons/1/11/Jaipur.jpg",
                        "image_status": "verified",
                        "reuse_status": "licensed_reusable",
                    }
                )
                if content.destination_image
                else None
            }
        )

    monkeypatch.setattr(
        "planmytravel.services.research_execution.enrich_research_images",
        _fake_enrich,
    )
    async with session_factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=TripStatus.READY_FOR_RESEARCH,
            requirements=req.model_dump(mode="json"),
        )
        session.add(trip)
        await session.flush()
        job = await ResearchJobRepository(session).create(trip_id=trip.id, max_attempts=2)
        await session.commit()
        job_id = job.id

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_StubCostWeb(),
        llm=_PricingAndAttractionLLM(),
    )
    result = await executor.run(job_id, req)
    img_status = next(c for c in result.category_statuses if c.category == "images")
    assert img_status.status == BookingCategoryState.COMPLETED
    assert result.destination_image is not None
    assert result.destination_image.image_url is not None
    assert await enrich_research_images(result) is not None
