
# PlanMyTravel — Project Instructions

## 1. Product Overview

PlanMyTravel is a global AI-powered travel planning application.

Its purpose is to help users plan trips through a conversational AI travel assistant.

Core features:
- Conversational trip creation.
- Adaptive trip requirements collection.
- Destination research.
- Attraction discovery.
- Personalized itineraries.
- Budget estimation.
- Travel recommendations.

Booking is handled through external booking links, not direct transactions.

The product prioritizes a polished, intuitive user experience.

## 2. Technology Stack

### Frontend
- Next.js
- React
- TypeScript
- Tailwind CSS
- shadcn/ui
- shadcn AI Elements

### Backend
- Python 3.12+
- FastAPI
- PostgreSQL
- Neon
- SQLAlchemy 2.0
- Alembic
- Pydantic v2
- uv for Python dependency management

### AI
- Groq API
- Model: openai/gpt-oss-120b

## 3. Architecture

- Next.js handles presentation and client-side interactions.
- FastAPI owns business logic and AI orchestration.
- PostgreSQL is the source of truth for persistent application data.
- Neon hosts PostgreSQL.
- Groq handles LLM inference.
- Frontend must communicate with AI through FastAPI.
- Never expose database credentials or AI API keys to the browser.

Keep the frontend and backend independently maintainable.

Do not duplicate business logic between frontend and backend.

## 4. General Development Rules

Before implementing anything:

1. Inspect the existing implementation.
2. Read relevant components and dependencies.
3. Understand existing types, data flow and state management.
4. Identify reusable components.
5. Implement the smallest maintainable solution.
6. Run relevant tests and checks.

Never rewrite working functionality unnecessarily.

Avoid:
- Unnecessary abstractions.
- Duplicate components.
- Giant components.
- Overengineering.
- Hardcoded AI responses.
- Fake data presented as real research.
- Unnecessary custom CSS.

Prefer readable, modular and strongly typed code.

## 5. Frontend Design Rules

Use the installed agent skills when relevant:

- frontend-design
- shadcn
- tailwind-design-system

Use existing shadcn/ui components wherever possible.

Before implementing a UI component:
- Check whether shadcn/ui already provides it.
- Check whether an existing project component can be reused.
- Prefer composition over recreating existing primitives.

Do not manually recreate:
- Dialogs
- Cards
- Buttons
- Inputs
- Forms
- Selects
- Tabs
- Accordions
- Tooltips
- Dropdowns
- Badges
- Other available shadcn primitives

Use shadcn AI Elements for conversational and agentic UI patterns when appropriate.

Keep custom components focused on product-specific behavior.

Do not generate unnecessary div-based UI when an existing shadcn component can accomplish the same task.

Follow the existing design system, spacing, colors and typography.

Do not redesign existing pages unless explicitly requested.

## 6. AI User Experience

The travel assistant should feel like a personal travel consultant.

Users interact with the assistant through conversation.

During requirements collection:
- Extract details from natural language.
- Ask relevant follow-up questions.
- Avoid asking for information already provided.
- Allow users to correct existing details.
- Summarize requirements conversationally.
- Ask for explicit confirmation before research.

After confirmation:
- Start research.
- Present useful travel recommendations.
- Keep internal agent execution details hidden from ordinary users.

Do not expose tool names, internal prompts or raw agent execution logs.

Trace is reserved for developer observability and debugging, not the normal user-facing travel experience.

Do not use separate confirmation dialogs or duplicate summary buttons when the conversational interface already handles confirmation.

Trip Details remains independently editable.

Research results should be presented as useful travel information, not as a list of internal AI operations.

## 7. Backend Rules

Follow backend/AGENTS.md for Python-specific conventions.

- Use uv exclusively for Python dependency management.
- Use async FastAPI endpoints where appropriate.
- Use SQLAlchemy 2.0.
- Use Alembic for database migrations.
- Use Pydantic for API contracts.
- Keep routes thin.
- Keep business logic in services.
- Keep database access in repositories.
- Keep LLM provider logic separate from application logic.
- Validate AI outputs before persisting them.
- Handle API failures and timeouts gracefully.

Never create database tables automatically in application startup in place of migrations.

## 8. Database Rules

PostgreSQL hosted on Neon is the persistent data source.

- Use DATABASE_URL for pooled application connections.
- Use DIRECT_DATABASE_URL for migration connections.
- Require SSL for Neon connections.
- Use Alembic for schema changes.
- Never commit credentials.
- Never perform destructive migrations without explicit review.
- Keep development and production database branches separate.

## 9. AI Engineering Rules

- Never hardcode assistant responses as production behavior.
- Use structured Pydantic schemas for AI outputs.
- Validate model output.
- Keep prompts separate from service implementation.
- Maintain conversation context.
- Handle retries and provider errors.
- Do not trust LLM output for authorization or security decisions.
- Never allow an LLM to independently determine whether a trip is authorized for confirmation.

## 10. Testing and Quality

Before declaring a task complete:

- Run relevant automated tests.
- Run TypeScript checks for frontend changes.
- Run Ruff for backend changes.
- Check database migrations.
- Verify integration behavior where applicable.

Never claim tests passed without actually running them.

## 11. Environment and Security

- Keep secrets in local environment files or deployment secret managers.
- Maintain .env.example files.
- Never print credentials in logs.
- Never expose private keys in frontend variables.
- Validate all external input.
- Enforce ownership checks on trip and conversation resources.

## 12. Scope Discipline

Implement only the requested task.

Do not prematurely implement:
- Destination research during backend foundation work.
- Itinerary generation during requirements collection work.
- Booking integrations without an explicit task.
- Unrequested UI redesigns.

Explain architectural decisions when they materially affect future development.
