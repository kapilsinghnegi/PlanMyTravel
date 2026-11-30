from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pytest
from pydantic import SecretStr

from planmytravel.ai.research.brief import build_brief
from planmytravel.ai.research.engine import assemble_research, build_incomplete_research
from planmytravel.ai.research.findings import format_findings
from planmytravel.ai.research.queries import build_queries
from planmytravel.ai.research.sources import (
    normalize_sources,
    normalize_url,
    source_id_for_url,
    sources_from_evidence,
)
from planmytravel.ai.research.web.types import WebResult
from planmytravel.core.config import Settings
from planmytravel.db.base import utcnow
from planmytravel.schemas.requirements import (
    Budget,
    BudgetBasis,
    TravelDatePrecision,
    TravelDates,
    TripRequirements,
)
from planmytravel.schemas.research import (
    Accommodation,
    AccommodationArea,
    Attraction,
    BudgetBreakdownItem,
    BudgetDraft,
    BudgetFitStatus,
    DestinationInsight,
    LocalExperience,
    PracticalInfo,
    ResearchDraft,
    ResearchSource,
    SourceCategory,
    SourceUsage,
    SynthesisStatus,
    Transportation,
    TransportOption,
)


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "groq_api_key": SecretStr("test-key"),
        "llm_max_retries": 0,
    }
    values.update(overrides)
    return Settings(**values)


def make_source(source_id: str = "s1") -> ResearchSource:
    return ResearchSource(
        id=source_id,
        title="Japan Guide",
        url=f"https://example.com/{source_id}",
        domain="example.com",
        category=SourceCategory.OTHER,
        retrieved_at=utcnow(),
        section="general",
    )


def make_draft(**overrides: Any) -> ResearchDraft:
    payload: dict[str, Any] = {
        "destination": "Japan",
        "overview": "A varied trip through Japan.",
        "highlights": ["Rail travel", "Local food"],
        "insights": [DestinationInsight(title="Seasonality", detail="Spring and autumn are mild.")],
        "attractions": [
            Attraction(
                name="Fushimi Inari",
                category="Culture",
                description="Shrine walk with torii gates.",
                source_ids=["s1", "missing"],
            )
        ],
        "local_experiences": [
            LocalExperience(
                name="Nishiki Market",
                category="Food",
                description="Market stalls and local snacks.",
                source_ids=["s1", "missing"],
            )
        ],
        "transportation": Transportation(
            overview="Rail is the backbone of travel.",
            options=[
                TransportOption(
                    mode="Train",
                    description="Frequent intercity services.",
                    cost_estimate="Estimated JPY 3,000",
                    source_ids=["s1"],
                )
            ],
        ),
        "accommodation": Accommodation(
            overview="Stay near transport hubs.",
            areas=[
                AccommodationArea(
                    name="Kyoto Station",
                    description="Convenient for rail.",
                    source_ids=["s1"],
                )
            ],
        ),
        "practical_info": PracticalInfo(
            visa="Visa rules depend on nationality.",
            source_ids=["s1", "missing"],
        ),
        "budget": BudgetDraft(
            currency="USD",
            total_estimate=2000,
            per_person_estimate=1000,
            breakdown=[BudgetBreakdownItem(category="Transport", amount=500)],
        ),
        "source_usage": [
            SourceUsage(
                source_id="s1",
                category=SourceCategory.GUIDE,
                section="attractions",
            )
        ],
    }
    payload.update(overrides)
    return ResearchDraft(**payload)


def test_assemble_filters_unknown_source_ids_and_applies_usage() -> None:
    sources = [make_source("s1"), make_source("s2")]
    content = assemble_research(
        make_draft(),
        sources,
        TripRequirements(destination="Japan"),
    )

    assert content.destination == "Japan"
    assert content.attractions[0].source_ids == ["s1"]
    assert content.practical_info.source_ids == ["s1"]
    assert content.sources[0].category == SourceCategory.GUIDE
    assert content.sources[0].section == "attractions"
    assert content.sources[1].category == SourceCategory.OTHER


