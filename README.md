# PlanMyTravel

PlanMyTravel is an AI-powered travel planning web application that helps travellers turn an initial trip idea into source-backed destination research, multi-currency budget estimates, day-wise editable itineraries, external booking checklists, read-only shared links, and printable PDF briefs.

PlanMyTravel is strictly a **planning and research platform**. It does not process payments, book reservations directly, or claim unverified live prices or availability.

---

## Key Capabilities

- **Conversational Trip Intake** — Collects destination, duration, travel dates (exact, month/year, or flexible), departure location, travellers, and budget (plus optional preferences) through streaming chat (`SSE`) while keeping trip details independently editable.
- **Durable Web Research** — Background worker (`ResearchWorker`) gathers web evidence via Tavily Search, persists retrieved sources before synthesis, and structures attractions, local experiences, day trips, restaurants, accommodation tiers, transport routes, transfers, and practical notes with Groq (`openai/gpt-oss-120b`) and optional OpenAI-compatible fallback.
- **Unified Evidence & Inline Citations** — Claims retain source attribution (`EvidenceRef`) rendered with `[n]` inline citation popovers across chat, research, budget, itinerary, booking readiness, shared pages, and PDF exports. Unsourced or user-added items are explicitly marked rather than padded with unrelated sources.
- **Geographic Hierarchy & Personalized Itineraries** — Distinguishes countries, regions, cities, and venues without silently collapsing country-level requests; schedules balanced days anchored to selected accommodation via background `ItineraryWorker`, with linear version history, checkpoints, and diffed AI edit proposals.
- **Canonical Multi-Currency Budget & FX** — Normalizes monetary figures across currencies using cached Frankfurter exchange rates (`fx_rates`), distinguishes verified vs. estimated subtotals, and calculates conservative budget fit without silently overrunning limits.
- **Booking Readiness & External Link Hygiene** — Tracks booking status (`pending`, `booked`, `skipped`, `not_required`) across accommodations, flights, rail/intercity routes, airport transfers, and tickets, distinguishing actionable provider links from informational URLs.
- **Read-Only Sharing & PDF Export** — Generates revocable capability-token share pages (`/shared/[token]`) and formatted PDF travel briefs (`GET /api/v1/trips/{trip_id}/export/pdf`) via an allowlisted snapshot assembler.
- **Auth & Encrypted BYOK** — Supports both guest cookie sessions (with CSRF protection and post-login claiming) and Neon Managed Better Auth accounts, plus per-user AES-256-GCM encrypted Groq and Tavily API keys (`/settings/providers`).

---

## Technology Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn/ui, Base UI, Lucide React |
| **Backend API & Worker** | Python 3.12+, FastAPI, SQLAlchemy 2.0 (async), Alembic, Pydantic v2, LangGraph, `fpdf2`, `uv` |
| **Database & Auth** | PostgreSQL (hosted on Neon), `asyncpg`, Neon Managed Better Auth (JWKS/JWT) |
| **AI & External Services** | Groq (`openai/gpt-oss-120b`), optional OpenAI-compatible fallback LLM, Tavily Search, Frankfurter FX API |
| **Testing & Quality** | `pytest`, `pytest-asyncio`, `ruff`, TypeScript (`tsc`), `vitest`, `eslint` |

---

## High-Level Architecture

```text
Browser (Next.js 16 Client & App Router)
  │
  ├── Neon Auth Proxy (/api/auth/*) ──────────────▶ Neon Managed Better Auth
  │
  └── HTTPS / Bearer JWT or Guest Cookie + CSRF ──▶ FastAPI API (backend /api/v1)
                                                        │
                                                        ├── Services & Planning Engine
                                                        ├── LangGraph Assistant + SSE Stream
                                                        └── PostgreSQL (Neon, DATABASE_URL)
                                                              ▲
                                                              │ SKIP LOCKED Job Queue
                                                        Background Worker (worker.main)
                                                          ├── ResearchWorker (Tavily + LLM)
                                                          ├── ItineraryWorker
                                                          └── Checkpoint Pruner
```

---

## Repository Structure

```text
ai-travel-planner/
├── README.md                   # Project overview & quickstart
├── AGENTS.md                   # Repository engineering instructions
├── backend/                    # FastAPI API, LangGraph, planning engine, workers
│   ├── README.md               # Backend-specific API & worker reference
│   ├── pyproject.toml          # Python dependencies & Ruff/pytest config
│   ├── alembic/                # Database migrations (DIRECT_DATABASE_URL)
│   ├── src/planmytravel/       # Application source (api, core, db, models, schemas, repositories, services, planning, ai, worker)
│   ├── tests/                  # Unit and integration test suites
│   └── .env.example            # Backend environment template
├── frontend/                   # Next.js 16 web application
│   ├── DESIGN.md               # Travel editorial + modern SaaS design system guide
│   ├── app/                    # App Router routes (landing, auth, dashboard, workspace, shared)
│   ├── components/             # Landing, layout, guide, and shadcn/ui primitives
│   ├── features/               # Feature modules (trip-creation, auth, itinerary, etc.)
│   ├── lib/                    # Auth client/server wrappers and utilities
│   ├── package.json            # Scripts & frontend dependencies
│   └── .env.example            # Frontend environment template
└── docs/                       # Architecture, setup, config, feature, security & user guides
    └── README.md               # Full documentation index
```

