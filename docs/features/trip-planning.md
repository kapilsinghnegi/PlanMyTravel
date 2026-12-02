# Trip Planning & Conversational Intake

PlanMyTravel models trip planning as a structured, collaborative workflow rather than a one-shot prompt.

---

## Conversational Requirements Collection

When a trip starts (either via `/trips/new` or from the landing page prompt box), the AI assistant collects six essential fields in natural language:

1. **Destination** (country, region, or city)
2. **Duration** (days / nights)
3. **Travel dates** (exact dates, month/year, or flexible precision — missing exact dates are never invented)
4. **Departure location**
5. **Travellers** (and optional room count)
6. **Budget** (amount, currency, and `per person` or `total` scope — unknown scopes stay explicitly unassumed)

Optional preferences include **interests**, **travel style**, **accommodation preference**, and **special requirements**. Once essential fields are confirmed, optional preferences can be added or skipped so they never block research.

---

## Editable Trip Details & Multi-Trip Workspace

- **Independent Trip Details Panel**: Every collected field can be edited directly (`PATCH /api/v1/trips/{trip_id}/requirements`) without restarting the conversation.
- **Attraction Curation**: Users can mark researched attractions as `must_visit`, `selected`, or `excluded` (`PATCH /api/v1/trips/{trip_id}/research/attractions/selection`) before generating an itinerary.
- **Multi-Trip Lifecycle**: `/my-trips` organizes trips across `active`, `completed`, and `archived` states (`PATCH /api/v1/trips/{trip_id}/lifecycle`), supports deleting trips, and allows signed-in users to claim previous guest-session trips.

_Last reviewed: 2026-12-08_
