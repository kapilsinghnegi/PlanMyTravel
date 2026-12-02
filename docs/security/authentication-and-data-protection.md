# Authentication & Data Protection

PlanMyTravel enforces strict authentication, ownership isolation, secret management, and snapshot allowlisting across frontend and backend boundaries.

---

## Authentication Modes

1. **Authenticated Users (Neon Managed Better Auth)**:
   - Sign-in, registration, password reset, and email verification run through `/api/auth/[...path]` proxied server-side by Next.js to `NEON_AUTH_BASE_URL`.
   - FastAPI verifies incoming `Authorization: Bearer <token>` JWTs against Neon's `JWKS_URL`, checking signature, `JWT_ISSUER`, `JWT_AUDIENCE`, and expiration (`core/auth.py`).
2. **Guest Sessions**:
   - Anonymous visitors receive a server-issued signed `HttpOnly` cookie (`pmt_guest`) paired with a readable CSRF cookie (`pmt_csrf`) validated on state-changing requests (`POST`, `PATCH`, `PUT`, `DELETE`).
   - Guest sessions are tracked in PostgreSQL (`guest_sessions`) with configurable expiry (`GUEST_SESSION_EXPIRE_DAYS=30`).
   - After signing in, users can preview and claim guest trips (`POST /api/v1/auth/claim-guest-trips`), transferring ownership to their authenticated account.

---

## Authorization & Ownership Checks

- Every trip, conversation message, research job, itinerary version, booking item, share-link management call, and PDF export enforces strict ownership matching either `trip.owner_user_id == user.id` or `trip.guest_session_id == identity.guest_session_id`.
- LLM outputs are never trusted to grant permissions, confirm trips (`TripStatus` transitions remain deterministic), or select destinations across ownership boundaries.

---

## BYOK Credential Encryption (`core/encryption.py`)

- User-supplied Groq and Tavily API keys are encrypted at rest with **AES-256-GCM** using a dedicated 32-byte `PROVIDER_ENCRYPTION_KEY` (kept separate from `SECRET_KEY`), authenticated against `(user_id, provider)`.
- Key rotation is supported cleanly via `PROVIDER_ENCRYPTION_KEY_VERSION` and `PROVIDER_ENCRYPTION_FALLBACK_KEYS`.
- Plaintext keys are never logged, cached in plaintext in browsers, or returned by `GET /api/v1/settings/providers`.

---

## Public Sharing Isolation & Snapshot Allowlisting

- Share links (`POST /api/v1/trips/{trip_id}/shares`) require a **registered authenticated account** (guests cannot mint public share links), support optional expiration and immediate revocation (`DELETE` / `POST /revoke`), and are capped per trip (`SHARE_LINKS_MAX_PER_TRIP=25`).
- Only a SHA-256 hash (`token_hash`) of the capability token is persisted in `trip_share_links`.
- Public reads (`GET /api/v1/shared-trips/{token}`) return `SharedTripResponse` built by `assemble_trip_snapshot` with `Cache-Control: no-store`. The snapshot **strictly excludes**:
  - `trip_id`, `owner_user_id`, `guest_session_id`, and internal database IDs
  - `booking_reference` and private `user_notes`
  - AI usage logs (`ai_usage_logs`), credentials, and LangGraph checkpoint internals
- All external URLs in citations, booking links, and PDF `/URI` annotations are validated against `http`/`https` schemes without embedded userinfo or local/private network hosts.

_Last reviewed: 2026-12-08_