---

## Prerequisites

- **Python** 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- **Node.js** 20+ (with `npm` or `pnpm` 11+)
- **PostgreSQL** (Neon recommended, with pooled `DATABASE_URL` and direct `DIRECT_DATABASE_URL`)
- **API Credentials**: Groq API key (`GROQ_API_KEY`) and Tavily API key (`TAVILY_API_KEY`) — either configured globally on the backend or supplied per user via BYOK settings

---

## Quick Start (Local Development)

### 1. Backend API & Worker

```bash
cd backend
cp .env.example .env
# Populate DATABASE_URL, DIRECT_DATABASE_URL, GROQ_API_KEY, TAVILY_API_KEY,
# SECRET_KEY, and PROVIDER_ENCRYPTION_KEY (if using BYOK).

uv sync
uv run alembic upgrade head

# Validate configuration
uv run python -m planmytravel.worker.main --check

# Terminal 1 — FastAPI server (http://localhost:8000)
uv run uvicorn planmytravel.main:app --reload --port 8000

# Terminal 2 — Background research & itinerary worker
uv run python -m planmytravel.worker.main
```

### 2. Frontend Web App

```bash
cd frontend
cp .env.example .env.local
# Ensure NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
# Populate NEON_AUTH_BASE_URL and NEON_AUTH_COOKIE_SECRET for sign-in flows.

npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Health check for the API is available at [http://localhost:8000/health](http://localhost:8000/health).

> See [docs/development/local-setup.md](docs/development/local-setup.md) and [docs/configuration/environment-variables.md](docs/configuration/environment-variables.md) for complete setup and configuration details.

---

## Verification Commands

### Backend (`backend/`)

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/unit
uv run pytest tests/integration
```

### Frontend (`frontend/`)

```bash
npx tsc --noEmit
npm run test
npm run lint
npm run build -- --webpack
```

---

## Security & BYOK Overview

- All browser-to-AI communication goes through FastAPI; database URLs, LLM keys, and Tavily keys are never exposed to client code.
- Authenticated users verify via Neon Managed Better Auth JWKS/JWTs; guest sessions use signed `HttpOnly` cookies paired with double-submit CSRF tokens.
- Personal BYOK provider keys (`groq`, `tavily`) are encrypted at rest with AES-256-GCM using `PROVIDER_ENCRYPTION_KEY` (with optional rotation fallback keys), masked in responses, and fall back to admin keys only when configured.
- Public share tokens are stored as SHA-256 hashes and serve a strictly allowlisted snapshot omitting owner IDs, booking references, and private notes.

See [docs/security/authentication-and-data-protection.md](docs/security/authentication-and-data-protection.md) and [docs/configuration/ai-providers-and-byok.md](docs/configuration/ai-providers-and-byok.md).

---

## Documentation Index

Browse the full documentation starting at **[docs/README.md](docs/README.md)**, including:

- **Architecture**: [Overview](docs/architecture/overview.md) · [Backend](docs/architecture/backend.md) · [Frontend](docs/architecture/frontend.md) · [Data Model](docs/architecture/data-model.md) · [AI & Research Pipeline](docs/architecture/ai-and-research-pipeline.md)
- **Development**: [Local Setup](docs/development/local-setup.md) · [Testing](docs/development/testing.md) · [Migrations](docs/development/migrations.md)
- **Configuration**: [Environment Variables](docs/configuration/environment-variables.md) · [AI Providers & BYOK](docs/configuration/ai-providers-and-byok.md)
- **Features**: [Trip Planning](docs/features/trip-planning.md) · [Itinerary Generation](docs/features/itinerary-generation.md) · [Budget Planning](docs/features/budget-planning.md) · [Research & Evidence](docs/features/research-and-evidence.md) · [Accommodation & Restaurants](docs/features/accommodation-and-restaurants.md) · [Sharing & PDF](docs/features/sharing-and-pdf.md)
- **Operations & Security**: [Production Deployment](docs/deployment/production-deployment.md) · [Auth & Data Protection](docs/security/authentication-and-data-protection.md)
- **User Guides**: [Getting Started](docs/user-guides/getting-started.md) · [Adding AI Provider Keys](docs/user-guides/adding-ai-provider-keys.md) · [Planning & Managing a Trip](docs/user-guides/planning-and-managing-a-trip.md)
- **Design System**: [Frontend Design Guide](frontend/DESIGN.md)
- **Backend Service Guide**: [Backend README](backend/README.md)

_Last reviewed: 2026-12-08_
