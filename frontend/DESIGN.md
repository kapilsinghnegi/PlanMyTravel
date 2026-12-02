# PlanMyTravel Design System (`frontend/DESIGN.md`)

**Design Direction:** *Travel editorial meets modern SaaS.*

PlanMyTravel balances the warmth and atmospheric calm of an independent travel journal with the precision, hierarchy, and trustworthiness of a structured planning tool. Every design choice preserves clarity, calm spacing, verifiable provenance, and full light/dark mode parity without altering the established workspace theme.

---

## 1. Product Personality

- **Calm & Considered**: Unhurried whitespace, generous line height, and restrained accent usage replace noisy booking-marketplace urgency.
- **Editorial Yet Practical**: Clean typographic hierarchy pairs evocative destination imagery with real structured artifacts—citations `[1]`, FX-aware budget tables, and balanced day schedules.
- **Honest & Transparent**: Clear visual distinction between verified facts, indicative estimates, and external booking links. No countdown timers, fabricated ratings, or fake scarcity badges.

---

## 2. Color Palette & Design Tokens

All core tokens are defined in [`app/globals.css`](app/globals.css) using perceptual `oklch` values so authenticated workspace routes and public marketing pages share one unified theme.

### Core Semantic Tokens

| Token | Light Mode (`oklch`) | Dark Mode (`oklch`) | Role |
| --- | --- | --- | --- |
| `--background` | `oklch(1 0 0)` | `oklch(0.2197 0.0246 241.65)` | Primary canvas background |
| `--surface` | `oklch(1 0 0)` | `oklch(0.2599 0.0278 238.43)` | Elevated card / prompt container fill |
| `--surface-muted` | `oklch(0.9809 0.0025 228.78)` | `oklch(0.2973 0.0327 233.49)` | Alternating editorial section band background |
| `--foreground` | `oklch(0.2869 0.0407 241.66)` | `oklch(0.9579 0.006 223.46)` | Primary coastal-navy body & display ink |
| `--primary` | `oklch(0.2869 0.0407 241.66)` | `oklch(0.9254 0.0149 218.05)` | High-emphasis CTA fill & active state |
| `--primary-foreground` | `oklch(0.985 0 0)` | `oklch(0.205 0 0)` | Text on primary CTA fill |
| `--accent` | `oklch(0.5309 0.0738 171.87)` | `oklch(0.742 0.0644 168.46)` | Coastal sage-teal brand mark, eyebrows, links, citation highlights |
| `--accent-soft` | `oklch(0.9563 0.0109 167.8)` | `oklch(0.3443 0.0343 181.12)` | Subtle sage pill/icon badge container |
| `--muted` / `--muted-foreground` | `oklch(0.97 0 0)` / `oklch(0.556 0 0)` | `oklch(0.269 0 0)` / `oklch(0.708 0 0)` | Secondary metadata, descriptions, inactive borders |
| `--border` | `oklch(0.9371 0.0067 233.64)` | `oklch(0.3709 0.0296 231.5)` | Hairline structural dividers (1px) |
| `--destructive` | `oklch(0.577 0.245 27.325)` | `oklch(0.704 0.191 22.216)` | Validation errors, over-budget indicators, stale review warnings |

> **Workspace Parity Rule:** Never override `--background`, `--primary`, `--accent`, or shadcn card/popover tokens globally when editing marketing sections. Keep all marketing enhancements additive using existing semantic tokens.

---

## 3. Typography

- **Font Family**: `Inter` loaded via `next/font/google` in [`app/layout.tsx`](app/layout.tsx) (`--font-sans`), with monospace reserved for `[n]` citation markers, dates, and code snippets.
- **Scale & Tracking**:
  - **Hero H1**: `text-4xl sm:text-5xl lg:text-6xl`, tight display tracking (`tracking-tighter`), line-height `1.08–1.12`.
  - **Section Titles (`.section-title`)**: `clamp(28px, 4vw, 42px)`, weight `650`, tight negative tracking (`-0.045em`).
  - **Eyebrows (`.eyebrow`)**: `11px` uppercase (`tracking-[0.13em]`, bold, `--accent`), paired with a minimal Lucide icon (`14–15px`).
  - **Body Copy**: `14px–16px` with generous leading (`leading-6` to `leading-7`) and max line measure (`max-w-2xl` / `max-w-155`).

---

## 4. Layout & Spacing

- **Container Shell (`.container-shell`)**: Centered container capped at `1200px` (`max-w-300`), `16px` mobile side gutters (`w-[calc(100%-32px)]`) expanding to `24px` (`md:w-[calc(100%-48px)]`).
- **Vertical Rhythm (`.section-spacing`)**: Alternating `--background` and `.section-muted` bands with `py-16 md:py-22` spacing so sections breathe clearly.
- **Grid Patterns**: Asymmetric `1.05fr / 0.95fr` split in the hero; `3`-column grids for steps and destinations; `2x2` or `4`-column grids for feature highlights.

---

## 5. Responsive Behavior

- **Mobile (`< 768px`)**: Single-column stacking, full-width primary CTAs, collapsible mobile drawer in `Navbar` (`aria-expanded`), zero horizontal overflow (`overflow-x-hidden` avoided where sticky needed, flex/grid items use `min-w-0`).
- **Tablet (`768px – 1023px`)**: `2`-column grids for features and previews; comfortable touch targets (`min 40px` height on interactive buttons).
- **Desktop (`>= 1024px`)**: Full multi-column grids, sticky translucent header (`backdrop-blur-xl`), balanced above-the-fold hero + visual anchor.

