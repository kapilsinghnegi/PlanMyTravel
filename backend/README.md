# PlanMyTravel Backend

FastAPI backend and asynchronous worker service for PlanMyTravel. It owns trip requirements intake, LangGraph assistant orchestration, SSE streaming, durable web research, geographic hierarchy normalization, multi-currency FX and budget aggregation, day-wise itinerary generation and versioning, booking readiness checklists, revocable sharing snapshots, PDF generation, and encrypted BYOK credential management.

## Requirements

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- PostgreSQL (Neon recommended)
- Groq API key (`GROQ_API_KEY`) and Tavily API key (`TAVILY_API_KEY`), or per-user BYOK credentials with `PROVIDER_ENCRYPTION_KEY`

## Setup

```bash
cd backend
cp .env.example .env
uv sync
```

Configure `DATABASE_URL` (pooled runtime connection with SSL for Neon) and `DIRECT_DATABASE_URL` (direct connection used only by Alembic), plus AI/auth settings in `.env`. Never commit `.env`.

## Database Migrations

```bash
uv run alembic upgrade head
uv run alembic current
```

Create a migration after ORM model changes:

```bash
uv run alembic revision --autogenerate -m "describe change"
```

Schema changes are managed strictly through Alembic; the application never runs `create_all()` during startup.

## Running API and Worker

FastAPI and the job worker run as separate processes from the same package:

```bash
# API server
uv run uvicorn planmytravel.main:app --reload --port 8000

# Background worker (ResearchWorker + ItineraryWorker + checkpoint pruning)
uv run python -m planmytravel.worker.main
```

Useful worker flags:
- `uv run python -m planmytravel.worker.main --check` — Validates DB, admin AI/search configuration, and BYOK encryption readiness without polling.
- `uv run python -m planmytravel.worker.main --run-once` — Processes at most one pending research job and one pending itinerary job, runs checkpoint retention pruning, and exits.

For production, the worker also runs as a Vercel Daemon (`planmytravel-worker` project, Root Directory `backend`, daemon declared in `vercel.toml` with root `.`, entrypoint `Dockerfile`, command `python -m planmytravel.worker.main`, one instance in one region). See [../docs/deployment/vercel-worker-daemon.md](../docs/deployment/vercel-worker-daemon.md) for exact project configuration, environment variables, lifecycle, and verification steps.

Health endpoints:
- `GET /health`
- `GET /api/v1/health`

## API Surface (`/api/v1`)

| Prefix | Router | Capabilities |
| --- | --- | --- |
| `/auth` | `auth.py` | Current user profile (`/me`), guest session status/issue/revoke/migrate, guest trip preview & claiming |
| `/settings/providers` | `provider_settings.py` | Per-user encrypted BYOK management for `groq` and `tavily` (`GET`, `PUT`, `POST /validate`, `DELETE`) |
| `/trips` | `trips.py` | Multi-trip listing, trip creation, state loading, lifecycle archiving/completing, deletion, message history, synchronous and SSE streaming chat (`/messages/stream`), editable requirements |
| `/trips/{trip_id}/research` | `research.py` | Enqueue full research (`202`), refresh, per-category retries, hotel/route/attraction selections, latest & historical results |
| `/trips/{trip_id}/itinerary-jobs` & `/trips/{trip_id}/itineraries` | `itineraries.py` | Async itinerary generation jobs, linear version history, compare, checkpoints, AI edit proposals (preview/approve/reject/revise), finalize/reopen, day & activity editing |
| `/trips/{trip_id}/bookings` & `/booking-readiness` | `bookings.py` | Booking checklist CRUD, idempotent sync from trip/research/itinerary, readiness calculation |
| `/trips/{trip_id}/export` & `/trips/{trip_id}/shares` | `sharing.py` | Printable PDF brief (`GET /pdf`), revocable read-only share link CRUD (`POST`, `GET`, `DELETE`, `POST /revoke`) |
| `/shared-trips/{token}` | `sharing.py` | Public unauthenticated read-only trip snapshot lookup |

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/unit
uv run pytest tests/integration
```

For full documentation, see [docs/README.md](../docs/README.md).

_Last reviewed: 2026-12-08_
