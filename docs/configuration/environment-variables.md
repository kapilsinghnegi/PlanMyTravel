# Environment Variables Reference

All configuration values below are verified directly against `backend/src/planmytravel/core/config.py` and `frontend/` runtime reads. Never commit `.env` or `.env.local` files containing real credentials.

---

## Frontend Environment Variables (`frontend/.env.local`)

| Variable | Scope | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | **Public (browser)** | Yes (production) | `/api/v1` in production; `http://localhost:8000/api/v1` fallback in development when unset | Same-origin proxy path in production: browser requests go to `<frontend-origin>/api/v1/...` and `frontend/next.config.ts` rewrites them server-side to `API_SERVER_URL`, so guest-session cookies are first-party under the frontend origin. Safe to expose (it is just a path). An explicit absolute value still wins when set (e.g. local direct-backend development). |
| `API_SERVER_URL` | **Server-only** | **Yes** | `""` (startup fails fast when missing) | Upstream FastAPI base URL including `/api/v1`, e.g. `https://<your-render-service>.onrender.com/api/v1` in production or `http://localhost:8000/api/v1` locally. Used only by the `next.config.ts` rewrite (`/api/v1/:path*` → `${API_SERVER_URL}/:path*`). **Never** prefix with `NEXT_PUBLIC_`. |
| `NEON_AUTH_BASE_URL` | **Server-only** | Required for sign-in | `""` | Neon Managed Better Auth endpoint URL used by server `/api/auth/*` proxy (`lib/auth/server.ts`). Fallback alias: `BETTER_AUTH_URL`. |
| `NEON_AUTH_COOKIE_SECRET` | **Server-only** | Required for sign-in | `""` | Cookie signing secret (minimum 32 chars) for Neon Better Auth session cookies. Fallback alias: `BETTER_AUTH_SECRET`. |

> **Security rule**: Never place database URLs, LLM keys, Tavily keys, `SECRET_KEY`, or `PROVIDER_ENCRYPTION_KEY` into any `NEXT_PUBLIC_*` variable.

---

## Backend Environment Variables (`backend/.env`)

### Application & Database

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `APP_NAME` | No | `PlanMyTravel API` | FastAPI OpenAPI title |
| `APP_ENV` | No | `development` | `development` or `production` (enables strict runtime guards in `production`) |
| `DEBUG` | No | `false` | Verbose debug behavior |
| `API_V1_prefix` (`API_V1_PREFIX`) | No | `/api/v1` | API route prefix |
| `DATABASE_URL` | **Yes** | `""` | Pooled PostgreSQL URL (`postgresql+asyncpg://...?sslmode=require`) |
| `DIRECT_DATABASE_URL` | **Yes** | `""` | Direct PostgreSQL URL used only by Alembic migrations |
| `FRONTEND_URL` | No | `http://localhost:3000` | Public frontend origin used to build share URLs |
| `CORS_ORIGINS` | **Prod Yes** | `http://localhost:3000` | Comma-separated allowed browser origins (wildcards `*` rejected in production) |
| `LOG_LEVEL` | No | `INFO` | Python logging level |

