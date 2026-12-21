from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.category_recovery import (
    AccommodationRecoveryDraft,
    FlightsRecoveryDraft,
    InsightsRecoveryDraft,
    PracticalInfoRecoveryDraft,
    TrainsRecoveryDraft,
    TransfersRecoveryDraft,
    TransportationRecoveryDraft,
    _select_scoped_evidence,
    recover_accommodation_from_evidence,
    recover_flights_from_evidence,
    recover_insights_from_evidence,
    recover_practical_info_from_evidence,
    recover_trains_from_evidence,
    recover_transfers_from_evidence,
    recover_transportation_from_evidence,
)
from planmytravel.ai.research.engine import assemble_research, attach_research_evidence_refs
from planmytravel.ai.research.sources import source_id_for_url
from planmytravel.ai.research.web.types import WebResult, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError
from planmytravel.db.base import Base, utcnow
from planmytravel.models.research import ResearchEvidence, ResearchJobStatus, ResearchRunType
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.evidence import EvidenceClaimType, EvidenceCoverageStatus, EvidenceRef
from planmytravel.schemas.requirements import Budget, BudgetBasis, TripRequirements
from planmytravel.schemas.research import (
    Attraction,
    BookingPriceStatus,
    BudgetBreakdownItem,
    BudgetDraft,
    CategoryResearchStatus,
    DataConfidence,
    DestinationInsight,
    HotelOption,
    PracticalInfo,
    ResearchContent,
    RouteSupportStatus,
    ScheduleStatus,
    TransferOption,
    Transportation,
    TransportOption,
    TransportRouteOption,
)
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.services.research_freshness import extract_category_snapshot
from planmytravel.worker.runner import ResearchWorker, _merge_concurrent_category_retry
from tests.unit.test_research_engine import make_draft, make_source


@pytest_asyncio.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        await engine.dispose()


def _settings(**overrides: Any) -> Settings:
    vals: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "tavily_api_key": SecretStr("tvly-test"),
        "llm_max_retries": 0,
        "wikivoyage_enabled": False,
        "openstreetmap_enabled": False,
        "openrouteservice_enabled": False,
    }
    vals.update(overrides)
    return Settings(**vals)


def _requirements(**overrides: Any) -> TripRequirements:
    data: dict[str, Any] = {
        "destination": "Jaipur",
        "departure_location": "New Delhi",
        "duration_days": 3,
        "duration_nights": 2,
        "travellers": 2,
        "rooms": 1,
        "budget": Budget(amount=30000, currency="INR", basis=BudgetBasis.TOTAL),
    }
    data.update(overrides)
    return TripRequirements(**data)


class _ScopedWeb:
    name = "tavily"

    def __init__(self, *, url_tag: str = "retry") -> None:
        self.queries: list[str] = []
        self.url_tag = url_tag

    def validate_configuration(self) -> list[str]:
        return []

    async def search(self, *, query: str, **_: Any) -> WebSearchResponse:
        self.queries.append(query)
        idx = len(self.queries)
        return WebSearchResponse(
            query=query,
            provider="tavily",
            results=[
                WebResult(
                    title=f"{query[:45]} guide",
                    url=f"https://guide.example.com/{self.url_tag}/{idx}",
                    content=(
                        f"Evidence for {query}: IndiGo operates New Delhi to Jaipur flights; "
                        "Shatabdi Express runs rail service; Pink City cabs provide transfers; "
                        "Pearl Palace Heritage costs INR 3200 per night."
                    ),
                    score=0.9,
                )
            ],
            retrieved_at=utcnow(),
        )

    async def aclose(self) -> None:
        return None


class _RecordingLLM:
    name = "groq"
    model = "openai/gpt-oss-120b"

    def __init__(self, responder: Any) -> None:
        self._responder = responder
        self.calls: list[dict[str, Any]] = []

    def validate_configuration(self) -> list[str]:
        return []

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
        self.calls.append(
            {
                "operation": operation,
                "schema_name": schema_name,
                "schema": schema,
                "system_prompt": system_prompt,
                "messages": messages,
                "max_completion_tokens": max_completion_tokens,
            }
        )
        payload = self._responder(operation, schema_name, schema, messages)
        return LLMCompletion(
            data=payload,
            provider=self.name,
            model=self.model,
            usage=TokenUsage(input_tokens=100, output_tokens=80, total_tokens=180),
        )

    async def aclose(self) -> None:
        return None


def _base_research_content(req: TripRequirements) -> ResearchContent:
    draft = make_draft(
        destination="Jaipur",
        overview="Royal heritage city in Rajasthan.",
        highlights=["Amber Fort", "Hawa Mahal"],
        insights=[DestinationInsight(title="Best Season", detail="October to March is pleasant.")],
        attractions=[
            Attraction(
                name="Amber Fort",
                category="Fort",
                description="Historic hilltop fort.",
                source_ids=["s1"],
            )
        ],
        transportation=Transportation(
            overview="Well connected from New Delhi by air, rail, road, and local transfers.",
            options=[
                TransportOption(
                    mode="Metro & Auto",
                    description="Jaipur Metro and auto-rickshaws serve central areas.",
                )
            ],
            routes=[
                TransportRouteOption(
                    id="flight-orig",
                    mode="Flight",
                    departure_location="New Delhi",
                    arrival_location="Jaipur",
                    source_ids=["s1"],
                ),
                TransportRouteOption(
                    id="train-orig",
                    mode="Train",
                    departure_location="New Delhi",
                    arrival_location="Jaipur",
                    operator="Indian Railways",
                    train_number="12015",
                    is_selected=True,
                    source_ids=["s1"],
                ),
                TransportRouteOption(
                    id="bus-orig",
                    mode="Bus",
                    departure_location="New Delhi",
                    arrival_location="Jaipur",
                    source_ids=["s1"],
                ),
            ],
            transfers=[
                TransferOption(
                    id="transfer-orig",
                    transfer_category="airport_transfer",
                    name="Jaipur Airport Prepaid Taxi",
                    description="Fixed-fare taxi counter at JAI terminal.",
                    source_ids=["s1"],
                )
            ],
        ),
        accommodation={
            "overview": "Heritage havelis and budget stays across Bani Park and MI Road.",
            "areas": [],
            "hotels": [
                HotelOption(
                    id="hotel-existing",
                    name="Existing Heritage Stay",
                    price_per_night=4000,
                    currency="INR",
                    is_selected=True,
                    source_ids=["s1"],
                )
            ],
        },
        practical_info=PracticalInfo(
            visa="No domestic visa required.",
            safety="Keep valuables secure in crowded markets.",
            money="UPI and cards widely accepted.",
            source_ids=["s1"],
        ),
        budget=BudgetDraft(
            currency="INR",
            total_estimate=16000,
            per_person_estimate=8000,
            breakdown=[
                BudgetBreakdownItem(category="Accommodation", amount=8000, currency="INR"),
                BudgetBreakdownItem(category="Food & Dining", amount=4000, currency="INR"),
            ],
        ),
    )
    return assemble_research(draft, [make_source("s1")], req)


