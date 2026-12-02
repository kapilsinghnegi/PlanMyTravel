# AI & Research Pipeline

PlanMyTravel separates conversational orchestration, web evidence retrieval, structured synthesis, and deterministic validation so model failures or hallucinations never corrupt stored trip state.

---

## 1. Conversational Assistant (LangGraph)

- Implemented under `backend/src/planmytravel/ai/graph/` (`state.py`, `nodes.py`, `workflow.py`, `checkpointer.py`) with prompts isolated in `backend/src/planmytravel/ai/prompts/`.
- Supports synchronous turns (`POST /messages`) and incremental SSE token/event streaming (`POST /messages/stream`).
- **Deterministic State Control**: The LLM extracts structured `RequirementUpdate` fields and drafts conversational guidance, while Python code deterministically checks completeness, applies edits, transitions `TripStatus`, enforces confirmation before research, and handles provider failures with fallback prompts.
- **Grounded Response Citations**: `compose_response_node` attaches `_compose_assistant_evidence` only when answering from persisted research/itinerary evidence, replacing or stripping any dangling `[99]` markers via `sanitize_message_citations`. Greetings and requirements collection attach zero fake citations.

---

## 2. LLM Routing & Provider Isolation

- Primary provider: **Groq** (`openai/gpt-oss-120b` by default via `GROQ_MODEL`).
- Optional fallback: Any **OpenAI-compatible** chat completions provider configured via `FALLBACK_LLM_PROVIDER`, `FALLBACK_LLM_API_KEY`, `FALLBACK_LLM_BASE_URL`, and `FALLBACK_LLM_MODEL`.
- `LLMRouter` (`ai/llm/router.py`) classifies failures (`rate_limit_rpm`, `rate_limit_rpd`, `rate_limit_tpm`, `rate_limit_tpd`, `auth`, `timeout`, `network`, `server`), respects cooldowns, falls back across configured providers, and logs operator usage metrics to `ai_usage_logs`.
- Credential resolution checks the trip owner's encrypted BYOK keys first, falling back to server admin credentials only when configured.

---

## 3. Web Research & Synthesis (`ai/research/`)

`ResearchEngine` executes sectioned web retrieval (`Tavily`) before any LLM synthesis runs:

1. **Query Planning & Cache**: Focused queries cover destination insights, attractions, local experiences, day trips, restaurants, accommodation, transport (flights/rail/transfers), practical info (visa only when nationality/citizenship context exists), and pricing. Bounded in-memory `SearchCache` avoids redundant Tavily calls (`TAVILY_CACHE_TTL_SECONDS`).
2. **Evidence Persistence**: Retrieved results are URL-normalized (`normalize_evidence_url`), deduplicated, assigned canonical `s<10-hex>` IDs, classified by `EvidenceSourceType` and `EvidenceTrustLevel`, and persisted to `research_evidence` **before** synthesis.
3. **Structured JSON-Schema Synthesis & Partial Recovery**: Synthesis prompts receive only confirmed trip requirements and persisted evidence snippets—never conversation history. Responses are validated strictly against `ResearchDraft`. If synthesis hits token truncation or category gaps, `ResearchEngine` merges partial category data and exposes retryable `category_statuses` (`insights`, `attractions`, `accommodation`, `transportation`, `practical_info`, `pricing`, `images`).
4. **Deterministic Post-Processing**:
   - **Geography** (`planning/geo/hierarchy.py`): Classifies scope (`country`, `region`, `city`, `locality`, `venue`), avoids auto-anchoring country trips to arbitrary suburbs, and sanitizes coordinates (`reject_null_island=True`).
   - **Money & FX** (`planning/budget.py`, `services/fx_service.py`): Extracts original currencies, converts via cached Frankfurter rates (`FX_STALE_MAX_AGE_DAYS=5`), preserves unconverted categories separately, and computes conservative `budget_fit`.
   - **Link & Venue Hygiene** (`planning/booking.py`, `ai/research/booking/`): Filters informational pages out of actionable `booking_links`, deduplicates hotel tiers, and anchors stay-based transit estimates.
   - **Claim-Level Evidence** (`planning/evidence.py`): Strips invented/dangling `source_id`s and builds verified/estimated/unavailable `EvidenceRef` entries per attraction, restaurant, hotel, route, transfer, and budget line item.

_Last reviewed: 2026-12-08_
