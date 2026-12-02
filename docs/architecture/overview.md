# Architecture Overview

PlanMyTravel splits presentation (Next.js App Router) from business logic, AI orchestration, and durable state (FastAPI + PostgreSQL). The browser never receives database credentials, LLM API keys, or search provider secrets.

---

## Core Architectural Principles

1. **Separated Presentation and Orchestration** — Next.js renders public pages, authenticated/guest workspaces, and read-only shared snapshots, calling FastAPI under `/api/v1`. Auth endpoints under `/api/auth/[...path]` proxy to Neon Managed Better Auth.
2. **PostgreSQL as Source of Truth** — Trips, conversation messages, retrieved web evidence, structured research results, itinerary versions, FX rates, booking items, share links, and encrypted BYOK credentials are persisted in Neon-hosted PostgreSQL.
3. **Deterministic State Transitions** — Workflow progression, confirmation detection, monetary math, geographic scope validation, and source verification are implemented deterministically in Python rather than delegated to LLM free text.
4. **Decoupled Asynchronous Workers** — Long-running web research and itinerary generation run inside a separate worker process (`planmytravel.worker.main`) polling PostgreSQL with `SELECT ... FOR UPDATE SKIP LOCKED` and lease renewal, allowing users to refresh or leave without losing jobs.

---

## High-Level Component Topology

```text
┌─────────────────────────────┐         HTTPS + JWT / Cookie + CSRF         ┌────────────────────────────────┐
│   Next.js 16 Web App        │ ──────────────────────────────────────────▶ │   FastAPI API Server           │
│   (frontend/)               │                                             │   (backend/src/planmytravel)   │
│   • Landing & Auth pages    │ ◀──────── JSON + SSE Message Stream ─────── │   • Thin route handlers        │
│   • Multi-section workspace │                                             │   • Service & repository layer │
│   • InlineCitation popovers │                                             │   • LangGraph conversation     │
│   • Shared read-only view   │                                             │   • PDF export (fpdf2)         │
└─────────────────────────────┘                                             └───────────────┬────────────────┘
              │                                                                             │
              │ /api/auth/*                                                asyncpg (pooled) │ DATABASE_URL
              ▼                                                                             ▼
┌─────────────────────────────┐                                             ┌────────────────────────────────┐
│   Neon Managed Better Auth  │                                             │   Neon PostgreSQL              │
└─────────────────────────────┘                                             └───────────────▲────────────────┘
                                                                                            │
                                                                           SKIP LOCKED jobs │
                                                                            ┌───────────────┴────────────────┐
                                                                            │   Background Worker Process    │
                                                                            │   (planmytravel.worker.main)   │
                                                                            │   • ResearchWorker             │
                                                                            │   • ItineraryWorker            │
                                                                            │   • Checkpoint maintenance     │
                                                                            └─────────┬──────────┬───────────┘
                                                                                      │          │
                                                                                      ▼          ▼
                                                                             Tavily Search    Groq / Fallback LLM
```

---

## End-to-End Trip Lifecycle

1. **Trip Creation & Requirements Intake** (`collecting` → `awaiting_confirmation` → `collecting_optional` → `confirmed` / `ready_for_research`):
   - Assistant messages stream via `POST /api/v1/trips/{trip_id}/messages/stream` (or sync `/messages`).
   - Six essential fields are validated: `destination`, `duration_days`, `travel_dates`, `departure_location`, `travellers`, and `budget`.
   - Trip details remain directly editable via `PATCH /api/v1/trips/{trip_id}/requirements`.
2. **Destination Research**:
   - Once essential details are confirmed, `POST /api/v1/trips/{trip_id}/research` enqueues a durable `ResearchJob` (`202 Accepted`).
   - `ResearchWorker` executes section searches via Tavily, stores normalized `ResearchEvidence`, synthesizes structured sections with Groq/fallback LLM, resolves geographic hierarchy and coordinates, runs FX conversion and conservative budget reconciliation, validates booking/informational URLs, and attaches claim-level `EvidenceRef` citations.
3. **Itinerary Generation & Iterative Editing**:
   - `POST /api/v1/trips/{trip_id}/itinerary-jobs` enqueues `ItineraryWorker` to curate attractions, schedule balanced daily routes anchored to the selected hotel, and create a linear itinerary version (`Itinerary`).
   - Users can reorder/edit days and activities directly, save checkpoints, preview and approve AI edit proposals (`ItineraryEditProposal`), and finalize/reopen versions.
4. **Booking Readiness, Sharing & PDF Export**:
   - `BookingService` syncs relevant checklist items (accommodation, flights, rail/intercity routes, airport transfers, attractions) from research and active itinerary without fabricating artificial requirements.
   - `trip_snapshot.assemble_trip_snapshot` builds one strictly allowlisted snapshot with unified `[n]` citation numbering for both read-only share links (`/shared/{token}`) and printable PDF exports (`/export/pdf`).

---

## Related Guides

- [Backend Architecture](backend.md)
- [Frontend Architecture](frontend.md)
- [Data Model](data-model.md)
- [AI & Research Pipeline](ai-and-research-pipeline.md)

_Last reviewed: 2026-12-08_