async def _create_retry_job(
    session_factory: async_sessionmaker[AsyncSession],
    req: TripRequirements,
    target_category: str,
) -> tuple[uuid.UUID, uuid.UUID]:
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
            target_category=target_category,
        )
        await session.commit()
        return trip.id, job.id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target_category", "expected_schema_name", "expected_op", "forbidden_keys"),
    [
        (
            "insights",
            "insights_recovery_draft",
            "research_category_insights",
            {
                "attractions",
                "restaurants",
                "accommodation",
                "transportation",
                "practical_info",
                "budget",
            },
        ),
        (
            "practical_info",
            "practical_info_recovery_draft",
            "research_category_practical_info",
            {"attractions", "restaurants", "accommodation", "transportation", "budget", "insights"},
        ),
        (
            "accommodation",
            "accommodation_recovery_draft",
            "research_category_accommodation",
            {
                "attractions",
                "restaurants",
                "transportation",
                "practical_info",
                "budget",
                "insights",
            },
        ),
        (
            "transportation",
            "transportation_recovery_draft",
            "research_category_transportation",
            {"attractions", "restaurants", "accommodation", "practical_info", "budget", "insights"},
        ),
        (
            "flights",
            "flights_recovery_draft",
            "research_category_flights",
            {
                "attractions",
                "restaurants",
                "accommodation",
                "practical_info",
                "budget",
                "transfers",
            },
        ),
        (
            "trains",
            "trains_recovery_draft",
            "research_category_trains",
            {
                "attractions",
                "restaurants",
                "accommodation",
                "practical_info",
                "budget",
                "transfers",
            },
        ),
        (
            "transfers",
            "transfers_recovery_draft",
            "research_category_transfers",
            {"attractions", "restaurants", "accommodation", "practical_info", "budget", "routes"},
        ),
    ],
)
async def test_category_retries_use_scoped_schemas_and_preserve_unrelated_sections(
    session_factory: async_sessionmaker[AsyncSession],
    target_category: str,
    expected_schema_name: str,
    expected_op: str,
    forbidden_keys: set[str],
) -> None:
    req = _requirements()
    base = _base_research_content(req)
    _trip_id, job_id = await _create_retry_job(session_factory, req, target_category)

    def _respond(op: str, _sname: str, _schema: dict[str, Any], _msgs: Any) -> dict[str, Any]:
        if op == "research_category_insights":
            return {
                "overview": "Jaipur blends royal palaces with bustling bazaars.",
                "highlights": ["Amber Fort", "City Palace", "Johari Bazaar"],
                "insights": [
                    {"title": "Getting Around", "detail": "Stay near MI Road or Old City."}
                ],
                "source_usage": [],
            }
        if op == "research_category_practical_info":
            return {
                "practical_info": {
                    "visa": None,
                    "safety": "Use registered cabs at night.",
                    "health": "Carry bottled water in summer.",
                    "money": None,
                    "connectivity": "Strong 4G/5G across Jaipur.",
                    "local_customs": None,
                    "best_time_to_visit": "November to February.",
                    "packing": None,
                    "source_ids": [],
                },
                "source_usage": [],
            }
        if op == "research_category_accommodation":
            return {
                "accommodation": {
                    "overview": "Verified stays near Bani Park and MI Road.",
                    "areas": [
                        {
                            "name": "Bani Park",
                            "description": "Quiet heritage district.",
                            "source_ids": [],
                        }
                    ],
                    "hotels": [
                        {
                            "id": "hotel-existing",
                            "name": "Existing Heritage Stay",
                            "area": "Bani Park",
                            "price_per_night": 3800,
                            "currency": "INR",
                            "source_ids": [],
                        },
                        {
                            "name": "Pearl Palace Heritage",
                            "area": "MI Road",
                            "price_per_night": 3200,
                            "currency": "INR",
                            "source_ids": [],
                        },
                    ],
                },
                "source_usage": [],
            }
        if op == "research_category_transportation":
            return {
                "transportation": {
                    "overview": "Frequent NH48 coaches, direct flights, and express rail.",
                    "options": [
                        {
                            "mode": "Bus",
                            "description": "RSRTC Volvo buses from Delhi.",
                            "source_ids": [],
                        }
                    ],
                    "routes": [
                        {
                            "mode": "Flight",
                            "departure_location": "New Delhi",
                            "arrival_location": "Jaipur",
                            "source_ids": [],
                        },
                        {
                            "mode": "Train",
                            "departure_location": "New Delhi",
                            "arrival_location": "Jaipur",
                            "source_ids": [],
                        },
                    ],
                    "transfers": [
                        {
                            "transfer_category": "airport_transfer",
                            "name": "Metro + Feeder Cab",
                            "description": "Metro link from central Jaipur.",
                            "source_ids": [],
                        }
                    ],
                },
                "source_usage": [],
            }
        if op == "research_category_flights":
            return {
                "routes": [
                    {
                        "mode": "Flight",
                        "departure_location": "New Delhi",
                        "arrival_location": "Jaipur",
                        "operator": "Invented Air 999",
                        "departure_time": "06:30",
                        "arrival_time": "07:25",
                        "price_amount": 9999,
                        "price_currency": "INR",
                        "source_ids": [],
                    }
                ],
                "source_usage": [],
            }
        if op == "research_category_trains":
            return {
                "routes": [
                    {
                        "mode": "Train",
                        "departure_location": "New Delhi",
                        "arrival_location": "Jaipur",
                        "operator": "Fabricated Rail",
                        "train_number": "99999",
                        "source_ids": [],
                    }
                ],
                "source_usage": [],
            }
        if op == "research_category_transfers":
            return {
                "transfers": [
                    {
                        "transfer_category": "local_taxi",
                        "name": "Updated App Cab Service",
                        "description": "24/7 app cabs available from station and airport.",
                        "source_ids": [],
                    }
                ],
                "source_usage": [],
            }
        raise AssertionError(f"Unexpected monolithic operation invoked: {op}")

    llm = _RecordingLLM(_respond)
    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag=target_category),
        llm=llm,
    )
    updated = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category=target_category,
        active_content=base,
    )

    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert call["operation"] == expected_op
    assert call["schema_name"] == expected_schema_name
    top_props = set((call["schema"].get("properties") or {}).keys())
    assert not (top_props & forbidden_keys)
    assert "destination_research" != call["schema_name"]

    # Attractions & budget unrelated items stay intact
    assert [a.name for a in updated.attractions] == ["Amber Fort"]
    assert any(b.category == "Food & Dining" for b in updated.budget.breakdown)

    if target_category == "practical_info":
        # Non-destructive merge kept previous visa/money while filling safety/health/connectivity
        assert updated.practical_info.visa == "No domestic visa required."
        assert updated.practical_info.money == "UPI and cards widely accepted."
        assert updated.practical_info.safety == "Use registered cabs at night."
        assert updated.practical_info.health == "Carry bottled water in summer."
        assert updated.overview == base.overview
    elif target_category == "accommodation":
        hotel_names = {h.name for h in updated.accommodation.hotels}
        assert "Pearl Palace Heritage" in hotel_names
        selected = next(
            h for h in updated.accommodation.hotels if h.name == "Existing Heritage Stay"
        )
        assert selected.is_selected is True
    elif target_category == "flights":
        modes = [r.mode.lower() for r in updated.transportation.routes]
        assert "flight" in modes
        # Trains, Bus, and Transfers were preserved non-destructively!
        assert any(r.id == "train-orig" and r.is_selected for r in updated.transportation.routes)
        assert any(r.id == "bus-orig" for r in updated.transportation.routes)
        assert any(t.id == "transfer-orig" for t in updated.transportation.transfers)
        # Task 1.6.1 safeguards still scrubbed uncorroborated airline/price/times
        flight_r = next(r for r in updated.transportation.routes if r.mode.lower() == "flight")
        assert flight_r.route_support_status == RouteSupportStatus.UNVERIFIED
        assert flight_r.schedule_status == ScheduleStatus.UNAVAILABLE
        assert flight_r.price_status == BookingPriceStatus.UNAVAILABLE
        assert flight_r.price_amount is None
        assert flight_r.confidence_status == DataConfidence.UNKNOWN
    elif target_category == "trains":
        # Flights, Bus, and Transfers preserved non-destructively!
        assert any(r.id == "flight-orig" for r in updated.transportation.routes)
        assert any(r.id == "bus-orig" for r in updated.transportation.routes)
        assert any(t.id == "transfer-orig" for t in updated.transportation.transfers)
        # Uncorroborated train number scrubbed by Task 1.6.1
        train_r = next(r for r in updated.transportation.routes if r.mode.lower() == "train")
        assert train_r.train_number is None
        assert train_r.route_support_status == RouteSupportStatus.UNVERIFIED
    elif target_category == "transfers":
        # All routes (flight, train, bus), options, overview preserved!
        assert [r.id for r in updated.transportation.routes] == [
            "flight-orig",
            "train-orig",
            "bus-orig",
        ]
        assert updated.transportation.overview == base.transportation.overview
        assert any(t.name == "Updated App Cab Service" for t in updated.transportation.transfers)
    elif target_category == "transportation":
        # Bus route from base preserved as sibling mode omitted from recovery routes!
        assert any(r.id == "bus-orig" for r in updated.transportation.routes)


