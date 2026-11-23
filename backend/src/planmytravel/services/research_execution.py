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
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.engine import assemble_research, build_incomplete_research
from planmytravel.ai.research.evidence import classify_evidence
from planmytravel.ai.research.queries import ResearchQuery, build_queries
from planmytravel.ai.research.sources import normalize_url, sources_from_evidence
from planmytravel.ai.research.synthesis import ResearchSynthesizer
from planmytravel.ai.research.visual import enrich_research_images
from planmytravel.ai.research.web.provider import WebResearchProvider
from planmytravel.ai.research.web.types import WebResearchFailure, WebSearchResponse
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIProviderNotConfiguredError, ResearchUnavailableError
from planmytravel.repositories.research import ResearchEvidenceRepository
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import ResearchContent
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


class ResearchExecutor:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        web: WebResearchProvider,
        llm: LLMProvider,
        usage: UsageRecorder | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.web = web
        self.llm = llm
        self.usage = usage
        self.synthesizer = ResearchSynthesizer(llm, settings)

    async def run(self, job_id: uuid.UUID, requirements: TripRequirements) -> ResearchContent:
        brief = build_brief(requirements)
        queries = _dedupe_queries(build_queries(brief, self.settings, requirements=requirements))

        existing = await self._load_evidence(job_id)
        completed = {str(getattr(item, "query", "") or "") for item in existing}
        pending = [query for query in queries if query.query not in completed]

        failures = await self._collect(job_id, pending)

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
            if exc.category in _PERMANENT_LLM_CATEGORIES:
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

        evidence_dicts = [
            {
                "url": str(getattr(item, "url", "") or ""),
                "title": str(getattr(item, "title", "") or ""),
            }
            for item in evidence
        ]
        assembled = assemble_research(
            draft,
            sources,
            requirements,
            cost_evidence=cost_evidence,
            evidence=evidence_dicts,
        )
        return await enrich_research_images(assembled)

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
