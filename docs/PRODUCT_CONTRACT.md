# ApexSentinel prototype contract

Operator job: plan a search boundary, inspect fleet/link health, monitor coverage, review candidate detections and hand actionable findings to responders.

First screen: a working incident console, not a landing page. Desktop 1440×900: the original 384 px scrollable SWARM sidebar, full satellite map and GPS HUD; simple black-and-white controls, compact typography and shared navigation. Satellite imagery retains its natural colour; aircraft IDs and status text distinguish states without colour dependence. Mobile 390×844: stacked panels and accessible navigation. System fonts and Lucide icons. No fabricated camera imagery or accuracy/flight claims.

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

## Fleet recovery increment

Operator job: preserve completed coverage after an aircraft leaves the search, see which pending cells moved, and prevent an uncertain missing aircraft from being treated as a confirmed loss.

Acceptance: confirmed unavailable aircraft releases only pending cells; ready airborne survivors receive unique assignments and inside-boundary routes, keep their altitude layers and retain a valid return trail. A low-battery scenario returns the affected unit before its cells are released. Both-link loss holds the scenario for operator clearance; restoration does not silently resume it. Insufficient recipients leaves explicit unassigned cells and a paused mission. Recovery receipts, exclusions and confirmation notes survive restart. A desktop/mobile Recovery workspace provides actionable state and simulation fault controls. Physical actuation remains disabled.

States: loading/reconnect unchanged; empty/no active mission explains how to create one; partial shows contact lost or one unit retired with remaining coverage; blocked explains missing recipients or clearance; success gives transferred-cell counts and receipt history; permission explains simulation-only controls. Preserve the original monochrome sidebar, navigation and satellite-map layout at 1440×900 and 390×844.

## Variable fleet acceptance

The showcase remains three aircraft. Registration, target scope, status, map markers, GPS rows, planning and recovery are driven by registered aircraft IDs. Larger fleets use a compact target selector and status search without changing the workspace layout. No fixed three- or ten-aircraft registry restriction. Concurrent altitude/geometry limits remain enforced, with a clear subset for each sortie and grounded standby aircraft; no automatic enrolment of newly registered aircraft into an airborne mission. Tests distinguish registry size, planned concurrency and genuine SITL aircraft count.


## In-flight GPS-loss increment

Keep the original monochrome sidebar and satellite map. Add Navigation lab in the same shell. Start/launch still requires GPS; fallback activation requires an assigned airborne aircraft and trusted current-flight GPS/motion history. Within a declared short error/time/boundary budget, motion-based estimated guidance can continue or finish a suitable short sortie. Source, uncertainty and estimated-cell provenance remain visible. Exhaustion prevents further untrusted navigation; restoring GPS does not silently resume a held mission. Old logs are replayable without feeding future GPS into the estimate. Genuine SITL records actual motion/attitude/throttle and separate scoring truth. Physical actuation, synthetic GPS injection and sustained VIO remain outside scope.
