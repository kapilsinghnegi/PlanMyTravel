# Production Deployment

PlanMyTravel runs as three coordinated runtime services backed by Neon PostgreSQL (plus Neon Managed Better Auth):

1. **Frontend**: Next.js 16 server (`frontend/`)
2. **Backend API**: FastAPI + Uvicorn (`backend/`, `planmytravel.main:app`)
3. **Background Worker**: Long-running job runner (`backend/`, `python -m planmytravel.worker.main`)

---

## 1. Environment & Startup Validation (`APP_ENV=production`)

When `APP_ENV=production`, `Settings.validate_runtime()` (`core/config.py`) refuses to start unless all production invariants pass:

- `DATABASE_URL` and `DIRECT_DATABASE_URL` are present (`sslmode=require` or `neon.tech` enforces SSL in `asyncpg`).
- `JWKS_URL`, `JWT_ISSUER`, and `JWT_AUDIENCE` are configured for Neon Managed Better Auth.
- `SECRET_KEY` is at least 16 characters.
- `PROVIDER_ENCRYPTION_KEY` is a valid 32-byte key (base64 or 64-char hex).
- `CORS_ORIGINS` contains explicit non-wildcard frontend origin(s) matching `FRONTEND_URL`.
- `RATE_LIMIT_BACKEND` is `"postgres"` or `"redis"` (with `REDIS_URL` required if `"redis"`).
- Note: Web API startup sets `require_ai=False` so BYOK-only deployments run cleanly without global `GROQ_API_KEY` / `TAVILY_API_KEY`. Run `uv run python -m planmytravel.worker.main --check` in CI/deploy pipelines to confirm either admin credentials or `PROVIDER_ENCRYPTION_KEY` is configured.

---

## 2. Database & Migrations

Run migrations from your deploy pipeline using `DIRECT_DATABASE_URL` **before** rolling out new API or worker containers:

```bash
cd backend
uv run alembic upgrade head
```

Keep development and production Neon branches completely separate so migrations and test runs never affect production data.

---

## 3. Frontend Configuration & Security Headers

Build and run Next.js with:

```bash
cd frontend
npm ci
npm run build -- --webpack
npm run start
```

Verify in production environment:
- `NEXT_PUBLIC_API_BASE_URL` uses `https://` and includes `/api/v1` (also drives CSP `connect-src` in `frontend/next.config.ts`).
- `NEON_AUTH_BASE_URL` and `NEON_AUTH_COOKIE_SECRET` (32+ chars) are set as server-only environment variables.
- `frontend/next.config.ts` emits `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Strict-Transport-Security` in production.

---

## 4. Worker Topology & Reverse Proxy

- Run at least one `planmytravel.worker.main` process alongside FastAPI so queued research and itinerary generation jobs execute promptly. Multiple worker processes safely share the queue via `SELECT ... FOR UPDATE SKIP LOCKED`.
- If FastAPI sits behind a load balancer or reverse proxy (e.g., Render, Railway, Fly, Nginx), set `TRUSTED_PROXY_HEADERS=true` only when the proxy strips/rewrites client IP headers cleanly, and set `GUEST_COOKIE_SECURE=true` (automatic when `APP_ENV=production`).

_Last reviewed: 2026-12-08_
