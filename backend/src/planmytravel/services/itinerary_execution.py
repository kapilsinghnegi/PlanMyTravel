"""Execution service for background itinerary generation jobs."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import get_settings
from planmytravel.models.conversation import Conversation
from planmytravel.models.itinerary import ItineraryJobStatus
from planmytravel.models.message import MessageRole
from planmytravel.models.research import ResearchEvidence, ResearchResult
from planmytravel.models.trip import Trip
from planmytravel.planning.editor import parse_trip_constraints as _parse_trip_constraints
from planmytravel.planning.evidence import deduplicate_canonical_sources
from planmytravel.planning.generator import DefaultItineraryGenerator
from planmytravel.planning.geo.hierarchy import parse_destination_location, sanitize_coordinates
from planmytravel.planning.interfaces import AttractionCandidate, PlanningConstraints
from planmytravel.planning.selector import HybridAttractionSelector
from planmytravel.planning.zones import _default_destination_zone
from planmytravel.repositories.itinerary_job import ItineraryJobRepository
from planmytravel.repositories.messages import MessageRepository
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.itinerary_service import ItineraryService

logger = logging.getLogger(__name__)


class ItineraryExecutor:
    """Coordinates attraction shortlisting, review pauses, and schedule generation."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        generator: DefaultItineraryGenerator | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.generator = generator or DefaultItineraryGenerator()
        self.selector = HybridAttractionSelector()

    async def execute_job(self, job_id: uuid.UUID, worker_id: str) -> None:
        """Process an itinerary job according to its current lifecycle phase."""
        async with self.session_factory() as session:
            job_repo = ItineraryJobRepository(session)
            job = await job_repo.get_for_update(job_id)
            if job is None or job.locked_by != worker_id:
                return

            status = job.status
            trip_id = job.trip_id

        if status in (ItineraryJobStatus.QUEUED, ItineraryJobStatus.SELECTING_ATTRACTIONS):
            await self._run_attraction_selection(job_id, worker_id, trip_id)
        elif status in (ItineraryJobStatus.SCHEDULING, ItineraryJobStatus.VALIDATING):
            await self._run_schedule_generation(job_id, worker_id, trip_id)

    async def _load_latest_research(
        self, session: AsyncSession, trip_id: uuid.UUID
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        result_res = await session.execute(
            select(ResearchResult)
            .where(ResearchResult.trip_id == trip_id)
            .order_by(ResearchResult.is_active.desc(), ResearchResult.created_at.desc())
            .limit(1)
        )
        research_result = result_res.scalar_one_or_none()

        evidence_items: list[dict[str, Any]] = []
        if research_result:
            evidence_res = await session.execute(
                select(ResearchEvidence).where(ResearchEvidence.job_id == research_result.job_id)
            )
            evidence_items = [
                {"url": e.url, "title": e.title} for e in evidence_res.scalars().all()
            ]
        return (
            (
                {
                    **research_result.result,
                    **({"sources": research_result.sources} if research_result.sources else {}),
                }
                if research_result and isinstance(research_result.result, dict)
                else {}
            ),
            evidence_items,
        )

    async def _run_attraction_selection(
        self, job_id: uuid.UUID, worker_id: str, trip_id: uuid.UUID
    ) -> None:
        """Extract normalized attractions from research and pause for human review."""
        async with self.session_factory() as session:
            job_repo = ItineraryJobRepository(session)
            job = await job_repo.get_by_id(job_id)
            if job is None:
                return

            trip = await session.get(Trip, trip_id)
            if trip is None:
                await job_repo.mark_failed(
                    job_id=job_id, error="Trip not found", worker_id=worker_id
                )
                await session.commit()
                return

            research_data, evidence_items = await self._load_latest_research(session, trip_id)
            if not research_data:
                await job_repo.mark_failed(
                    job_id=job_id,
                    error="Destination research is required before building an itinerary.",
                    worker_id=worker_id,
                )
                await session.commit()
                return
            constraints = _parse_trip_constraints(
                trip.requirements or {}, research_data=research_data
            )

            persisted_selections: dict[str, str] = {}
            for att_id, raw in (getattr(trip, "attraction_selections", None) or {}).items():
                if isinstance(raw, dict):
                    st = str(raw.get("state") or "recommended")
                    persisted_selections[att_id] = (
                        "must_visit"
                        if st == "selected"
                        else (
                            st if st in {"recommended", "must_visit", "excluded"} else "recommended"
                        )
                    )
                elif isinstance(raw, str):
                    persisted_selections[att_id] = (
                        "must_visit"
                        if raw == "selected"
                        else (
                            raw
                            if raw in {"recommended", "must_visit", "excluded"}
                            else "recommended"
                        )
                    )
            merged_selections = {**persisted_selections, **(job.user_selections or {})}

            candidates = self.selector.extract_candidates_from_research(
                research_data=research_data,
                evidence_list=evidence_items,
                user_selections=merged_selections,
                currency=constraints.budget_currency,
            )

            if not candidates:
                await job_repo.mark_failed(
                    job_id=job_id,
                    error=(
                        "Destination research does not contain enough grounded attractions, "
                        "local experiences, or day trips to build an itinerary. "
                        "Retry research and try again."
                    ),
                    worker_id=worker_id,
                )
                await session.commit()
                return

            shortlist_payload = [
                {
                    "id": c.id,
                    "name": c.name,
                    "category": c.category,
                    "description": c.description,
                    "latitude": c.latitude,
                    "longitude": c.longitude,
                    "estimated_duration_minutes": c.estimated_duration_minutes,
                    "cost_estimate": c.cost_estimate,
                    "currency": c.currency,
                    "source_ids": c.source_ids,
                    "evidence_refs": c.evidence_refs,
                    "tags": c.tags,
                    "location_name": c.location_name,
                    "geographic_zone": c.geographic_zone,
                    "opening_hours": c.opening_hours,
                    "best_time_of_day": c.best_time_of_day,
                    "is_day_trip": c.is_day_trip,
                    "image_url": c.image_url,
                    "image_search_url": c.image_search_url,
                    "image_source_name": c.image_source_name,
                    "image_source_url": c.image_source_url,
                    "image_source_domain": c.image_source_domain,
                    "image_alt_text": c.image_alt_text,
                    "image_attribution": c.image_attribution,
                    "image_license": c.image_license,
                    "image_license_url": c.image_license_url,
                    "image_reuse_status": c.image_reuse_status,
                    "image_width": c.image_width,
                    "image_height": c.image_height,
                    "booking_links": c.booking_links,
                    "rating": c.rating,
                    "review_count": c.review_count,
                    "confidence_status": c.confidence_status,
                    "selection_state": c.selection_state,
                    "match_reasons": c.match_reasons,
                }
                for c in candidates
            ]

            await job_repo.pause_for_review(
                job_id=job_id,
                worker_id=worker_id,
                shortlist=shortlist_payload,
            )

            await self._add_assistant_message(
                session,
                trip_id=trip_id,
                content=(
                    f"I've shortlisted {len(candidates)} attractions and excursion options for "
                    f"your trip to {constraints.destination}. Review them in the Itinerary tab "
                    "to mark must-visits or skip any spots, then confirm to build your schedule."
                ),
            )
            await session.commit()
            logger.info("Paused itinerary job %s awaiting attraction review", job_id)

    async def _run_schedule_generation(
        self, job_id: uuid.UUID, worker_id: str, trip_id: uuid.UUID
    ) -> None:
        """Build feasible schedule, reconcile authoritative budget, validate, and persist."""
        async with self.session_factory() as session:
            job_repo = ItineraryJobRepository(session)
            itinerary_service = ItineraryService(session, get_settings())

            job = await job_repo.get_by_id(job_id)
            if job is None:
                return

            trip = await session.get(Trip, trip_id)
            if trip is None:
                await job_repo.mark_failed(
                    job_id=job_id, error="Trip not found", worker_id=worker_id
                )
                await session.commit()
                return

            research_data, _ = await self._load_latest_research(session, trip_id)
            constraints = _parse_trip_constraints(
                trip.requirements or {}, research_data=research_data
            )
            user_selections = job.user_selections or {}

            candidates: list[AttractionCandidate] = []
            for item in job.shortlist:
                cand_id = item["id"]
                state = user_selections.get(cand_id, item.get("selection_state", "recommended"))
                clean_lat, clean_lon, _, _ = sanitize_coordinates(
                    item.get("latitude"), item.get("longitude"), reject_null_island=True
                )
                candidates.append(
                    AttractionCandidate(
                        id=cand_id,
                        name=item["name"],
                        category=item["category"],
                        description=item["description"],
                        latitude=clean_lat,
                        longitude=clean_lon,
                        estimated_duration_minutes=item.get("estimated_duration_minutes"),
                        cost_estimate=item.get("cost_estimate"),
                        currency=item.get("currency", constraints.budget_currency),
                        source_ids=item.get("source_ids", []),
                        evidence_refs=item.get("evidence_refs", []),
                        tags=item.get("tags", []),
                        location_name=item.get("location_name"),
                        geographic_zone=item.get("geographic_zone"),
                        opening_hours=item.get("opening_hours"),
                        best_time_of_day=item.get("best_time_of_day"),
                        is_day_trip=bool(item.get("is_day_trip", False)),
                        image_url=item.get("image_url"),
                        image_search_url=item.get("image_search_url"),
                        image_source_name=item.get("image_source_name"),
                        image_source_url=item.get("image_source_url"),
                        image_source_domain=item.get("image_source_domain"),
                        image_alt_text=item.get("image_alt_text"),
                        image_attribution=item.get("image_attribution"),
                        image_license=item.get("image_license"),
                        image_license_url=item.get("image_license_url"),
                        image_reuse_status=item.get("image_reuse_status"),
                        image_width=item.get("image_width"),
                        image_height=item.get("image_height"),
                        booking_links=item.get("booking_links", []),
                        rating=item.get("rating"),
                        review_count=item.get("review_count"),
                        confidence_status=item.get("confidence_status", "estimated"),
                        selection_state=state,
                        match_reasons=item.get("match_reasons", []),
                    )
                )

            if not candidates:
                await job_repo.mark_failed(
                    job_id=job_id,
                    error=(
                        "No grounded attractions, local experiences, or day trips are available "
                        "in the shortlist to build an itinerary. Retry research and try again."
                    ),
                    worker_id=worker_id,
                )
                await session.commit()
                return

            fx_rates = await build_trip_fx_table(
                session,
                get_settings(),
                target_currency=constraints.budget_currency,
                payloads=(research_data, candidates),
                destination=constraints.destination,
            )
            plan = await self.generator.generate_itinerary(
                candidates, constraints, fx_rates=fx_rates
            )
            create_request = DefaultItineraryGenerator.plan_to_create_request(plan)
            canon_sources, _ = deduplicate_canonical_sources(
                (research_data or {}).get("sources") or []
            )
            create_request.generation_metadata["evidence_sources"] = [
                src.model_dump(mode="json") for src in canon_sources
            ]

            itinerary_resp = await itinerary_service.create_itinerary(
                trip_id, RequestIdentity.from_trip(trip), create_request, commit=False
            )

            await job_repo.mark_completed(
                job_id=job_id,
                itinerary_id=itinerary_resp.id,
                worker_id=worker_id,
            )

            await self._add_assistant_message(
                session,
                trip_id=trip_id,
                content=(
                    f"Your {constraints.days_count}-day itinerary for {constraints.destination} "
                    "is ready! Activities are organized by geographic area with realistic transit "
                    "buffers, dedicated day-trip handling, and a reconciled budget summary."
                ),
            )
            await session.commit()
            logger.info("Successfully generated itinerary %s for job %s", itinerary_resp.id, job_id)

    def _build_fallback_candidates(
        self, constraints: PlanningConstraints
    ) -> list[AttractionCandidate]:
        """Provide destination-aware baseline candidates if research produced none."""
        dest = (
            constraints.confirmed_destinations[0]
            if constraints.confirmed_destinations
            else constraints.destination
        )
        parsed = parse_destination_location(dest)
        is_broad = bool(parsed and parsed.location_type in ("country", "region"))
        primary_zone = _default_destination_zone(dest)
        secondary_zone = dest if is_broad else f"{dest} Surroundings"
        return [
            AttractionCandidate(
                id=f"{dest.lower()}-historic-center",
                name=f"{dest} Cultural Highlights" if is_broad else f"{dest} Historic Center",
                category="Cultural",
                description=f"Explore the historic landmarks, culture, and heritage of {dest}.",
                estimated_duration_minutes=120,
                cost_estimate=0.0,
                currency=constraints.budget_currency,
                geographic_zone=primary_zone,
                selection_state="recommended",
                match_reasons=["Core landmark for destination"],
            ),
            AttractionCandidate(
                id=f"{dest.lower()}-local-market",
                name=(
                    f"{dest} Culinary & Market Discovery" if is_broad else f"{dest} Central Market"
                ),
                category="Experience",
                description=f"Experience regional flavors and local atmosphere in {dest}.",
                estimated_duration_minutes=90,
                cost_estimate=None,
                currency=constraints.budget_currency,
                geographic_zone=primary_zone,
                selection_state="recommended",
                match_reasons=["Authentic local food and culture"],
            ),
            AttractionCandidate(
                id=f"{dest.lower()}-city-viewpoint",
                name=f"{dest} Scenic Highlights" if is_broad else f"{dest} Scenic Viewpoint",
                category="Nature",
                description=f"Take in scenic vistas and landscape highlights in {dest}.",
                estimated_duration_minutes=60,
                cost_estimate=None,
                currency=constraints.budget_currency,
                geographic_zone=secondary_zone,
                selection_state="recommended",
                match_reasons=["Top scenic panoramic view"],
            ),
        ]

    async def _add_assistant_message(
        self,
        session: AsyncSession,
        *,
        trip_id: uuid.UUID,
        content: str,
    ) -> None:
        """Add an assistant message to the trip's conversation if one exists."""
        conv_res = await session.execute(
            select(Conversation).where(Conversation.trip_id == trip_id).limit(1)
        )
        conversation = conv_res.scalar_one_or_none()
        if conversation is not None:
            msg_repo = MessageRepository(session)
            await msg_repo.add(
                conversation_id=conversation.id,
                role=MessageRole.ASSISTANT,
                content=content,
            )
