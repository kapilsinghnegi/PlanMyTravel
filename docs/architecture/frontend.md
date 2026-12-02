# Frontend Architecture

The frontend is built with Next.js 16 (App Router with `cacheComponents` and `partialPrefetching` enabled), React 19, TypeScript, Tailwind CSS 4, and shadcn/ui (backed by `@base-ui/react`).

---

## Route Structure (`frontend/app/`)

| Route | Purpose | Access |
| --- | --- | --- |
| `/` | Public editorial & SaaS landing page (`HeroSection`, product preview, destinations, how it works, features, evidence transparency, CTA, footer) | Public |
| `/login`, `/register`, `/forgot-password`, `/reset-password`, `/verify-email` | Authentication pages powered by Neon Managed Better Auth | Public |
| `/api/auth/[...path]` | Server-side Next.js route proxy forwarding auth requests to `NEON_AUTH_BASE_URL` | Server proxy |
| `/trips/new` | Launches a new trip session (picks up `sessionStorage['planmytravel:initial-prompt']` when started from the landing hero) | Guest or signed-in |
| `/my-trips` | Multi-trip dashboard (active, completed, archived trips) plus guest-trip preview/claim banner | Guest or signed-in |
| `/trips/[tripId]` & `/trips/[tripId]/[section]` | Main trip workspace with tabs: Assistant chat, Research, Attractions, Itinerary, Budget, Bookings | Trip owner / guest |
| `/settings/providers` | Per-user BYOK key management UI for Groq and Tavily | Signed-in only |
| `/shared/[token]` | Read-only shared trip view rendering the allowlisted snapshot and `[n]` source popovers | Public capability link |

---

## Key Frontend Modules (`frontend/`)

- **`components/ui/`**: Reusable shadcn/ui & AI Elements primitives (`button`, `card`, `badge`, `item`, `popover`, `dialog`, `accordion`, `alert`, `progress`, `toast`, `trace`, `suggestion`, etc.).
- **`components/landing/` & `components/layout/`**: Public homepage sections (`hero.tsx`, `product-preview.tsx`, `destination-showcase.tsx`, `how-it-works.tsx`, `features.tsx`, `evidence-trust.tsx`, `final-cta.tsx`) and shared `Navbar` / `Footer`.
- **`features/trip-creation/`**:
  - `types/`: Strongly typed API contracts (`api.ts`), domain profile & research types (`trip-profile.ts`), and itinerary types (`itinerary.ts`).
  - `services/`: HTTP API clients (`trip-api.ts`) including SSE streaming (`sendTripMessageStream`), guest cookie/CSRF handling, response mappers (`research-mapping.ts`, `trip-mapping.ts`, `itinerary-mapping.ts`), local cache (`trip-cache.ts`), and notifications.
  - `components/`: Workspace views (`trip-workspace.tsx`, `assistant-chat.tsx`, `chat-message.tsx`, `research-results.tsx`, `trip-sections.tsx`, `itinerary-view.tsx`, `booking-view.tsx`, `shared-trip-view.tsx`, `trip-share-dialog.tsx`, and unified `inline-citation.tsx`).
- **`lib/auth/`**: Client (`client.ts`) and server (`server.ts`) wrappers for `@neondatabase/auth`.

---

## Inline Citation & Evidence Rendering

Every research entity card, budget line, itinerary activity, assistant message citation marker (`[1]`, `[s<hex>]`), booking card, and shared trip item uses one shared component pair (`InlineCitation` / `EntityCitations` in `inline-citation.tsx`). Clicking `[n]` opens a Base UI `Popover` displaying source title, publisher/domain, `sourceType` and `trustLevel` badges, supporting excerpt, staleness/assumption notes, and sanitized `http`/`https` links.

---

## Styling & Design System

Global styles and CSS custom properties live in `frontend/app/globals.css`. Visual rules and tokens are documented in [`frontend/DESIGN.md`](../../frontend/DESIGN.md).

_Last reviewed: 2026-12-08_
