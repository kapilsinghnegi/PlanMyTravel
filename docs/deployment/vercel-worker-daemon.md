# Worker Deployment: Vercel Daemon (`planmytravel-worker`)

PlanMyTravel runs three runtime services. This guide covers only the
background worker; the frontend (Vercel, existing project) and the FastAPI
API (Render) are unchanged and are **not** reconfigured by following it.

| Service | Where | Entry point |
| --- | --- | --- |
| Frontend | Vercel (existing project) | Next.js (`frontend/`) |
| API | Render (existing) | `uvicorn planmytravel.main:app` |
| Worker | Vercel Daemon project `planmytravel-worker` (new) | `python -m planmytravel.worker.main` |

The worker is a single long-running process that polls PostgreSQL (Neon,
the same production database the API uses) for research and itinerary jobs
and executes them. There is no Redis and no separate queue service: job
claiming is PostgreSQL `SELECT … FOR UPDATE SKIP LOCKED` with worker leases,
exactly as when the worker runs anywhere else. Start with **one** daemon
instance.

---

## 1. Exact Vercel project configuration

Create a **separate** Vercel project from the same repository
(`kapilsinghnegi/PlanMyTravel`). The daemon is declared in the committed
project configuration file `backend/vercel.toml` (Vercel supports an
equivalent `vercel.json`; this repo uses TOML), whose contents are:

```toml
#:schema https://openapi.vercel.sh/vercel.json

[daemons.worker]
root = "."
entrypoint = "Dockerfile"
command = ["python", "-m", "planmytravel.worker.main"]
instances = { iad1 = 1 }
terminationGracePeriodSeconds = 300
```

Project settings paired with that file:

| Setting | Value |
| --- | --- |
| Project name | `planmytravel-worker` |
| Root Directory (project setting) | `backend` — so `backend/vercel.toml` is discovered as the project configuration; the daemon `root = "."` is then relative to that file, i.e. `backend/` itself, and is the Dockerfile build context (`backend/.dockerignore` applies) |
| Daemon name | `worker` |
| Daemon root / entrypoint | `.` / `Dockerfile` (`backend/Dockerfile`) |
| Worker command | `["python", "-m", "planmytravel.worker.main"]` — array form, not run through a shell; it replaces the image `ENTRYPOINT`/`CMD` and intentionally matches the Dockerfile `CMD`. Do **not** substitute a `uvicorn`, `npm`, or `uv run` start command. |
| Instances / region | `1` in `iad1` only. Change `iad1` to another supported region ID closest to the Neon compute region if desired, but keep the count at `1` initially. |
| SIGTERM grace period | `terminationGracePeriodSeconds = 300` (Vercel default is 30s). Keep it >= `RESEARCH_JOB_TIMEOUT_SECONDS` if that env var is ever raised (see §4). |
| Python | 3.12 (from the `python:3.12-slim-bookworm` base image in `backend/Dockerfile`; `uv` is pinned to `ghcr.io/astral-sh/uv:0.13.5` for reproducible builds; no separate Python-version setting is needed for a Docker build) |
| Exposed port / health endpoint | None, and no `livenessProbe`. The worker opens no HTTP port; process/log liveness is the health signal (see §5). |

Notes:

- Dependencies come from the committed `backend/pyproject.toml` + `backend/uv.lock`
  via `uv sync --locked --no-dev` (production dependencies only; pytest/ruff
  are not installed in the image).
- Backend `.env` files are never copied into the image (`backend/.dockerignore`
  excludes them, and it does not exclude any file the Dockerfile copies:
  `pyproject.toml`, `uv.lock`, `.python-version`, `README.md`, `src/`).
  All configuration is injected by Vercel environment variables, which Vercel
  also passes to the image build as build arguments — the Dockerfile declares
  no `ARG`s and bakes in no secrets.
- During the beta, daemons run only in **production** deployments (preview
  deployments do not roll out daemons), with manually configured instance
  counts and ephemeral storage. `vercel dev` does not run daemons; test the
  image locally with Docker instead (see §6).
- Confirm the rollout in the dashboard/logs (§5): one `worker` instance in
  `iad1`, streaming the worker's stdout/stderr.

## 2. Before deploying: database migrations

The worker **never** runs migrations, `create_all()`, or any schema change on
startup. Run pending migrations first, through the existing pipeline, using
the direct connection:

```bash
cd backend
uv run alembic upgrade head
```

Deploy the daemon only after the production schema is at the target revision.

## 3. Environment variables

Set these on the `planmytravel-worker` Vercel project (Production
environment). The safest baseline is to mirror the Render API service's
production values, because the worker reuses the same `Settings` validation
(`backend/src/planmytravel/core/config.py`) and the same Neon database.
Never hardcode secrets or database URLs in the Dockerfile or repo, and never
print secret values in logs or command output.