@pytest.mark.asyncio
async def test_practical_info_retry_filters_unrelated_overview_from_prompt(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    base = _base_research_content(req)
    trip_id, job_id = await _create_retry_job(session_factory, req, "practical_info")

    async with session_factory() as session:
        session.add_all(
            [
                ResearchEvidence(
                    job_id=job_id,
                    provider="wikivoyage",
                    query="Jaipur wikivoyage guide",
                    section="overview",
                    title="Hawa Mahal Wikivoyage Listing",
                    url="https://en.wikivoyage.org/wiki/Jaipur#See",
                    domain="en.wikivoyage.org",
                    source_type="guide",
                    verification="estimated",
                    confidence=0.65,
                    content="Hawa Mahal attraction listing should not crowd practical prompt.",
                    retrieved_at=utcnow(),
                ),
                ResearchEvidence(
                    job_id=job_id,
                    provider="tavily",
                    query="Jaipur travel practical info visa safety money SIM connectivity",
                    section="practical",
                    title="Jaipur Practical Travel Guide",
                    url="https://tourism.example.com/jaipur-practical",
                    domain="tourism.example.com",
                    source_type="tourism",
                    verification="estimated",
                    confidence=0.8,
                    content="Airtel SIM cards are sold at Jaipur airport; carry light cotton.",
                    retrieved_at=utcnow(),
                ),
            ]
        )
        await session.commit()

    def _resp(*_args: Any) -> dict[str, Any]:
        return {
            "practical_info": {
                "visa": None,
                "safety": None,
                "health": None,
                "money": None,
                "connectivity": "Airtel SIM available at Jaipur Airport.",
                "local_customs": None,
                "best_time_to_visit": None,
                "packing": "Light cotton clothing.",
                "source_ids": [],
            },
            "source_usage": [],
        }

    llm = _RecordingLLM(_resp)
    # Use a pre-populated web mock that won't fail if practical queries return nothing extra
    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="pi"),
        llm=llm,
    )
    updated = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="practical_info",
        active_content=base,
    )
    user_prompt = llm.calls[0]["messages"][0]["content"]
    assert "Airtel SIM cards are sold at Jaipur airport" in user_prompt
    assert "Hawa Mahal attraction listing should not crowd practical prompt" not in user_prompt
    assert updated.practical_info.connectivity == "Airtel SIM available at Jaipur Airport."
    _ = trip_id


@pytest.mark.asyncio
async def test_empty_recovery_and_failed_generation_preserve_existing_data(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    base = _base_research_content(req)
    _trip_id, job_id = await _create_retry_job(session_factory, req, "accommodation")

    def _empty_acc(*_args: Any) -> dict[str, Any]:
        return {
            "accommodation": {"overview": "", "areas": [], "hotels": []},
            "source_usage": [],
        }

    # Note: Accommodation.overview has min_length=1 -> empty "" fails validation cleanly
    # without mutating active_content!
    llm_fail = _RecordingLLM(_empty_acc)
    executor_fail = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="fail"),
        llm=llm_fail,
    )
    with pytest.raises(AIResponseValidationError):
        await executor_fail.run(
            job_id,
            req,
            run_type="category_retry",
            target_category="accommodation",
            active_content=base,
        )
    # Existing base object stays completely unmutated
    assert len(base.accommodation.hotels) == 1
    assert base.accommodation.hotels[0].name == "Existing Heritage Stay"

    # Empty lists with valid overview preserve existing hotels instead of wiping them
    _t2, job2_id = await _create_retry_job(session_factory, req, "accommodation")
    llm_empty_list = _RecordingLLM(
        lambda *_a: {
            "accommodation": {"overview": "Central stay options.", "areas": [], "hotels": []},
            "source_usage": [],
        }
    )
    exec_empty = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="empty"),
        llm=llm_empty_list,
    )
    preserved = await exec_empty.run(
        job2_id,
        req,
        run_type="category_retry",
        target_category="accommodation",
        active_content=base,
    )
    assert len(preserved.accommodation.hotels) == 1
    assert preserved.accommodation.hotels[0].name == "Existing Heritage Stay"
    assert preserved.accommodation.hotels[0].is_selected is True


