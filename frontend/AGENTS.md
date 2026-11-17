# PlanMyTravel — AI Coding Instructions

## 1. Project overview

PlanMyTravel is a global AI-powered travel planning application.

Its purpose is to help users discover destinations, research attractions and travel options, create personalized day-wise itineraries, estimate budgets, and refine plans through conversation.

Tagline: Your journey. Thoughtfully planned.

The product should feel like a polished travel SaaS product and an expert travel consultant, not a generic chatbot.

## 2. Current product decisions

- Global destination coverage.
- Single destination with nearby day trips for the MVP.
- External booking links only. No booking or payment processing.
- Guest users can start planning without registering.
- Registered users will eventually have persistent trip history and saved conversations.
- No embedded interactive map. Use external Google Maps links.
- Destination discovery happens through conversation.
- Users can mark attractions as Must visit, Interested, or Exclude.
- Users can add custom attractions.
- The final itinerary is a separate, shareable page.
- Light theme is the default; dark theme is also supported.
- Workspace layout: three columns — navigation sidebar, central workspace, contextual panel.

## 3. Technology stack

Frontend:

- Next.js 16 with App Router
- React 19
- TypeScript
- Tailwind CSS 4
- shadcn/ui with the currently configured Base UI ecosystem
- Lucide React
- pnpm

Backend, planned:

- FastAPI
- Python
- LangGraph
- PostgreSQL
- Groq for LLM inference
- Tavily for web research
- Google Places API
- Ignav for flight research, subject to integration validation

Do not implement backend functionality unless explicitly requested by the task.

## 4. Engineering principles

- Inspect the existing repository before changing files.
- Preserve working functionality.
- Prefer small, reusable, feature-oriented components.
- Use TypeScript with explicit types.
- Avoid `any` unless there is a documented reason.
- Keep business logic separate from presentation.
- Keep API calls in service modules, not inside UI components.
- Use server components by default.
- Add `"use client"` only when client-side interaction is needed.
- Keep state as local as possible.
- Avoid unnecessary dependencies.
- Do not introduce architectural complexity without justification.
- Use semantic HTML and accessible controls.
- Handle loading, empty, error, and success states.
- Never claim an operation succeeded unless it actually did.
- Never hardcode API keys or secrets in frontend code.
- Do not fabricate research results, prices, or booking availability.

## 5. Design system

Visual direction: Modern SaaS.

- Deep navy: #172D3D
- Warm neutral backgrounds
- Sage green accent: approximately #397A67
- Clear typography and generous whitespace
- Subtle borders and shadows
- Rounded cards and controls
- Consistent spacing and responsive layouts

Use existing CSS variables and shared components where possible.

Do not introduce a completely different visual style for new screens.

## 6. Code quality

Before completing a task:

1. Run the relevant lint command.
2. Run TypeScript checks when applicable.
3. Run `pnpm build`.
4. Fix errors introduced by the changes.
5. Summarize changed files and important implementation decisions.
6. Report anything not tested or still incomplete.

Do not silently ignore existing failures. Distinguish pre-existing failures from newly introduced ones.

## 7. Working agreement

Implement only the feature requested in the current task.

Do not:

- Rewrite unrelated components.
- Replace the existing landing page.
- Add authentication unless requested.
- Add a database or backend integration unless requested.
- Add fake production functionality.
- Install packages without explaining why they are needed.

If requirements are ambiguous, inspect the codebase and ask for clarification rather than making major architectural assumptions.
