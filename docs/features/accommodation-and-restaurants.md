# Accommodation, Restaurants & Booking Readiness

PlanMyTravel separates planning research from booking execution: external providers handle reservations and live inventory, while PlanMyTravel keeps research options, budgets, and booking progress synchronized.

---

## Accommodation Tiers & Stay Selection

- Accommodation options are organized into **`Budget`**, **`Midrange`**, and **`Premium`** tiers (`AccommodationTierSummary`) showing nightly and stay-total ranges, verified/indicative/unavailable price status, and fit against the user's budget.
- Selecting a property (`PATCH /api/v1/trips/{trip_id}/research/selection`) updates stay totals in the budget breakdown, anchors itinerary day routes/meals, and sets `needs_review` flags if synced booking items become stale.

---

## Restaurant & Venue Hygiene

- Restaurant suggestions include cuisine, area/zone, meal suitability (`breakfast`, `lunch`, `dinner`), price tier, dietary tags, and affordability comparison against the trip budget rather than generic filler listings.

---

## Booking Link Classification & Readiness Checklist

- `planning/booking.py` inspects URLs so informational articles, blogs, or encyclopedia pages are categorized as `informational` and never presented as actionable `booking_links`.
- `BookingService` (`POST /api/v1/trips/{trip_id}/bookings/sync`) derives **only relevant** booking items from the active trip, research, and itinerary across 9 categories (`accommodation`, `flights`, `airport_transfers`, `rail_journeys`, `intercity_transport`, `local_transport`, `other_transport`, `attractions`, `experiences`).
- Users track personal progress (`pending`, `booked`, `skipped`, `not_required`), store private booking references/notes (excluded from public shares and PDFs), and monitor `BookingReadinessResponse` completion and price freshness (`verified`, `estimated`, `stale`, `unavailable`).

_Last reviewed: 2026-12-08_
