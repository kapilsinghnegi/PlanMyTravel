from __future__ import annotations

import argparse
import asyncio
import logging
from contextlib import suppress

from planmytravel.ai.graph.checkpointer import prune_checkpoints
from planmytravel.ai.llm.factory import build_llm_router
from planmytravel.ai.research.web.cache import SearchCache
from planmytravel.ai.research.web.cached import CachedWebResearchProvider
from planmytravel.ai.research.web.factory import build_web_research_provider
from planmytravel.core.config import get_settings
from planmytravel.core.logging import configure_logging
from planmytravel.db.session import create_engine, create_session_factory
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.services.research_execution import ResearchExecutor
from planmytravel.services.usage import UsageRecorder
from planmytravel.worker.runner import ItineraryWorker, ResearchWorker


async def run_worker(*, check_only: bool = False, run_once: bool = False) -> None:
    settings = get_settings()
    configure_logging(settings)
    settings.validate_runtime(require_ai=True, require_research=True)

    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    web = CachedWebResearchProvider(
        build_web_research_provider(settings),
        SearchCache(
            ttl_seconds=settings.tavily_cache_ttl_seconds,
            max_entries=settings.tavily_cache_max_entries,
        ),
    )
    router = build_llm_router(settings)
    executor = ResearchExecutor(
        settings=settings,
        session_factory=session_factory,
        web=web,
        llm=router,
        usage=UsageRecorder(session_factory),
    )

    try:
        if check_only:
            issues = [*web.validate_configuration()]
            issues.extend(router.validate_configuration())
            if issues:
                for issue in issues:
                    print(f"configuration error: {issue}")
                raise SystemExit(1)
            print("Research configuration OK")
            print(f"LLM providers: {router.provider_summary()}")
            print(f"Web research provider: {web.name}")
            return

        worker = ResearchWorker(
            settings=settings,
            session_factory=session_factory,
            executor=executor,
        )
        itinerary_executor = ItineraryExecutor(session_factory=session_factory)
        itinerary_worker = ItineraryWorker(
            settings=settings,
            session_factory=session_factory,
            executor=itinerary_executor,
        )

        if run_once:
            processed_res = await worker.run_once()
            processed_itin = await itinerary_worker.run_once()
            async with session_factory() as session:
                await prune_checkpoints(
                    session,
                    keep_latest=settings.checkpoint_retention_keep_latest,
                    max_age_days=settings.checkpoint_retention_max_age_days,
                    active_grace_seconds=settings.checkpoint_active_grace_seconds,
                )
                await session.commit()
            if not processed_res and not processed_itin:
                print("No pending research or itinerary jobs found to process.")
        else:
            stop_event = asyncio.Event()
            await asyncio.gather(
                worker.run(stop=stop_event),
                itinerary_worker.run(stop=stop_event),
                _run_checkpoint_maintenance(
                    session_factory=session_factory,
                    settings=settings,
                    stop=stop_event,
                ),
            )
    finally:
        await executor.aclose()
        await engine.dispose()


async def _run_checkpoint_maintenance(
    *,
    session_factory,
    settings,
    stop: asyncio.Event,
) -> None:
    interval = settings.checkpoint_prune_interval_seconds
    if interval <= 0:
        return
    maintenance_logger = logging.getLogger(__name__)
    while not stop.is_set():
        try:
            async with session_factory() as session:
                pruned = await prune_checkpoints(
                    session,
                    keep_latest=settings.checkpoint_retention_keep_latest,
                    max_age_days=settings.checkpoint_retention_max_age_days,
                    active_grace_seconds=settings.checkpoint_active_grace_seconds,
                )
                await session.commit()
            if pruned:
                maintenance_logger.info("Pruned %s obsolete LangGraph checkpoint(s)", pruned)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            maintenance_logger.warning("Checkpoint maintenance pass failed: %s", type(exc).__name__)
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="PlanMyTravel research worker")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate provider configuration and exit without polling",
    )
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Claim and process a single research job then exit",
    )
    args = parser.parse_args()
    asyncio.run(run_worker(check_only=args.check, run_once=args.run_once))


if __name__ == "__main__":
    main()