### 3.1 Required at startup

Present in every environment (`Settings.validate_runtime(...)` fails fast
listing the missing names — values are never printed):

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Pooled Neon PostgreSQL URL used by the API, with `sslmode=require` (e.g. `postgresql+asyncpg://…?sslmode=require`). This is the worker's runtime connection. |
| `DIRECT_DATABASE_URL` | Direct Neon URL. The running worker does not execute migrations, but startup validation requires it to be present; mirror the Render API value. |
| `APP_ENV` | `production` (recommended; mirrors Render and enables the production checks below) |

### 3.2 Additionally required when `APP_ENV=production`

| Variable | Notes |
| --- | --- |
| `JWKS_URL`, `JWT_ISSUER`, `JWT_AUDIENCE` | Neon Managed Better Auth, same values as the API. |
| `SECRET_KEY` | At least 16 characters; same value as the API. |
| `PROVIDER_ENCRYPTION_KEY` | 32-byte base64url key for BYOK credential decryption; same value as the API. |
| `CORS_ORIGINS` | Explicit, non-wildcard frontend origin(s) (e.g. the production frontend URL), matching the API. |

### 3.3 AI/search capability (at least one path must be configured)

- **Admin keys (simplest, mirrors a typical Render config):**
  `GROQ_API_KEY` (with `LLM_PROVIDER=groq`, `GROQ_MODEL=openai/gpt-oss-120b`),
  and `TAVILY_API_KEY` (with `RESEARCH_SEARCH_PROVIDER=tavily`). An optional
  complete fallback set (`FALLBACK_LLM_PROVIDER`, `FALLBACK_LLM_MODEL`,
  `FALLBACK_LLM_API_KEY`, `FALLBACK_LLM_BASE_URL`) can be added as on Render.
- **BYOK path:** user-supplied Groq/Tavily keys encrypted at rest, unlocked
  with `PROVIDER_ENCRYPTION_KEY` (already required in production).
  `PROVIDER_ENCRYPTION_KEY_VERSION` / `PROVIDER_ENCRYPTION_FALLBACK_KEYS`
  are only needed when rotating that key.

Continuous mode starts even if these are missing (jobs then fail per-job with
a "provider not configured" outcome), but
`python -m planmytravel.worker.main --check` exits `1` when neither complete
admin keys **nor** `PROVIDER_ENCRYPTION_KEY` are configured. Always run
`--check` after setting variables (§6).

### 3.4 Optional tuning (code defaults shown; override only deliberately)

`LOG_LEVEL=INFO`, `RESEARCH_POLL_INTERVAL=2`,
`RESEARCH_MAX_CONCURRENT_JOBS=1` (research tasks in parallel; itinerary jobs
are processed one at a time), `RESEARCH_LEASE_SECONDS=180`,
`RESEARCH_JOB_TIMEOUT_SECONDS=300`, `RESEARCH_MAX_ATTEMPTS=3`, the
`RESEARCH_BACKOFF_*` / `RESEARCH_RATE_LIMIT_MAX_WAIT_SECONDS` /
`RESEARCH_DAILY_QUOTA_MAX_WAIT_SECONDS` backoff knobs, the
`TAVILY_CACHE_TTL_SECONDS` / `TAVILY_CACHE_MAX_ENTRIES` in-process cache, and
the `CHECKPOINT_*` retention knobs. See `backend/.env.example` for the full
annotated list with defaults.

Also mirror `REDIS_URL` **only if** the API uses
`RATE_LIMIT_BACKEND=redis` (production validation requires it in that case);
the worker itself does not run HTTP rate limiting. Leave `RESEARCH_WORKER_ID`
unset: worker identity is generated per process (`hostname:pid:random`).

## 4. Worker lifecycle and restart behaviour

- **Start:** the process validates configuration, then starts the research
  worker loop, the itinerary worker loop, and hourly checkpoint pruning.
- **SIGTERM/SIGINT:** the process requests a stop — it stops claiming new
  jobs, lets in-flight jobs finish (their leases keep renewing during the
  drain; research jobs are bounded by `RESEARCH_JOB_TIMEOUT_SECONDS`,
  default 300s), then closes the database engine and exits. Vercel sends
  `SIGTERM` on rollouts/restarts and waits `terminationGracePeriodSeconds`
  (configured to 300s in `backend/vercel.toml`; the Vercel default is 30s)
  before terminating the instance, so keep that value >= any raised
  `RESEARCH_JOB_TIMEOUT_SECONDS`.
- **Hard kill (e.g. SIGKILL after a platform grace period):** a claimed job
  stays `PROCESSING` until its lease expires (by default 180s after the last
  renewal), then becomes claimable again by any worker. Attempts are counted
  at claim time, so repeated hard kills can exhaust a job's attempts, after
  which the existing reaper marks it failed. This recovery behaviour is
  unchanged from local/Render-era workers; no queue or schema changes were
  introduced for this deployment.
