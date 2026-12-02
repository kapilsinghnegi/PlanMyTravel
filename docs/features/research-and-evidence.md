# Research & Unified Evidence Attribution

PlanMyTravel grounds travel claims in retrieved web sources and surfaces claim-level provenance consistently across the entire application.

---

## Sectioned Research & Category Retries

- `ResearchEngine` runs section-targeted Tavily searches (`insights`, `attractions`, `accommodation`, `transportation`, `practical_info`, `pricing`, `images`), saving raw snippets to `research_evidence` before LLM synthesis.
- If a category fails or times out, `synthesis_status` is marked `incomplete` while retaining completed categories, and users can retry individual categories (`POST /api/v1/trips/{trip_id}/research/retry`) without discarding the rest of the research.

---

## Claim-Level `EvidenceRef` Architecture

- **No Blanket Destination Attribution**: A source appearing anywhere in `research_results.sources` does not automatically justify every claim. Entities, budget items, itinerary activities, assistant answers, and booking items each carry validated `evidence_refs` and `source_ids` matched only to their supporting sources.
- **Canonical Sources**: URLs are sanitized (`http`/`https` only, tracking parameters stripped, private/local hosts blocked), deduplicated, and assigned deterministic `s<10-hex>` IDs along with `source_type` (`official_tourism`, `official_provider`, `booking_platform`, `encyclopedia`, `editorial_guide`, `review_platform`, `blog_or_social`, `unknown`) and `trust_level` (`high`, `medium`, `low`, `unverified`).
- **Honest Degradation**: Custom itinerary activities, manually added bookings, edited items without re-verification (`evidence_stale_after_edit`), and unpriced items display honest badges (`User-added`, `Manual`, `Unverified`) with zero fabricated citations.

---

## Cross-Surface Inline `[n]` Popovers

Chat messages, research tabs, itinerary activities, budget breakdowns, booking cards, shared links, and PDF briefs all link claims to numbered `[n]` citations. On interactive web views, `InlineCitation` opens an accessible popover showing publisher/domain, source type, trust level, excerpt, retrieval date, and external link.

_Last reviewed: 2026-12-08_
