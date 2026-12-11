# PlanMyTravel Documentation

Welcome to the PlanMyTravel technical and user documentation. Every guide reflects the current implementation across the Next.js frontend, FastAPI backend, PostgreSQL (Neon) data layer, and background workers.

---

## Architecture

- [Architecture Overview](architecture/overview.md) — System boundaries, trip lifecycle, and asynchronous execution model
- [Backend Architecture](architecture/backend.md) — FastAPI layering, API routes, background workers, and PostgreSQL rate limiting
- [Frontend Architecture](architecture/frontend.md) — Next.js App Router structure, workspace tabs, streaming client, and shared components
- [Data Model](architecture/data-model.md) — PostgreSQL tables, SQLAlchemy 2.0 models, and key relationships
- [AI & Research Pipeline](architecture/ai-and-research-pipeline.md) — LangGraph assistant, LLM router, Tavily retrieval, and claim-level evidence grounding

## Development

- [Local Development Setup](development/local-setup.md) — Prerequisites, installation, running API/worker/frontend, and troubleshooting
- [Testing & Quality Checks](development/testing.md) — Running `pytest`, `ruff`, TypeScript, `vitest`, `eslint`, and production builds
- [Database Migrations](development/migrations.md) — Alembic workflow, pooled vs. direct URLs, and schema history

## Configuration

- [Environment Variables Reference](configuration/environment-variables.md) — All verified backend and frontend variables with defaults and scope
- [AI Providers & BYOK](configuration/ai-providers-and-byok.md) — Groq primary inference, OpenAI-compatible fallback, Tavily search, and encrypted BYOK keys

## Features

- [Trip Planning & Assistant](features/trip-planning.md) — Requirements intake, multi-trip management, and editable trip details
- [Itinerary Generation & Versioning](features/itinerary-generation.md) — Geographic hierarchy, day scheduling, linear versions, and AI edit proposals
- [Budget Planning & Multi-Currency FX](features/budget-planning.md) — Canonical money, Frankfurter FX caching, and conservative budget fit
- [Research & Evidence Attribution](features/research-and-evidence.md) — Source-backed sections, `EvidenceRef` validation, and `[n]` inline citations
- [Accommodation, Restaurants & Booking Readiness](features/accommodation-and-restaurants.md) — Stay tiers, restaurant hygiene, link classification, and external booking checklists
- [Public Sharing & PDF Export](features/sharing-and-pdf.md) — Revocable read-only share snapshots and PDF brief generation

## Deployment & Security

- [Production Deployment](deployment/production-deployment.md) — Runtime validation, Neon configuration, CORS, CSP headers, and process topology
- [Vercel Worker Daemon](deployment/vercel-worker-daemon.md) — `planmytravel-worker` Vercel Daemon project, Dockerfile, environment, lifecycle, and verification for the background worker
- [Authentication & Data Protection](security/authentication-and-data-protection.md) — Neon Better Auth, guest sessions, CSRF, AES-256-GCM BYOK encryption, and share isolation

## User Guides

- [Getting Started](user-guides/getting-started.md) — Starting your first trip as a guest or registered user
- [Adding AI Provider Keys (BYOK)](user-guides/adding-ai-provider-keys.md) — Configuring personal Groq and Tavily keys
- [Planning & Managing a Trip](user-guides/planning-and-managing-a-trip.md) — Research review, itinerary editing, booking tracking, sharing, and PDF export

## Design Reference

- [Frontend Design System](../frontend/DESIGN.md) — Visual tokens, typography, editorial + SaaS principles, and landing page standards

_Last reviewed: 2026-12-08_