@pytest.mark.asyncio
async def test_concurrent_flights_and_trains_retries_preserve_both_updates(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    r1_content = _base_research_content(req)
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
        job_fl = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="flights",
            previous_result_id=r1.id,
        )
        await asyncio.sleep(0.01)
        job_tr = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="trains",
            previous_result_id=r1.id,
        )
        job_fl.status = ResearchJobStatus.PROCESSING
        job_fl.locked_by = "w1"
        job_tr.status = ResearchJobStatus.PROCESSING
        job_tr.locked_by = "w1"
        await session.commit()
        trip_id, job_fl_id, job_tr_id = trip.id, job_fl.id, job_tr.id

    worker = ResearchWorker(settings=_settings(), session_factory=session_factory, worker_id="w1")

    r_fl = r1_content.model_copy(
        update={
            "transportation": r1_content.transportation.model_copy(
                update={
                    "routes": [
                        TransportRouteOption(
                            id="flight-new-6e",
                            mode="Flight",
                            departure_location="New Delhi",
                            arrival_location="Jaipur",
                        ),
                        *[
                            r
                            for r in r1_content.transportation.routes
                            if r.mode.lower() != "flight"
                        ],
                    ]
                }
            )
        }
    )
    r_tr = r1_content.model_copy(
        update={
            "transportation": r1_content.transportation.model_copy(
                update={
                    "routes": [
                        TransportRouteOption(
                            id="train-new-vb",
                            mode="Train",
                            departure_location="New Delhi",
                            arrival_location="Jaipur",
                        ),
                        *[r for r in r1_content.transportation.routes if r.mode.lower() != "train"],
                    ]
                }
            )
        }
    )

    await worker._complete(job_fl_id, r_fl)
    await worker._complete(job_tr_id, r_tr)

    async with session_factory() as session:
        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        assert active is not None
        merged = ResearchContent.model_validate({**active.result, "sources": active.sources})
        route_ids = {r.id for r in merged.transportation.routes}
        # BOTH concurrent flight and train updates plus existing bus & transfer survived!
        assert "flight-new-6e" in route_ids
        assert "train-new-vb" in route_ids
        assert "bus-orig" in route_ids
        assert any(t.id == "transfer-orig" for t in merged.transportation.transfers)


def _ev(section: str, url: str, content: str) -> ResearchEvidence:
    return ResearchEvidence(
        job_id=uuid.uuid4(),
        provider="tavily",
        query=f"{section} query",
        section=section,
        title=f"{section} guide",
        url=url,
        domain="example.com",
        source_type="guide",
        verification="estimated",
        confidence=0.8,
        content=content,
        retrieved_at=utcnow(),
    )


@pytest.mark.asyncio
async def test_all_seven_recovery_helpers_handle_empty_evidence_without_llm_call() -> None:
    llm = _RecordingLLM(lambda *_a: (_ for _ in ()).throw(AssertionError("LLM should not run")))
    brief = build_brief(_requirements())
    unrelated = [_ev("attractions", "https://example.com/att", "Amber Fort landmark.")]
    helpers_and_types: list[tuple[Any, type[Any]]] = [
        (recover_insights_from_evidence, InsightsRecoveryDraft),
        (recover_practical_info_from_evidence, PracticalInfoRecoveryDraft),
        (recover_accommodation_from_evidence, AccommodationRecoveryDraft),
        (recover_transportation_from_evidence, TransportationRecoveryDraft),
        (recover_flights_from_evidence, FlightsRecoveryDraft),
        (recover_trains_from_evidence, TrainsRecoveryDraft),
        (recover_transfers_from_evidence, TransfersRecoveryDraft),
    ]
    for helper, expected_cls in helpers_and_types:
        for items in ([], unrelated):
            draft, comp = await helper(provider=llm, brief=brief, sources=[], evidence_items=items)
            assert isinstance(draft, expected_cls)
            assert comp.data == {}
    assert llm.calls == []


@pytest.mark.asyncio
async def test_select_scoped_evidence_never_falls_back_to_unrelated_categories() -> None:
    unrelated = [
        _ev("accommodation", "https://example.com/hotel", "Hotel Palace stay."),
        _ev("attractions", "https://example.com/att", "Fort sightseeing."),
        _ev("overview", "https://example.com/ov", "City overview."),
        _ev("costs", "https://example.com/cost", "Average daily budget."),
    ]
    assert (
        _select_scoped_evidence(
            unrelated,
            primary_sections=frozenset({"flights"}),
            secondary_sections=frozenset({"flights", "transportation"}),
        )
        == []
    )
    unclassified = _ev("general", "https://example.com/gen", "General corridor note.")
    selected = _select_scoped_evidence(
        [*unrelated, unclassified],
        primary_sections=frozenset({"trains"}),
        secondary_sections=frozenset({"trains", "transportation"}),
    )
    assert selected == [unclassified]

    llm = _RecordingLLM(lambda *_a: (_ for _ in ()).throw(AssertionError("LLM should not run")))
    brief = build_brief(_requirements())
    fl_draft, fl_comp = await recover_flights_from_evidence(
        provider=llm, brief=brief, sources=[], evidence_items=unrelated
    )
    assert fl_draft.routes == [] and fl_comp.data == {}
    assert llm.calls == []


def test_accommodation_evidence_prioritization_scenarios() -> None:
    acc = _ev("accommodation", "https://example.com/h", "Pearl Palace Heritage hotel room.")
    cost = _ev("costs", "https://example.com/c", "Midrange stays cost INR 3500 per night.")
    ov = _ev("overview", "https://example.com/o", "Jaipur is the Pink City.")
    att = _ev("attractions", "https://example.com/a", "Hawa Mahal monument.")

    pri = frozenset({"accommodation", "hotels", "costs"})
    sec = frozenset({"overview"})
    sup = frozenset({"overview"})

    # 1. Accommodation-only
    assert _select_scoped_evidence(
        [acc, att], primary_sections=pri, secondary_sections=sec, supplementary_sections=sup
    ) == [acc]
    # 2. Costs-only
    assert _select_scoped_evidence(
        [cost, att], primary_sections=pri, secondary_sections=sec, supplementary_sections=sup
    ) == [cost]
    # 3. Both accommodation and costs included together (unrelated attractions excluded)
    both = _select_scoped_evidence(
        [acc, cost, att], primary_sections=pri, secondary_sections=sec, supplementary_sections=sup
    )
    assert acc in both and cost in both and att not in both
    # 4a. Overview-only fallback works when neither accommodation nor costs exist
    assert _select_scoped_evidence(
        [ov, att], primary_sections=pri, secondary_sections=sec, supplementary_sections=sup
    ) == [ov]
    # 4b. Rich accommodation + costs (>=2000 chars) is NOT crowded by overview
    rich_acc = [
        _ev("accommodation", f"https://example.com/h/{i}", "Hotel stay details " + ("x" * 240))
        for i in range(10)
    ]
    rich_res = _select_scoped_evidence(
        [*rich_acc, cost, ov],
        primary_sections=pri,
        secondary_sections=sec,
        supplementary_sections=sup,
    )
    assert ov not in rich_res and cost in rich_res


