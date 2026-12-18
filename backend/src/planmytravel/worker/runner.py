from __future__ import annotations

import asyncio
import logging
import os
import random
import signal
import socket
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.research.category_recovery import merge_transportation_slice
from planmytravel.ai.research.engine import (
    attach_research_evidence_refs,
    build_incomplete_research,
    compute_category_statuses,
    compute_overall_completeness,
)
from planmytravel.ai.research.sources import sources_from_evidence
from planmytravel.ai.research.web.cache import SearchCache
from planmytravel.ai.research.web.types import WebErrorCategory, WebResearchFailure
from planmytravel.core.config import Settings
from planmytravel.core.encryption import CredentialEncryptionError
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    ConfigurationError,
    ForbiddenError,
    InvalidStateTransitionError,
    NotFoundError,
    ResearchUnavailableError,
)
from planmytravel.models.itinerary import ItineraryGenerationJob
from planmytravel.models.message import MessageRole
from planmytravel.models.research import ResearchJob, ResearchJobStatus, ResearchResult
from planmytravel.models.trip import Trip
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.repositories.conversations import ConversationRepository
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.repositories.messages import MessageRepository
from planmytravel.repositories.research import (
    ResearchEvidenceRepository,
    ResearchJobRepository,
    ResearchResultRepository,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import ResearchContent, SynthesisStatus
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.services.provider_resolver import ProviderCredentialResolver
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.services.usage import UsageRecorder

logger = logging.getLogger(__name__)

MAX_ERROR_LENGTH = 2000


def _completion_message(
    content: ResearchContent,
    *,
    run_type: str = "full",
    target_category: str | None = None,
) -> str:
    if run_type == "category_retry" and target_category:
        label = target_category.replace("_", " ")
        return f"Updated {label} research for {content.destination}."
    if content.synthesis_status is SynthesisStatus.INCOMPLETE:
        return (
            f"I gathered sources for {content.destination}, but I couldn't put together the "
            "full personalized summary this time. The sources are saved, so you can review "
            "them now or try the research again for a complete guide."
        )
    return (
        f"Your research for {content.destination} is ready. "
        "I've added destination insights, attraction and local experience ideas, transport and "
        "stay guidance, practical information and a budget estimate to your trip."
    )


def _user_safe_error(error: BaseException) -> str:
    """Return a clean user-facing failure message without exposing internal tools or keys."""
    if isinstance(error, TimeoutError):
        return "Research timed out before finishing. Please try again."
    if isinstance(error, ForbiddenError):
        return "Research could not be started because job ownership verification failed."
    if isinstance(error, CredentialEncryptionError):
        return (
            "Your saved provider API key could not be unlocked. "
            "Please update or remove it in AI Provider Settings."
        )
    if isinstance(error, AIProviderNotConfiguredError):
        return (
            "AI research requires a Groq API key. "
            "Configure your Groq key in AI Provider Settings to run research."
        )
    if isinstance(error, ResearchUnavailableError):
        return (
            "Destination search requires a Tavily API key. "
            "Configure your Tavily key in AI Provider Settings or try again."
        )
    if isinstance(error, LLMProviderFailure):
        if getattr(error, "_byok_user_managed", False):
            if error.category is LLMErrorCategory.AUTH:
                return (
                    "Your configured Groq API key was rejected. "
                    "Please update or remove it in AI Provider Settings."
                )
            if error.daily_quota:
                return (
                    "Your configured Groq API key exceeded its daily quota. "
                    "Update it in AI Provider Settings or wait for the quota reset."
                )
            if error.is_rate_limit:
                return (
                    "Your configured Groq API key is temporarily rate-limited. "
                    "Please retry shortly."
                )
        if error.is_rate_limit:
            return "Research service is temporarily busy. Please retry in a moment."
        return "Unable to synthesize research details right now. Please try again."
    if isinstance(error, WebResearchFailure):
        if getattr(error, "_byok_user_managed", False):
            if error.category is WebErrorCategory.AUTH:
                return (
                    "Your configured Tavily API key was rejected. "
                    "Please update or remove it in AI Provider Settings."
                )
            if error.category is WebErrorCategory.QUOTA:
                return (
                    "Your configured Tavily API key exceeded its quota or credit limit. "
                    "Update it in AI Provider Settings or wait for renewal."
                )
            if error.category is WebErrorCategory.RATE_LIMIT:
                return (
                    "Your configured Tavily API key is temporarily rate-limited. "
                    "Please retry shortly."
                )
        if error.is_rate_limit:
            return "Search capacity is temporarily busy. Please try again shortly."
        return "Unable to retrieve destination sources right now. Please try again."
    return "Research could not be completed this time. Please try again."


class LeaseLostError(Exception):
    """Raised when another worker or the reaper took ownership of a job."""


def install_stop_signal_handlers(
    stop: asyncio.Event,
    *,
    loop: asyncio.AbstractEventLoop | None = None,
) -> None:
    """Request a graceful stop on SIGINT/SIGTERM.

    Handlers only set ``stop``: worker loops observe it, stop claiming new
    jobs, drain in-flight work, and then let the caller close resources such
    as the database engine. Falls back to :mod:`signal` on platforms without
    event-loop signal support (e.g. Windows).
    """
    running_loop = loop if loop is not None else asyncio.get_running_loop()

    def _request_stop() -> None:
        if stop.is_set():
            logger.warning("Shutdown already requested; waiting for in-flight jobs to drain")
            return
        stop.set()

    def _on_signal(*_args: object) -> None:
        with suppress(RuntimeError):
            running_loop.call_soon_threadsafe(_request_stop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            running_loop.add_signal_handler(sig, _request_stop)
        except (NotImplementedError, RuntimeError, ValueError):
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                logger.debug("Could not install handler for signal %s", sig)


class ResearchWorker:
    """Polls the durable queue and executes research outside request handlers."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        executor: ResearchExecutor | None = None,
        search_cache: SearchCache | None = None,
        use_dynamic_providers: bool = False,
        worker_id: str | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.executor = executor
        self.search_cache = search_cache
        self.use_dynamic_providers = use_dynamic_providers
        self.worker_id = worker_id or self._default_worker_id()
        self._stop = asyncio.Event()

    @staticmethod
    def _default_worker_id() -> str:
        return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    async def run(self, *, stop: asyncio.Event | None = None) -> None:
        if stop is not None:
            self._stop = stop
        else:
            self._install_signal_handlers()

        logger.info(
            "Research worker %s started (max concurrency %s)",
            self.worker_id,
            self.settings.research_max_concurrent_jobs,
        )
        pending: set[asyncio.Task[None]] = set()
        stop_task = asyncio.create_task(self._stop.wait())
        consecutive_poll_errors = 0
        try:
            while not self._stop.is_set():
                try:
                    await self._reap_exhausted()
                    while len(pending) < self.settings.research_max_concurrent_jobs:
                        job = await self._claim()
                        if job is None:
                            break
                        task = asyncio.create_task(self._process(job))
                        pending.add(task)
                        task.add_done_callback(pending.discard)
                    consecutive_poll_errors = 0
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    consecutive_poll_errors += 1
                    retry_delay = min(
                        30.0,
                        self.settings.research_poll_interval
                        * (2 ** min(consecutive_poll_errors - 1, 4)),
                    )
                    logger.warning(
                        "Research worker %s poll failed (%s: %s); retrying in %.1fs",
                        self.worker_id,
                        type(exc).__name__,
                        exc,
                        retry_delay,
                    )
                    await asyncio.wait({stop_task}, timeout=retry_delay)
                    continue

                if not pending:
                    await asyncio.wait({stop_task}, timeout=self.settings.research_poll_interval)
                else:
                    done, _ = await asyncio.wait(
                        {*pending, stop_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if stop_task in done:
                        break

            if pending:
                logger.info("Waiting for %s in-flight research job(s)", len(pending))
                await asyncio.gather(*pending, return_exceptions=True)
        finally:
            stop_task.cancel()
            with suppress(asyncio.CancelledError):
                await stop_task
            logger.info("Research worker %s stopped", self.worker_id)

    async def run_once(self) -> bool:
        await self._reap_exhausted()
        job = await self._claim()
        if job is None:
            return False
        await self._process(job)
        return True

    async def _reap_exhausted(self) -> None:
        async with self.session_factory() as session:
            jobs = ResearchJobRepository(session)
            reaped = await jobs.reap_exhausted()
            await session.commit()
        if reaped:
            logger.info("Marked %s exhausted research job(s) as failed", reaped)

    async def _claim(self) -> ResearchJob | None:
        async with self.session_factory() as session:
            jobs = ResearchJobRepository(session)
            job = await jobs.claim_next(
                worker_id=self.worker_id,
                lease_seconds=self.settings.research_lease_seconds,
            )
            await session.commit()
        if job is not None:
            logger.info(
                "Claimed research job %s for trip %s (attempt %s/%s)",
                job.id,
                job.trip_id,
                job.attempts,
                job.max_attempts,
            )
        return job

    async def _process(self, job: ResearchJob) -> None:
        work = asyncio.create_task(self._execute(job))
        renew = asyncio.create_task(self._renew_lease_loop(job.id))
        try:
            done, _ = await asyncio.wait({work, renew}, return_when=asyncio.FIRST_COMPLETED)
            if work in done:
                error = work.exception()
                if error is None:
                    await self._complete(job.id, work.result())
                else:
                    await self._handle_failure(job.id, error)
            else:
                # The lease was lost or the job was reaped.
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                await self._release(job.id)
        finally:
            renew.cancel()
            await asyncio.gather(renew, return_exceptions=True)
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

    async def _execute(self, job: ResearchJob) -> ResearchContent:
        (
            requirements,
            active_content,
            trip_owner_user_id,
            job_owner_user_id,
        ) = await self._load_execution_context(job.id)
        if not self.use_dynamic_providers and self.executor is not None:
            try:
                if getattr(job, "run_type", "full") == "category_retry" and getattr(
                    job, "target_category", None
                ):
                    return await asyncio.wait_for(
                        self.executor.run(
                            job.id,
                            requirements,
                            run_type=job.run_type,
                            target_category=job.target_category,
                            active_content=active_content,
                        ),
                        timeout=self.settings.research_job_timeout_seconds,
                    )
                return await asyncio.wait_for(
                    self.executor.run(job.id, requirements),
                    timeout=self.settings.research_job_timeout_seconds,
                )
            except TimeoutError as exc:
                raise ResearchJobTimeoutError("Research timed out") from exc

        async with self.session_factory() as session:
            resolver = ProviderCredentialResolver(session, self.settings)
            resolved_groq = await resolver.resolve_for_trip_owner(
                "groq",
                trip_owner_user_id=trip_owner_user_id,
                job_owner_user_id=job_owner_user_id,
            )
            resolved_tavily = await resolver.resolve_for_trip_owner(
                "tavily",
                trip_owner_user_id=trip_owner_user_id,
                job_owner_user_id=job_owner_user_id,
            )

        web = resolver.build_web_provider(resolved_tavily, cache=self.search_cache)
        try:
            llm = resolver.build_llm_router(resolved_groq)
        except Exception:
            await web.aclose()
            raise

        executor = ResearchExecutor(
            settings=self.settings,
            session_factory=self.session_factory,
            web=web,
            llm=llm,
            usage=UsageRecorder(self.session_factory),
            groq_credential_source=resolved_groq.credential_source,
            tavily_credential_source=resolved_tavily.credential_source,
        )
        try:
            if getattr(job, "run_type", "full") == "category_retry" and getattr(
                job, "target_category", None
            ):
                return await asyncio.wait_for(
                    executor.run(
                        job.id,
                        requirements,
                        run_type=job.run_type,
                        target_category=job.target_category,
                        active_content=active_content,
                    ),
                    timeout=self.settings.research_job_timeout_seconds,
                )
            return await asyncio.wait_for(
                executor.run(job.id, requirements),
                timeout=self.settings.research_job_timeout_seconds,
            )
        except TimeoutError as exc:
            raise ResearchJobTimeoutError("Research timed out") from exc
        except LLMProviderFailure as exc:
            if resolved_groq.credential_source == "user" and trip_owner_user_id is not None:
                exc._byok_user_managed = True  # type: ignore[attr-defined]
                async with self.session_factory() as session:
                    await ProviderCredentialResolver(
                        session, self.settings
                    ).mark_user_credential_failure(
                        user_id=trip_owner_user_id,
                        provider="groq",
                        error=exc,
                    )
                    await session.commit()
            raise
        except WebResearchFailure as exc:
            if resolved_tavily.credential_source == "user" and trip_owner_user_id is not None:
                exc._byok_user_managed = True  # type: ignore[attr-defined]
                async with self.session_factory() as session:
                    await ProviderCredentialResolver(
                        session, self.settings
                    ).mark_user_credential_failure(
                        user_id=trip_owner_user_id,
                        provider="tavily",
                        error=exc,
                    )
                    await session.commit()
            raise
        finally:
            await executor.aclose()

    async def _load_requirements(self, job_id: uuid.UUID) -> TripRequirements:
        requirements, _, _, _ = await self._load_execution_context(job_id)
        return requirements

    async def _load_execution_context(
        self, job_id: uuid.UUID
    ) -> tuple[TripRequirements, ResearchContent | None, uuid.UUID | None, uuid.UUID | None]:
        async with self.session_factory() as session:
            job = await session.get(ResearchJob, job_id)
            if job is None:
                raise LeaseLostError("Research job no longer exists")
            trip = await session.get(Trip, job.trip_id)
            if trip is None:
                raise LeaseLostError("Trip no longer exists")
            req_data = getattr(job, "requirements_snapshot", None) or trip.requirements or {}
            requirements = TripRequirements.model_validate(req_data)
            active_record = await ResearchResultRepository(session).get_active_for_trip(job.trip_id)
            active_content: ResearchContent | None = None
            if active_record is not None:
                payload = {**active_record.result, "sources": active_record.sources}
                payload.setdefault("schema_version", active_record.schema_version)
                with suppress(ValidationError):
                    active_content = ResearchContent.model_validate(payload)
            return (
                requirements,
                active_content,
                trip.owner_user_id,
                getattr(job, "owner_user_id", None),
            )

    async def _renew_lease_loop(self, job_id: uuid.UUID) -> None:
        interval = max(self.settings.research_lease_seconds / 3, 1.0)
        while True:
            await asyncio.sleep(interval)
            # Keep renewing while a stop drains this job so in-flight work can
            # finish and persist its result. _process cancels this loop when
            # the work completes; returning here only on a lost lease (below)
            # is what makes _process cancel and release the job.
            async with self.session_factory() as session:
                jobs = ResearchJobRepository(session)
                renewed = await jobs.renew_lease(
                    job_id=job_id,
                    worker_id=self.worker_id,
                    lease_seconds=self.settings.research_lease_seconds,
                )
                await session.commit()
            if not renewed:
                logger.warning("Research worker %s lost its lease", self.worker_id)
                return

    async def _complete(self, job_id: uuid.UUID, content: ResearchContent) -> None:
        async with self.session_factory() as session:
            jobs = ResearchJobRepository(session)
            results = ResearchResultRepository(session)
            job = await jobs.get_for_update(job_id)
            if not self._owns(job):
                await session.rollback()
                logger.warning("Research job %s is no longer owned by this worker", job_id)
                return

            assert job is not None
            existing = await results.get_for_job(job_id)
            if existing is None:
                expected_prev = getattr(job, "previous_result_id", None)
                if getattr(job, "run_type", "full") != "category_retry":
                    prev_record = None
                    if expected_prev is not None:
                        prev_record = await session.get(ResearchResult, expected_prev)
                    if prev_record is None:
                        prev_record = await results.get_active_for_trip(job.trip_id)
                    if prev_record is not None and isinstance(prev_record.result, dict):
                        content = _preserve_selected_hotels_across_refresh(
                            prev_record.result, content
                        )
                elif getattr(job, "target_category", None):
                    current_active = await results.get_active_for_trip(job.trip_id, for_update=True)
                    if (
                        current_active is not None
                        and expected_prev is not None
                        and current_active.id != expected_prev
                        and isinstance(current_active.result, dict)
                    ):
                        active_job = await session.get(ResearchJob, current_active.job_id)
                        superseded_by_newer_full = bool(
                            active_job is not None
                            and getattr(active_job, "run_type", "full") == "full"
                            and active_job.created_at > job.created_at
                        )
                        if not superseded_by_newer_full:
                            latest_payload = {
                                **current_active.result,
                                "sources": current_active.sources,
                            }
                            latest_payload.setdefault(
                                "schema_version", current_active.schema_version
                            )
                            with suppress(ValidationError):
                                latest_content = ResearchContent.model_validate(latest_payload)
                                content = _merge_concurrent_category_retry(
                                    latest_content=latest_content,
                                    retried_content=content,
                                    target_category=str(job.target_category),
                                )
                                expected_prev = current_active.id
                payload = content.model_dump(mode="json")
                sources = payload.pop("sources", [])
                await results.add(
                    job_id=job_id,
                    trip_id=job.trip_id,
                    result=payload,
                    sources=sources,
                    schema_version=content.schema_version,
                    is_active=True,
                    previous_result_id=expected_prev,
                    requirements_snapshot=getattr(job, "requirements_snapshot", None) or {},
                    completeness_status=content.completeness_status.value,
                    expected_previous_id=expected_prev,
                    min_job_created_at=job.created_at,
                )
            await jobs.mark_completed(job=job)
            message = _completion_message(
                content,
                run_type=getattr(job, "run_type", "full"),
                target_category=getattr(job, "target_category", None),
            )
            await self._add_message(
                session,
                trip_id=job.trip_id,
                content=message,
            )
            await session.commit()
        logger.info("Completed research job %s", job_id)

    async def _handle_failure(self, job_id: uuid.UUID, error: BaseException) -> None:
        safe_error = self._safe_error(error)
        logger.warning("Research job %s failed: %s", job_id, safe_error)

        async with self.session_factory() as session:
            jobs = ResearchJobRepository(session)
            job = await jobs.get_for_update(job_id)
            if not self._owns(job):
                await session.rollback()
                logger.warning("Research job %s is no longer owned by this worker", job_id)
                return

            assert job is not None
            status, delay, refund = self._retry_plan(job, error)
            if status is None or (not refund and job.attempts >= job.max_attempts):
                # Do not mask user-BYOK failures or ownership/config blocks cleanly.
                suppress_salvage = bool(
                    getattr(error, "_byok_user_managed", False)
                    or isinstance(
                        error,
                        (
                            ForbiddenError,
                            CredentialEncryptionError,
                            AIProviderNotConfiguredError,
                            ResearchUnavailableError,
                            ConfigurationError,
                        ),
                    )
                )
                # If evidence was gathered but synthesis failed, complete with source-only research.
                # Never replace a trip's existing active research on a failed category_retry.
                run_type_val = getattr(job, "run_type", "full")
                is_category_retry = (
                    str(getattr(run_type_val, "value", run_type_val)) == "category_retry"
                )
                evidence_repo = ResearchEvidenceRepository(session)
                evidence = (
                    []
                    if suppress_salvage or is_category_retry
                    else await evidence_repo.list_for_job(job_id)
                )
                if evidence:
                    try:
                        requirements = await self._load_requirements(job_id)
                        sources = sources_from_evidence(
                            evidence,
                            max_sources=self.settings.research_max_sources,
                            default_retrieved_at=datetime.now(UTC),
                        )
                        if sources:
                            logger.warning(
                                "Job %s exhausted retries; completing with source-only research",
                                job_id,
                            )
                            content = build_incomplete_research(
                                sources,
                                requirements,
                                reason=(
                                    "The personalized summary could not be completed after several "
                                    "attempts. The retrieved sources are saved and shown below."
                                ),
                            )
                            existing = await ResearchResultRepository(session).get_for_job(job_id)
                            if existing is None:
                                payload = content.model_dump(mode="json")
                                result_sources = payload.pop("sources", [])
                                await ResearchResultRepository(session).add(
                                    job_id=job_id,
                                    trip_id=job.trip_id,
                                    result=payload,
                                    sources=result_sources,
                                    schema_version=content.schema_version,
                                    is_active=True,
                                    previous_result_id=getattr(job, "previous_result_id", None),
                                    requirements_snapshot=getattr(
                                        job, "requirements_snapshot", None
                                    )
                                    or {},
                                    completeness_status=content.completeness_status.value,
                                    expected_previous_id=getattr(job, "previous_result_id", None),
                                    min_job_created_at=job.created_at,
                                )
                            await jobs.mark_completed(job=job)
                            message = _completion_message(
                                content,
                                run_type=getattr(job, "run_type", "full"),
                                target_category=getattr(job, "target_category", None),
                            )
                            await self._add_message(
                                session,
                                trip_id=job.trip_id,
                                content=message,
                            )
                            await session.commit()
                            logger.info("Completed job %s with incomplete research", job_id)
                            return
                    except Exception as fallback_exc:
                        logger.error(
                            "Failed to salvage research evidence for job %s: %s",
                            job_id,
                            fallback_exc,
                        )

                await jobs.mark_failed(
                    job=job,
                    error=safe_error,
                    safe_error=_user_safe_error(error),
                )
                destination = await self._destination(session, job.trip_id)
                active_prior = await ResearchResultRepository(session).get_active_for_trip(
                    job.trip_id
                )
                prior_note = (
                    " Your previous research results are still available."
                    if active_prior is not None
                    else ""
                )
                await self._add_message(
                    session,
                    trip_id=job.trip_id,
                    content=(
                        f"I wasn't able to finish researching {destination} this time.{prior_note} "
                        "You can try starting the research again."
                    ),
                )
                logger.warning("Research job %s exhausted its attempts", job_id)
            else:
                await jobs.schedule_retry(
                    job=job,
                    error=safe_error,
                    backoff_seconds=delay,
                    status=status,
                    refund_attempt=refund,
                )
                logger.info("Research job %s scheduled as %s in %.1fs", job_id, status.value, delay)
            await session.commit()

    def _retry_plan(
        self, job: ResearchJob, error: BaseException
    ) -> tuple[ResearchJobStatus | None, float, bool]:
        """Decide whether to retry, rate-limit wait, or fail.

        Daily quotas and temporary throttles are refunded so a provider outage
        cannot burn the job's attempt budget. Permanent configuration, auth, or
        ownership failures stop immediately without wasting retries.
        """
        if isinstance(
            error,
            (
                ForbiddenError,
                CredentialEncryptionError,
                ConfigurationError,
                AIProviderNotConfiguredError,
                ResearchUnavailableError,
            ),
        ):
            return None, 0.0, False

        if isinstance(error, LLMProviderFailure):
            if error.category in {
                LLMErrorCategory.AUTH,
                LLMErrorCategory.CONFIGURATION,
                LLMErrorCategory.COMPLETION_TRUNCATED,
                LLMErrorCategory.BAD_REQUEST,
            }:
                return None, 0.0, False
            if error.is_rate_limit:
                if error.daily_quota:
                    wait = error.retry_after or self.settings.research_daily_quota_max_wait_seconds
                    wait = min(wait, self.settings.research_daily_quota_max_wait_seconds)
                else:
                    wait = error.retry_after or self._backoff(job)
                    wait = min(wait, self.settings.research_rate_limit_max_wait_seconds)
                return ResearchJobStatus.RATE_LIMITED, max(wait, 1.0), True

        if isinstance(error, WebResearchFailure):
            if error.category is WebErrorCategory.AUTH:
                return None, 0.0, False
            if error.is_rate_limit:
                if error.is_quota:
                    wait = error.retry_after or self.settings.research_daily_quota_max_wait_seconds
                    wait = min(wait, self.settings.research_daily_quota_max_wait_seconds)
                else:
                    wait = error.retry_after or self._backoff(job)
                    wait = min(wait, self.settings.research_rate_limit_max_wait_seconds)
                return ResearchJobStatus.RATE_LIMITED, max(wait, 1.0), True

        return ResearchJobStatus.RETRY_SCHEDULED, self._backoff(job), False

    def _backoff(self, job: ResearchJob) -> float:
        base = self.settings.research_backoff_base_seconds
        delay = min(
            base * (2 ** max(job.attempts - 1, 0)),
            self.settings.research_backoff_max_seconds,
        )
        jitter = random.uniform(0, self.settings.research_backoff_jitter_seconds)
        return max(delay + jitter, 1.0)

    async def _release(self, job_id: uuid.UUID) -> None:
        async with self.session_factory() as session:
            jobs = ResearchJobRepository(session)
            released = await jobs.release(job_id=job_id, worker_id=self.worker_id)
            await session.commit()
        if released:
            logger.info("Released research job %s back to the queue", job_id)

    async def _add_message(
        self, session: AsyncSession, *, trip_id: uuid.UUID, content: str
    ) -> None:
        conversations = ConversationRepository(session)
        conversation = await conversations.get_by_trip_id(trip_id)
        if conversation is None:
            return
        messages = MessageRepository(session)
        await messages.add(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=content,
        )

    async def _destination(self, session: AsyncSession, trip_id: uuid.UUID) -> str:
        trip = await session.get(Trip, trip_id)
        if trip is None:
            return "your destination"
        try:
            requirements = TripRequirements.model_validate(trip.requirements or {})
        except ValidationError:
            return "your destination"
        return requirements.destination or "your destination"

    def _owns(self, job: ResearchJob | None) -> bool:
        return bool(
            job is not None
            and job.status == ResearchJobStatus.PROCESSING
            and job.locked_by == self.worker_id
        )

    @staticmethod
    def _safe_error(error: BaseException) -> str:
        message = str(error).strip() or type(error).__name__
        return f"{type(error).__name__}: {message}"[:MAX_ERROR_LENGTH]

    def _install_signal_handlers(self) -> None:
        install_stop_signal_handlers(self._stop)


class ResearchJobTimeoutError(Exception):
    """Raised when a research job exceeds its processing budget."""


class ItineraryWorker:
    """Polls the durable queue and executes itinerary generation and attraction shortlisting."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        executor: ItineraryExecutor,
        worker_id: str | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.executor = executor
        self.worker_id = worker_id or ResearchWorker._default_worker_id()
        self._stop = asyncio.Event()

    async def run(self, *, stop: asyncio.Event | None = None) -> None:
        if stop is not None:
            self._stop = stop
        else:
            self._install_signal_handlers()

        logger.info("Itinerary worker %s started", self.worker_id)
        stop_task = asyncio.create_task(self._stop.wait())
        consecutive_poll_errors = 0
        try:
            while not self._stop.is_set():
                try:
                    await self._reap_exhausted()
                    job = await self._claim()
                    consecutive_poll_errors = 0
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    consecutive_poll_errors += 1
                    retry_delay = min(
                        30.0,
                        self.settings.research_poll_interval
                        * (2 ** min(consecutive_poll_errors - 1, 4)),
                    )
                    logger.warning(
                        "Itinerary worker %s poll failed (%s: %s); retrying in %.1fs",
                        self.worker_id,
                        type(exc).__name__,
                        exc,
                        retry_delay,
                    )
                    await asyncio.wait({stop_task}, timeout=retry_delay)
                    continue

                if job is not None:
                    await self._process(job)
                else:
                    await asyncio.wait({stop_task}, timeout=self.settings.research_poll_interval)
        finally:
            stop_task.cancel()
            with suppress(asyncio.CancelledError):
                await stop_task
            logger.info("Itinerary worker %s stopped", self.worker_id)

    async def run_once(self) -> bool:
        await self._reap_exhausted()
        job = await self._claim()
        if job is None:
            return False
        await self._process(job)
        return True

    async def _reap_exhausted(self) -> None:
        async with self.session_factory() as session:
            jobs = ItineraryJobRepository(session)
            reaped = await jobs.reap_exhausted()
            await session.commit()
        if reaped:
            logger.info("Marked %s exhausted itinerary job(s) as failed", reaped)

    async def _claim(self) -> ItineraryGenerationJob | None:
        async with self.session_factory() as session:
            jobs = ItineraryJobRepository(session)
            job = await jobs.claim_next(
                worker_id=self.worker_id,
                lease_seconds=self.settings.research_lease_seconds,
            )
            await session.commit()
        if job is not None:
            logger.info(
                "Claimed itinerary job %s for trip %s (status: %s, attempt %s/%s)",
                job.id,
                job.trip_id,
                job.status,
                job.attempts,
                job.max_attempts,
            )
        return job

    async def _process(self, job: ItineraryGenerationJob) -> None:
        timeout_seconds = self.settings.research_job_timeout_seconds
        work = asyncio.create_task(
            asyncio.wait_for(
                self.executor.execute_job(job.id, self.worker_id),
                timeout=timeout_seconds,
            )
        )
        renew = asyncio.create_task(self._renew_lease_loop(job.id))
        try:
            done, _ = await asyncio.wait({work, renew}, return_when=asyncio.FIRST_COMPLETED)
            if work in done:
                error = work.exception()
                if error is not None:
                    if isinstance(error, TimeoutError):
                        error_msg = f"Itinerary generation timed out after {timeout_seconds:.0f}s"
                    else:
                        error_msg = str(error)
                    logger.warning("Itinerary job %s failed: %s", job.id, error_msg)
                    non_retryable = isinstance(
                        error,
                        (
                            ForbiddenError,
                            InvalidStateTransitionError,
                            NotFoundError,
                            ConfigurationError,
                        ),
                    )
                    async with self.session_factory() as session:
                        jobs = ItineraryJobRepository(session)
                        retryable = (not non_retryable) and (job.attempts < job.max_attempts)
                        updated = await jobs.mark_failed(
                            job_id=job.id,
                            error=error_msg[:MAX_ERROR_LENGTH],
                            worker_id=self.worker_id,
                            retryable=retryable,
                            delay_seconds=min(10 * max(1, job.attempts), 60),
                        )
                        if not updated:
                            logger.warning(
                                "Itinerary worker %s no longer owns job %s; skipping mark_failed",
                                self.worker_id,
                                job.id,
                            )
                        await session.commit()
            else:
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
                async with self.session_factory() as session:
                    jobs = ItineraryJobRepository(session)
                    await jobs.release_lease(job_id=job.id, worker_id=self.worker_id)
                    await session.commit()
        finally:
            renew.cancel()
            await asyncio.gather(renew, return_exceptions=True)
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

    async def _renew_lease_loop(self, job_id: uuid.UUID) -> None:
        interval = max(self.settings.research_lease_seconds / 3, 1.0)
        while True:
            await asyncio.sleep(interval)
            # Keep renewing while a stop drains this job so in-flight work can
            # finish. _process cancels this loop when the work completes;
            # returning here only on a lost lease (below) is what makes
            # _process cancel and release the job.
            async with self.session_factory() as session:
                jobs = ItineraryJobRepository(session)
                renewed = await jobs.renew_lease(
                    job_id=job_id,
                    worker_id=self.worker_id,
                    lease_seconds=self.settings.research_lease_seconds,
                )
                await session.commit()
            if not renewed:
                logger.warning(
                    "Itinerary worker %s lost its lease on job %s", self.worker_id, job_id
                )
                return

    def _install_signal_handlers(self) -> None:
        install_stop_signal_handlers(self._stop)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _category_freshness_timestamp(content: ResearchContent, category: str) -> datetime | None:
    for item in content.category_statuses:
        if item.category == category and item.last_researched_at is not None:
            return _as_utc(item.last_researched_at)
    return None


def _is_incoming_snapshot_fresher(
    latest_content: ResearchContent,
    retried_content: ResearchContent,
    category: str,
) -> bool:
    existing_ts = _category_freshness_timestamp(latest_content, category)
    incoming_ts = _category_freshness_timestamp(retried_content, category)
    if existing_ts is None or incoming_ts is None:
        return False
    return incoming_ts >= existing_ts


def _merge_concurrent_category_retry(
    *,
    latest_content: ResearchContent,
    retried_content: ResearchContent,
    target_category: str,
) -> ResearchContent:
    """Apply a finished category-retry slice onto a concurrently updated active result."""
    merged_sources = list(latest_content.sources)
    existing_urls = {s.url for s in merged_sources}
    for src in retried_content.sources:
        if src.url not in existing_urls:
            merged_sources.append(src)
            existing_urls.add(src.url)

    snapshots = dict(latest_content.category_snapshots or {})
    snapshot_keys = (
        ("transportation", "flights", "trains", "transfers")
        if target_category == "transportation"
        else (target_category,)
    )
    for snap_key in snapshot_keys:
        if snap_key in (retried_content.category_snapshots or {}):
            if snap_key not in snapshots or _is_incoming_snapshot_fresher(
                latest_content, retried_content, snap_key
            ):
                snapshots[snap_key] = retried_content.category_snapshots[snap_key]

    latest_ts = _as_utc(latest_content.last_researched_at)
    retried_ts = _as_utc(retried_content.last_researched_at)
    if latest_ts is not None and retried_ts is not None:
        resolved_last_researched_at = max(latest_ts, retried_ts)
    else:
        resolved_last_researched_at = latest_ts or retried_ts or datetime.now(UTC)

    updates: dict[str, Any] = {
        "sources": merged_sources,
        "category_snapshots": snapshots,
        "last_researched_at": resolved_last_researched_at,
    }

    if target_category == "pricing":
        updates["budget"] = retried_content.budget
        if retried_content.booking_selection_note:
            updates["booking_selection_note"] = retried_content.booking_selection_note
    elif target_category == "attractions":
        updates["attractions"] = retried_content.attractions
        updates["local_experiences"] = retried_content.local_experiences
        updates["day_trips"] = retried_content.day_trips
        updates["restaurants"] = retried_content.restaurants
    elif target_category == "insights":
        updates["overview"] = retried_content.overview
        updates["highlights"] = retried_content.highlights
        updates["insights"] = retried_content.insights
    elif target_category == "practical_info":
        updates["practical_info"] = retried_content.practical_info
    elif target_category == "accommodation":
        updates["accommodation"] = retried_content.accommodation
    elif target_category in {"transportation", "flights", "trains", "transfers"}:
        slice_tp = (
            getattr(retried_content, "_recovered_transport_slice", None)
            or retried_content.transportation
        )
        updates["transportation"] = merge_transportation_slice(
            existing=latest_content.transportation,
            target_category=target_category,
            new_routes=slice_tp.routes,
            new_transfers=slice_tp.transfers,
            new_options=slice_tp.options,
            new_overview=slice_tp.overview,
        )
    elif target_category == "images":
        if (
            (
                latest_content.destination_image is None
                or not latest_content.destination_image.image_url
            )
            and retried_content.destination_image is not None
            and retried_content.destination_image.image_url
        ):
            updates["destination_image"] = retried_content.destination_image

        def _fill_images(existing_items: list[Any], retried_items: list[Any]) -> list[Any]:
            by_name = {
                normalize_place_identity(getattr(item, "name", "") or ""): getattr(
                    item, "image", None
                )
                for item in retried_items
                if getattr(item, "image", None) is not None
                and getattr(getattr(item, "image", None), "image_url", None)
            }
            out = []
            for item in existing_items:
                cur_img = getattr(item, "image", None)
                if cur_img is not None and getattr(cur_img, "image_url", None):
                    out.append(item)
                    continue
                found = by_name.get(normalize_place_identity(getattr(item, "name", "") or ""))
                out.append(item.model_copy(update={"image": found}) if found is not None else item)
            return out

        updates["attractions"] = _fill_images(
            latest_content.attractions, retried_content.attractions
        )
        updates["local_experiences"] = _fill_images(
            latest_content.local_experiences, retried_content.local_experiences
        )
        updates["restaurants"] = _fill_images(
            latest_content.restaurants, retried_content.restaurants
        )
        updates["day_trips"] = _fill_images(latest_content.day_trips, retried_content.day_trips)
        updates["accommodation"] = latest_content.accommodation.model_copy(
            update={
                "hotels": _fill_images(
                    latest_content.accommodation.hotels,
                    retried_content.accommodation.hotels,
                )
            }
        )

    merged = attach_research_evidence_refs(latest_content.model_copy(update=updates))
    statuses = compute_category_statuses(merged, now=datetime.now(UTC))
    return merged.model_copy(
        update={
            "category_statuses": statuses,
            "completeness_status": compute_overall_completeness(
                statuses, synthesis_status=merged.synthesis_status
            ),
        }
    )


def _preserve_selected_hotels_across_refresh(
    previous_result_payload: dict[str, Any],
    content: ResearchContent,
) -> ResearchContent:
    """Carry over explicit hotel selections across full refreshes only when matched."""
    prev_acc = previous_result_payload.get("accommodation")
    prev_hotels = prev_acc.get("hotels") if isinstance(prev_acc, dict) else []
    if not isinstance(prev_hotels, list) or not content.accommodation.hotels:
        return content

    selected_ids: set[str] = set()
    selected_names: set[str] = set()
    for prev_h in prev_hotels:
        if not isinstance(prev_h, dict) or not prev_h.get("is_selected"):
            continue
        if prev_h.get("id"):
            selected_ids.add(str(prev_h["id"]))
        if prev_h.get("name"):
            ident = normalize_place_identity(str(prev_h["name"]))
            if ident:
                selected_names.add(ident)

    if not selected_ids and not selected_names:
        return content

    updated_hotels = []
    for hotel in content.accommodation.hotels:
        matched = (bool(hotel.id) and hotel.id in selected_ids) or (
            bool(hotel.name) and normalize_place_identity(hotel.name) in selected_names
        )
        updated_hotels.append(
            hotel.model_copy(update={"is_selected": True})
            if matched and not hotel.is_selected
            else hotel
        )

    return content.model_copy(
        update={
            "accommodation": content.accommodation.model_copy(update={"hotels": updated_hotels})
        }
    )


__all__ = [
    "ItineraryWorker",
    "LeaseLostError",
    "ResearchJobTimeoutError",
    "ResearchWorker",
    "install_stop_signal_handlers",
]
