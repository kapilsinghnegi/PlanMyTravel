# Backend Architecture

The backend lives in `backend/src/planmytravel/` and follows a strict layered structure built with Python 3.12+, FastAPI, SQLAlchemy 2.0 (async `asyncpg`), Pydantic v2, and LangGraph.

---

## Package Layout

| Module | Responsibility |
| --- | --- |
| `api/` | Dependency injection (`deps.py`), exception mapping, and versioned HTTP endpoints under `api/v1/endpoints/` |
| `core/` | Pydantic settings (`config.py`), Neon JWT/JWKS & guest session auth (`auth.py`, `guest_auth.py`), AES-256-GCM BYOK encryption (`encryption.py`), PostgreSQL/Redis rate limiting (`rate_limit.py`), logging, and exceptions |
| `db/` | Async SQLAlchemy engine/session factories (`session.py`) and `Base`/`JSONType`/`TimestampMixin` (`base.py`) |
| `models/` | SQLAlchemy 2.0 ORM definitions for trips, research, itineraries, bookings, FX rates, sharing, credentials, security, and checkpoints |
| `schemas/` | Strict Pydantic v2 contracts for API IO, structured LLM synthesis, canonical money, geography, and claim-level `EvidenceRef` |
| `repositories/` | Data-access queries isolating SQLAlchemy from business logic and AI code |
| `services/` | Application workflows (`trip_service.py`, `research_execution.py`, `itinerary_service.py`, `booking_service.py`, `fx_service.py`, `sharing_service.py`, `trip_snapshot.py`, `pdf_export_service.py`, `provider_settings_service.py`) |
| `planning/` | Deterministic domain logic: destination hierarchy (`planning/geo/`), canonical money & FX (`planning/money.py`), budget aggregation (`planning/budget.py`), evidence & citation validation (`planning/evidence.py`), link hygiene (`planning/booking.py`), attraction selector, scheduler, itinerary generator & editor |
| `ai/` | LLM router, Groq & OpenAI-compatible providers, LangGraph conversation graph (`ai/graph/`), Tavily search & synthesis pipeline (`ai/research/`), and separated prompt templates (`ai/prompts/`) |
| `worker/` | Standalone background runner executing `ResearchWorker`, `ItineraryWorker`, and periodic LangGraph checkpoint pruning |

---

## Layer Boundaries

- **Routes (`api/`)** parse inputs, enforce auth/rate limits via dependencies, and delegate to `services/`.
- **Services (`services/`)** coordinate transactions, ownership checks, provider resolution (BYOK vs. admin), and snapshot assembly.
- **Repositories (`repositories/`)** handle PostgreSQL queries and never invoke LLMs.
- **Planning & AI (`planning/`, `ai/`)** do not depend on FastAPI request objects or mutate HTTP state.

---

## Background Workers & Job Processing

The worker process (`uv run python -m planmytravel.worker.main`) runs independently of uvicorn API workers:

- **Concurrent Claiming**: `ResearchWorker` and `ItineraryWorker` claim queued rows using PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`, enabling safe horizontal scaling across worker processes.
- **Leases & Recovery**: Jobs acquire timed leases (`RESEARCH_LEASE_SECONDS`, renewed during execution) and are reaped/re-queued on worker crashes.
- **Resilient Retries**: Transient provider errors use exponential backoff with jitter up to `RESEARCH_MAX_ATTEMPTS`. Rate-limit responses honor `Retry-After` headers without burning attempt counts up to configured wait caps.
- **Checkpoint Pruning**: `_run_checkpoint_maintenance` periodically prunes old LangGraph checkpoint rows while keeping the latest checkpoints per thread and protecting active trips.

---

## Rate Limiting & Security Headers

- `RateLimiter` (`core/rate_limit.py`) tracks shared per-scope quotas (`chat`, `research`, `itinerary`, `auth`, `export`, `shared_trip`, `provider_settings`, `booking_sync`) backed by PostgreSQL (`rate_limit_backend="postgres"`) or Redis (`"redis"`).
- `SecurityHeadersMiddleware` in `main.py` attaches `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options: DENY`, API `Content-Security-Policy`, and `Strict-Transport-Security` in production.

_Last reviewed: 2026-12-08_
