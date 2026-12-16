# Prototype input and event contract

HTTP ingestion: `POST /api/ingest`, JSON object, `Authorization: Bearer <APEX_INGEST_TOKEN>`. Only `monitor` or `sitl` modes accept external input. SITL mode requires `transport: "sitl"`; simulation mode rejects external telemetry. Each process uses its own database by default.

Primary MQTT: `skylink/drone/<drone_id>/telemetry`, `/detections`, `/video`. Decoded RF-via-broker input: `apex/radio/<drone_id>/telemetry`. IDs contain letters/numbers/underscore/hyphen, at most 64 characters. The broker subscriber takes the aircraft ID from the topic, not an untrusted payload ID. Retained packets are rejected. Recommended MQTT QoS: 1 for telemetry/events, 0 for display JPEGs.

After persisting or deduplicating a detection, the GCS publishes `skylink/drone/<drone_id>/receipts` with `{"event_id":"stable-event-id","persisted":true}` at QoS 1. The edge outbox waits for this application receipt. Repeated stable event IDs do not create duplicate findings. Broker authentication/ACLs must isolate aircraft topics for deployment; the local test broker allows anonymous loopback clients.

## Telemetry

```json
{"type":"telemetry","transport":"mqtt","drone_id":"apex-01","timestamp":1792828800.0,"lat":16.5064,"lon":80.6473,"altitude_m":45,"battery_pct":90,"voltage_v":24.2,"speed_mps":5,"heading_deg":120,"gps_sats":18,"gps_fix":3,"mode":"AUTO","armed":true}
```

Values above illustrate the schema, not a hardware measurement. Timestamp is capture UTC Unix seconds. Nonfinite/out-of-range coordinates, battery and speed are rejected. Older captures update receipt health for their path but cannot overwrite newer position state. Primary and RF arrival ages are independent; healthy means arrival age under five seconds. Displayed online state also requires capture age under ten seconds. Missing battery/GPS information is conservative and cannot qualify an aircraft as ready.

`altitude_m` is launch/home-relative altitude in metres. It is not a terrain model or radar AGL measurement. GPS fix 3 or greater is required for planning readiness. The prototype planner is bounded to 400 m²–2 km², 600 cells, one or more distinct ready aircraft, subject to the concurrent altitude envelope, cell size 10–100 m and speed 1–12 m/s. It provides static altitude layers and inside-boundary routes, not obstacle clearance.

## Detection

```json
{"type":"detection","transport":"radio","drone_id":"apex-01","id":"stable-event-id","timestamp":1792828800.0,"kind":"person","confidence":0.9,"sensor":"rgb"}
```

Classes: `person`, `survivor`, `fire`, `hazard`, `obstacle`. Confidence is 0–1. Detection state begins as `new`. A positioned event additionally requires both `lat` and `lon` and an explicit `uncertainty_m`; include `location_basis`. Without calibrated projection, omit both coordinates. Aircraft GPS is never implicitly used as victim GPS. A human note is required for review. Task assignment requires a confirmed, located detection. Dismissing a finding with an active task is rejected.

## Display frame

```json
{"type":"frame","drone_id":"apex-01","sensor":"rgb","timestamp":1792828800.0,"jpeg_base64":"..."}
```

Sensor is `rgb` or `thermal`; register the aircraft first. Timestamp must be within five seconds of arrival (one second future tolerance). Encoded limit 1.5 MB; JSON body limit 2 MB. The endpoint checks JPEG framing; it does not establish image authenticity. Only the latest frame is held in memory. `GET /api/drones/<id>/frame?sensor=rgb` returns 404 when no fresh frame exists. No claim of hardware latency is made.

## Operator API

- `GET /api/state`, `/api/health`; Socket.IO `state` initial message and periodic updates.
- `POST /api/missions`; `GET /api/missions/<id>`; `POST /api/missions/<id>/start` with the exact virtual preflight checklist.
- `POST /api/mission/action`: `pause`, `resume`, `return` (scenario only).
- `POST /api/simulation/fault`: aircraft ID, `path` (`mqtt`/`radio`), `enabled` boolean (scenario only).
- `POST /api/detections/<key>/review`: status and nonempty note.
- `POST /api/tasks`; `PATCH /api/tasks/<id>`: assigned → enroute → resolved, or assigned → resolved.
- `GET /api/export/geojson`, `/api/export/report.csv`, `/api/export/handover.json`.
- `GET /api/simulation/sitl-run`: recorded simulator report and tracks, read-only.