### Authentication, Cookies & Encryption

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `JWKS_URL` | **Prod Yes** | `""` | Neon Better Auth JWKS endpoint URL |
| `JWT_ISSUER` | **Prod Yes** | `""` | Comma-separated allowed JWT issuers (derived from `JWKS_URL` in dev if omitted) |
| `JWT_AUDIENCE` | **Prod Yes** | `""` | Expected JWT audience (derived from `JWKS_URL` origin in dev if omitted) |
| `JWKS_CACHE_TTL_SECONDS` | No | `3600` | JWKS public key cache TTL (min 30s) |
| `SECRET_KEY` | **Prod Yes** | `""` | Secret used to sign guest session and CSRF tokens (min 16 chars in prod) |
| `PROVIDER_ENCRYPTION_KEY` | **Prod Yes / BYOK** | `""` | 32-byte AES-256-GCM key (base64 or 64-char hex) encrypting stored BYOK keys |
| `PROVIDER_ENCRYPTION_KEY_VERSION` | No | `1` | Key version integer recorded alongside encrypted credentials |
| `PROVIDER_ENCRYPTION_FALLBACK_KEYS` | No | `""` | Comma-separated older keys (`1:<key>,2:<key>` or `<key>`) for zero-downtime key rotation |
| `GUEST_SESSION_EXPIRE_DAYS` | No | `30` | Guest session lifetime (`1–365`) |
| `GUEST_COOKIE_NAME` / `GUEST_CSRF_COOKIE_NAME` | No | `pmt_guest` / `pmt_csrf` | Guest session and CSRF cookie names |
| `GUEST_COOKIE_DOMAIN` / `GUEST_COOKIE_SAMESITE` / `GUEST_COOKIE_SECURE` | No | `""` / `lax` / auto | Cookie attributes (`GUEST_COOKIE_SECURE` defaults to `true` in production) |
| `LEGACY_GUEST_MIGRATION_ENABLED` / `LEGACY_GUEST_MIGRATION_UNTIL` | No | `false` / `""` | Time-bounded migration window for legacy `localStorage` guest sessions |
| `TRUSTED_PROXY_HEADERS` | No | `false` | Honor `X-Forwarded-For` when behind a trusted reverse proxy |

### AI Providers & Web Research

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `LLM_PROVIDER` | No | `groq` | Primary LLM provider identifier |
| `GROQ_API_KEY` | Admin/Worker | `""` | Server-wide Groq API key (optional when users bring BYOK keys) |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b` | Default Groq model ID |
| `LLM_TEMPERATURE` / `LLM_MAX_RETRIES` / `LLM_TIMEOUT` | No | `0.2` / `1` / `30.0` | Inference parameters and request timeout |
| `LLM_MAX_COMPLETION_TOKENS` / `LLM_REASONING_EFFORT` | No | `2048` / `low` | Conversational turn token limit and reasoning setting |
| `LLM_INPUT_COST_PER_MILLION` / `LLM_OUTPUT_COST_PER_MILLION` | No | `None` | Optional USD/1M token rates for internal `ai_usage_logs` estimation |
| `FALLBACK_LLM_PROVIDER` / `FALLBACK_LLM_API_KEY` / `FALLBACK_LLM_BASE_URL` / `FALLBACK_LLM_MODEL` | No | `""` | Optional OpenAI-compatible fallback LLM (leave all blank to use Groq only) |
| `FALLBACK_LLM_INPUT_COST_PER_MILLION` / `FALLBACK_LLM_OUTPUT_COST_PER_MILLION` | No | `None` | Optional cost estimation rates for fallback LLM |
| `TAVILY_API_KEY` | Admin/Worker | `""` | Server-wide Tavily API key (optional when users bring BYOK keys) |
| `TAVILY_SEARCH_DEPTH` / `TAVILY_MAX_RESULTS` / `TAVILY_TIMEOUT` / `TAVILY_MAX_RETRIES` | No | `basic` / `6` / `30.0` / `2` | Tavily retrieval options |
| `TAVILY_CACHE_TTL_SECONDS` / `TAVILY_CACHE_MAX_ENTRIES` | No | `3600` / `256` | Bounded TTL cache for Tavily search results |
| `RESEARCH_SEARCH_PROVIDER` | No | `tavily` | Active web search provider (`tavily` supported today) |
| `RESEARCH_MAX_CONCURRENCY` / `RESEARCH_MAX_RESULTS_PER_QUERY` / `RESEARCH_EVIDENCE_MAX_AGE_DAYS` | No | `3` / `6` / `30` | Search concurrency, per-query limit, and evidence freshness threshold |
| `RESEARCH_REASONING_EFFORT` / `RESEARCH_SYNTHESIS_MAX_COMPLETION_TOKENS` / `RESEARCH_MAX_SOURCES` / `RESEARCH_EVIDENCE_MAX_CHARS` / `RESEARCH_MAX_CONCURRENT_JOBS` | No | `low` / `3400` / `40` / `3500` / `1` | Synthesis budgets and worker job concurrency |
| `OPENROUTESERVICE_API_KEY` | No | `""` | Optional server-side OpenRouteService API key (via `Authorization` header); leave blank to skip ORS road routing |
| `OPENROUTESERVICE_ENABLED` / `OPENROUTESERVICE_BASE_URL` / `OPENROUTESERVICE_PROFILE` / `OPENROUTESERVICE_TIMEOUT_SECONDS` | No | `true` / `https://api.heigit.org/openrouteservice` / `driving-car` / `15.0` | Hosted HeiGIT ORS Directions v2 endpoint (`{base_url}/v2/directions/{profile}`), routing profile, and timeout; legacy `api.openrouteservice.org` (removed 2026-11-24) is rejected with a migration error |
| `OPENROUTESERVICE_DAILY_LIMIT` / `OPENROUTESERVICE_PER_MINUTE_LIMIT` / `OPENROUTESERVICE_CACHE_TTL_SECONDS` / `OPENROUTESERVICE_MAX_CONCURRENCY` | No | `2000` / `40` / `604800` / `2` | Process-local 24-hour rolling daily & per-minute ORS quota guards (not account-wide across multiple worker processes; verified against HeiGIT ORS docs 2026-12-17) and TTL cache settings; attribution `© openrouteservice.org by HeiGIT \| Map data © OpenStreetMap contributors` |

