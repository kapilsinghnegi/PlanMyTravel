from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.db.base import utcnow
from planmytravel.models.research import ResearchJob, ResearchJobStatus
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.models.usage import AIUsageLog
from planmytravel.repositories.research import (
    ResearchEvidenceRepository,
    ResearchJobRepository,
    ResearchResultRepository,
)
from planmytravel.repositories.usage import AIUsageLogRepository


async def make_trip(session: AsyncSession) -> Trip:
    trip = Trip(
        guest_session_id=uuid.uuid4(),
        status=TripStatus.READY_FOR_RESEARCH,
        requirements={},
    )
    session.add(trip)
    await session.flush()
    return trip


async def test_create_and_prevent_duplicate_active_jobs(db_session: AsyncSession) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    first = await jobs.create(trip_id=trip.id, max_attempts=3)
    await db_session.commit()

    assert first.status == ResearchJobStatus.PENDING
    assert first.attempts == 0
    assert first.max_attempts == 3

    with pytest.raises(IntegrityError):
        await jobs.create(trip_id=trip.id, max_attempts=3)
        await db_session.flush()
    await db_session.rollback()


async def test_claim_is_atomic_and_not_shared_between_workers(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    await db_session.commit()

    claimed = await jobs.claim_next(worker_id="worker-a", lease_seconds=60)
    await db_session.commit()

    assert claimed is not None
    assert claimed.id == job.id
    assert claimed.status == ResearchJobStatus.PROCESSING
    assert claimed.attempts == 1
    assert claimed.locked_by == "worker-a"
    assert claimed.lease_expires_at is not None

    second = await jobs.claim_next(worker_id="worker-b", lease_seconds=60)
    assert second is None


async def test_expired_lease_is_recovered_by_another_worker(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    job.status = ResearchJobStatus.PROCESSING
    job.attempts = 1
    job.locked_by = "worker-a"
    job.locked_at = utcnow() - timedelta(seconds=120)
    job.lease_expires_at = utcnow() - timedelta(seconds=60)
    await db_session.commit()

    recovered = await jobs.claim_next(worker_id="worker-b", lease_seconds=60)
    await db_session.commit()

    assert recovered is not None
    assert recovered.id == job.id
    assert recovered.locked_by == "worker-b"
    assert recovered.attempts == 2


async def test_lease_renewal_only_succeeds_for_the_owner(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    await db_session.commit()
    await jobs.claim_next(worker_id="worker-a", lease_seconds=60)
    await db_session.commit()

    assert await jobs.renew_lease(job_id=job.id, worker_id="worker-a", lease_seconds=60)
    assert not await jobs.renew_lease(job_id=job.id, worker_id="worker-b", lease_seconds=60)


async def test_retry_backoff_and_exhaustion(db_session: AsyncSession) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    await jobs.create(trip_id=trip.id, max_attempts=2)
    await db_session.commit()

    claimed = await jobs.claim_next(worker_id="worker-a", lease_seconds=60)
    assert claimed is not None
    await jobs.schedule_retry(
        job=claimed,
        error="transient failure",
        backoff_seconds=120,
    )
    await db_session.commit()

    assert claimed.status == ResearchJobStatus.RETRY_SCHEDULED
    assert claimed.available_at > utcnow()
    assert claimed.locked_by is None
    assert claimed.last_error == "transient failure"

    # Not claimable until the backoff window elapses.
    assert await jobs.claim_next(worker_id="worker-b", lease_seconds=60) is None

    claimed.available_at = utcnow() - timedelta(seconds=1)
    await db_session.commit()

    retried = await jobs.claim_next(worker_id="worker-b", lease_seconds=60)
    assert retried is not None
    assert retried.attempts == 2

    await jobs.mark_failed(job=retried, error="permanent failure")
    await db_session.commit()
    assert retried.status == ResearchJobStatus.FAILED
    assert retried.last_error == "permanent failure"


async def test_reaper_fails_exhausted_running_jobs(db_session: AsyncSession) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=1)
    job.status = ResearchJobStatus.PROCESSING
    job.attempts = 1
    job.locked_by = "crashed-worker"
    job.lease_expires_at = utcnow() - timedelta(seconds=30)
    await db_session.commit()

    reaped = await jobs.reap_exhausted()
    await db_session.commit()
    await db_session.refresh(job)

    assert reaped == 1
    assert job.status == ResearchJobStatus.FAILED
    assert job.locked_by is None
    assert job.last_error


async def test_result_repository_persists_result_and_sources(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    await db_session.commit()

    results = ResearchResultRepository(db_session)
    record = await results.add(
        job_id=job.id,
        trip_id=trip.id,
        result={"destination": "Japan"},
        sources=[{"title": "Source", "url": "https://example.com"}],
        schema_version="1.0",
    )
    await db_session.commit()

    assert await results.get_for_job(job.id) is not None
    assert await results.get_latest_for_trip(trip.id) is not None
    assert record.schema_version == "1.0"


async def test_rate_limited_jobs_are_claimable_after_reset_and_refund_attempts(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    await jobs.create(trip_id=trip.id, max_attempts=2)
    await db_session.commit()

    claimed = await jobs.claim_next(worker_id="worker-a", lease_seconds=60)
    assert claimed is not None
    assert claimed.attempts == 1

    await jobs.schedule_retry(
        job=claimed,
        error="tokens per day (TPD)",
        backoff_seconds=600,
        status=ResearchJobStatus.RATE_LIMITED,
        refund_attempt=True,
    )
    await db_session.commit()

    assert claimed.status == ResearchJobStatus.RATE_LIMITED
    assert claimed.attempts == 0
    assert claimed.available_at > utcnow()

    assert await jobs.claim_next(worker_id="worker-b", lease_seconds=60) is None

    claimed.available_at = utcnow() - timedelta(seconds=1)
    await db_session.commit()

    recovered = await jobs.claim_next(worker_id="worker-b", lease_seconds=60)
    assert recovered is not None
    assert recovered.status == ResearchJobStatus.PROCESSING
    assert recovered.attempts == 1


async def test_active_status_unique_index_covers_all_resumable_states(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    job.status = ResearchJobStatus.RATE_LIMITED
    await db_session.commit()

    with pytest.raises(IntegrityError):
        await jobs.create(trip_id=trip.id, max_attempts=3)
        await db_session.flush()
    await db_session.rollback()


async def test_evidence_repository_deduplicates_urls_per_job(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    await db_session.commit()

    evidence = ResearchEvidenceRepository(db_session)
    item = {
        "query": "Japan transport",
        "section": "transportation",
        "title": "Rail guide",
        "url": "https://example.com/rail",
        "domain": "example.com",
        "content": "Rail pass information",
        "score": 0.9,
        "retrieved_at": utcnow(),
    }

    assert await evidence.add_many(job_id=job.id, provider="tavily", items=[item, item]) == 1
    await db_session.commit()

    assert await evidence.queries_for_job(job.id) == {"Japan transport"}
    stored = await evidence.list_for_job(job.id)
    assert len(stored) == 1
    assert stored[0].section == "transportation"


async def test_usage_log_repository_records_provider_metadata(
    db_session: AsyncSession,
) -> None:
    trip = await make_trip(db_session)
    jobs = ResearchJobRepository(db_session)
    job = await jobs.create(trip_id=trip.id, max_attempts=3)
    await db_session.commit()

    usage = AIUsageLogRepository(db_session)
    record = await usage.add(
        job_id=job.id,
        provider="groq",
        model="openai/gpt-oss-120b",
        operation="synthesis",
        input_tokens=1200,
        output_tokens=800,
        total_tokens=2000,
        estimated_cost=0.0012,
        status="success",
    )
    await db_session.commit()

    stored = await usage.list_for_job(job.id)
    assert stored == [record]
    assert record.total_tokens == 2000
    assert isinstance(record, AIUsageLog)
    assert record.estimated_cost is not None


def test_derive_stages_tracks_real_worker_progress() -> None:
    from planmytravel.models.research import ResearchEvidence
    from planmytravel.schemas.research import ResearchStageStatus
    from planmytravel.services.research_service import derive_stages

    job = ResearchJob(
        id=uuid.uuid4(),
        trip_id=uuid.uuid4(),
        status=ResearchJobStatus.PROCESSING,
    )
    job.evidence = []

    stages = derive_stages(job)
    assert len(stages) == 7
    # First stage (preferences) is completed, second is running, rest are pending
    assert stages[0].key == "preferences" and stages[0].status == ResearchStageStatus.COMPLETED
    assert stages[1].key == "destination" and stages[1].status == ResearchStageStatus.RUNNING
    assert stages[2].key == "attractions" and stages[2].status == ResearchStageStatus.PENDING

    # Now add evidence for overview and attractions
    ev1 = ResearchEvidence(
        id=uuid.uuid4(),
        job_id=job.id,
        query="q",
        section="overview",
        provider="tavily",
        title="t",
        url="https://example.com/1",
        domain="example.com",
    )
    ev2 = ResearchEvidence(
        id=uuid.uuid4(),
        job_id=job.id,
        query="q",
        section="attractions",
        provider="tavily",
        title="t",
        url="https://example.com/2",
        domain="example.com",
    )
    job.evidence = [ev1, ev2]

    stages2 = derive_stages(job)
    assert stages2[0].status == ResearchStageStatus.COMPLETED
    assert stages2[1].status == ResearchStageStatus.COMPLETED
    assert stages2[2].status == ResearchStageStatus.COMPLETED
    assert stages2[3].key == "transportation" and stages2[3].status == ResearchStageStatus.RUNNING
    assert stages2[4].status == ResearchStageStatus.PENDING

    # Failed job marks current active stage as error
    job.status = ResearchJobStatus.FAILED
    stages_failed = derive_stages(job)
    assert stages_failed[3].status == ResearchStageStatus.ERROR

    # Completed job marks all stages as completed
    job.status = ResearchJobStatus.COMPLETED
    stages_completed = derive_stages(job)
    assert all(s.status == ResearchStageStatus.COMPLETED for s in stages_completed)