@pytest.mark.asyncio
async def test_insights_retry_remaps_and_validates_source_ids(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    base = _base_research_content(req)
    _trip_id, job_id = await _create_retry_job(session_factory, req, "insights")
    target_url = "https://tourism.example.com/jaipur-insights"
    new_sid = source_id_for_url(target_url)

    async with session_factory() as session:
        session.add(
            ResearchEvidence(
                job_id=job_id,
                provider="tavily",
                query="Jaipur insights",
                section="overview",
                title="Jaipur Seasonal Insights",
                url=target_url,
                domain="tourism.example.com",
                source_type="tourism",
                verification="estimated",
                confidence=0.85,
                content="November to February offers cool sightseeing weather.",
                retrieved_at=utcnow(),
            )
        )
        await session.commit()

    class _EmptyWeb(_ScopedWeb):
        async def search(self, *, query: str, **_: Any) -> WebSearchResponse:
            return WebSearchResponse(
                query=query, provider="tavily", results=[], retrieved_at=utcnow()
            )

    llm = _RecordingLLM(
        lambda *_a: {
            "overview": "Jaipur is vibrant in winter.",
            "highlights": ["Winter festivals"],
            "insights": [
                {
                    "title": "Seasonality",
                    "detail": "Visit between November and February.",
                    "source_ids": [new_sid, "s_invented_999"],
                },
                {
                    "title": "Unbacked",
                    "detail": "Only invented source.",
                    "source_ids": ["s_invented_only"],
                },
            ],
            "source_usage": [],
        }
    )
    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_EmptyWeb(),
        llm=llm,
    )
    updated = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="insights",
        active_content=base,
    )
    seasonality = next(i for i in updated.insights if i.title == "Seasonality")
    unbacked = next(i for i in updated.insights if i.title == "Unbacked")
    assert seasonality.source_ids == [new_sid]
    assert "s_invented_999" not in seasonality.source_ids
    assert any(ref.source_id == new_sid for ref in seasonality.evidence_refs)
    assert unbacked.source_ids == []


@pytest.mark.asyncio
async def test_flight_and_train_retries_preserve_routes_on_edge_cases_and_clear_infeasible(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    base = _base_research_content(req)

    # 1. SKIPPED (departure_location missing) -> preserves existing flight-orig & train-orig
    no_origin_req = _requirements(departure_location=None)
    _t1, j_skip = await _create_retry_job(session_factory, no_origin_req, "flights")
    async with session_factory() as session:
        session.add(
            ResearchEvidence(
                job_id=j_skip,
                provider="tavily",
                query="flights",
                section="flights",
                title="Flights",
                url="https://example.com/fl-skip",
                domain="example.com",
                source_type="transport",
                verification="estimated",
                confidence=0.8,
                content="General flight info.",
                retrieved_at=utcnow(),
            )
        )
        await session.commit()
    exec_skip = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="skip"),
        llm=_RecordingLLM(lambda *_a: {"routes": [], "source_usage": []}),
    )
    res_skip = await exec_skip.run(
        j_skip,
        no_origin_req,
        run_type="category_retry",
        target_category="flights",
        active_content=base,
    )
    assert any(r.id == "flight-orig" for r in res_skip.transportation.routes)
    assert any(r.id == "train-orig" for r in res_skip.transportation.routes)

    # 2. Empty-evidence recovery (no rail evidence -> LLM skipped) ->
    #    preserves existing train-orig & flight-orig!
    _t2, j_empty = await _create_retry_job(session_factory, req, "trains")

    class _OnlyAttractionsWeb(_ScopedWeb):
        async def search(self, *, query: str, **_: Any) -> WebSearchResponse:
            return WebSearchResponse(
                query=query, provider="tavily", results=[], retrieved_at=utcnow()
            )

    exec_empty = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_OnlyAttractionsWeb(),
        llm=_RecordingLLM(lambda *_a: (_ for _ in ()).throw(AssertionError("LLM should not run"))),
    )
    async with session_factory() as session:
        session.add(_ev("attractions", "https://example.com/only-att", "Fort landmark."))
        session.add(
            ResearchEvidence(
                job_id=j_empty,
                provider="tavily",
                query="att",
                section="attractions",
                title="Att",
                url="https://example.com/only-att-2",
                domain="example.com",
                source_type="guide",
                verification="estimated",
                confidence=0.8,
                content="Fort landmark.",
                retrieved_at=utcnow(),
            )
        )
        await session.commit()

    res_empty = await exec_empty.run(
        j_empty, req, run_type="category_retry", target_category="trains", active_content=base
    )
    assert any(r.id == "train-orig" for r in res_empty.transportation.routes)
    assert any(r.id == "flight-orig" for r in res_empty.transportation.routes)

    # 3. Unavailable provider -> fails cleanly without mutating base
    _t3, j_unavail = await _create_retry_job(session_factory, req, "flights")

    class _FailingLLM(_RecordingLLM):
        async def complete_json(self, **_: Any) -> LLMCompletion:
            raise LLMProviderFailure(
                "Groq down",
                provider="groq",
                model="openai/gpt-oss-120b",
                category=LLMErrorCategory.SERVER,
            )

    exec_fail = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="unavail"),
        llm=_FailingLLM(lambda *_a: {}),
    )
    with pytest.raises(LLMProviderFailure):
        await exec_fail.run(
            j_unavail,
            req,
            run_type="category_retry",
            target_category="flights",
            active_content=base,
        )
    assert any(r.id == "flight-orig" for r in base.transportation.routes)

    # 4. Positively INFEASIBLE rail corridor (New Delhi -> Bali) ->
    #    clears rail while preserving flights!
    bali_req = _requirements(destination="Bali", departure_location="New Delhi")
    _t4, j_infeas = await _create_retry_job(session_factory, bali_req, "trains")
    async with session_factory() as session:
        session.add(
            ResearchEvidence(
                job_id=j_infeas,
                provider="tavily",
                query="trains",
                section="trains",
                title="Rail Bali",
                url="https://example.com/rail-bali",
                domain="example.com",
                source_type="transport",
                verification="estimated",
                confidence=0.8,
                content="No train exists from India to Bali island.",
                retrieved_at=utcnow(),
            )
        )
        await session.commit()
    exec_infeas = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="infeas"),
        llm=_RecordingLLM(lambda *_a: {"routes": [], "source_usage": []}),
    )
    res_infeas = await exec_infeas.run(
        j_infeas, bali_req, run_type="category_retry", target_category="trains", active_content=base
    )
    assert not any(r.mode.lower() == "train" for r in res_infeas.transportation.routes)
    assert any(r.id == "flight-orig" for r in res_infeas.transportation.routes)