### Background Worker, FX, Sharing & Rate Limits

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `RESEARCH_POLL_INTERVAL` (alias `RESEARCH_WORKER_POLL_INTERVAL`) | No | `2.0` | Worker DB poll interval in seconds |
| `RESEARCH_LEASE_SECONDS` / `RESEARCH_MAX_ATTEMPTS` / `RESEARCH_JOB_TIMEOUT_SECONDS` | No | `180` / `3` / `300.0` | Job lease duration, max retries, and overall timeout |
| `RESEARCH_BACKOFF_BASE_SECONDS` / `RESEARCH_BACKOFF_MAX_SECONDS` / `RESEARCH_BACKOFF_JITTER_SECONDS` | No | `5.0` / `300.0` / `2.0` | Retry exponential backoff settings |
| `RESEARCH_RATE_LIMIT_MAX_WAIT_SECONDS` / `RESEARCH_DAILY_QUOTA_MAX_WAIT_SECONDS` / `RESEARCH_PROVIDER_COOLDOWN_SECONDS` | No | `900.0` / `86400.0` / `900.0` | Quota wait caps and provider cooldown |
| `RESEARCH_WORKER_ID` | No | `""` | Optional custom worker instance identifier |
| `BOOKING_VERIFIED_PRICE_MAX_AGE_DAYS` | No | `7` | Days before verified booking prices transition to `stale` |
| `FX_PROVIDER_BASE_URL` / `FX_TIMEOUT_SECONDS` / `FX_STALE_MAX_AGE_DAYS` / `FX_CACHE_REFRESH_HOURS` | No | `https://api.frankfurter.dev` / `6.0` / `5` / `12` | Frankfurter FX endpoint, timeout, staleness threshold, and DB cache refresh window |
| `SHARE_LINKS_MAX_PER_TRIP` | No | `25` | Maximum active/historical share links permitted per trip |
| `CHECKPOINT_RETENTION_KEEP_LATEST` / `CHECKPOINT_RETENTION_MAX_AGE_DAYS` / `CHECKPOINT_ACTIVE_GRACE_SECONDS` / `CHECKPOINT_PRUNE_INTERVAL_SECONDS` | No | `10` / `30` / `300` / `3600.0` | LangGraph checkpoint retention & pruning policy |
| `RATE_LIMIT_ENABLED` / `RATE_LIMIT_BACKEND` / `REDIS_URL` | No | `true` / `postgres` / `""` | Distributed rate limiter configuration (`postgres` or `redis`) |
| `RATE_LIMIT_CHAT_*`, `RATE_LIMIT_RESEARCH_*`, `RATE_LIMIT_ITINERARY_*`, `RATE_LIMIT_AUTH_*`, `RATE_LIMIT_EXPORT_*`, `RATE_LIMIT_SHARED_TRIP_*`, `RATE_LIMIT_PROVIDER_SETTINGS_*`, `RATE_LIMIT_BOOKING_SYNC_*` | No | See `config.py` | Per-scope `(limit, window_seconds)` throttles |

_Last reviewed: 2026-12-11_
