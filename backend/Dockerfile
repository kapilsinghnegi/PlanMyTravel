# PlanMyTravel worker daemon image (Vercel Daemon, Root Directory: backend).
# Runs the continuous worker: python -m planmytravel.worker.main
# The API remains deployed separately (Render); this image is worker-only.
# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

# Install uv from the official image, pinned to an explicit version for
# reproducible builds (verified against ghcr.io; bump deliberately).
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Install production dependencies from the committed lockfile first so this
# layer is cached until pyproject.toml/uv.lock change. --locked fails the
# build if the lockfile is out of date; --no-dev keeps pytest/ruff/etc. out.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

# Application source. README.md is required because pyproject.toml
# references it as the project readme during the uv_build project install.
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

# Run as a non-root user (the worker writes only to the database/logs).
RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app app \
    && chown -R app:app /app
USER app

# SIGTERM (the default stop signal) triggers the worker's graceful drain.
STOPSIGNAL SIGTERM

CMD ["python", "-m", "planmytravel.worker.main"]