@pytest.mark.asyncio
async def test_concurrent_transportation_retry_uses_slice_and_does_not_restore_stale_data(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _requirements()
    r1_content = _base_research_content(req)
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
        job_fl = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="flights",
            previous_result_id=r1.id,
        )
        await asyncio.sleep(0.01)
        job_tp = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="transportation",
            previous_result_id=r1.id,
        )
        job_fl.status = ResearchJobStatus.PROCESSING
        job_fl.locked_by = "w1"
        job_tp.status = ResearchJobStatus.PROCESSING
        job_tp.locked_by = "w1"
        await session.commit()
        trip_id, job_fl_id, job_tp_id = trip.id, job_fl.id, job_tp.id

    # Job A (flights) finishes first -> updates flights to flight-new-6e (R2)
    r_fl = r1_content.model_copy(
        update={
            "transportation": r1_content.transportation.model_copy(
                update={
                    "routes": [
                        TransportRouteOption(
                            id="flight-new-6e",
                            mode="Flight",
                            departure_location="New Delhi",
                            arrival_location="Jaipur",
                        ),
                        *[
                            r
                            for r in r1_content.transportation.routes
                            if r.mode.lower() != "flight"
                        ],
                    ]
                }
            )
        }
    )

    # Job B (transportation retry started from stale R1) recovers ONLY Train (omitting Flight)
    exec_tp = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="tp-concurrent"),
        llm=_RecordingLLM(
            lambda *_a: {
                "transportation": {
                    "overview": "Updated rail and road overview.",
                    "options": [],
                    "routes": [
                        {
                            "id": "train-new-vb",
                            "mode": "Train",
                            "departure_location": "New Delhi",
                            "arrival_location": "Jaipur",
                            "source_ids": [],
                        }
                    ],
                    "transfers": [],
                },
                "source_usage": [],
            }
        ),
    )
    r_tp = await exec_tp.run(
        job_tp_id,
        req,
        run_type="category_retry",
        target_category="transportation",
        active_content=r1_content,
    )
    # r_tp.transportation carries R1's stale flight-orig; _recovered_transport_slice does not.
    assert any(r.id == "flight-orig" for r in r_tp.transportation.routes)

    worker = ResearchWorker(settings=_settings(), session_factory=session_factory, worker_id="w1")
    await worker._complete(job_fl_id, r_fl)
    await worker._complete(job_tp_id, r_tp)

    async with session_factory() as session:
        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        assert active is not None
        merged = ResearchContent.model_validate({**active.result, "sources": active.sources})
        route_ids = {r.id for r in merged.transportation.routes}
        # Newer R2 flight-new-6e is preserved (stale R1 flight-orig was NOT restored!)
        assert "flight-new-6e" in route_ids
        assert "flight-orig" not in route_ids
        assert "train-new-vb" in route_ids
        assert "bus-orig" in route_ids
        assert any(t.id == "transfer-orig" for t in merged.transportation.transfers)