- **Restart/rollback:** redeploying the daemon (or rolling back to the
  previous deployment) restarts the process with the same semantics. Queued
  jobs live in PostgreSQL, so disabling the daemon pauses processing without
  losing work; the API keeps accepting jobs regardless.

## 5. Deployment verification

1. Deploy the project to **production** (daemons do not roll out to preview
   deployments during the beta) with the configuration in §1.
2. Open the daemon logs and confirm exactly one `worker` instance in `iad1`
   and both loops start, e.g.
   `Research worker … started` and `Itinerary worker … started`, with no
   `Missing required environment variables` runtime error.
3. Run the configuration check (§6) and confirm
   `Research worker configuration OK`.
4. Functional check: from the deployed frontend, start a research run (and,
   if convenient, an itinerary generation). Confirm in the daemon logs that
   the job is claimed (`Claimed research job …` / `Claimed itinerary job …`)
   and completes, and that the result appears in the app.
5. Confirm there is exactly **one** running instance before enabling any
   scaling discussion; multiple instances are safe for correctness
   (`SKIP LOCKED`) but multiply concurrency and provider load.

The worker exposes no HTTP port or `/health` endpoint — do not configure an
HTTP health check against it. `--check` validates configuration only; it does
not prove database connectivity, so step 4 (or the first poll/claim in the
logs) is the real readiness signal.

## 6. Running `--check` and `--run-once`

- `--check` is a one-off command, not the daemon command. Either run it
  locally with the daemon's environment available
  (`cd backend && uv run python -m planmytravel.worker.main --check`, taking
  care not to expose secret values), or temporarily add `"--check"` to the
  `command` array in `backend/vercel.toml`, deploy to production, read the
  logs/exit behaviour, then revert the array and redeploy. The same applies
  to testing the image locally: `docker build -t planmytravel-worker backend`
  followed by `docker run --env-file <env-file> planmytravel-worker`
  (`vercel dev` does not run daemons).
- `--run-once` (process at most one research + one itinerary job, prune
  checkpoints, exit) remains available for manual/maintenance runs. It is
  **not** the daemon command.

## 7. Troubleshooting

| Symptom | Likely cause / action |
| --- | --- |
| Exits immediately with `Missing required environment variables: …` | A §3.1/§3.2 variable is unset on the Vercel project. The message lists names only. |
| `--check` exits `1` | Neither complete admin AI+search keys nor `PROVIDER_ENCRYPTION_KEY` configured (§3.3). |
| Loops start but no jobs are claimed | Confirm `DATABASE_URL` points at the **same** Neon branch/database as the Render API, that an instance is actually running, and that jobs are being queued (check app state / `research_jobs` and `itinerary_generation_jobs` statuses in Neon). |
| Repeated database connection warnings | Use the pooled Neon URL with `sslmode=require`; check Neon branch health and that the direct (unpooled) URL was not pasted into `DATABASE_URL`. |
| Jobs fail with provider-not-configured messages | Admin keys missing, or (BYOK) the user's saved keys missing/undecryptable. See §3.3 and the `--check` output. |
| Job appears stuck after a restart/kill | Expected until lease expiry (`RESEARCH_LEASE_SECONDS`, default 180s) after the last renewal; then it is reclaimable. Repeated hard kills consume attempts and the reaper fails exhausted jobs. |
| Work is slower than expected after scaling discussion | Research concurrency is `RESEARCH_MAX_CONCURRENT_JOBS` **per instance** and itinerary processing is sequential per instance. Raise concurrency/settings deliberately rather than adding instances blindly. |

## 8. Known limitations

- **Single instance by design (initially).** One process, one itinerary job
  at a time; research concurrency is capped per instance.
- **Graceful drain is bounded by the configured SIGTERM grace period**
  (`terminationGracePeriodSeconds = 300`). If a job still has not finished
  when Vercel terminates the instance after that window (e.g. because
  `RESEARCH_JOB_TIMEOUT_SECONDS` was raised without raising the grace
  period), §4's lease-expiry recovery applies instead.
- **Daemons beta constraints** (per Vercel docs): production deployments
  only (no preview daemons), manually configured instance counts (no
  autoscaling), ephemeral local storage, Linux `amd64` images, default
  instance size 2 GiB memory / 1 vCPU with plan quotas on provisioned memory
  and active CPU. The worker keeps all state in Neon, so ephemeral storage
  is not a concern.
- **No HTTP readiness/health endpoint** (see §5).
- The image rebuilds when `backend/pyproject.toml`, `backend/uv.lock`, or
  `backend/src/` change; framework/application code and the worker share one
  lockfile, so worker-only deploys still rebuild the backend image. This does
  not affect the separately deployed Render API.

_Last reviewed: 2026-12-11_
