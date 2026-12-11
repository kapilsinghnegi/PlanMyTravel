from __future__ import annotations

import argparse
import asyncio
import logging
from collections.abc import Sequence
from contextlib import suppress

from planmytravel.ai.graph.checkpointer import prune_checkpoints
from planmytravel.ai.llm.factory import build_llm_router
from planmytravel.ai.research.web.cache import SearchCache
from planmytravel.core.config import get_settings
from planmytravel.core.logging import configure_logging
from planmytravel.db.session import create_engine, create_session_factory
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.worker.runner import (
    ItineraryWorker,
    ResearchWorker,
    install_stop_signal_handlers,
)


async def run_worker(*, check_only: bool = False, run_once: bool = False) -> None:
    settings = get_settings()
    configure_logging(settings)
    settings.validate_runtime(require_ai=False, require_research=False)

    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    search_cache = SearchCache(
        ttl_seconds=settings.tavily_cache_ttl_seconds,
        max_entries=settings.tavily_cache_max_entries,
    )

    try:
        if check_only:
            has_admin_ai = bool(
                settings.groq_api_key.get_secret_value().strip()
                or (
                    settings.fallback_llm_configured
                    and settings.fallback_llm_is_complete()
                    and settings.fallback_llm_api_key.get_secret_value().strip()
                )
            )
            has_admin_web = bool(settings.tavily_api_key.get_secret_value().strip())
            has_byok_encryption = bool(settings.provider_encryption_key.get_secret_value().strip())
            if not (has_admin_ai and has_admin_web) and not has_byok_encryption:
                print(
                    "configuration error: neither complete admin keys nor "
                    "PROVIDER_ENCRYPTION_KEY for BYOK are configured."
                )
                raise SystemExit(1)

            print("Research worker configuration OK")
            if has_admin_ai:
                router = build_llm_router(settings)
                try:
                    print(f"Admin LLM providers: {router.provider_summary()}")
                finally:
                    await router.aclose()
            else:
                print("Admin LLM providers: not configured (BYOK user keys required)")
            print(
                f"Admin Web search ({settings.research_search_provider}): "
                f"{'configured' if has_admin_web else 'not configured (BYOK user keys required)'}"
            )
            print(
                f"BYOK key encryption: {'configured' if has_byok_encryption else 'not configured'}"
            )
            return

        worker = ResearchWorker(
            settings=settings,
            session_factory=session_factory,
            search_cache=search_cache,
            use_dynamic_providers=True,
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
            install_stop_signal_handlers(stop_event)
            await _await_workers(
                [
                    asyncio.create_task(worker.run(stop=stop_event)),
                    asyncio.create_task(itinerary_worker.run(stop=stop_event)),
                    asyncio.create_task(
                        _run_checkpoint_maintenance(
                            session_factory=session_factory,
                            settings=settings,
                            stop=stop_event,
                        )
                    ),
                ],
                stop_event,
            )
    finally:
        await engine.dispose()


async def _await_workers(tasks: Sequence[asyncio.Task[None]], stop_event: asyncio.Event) -> None:
    """Wait for all worker loops, draining peers if one of them fails."""
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        stop_event.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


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