def test_assemble_flags_budget_overrun() -> None:
    requirements = TripRequirements(
        destination="Japan",
        travellers=2,
        budget=Budget(amount=1500, currency="USD", basis=BudgetBasis.TOTAL),
    )
    over_draft = make_draft(
        budget=BudgetDraft(
            currency="USD",
            total_estimate=2000,
            per_person_estimate=1000,
            breakdown=[
                BudgetBreakdownItem(category="Accommodation", amount=1000),
                BudgetBreakdownItem(category="Food & Dining", amount=500),
                BudgetBreakdownItem(category="Transport", amount=500),
            ],
        )
    )
    content = assemble_research(over_draft, [make_source()], requirements)

    assert content.budget.stated_budget is not None
    assert content.budget.within_budget is False
    assert content.budget.budget_fit == BudgetFitStatus.OVER_BUDGET

    # Partial known costs below limit must not claim overrun or within_budget
    partial_content = assemble_research(make_draft(), [make_source()], requirements)
    assert partial_content.budget.within_budget is None


def test_assemble_handles_per_person_budget_and_currency_mismatch() -> None:
    per_person = TripRequirements(
        destination="Japan",
        travellers=2,
        budget=Budget(amount=1200, currency="USD", basis=BudgetBasis.PER_PERSON),
    )
    complete_draft = make_draft(
        budget=BudgetDraft(
            currency="USD",
            total_estimate=2000,
            per_person_estimate=1000,
            breakdown=[
                BudgetBreakdownItem(category="Accommodation", amount=1000),
                BudgetBreakdownItem(category="Food & Dining", amount=500),
                BudgetBreakdownItem(category="Transport", amount=500),
            ],
        )
    )
    content = assemble_research(complete_draft, [make_source()], per_person)
    assert content.budget.within_budget is True

    mismatched = TripRequirements(
        destination="Japan",
        budget=Budget(amount=2000, currency="EUR", basis=BudgetBasis.TOTAL),
    )
    content = assemble_research(make_draft(), [make_source()], mismatched)
    assert content.budget.within_budget is None
    assert any("Currency conversion" in note for note in content.budget.notes)


def test_normalize_sources_rejects_private_and_duplicate_urls() -> None:
    sources = normalize_sources(
        [
            WebResult(title="Good", url="https://example.com/guide?utm_source=x"),
            WebResult(title="Duplicate", url="https://example.com/guide"),
            WebResult(title="Local", url="http://localhost/admin"),
            WebResult(title="Script", url="javascript:alert(1)"),
            WebResult(title="Private", url="http://192.168.1.10/secret"),
        ],
        max_sources=10,
        retrieved_at=utcnow(),
    )

    assert len(sources) == 1
    assert sources[0].url == "https://example.com/guide"
    assert sources[0].domain == "example.com"
    assert sources[0].id == source_id_for_url("https://example.com/guide")


def test_normalize_url_keeps_query_but_removes_fragments() -> None:
    assert normalize_url("https://Example.com/path?a=1#section") == "https://example.com/path?a=1"
    assert normalize_url("ftp://example.com/file") is None


@dataclass
class FakeEvidence:
    title: str
    url: str
    section: str = "overview"
    content: str | None = "Example content"
    retrieved_at: datetime = field(default_factory=utcnow)


def test_sources_from_evidence_preserves_sections_and_times() -> None:
    retrieved = utcnow()
    evidence = [
        FakeEvidence(title="Guide", url="https://example.com/a", section="overview"),
        FakeEvidence(title="Duplicate", url="https://example.com/a#x", section="attractions"),
        FakeEvidence(title="Stay", url="https://example.com/stay", section="accommodation"),
    ]
    for item in evidence:
        item.retrieved_at = retrieved

    sources = sources_from_evidence(
        evidence,
        max_sources=10,
        default_retrieved_at=utcnow(),
    )

    assert [source.url for source in sources] == [
        "https://example.com/a",
        "https://example.com/stay",
    ]
    assert sources[0].section == "overview"
    assert sources[1].section == "accommodation"
    assert sources[0].retrieved_at == retrieved


def test_build_queries_omits_visa_without_nationality() -> None:
    settings = make_settings(
        tavily_max_results=4,
        tavily_search_depth="advanced",
        research_max_results_per_query=4,
    )
    brief = build_brief(TripRequirements(destination="Japan"))
    queries = build_queries(brief, settings)

    assert all("visa" not in query.query.lower() for query in queries)
    assert {query.section for query in queries} >= {
        "overview",
        "attractions",
        "local_experiences",
        "transportation",
        "accommodation",
        "practical",
        "costs",
    }
    assert all(query.max_results == 4 and query.search_depth == "advanced" for query in queries)


def test_build_queries_adds_visa_only_when_nationality_is_known() -> None:
    settings = make_settings()
    brief = build_brief(TripRequirements(destination="Japan"))
    brief = brief.model_copy(update={"traveller_nationality": "India"})

    queries = build_queries(brief, settings)

    visa_queries = [query for query in queries if "visa" in query.query.lower()]
    assert len(visa_queries) == 1
    assert "India" in visa_queries[0].query
    assert visa_queries[0].section == "practical"