@pytest.mark.asyncio
async def test_general_transportation_retry_excludes_unrecovered_synthetic_modes(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """General transportation retries must only apply explicitly recovered modes,
    never synthetic fallback routes produced by BookingResearchOrchestrator.normalize_all()."""
    from planmytravel.ai.research.booking.orchestrator import (
        BookingResearchBundle,
        BookingResearchOrchestrator,
    )

    req = _requirements()
    synthetic_flight = TransportRouteOption(
        id="flight-synth",
        mode="Flight",
        departure_location="New Delhi",
        arrival_location="Jaipur",
    )
    synthetic_train = TransportRouteOption(
        id="train-synth",
        mode="Train",
        departure_location="New Delhi",
        arrival_location="Jaipur",
    )
    synthetic_bus = TransportRouteOption(
        id="bus-synth",
        mode="Bus",
        departure_location="New Delhi",
        arrival_location="Jaipur",
    )

    def _fake_normalize_all(**_kwargs: Any) -> BookingResearchBundle:
        return BookingResearchBundle(
            hotels=[],
            routes=[synthetic_flight, synthetic_train, synthetic_bus],
            transfers=[],
        )

    monkeypatch.setattr(
        BookingResearchOrchestrator, "normalize_all", staticmethod(_fake_normalize_all)
    )

    async def _run_case(
        *,
        existing_routes: list[TransportRouteOption],
        recovered_routes: list[dict[str, Any]],
    ) -> ResearchContent:
        base = _base_research_content(req).model_copy(
            update={
                "transportation": Transportation(
                    overview="Initial overview",
                    options=[],
                    routes=existing_routes,
                    transfers=[],
                )
            }
        )
        _, job_id = await _create_retry_job(
            session_factory, req=req, target_category="transportation"
        )
        executor = ResearchExecutor(
            settings=_settings(),
            session_factory=session_factory,
            web=_ScopedWeb(url_tag=f"tp-iso-{len(recovered_routes)}"),
            llm=_RecordingLLM(
                lambda *_a: {
                    "transportation": {
                        "overview": "Updated overview",
                        "options": [],
                        "routes": recovered_routes,
                        "transfers": [],
                    },
                    "source_usage": [],
                }
            ),
        )
        return await executor.run(
            job_id,
            req,
            run_type="category_retry",
            target_category="transportation",
            active_content=base,
        )

    # 1. Recovery returns only Flight -> normalize_all emits Flight + synthetic Train/Bus.
    #    Only Flight may enter; existing train-orig stays intact, synthetic Train/Bus are excluded.
    train_orig = TransportRouteOption(
        id="train-orig",
        mode="Train",
        departure_location="New Delhi",
        arrival_location="Jaipur",
    )
    flight_orig = TransportRouteOption(
        id="flight-orig",
        mode="Flight",
        departure_location="New Delhi",
        arrival_location="Jaipur",
    )
    res_flight_only = await _run_case(
        existing_routes=[train_orig],
        recovered_routes=[
            {
                "id": "flight-rec",
                "mode": "Flight",
                "departure_location": "New Delhi",
                "arrival_location": "Jaipur",
                "source_ids": [],
            }
        ],
    )
    assert {r.id for r in res_flight_only.transportation.routes} == {"flight-synth", "train-orig"}
    assert res_flight_only._recovered_transport_slice is not None
    assert {r.id for r in res_flight_only._recovered_transport_slice.routes} == {"flight-synth"}

    # 2. Recovery returns only Train -> normalize_all emits Train + synthetic Flight/Bus.
    #    Only Train may enter; existing flight-orig stays intact, no synthetic Flight/Bus added.
    res_train_only = await _run_case(
        existing_routes=[flight_orig],
        recovered_routes=[
            {
                "id": "train-rec",
                "mode": "Train",
                "departure_location": "New Delhi",
                "arrival_location": "Jaipur",
                "source_ids": [],
            }
        ],
    )
    assert {r.id for r in res_train_only.transportation.routes} == {"train-synth", "flight-orig"}
    assert res_train_only._recovered_transport_slice is not None
    assert {r.id for r in res_train_only._recovered_transport_slice.routes} == {"train-synth"}

    # 3. Recovery returns no routes -> existing routes remain unchanged; slice has no routes.
    res_empty = await _run_case(
        existing_routes=[flight_orig, train_orig],
        recovered_routes=[],
    )
    assert {r.id for r in res_empty.transportation.routes} == {"flight-orig", "train-orig"}
    assert res_empty._recovered_transport_slice is not None
    assert res_empty._recovered_transport_slice.routes == []

    # 4. Recovery returns multiple explicit modes (Flight + Bus) -> both applied;
    #    unrecovered train-orig stays intact.
    res_multi = await _run_case(
        existing_routes=[train_orig],
        recovered_routes=[
            {
                "id": "flight-rec",
                "mode": "Flight",
                "departure_location": "New Delhi",
                "arrival_location": "Jaipur",
                "source_ids": [],
            },
            {
                "id": "bus-rec",
                "mode": "Bus",
                "departure_location": "New Delhi",
                "arrival_location": "Jaipur",
                "source_ids": [],
            },
        ],
    )
    assert {r.id for r in res_multi.transportation.routes} == {
        "flight-synth",
        "bus-synth",
        "train-orig",
    }
    assert res_multi._recovered_transport_slice is not None
    assert {r.id for r in res_multi._recovered_transport_slice.routes} == {
        "flight-synth",
        "bus-synth",
    }


def test_concurrent_category_snapshots_and_last_researched_at_freshness() -> None:
    """Concurrent category retry merges must never overwrite newer category_snapshots
    or regress top-level last_researched_at."""
    t_old = utcnow() - timedelta(minutes=10)
    t_mid = utcnow() - timedelta(minutes=5)
    t_new = utcnow()

    req_old = _requirements(budget=Budget(amount=50000, currency="INR", basis=BudgetBasis.TOTAL))
    req_new = _requirements(budget=Budget(amount=90000, currency="INR", basis=BudgetBasis.TOTAL))
    base = _base_research_content(req_old)

    snap_old_insights = extract_category_snapshot(req_old, "insights")
    snap_new_insights = extract_category_snapshot(req_new, "insights")
    snap_old_flights = extract_category_snapshot(req_old, "flights")
    snap_new_flights = extract_category_snapshot(req_new, "flights")

    # 1. Incoming snapshot timestamp newer than latest -> snapshot updated.
    latest_1 = base.model_copy(
        update={
            "last_researched_at": t_old,
            "category_snapshots": {"insights": snap_old_insights},
            "category_statuses": [
                CategoryResearchStatus(category="insights", last_researched_at=t_old)
            ],
        }
    )
    retried_1 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {"insights": snap_new_insights},
            "category_statuses": [
                CategoryResearchStatus(category="insights", last_researched_at=t_new)
            ],
        }
    )
    merged_1 = _merge_concurrent_category_retry(
        latest_content=latest_1, retried_content=retried_1, target_category="insights"
    )
    assert merged_1.category_snapshots["insights"] == snap_new_insights
    assert merged_1.last_researched_at == t_new

    # 2. Incoming snapshot timestamp older than latest -> newer snapshot preserved;
    #    last_researched_at does not regress.
    latest_2 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {"insights": snap_new_insights},
            "category_statuses": [
                CategoryResearchStatus(category="insights", last_researched_at=t_new)
            ],
        }
    )
    retried_2 = base.model_copy(
        update={
            "last_researched_at": t_old,
            "category_snapshots": {"insights": snap_old_insights},
            "category_statuses": [
                CategoryResearchStatus(category="insights", last_researched_at=t_old)
            ],
        }
    )
    merged_2 = _merge_concurrent_category_retry(
        latest_content=latest_2, retried_content=retried_2, target_category="insights"
    )
    assert merged_2.category_snapshots["insights"] == snap_new_insights
    assert merged_2.last_researched_at == t_new

    # 3. Missing existing snapshot -> incoming snapshot copied even when timestamp is older.
    latest_3 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {},
            "category_statuses": [],
        }
    )
    merged_3 = _merge_concurrent_category_retry(
        latest_content=latest_3, retried_content=retried_2, target_category="insights"
    )
    assert merged_3.category_snapshots["insights"] == snap_old_insights
    assert merged_3.last_researched_at == t_new

    # 4. Concurrent transportation retry does not overwrite newer flights snapshot,
    #    while copying missing trains snapshot.
    snap_trains = extract_category_snapshot(req_old, "trains")
    snap_tp_new = extract_category_snapshot(req_new, "transportation")
    latest_4 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {"flights": snap_new_flights},
            "category_statuses": [
                CategoryResearchStatus(category="flights", last_researched_at=t_new)
            ],
        }
    )
    retried_4 = base.model_copy(
        update={
            "last_researched_at": t_mid,
            "category_snapshots": {
                "transportation": snap_tp_new,
                "flights": snap_old_flights,
                "trains": snap_trains,
            },
            "category_statuses": [
                CategoryResearchStatus(category="transportation", last_researched_at=t_mid),
                CategoryResearchStatus(category="flights", last_researched_at=t_old),
                CategoryResearchStatus(category="trains", last_researched_at=t_mid),
            ],
        }
    )
    merged_4 = _merge_concurrent_category_retry(
        latest_content=latest_4, retried_content=retried_4, target_category="transportation"
    )
    assert merged_4.category_snapshots["flights"] == snap_new_flights
    assert merged_4.category_snapshots["transportation"] == snap_tp_new
    assert merged_4.category_snapshots["trains"] == snap_trains
    assert merged_4.last_researched_at == t_new

    # 5. Existing subordinate snapshot without category-specific timestamp is preserved.
    latest_5 = base.model_copy(
        update={
            "last_researched_at": t_old,
            "category_snapshots": {"flights": snap_new_flights},
            "category_statuses": [],
        }
    )
    retried_5 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {"flights": snap_old_flights},
            "category_statuses": [
                CategoryResearchStatus(category="flights", last_researched_at=t_new)
            ],
        }
    )
    merged_5 = _merge_concurrent_category_retry(
        latest_content=latest_5, retried_content=retried_5, target_category="transportation"
    )
    assert merged_5.category_snapshots["flights"] == snap_new_flights
    assert merged_5.last_researched_at == t_new

    # 6. Incoming subordinate snapshot without category-specific timestamp cannot overwrite.
    latest_6 = base.model_copy(
        update={
            "last_researched_at": t_mid,
            "category_snapshots": {"flights": snap_new_flights},
            "category_statuses": [
                CategoryResearchStatus(category="flights", last_researched_at=t_mid)
            ],
        }
    )
    retried_6 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {"flights": snap_old_flights},
            "category_statuses": [],
        }
    )
    merged_6 = _merge_concurrent_category_retry(
        latest_content=latest_6, retried_content=retried_6, target_category="transportation"
    )
    assert merged_6.category_snapshots["flights"] == snap_new_flights
    assert merged_6.last_researched_at == t_new

    # 7. Newer global last_researched_at alone cannot make an older category snapshot fresher.
    latest_7 = base.model_copy(
        update={
            "last_researched_at": t_mid,
            "category_snapshots": {"insights": snap_new_insights},
            "category_statuses": [
                CategoryResearchStatus(category="insights", last_researched_at=t_mid)
            ],
        }
    )
    retried_7 = base.model_copy(
        update={
            "last_researched_at": t_new,
            "category_snapshots": {"insights": snap_old_insights},
            "category_statuses": [
                CategoryResearchStatus(category="insights", last_researched_at=t_old)
            ],
        }
    )
    merged_7 = _merge_concurrent_category_retry(
        latest_content=latest_7, retried_content=retried_7, target_category="insights"
    )
    assert merged_7.category_snapshots["insights"] == snap_new_insights
    assert merged_7.last_researched_at == t_new


