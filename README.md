# PlanMyTravel

PlanMyTravel is an AI-powered travel planning application. A conversational assistant collects trip requirements and prepares them for destination research.

This repository contains:

- `frontend/` — Next.js 16, React 19, TypeScript, Tailwind CSS 4 and shadcn/ui.
- `backend/` — FastAPI, Python 3.12, SQLAlchemy 2.0, Alembic, PostgreSQL (Neon), Groq and Tavily.

## Current scope

The trip assistant collects and validates:

- destination
- duration
- travel dates
- departure location
- travellers
- budget

Optional preferences include interests, travel style, accommodation preference and special requirements.

After the user confirms a complete summary, the trip moves to `collecting_optional`. The assistant then invites optional preferences, and the user can share them or say "Start researching" / "Skip preferences" to move to `ready_for_research`. Optional preferences never block research.

Once the trip is ready, the app starts source-backed destination research. A separate worker process runs the research, so users can navigate away or refresh and retrieve the completed result later. Research is persisted in PostgreSQL and presented as travel guidance with real source links; itineraries, booking and payments are not implemented yet.

## Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

`NEXT_PUBLIC_API_BASE_URL` must point at the FastAPI base path, for example `http://localhost:8000/api/v1`.

## Backend

```bash
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head

# API
uv run uvicorn planmytravel.main:app --reload --port 8000

# Research worker (separate terminal)
uv run python -m planmytravel.worker.main
```

See [backend/README.md](backend/README.md) for environment variables, API routes, research behaviour and worker configuration.

## Checks

Frontend:

```bash
cd frontend
npx tsc --noEmit
npx eslint .
npx vitest run
npm run build
```

Backend:

```bash
cd backend
uv run ruff check .
uv run pytest
```
