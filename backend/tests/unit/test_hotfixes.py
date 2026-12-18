"""Focused regression tests for Task P0.2 — Data-Loss, Persistence & Provenance Hotfixes."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from planmytravel.ai.llm.errors import LLMCompletionTruncatedError
from planmytravel.ai.research.engine import assemble_research, attach_research_evidence_refs
from planmytravel.ai.research.sources import normalize_url, source_id_for_url
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import InvalidStateTransitionError
from planmytravel.db.base import Base, utcnow
from planmytravel.models.itinerary import (
    Itinerary,
    ItineraryGenerationJob,
    ItineraryJobStatus,
    ItineraryStatus,
)
from planmytravel.models.research import (
    ResearchEvidence,
    ResearchJob,
    ResearchJobStatus,
    ResearchRunType,
)
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.evidence import (
    _status_from_source,
    canonical_source_id,
    normalize_evidence_url,
)
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.repositories.research import ResearchJobRepository, ResearchResultRepository
from planmytravel.schemas.evidence import (
    EvidenceCoverageStatus,
    EvidenceSource,
    EvidenceSourceType,
    EvidenceTrustLevel,
)
from planmytravel.schemas.itinerary import ItineraryCreateRequest, ItineraryUpdateRequest
from planmytravel.schemas.requirements import Budget, BudgetBasis, TripRequirements
from planmytravel.schemas.research import (
    Attraction,
    ResearchSource,
    SourceCategory,
    VerificationStatus,
)
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.worker.runner import ResearchWorker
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
    yield factory
    await engine.dispose()


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "research_max_sources": 20,
    }
    values.update(overrides)
    return Settings(**values)


def _complete_requirements(destination: str = "Jaipur") -> TripRequirements:
    return TripRequirements(
        destination=destination,
        departure_location="Delhi",
        duration_days=4,
        travellers=2,
        budget=Budget(amount=40000, currency="INR", basis=BudgetBasis.TOTAL),
        interests=["history", "food"],
        travel_dates={"precision": "flexible", "description": "Next month"},  # type: ignore[arg-type]
    )


async def _seed_trip(
    factory: async_sessionmaker[AsyncSession],
    *,
    requirements: TripRequirements | None = None,
    status: TripStatus = TripStatus.CONFIRMED,
) -> tuple[uuid.UUID, uuid.UUID]:
    req = requirements or _complete_requirements()
    async with factory() as session:
        trip = Trip(
            guest_session_id=uuid.uuid4(),
            status=status,
            requirements=req.model_dump(mode="json"),
        )
        session.add(trip)
        await session.commit()
        return trip.id, trip.guest_session_id


# ---------------------------------------------------------------------------
# F-01: Failed category_retry must NEVER overwrite active complete research
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_f01_failed_category_retry_preserves_active_complete_research(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _complete_requirements("Japan")
    trip_id, _ = await _seed_trip(session_factory, requirements=req)
    complete_content = assemble_research(make_draft(), [make_source()], req)

    async with session_factory() as session:
        jobs = ResearchJobRepository(session)
        results = ResearchResultRepository(session)

        full_job = await jobs.create(trip_id=trip_id, max_attempts=2)
        await jobs.mark_completed(job=full_job)
        payload = complete_content.model_dump(mode="json")
        src_list = payload.pop("sources", [])
        r1 = await results.add(
            job_id=full_job.id,
            trip_id=trip_id,
            result=payload,
            sources=src_list,
            schema_version=complete_content.schema_version,
            is_active=True,
        )

        retry_job = await jobs.create(
            trip_id=trip_id,
            max_attempts=2,
            run_type=ResearchRunType.CATEGORY_RETRY,
            target_category="pricing",
            previous_result_id=r1.id,
        )
        retry_job.status = ResearchJobStatus.PROCESSING
        retry_job.locked_by = "w1"
        retry_job.attempts = 1
        session.add(
            ResearchEvidence(
                job_id=retry_job.id,
                provider="tavily",
                query="Japan trip costs",
                section="costs",
                title="Cost Guide",
                url="https://example.com/japan-costs",
                domain="example.com",
                source_type="guide",
                verification="estimated",
                confidence=0.7,
                content="Hotels start around JPY 12,000 per night.",
                retrieved_at=utcnow(),
            )
        )
        await session.commit()
        r1_id, retry_job_id = r1.id, retry_job.id

    worker = ResearchWorker(settings=_settings(), session_factory=session_factory, worker_id="w1")
    await worker._handle_failure(
        retry_job_id,
        LLMCompletionTruncatedError(
            "truncated output",
            provider="groq",
            model="openai/gpt-oss-120b",
            finish_reason="length",
            strategy="plain",
        ),
    )

    async with session_factory() as session:
        retry_row = await session.get(ResearchJob, retry_job_id)
        assert retry_row is not None
        assert retry_row.status == ResearchJobStatus.FAILED

        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        assert active is not None
        assert active.id == r1_id
        assert active.result["attractions"]
        assert active.sources


@pytest.mark.asyncio
async def test_f01_failed_full_research_still_salvages_source_only_result(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _complete_requirements("Japan")
    trip_id, _ = await _seed_trip(session_factory, requirements=req)

    async with session_factory() as session:
        jobs = ResearchJobRepository(session)
        full_job = await jobs.create(trip_id=trip_id, max_attempts=1)
        full_job.status = ResearchJobStatus.PROCESSING
        full_job.locked_by = "w1"
        full_job.attempts = 1
        session.add(
            ResearchEvidence(
                job_id=full_job.id,
                provider="tavily",
                query="Japan guide",
                section="overview",
                title="Japan Official Guide",
                url="https://example.com/japan-official",
                domain="example.com",
                source_type="tourism",
                verification="verified",
                confidence=0.9,
                content="Japan travel overview.",
                retrieved_at=utcnow(),
            )
        )
        await session.commit()
        full_job_id = full_job.id

    worker = ResearchWorker(settings=_settings(), session_factory=session_factory, worker_id="w1")
    await worker._handle_failure(
        full_job_id,
        LLMCompletionTruncatedError(
            "truncated output",
            provider="groq",
            model="openai/gpt-oss-120b",
            finish_reason="length",
            strategy="plain",
        ),
    )

    async with session_factory() as session:
        active = await ResearchResultRepository(session).get_active_for_trip(trip_id)
        assert active is not None
        assert active.result["synthesis_status"] == "incomplete"
        assert len(active.sources) == 1


# ---------------------------------------------------------------------------
# F-05: Direct REST ItineraryService.create_itinerary commits & persists
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_f05_create_itinerary_commits_across_sessions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id, guest_id = await _seed_trip(session_factory)
    settings = _settings()

    async with session_factory() as session_a:
        service_a = ItineraryService(session_a, settings)
        created = await service_a.create_itinerary(
            trip_id,
            guest_id,
            ItineraryCreateRequest(title="Persisted REST Itinerary"),
        )
        # Note: session_a exits WITHOUT manually calling commit()

    async with session_factory() as session_b:
        service_b = ItineraryService(session_b, settings)
        fetched = await service_b.get_active_itinerary(trip_id, guest_id)
        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.title == "Persisted REST Itinerary"


# ---------------------------------------------------------------------------
# F-06: ResearchResult.sources column preserved when loading for itineraries
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_f06_itinerary_loaders_preserve_research_sources_column(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id, guest_id = await _seed_trip(session_factory, requirements=_complete_requirements())
    src_dict = {
        "id": source_id_for_url("https://example.com/amber-fort"),
        "title": "Amber Fort Official",
        "url": "https://example.com/amber-fort",
        "domain": "example.com",
        "category": "official",
        "verification": "verified",
        "confidence": 0.95,
        "retrieved_at": utcnow().isoformat(),
    }

    async with session_factory() as session:
        job = await ResearchJobRepository(session).create(trip_id=trip_id, max_attempts=1)
        await ResearchResultRepository(session).add(
            job_id=job.id,
            trip_id=trip_id,
            result={
                "destination": "Jaipur",
                "overview": "Pink city.",
                "synthesis_status": "complete",
                "attractions": [
                    {
                        "name": "Amber Fort",
                        "description": "Historic hilltop fort.",
                        "category": "Historic",
                        "source_ids": [src_dict["id"]],
                    }
                ],
            },
            sources=[src_dict],  # Stored ONLY in dedicated sources column
            schema_version="2.0",
            is_active=True,
        )
        await session.commit()

    async with session_factory() as session:
        service = ItineraryService(session, _settings())
        loaded = await service._load_latest_research_data(trip_id)
        assert loaded is not None
        assert len(loaded["sources"]) == 1
        assert loaded["sources"][0]["id"] == src_dict["id"]

        executor = ItineraryExecutor(session_factory=session_factory)
        exec_loaded, _ = await executor._load_latest_research(session, trip_id)
        assert len(exec_loaded["sources"]) == 1
        assert exec_loaded["sources"][0]["id"] == src_dict["id"]

        created = await service.create_itinerary(
            trip_id,
            guest_id,
            ItineraryCreateRequest(title="Provenance Itinerary"),
        )
        ev_sources = created.generation_metadata.get("evidence_sources") or []
        assert len(ev_sources) == 1
        assert ev_sources[0]["url"] == "https://example.com/amber-fort"


# ---------------------------------------------------------------------------
# F-07: Shortlist preserves evidence_refs, tags, image_width, image_height
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_f07_shortlist_preserves_evidence_refs_tags_and_image_dimensions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    req = _complete_requirements("Jaipur")
    trip_id, _ = await _seed_trip(session_factory, requirements=req)
    sid = source_id_for_url("https://example.com/hawa-mahal")

    async with session_factory() as session:
        rjob = await ResearchJobRepository(session).create(trip_id=trip_id, max_attempts=1)
        await ResearchResultRepository(session).add(
            job_id=rjob.id,
            trip_id=trip_id,
            result={
                "destination": "Jaipur",
                "overview": "Heritage city.",
                "synthesis_status": "complete",
                "attractions": [
                    {
                        "name": "Hawa Mahal",
                        "description": "Palace of Winds.",
                        "category": "Historic",
                        "source_ids": [sid],
                        "evidence_refs": [
                            {
                                "claim_type": "fact",
                                "claim_key": "overview",
                                "source_id": sid,
                                "status": "verified",
                            }
                        ],
                        "tags": ["architecture", "history"],
                        "image": {
                            "image_url": "https://upload.wikimedia.org/hawa.jpg",
                            "source_name": "Wikimedia Commons",
                            "width": 1600,
                            "height": 1200,
                        },
                    }
                ],
            },
            sources=[
                {
                    "id": sid,
                    "title": "Hawa Mahal",
                    "url": "https://example.com/hawa-mahal",
                    "domain": "example.com",
                    "category": "official",
                    "verification": "verified",
                    "confidence": 0.9,
                    "retrieved_at": utcnow().isoformat(),
                }
            ],
            schema_version="2.0",
            is_active=True,
        )
        ijob = ItineraryGenerationJob(
            trip_id=trip_id,
            status=ItineraryJobStatus.SELECTING_ATTRACTIONS,
            locked_by="w1",
            shortlist=[],
            user_selections={},
        )
        session.add(ijob)
        await session.commit()
        ijob_id = ijob.id

    executor = ItineraryExecutor(session_factory=session_factory)
    await executor._run_attraction_selection(ijob_id, "w1", trip_id)

    async with session_factory() as session:
        paused = await ItineraryJobRepository(session).get_by_id(ijob_id)
        assert paused is not None
        assert paused.status == ItineraryJobStatus.AWAITING_ATTRACTION_REVIEW
        assert len(paused.shortlist) == 1
        item = paused.shortlist[0]
        assert item["evidence_refs"]
        assert item["evidence_refs"][0]["source_id"] == sid
        assert item["tags"] == ["historic", "city"]
        assert item["image_width"] == 1600
        assert item["image_height"] == 1200

        # Backward compatibility: strip optional keys and verify resume still succeeds
        legacy_item = {
            k: v
            for k, v in item.items()
            if k not in {"evidence_refs", "tags", "image_width", "image_height"}
        }
        paused.shortlist = [legacy_item]
        paused.status = ItineraryJobStatus.SCHEDULING
        paused.locked_by = "w1"
        await session.commit()

    await executor._run_schedule_generation(ijob_id, "w1", trip_id)

    async with session_factory() as session:
        done = await ItineraryJobRepository(session).get_by_id(ijob_id)
        assert done is not None
        assert done.status == ItineraryJobStatus.COMPLETED
        assert done.itinerary_id is not None


# ---------------------------------------------------------------------------
# F-08: Empty research must not fabricate placeholder attractions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("synth_status", ["complete", "incomplete"])
async def test_f08_empty_research_rejected_regardless_of_synthesis_status(
    session_factory: async_sessionmaker[AsyncSession],
    synth_status: str,
) -> None:
    req = _complete_requirements("Jaipur")
    trip_id, guest_id = await _seed_trip(session_factory, requirements=req)

    async with session_factory() as session:
        rjob = await ResearchJobRepository(session).create(trip_id=trip_id, max_attempts=1)
        await ResearchResultRepository(session).add(
            job_id=rjob.id,
            trip_id=trip_id,
            result={
                "destination": "Jaipur",
                "overview": "No places found.",
                "synthesis_status": synth_status,
                "attractions": [],
                "local_experiences": [],
                "day_trips": [],
            },
            sources=[],
            schema_version="2.0",
            is_active=True,
        )
        await session.commit()

    async with session_factory() as session:
        service = ItineraryService(session, _settings())
        with pytest.raises(InvalidStateTransitionError):
            await service.start_generation_job(trip_id, guest_id)

    # Worker direct call must also fail instead of fabricating "Historic Center"
    async with session_factory() as session:
        ijob = ItineraryGenerationJob(
            trip_id=trip_id,
            status=ItineraryJobStatus.SELECTING_ATTRACTIONS,
            locked_by="w1",
            shortlist=[],
            user_selections={},
        )
        session.add(ijob)
        await session.commit()
        ijob_id = ijob.id

    executor = ItineraryExecutor(session_factory=session_factory)
    await executor._run_attraction_selection(ijob_id, "w1", trip_id)

    async with session_factory() as session:
        failed = await ItineraryJobRepository(session).get_by_id(ijob_id)
        assert failed is not None
        assert failed.status == ItineraryJobStatus.FAILED
        assert failed.shortlist == []


@pytest.mark.asyncio
@pytest.mark.parametrize("field_name", ["local_experiences", "day_trips"])
async def test_f08_accepts_research_with_experiences_or_day_trips_when_no_attractions(
    session_factory: async_sessionmaker[AsyncSession],
    field_name: str,
) -> None:
    req = _complete_requirements("Jaipur")
    trip_id, guest_id = await _seed_trip(session_factory, requirements=req)
    item = (
        {"name": "Old City Food Walk", "description": "Guided street food tour."}
        if field_name == "local_experiences"
        else {"name": "Abhaneri Stepwell Trip", "description": "Half-day heritage excursion."}
    )

    async with session_factory() as session:
        rjob = await ResearchJobRepository(session).create(trip_id=trip_id, max_attempts=1)
        await ResearchResultRepository(session).add(
            job_id=rjob.id,
            trip_id=trip_id,
            result={
                "destination": "Jaipur",
                "overview": "Curated experiences.",
                "synthesis_status": "complete",
                "attractions": [],
                "local_experiences": [item] if field_name == "local_experiences" else [],
                "day_trips": [item] if field_name == "day_trips" else [],
            },
            sources=[],
            schema_version="2.0",
            is_active=True,
        )
        await session.commit()

    async with session_factory() as session:
        service = ItineraryService(session, _settings())
        job = await service.start_generation_job(trip_id, guest_id)
        assert job.status == ItineraryJobStatus.QUEUED


# ---------------------------------------------------------------------------
# F-12: Direct PATCH /itineraries/{id} enforces lifecycle & pointer invariants
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_f12_update_itinerary_enforces_lifecycle_and_pointer_invariants(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    trip_id, guest_id = await _seed_trip(session_factory)
    settings = _settings()

    async with session_factory() as session:
        service = ItineraryService(session, settings)
        v1 = await service.create_itinerary(
            trip_id, guest_id, ItineraryCreateRequest(title="v1", is_active=True)
        )
        v2 = await service.create_itinerary(
            trip_id, guest_id, ItineraryCreateRequest(title="v2", is_active=True)
        )

        # 1. Editing metadata on old historical version is rejected
        with pytest.raises(InvalidStateTransitionError):
            await service.update_itinerary(
                trip_id, guest_id, v1.id, ItineraryUpdateRequest(title="Tamper v1")
            )

        # 2. Finalizing through PATCH is rejected
        with pytest.raises(InvalidStateTransitionError):
            await service.update_itinerary(
                trip_id,
                guest_id,
                v2.id,
                ItineraryUpdateRequest(status=ItineraryStatus.FINALIZED),
            )

        # 3. Deactivating through PATCH is rejected (and repo rejects direct False too)
        with pytest.raises(InvalidStateTransitionError):
            await service.update_itinerary(
                trip_id, guest_id, v2.id, ItineraryUpdateRequest(is_active=False)
            )
        v2_row = await session.scalar(select(Itinerary).where(Itinerary.id == v2.id))
        assert v2_row is not None
        with pytest.raises(ValueError):
            await ItineraryRepository(session).update_itinerary(v2_row, is_active=False)

        # 4. Updating metadata on a valid editable HEAD succeeds
        renamed = await service.update_itinerary(
            trip_id, guest_id, v2.id, ItineraryUpdateRequest(title="v2 updated")
        )
        assert renamed.title == "v2 updated"

        # 5. Legitimate finalize keeps pointers consistent and blocks subsequent PATCH edit
        finalized = await service.finalize_itinerary(trip_id, guest_id, v2.id)
        assert finalized.status == ItineraryStatus.FINALIZED
        trip_row = await session.get(Trip, trip_id)
        assert trip_row is not None
        assert trip_row.head_itinerary_id == v2.id
        assert trip_row.finalized_itinerary_id == v2.id

        with pytest.raises(InvalidStateTransitionError):
            await service.update_itinerary(
                trip_id, guest_id, v2.id, ItineraryUpdateRequest(title="Edit finalized")
            )

        reopened = await service.reopen_itinerary(trip_id, guest_id, v2.id)
        assert reopened.status == ItineraryStatus.REOPENED
        reopened_edit = await service.update_itinerary(
            trip_id, guest_id, v2.id, ItineraryUpdateRequest(title="v2 reopened edit")
        )
        assert reopened_edit.title == "v2 reopened edit"


# ---------------------------------------------------------------------------
# F-14: Consistent URL normalization & no false VERIFIED upgrade
# ---------------------------------------------------------------------------


def test_f14_url_normalization_and_conservative_status_classification() -> None:
    u_slash = "https://www.Example.com:443/place/amber/?b=2&a=1&utm_source=test#top"
    u_plain = "https://www.example.com/place/amber?a=1&b=2"

    assert normalize_url(u_slash) == normalize_url(u_plain)
    assert normalize_evidence_url(u_slash) == normalize_evidence_url(u_plain)
    assert normalize_url(u_slash) == normalize_evidence_url(u_plain)
    assert canonical_source_id(normalize_evidence_url(u_slash) or "") == source_id_for_url(
        normalize_url(u_plain) or ""
    )

    # Wikivoyage/OSM style source (confidence 0.65, verification unverified/estimated)
    # must NEVER be upgraded to VERIFIED solely due to confidence >= 0.65.
    wiki_src = EvidenceSource(
        id="swiki123456",
        title="Jaipur - Wikivoyage",
        url="https://en.wikivoyage.org/wiki/Jaipur",
        domain="en.wikivoyage.org",
        source_type=EvidenceSourceType.ENCYCLOPEDIA,
        trust_level=EvidenceTrustLevel.MEDIUM,
        verification="unverified",
        confidence=0.65,
        retrieved_at=utcnow(),
    )
    assert _status_from_source(wiki_src) is EvidenceCoverageStatus.ESTIMATED

    official_verified = EvidenceSource(
        id="soff1234567",
        title="Official Tourism Board",
        url="https://tourism.rajasthan.gov.in/amber",
        domain="tourism.rajasthan.gov.in",
        source_type=EvidenceSourceType.OFFICIAL_TOURISM,
        trust_level=EvidenceTrustLevel.HIGH,
        verification="verified",
        confidence=0.9,
        retrieved_at=utcnow(),
    )
    assert _status_from_source(official_verified) is EvidenceCoverageStatus.VERIFIED

    # Synthetic "S1" ID + trailing-slash evidence URL still resolves excerpt in research content
    req = _complete_requirements("Jaipur")
    synthetic_src = ResearchSource(
        id="S1",
        title="Jaipur Guide",
        url="https://example.com/jaipur/fort/",
        domain="example.com",
        category=SourceCategory.GUIDE,
        verification=VerificationStatus.ESTIMATED,
        confidence=0.65,
        retrieved_at=utcnow(),
    )
    content = assemble_research(
        make_draft(
            attractions=[
                Attraction(
                    name="Amber Fort",
                    category="Historic",
                    description="Hilltop fort.",
                    source_ids=["S1"],
                ),
                Attraction(
                    name="Mystery Spot",
                    category="Landmark",
                    description="Unmatched spot.",
                    source_ids=[],
                ),
            ],
            source_usage=[],
        ),
        [synthetic_src],
        req,
    )
    attached = attach_research_evidence_refs(
        content.model_copy(update={"sources": [synthetic_src]}),
        evidence=[
            {
                "url": "https://example.com/jaipur/fort",
                "content": "Amber Fort overlooks Maota Lake and opens early.",
            }
        ],
    )
    by_name = {a.name: a for a in attached.attractions}
    amber_ref = next(r for r in by_name["Amber Fort"].evidence_refs if r.source_id == "S1")
    assert amber_ref.excerpt is not None
    assert "Maota Lake" in amber_ref.excerpt
    assert amber_ref.status is EvidenceCoverageStatus.ESTIMATED

    mystery_ref = by_name["Mystery Spot"].evidence_refs[0]
    assert mystery_ref.status is EvidenceCoverageStatus.UNVERIFIED
