# Local Development Setup

Follow these steps to run the PlanMyTravel frontend, FastAPI backend, and background worker locally.

---

## Prerequisites

- **Python** 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- **Node.js** 20+ (`npm` or `pnpm`)
- **PostgreSQL** database (a Neon development branch with SSL enabled)
- **API Keys**:
  - `GROQ_API_KEY` (Groq inference)
  - `TAVILY_API_KEY` (Tavily web research)
  - Or leave admin keys empty locally and supply personal keys per signed-in user via BYOK (requires `PROVIDER_ENCRYPTION_KEY`)

---

## 1. Backend Setup

```bash
cd backend
cp .env.example .env
uv sync
```

Edit `backend/.env` and configure:
- `DATABASE_URL` — Pooled Neon PostgreSQL connection string (`?sslmode=require`)
- `DIRECT_DATABASE_URL` — Direct Neon connection string used by Alembic
- `GROQ_API_KEY` and `TAVILY_API_KEY` (unless relying exclusively on user BYOK keys)
- `SECRET_KEY` — Signing key for guest sessions (at least 16 chars)
- `PROVIDER_ENCRYPTION_KEY` — 32-byte key (base64/hex) for BYOK encryption, generated via:
  ```bash
  python -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
  ```
- `JWKS_URL` — Optional in development, required for verifying Neon Better Auth user sign-in tokens

Apply database migrations and check configuration:

```bash
uv run alembic upgrade head
uv run python -m planmytravel.worker.main --check
```

Start the API and background worker in two separate terminals:

```bash
# Terminal 1: FastAPI API (http://localhost:8000)
uv run uvicorn planmytravel.main:app --reload --port 8000

# Terminal 2: Research & Itinerary Worker
uv run python -m planmytravel.worker.main
```

Verify API health at [http://localhost:8000/health](http://localhost:8000/health).

---

## 2. Frontend Setup

```bash
cd frontend
cp .env.example .env.local
npm install
```

Edit `frontend/.env.local`:
- `NEXT_PUBLIC_API_BASE_URL=/api/v1` (same-origin proxy path) and `API_SERVER_URL=http://localhost:8000/api/v1` (server-only upstream; `next.config.ts` fails fast at startup without it). Alternatively set `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1` to call the backend directly in local development.
- `NEON_AUTH_BASE_URL` — Your Neon Console Managed Auth URL (for `/login`, `/register`, and `/api/auth/*`)
- `NEON_AUTH_COOKIE_SECRET` — Random cookie secret (32+ characters)

Start the development server:

```bash
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

---

## 3. Troubleshooting

- **Research stays queued / never completes**: Confirm `uv run python -m planmytravel.worker.main` is running in a second terminal and `worker.main --check` passes.
- **Database SSL / `sslmode` errors with `asyncpg`**: `prepare_async_database_url` translates `sslmode=require` into `asyncpg` SSL connect args automatically; make sure both `DATABASE_URL` and `DIRECT_DATABASE_URL` are valid PostgreSQL URLs.
- **Sign-in fails or `/settings/providers` returns 401**: Ensure `NEON_AUTH_BASE_URL` and `NEON_AUTH_COOKIE_SECRET` are set in `frontend/.env.local` and `JWKS_URL` in `backend/.env` matches the same Neon Auth branch.
- **CORS errors on API requests**: Confirm `CORS_ORIGINS` and `FRONTEND_URL` in `backend/.env` match `http://localhost:3000` (no trailing slash).
- **Windows sandbox file locks during `next build`**: If Next.js reports transient `EPERM: mkdir` on `.next/`, rerun `npm run build -- --webpack`.

_Last reviewed: 2026-12-11_
