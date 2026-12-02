# AI Providers & BYOK (Bring Your Own Key)

PlanMyTravel supports both server-configured (admin) provider credentials and per-user encrypted API keys (BYOK) for **Groq** and **Tavily**.

---

## Supported Providers

| Provider | Role | Config / Scope |
| --- | --- | --- |
| **Groq** (`groq`) | Conversational assistant, research synthesis, itinerary editing proposals (`GROQ_MODEL=openai/gpt-oss-120b`) | Admin `.env` (`GROQ_API_KEY`) and/or User BYOK (`/settings/providers`) |
| **OpenAI-Compatible Fallback** | Automatic failover when Groq hits quota/rate limits or downtime | Admin `.env` only (`FALLBACK_LLM_PROVIDER`, `FALLBACK_LLM_API_KEY`, `FALLBACK_LLM_BASE_URL`, `FALLBACK_LLM_MODEL`) |
| **Tavily Search** (`tavily`) | Real-time web search and snippet retrieval for destination research | Admin `.env` (`TAVILY_API_KEY`) and/or User BYOK (`/settings/providers`) |

---

## Credential Resolution Precedence

1. **Signed-in Users**: When a signed-in user sends messages, runs destination research, or generates itinerary edits, PlanMyTravel checks `provider_credentials` for an active decrypted BYOK key owned by that user (`credential_source="user"`).
2. **Admin Fallback**: If the user has not saved a personal key for a provider, the service falls back to server-configured admin credentials (`GROQ_API_KEY` or `TAVILY_API_KEY`, returning `credential_source="admin"`) when available.
3. **Guest Sessions**: Anonymous guest sessions cannot store BYOK keys; they rely on admin-configured credentials if enabled on the server.
4. **No Available Credentials**: If neither a user key nor an admin key exists, FastAPI starts safely and returns a clear actionable error directing the user to sign in and configure keys at `/settings/providers` (rather than crashing or silently returning fake AI output).

---

## Admin-Managed Fallback Behavior

- **BYOK vs. Fallback**: Admin fallback can be disabled entirely by leaving `GROQ_API_KEY` / `TAVILY_API_KEY` blank in `backend/.env` while configuring `PROVIDER_ENCRYPTION_KEY`, forcing signed-in users to supply their own keys.
- **LLM Quota Resilience**: When `FALLBACK_LLM_*` is configured alongside Groq, `LLMRouter` automatically fails over on provider errors or exhausted TPM/TPD limits while cooling down the failing provider (`RESEARCH_PROVIDER_COOLDOWN_SECONDS`).

---

## Key Security Summary

- Keys are encrypted using AES-256-GCM before storage in `provider_credentials` and masked (`gsk_...1234` / `tvly-...5678`) in API responses.
- Users can validate keys before saving (`PUT /api/v1/settings/providers/{provider}` with `verify=true`), test saved keys (`POST /validate`), or delete them at any time (`DELETE`).
- Keys are never written to logs, returned in plaintext after creation, or included in shared snapshots/PDFs.

_Last reviewed: 2026-12-08_
