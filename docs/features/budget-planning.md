# Budget Planning & Multi-Currency FX

PlanMyTravel treats monetary accuracy conservatively so travellers never receive misleadingly low totals caused by missing currencies or dropped rates.

---

## Canonical Money & Price Extraction

- Prices extracted from research snippets preserve their original amount, ISO 4217 currency code (including symbols like `¥`, `₹`, `$`, `€`, `£`), and pricing basis (`per_person`, `per_room_per_night`, `per_room_per_booking`, `one_time`, `daily`).
- Accommodation totals use explicit `StayParameters` (`nights`, `rooms`, `travellers`) via `resolve_stay_parameters`, preventing nightly rates from being compared directly against total-trip budgets.

---

## Cached FX Conversion (`fx_service.py`)

- Cross-currency line items are converted to the trip's selected display currency using cached rates in PostgreSQL (`fx_rates`), refreshed from `FX_PROVIDER_BASE_URL` (`https://api.frankfurter.dev` by default) every `FX_CACHE_REFRESH_HOURS` (default 12h).
- Converted amounts preserve original amount, original currency, FX rate date, and conversion status (`not_needed`, `converted`, `stale`, `unavailable`).
- Rates older than `FX_STALE_MAX_AGE_DAYS` (default 5 days) trigger a `Stale FX` indicator.

---

## Conservative Budget Fit

- Totals split **verified** vs. **estimated** subtotals and list `missing_categories`, `unpriced_categories`, and `unconverted_categories`.
- Categories lacking FX conversion are displayed in their original currency and excluded from the converted total instead of guessing exchange rates.
- `budget_fit` evaluates conservatively (`within_budget`, `estimated_within_budget`, `near_budget`, `over_budget`, `incomplete_estimate`, `conversion_unavailable`, `stale_fx`, `insufficient_evidence`), never claiming a trip is strictly `within_budget` when core categories are unpriced or stale.

_Last reviewed: 2026-12-08_
