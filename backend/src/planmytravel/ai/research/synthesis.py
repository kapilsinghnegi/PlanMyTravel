from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from datetime import date

from pydantic import ValidationError

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.ai.research.brief import ResearchBrief
from planmytravel.ai.research.findings import format_findings
from planmytravel.ai.research.prompts import load_research_prompt
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError
from planmytravel.schemas.research import ResearchDraft, ResearchSource

logger = logging.getLogger(__name__)


class ResearchSynthesizer:
    """Turns persisted evidence into a fully validated research draft."""

    def __init__(self, llm: LLMProvider, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    async def synthesize(
        self,
        *,
        brief: ResearchBrief,
        evidence: Iterable[object],
        sources: list[ResearchSource],
    ) -> tuple[ResearchDraft, LLMCompletion]:
        findings = format_findings(
            evidence,
            max_chars=self.settings.research_evidence_max_chars,
        )
        if not findings.strip():
            raise AIResponseValidationError("No research evidence was available to synthesize")

        findings_source_ids = set(re.findall(r"\[(s[a-f0-9]+)\]", findings))
        relevant_sources = [
            source
            for source in sources
            if not findings_source_ids or source.id in findings_source_ids
        ][:25]
        if not relevant_sources:
            relevant_sources = sources[:25]

        source_payload = [
            {
                "id": source.id,
                "title": source.title[:80],
                "verification": source.verification.value,
                "confidence": source.confidence,
                "section": source.section,
            }
            for source in relevant_sources
        ]
        system_prompt = (
            load_research_prompt("research_synthesis.md")
            .replace("__CURRENT_DATE__", date.today().isoformat())
            .replace("__BRIEF__", brief.as_prompt_json())
            .replace("__FINDINGS__", findings)
            .replace(
                "__SOURCES__",
                json.dumps(source_payload, ensure_ascii=False, separators=(",", ":")),
            )
        )
        schema_dict = ResearchDraft.model_json_schema()
        schema_json = json.dumps(schema_dict, ensure_ascii=False, separators=(",", ":"))
        # Groq counts system prompt + schema in the upfront TPM reservation.
        # Estimate total prompt tokens realistically:
        total_prompt_chars = len(system_prompt) + len(schema_json)
        estimated_prompt_tokens = max(1, int(total_prompt_chars / 3.2))
        available_completion = max(1024, 7500 - estimated_prompt_tokens)
        max_completion_tokens = min(
            self.settings.research_synthesis_max_completion_tokens,
            available_completion,
        )
        completion = await self.llm.complete_json(
            system_prompt=system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": "Produce the destination research JSON for this traveller now.",
                }
            ],
            schema=schema_dict,
            schema_name="destination_research",
            max_completion_tokens=max_completion_tokens,
            reasoning_effort=self.settings.research_reasoning_effort,
            operation="research_synthesis",
        )
        try:
            draft = ResearchDraft.model_validate(completion.data)
        except ValidationError as exc:
            logger.warning("Research synthesis produced an invalid draft: %s", exc)
            raise AIResponseValidationError(
                "The AI provider returned an invalid research response"
            ) from exc
        return draft, completion


__all__ = ["ResearchSynthesizer"]
