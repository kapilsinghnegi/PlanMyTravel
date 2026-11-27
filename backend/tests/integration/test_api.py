from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.api.deps import get_trip_agent
from planmytravel.core.config import Settings, get_settings
from planmytravel.db.session import get_session
from planmytravel.main import create_app
from tests.conftest import FakeAgent, guest_headers_from_response, make_turn


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, settings: Settings) -> AsyncIterator[AsyncClient]:
    agent = FakeAgent(
        turns=[
            make_turn(
                reply="Lovely — Japan it is. When would you like to travel?",
                question_field="travel_dates",
                destination="Japan",
                duration_days=5,
            )
        ]
    )
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_trip_agent] = lambda: agent

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


async def test_health_endpoint(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_create_trip_returns_collecting_state(client: AsyncClient) -> None:
    response = await client.post("/api/v1/trips", json={})

    assert response.status_code == 201
    payload = response.json()
    assert payload["trip"]["status"] == "collecting"
    assert payload["trip"]["missing_required_fields"] == [
        "destination",
        "duration_days",
        "travel_dates",
        "departure_location",
        "travellers",
        "budget",
    ]
    assert payload["conversation_id"]
    assert payload["messages"] == []


async def test_message_endpoints_require_a_guest_session(client: AsyncClient) -> None:
    created = await client.post("/api/v1/trips", json={})
    trip_id = created.json()["trip"]["id"]
    client.cookies.clear()

    response = await client.post(
        f"/api/v1/trips/{trip_id}/messages",
        json={"content": "Hello"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "guest_session_required"


async def test_sending_a_message_returns_the_conversation(client: AsyncClient) -> None:
    created = await client.post("/api/v1/trips", json={})
    payload = created.json()
    trip_id = payload["trip"]["id"]
    guest_headers = guest_headers_from_response(created)

    response = await client.post(
        f"/api/v1/trips/{trip_id}/messages",
        headers=guest_headers,
        json={"content": "Plan a 5 day trip to Japan", "client_message_id": str(uuid.uuid4())},
    )

    assert response.status_code == 200
    state = response.json()
    assert state["trip"]["requirements"]["destination"] == "Japan"
    assert state["trip"]["requirements"]["duration_days"] == 5
    assert [message["role"] for message in state["messages"]] == ["user", "assistant"]
    assert state["next_question"]["field"] == "travel_dates"


async def test_trips_are_scoped_to_the_guest_session(client: AsyncClient) -> None:
    created = await client.post("/api/v1/trips", json={})
    trip_id = created.json()["trip"]["id"]
    client.cookies.clear()

    other_session = await client.post("/api/v1/auth/guest-session")
    other_headers = guest_headers_from_response(other_session)
    client.cookies.clear()

    response = await client.get(
        f"/api/v1/trips/{trip_id}",
        headers=other_headers,
    )

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


async def test_patch_requirements_normalizes_panel_input(client: AsyncClient) -> None:
    created = await client.post("/api/v1/trips", json={})
    payload = created.json()
    trip_id = payload["trip"]["id"]
    guest_headers = guest_headers_from_response(created)

    response = await client.patch(
        f"/api/v1/trips/{trip_id}/requirements",
        headers=guest_headers,
        json={
            "duration_days": "7 days",
            "budget": "2 lakh INR total",
            "travel_dates": "December 2026",
        },
    )

    assert response.status_code == 200
    requirements = response.json()["trip"]["requirements"]
    assert requirements["duration_days"] == 7
    assert requirements["travel_dates"]["precision"] == "month_year"
    assert requirements["budget"]["amount"] == 200_000
    assert requirements["budget"]["basis"] == "total"


async def test_invalid_payloads_are_rejected(client: AsyncClient) -> None:
    created = await client.post("/api/v1/trips", json={})
    payload = created.json()
    trip_id = payload["trip"]["id"]
    guest_headers = guest_headers_from_response(created)

    response = await client.post(
        f"/api/v1/trips/{trip_id}/messages",
        headers=guest_headers,
        json={"content": ""},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
