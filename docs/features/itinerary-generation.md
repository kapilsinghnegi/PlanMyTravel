# Itinerary Generation, Geography & Versioning

Once research completes, PlanMyTravel builds day-wise itineraries asynchronously through `ItineraryWorker` and supports non-destructive editing, checkpoints, and AI-assisted revisions.

---

## Geographic Hierarchy & Specificity

`planning/geo/hierarchy.py` distinguishes `country`, `region`, `city`, `locality`, and `venue` scopes:
- Country-wide requests (such as `"Japan"`) are **not** silently anchored to an arbitrary city or outer suburb. Suggested cities from research require user confirmation (`confirmed_destinations`) or explicit `country_wide` scope.
- Coordinates are validated (`reject_null_island=True`) and preserved across research normalization, itinerary scheduling, day travel-time estimates, and shared snapshots.
- When coordinates are unavailable, transit notes explicitly indicate that route distance is unavailable rather than inventing travel times.

---

## Balanced Day Scheduling

- `DefaultItineraryGenerator` and `BalancedScheduleBuilder` pair must-visit attractions, nearby meals, and reasonable daily pacing.
- When a hotel is selected in accommodation options, daily departure/return anchors and nearby meal scoring orient around that stay's coordinates/zone.

---

## Linear Versioning, Checkpoints & AI Edit Proposals

- Edits to days or activities can be saved as named checkpoints, creating linear versions (`v1`, `v2`, ...) linked via `parent_version_id`.
- **AI Edit Proposals**: Users can ask AI to adjust a day or swap activities (`/itineraries/proposals`). Proposals compute a structured diff (`EditOperationSchema`), detect conflicts against manually edited fields (`manually_edited_fields`), estimate budget/transit deltas, and wait for explicit user approval, revision, or rejection.
- **Finalization**: Finalizing an itinerary locks the active published snapshot version until explicitly reopened (`POST /reopen`).

_Last reviewed: 2026-12-08_
