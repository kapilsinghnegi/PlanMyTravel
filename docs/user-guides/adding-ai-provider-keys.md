# Adding AI Provider Keys (BYOK)

Signed-in users can configure personal **Groq** and **Tavily** API keys at **`/settings/providers`** instead of relying on shared server keys (or when an instance is deployed in BYOK-only mode).

---

## Prerequisites

- An active signed-in account (`/login` or `/register`). Guest sessions cannot store API keys.
- A Groq API key (from Groq Console) for assistant chat, synthesis, and itinerary proposals.
- A Tavily API key (from Tavily) for live web research.

---

## Managing Keys at `/settings/providers`

1. Sign in and navigate to **Provider Settings** (`/settings/providers`).
2. Under **Groq** or **Tavily**, paste your API key and click **Save & Verify**.
   - PlanMyTravel verifies the key against the provider before saving (unless verification is skipped).
   - Once saved, the key is encrypted with AES-256-GCM; only a masked preview (last characters) is displayed.
3. Use **Validate** at any time to re-check a stored key, or **Remove** to delete it (reverting to server admin credentials if the server has them configured).

---

## Troubleshooting

- **Validation failed**: Double-check for accidental whitespace, expired tokens, or insufficient provider quota.
- **"Provider not configured" in chat/research**: Confirm both Groq and Tavily keys show `Ready` (either via your saved BYOK key or server fallback).

_Last reviewed: 2026-12-08_
