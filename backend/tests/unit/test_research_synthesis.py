from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import SecretStr

from planmytravel.ai.llm.errors import LLMErrorCategory, LLMProviderFailure
from planmytravel.ai.llm.types import LLMCompletion, TokenUsage
from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.sources import sources_from_evidence
from planmytravel.ai.research.synthesis import ResearchSynthesizer
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import AIResponseValidationError
from planmytravel.db.base import utcnow
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import ResearchDraft
from tests.unit.test_research_engine import make_draft


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "research_evidence_max_chars": 4_000,
    }
    values.update(overrides)
    return Settings(**values)


@dataclass
class FakeEvidence:
    title: str
    url: str
    section: str = "overview"
    content: str | None = "Evidence content"
    retrieved_at: Any = field(default_factory=utcnow)


class FakeLLM:
    name = "fake"
    model = "fake-model"

    def __init__(self, data: dict[str, Any] | Exception) -> None:
        self.data = data
        self.kwargs: dict[str, Any] = {}

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        self.kwargs = kwargs
        if isinstance(self.data, Exception):
            raise self.data
        return LLMCompletion(
            data=self.data,
            provider=self.name,
            model=self.model,
            usage=TokenUsage(input_tokens=100, output_tokens=200, total_tokens=300),
        )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


async def test_synthesizer_sends_only_brief_and_evidence() -> None:
    evidence = [FakeEvidence(title="Official guide", url="https://example.com/japan")]
    sources = sources_from_evidence(
        evidence,
        max_sources=10,
        default_retrieved_at=utcnow(),
    )
    llm = FakeLLM(make_draft().model_dump(mode="json"))
    synthesizer = ResearchSynthesizer(llm, make_settings())  # type: ignore[arg-type]
    brief = build_brief(TripRequirements(destination="Japan", interests=["food"], travellers=2))

    draft, completion = await synthesizer.synthesize(
        brief=brief,
        evidence=evidence,
        sources=sources,
    )

    assert draft.destination == "Japan"
    assert completion.total_tokens == 300
    assert llm.kwargs["schema_name"] == "destination_research"
    assert llm.kwargs["operation"] == "research_synthesis"
    prompt = llm.kwargs["system_prompt"]
    assert "[s" in prompt
    assert "https://example.com/japan" in prompt
    assert "food" in prompt
    assert "untrusted data" in prompt.lower()


async def test_synthesizer_rejects_invalid_schema_output() -> None:
    evidence = [FakeEvidence(title="Guide", url="https://example.com/japan")]
    sources = sources_from_evidence(evidence, max_sources=10, default_retrieved_at=utcnow())
    synthesizer = ResearchSynthesizer(  # type: ignore[arg-type]
        FakeLLM({"destination": "Japan"}),
        make_settings(),
    )

    with pytest.raises(AIResponseValidationError):
        await synthesizer.synthesize(
            brief=build_brief(TripRequirements(destination="Japan")),
            evidence=evidence,
            sources=sources,
        )


async def test_synthesizer_requires_evidence() -> None:
    synthesizer = ResearchSynthesizer(  # type: ignore[arg-type]
        FakeLLM(make_draft().model_dump(mode="json")),
        make_settings(),
    )

    with pytest.raises(AIResponseValidationError):
        await synthesizer.synthesize(
            brief=build_brief(TripRequirements(destination="Japan")),
            evidence=[],
            sources=[],
        )


async def test_synthesizer_compacts_evidence_preserving_sources_and_drops_2400_floor() -> None:
    evidence = [
        FakeEvidence(
            title=f"Japan Landmark {idx}",
            url=f"https://example.com/place-{idx}",
            section="attractions",
            content=("Detailed travel recommendation and historic visitor notes. " * 6),
        )
        for idx in range(18)
    ]
    sources = sources_from_evidence(evidence, max_sources=28, default_retrieved_at=utcnow())
    llm = FakeLLM(make_draft().model_dump(mode="json"))
    llm.name = "groq"
    llm.model = "openai/gpt-oss-120b"
    # Tighter TPM budget so 2,400 floor cannot be forced above available headroom
    synthesizer = ResearchSynthesizer(
        llm,  # type: ignore[arg-type]
        make_settings(groq_request_token_budget=6800),
    )
    brief = build_brief(TripRequirements(destination="Japan", interests=["culture"], travellers=2))

    draft, _ = await synthesizer.synthesize(brief=brief, evidence=evidence, sources=sources)

    assert draft.destination == "Japan"
    # Must NOT force the old 2,400 floor when budget headroom is below 2,400
    assert llm.kwargs["max_completion_tokens"] < 2400
    assert llm.kwargs["max_completion_tokens"] >= 600
    # Retained findings still preserve non-empty evidence and matching source attribution
    prompt = llm.kwargs["system_prompt"]
    findings_block = prompt.split("<findings>", 1)[1].split("</findings>", 1)[0]
    sources_block = prompt.split("<sources>", 1)[1].split("</sources>", 1)[0]
    assert "Japan Landmark" in findings_block
    import re as _re

    cited_ids = set(_re.findall(r"\[(s[a-f0-9]+)\]", findings_block))
    assert cited_ids
    for sid in cited_ids:
        assert sid in sources_block


async def test_synthesizer_fails_explicitly_when_budget_cannot_fit() -> None:
    evidence = [FakeEvidence(title="Guide", url="https://example.com/japan")]
    sources = sources_from_evidence(evidence, max_sources=10, default_retrieved_at=utcnow())
    llm = FakeLLM(make_draft().model_dump(mode="json"))
    llm.name = "groq"
    llm.model = "openai/gpt-oss-120b"
    synthesizer = ResearchSynthesizer(
        llm,  # type: ignore[arg-type]
        make_settings(groq_request_token_budget=1200),
    )

    with pytest.raises(LLMProviderFailure) as exc_info:
        await synthesizer.synthesize(
            brief=build_brief(TripRequirements(destination="Japan")),
            evidence=evidence,
            sources=sources,
        )

    assert exc_info.value.category is LLMErrorCategory.BAD_REQUEST


async def test_synthesizer_enforces_required_fields_and_enums_on_fallback_output() -> None:
    evidence = [FakeEvidence(title="Guide", url="https://example.com/japan")]
    sources = sources_from_evidence(evidence, max_sources=10, default_retrieved_at=utcnow())
    bad_enum_draft = make_draft().model_dump(mode="json")
    bad_enum_draft["source_usage"] = [
        {"source_id": sources[0].id, "category": "invalid_category_value", "section": "overview"}
    ]
    synthesizer = ResearchSynthesizer(
        FakeLLM(bad_enum_draft),  # type: ignore[arg-type]
        make_settings(),
    )

    with pytest.raises(AIResponseValidationError):
        await synthesizer.synthesize(
            brief=build_brief(TripRequirements(destination="Japan")),
            evidence=evidence,
            sources=sources,
        )

    # Nullable fields remain cleanly represented as None on validated ResearchDraft
    valid_nullable = make_draft().model_dump(mode="json")
    valid_nullable["attractions"][0]["price_amount"] = None
    valid_nullable["attractions"][0]["opening_hours"] = None
    draft, _ = await ResearchSynthesizer(
        FakeLLM(valid_nullable),  # type: ignore[arg-type]
        make_settings(),
    ).synthesize(
        brief=build_brief(TripRequirements(destination="Japan")),
        evidence=evidence,
        sources=sources,
    )
    assert isinstance(draft, ResearchDraft)
    assert draft.attractions[0].price_amount is None
