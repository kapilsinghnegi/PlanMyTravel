from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.agents.itinerary_editor import ItineraryEditorAgent
from planmytravel.ai.llm.types import LLMCompletion
from planmytravel.api.deps import get_itinerary_editor_agent, get_trip_agent
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from tests.conftest import FakeAgent, guest_headers_from_response


class _APIScriptedProvider:
    name = "mock"
    model = "mock-gpt"

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)

    async def complete_json(self, **kwargs: Any) -> LLMCompletion:
        return LLMCompletion(
            data=self.responses.pop(0),
            provider=self.name,
            model=self.model,
        )

    def stream_text(self, **kwargs: Any):  # pragma: no cover
        raise NotImplementedError

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture
async def edit_api_context(
    db_session: AsyncSession, settings: Settings
) -> AsyncIterator[tuple[AsyncClient, _APIScriptedProvider]]:
    provider = _APIScriptedProvider([])
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_trip_agent] = lambda: FakeAgent(turns=[])
    app.dependency_overrides[get_itinerary_editor_agent] = lambda: ItineraryEditorAgent(provider)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client, provider
    app.dependency_overrides.clear()


async def test_full_unified_editing_proposal_versioning_and_lifecycle_api(
    edit_api_context: tuple[AsyncClient, _APIScriptedProvider],
) -> None:
    client, provider = edit_api_context

    # 1. Create trip & initial itinerary v1
    trip_resp = await client.post("/api/v1/trips", json={})
    assert trip_resp.status_code == 201
    trip_id = trip_resp.json()["trip"]["id"]
    headers = guest_headers_from_response(trip_resp)
    client.cookies.clear()

    create_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries",
        headers=headers,
        json={
            "title": "Kyoto Escape",
            "currency": "USD",
            "days": [
                {
                    "day_number": 1,
                    "title": "Gion District",
                    "activities": [
                        {
                            "title": "Kiyomizu-dera",
                            "activity_type": "attraction",
                            "start_time": "09:00",
                            "end_time": "11:00",
                            "cost_amount": 5,
                            "currency": "USD",
                        }
                    ],
                },
                {
                    "day_number": 2,
                    "title": "Arashiyama",
                    "activities": [],
                },
            ],
        },
    )
    assert create_resp.status_code == 201
    v1 = create_resp.json()
    v1_id = v1["id"]
    act_id = v1["days"][0]["activities"][0]["id"]

    # 2. Unauthorized access is blocked
    other_guest_res = await client.post("/api/v1/auth/guest-session")
    other_headers = guest_headers_from_response(other_guest_res)
    client.cookies.clear()
    bad_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/proposals",
        headers=other_headers,
        json={"prompt": "Add lunch"},
    )
    assert bad_resp.status_code == 404

    # 3. Direct manual day update + add custom activity + invalid schedule 400
    day_patch = await client.patch(
        f"/api/v1/trips/{trip_id}/itineraries/{v1_id}/days/1",
        headers=headers,
        json={"title": "Historic Higashiyama", "notes": "Wear walking shoes"},
    )
    assert day_patch.status_code == 200
    assert day_patch.json()["title"] == "Historic Higashiyama"

    bad_schedule = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v1_id}/days/1/activities",
        headers=headers,
        json={"title": "Broken", "start_time": "18:00", "end_time": "16:00"},
    )
    assert bad_schedule.status_code == 400

    # Move activity to Day 2
    move_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v1_id}/activities/{act_id}/move",
        headers=headers,
        json={"target_day_number": 2},
    )
    assert move_resp.status_code == 200
    assert len(move_resp.json()["days"][1]["activities"]) == 1

    # 4. Create AI proposal -> Approve -> Creates v2
    provider.responses = [
        {
            "explanation": "Add Nishiki Market Street Food on Day 1.",
            "operations": [
                {
                    "operation_type": "ADD_ACTIVITY",
                    "day_number": 1,
                    "title": "Nishiki Market Street Food",
                    "activity_type": "meal",
                    "start_time": "12:30",
                    "end_time": "14:00",
                    "cost_amount": 25.0,
                    "currency": "USD",
                }
            ],
        }
    ]
    prop_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/proposals",
        headers=headers,
        json={"prompt": "Add Nishiki Market lunch on Day 1"},
    )
    assert prop_resp.status_code == 201
    proposal_id = prop_resp.json()["id"]
    assert prop_resp.json()["status"] == "pending"

    approve_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/proposals/{proposal_id}/approve",
        headers=headers,
        json={"expected_version_number": 1},
    )
    assert approve_resp.status_code == 200
    v2 = approve_resp.json()["itinerary"]
    v2_id = v2["id"]
    assert v2["version_number"] == 2
    assert approve_resp.json()["proposal"]["status"] == "approved"

    # Duplicate approval is idempotent -> 200 without creating a duplicate version
    dup_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/proposals/{proposal_id}/approve",
        headers=headers,
        json={},
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["checkpoint_created"] is False
    assert dup_resp.json()["itinerary"]["version_number"] == 2

    # 5. Compare v1 & v2, Restore v1 as v3 (parent=2, preserving v1 and v2!)
    cmp_resp = await client.get(
        f"/api/v1/trips/{trip_id}/itineraries/compare?base_id={v1_id}&target_id={v2_id}",
        headers=headers,
    )
    assert cmp_resp.status_code == 200
    assert cmp_resp.json()["diff"]["items"][0]["change_type"] == "added"

    restore_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v1_id}/restore",
        headers=headers,
        json={},
    )
    assert restore_resp.status_code == 201
    v3 = restore_resp.json()
    v3_id = v3["id"]
    assert v3["version_number"] == 3
    assert v3["source_version_id"] == v1_id
    assert v3["parent_version_number"] == 2

    # 6. Finalize -> blocks direct CRUD (409), allows working-copy save-checkpoint -> Reopen
    fin_resp = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v3_id}/finalize",
        headers=headers,
        json={},
    )
    assert fin_resp.status_code == 200
    assert fin_resp.json()["status"] == "finalized"
    assert fin_resp.json()["is_currently_finalized"] is True

    blocked_edit = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v3_id}/days/1/activities",
        headers=headers,
        json={"title": "Blocked"},
    )
    assert blocked_edit.status_code == 409

    # No-op save-checkpoint creates no version
    noop_save = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v3_id}/save-checkpoint",
        headers=headers,
        json={"operations": [], "expected_version_number": 3},
    )
    assert noop_save.status_code == 200
    assert noop_save.json()["checkpoint_created"] is False

    # Working-copy save-checkpoint over finalized v3 creates Draft HEAD v4 while preserving v3
    wc_save = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v3_id}/save-checkpoint",
        headers=headers,
        json={
            "operations": [
                {
                    "operation_type": "ADD_ACTIVITY",
                    "day_number": 1,
                    "title": "Fushimi Inari Morning",
                    "start_time": "08:00",
                    "end_time": "09:30",
                }
            ],
            "expected_version_number": 3,
            "idempotency_key": "wc-v4",
        },
    )
    assert wc_save.status_code == 200
    assert wc_save.json()["checkpoint_created"] is True
    v4 = wc_save.json()["itinerary"]
    assert v4["version_number"] == 4
    assert v4["status"] == "draft"
    assert v4["is_currently_finalized"] is False

    # Stale HEAD save returns structured 409 conflict details
    stale_save = await client.post(
        f"/api/v1/trips/{trip_id}/itineraries/{v4['id']}/save-checkpoint",
        headers=headers,
        json={"operations": [], "expected_version_number": 3},
    )
    assert stale_save.status_code == 409
    assert stale_save.json()["details"]["current_head_version"] == 4

    # Publication status shows v4 Draft ahead of official finalized v3; export works cleanly
    pub_resp = await client.get(
        f"/api/v1/trips/{trip_id}/itineraries/publication-status",
        headers=headers,
    )
    assert pub_resp.status_code == 200
    assert pub_resp.json()["head_version_number"] == 4
    assert pub_resp.json()["official_version_number"] == 3
    assert pub_resp.json()["has_unpublished_draft_changes"] is True

    exp_resp = await client.get(
        f"/api/v1/trips/{trip_id}/itineraries/{v4['id']}/export",
        headers=headers,
    )
    assert exp_resp.status_code == 200
    assert exp_resp.json()["version_number"] == 4
    assert exp_resp.json()["is_head"] is True
