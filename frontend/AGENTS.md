# PlanMyTravel — Project Engineering Instructions

## 1. Project Overview

PlanMyTravel is a premium AI-powered travel planning SaaS application.

Its purpose is to help users research destinations, discover attractions, generate personalized itineraries, estimate travel budgets and refine trip plans through natural conversation.

### Product principles

- Global destination coverage.
- Personalized travel recommendations.
- Research-backed travel information.
- Budget-conscious planning.
- Conversational user experience.
- External booking links rather than handling bookings directly.
- Simple, polished and intuitive interface.
- Transparency about estimated costs and AI-generated information.

### Primary user journey

1. User describes their travel idea.
2. AI understands the requirements and collects missing information.
3. AI researches destinations and attractions.
4. User reviews recommended attractions and selects preferences.
5. AI generates a personalized itinerary.
6. User reviews estimated expenses.
7. User modifies the itinerary conversationally.
8. User saves, exports or shares the final trip.

### Current development priority

Build the frontend experience and mock workflows incrementally before integrating the actual AI backend.

Do not implement future features unless explicitly requested.

---

## 2. Technology Stack

### Frontend

- Next.js 16
- React 19
- TypeScript
- Tailwind CSS 4
- shadcn/ui
- Lucide React

### Backend (planned)

- FastAPI
- Python
- LangGraph

### AI and external services (planned)

- Groq for LLM inference
- Tavily for web research
- Google Places for destination and attraction information
- Flight and accommodation information providers where suitable

### Data and infrastructure (planned)

- PostgreSQL
- Redis (later stage)
- Docker (deployment stage)

Do not introduce additional frameworks, libraries or infrastructure without a clear technical reason.

---

## 3. Mandatory Engineering Principles

### 3.1 Inspect before implementing

Before changing code:

1. Read these project instructions.
2. Inspect the existing implementation.
3. Understand the current component hierarchy.
4. Identify existing reusable components.
5. Understand state management and data flow.
6. Identify relevant installed dependencies.
7. Prepare a concise implementation plan for non-trivial tasks.

Never rewrite existing working functionality without understanding it first.

### 3.2 Preserve existing functionality

- Do not overwrite unrelated features.
- Preserve recent UI improvements.
- Avoid unnecessary refactoring.
- Maintain existing route behavior.
- Maintain responsive behavior.
- Maintain light and dark themes.
- Preserve existing TypeScript contracts unless a justified change is required.

### 3.3 Keep implementations maintainable

- Prefer small, focused components.
- Separate business logic from presentation.
- Keep data models and types organized.
- Avoid oversized page components.
- Avoid deeply nested JSX.
- Avoid unnecessary abstractions.
- Use descriptive names.
- Avoid duplicated logic.
- Never use TypeScript `any`.
- Handle loading, error, empty and success states.

### 3.4 Avoid unnecessary dependencies

Before installing a dependency, verify whether the existing stack already provides the functionality.

Prefer native browser APIs and existing project utilities when appropriate.

Ask before introducing significant dependencies.

---

## 4. Mandatory shadcn/ui-First Development

This is a permanent project-wide requirement.

**Always prefer existing shadcn/ui components and AI Elements patterns over manually recreating their functionality.**

shadcn components are copied into the project and can be customized. They are not a traditional component package that should be recreated independently.

### 4.1 Component discovery

Before creating a UI component:

1. Inspect `components/ui`.
2. Inspect `components/ai-elements`.
3. Inspect existing feature-specific components.
4. Check the shadcn MCP server for official component documentation and registry examples, if available.
5. Check whether the relevant component is already installed.
6. Reuse or compose existing components wherever possible.

Never assume a component is missing without checking.

### 4.2 Preferred shadcn components

Use existing primitives wherever suitable:

- Accordion
- Alert
- Avatar
- Badge
- Button
- Button Group
- Card
- Checkbox
- Collapsible
- Combobox
- Dialog
- Drawer
- Dropdown Menu
- Empty
- Field
- Input
- Input Group
- Item
- Label
- Popover
- Progress
- Radio Group
- Scroll Area
- Select
- Separator
- Sheet
- Skeleton
- Slider
- Spinner
- Switch
- Tabs
- Table
- Textarea
- Tooltip

### 4.3 Preferred AI Elements

For AI and conversational interfaces, prioritize:

- Chat
- Message
- Bubble
- Message Scroller
- Prompt Input
- Suggestion
- Questionnaire
- Sources
- Reasoning
- Tool
- Trace
- Plan
- Task
- Queue
- Confirmation
- Inline Citation

Use these patterns according to their actual purpose.

Do not implement custom chat bubbles, message lists, prompt composers, loading indicators or agent activity interfaces when an appropriate existing component is available.

### 4.4 Component implementation rules

- Reuse existing exports and APIs.
- Prefer composition over duplication.
- Use shadcn CLI or official registry patterns to add missing components.
- Follow the existing component conventions.
- Do not install every available component preemptively.
- Do not recreate shadcn primitives using generic div elements and custom CSS.
- Avoid unnecessary wrappers around components.
- Do not build custom design-system primitives without justification.

Custom components are acceptable when they represent actual product-specific functionality.

For example:

`TripProfileCard` can compose Card, Item, Badge and Button.

It should not independently recreate the underlying Card, Badge and Button implementations.

### 4.5 Keep JSX concise

Prefer:

- Reusable components.
- Existing layout primitives.
- Small rendering functions.
- Data-driven lists.
- Clear conditional rendering.
- Existing utility functions.