Planning and internal response records do not publish flight commands or send responder messages. All UI mutations are intended for a single local operator; production user authentication and permissions are outside this prototype.

## Scenario controls and recovery

`POST /api/simulation/command`: `target` is `ALL` or a registered aircraft ID. `command` accepts `arm`, `disarm`, `takeoff` (`altitude_m`), `land` (`landing_area_clear: true`), `rtl`, `set-mode` (`mode`), `rc-preview` (four PWM `channels`), `rc-release`, `servo-open` or `servo-close`. Commands return a receipt listing affected and skipped IDs. Disarm is ground-only; previews do not model RC flight or send hardware data. Monitor/SITL modes reject this route.

`POST /api/simulation/aircraft-event`: `drone_id`, `event` (`low-battery` or `unavailable`). Unavailability requires a nonempty `note` and `region_clear: true`. Missing telemetry alone is never confirmed loss. `POST /api/simulation/replan` retries blocked recovery after readiness changes. Both routes are scenario-only.

Mission creation additionally accepts `altitude_step_m` (5–20), `stagger_s` (1–30), and `end_action` (`RTL` or `LAND_AT_END`); land-at-end requires `landing_sites_clear: true`. The final layer must stay at or below the 120 m prototype ceiling. No fixed three- or ten-aircraft count: each selected ID must be ready, receive at least one cell and fit this envelope. Narrow grids can partition contiguous portions of serpentine cell order across more aircraft than columns.

The mission `recovery` record contains `revision`, `excluded_ids`, `awaiting_confirmation`, `blocked_reason`, `resume_after_clearance` and append-only `receipts`. Receipts identify every transferred pending cell and its previous/new owner; completed cells never transfer. Low-battery cells remain owned until the returning aircraft lands. No eligible recipient produces explicit `null` ownership and a held mission. Fault settings and recovery state persist. `completed` requires all cells searched; early withdrawal with unfinished cells ends as `aborted`.

Fleet registration is keyed by stable IDs, not array positions. The UI and ALL command scope use the current registry. The default scenario count is three; `APEX_SIM_DRONES` only seeds fresh simulation databases. Registry size is separate from concurrent mission capacity. There is no claim of unlimited throughput, shared-world collision avoidance or automatic aircraft launch on registration.


## Navigation exercise API (2.2)

`POST /api/simulation/navigation`: `drone_id`, boolean `enabled`, optional `profile` object with `wind_n_mps`/`wind_e_mps` (−5…5) and `imu_bias_mps2` (−0.5…0.5). Failure activation is simulation-only and requires a registered reachable assigned airborne aircraft, an active/held/returning mission, a valid current GPS fix and current-flight motion history. Ground/preflight bootstrap cannot activate it. Duplicate transitions and invalid profiles return validation errors. Restoring a previously injected outage is allowed after landing as well; it cannot re-arm or automatically resume anything.

Live `navigation` exposes `source`, `usable`, `error_bound_m`, `outage_s` and `reason`; a model source is never labelled GPS. `_navigation_truth` and bounded raw history are omitted from `/api/state`. `navigation_ready` tells the UI whether a GPS-backed current-flight history exists. After invalidation, `navigation_hold` blocks further untrusted automatic return/resume. A reviewed local simulated LAND remains available; completed landing can release cells through the existing recovery workflow.

Cells visited under fallback carry `position_basis: DEAD_RECKONING` and `position_error_bound_m`. `estimated_visit_count` and `coverage_basis` remain in the mission, including after GPS recovery and completion. These are simulated visits, not validated camera-footprint coverage.

`POST /api/navigation/replay`: recorded `aircraft` (1…3), `start_s` and `duration_s` (1…60). This read-only analysis route uses only fixed local original recordings. It does not accept arbitrary file paths. Later GPS is returned as a scoring reference, never propagated into the estimate. History-only estimates are not flight-usable. `GET /api/navigation/evidence` exposes recorded scenario/SITL report summaries, not raw high-rate sensor logs.

The MAVLink adapter distinguishes pre-origin no-fix bootstrap from loss after an established origin. Post-origin telemetry continues with `gps_fix: 0`, `position_source: autopilot-estimate`, optional N/E velocity and fresh `ekf_position_ok`. The GCS displays the autopilot estimate; it does not fuse a new physical position solution. Missing uncertainty is unknown, not zero. Timestamp ordering and mode isolation still apply.
