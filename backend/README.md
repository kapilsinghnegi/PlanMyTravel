# PlanMyTravel Backend

FastAPI service for the PlanMyTravel trip assistant. It owns trip requirements collection, conversation persistence, the Groq-powered assistant and durable destination research. It also contains an independent research worker process. Itineraries and booking are intentionally out of scope.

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

The API and the research worker are separate processes built from the same codebase. Run both in development:

```bash
# API
uv run uvicorn planmytravel.main:app --reload --port 8000

# Research worker (separate terminal)
uv run python -m planmytravel.worker.main
```

Health check: `GET http://localhost:8000/health`

The worker is not started by FastAPI. It polls PostgreSQL for pending jobs, so the API stays responsive and research continues when the user navigates away or refreshes. Multiple worker processes can run concurrently; jobs are claimed with `SELECT ... FOR UPDATE SKIP LOCKED`, protected by leases and recovered after crashes.

## API

Base path: `/api/v1`

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/trips` | Create a trip and conversation |
| `GET` | `/trips/{trip_id}` | Load trip state and messages |
| `GET` | `/trips/{trip_id}/messages` | List conversation messages |
| `POST` | `/trips/{trip_id}/messages` | Send a user message |
| `PATCH` | `/trips/{trip_id}/requirements` | Edit trip details |
| `POST` | `/trips/{trip_id}/research` | Start research (202) or return the active job |
| `GET` | `/trips/{trip_id}/research` | Latest research job and result |
| `GET` | `/trips/{trip_id}/research/{research_id}` | Specific research job and result |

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

## Destination research

Research starts only when the trip is `ready_for_research` and all essential details are present. `POST /trips/{trip_id}/research` creates one durable `research_jobs` row per trip and returns `202` with the job id and status. Repeating the request returns the existing active job.

Research uses two independent providers:

1. **Tavily Search** retrieves web evidence for focused section queries (overview, attractions, transport, accommodation, practical information and costs, plus visa guidance only when nationality is known). Evidence is deduplicated, URL-normalised and persisted in `research_evidence` *before* synthesis. Repeated identical searches are served from a bounded TTL cache.
2. **Groq** (`openai/gpt-oss-120b`) synthesizes a strict JSON-schema research result from the confirmed brief and the persisted evidence only. If Groq is unavailable or its quota is exhausted, an independent OpenAI-compatible fallback provider (`FALLBACK_LLM_*`) continues the same job.

The LLM layer is provider-agnostic. A router classifies failures as RPM/RPD/TPM/TPD limits, auth, server, timeout or network errors; daily quotas and temporary throttles are treated differently. A provider that exhausts its quota is cooled down and the fallback is tried. Prompts contain only confirmed requirements and retrieved evidence, never conversation history. Every response is validated with Pydantic before persistence, and the model can only cite source ids that were actually retrieved.

Research output is stored in `research_results` with the structured JSONB payload, sources, schema version and timestamps. Historical results are preserved. The job and result are written in one transaction, so a crash cannot leave a completed job without its result. Provider usage is recorded in `ai_usage_logs` (provider, model, operation, token counts, estimated cost and error category) for operators only; it is never exposed through the API.

Job lifecycle: `pending` → `processing` → `completed` or `failed`, with `retry_scheduled` and `rate_limited` for deferred work. Failures retry with bounded exponential backoff and jitter up to `RESEARCH_MAX_ATTEMPTS`. Rate limits refund the attempt and honor `Retry-After`/reset headers up to the configured wait caps, so exhausted quotas do not burn the attempt budget. Expired leases are recovered by other workers; expired jobs with no attempts left are failed by the reaper. The worker renews its lease while research runs, supports configurable concurrency (`RESEARCH_MAX_CONCURRENT_JOBS`) and releases jobs back to the queue on graceful shutdown. Run `uv run python -m planmytravel.worker.main --check` to validate provider configuration without polling.

Optional preferences never block research. If the traveller's budget is exceeded, the result says so explicitly instead of silently overrunning it.

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```
