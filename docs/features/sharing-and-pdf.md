# Public Sharing & PDF Export

Both public read-only share pages and downloadable PDF travel briefs are generated from one backend snapshot assembler (`assemble_trip_snapshot` in `services/trip_snapshot.py`).

---

## Revocable Read-Only Share Links (`/shared/{token}`)

- **Authenticated Creation**: Registered users can create share links (`POST /api/v1/trips/{trip_id}/shares`) with an optional label and expiration (`expires_in_hours`). Plaintext tokens are returned once on creation and stored only as SHA-256 hashes.
- **Revocation**: Owners can list (`GET`) and immediately revoke (`DELETE` or `POST /revoke`) any share link, or create up to `SHARE_LINKS_MAX_PER_TRIP` links per trip.
- **Privacy Allowlisting**: Public reads (`GET /api/v1/shared-trips/{token}`) omit trip/user/guest IDs, `booking_reference`, private `user_notes`, API keys, and AI usage logs.
- **Read-Only UI**: `/shared/[token]` (`SharedTripView`) renders trip overview, budget analysis, selected/top hotels, day-wise itinerary, booking readiness/external links, practical info, inline `[n]` citation popovers, and a numbered `Sources` bibliography without any editing controls.

---

## Printable PDF Export (`GET /api/v1/trips/{trip_id}/export/pdf`)

- Rendered asynchronously on the backend via `fpdf2` (`services/pdf_export_service.py`) using discovered Unicode TTF fonts (or core fallback).
- Includes 7 structured sections:
  1. Trip Overview & Destination Scope
  2. Budget Summary & Multi-Currency Breakdown Table
  3. Accommodation Options & Booking Links
  4. Day-wise Itinerary & Transit Notes
  5. Booking Readiness & External Links
  6. Travel Notes, Practical Information & Pricing Disclaimer
  7. Research & Source Attribution (`[n]` numbered bibliography with clickable sanitized `http`/`https` links)
- Claims in Sections 2–5 display matching `[n]` inline markers (or `[Unverified]` for custom unsourced activities) pointing directly to Section 7.

_Last reviewed: 2026-12-08_
