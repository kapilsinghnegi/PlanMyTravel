# PlanMyTravel Backend

FastAPI service for the PlanMyTravel trip assistant. It owns trip requirements collection, conversation persistence and the Groq-powered assistant. Destination research, itineraries and booking are intentionally out of scope.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- PostgreSQL (Neon)
- Groq API key

## Setup

```bash
cd backend
cp .env.example .env
uv sync
```

Fill in `DATABASE_URL`, `DIRECT_DATABASE_URL` and `GROQ_API_KEY` in `.env`.

- `DATABASE_URL` is the pooled runtime connection and must use `sslmode=require` for Neon.
- `DIRECT_DATABASE_URL` is used only by Alembic.
- Never commit `.env`.

## Database

Apply migrations:

```bash
uv run alembic upgrade head
```

Create a migration after changing ORM models:

```bash
uv run alembic revision --autogenerate -m "describe change"
```

Schema changes are applied through Alembic only. The application never creates tables at startup.

## Run

```bash
uv run uvicorn planmytravel.main:app --reload --port 8000
```

Health check: `GET http://localhost:8000/health`

## API

Base path: `/api/v1`

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/trips` | Create a trip and conversation |
| `GET` | `/trips/{trip_id}` | Load trip state and messages |
| `GET` | `/trips/{trip_id}/messages` | List conversation messages |
| `POST` | `/trips/{trip_id}/messages` | Send a user message |
| `PATCH` | `/trips/{trip_id}/requirements` | Edit trip details |

Requests for an existing trip require the `X-Guest-Session-Id` header returned by `POST /trips`. The service enforces guest-session ownership and expiry.

Trip statuses: `collecting` → `awaiting_confirmation` → `collecting_optional` → `ready_for_research`.

Essential requirements are destination, duration, travel dates, departure location, travellers and budget. Optional preferences (interests, travel style, accommodation preference and special requirements) are collected after the essential summary is confirmed and never block progression to `ready_for_research`.

`POST /trips/{trip_id}/messages` accepts an optional `client_message_id`. Repeating the same id returns the existing conversation state without processing the message twice.

## Assistant behaviour

- Groq model: `openai/gpt-oss-120b`
- The model extracts structured requirements and writes conversational replies.
- State transitions, confirmation detection and validation are deterministic and are not delegated to the model.
- Model output is validated with Pydantic before it is stored.
- If the provider fails, the API falls back to a deterministic next question and does not lose the conversation.

Required fields: destination, duration, travel dates, departure location, travellers and budget. Budget amount, currency and basis are preserved; an unknown basis stays unknown. Travel-date precision is preserved without inventing missing dates.

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```
