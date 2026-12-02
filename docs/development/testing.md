# Testing & Quality Checks

Run these verified checks before submitting changes or deploying.

---

## Backend (`backend/`)

### Lint & Formatting (Ruff)
Configured in `backend/pyproject.toml` (`target-version = "py312"`, `line-length = 100`, rules `E`, `F`, `I`, `UP`, `B`, `ASYNC`, `RUF`):

```bash
cd backend
uv run ruff check .
uv run ruff format --check .
```

### Automated Tests (`pytest`)
Integration tests marked `integration` use isolated in-memory or test DB fixtures configured in `backend/tests/conftest.py`.

```bash
cd backend
uv run pytest tests/unit
uv run pytest tests/integration
```

Targeted evidence & reliability test suites:

```bash
uv run pytest tests/unit/test_evidence_foundation.py tests/unit/test_evidence_planning_assistant.py tests/unit/test_evidence_snapshot_pdf.py -v
```

---

## Frontend (`frontend/`)

Defined in `frontend/package.json`:

```bash
cd frontend

# TypeScript type-checking
npx tsc --noEmit

# Unit and component tests (Vitest)
npm run test

# ESLint
npm run lint

# Production build (Webpack)
npm run build -- --webpack
```

---

## Worker & App Smoke Checks

```bash
cd backend
uv run python -m planmytravel.worker.main --check
uv run alembic current
```

_Last reviewed: 2026-12-08_