def test_build_queries_personalises_and_deduplicates() -> None:
    requirements = TripRequirements(
        destination="Japan",
        departure_location="Delhi",
        travellers=2,
        interests=["food", "history"],
        travel_style="budget",
        accommodation_preference="hostels",
        travel_dates=TravelDates(
            precision=TravelDatePrecision.MONTH,
            month=3,
            year=2027,
        ),
    )
    queries = build_queries(build_brief(requirements), make_settings())
    texts = [query.query for query in queries]

    assert any("Delhi" in text for text in texts)
    assert any("hostels" in text for text in texts)
    assert any("food" in text for text in texts)
    assert any("weather" in text for text in texts)
    assert len(texts) == len(set(texts))


def test_format_findings_includes_source_ids_and_is_bounded() -> None:
    evidence = [
        FakeEvidence(
            title="Official guide",
            url="https://example.com/japan",
            section="overview",
            content="A" * 5_000,
        )
    ]
    text = format_findings(evidence, max_chars=1_200)

    assert "[s" in text
    assert "https://example.com/japan" in text
    assert "## overview" in text
    assert len(text) <= 1_200


def test_format_findings_covers_all_nine_sections_and_deprioritizes_social() -> None:
    sections = [
        "overview",
        "attractions",
        "local_experiences",
        "restaurants",
        "day_trips",
        "accommodation",
        "transportation",
        "costs",
        "practical",
    ]
    evidence = [
        FakeEvidence(
            title=f"Guide {sec}",
            url=f"https://example.com/{sec}",
            section=sec,
            content=f"Important travel facts for {sec} " * 8,
        )
        for sec in sections
    ] + [
        FakeEvidence(
            title="Instagram Reel",
            url="https://www.instagram.com/reel/abc123",
            section="restaurants",
            content="Social reel snippet",
        )
    ]

    text = format_findings(evidence, max_chars=3_200)

    for sec in sections:
        assert f"## {sec}" in text
    rest_block = text.split("## restaurants")[1].split("## ")[0]
    assert "Guide restaurants" in rest_block
    if "Instagram Reel" in rest_block:
        assert rest_block.index("Guide restaurants") < rest_block.index("Instagram Reel")


@pytest.mark.parametrize("marker", ["https://example.com/x", "http://10.0.0.1/x", "mailto:a@b.com"])
def test_normalize_url_rejects_unsafe_schemes(marker: str) -> None:
    if marker.startswith("https://"):
        assert normalize_url(marker) == marker
    else:
        assert normalize_url(marker) is None


def test_assemble_filters_local_experience_source_ids() -> None:
    content = assemble_research(
        make_draft(),
        [make_source("s1")],
        TripRequirements(destination="Japan"),
    )

    assert content.local_experiences[0].name == "Nishiki Market"
    assert content.local_experiences[0].source_ids == ["s1"]


def test_assemble_flags_inconsistent_budget_breakdown() -> None:
    draft = make_draft(
        budget=BudgetDraft(
            currency="USD",
            total_estimate=2000,
            per_person_estimate=600,
            breakdown=[BudgetBreakdownItem(category="Transport", amount=200)],
        )
    )
    content = assemble_research(
        draft,
        [make_source()],
        TripRequirements(destination="Japan", travellers=2),
    )

    assert any("differs from the sum" in note for note in content.budget.notes)
    assert any("per-person and total" in note for note in content.budget.notes)


def test_assemble_marks_prices_unsupported_by_cost_evidence() -> None:
    content = assemble_research(
        make_draft(),
        [make_source()],
        TripRequirements(destination="Japan"),
        cost_evidence=False,
    )

    assert any(
        "could not be matched to retrieved cost sources" in note for note in content.budget.notes
    )


def test_build_incomplete_research_is_factual_and_source_backed() -> None:
    sources = [make_source("s1")]
    content = build_incomplete_research(
        sources,
        TripRequirements(destination="Japan", travellers=2),
        reason="The personalized summary is temporarily unavailable.",
    )

    assert content.synthesis_status == SynthesisStatus.INCOMPLETE
    assert content.sources == sources
    assert content.attractions == []
    assert content.insights == []
    assert content.budget.total_estimate is None
    assert "Japan" in content.overview
    assert content.research_notes[0].startswith("The personalized summary")
    # No unsupported place or price claims were invented.
    assert "Fushimi" not in content.model_dump_json()