---

## 6. Photography & Image Treatment

- Photography sits inside rounded editorial containers (`rounded-2xl` / `rounded-[24px]`) with subtle bottom gradient overlays (`rgba(15, 31, 39, 0.35–0.55)`) when white captions or location tags overlay imagery.
- Prefer real `<img>` tags with descriptive `alt` text and `loading="lazy"` (or eager for hero LCP) over opaque background divs when possible, maintaining consistent aspect ratios (`aspect-[5/4]`, `aspect-[4/3]`) and crisp fallback backgrounds (`bg-muted`).
- **Workspace Research Images**: Rendered via `EntityImage` with Wikimedia/source attribution and safe Google Images search fallback.

---

## 7. Components: Buttons, Cards, Forms & Navigation

Reuse `components/ui/` shadcn primitives (`Button`, `Card`, `Badge`, `Input`, `Textarea`, `Item`, `Popover`, `Dialog`, `Accordion`, `Alert`) wherever applicable:

- **Primary Action (`.button-primary`)**: Rounded pill (`rounded-full`), `--primary` background, `--primary-foreground` text, crisp hover lift (`-translate-y-px`), visible focus ring (`focus-visible:outline-2 focus-visible:ring-ring`).
- **Secondary / Outline (`.button-secondary`, `Button variant="outline"`)**: `1px` `--border`, subtle hover fill.
- **Editorial Cards (`.prompt-card`, `.feature-card`, shadcn `Card`)**: `1px` `--border`, `--surface` fill, soft diffused coastal shadow (`rgba(23, 45, 61, 0.06–0.12)`).
- **Inline Citations (`InlineCitation`)**: Monospace `[1]` pill (`bg-primary/10 text-primary`) opening an accessible Base UI `Popover` with publisher, trust badge, excerpt, and sanitized external link.
- **Navigation (`Navbar`)**: Sticky `72px` (`h-18`) header with brand mark, 3–4 anchor links, theme switcher, Sign in / My Trips link, and `Start planning` CTA.

---

## 8. Motion & Interaction

- Keep transitions crisp (`150ms–300ms`) on transform, color, and box-shadow only.
- Honor `@media (prefers-reduced-motion: reduce)` (already enforced in `globals.css`) so animations collapse cleanly for motion-sensitive users.
- Interactive elements always show tactile cursor and focus states (`focus-visible` outlines never stripped).

---

## 9. Landing Page Structure

The public homepage (`/`) follows a clear narrative arc:

1. **Navigation (`Navbar`)**: Brand identity, anchor links (`How it works`, `Explore`, `Features`, `Research & Trust`), theme toggle, `Sign in` / `My Trips`, `Start planning`.
2. **Hero (`HeroSection`)**: Value proposition ("Travel more. Plan smarter."), conversational prompt intake routing to `/trips/new`, editorial photography, and clear distinction from booking marketplaces.
3. **Interactive Product Preview (`ProductPreview`)**: Genuine PlanMyTravel workspace preview built with real UI primitives (`InlineCitation` popovers, FX budget breakdown, day-wise itinerary block, and booking checklist card) so visitors see how research turns into structured plans.
4. **Destination Inspiration (`DestinationShowcase`)**: Curated starter cards that prefill the trip prompt or launch `/trips/new`.
5. **How It Works (`HowItWorks`)**: 3 clear stages from conversational intake → source-backed research → itinerary, budget & booking readiness.
6. **Core Capabilities (`FeatureSection`)**: Attraction curation, geographic hierarchy & itineraries, multi-currency FX budgets, and full editability/BYOK.
7. **Research & Evidence Transparency (`EvidenceTrustSection`)**: Explains `[n]` source attribution, verified vs. estimated pricing, external booking links vs. informational links, and revocable sharing/PDF export.
8. **Final CTA (`FinalCtaSection`)**: Direct prompt/launch entry into `/trips/new` plus links to `/login` or `/settings/providers` (BYOK).
9. **Footer (`Footer`)**: Concise navigation to real routes (`/trips/new`, `/my-trips`, `/login`, `/register`, `/settings/providers`) and truthful planning disclaimer.

---

## 10. Content Tone & Design Anti-Patterns

### Content Tone
- Clear, grounded, and helpful—like a well-traveled human advisor.
- Always distinguish **research estimates** from **live provider quotes**, and **planning** from **direct booking**.

### Anti-Patterns (Avoid)
- **No fabricated social proof**: No invented user counts, fake star ratings, or synthetic testimonials.
- **No booking-site dark patterns**: No fake "Only 2 rooms left!" urgency, guaranteed savings claims, or instant-checkout promises.
- **No ungrounded AI hype**: Show how PlanMyTravel cites real sources and admits when prices are unavailable instead of claiming "100% accurate AI."
- **No dead links**: Every link on marketing pages must resolve to a valid anchor (`#...`) or existing Next.js route.

---

## 11. Implementation Instructions for Coding Agents

1. Inspect `app/globals.css` and `components/ui/` before adding new classes or primitives.
2. Reuse shadcn/ui and existing `InlineCitation` / `Badge` / `Card` components instead of rebuilding custom primitives.
3. Keep landing page components under `components/landing/` and `components/layout/` modular, static/server-rendered where possible, and free of private backend assumptions.
4. Test all changes across mobile (`375px`), tablet (`768px`), and desktop (`1280px`) viewports, plus light and dark themes.
5. Verify `npx tsc --noEmit`, `npm run test`, `npm run lint`, and `npm run build -- --webpack` pass after every UI change.

_Last reviewed: 2026-12-08_
