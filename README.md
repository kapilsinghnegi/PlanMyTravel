# PlanMyTravel

PlanMyTravel is an AI-powered travel planning application. A conversational assistant collects trip requirements and prepares them for destination research.

This repository contains:

- `frontend/` — Next.js 16, React 19, TypeScript, Tailwind CSS 4 and shadcn/ui.
- `backend/` — FastAPI, Python 3.12, SQLAlchemy 2.0, Alembic, PostgreSQL (Neon) and Groq.

## Current scope

The trip assistant collects and validates:

- destination
- duration
- travel dates
- departure location
- travellers
- budget

Optional preferences include interests, travel style, accommodation preference and special requirements.

After the user confirms a complete summary, the trip moves to `collecting_optional`. The assistant then invites optional preferences, and the user can share them or say "Start researching" / "Skip preferences" to move to `ready_for_research`. Optional preferences never block research. Destination research, itineraries, booking and payments are not implemented yet, and the UI never presents mock research as real.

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
uv run uvicorn planmytravel.main:app --reload --port 8000
```

See [backend/README.md](backend/README.md) for environment variables, API routes and assistant behaviour.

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
