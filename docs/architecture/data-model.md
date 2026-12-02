# Data Model

PlanMyTravel stores persistent state in PostgreSQL (hosted on Neon) using SQLAlchemy 2.0 ORM models under `backend/src/planmytravel/models/`. All schema changes are managed exclusively through Alembic migrations in `backend/alembic/versions/` (current head: `j6d7e8f9a0b1`).

---

## Entity Overview

### Users, Sessions & Security
- **`users`** (`user.py`): Synced user profiles keyed by Neon auth subject ID (`id`), storing email/name metadata.
- **`guest_sessions`** (`security.py`): Tracks server-issued anonymous guest sessions, expiry (`GUEST_SESSION_EXPIRE_DAYS`), and claim status.
- **`provider_credentials`** (`provider_credential.py`): Per-user encrypted API keys (`provider` in `{groq, tavily}`, `encrypted_api_key`, `key_version`, masked preview, validation status/timestamps).
- **`rate_limit_entries`** (`security.py`): Fixed/sliding window counters per rate-limit scope when `RATE_LIMIT_BACKEND=postgres`.

### Trips & Conversation
- **`trips`** (`trip.py`): Root trip record owned by either `owner_user_id` or `guest_session_id`, storing `status` (`collecting`, `awaiting_confirmation`, `collecting_optional`, `confirmed`, `ready_for_research`), `lifecycle_status` (`active`, `completed`, `archived`), JSON `requirements`, JSON `attraction_selections`, and pointers to `head_itinerary_id`, `finalized_itinerary_id`, and `published_itinerary_id`.
- **`conversations`** (`conversation.py`): One-to-one or trip-scoped conversation container linking messages and LangGraph threads.
- **`messages`** (`message.py`): Ordered chat messages (`ordinal`, optional `client_message_id` idempotency key, `role`, `content`, and nullable `evidence_metadata` JSON for validated `sources` and `evidence_refs`).
- **`checkpoints` / `checkpoint_blobs` / `checkpoint_writes`** (`checkpoint.py`): LangGraph PostgreSQL checkpointer state tables.

### Destination Research & FX
- **`research_jobs`** (`research.py`): Durable job queue (`run_type`: `full` or `category_retry`, `status`, attempt counter, `lease_expires_at`, `next_run_at`, error details).
- **`research_evidence`** (`research.py`): Raw retrieved web snippets persisted *before* synthesis (`job_id`, `section`, `provider`, `title`, `url`, `domain`, `content`, `verification`, `confidence`, `retrieved_at`).
- **`research_results`** (`research.py`): Versioned active/historical research records storing structured `result` JSON, canonical `sources` JSON, `schema_version`, and `requirements_snapshot`.
- **`fx_rates`** (`fx_rate.py`): Cached currency conversion rates fetched from Frankfurter (`base_currency`, `quote_currency`, `rate`, `rate_date`, `fetched_at`).
- **`ai_usage_logs`** (`usage.py`): Internal operator telemetry recording provider, model, operation, token counts, estimated USD cost, and error category.

### Itineraries & Versioning
- **`itinerary_generation_jobs`** (`itinerary.py`): Async job queue for `ItineraryWorker`.
- **`itineraries`** (`itinerary.py`): Linear versioned itinerary plans (`version_number`, `status`: `draft`/`finalized`, `is_active`, `parent_version_id`, `generation_metadata` including budget analysis & `evidence_sources`).
- **`itinerary_days`** (`itinerary.py`): Day-level grouping (`day_number`, `date`, `title`, `notes`).
- **`itinerary_activities`** (`itinerary.py`): Individual scheduled attractions, meals, transit, or custom items (`order_index`, times, duration, location, `latitude`/`longitude`, `cost_amount`, `currency`, `source_evidence_ids`, `is_custom`, `is_manually_edited`, `manually_edited_fields`, `metadata_` holding claim-level `evidence_refs` and transit calculations).
- **`itinerary_edit_proposals`** (`itinerary.py`): Pending/approved/rejected AI edit diffs (`EditOperationSchema` lists, conflict flags, and impact summaries).

### Bookings & Sharing
- **`trip_bookings`** (`booking.py`): Synced or manual booking checklist items across 9 categories (`accommodation`, `flights`, `airport_transfers`, `rail_journeys`, `intercity_transport`, `local_transport`, `other_transport`, `attractions`, `experiences`) with booking status, freshness status (`verified`, `estimated`, `unavailable`, `stale`), external provider links, optional user `booking_reference`, and private `user_notes`.
- **`trip_share_links`** (`sharing.py`): Revocable share capability links storing `token_hash` (never plaintext tokens), optional `label`, `expires_at`, `revoked_at`, `last_accessed_at`, and `access_count`.

_Last reviewed: 2026-12-08_