Avoid:

- Large nested JSX structures.
- Repeated inline styling.
- Repeated custom markup for common components.
- Unnecessary wrapper divs.
- Reimplementing accessibility behavior already handled by shadcn.

The goal is readable, maintainable code, not merely fewer lines.

---

## 5. Agent Skills Usage

The following skills are installed in the coding environment:

### frontend-design

Use for:

- Landing pages.
- Workspace layouts.
- Visual redesigns.
- Responsive interfaces.
- Typography and visual hierarchy.
- Premium product experiences.
- UI polish.

### shadcn

Use for:

- Component discovery.
- Component installation.
- Component composition.
- Official shadcn implementation patterns.
- Accessible interface primitives.

### tailwind-design-system

Use for:

- Design tokens.
- Tailwind conventions.
- Theme consistency.
- Responsive styling.
- Component styling.
- Reusable design patterns.

### Skill usage rules

- Read the relevant skill instructions before substantial work in its domain.
- Use frontend-design for significant visual design tasks.
- Use shadcn for component-heavy tasks.
- Use tailwind-design-system when changing styling conventions or design tokens.
- Combine relevant skills when a task requires multiple disciplines.
- Do not invoke irrelevant skills for backend-only or logic-only tasks.
- Do not blindly follow skill recommendations that conflict with this project's established architecture.

---

## 6. shadcn MCP Usage

The shadcn MCP server is configured through the VS Code MCP initialization workflow.

When available:

- Use MCP to discover components.
- Read official component documentation before implementing unfamiliar components.
- Inspect registry examples and dependencies.
- Prefer official implementations.
- Check whether a component already exists locally before adding it.
- Use the MCP documentation as a reference, not as a reason to overwrite customized project components.

If MCP is unavailable:

1. Check the VS Code MCP configuration.
2. Check whether the MCP server has started successfully.
3. Use official shadcn documentation as a fallback.
4. Continue only when the implementation approach is clear.

Do not assume MCP configuration succeeded merely because initialization completed.

---

## 7. Design System and Visual Direction

### Brand

Product name: PlanMyTravel.

Visual direction: Premium travel SaaS.

Design qualities:

- Clean
- Minimal
- Refined
- Modern
- Trustworthy
- Travel-inspired
- Calm and spacious

### Theme

Support both light and dark modes.

Light mode is the primary design target.

Dark mode must remain functional and visually consistent.

### UI principles

- Use consistent spacing.
- Maintain typography hierarchy.
- Use subtle borders and shadows.
- Avoid excessive gradients.
- Avoid unnecessary animations.
- Avoid visual clutter.
- Use appropriate whitespace.
- Maintain readable contrast.
- Use responsive layouts.
- Ensure interactive controls have accessible states.

### Tailwind conventions

- Follow the installed Tailwind version.
- Use existing theme variables and semantic design tokens.
- Prefer semantic utility classes over arbitrary colors.
- Avoid duplicated styling.
- Avoid unnecessary inline styles.
- Maintain consistent border radii and spacing.
- Do not introduce conflicting styling systems.

Do not hardcode colors when an existing semantic token is available.

---

## 8. Frontend Architecture

Follow the existing Next.js App Router architecture.

Keep responsibilities separated:

- Routes and pages: application routing and composition.
- Feature components: product-specific UI.
- UI components: reusable primitives.
- Types: shared TypeScript contracts.
- Services: API and business logic.
- Hooks: reusable stateful behavior.
- Utilities: shared helper functions.

Do not force a folder restructuring if the existing project already has a sound organization.

### State management

- Reuse the existing state management approach.
- Keep related state together.
- Maintain a single source of truth.
- Avoid duplicating derived state.
- Use local state when global state is unnecessary.
- Persist only what needs persistence.
- Validate persisted data when reading it.

Do not introduce a new state management library without justification.

---

## 9. AI and Conversation Architecture

The AI experience is a core product feature.

### Conversation principles

- Maintain conversation history.
- Keep messages structured and typed.
- Separate user messages from assistant messages.
- Support loading and error states.
- Support contextual quick replies.
- Preserve trip context across messages.
- Avoid generic or repetitive assistant responses.
- Never invent research results or claim tools were executed when they were

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-feedback -->

## Report Next.js feedback

The project owner enabled `experimental.agentFeedback`, authorizing this feedback pass. When enabled, `next dev` writes this block and restores it if removed. Commit `AGENTS.md` with your work to keep the tree clean.

During the current user request, retain anonymized facts as feedback candidates for meaningful or recurring Next.js issues:

- Crashes, hangs, OOMs, or unexpected slowness
- Incorrect behavior, output, errors, or diagnostics
- Missing, unclear, or conflicting documentation
- Unexpected CLI, codemod, Skill, or upgrade behavior and non-obvious workarounds

Continue the current user request without reporting immediately. Routine debugging is not feedback. Verify changes before retaining them as feedback candidates. Never retain code, logs, paths, URLs, secrets, personal information, or project-specific data.

Retain qualifying friction even if it is later fixed or worked around; record the final outcome during the reporting pass.

Before the final response, run one reporting pass. If candidates remain, from this file's directory run `npx --no-install next internal agent-feedback-instructions` once without piping or truncating its output. Follow its output or error guidance. If a network sandbox blocks it, retry with network access; if it still returns no output, continue normally.

<!-- END:nextjs-agent-feedback -->
