"""Evidence-first research execution.

Orchestration lives here instead of inside the worker so the queue lifecycle and
the research workflow stay independently testable. External calls never run
inside a database transaction: evidence is committed immediately after each
successful search, and synthesis reads only persisted evidence.

Searches run concurrently with a bounded pool, but evidence is persisted
sequentially so two queries returning the same URL cannot race the per-job URL
uniqueness constraint.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.research.attraction_recovery import (
    build_category_queries_for_target,
    recover_attractions_from_evidence,
)
from planmytravel.ai.research.booking.orchestrator import BookingResearchOrchestrator
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.engine import (
    _assemble_budget,
    assemble_research,
    attach_research_evidence_refs,
    build_incomplete_research,
    compute_category_statuses,
    compute_overall_completeness,
    merge_sources,
    recompute_pricing_only,
    remap_content_source_ids,
)
from planmytravel.ai.research.evidence import classify_evidence
from planmytravel.ai.research.normalization import (
    normalize_attractions,
    normalize_day_trips,
    normalize_experiences,
    normalize_restaurants,
)
from planmytravel.ai.research.pricing_recovery import recover_pricing_from_evidence
from planmytravel.ai.research.queries import ResearchQuery, build_queries
from planmytravel.ai.research.sources import normalize_url, sources_from_evidence
from planmytravel.ai.research.synthesis import ResearchSynthesizer
from planmytravel.ai.research.visual import enrich_research_images
from planmytravel.ai.research.web.provider import WebResearchProvider
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebSearchResponse,
)
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIProviderNotConfiguredError, ResearchUnavailableError
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.money import FXRateTable
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.repositories.research import ResearchEvidenceRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    ResearchContent,
)
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.research_freshness import extract_category_snapshot
from planmytravel.services.usage import UsageRecorder

logger = logging.getLogger(__name__)

_MAX_EVIDENCE_CONTENT = 8_000

# These failures will not recover by retrying the same provider, so the job can
# still produce a useful, source-only result instead of failing outright.
_PERMANENT_LLM_CATEGORIES = frozenset({LLMErrorCategory.CONFIGURATION, LLMErrorCategory.AUTH})

_SYNTHESIS_UNAVAILABLE_REASON = (
    "The personalized summary is temporarily unavailable, so this research is "
    "incomplete and only the retrieved sources are shown."
)


def _has_budget_figures(budget: object) -> bool:
    if getattr(budget, "total_estimate", None) is not None:
        return True
    breakdown = getattr(budget, "breakdown", None) or []
    return any(
        not getattr(item, "is_missing", False) and getattr(item, "amount", None) is not None
        for item in breakdown
    )


class ResearchExecutor:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        web: WebResearchProvider,
        llm: LLMProvider,
        usage: UsageRecorder | None = None,
        groq_credential_source: str = "admin",
        tavily_credential_source: str = "admin",
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.web = web
        self.llm = llm
        self.usage = usage
        self.groq_credential_source = groq_credential_source
        self.tavily_credential_source = tavily_credential_source
        self.synthesizer = ResearchSynthesizer(llm, settings)

    async def run(
        self,
        job_id: uuid.UUID,
        requirements: TripRequirements,
        *,
        run_type: str = "full",
        target_category: str | None = None,
        active_content: ResearchContent | None = None,
    ) -> ResearchContent:
        if run_type == "category_retry" and target_category and active_content is not None:
            return await self.run_category_retry(
                job_id=job_id,
                requirements=requirements,
                target_category=target_category,
                active_content=active_content,
            )

        brief = build_brief(requirements)
        queries = _dedupe_queries(build_queries(brief, self.settings, requirements=requirements))

        existing = await self._load_evidence(job_id)
        completed = {str(getattr(item, "query", "") or "") for item in existing}
        pending = [query for query in queries if query.query not in completed]

        failures = await self._collect(job_id, pending)
        if self.tavily_credential_source == "user":
            auth_failure = next(
                (f for f in failures if f.category is WebErrorCategory.AUTH),
                None,
            )
            if auth_failure is not None:
                raise auth_failure

        evidence = await self._load_evidence(job_id)
        if not evidence:
            if failures:
                raise failures[0]
            raise ResearchUnavailableError(
                "Research could not be completed because no sources were retrieved"
            )

        sources = sources_from_evidence(
            evidence,
            max_sources=self.settings.research_max_sources,
            default_retrieved_at=datetime.now(UTC),
        )
        if not sources:
            raise ResearchUnavailableError(
                "Research could not be completed because no usable sources were retrieved"
            )

        cost_evidence = any(
            str(getattr(item, "section", "")) == "costs"
            and str(getattr(item, "verification", "unverified")) != "unverified"
            for item in evidence
        )

        try:
            draft, completion = await self.synthesizer.synthesize(
                brief=brief,
                evidence=evidence,
                sources=sources,
            )
        except LLMProviderFailure as exc:
            if self.usage is not None:
                await self.usage.record_failure(
                    job_id=job_id,
                    operation="research_synthesis",
                    failure=exc,
                )
            if self.groq_credential_source != "user" and exc.category in _PERMANENT_LLM_CATEGORIES:
                logger.warning(
                    "Synthesis unavailable for job %s (%s); persisting source-only research",
                    job_id,
                    exc.category.value,
                )
                return build_incomplete_research(
                    sources,
                    requirements,
                    reason=_SYNTHESIS_UNAVAILABLE_REASON,
                )
            raise
        except AIProviderNotConfiguredError:
            logger.warning(
                "No AI provider configured for job %s; persisting source-only research",
                job_id,
            )
            return build_incomplete_research(
                sources,
                requirements,
                reason=_SYNTHESIS_UNAVAILABLE_REASON,
            )

        if self.usage is not None:
            await self.usage.record_completion(
                job_id=job_id,
                operation="research_synthesis",
                completion=completion,
            )

        # Focused attraction recovery: if the broad synthesis returned 0 attractions
        # while retrieved sources exist, run a secondary attraction extraction pass
        # strictly grounded in retrieved evidence (never fabricated).
        if not draft.attractions and evidence:
            try:
                att_evidence_count = sum(
                    1 for item in evidence if getattr(item, "section", None) == "attractions"
                )
                if att_evidence_count < 2:
                    extra = [
                        ResearchQuery(
                            section=sec,
                            query=q,
                            max_results=self.settings.research_max_results_per_query,
                            search_depth=self.settings.tavily_search_depth,
                        )
                        for sec, q in build_category_queries_for_target(
                            target_category="attractions",
                            brief=brief,
                            max_queries=2,
                        )
                    ]
                    extra_pending = [q for q in _dedupe_queries(extra) if q.query not in completed]
                    if extra_pending:
                        await self._collect(job_id, extra_pending)
                        evidence = await self._load_evidence(job_id)
                        sources = sources_from_evidence(
                            evidence,
                            max_sources=self.settings.research_max_sources,
                            default_retrieved_at=datetime.now(UTC),
                        )

                recovered, rec_completion = await recover_attractions_from_evidence(
                    provider=self.llm,
                    brief=brief,
                    sources=sources,
                    evidence_items=evidence,
                    reasoning_effort=self.settings.research_reasoning_effort,
                )
                if self.usage is not None and rec_completion.data:
                    await self.usage.record_completion(
                        job_id=job_id,
                        operation="research_attraction_recovery",
                        completion=rec_completion,
                    )
                if recovered.attractions:
                    draft = draft.model_copy(
                        update={
                            "attractions": recovered.attractions,
                            "local_experiences": draft.local_experiences
                            or recovered.local_experiences,
                            "day_trips": draft.day_trips or recovered.day_trips,
                            "restaurants": draft.restaurants or recovered.restaurants,
                        }
                    )
            except Exception as rec_exc:
                logger.warning(
                    "Attraction recovery fallback failed safely for job %s: %s",
                    job_id,
                    rec_exc,
                )

        if not _has_budget_figures(draft.budget) and evidence:
            try:
                cost_evidence_count = sum(
                    1 for item in evidence if getattr(item, "section", None) == "costs"
                )
                if cost_evidence_count < 2:
                    extra_cost = [
                        ResearchQuery(
                            section=sec,
                            query=q,
                            max_results=self.settings.research_max_results_per_query,
                            search_depth=self.settings.tavily_search_depth,
                        )
                        for sec, q in build_category_queries_for_target(
                            target_category="pricing",
                            brief=brief,
                            max_queries=2,
                        )
                    ]
                    extra_cost_pending = [
                        q for q in _dedupe_queries(extra_cost) if q.query not in completed
                    ]
                    if extra_cost_pending:
                        await self._collect(job_id, extra_cost_pending)
                        evidence = await self._load_evidence(job_id)
                        sources = sources_from_evidence(
                            evidence,
                            max_sources=self.settings.research_max_sources,
                            default_retrieved_at=datetime.now(UTC),
                        )

                recovered_budget, price_completion = await recover_pricing_from_evidence(
                    provider=self.llm,
                    brief=brief,
                    sources=sources,
                    evidence_items=evidence,
                    reasoning_effort=self.settings.research_reasoning_effort,
                )
                if self.usage is not None and price_completion.data:
                    await self.usage.record_completion(
                        job_id=job_id,
                        operation="research_pricing_recovery",
                        completion=price_completion,
                    )
                if _has_budget_figures(recovered_budget):
                    draft = draft.model_copy(update={"budget": recovered_budget})
            except Exception as price_exc:
                logger.warning(
                    "Pricing recovery fallback failed safely for job %s: %s",
                    job_id,
                    price_exc,
                )

        evidence_dicts = [
            {
                "url": str(getattr(item, "url", "") or ""),
                "title": str(getattr(item, "title", "") or ""),
                "content": str(getattr(item, "content", "") or ""),
            }
            for item in evidence
        ]
        fx_rates = await self._build_fx_table(
            requirements=requirements,
            payloads=(draft,),
        )
        assembled = assemble_research(
            draft,
            sources,
            requirements,
            cost_evidence=cost_evidence,
            evidence=evidence_dicts,
            fx_rates=fx_rates,
        )
        return await enrich_research_images(assembled)

    async def _build_fx_table(
        self,
        *,
        requirements: TripRequirements,
        payloads: tuple[object, ...],
    ) -> FXRateTable:
        target = requirements.budget.currency if requirements.budget else None
        if not target or self.session_factory is None:
            return FXRateTable()
        async with self.session_factory() as fx_session:
            table = await build_trip_fx_table(
                fx_session,
                self.settings,
                target_currency=target,
                payloads=payloads,
                destination=requirements.destination,
            )
            await fx_session.commit()
            return table

    async def run_category_retry(
        self,
        *,
        job_id: uuid.UUID,
        requirements: TripRequirements,
        target_category: str,
        active_content: ResearchContent,
    ) -> ResearchContent:
        """Refresh a single research category without discarding unrelated sections."""
        now = datetime.now(UTC)
        brief = build_brief(requirements)

        if target_category == "images":
            enriched = await enrich_research_images(active_content)
            snapshots = dict(enriched.category_snapshots or {})
            snapshots["images"] = extract_category_snapshot(requirements, "images")
            temp = enriched.model_copy(
                update={"last_researched_at": now, "category_snapshots": snapshots}
            )
            statuses = compute_category_statuses(temp, now=now)
            return temp.model_copy(
                update={
                    "category_statuses": statuses,
                    "completeness_status": compute_overall_completeness(
                        statuses, synthesis_status=temp.synthesis_status
                    ),
                }
            )

        if target_category == "pricing":
            fx_rates = await self._build_fx_table(
                requirements=requirements,
                payloads=(active_content,),
            )
            recomputed = recompute_pricing_only(
                active_content, requirements, now=now, fx_rates=fx_rates
            )
            if _has_budget_figures(recomputed.budget):
                return recomputed

        # Build category-specific search queries
        raw_queries: list[ResearchQuery] = []
        if target_category in {"accommodation", "flights", "trains", "transfers", "transportation"}:
            cat_entries = BookingResearchOrchestrator.build_category_queries(
                brief, requirements, self.settings
            )
            allowed_sections = (
                {"accommodation"}
                if target_category == "accommodation"
                else (
                    {target_category}
                    if target_category in {"flights", "trains", "transfers"}
                    else {"flights", "trains", "transfers", "transportation"}
                )
            )
            for sec, q_str in cat_entries:
                if sec in allowed_sections:
                    raw_queries.append(
                        ResearchQuery(
                            section=sec,
                            query=q_str,
                            max_results=self.settings.research_max_results_per_query,
                            search_depth=self.settings.tavily_search_depth,
                        )
                    )
            for q in build_queries(brief, self.settings, requirements=requirements):
                if q.section in allowed_sections:
                    raw_queries.append(q)
        else:
            for sec, q_str in build_category_queries_for_target(
                target_category=target_category,
                brief=brief,
                max_queries=3,
            ):
                raw_queries.append(
                    ResearchQuery(
                        section=sec,
                        query=q_str,
                        max_results=self.settings.research_max_results_per_query,
                        search_depth=self.settings.tavily_search_depth,
                    )
                )

        deduped = _dedupe_queries(raw_queries)
        existing = await self._load_evidence(job_id)
        completed = {str(getattr(item, "query", "") or "") for item in existing}
        pending = [query for query in deduped if query.query not in completed]
        failures = await self._collect(job_id, pending)
        if self.tavily_credential_source == "user":
            auth_failure = next(
                (f for f in failures if f.category is WebErrorCategory.AUTH),
                None,
            )
            if auth_failure is not None:
                raise auth_failure
        evidence = await self._load_evidence(job_id)
        if not evidence:
            if failures:
                raise failures[0]
            raise ResearchUnavailableError(
                f"Could not gather sources to refresh {target_category.replace('_', ' ')}"
            )

        new_sources = sources_from_evidence(
            evidence,
            max_sources=self.settings.research_max_sources,
            default_retrieved_at=now,
        )
        merged_sources, id_map = merge_sources(
            active_content.sources, new_sources, max_sources=self.settings.research_max_sources
        )
        source_map = {src.id: src for src in merged_sources}
        evidence_dicts = [
            {
                "url": str(getattr(item, "url", "") or ""),
                "title": str(getattr(item, "title", "") or ""),
                "content": str(getattr(item, "content", "") or ""),
            }
            for item in evidence
        ]

        if target_category == "attractions":
            recovered, rec_completion = await recover_attractions_from_evidence(
                provider=self.llm,
                brief=brief,
                sources=new_sources,
                evidence_items=evidence,
                reasoning_effort=self.settings.research_reasoning_effort,
            )
            if self.usage is not None and rec_completion.data:
                await self.usage.record_completion(
                    job_id=job_id,
                    operation="research_category_attractions",
                    completion=rec_completion,
                )
            remap_attractions = [
                a.model_copy(update={"source_ids": [id_map.get(sid, sid) for sid in a.source_ids]})
                for a in recovered.attractions
            ]
            remap_exps = [
                e.model_copy(update={"source_ids": [id_map.get(sid, sid) for sid in e.source_ids]})
                for e in recovered.local_experiences
            ]
            remap_trips = [
                d.model_copy(update={"source_ids": [id_map.get(sid, sid) for sid in d.source_ids]})
                for d in recovered.day_trips
            ]
            remap_rests = [
                r.model_copy(update={"source_ids": [id_map.get(sid, sid) for sid in r.source_ids]})
                for r in recovered.restaurants
            ]
            enricher = ImageEnricher(allow_category_fallback=False)
            destination = requirements.destination or active_content.destination
            currency = active_content.budget.currency or (
                requirements.budget.currency if requirements.budget else None
            )
            prev_att_images = {
                normalize_place_identity(a.name): a.image
                for a in active_content.attractions
                if a.image is not None and a.image.image_url
            }
            fx_rates = await self._build_fx_table(
                requirements=requirements,
                payloads=(remap_attractions, remap_exps, remap_trips, remap_rests, active_content),
            )
            norm_att = normalize_attractions(
                remap_attractions,
                destination=destination,
                source_map=source_map,
                evidence=evidence_dicts,
                default_currency=currency,
                now=now,
                enricher=enricher,
                fx_rates=fx_rates,
            )
            norm_att = [
                a.model_copy(update={"image": prev_att_images[normalize_place_identity(a.name)]})
                if (
                    normalize_place_identity(a.name) in prev_att_images
                    and (a.image is None or not a.image.image_url)
                )
                else a
                for a in norm_att
            ]
            att_identities = {normalize_place_identity(a.name) for a in norm_att}
            norm_exp = normalize_experiences(
                remap_exps,
                destination=destination,
                existing_identities=att_identities,
                source_map=source_map,
                evidence=evidence_dicts,
                default_currency=currency,
                now=now,
                enricher=enricher,
                fx_rates=fx_rates,
            )
            norm_trips = normalize_day_trips(
                remap_trips,
                destination=destination,
                source_map=source_map,
                evidence=evidence_dicts,
                default_currency=currency,
                now=now,
                enricher=enricher,
                fx_rates=fx_rates,
            )
            norm_rest = normalize_restaurants(
                remap_rests,
                destination=destination,
                source_map=source_map,
                evidence=evidence_dicts,
                default_currency=currency,
                now=now,
                enricher=enricher,
                fx_rates=fx_rates,
                requirements=requirements,
            )
            snapshots = dict(active_content.category_snapshots or {})
            snapshots["attractions"] = extract_category_snapshot(requirements, "attractions")
            merged_content = attach_research_evidence_refs(
                active_content.model_copy(
                    update={
                        "attractions": norm_att,
                        "local_experiences": norm_exp or active_content.local_experiences,
                        "day_trips": norm_trips or active_content.day_trips,
                        "restaurants": norm_rest or active_content.restaurants,
                        "sources": merged_sources,
                        "last_researched_at": now,
                        "category_snapshots": snapshots,
                    }
                ),
                evidence=evidence_dicts,
            )
            enriched = await enrich_research_images(merged_content)
            statuses = compute_category_statuses(enriched, now=now)
            return enriched.model_copy(
                update={
                    "category_statuses": statuses,
                    "completeness_status": compute_overall_completeness(
                        statuses, synthesis_status=enriched.synthesis_status
                    ),
                }
            )

        if target_category == "pricing":
            try:
                recovered_budget, price_completion = await recover_pricing_from_evidence(
                    provider=self.llm,
                    brief=brief,
                    sources=new_sources,
                    evidence_items=evidence,
                    reasoning_effort=self.settings.research_reasoning_effort,
                )
            except AIProviderNotConfiguredError:
                return recompute_pricing_only(active_content, requirements, now=now)
            if self.usage is not None and price_completion.data:
                await self.usage.record_completion(
                    job_id=job_id,
                    operation="research_category_pricing",
                    completion=price_completion,
                )
            fx_rates = await self._build_fx_table(
                requirements=requirements,
                payloads=(recovered_budget, active_content),
            )
            assembled_budget, selection_note = _assemble_budget(
                recovered_budget,
                requirements,
                has_cost_evidence=True,
                hotels=active_content.accommodation.hotels,
                routes=active_content.transportation.routes,
                fx_rates=fx_rates,
            )
            snapshots = dict(active_content.category_snapshots or {})
            snapshots["pricing"] = extract_category_snapshot(requirements, "pricing")
            merged_content = attach_research_evidence_refs(
                active_content.model_copy(
                    update={
                        "budget": assembled_budget,
                        "booking_selection_note": (
                            selection_note or active_content.booking_selection_note
                        ),
                        "sources": merged_sources,
                        "last_researched_at": now,
                        "category_snapshots": snapshots,
                    }
                ),
                evidence=evidence_dicts,
            )
            return recompute_pricing_only(merged_content, requirements, now=now, fx_rates=fx_rates)

        # General category retry via synthesizer for remaining section-scoped categories
        draft, completion = await self.synthesizer.synthesize(
            brief=brief,
            evidence=evidence,
            sources=new_sources,
        )
        if self.usage is not None:
            await self.usage.record_completion(
                job_id=job_id,
                operation=f"research_category_{target_category}",
                completion=completion,
            )
        fx_rates = await self._build_fx_table(
            requirements=requirements,
            payloads=(draft, active_content),
        )
        re_assembled = assemble_research(
            draft,
            new_sources,
            requirements,
            cost_evidence=True,
            evidence=evidence_dicts,
            fx_rates=fx_rates,
        )
        re_assembled = remap_content_source_ids(re_assembled, id_map)
        updates: dict[str, object] = {
            "sources": merged_sources,
            "last_researched_at": now,
        }
        snapshots = dict(active_content.category_snapshots or {})
        selected_hotel_ids = {
            h.id for h in active_content.accommodation.hotels if h.is_selected and h.id
        }
        selected_hotel_names = {
            normalize_place_identity(h.name)
            for h in active_content.accommodation.hotels
            if h.is_selected and h.name
        }
        selected_route_ids = {
            r.id for r in active_content.transportation.routes if r.is_selected and r.id
        }

        if target_category == "insights":
            updates["overview"] = re_assembled.overview
            updates["highlights"] = re_assembled.highlights
            updates["insights"] = re_assembled.insights
            snapshots["insights"] = extract_category_snapshot(requirements, "insights")
        elif target_category == "practical_info":
            updates["practical_info"] = re_assembled.practical_info
            snapshots["practical_info"] = extract_category_snapshot(requirements, "practical_info")
        elif target_category == "accommodation":
            prev_hotel_images = {
                normalize_place_identity(h.name): h.image
                for h in active_content.accommodation.hotels
                if h.image is not None and h.image.image_url
            }
            hotels = [
                h.model_copy(
                    update={
                        "is_selected": (
                            (bool(h.id) and h.id in selected_hotel_ids)
                            or (
                                bool(h.name)
                                and normalize_place_identity(h.name) in selected_hotel_names
                            )
                            or h.is_selected
                        ),
                        "image": (
                            prev_hotel_images[normalize_place_identity(h.name)]
                            if normalize_place_identity(h.name) in prev_hotel_images
                            and (h.image is None or not h.image.image_url)
                            else h.image
                        ),
                    }
                )
                for h in re_assembled.accommodation.hotels
            ]
            updates["accommodation"] = re_assembled.accommodation.model_copy(
                update={"hotels": hotels}
            )
            snapshots["accommodation"] = extract_category_snapshot(requirements, "accommodation")
        elif target_category in {"transportation", "flights", "trains", "transfers"}:
            routes = [
                r.model_copy(update={"is_selected": (r.id in selected_route_ids) or r.is_selected})
                for r in re_assembled.transportation.routes
            ]
            updates["transportation"] = re_assembled.transportation.model_copy(
                update={"routes": routes}
            )
            for key in ("transportation", "flights", "trains", "transfers"):
                snapshots[key] = extract_category_snapshot(requirements, key)

        updates["category_snapshots"] = snapshots
        merged_content = attach_research_evidence_refs(
            active_content.model_copy(update=updates),
            evidence=evidence_dicts,
        )
        if target_category in {
            "accommodation",
            "transportation",
            "flights",
            "trains",
            "transfers",
        }:
            merged_content = recompute_pricing_only(
                merged_content, requirements, now=now, fx_rates=fx_rates
            )
        enriched = await enrich_research_images(merged_content)
        statuses = compute_category_statuses(enriched, now=now)
        return enriched.model_copy(
            update={
                "category_statuses": statuses,
                "completeness_status": compute_overall_completeness(
                    statuses, synthesis_status=enriched.synthesis_status
                ),
            }
        )

    async def _collect(
        self,
        job_id: uuid.UUID,
        pending: list[ResearchQuery],
    ) -> list[WebResearchFailure]:
        if not pending:
            return []

        semaphore = asyncio.Semaphore(self.settings.research_max_concurrency)

        async def fetch(
            query: ResearchQuery,
        ) -> tuple[ResearchQuery, WebSearchResponse | None, WebResearchFailure | None]:
            async with semaphore:
                try:
                    response = await self.web.search(
                        query=query.query,
                        max_results=query.max_results,
                        search_depth=query.search_depth,
                    )
                except WebResearchFailure as exc:
                    return query, None, exc
                return query, response, None

        outcomes = await asyncio.gather(*(fetch(query) for query in pending))

        failures: list[WebResearchFailure] = []
        for query, response, failure in outcomes:
            if failure is not None:
                failures.append(failure)
                logger.warning(
                    "Web research failed for job %s section %s: %s",
                    job_id,
                    query.section,
                    failure.category.value,
                )
                continue
            assert response is not None
            await self._persist(
                job_id=job_id,
                provider=response.provider,
                query=query.query,
                section=query.section,
                retrieved_at=response.retrieved_at or datetime.now(UTC),
                results=response.results,
            )
        return failures

    async def _load_evidence(self, job_id: uuid.UUID) -> list[object]:
        async with self.session_factory() as session:
            return await ResearchEvidenceRepository(session).list_for_job(job_id)

    async def _persist(
        self,
        *,
        job_id: uuid.UUID,
        provider: str,
        query: str,
        section: str,
        retrieved_at: datetime,
        results: list[object],
    ) -> None:
        items: list[dict[str, object]] = []
        for result in results:
            raw_url = str(getattr(result, "url", "") or "")
            url = normalize_url(raw_url)
            if url is None:
                continue
            domain = url.split("://", 1)[1].split("/", 1)[0].removeprefix("www.")
            content = getattr(result, "content", None)
            content_text = str(content)[:_MAX_EVIDENCE_CONTENT] if content is not None else None
            title = (str(getattr(result, "title", "") or domain))[:300]
            metadata = classify_evidence(
                url=url,
                title=title,
                content=content_text,
                score=getattr(result, "score", None),
                retrieved_at=retrieved_at,
                max_age_days=self.settings.research_evidence_max_age_days,
            )
            items.append(
                {
                    "query": query,
                    "section": section,
                    "title": title,
                    "url": url,
                    "domain": domain[:200],
                    "source_type": metadata.category.value,
                    "confidence": metadata.confidence,
                    "verification": metadata.verification.value,
                    "content": content_text,
                    "score": getattr(result, "score", None),
                    "retrieved_at": retrieved_at,
                }
            )
        if not items:
            return
        async with self.session_factory() as session:
            await ResearchEvidenceRepository(session).add_many(
                job_id=job_id,
                provider=provider,
                items=items,
            )
            await session.commit()
        logger.info(
            "Stored %s evidence item(s) for job %s section %s",
            len(items),
            job_id,
            section,
        )

    async def aclose(self) -> None:
        await self.web.aclose()
        await self.llm.aclose()


def _dedupe_queries(queries: list[ResearchQuery]) -> list[ResearchQuery]:
    seen: set[str] = set()
    unique: list[ResearchQuery] = []
    for query in queries:
        key = " ".join(query.query.lower().split())
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(query)
    return unique


__all__ = ["ResearchExecutor"]
