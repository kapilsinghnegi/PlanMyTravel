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
- `NEXT_PUBLIC_API_BASE_URL` is the same-origin path `/api/v1`. Browser API requests therefore go to `https://<frontend-domain>/api/v1/...`, never directly to Render.
- `API_SERVER_URL` (server-only, never `NEXT_PUBLIC_*`) is the Render API base URL including `/api/v1`, e.g. `https://<your-render-service>.onrender.com/api/v1`. `frontend/next.config.ts` rewrites `/api/v1/:path*` to `${API_SERVER_URL}/:path*` server-side and **fails fast at configuration/startup** when `API_SERVER_URL` is missing or lacks the `/api/v1` suffix. Set it in the Vercel project's environment so it is present **at build time** as well as at runtime — Next.js compiles rewrites into the build output, so changing the variable requires a redeploy/rebuild to take effect. Because auth/guest `Set-Cookie` responses are proxied back under the frontend origin, guest-session cookies are first-party cookies (not third-party cookies on the Render domain) — do not weaken CSRF checks or cookie `SameSite`/`Secure` settings as a workaround.
- On the Render API service, leave `GUEST_COOKIE_DOMAIN` unset/empty (host-only cookie). If it were set to the `onrender.com` domain, browsers would still reject/store those cookies for the wrong origin even through the proxy. `CORS_ORIGINS`/`FRONTEND_URL` keep naming the frontend origin, and `credentials: 'include'` plus `Authorization`/`X-CSRF-Token` headers are unchanged.
- `NEON_AUTH_BASE_URL` and `NEON_AUTH_COOKIE_SECRET` (32+ chars) are set as server-only environment variables.
- `frontend/next.config.ts` emits `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Strict-Transport-Security` in production. CSP `connect-src` includes `'self'` (covering the proxied `/api/v1`) plus the `API_SERVER_URL` origin.

---

## 4. Worker Topology & Reverse Proxy

- Run at least one `planmytravel.worker.main` process alongside FastAPI so queued research and itinerary generation jobs execute promptly. Multiple worker processes safely share the queue via `SELECT ... FOR UPDATE SKIP LOCKED`.
- For the Vercel Daemon deployment of the worker (`planmytravel-worker` project, Root Directory `backend`, `backend/Dockerfile`), including exact project configuration, environment variables, lifecycle, verification, and troubleshooting, see [Vercel Worker Daemon](vercel-worker-daemon.md).
- If FastAPI sits behind a load balancer or reverse proxy (e.g., Render, Railway, Fly, Nginx), set `TRUSTED_PROXY_HEADERS=true` only when the proxy strips/rewrites client IP headers cleanly, and set `GUEST_COOKIE_SECURE=true` (automatic when `APP_ENV=production`).

_Last reviewed: 2026-12-11_