@pytest.mark.asyncio
async def test_private_attr_recovered_transport_slice_worker_lifecycle(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """_recovered_transport_slice must survive model_copy, be excluded from model_dump,
    be consumed during ResearchWorker._complete(), and never leak into persisted DB JSON."""
    req = _requirements()
    r1_content = _base_research_content(req)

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
        r1_row = await results.add(
            job_id=full_job.id,
            trip_id=trip.id,
            result=payload,
            sources=sources,
            schema_version=r1_content.schema_version,
            is_active=True,
        )
        job = await jobs.create(
            trip_id=trip.id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="flights",
            previous_result_id=r1_row.id,
        )
        job.status = ResearchJobStatus.PROCESSING
        job.locked_by = "w1"
        await session.commit()
        trip_id, job_id = trip.id, job.id

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="slice-priv"),
        llm=_RecordingLLM(
            lambda *_a: {
                "routes": [
                    {
                        "id": "flight-priv-1",
                        "mode": "Flight",
                        "departure_location": "New Delhi",
                        "arrival_location": "Jaipur",
                        "source_ids": [],
                    }
                ],
                "source_usage": [],
            }
        ),
    )
    retried = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="flights",
        active_content=r1_content,
    )
    assert retried._recovered_transport_slice is not None
    copied = retried.model_copy(update={"overview": "copied"})
    assert copied._recovered_transport_slice is not None
    dumped = retried.model_dump(mode="json")
    assert "_recovered_transport_slice" not in dumped
    assert "recovered_transport_slice" not in dumped

    worker = ResearchWorker(settings=_settings(), session_factory=session_factory, worker_id="w1")
    await worker._complete(job_id, retried)

    async with session_factory() as session:
        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        assert active is not None
        assert "_recovered_transport_slice" not in active.result
        assert "recovered_transport_slice" not in active.result


@pytest.mark.asyncio
async def test_destination_insight_evidence_references_all_cases(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify DestinationInsight source_ids defaulting, FACT evidence_ref generation,
    invalid source_id filtering, existing evidence_ref preservation, and retry remapping."""
    req = _requirements()
    src = make_source("src-valid")
    existing_ref = EvidenceRef(
        source_id="src-valid",
        claim_type=EvidenceClaimType.FACT,
        status=EvidenceCoverageStatus.VERIFIED,
    )

    # 1. Backward compatibility: older insight dict without source_ids key
    old_ins = DestinationInsight.model_validate({"title": "Legacy", "detail": "Old record"})
    assert old_ins.source_ids == []

    # 2-5. attach_research_evidence_refs across valid, invalid, mixed, and existing refs
    content = _base_research_content(req).model_copy(
        update={
            "sources": [src],
            "insights": [
                DestinationInsight(title="Valid", detail="Grounded", source_ids=["src-valid"]),
                DestinationInsight(title="Invalid", detail="Bogus", source_ids=["src-missing"]),
                DestinationInsight(
                    title="Mixed",
                    detail="Partial",
                    source_ids=["src-valid", "src-missing"],
                ),
                DestinationInsight(
                    title="PreAttached",
                    detail="Kept",
                    source_ids=[],
                    evidence_refs=[existing_ref],
                ),
            ],
        }
    )
    attached = attach_research_evidence_refs(content)
    by_title = {i.title: i for i in attached.insights}

    assert [r.source_id for r in by_title["Valid"].evidence_refs] == ["src-valid"]
    assert all(r.claim_type == EvidenceClaimType.FACT for r in by_title["Valid"].evidence_refs)

    assert by_title["Invalid"].evidence_refs == []

    assert [r.source_id for r in by_title["Mixed"].evidence_refs] == ["src-valid"]

    assert by_title["PreAttached"].evidence_refs == [existing_ref]

    # 6. End-to-end insights retry keeps valid canonical source_id and attaches FACT EvidenceRef
    base = _base_research_content(req)
    _, job_id = await _create_retry_job(session_factory, req=req, target_category="insights")
    expected_sid = source_id_for_url("https://example.com/jaipur-insights")
    async with session_factory() as session:
        ev = _ev("overview", "https://example.com/jaipur-insights", "Best visited Nov-Feb.")
        ev.job_id = job_id
        session.add(ev)
        await session.commit()

    executor = ResearchExecutor(
        settings=_settings(),
        session_factory=session_factory,
        web=_ScopedWeb(url_tag="ins-remap"),
        llm=_RecordingLLM(
            lambda *_a: {
                "overview": "Jaipur overview.",
                "highlights": ["Pink City"],
                "insights": [
                    {
                        "title": "Climate",
                        "detail": "Best visited Nov-Feb.",
                        "source_ids": [expected_sid, "s_invented_999"],
                    }
                ],
                "source_usage": [],
            }
        ),
    )
    res_ins = await executor.run(
        job_id,
        req,
        run_type="category_retry",
        target_category="insights",
        active_content=base,
    )
    assert len(res_ins.insights) == 1
    assert res_ins.insights[0].source_ids == [expected_sid]
    assert [r.source_id for r in res_ins.insights[0].evidence_refs] == [expected_sid]
    assert res_ins.insights[0].evidence_refs[0].claim_type == EvidenceClaimType.FACT
