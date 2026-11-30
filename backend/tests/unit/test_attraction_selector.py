import pytest

from planmytravel.planning.interfaces import AttractionCandidate, PlanningConstraints
from planmytravel.planning.selector import (
    HybridAttractionSelector,
    _parse_cost_estimate,
    _parse_duration_minutes,
)


def test_parse_duration_minutes() -> None:
    assert _parse_duration_minutes("2 hours") == 120
    assert _parse_duration_minutes("1.5 hours") == 90
    assert _parse_duration_minutes("45 minutes") == 45
    assert _parse_duration_minutes("half day") == 240
    assert _parse_duration_minutes(None, default=75) == 75


def test_parse_cost_estimate() -> None:
    assert _parse_cost_estimate("USD 25 per ticket") == 25.0
    assert _parse_cost_estimate("$25 per ticket", context_currency="USD") == 25.0
    assert _parse_cost_estimate("$25 per ticket") is None
    assert _parse_cost_estimate("€15") == 15.0
    assert _parse_cost_estimate("Free entry") == 0.0
    assert _parse_cost_estimate("No admission fee") == 0.0
    assert _parse_cost_estimate(None) is None


def test_extract_candidates_from_research() -> None:
    selector = HybridAttractionSelector()
    research_data = {
        "attractions": [
            {
                "name": "Senso-ji Temple",
                "category": "Temple",
                "description": "Historic Buddhist temple in Asakusa.",
                "location": "Asakusa, Tokyo",
                "estimated_duration": "2 hours",
                "price_note": "Free entry",
                "source_ids": ["s1", "s2"],
            }
        ],
        "local_experiences": [
            {
                "name": "Tsukiji Outer Market Food Tour",
                "category": "Food",
                "description": "Savor fresh sushi and seafood snacks.",
                "price_note": "$30",
                "source_ids": ["s3"],
            }
        ],
    }

    candidates = selector.extract_candidates_from_research(research_data)
    assert len(candidates) == 2

    sensoji = candidates[0]
    assert sensoji.name == "Senso-ji Temple"
    assert sensoji.category == "Temple"
    assert sensoji.estimated_duration_minutes == 120
    assert sensoji.cost_estimate == 0.0
    assert sensoji.selection_state == "recommended"
    assert sensoji.image_url is None  # Never substitutes hardcoded stock defaults
    assert sensoji.image_search_url is not None
    assert sensoji.image_search_url.startswith("https://www.google.com/search?tbm=isch&q=")

    market = candidates[1]
    assert market.name == "Tsukiji Outer Market Food Tour"
    assert market.category == "Food"
    assert market.cost_estimate == 30.0


@pytest.mark.asyncio
async def test_select_attractions_honors_must_visit_and_excludes_excluded() -> None:
    selector = HybridAttractionSelector()
    c1 = AttractionCandidate(
        id="c1",
        name="Art Museum",
        category="Museum",
        description="Classical art gallery",
        selection_state="must_visit",
    )
    c2 = AttractionCandidate(
        id="c2",
        name="Tourist Trap Tower",
        category="Landmark",
        description="Crowded viewpoint",
        selection_state="excluded",
    )
    c3 = AttractionCandidate(
        id="c3",
        name="Ancient Castle",
        category="History",
        description="Medieval castle and gardens",
        selection_state="recommended",
    )

    constraints = PlanningConstraints(
        days_count=3,
        destination="Kyoto",
        interests=["History", "Culture"],
    )

    selected = await selector.select_attractions([c1, c2, c3], constraints)

    # c2 must be excluded
    assert all(c.id != "c2" for c in selected)
    # c1 must_visit must be first
    assert selected[0].id == "c1"
    assert selected[1].id == "c3"
    assert any("interest in history" in r.lower() for r in selected[1].match_reasons)
