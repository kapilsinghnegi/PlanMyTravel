
# Backend Development Instructions

These instructions apply to everything inside backend/.

## 1. Python Environment

Use uv exclusively.

- Dependencies belong in pyproject.toml.
- Commit uv.lock.
- Use uv add to install dependencies.
- Use uv sync to synchronize environments.
- Use uv run to execute commands.
- Never manually edit uv.lock.
- Never use pip as the project dependency manager.
- Target Python 3.12+.

## 2. Backend Architecture

Use a modular layered architecture.

Responsibilities:

- api/: HTTP routes and request handling.
- core/: Configuration, security and application settings.
- db/: Database engine, sessions and base model.
- models/: SQLAlchemy ORM models.
- schemas/: Pydantic request and response schemas.
- repositories/: Database access.
- services/: Application business logic.
- ai/: LLM providers, agents and orchestration.
- prompts/: Versioned prompt templates.
- tests/: Automated tests.

Routes must not contain complex business logic.

Repositories must not contain AI orchestration.

AI agents must not directly manipulate database sessions.

Services coordinate application workflows.

## 3. Database

- PostgreSQL through Neon.
- SQLAlchemy 2.0.
- Async database operations using asyncpg.
- Alembic for migrations.
- Use DATABASE_URL for runtime connections.
- Use DIRECT_DATABASE_URL for migration connections.
- Require encrypted connections.
- Use transactions for multi-step writes.
- Avoid N+1 queries.
- Define relationships and indexes deliberately.

Never use create_all() as a replacement for Alembic migrations.

Never make destructive schema changes without reviewing their impact.

## 4. API Development

- Use versioned API routes.
- Use Pydantic v2.
- Return consistent response structures.
- Validate request inputs.
- Use appropriate HTTP status codes.
- Implement clear exception handling.
- Keep endpoints small and readable.
- Never expose internal exception details to users.

## 5. AI Integration

The initial LLM provider is Groq.

Model:
openai/gpt-oss-120b

Requirements:

- Read credentials from environment variables.
- Keep provider implementation isolated.
- Support provider timeouts and retry policies.
- Validate structured model responses.
- Keep prompts in separate files.
- Maintain conversation context.
- Handle malformed outputs.
- Do not trust model-generated authorization decisions.

Business rules must remain deterministic where possible.

## 6. Configuration

Use pydantic-settings for application configuration.

Validate required environment variables during startup.

Never commit .env.

Provide .env.example with documented variables.

Do not expose secrets in logs or error responses.

## 7. Code Quality

Use:
- Ruff for linting and formatting.
- Pytest for tests.
- Type hints for public functions.
- Async functions for asynchronous I/O.
- Small, focused modules.

Avoid unnecessary abstractions and generic frameworks.

## 8. Testing

Test:
- Services independently.
- API endpoints.
- Repository behavior.
- Database integration.
- AI provider integration.
- Error handling.

Mock external LLM calls in unit tests.

Use a separate test database or isolated Neon branch for integration tests.

Never run destructive tests against production data.

## 9. Execution Commands

Run the application:

uv run uvicorn <application_module>:app --reload --port 8000

Tests:

uv run pytest

Lint:

uv run ruff check .

Format:

uv run ruff format .

Synchronize dependencies:

uv sync
