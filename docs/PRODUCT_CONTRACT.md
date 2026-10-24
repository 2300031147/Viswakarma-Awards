# ApexSentinel prototype contract

Operator job: plan a search boundary, inspect fleet/link health, monitor coverage, review candidate detections and hand actionable findings to responders.

First screen: a working incident console, not a landing page. Desktop 1440×900: restrained navy navigation, slate work surface, geographic map as primary workspace, amber attention states, cyan/green/amber fleet identity, compact typography. Mobile 390×844: stacked panels and accessible navigation. System fonts and Lucide icons. No fabricated camera imagery or accuracy/flight claims.

Working acceptance:
- React + Flask/Socket.IO live console. Seeded three-aircraft simulation clearly marked in UI.
- Server-side polygon validation, clipped grid partition, unique region ownership and routes within permitted geometry.
- Draft, preview and simulate mission; pause/resume/return. No physical flight dispatch in the prototype service.
- Independent IP/RF freshness, explicit stale/offline state, primary-link fault injection and recovery.
- Persisted candidate detections, human triage, responder tasks and audit history. Export GeoJSON and CSV.
- MQTT legacy telemetry and token-protected HTTP/RF ingestion share validation, ordering and detection deduplication.
- C12 video/inference edge adapter and read-only MAVLink telemetry adapter. No unverified thermal geolocation or automatic victim-coordinate claims.
- One-command local start, pinned dependencies, meaningful backend and browser tests, setup/limitations documentation.

States: loading (connection screen), empty (no matched detections / no hardware feed), error (specific API validation and reconnect status), partial (RF-only / stale sensor), success (plan/save/review/task receipt), permission (live ingest requires configured bearer token; hardware actuation unavailable).

Non-goals for this iteration: flight-certified control, hardware-tested autonomy, obstacle avoidance, GPS-denied VIO, automatic rescue decisions, native Android rebuild or cloud deployment. Existing mobile/C12/legacy source remains available.
