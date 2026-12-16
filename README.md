# ApexSentinel — Ground Control Prototype

A working local search-and-rescue console with a three-aircraft showcase and dynamic fleet registration, built from the supplied proposal and software. The current companion-computer target is **Arduino VENTUNO Q**, with **Skydroid C12** RGB/thermal inputs and a separate ArduPilot flight controller. CAD and presentation files were left aside.

Run from this folder:

```bash
./run.sh
```

Open **http://127.0.0.1:5050**. Requires Docker Engine and Docker Compose only. Node/npm build the frontend inside a build stage; Python dependencies live inside the GCS image. No host `node_modules`, virtual environment or generated frontend build is required. Use `./run.sh -d` for background operation and `docker compose down` to stop.

The current `.env` retains the hardware-monitoring configuration and existing fleet database. A fresh monitor has no seeded aircraft; devices register as they connect. For a **three-aircraft training scenario**, choose `APEX_MODE=simulation`, `APEX_DATABASE=simulation.db`, `APEX_FLIGHT_CONTROL=0` and `APEX_FLEET_ENROLLMENT=0` in `.env`, then recreate the services. Use **Flight replay** to inspect the genuine ArduPilot SITL recordings supplied with this prototype.

Persistent databases, credentials, enrollment certificates and companion bundles live in the **`apexsentinel-data` Docker volume**. Broker persistence uses `apexsentinel-mqtt-data`; tests use a separate `apexsentinel-test-data`. `docker compose down` preserves these volumes. Removing volumes deletes their data. Container initialization reuses existing keys. See [SETUP.md](SETUP.md) for configuration, container-only tests and backup commands.

Run `./scripts/test.sh` to build the test image and run tests entirely in Docker. Apply source changes with `docker compose up -d --build`. Dependency manifests stay in the source tree for subsequent builds.

## Working features

- Original SWARM layout: scrollable command sidebar, full satellite map and GPS HUD. Black-and-white controls, shared navigation and the same layout on every extra page. Esri satellite imagery and place labels load by default.
- Dynamic aircraft IDs and fleet registration; the showcase defaults to three. Larger fleets get a target selector and searchable status list; planning and recovery use the registered fleet.
- Click-to-draw, typed, KML Polygon or GeoJSON-imported search boundary, clipped metric grid, per-aircraft regions, planned routes, altitude layers and staggered launch settings. Concave routes stay inside the boundary; invalid or oversized plans are rejected.
- Saved mission drafts, readiness checks, virtual preflight review, hold/resume, return along visited waypoints and simulated landing. Restored ARM/DISARM/TAKEOFF/LAND/RTL and flight-mode controls operate only on the scenario; RC/servo controls are explicitly previews.
- Fleet recovery: confirmed unavailable aircraft release unfinished cells to eligible survivors; completed cells stay intact. Both-link loss holds search for clearance. Low battery returns the affected aircraft before handing over its cells. No recipient means explicit unassigned cells and a held mission. Early return records an aborted search when coverage is incomplete.
- Independent primary-IP and RF packet ages, stale-data indicators and simulation fault controls. The Connections page shows RF-only operation when primary packets stop.
- Human review notes, confidence and location uncertainty, confirmed-finding task assignment, en-route/resolved workflow, SQLite persistence and CSV/GeoJSON/JSON handover exports.
- Flight replay with play/pause, time scrubbing, recorded positions and altitude traces from three real ArduPilot SITL processes.
- Explicit hardware-input mode, authenticated HTTP ingestion, MQTT subscriptions and decoded RF serial/stdin ingestion. Legacy physical command endpoints return errors.
- Read-only MAVLink companion adapter; camera/file capture with optional local YOLO inference; separate RGB/thermal channels; durable detection outbox; stable event deduplication. MQTT detections stay queued until the GCS returns a persistence receipt. Display frames use a latest-frame queue and expire after five seconds.
- No basemap dependency for local mission geometry. The original online Esri satellite map is enabled by default and can be turned off in **Map layers**; no offline imagery download is implemented.

## Quick demonstration

1. Select an aircraft and inspect its telemetry or sensor status. No simulated photograph is presented as a real camera feed.
2. Open **Connections**, interrupt Sentinel 01's primary link, and wait six seconds. It becomes **RF-only**. Restore the link.
3. Open **Detections**, review a candidate, add a note, confirm it and assign a response team. Move the task through en route and resolved.
4. Create a mission using the training boundary, or import a Polygon GeoJSON. Generate and save the plan. Reopen it from the saved-draft selector.
5. Return the current virtual fleet before launching a different plan. Complete the six virtual preflight review items to enable launch.
6. Open **Flight replay** and play or scrub the actual SITL run. Download an incident handover from the Mission control footer.

## Architecture

```mermaid
flowchart LR
  FC[ArduPilot FC / MAVLink] --> T[VENTUNO Q telemetry adapter]
  C[C12 RGB and thermal inputs] --> P[Local capture + optional YOLO]
  P --> O[SQLite detection outbox]
  T --> M[MQTT over configured IP / Tailscale network]
  O --> M
  RF[Independent RF receiver / decoded JSONL] --> R[RF bridge]
  M --> G[Flask + Socket.IO GCS service]
  R --> G
  G --> D[(SQLite incident store)]
  G --> U[React / Leaflet operator console]
  G --> A[Detection persistence receipts]
  A --> O
```

Tailscale is configured outside the application; the program does not establish or verify a VPN. ArduPilot performs flight control. These Python adapters do not move flight control onto the VENTUNO Q MCU.

## Verification performed here — 24 October 2026

| Check | Observed result | Evidence |
|---|---|---|
| Backend/domain tests | 70 passed, including variable fleets, recovery and GPS-loss navigation | `qa/navigation/pytest.log` |
| Frontend production build | Successful | `qa/navigation/build.log` |
| Browser flows | Planning/draft reload, triage, task transitions, downloads, RF-only state, camera placeholder and modal keyboard flow passed | `qa/browser-results.json` |
| Current UI | Original monochrome shell, satellite tiles, seven consistent pages, keyboard dialog and restored controls passed at desktop/mobile sizes | `qa/recovery/browser-results.json`, `qa/recovery/monochrome-satellite-desktop.png` |
| Larger fleet | 12-aircraft target selection, filtering, command isolation and recovery UI passed | `qa/recovery/fleet-results.json` |
| Recovery SITL | One aircraft withdrew and landed; two survivors flew redistributed routes; 16/16 planned cell arrivals verified | `qa/recovery/sitl-results.json` |
| Actual ArduPilot simulation | Three independent ArduCopter 4.7.2 instances passed assigned-route upload, ordinary arming, takeoff, acknowledged pause/resume, mission RTL, landing and disarming | `qa/sitl-results.json` |
| Actual MQTT | Local broker delivery, QoS 1 duplicates, cross-path deduplication and RF-record fallback passed | `qa/mqtt-results.json` |
| Actual inference | YOLO11n found four person candidates in the official public sample image on this desktop CPU | `qa/perception-results.json` |
| Perception integration | Local sample video → capture/inference → authenticated ingestion → four persistent unlocated candidates and a fresh JPEG endpoint | `qa/perception-pipeline-results.json` |

The SITL peak relative altitudes were **20.42 / 25.46 / 30.51 m**. Landing error was **0.03 / 0.02 / 0.05 m in the simulator**. These are observations from one run, not physical accuracy guarantees. The first harness attempt is retained as `qa/sitl-first-attempt.json`: its mode-label assertion was corrected because a mission RTL command can execute inside AUTO.

## Scope and next integration work

This is a functional software prototype with genuine virtual-flight and inference evidence. The SITL vehicles use generic quad models in independent simulator worlds; they do not model the custom 750 mm frame, its mass/inertia, thrust, folding joints or inter-aircraft collisions. Grid partitioning and altitude layers are planning aids, not validated dynamic collision avoidance. Cell visitation is not proof of camera-footprint search coverage.

C12 connections, actual RF propagation, VENTUNO Q installation/accelerators, power/thermal performance and the custom aircraft remain untested. The supplied generic RGB model does not establish rescue, fire or thermal accuracy. Separate RGB/thermal ingestion is implemented; calibrated sensor fusion and a trained disaster model remain future work. GPS-denied VIO remains the final roadmap phase.

A moving C12 needs synchronized pose, calibrated optics/gimbal orientation and a terrain/range model for defensible victim coordinates. The adapter leaves such detections unlocated. Its optional homography helper is only for a surveyed **fixed camera and ground plane**. Located findings must include uncertainty; tasking requires a confirmed, located finding.

The GCS scenario freezes displayed movement when both reporting paths expire; that is a training behaviour, not a prediction of an aircraft's lost-link response. The local service has an ingest token and same-origin UI, but no multi-user authentication, roles or deployment-grade access controls. Keep it loopback-bound until those are implemented. The native Android app/APK and imported hardware-control scripts have not been rebuilt or validated by this work and are not launched by `run.sh`.

See [SETUP.md](SETUP.md), [protocol](docs/PROTOCOL.md), [test report](docs/TEST_REPORT.md) and [sources](docs/SOURCES.md).

## Fleet size and concurrency

Three aircraft are demonstration data, not a registry limit. New valid aircraft IDs register through authenticated telemetry and appear in the existing console. On a fresh scenario database, `APEX_SIM_DRONES` selects the seeded fleet size (default `3`); existing databases retain their fleet. Tests exercise 100 independently identified telemetry sources, 20 planned assignments, and a 12-aircraft scenario completing after three confirmed withdrawals. These tests do not establish unlimited capacity or large physical-swarm safety.

Concurrent missions retain the 120 m prototype planning ceiling, 5–20 m altitude spacing and 600-cell geometry bound. At the default 45 m / 5 m settings, 16 aircraft fit the altitude envelope. Larger registered fleets use an explicitly selected subset for a sortie; remaining scenario aircraft stay grounded. Quick grid generation selects a fitting subset and reports it; detailed planning lets the operator review every assignment. Additional aircraft are not automatically launched or inserted into an active route.


## In-flight GPS-loss workflow

**Navigation lab** adds motion-based estimated positioning after a GPS-valid mission has started. It can continue a brief outage and finish a suitable short remaining task within its declared error/time/boundary limits. It does not allow launch without GPS or send invented GPS to an aircraft. Estimated visits keep their provenance. GPS restoration requires explicit resume when a failure has already held the mission.

Genuine ArduPilot tests exercised a short outage with a turn/restoration, a short final-leg completion without GPS and a prolonged wind/outage failsafe. The latter drifted substantially and did not complete its search; this limitation is visible in the lab. Old flight logs can also be replayed as an explicitly limited history-only baseline. See [navigation workflow and evidence](docs/NAVIGATION.md) for the exact cases, measured errors, conditions and test commands.

The normal tick now batches persistence into one SQLite transaction and uses indexed assignment/cell lookups. Telemetry continues after loss of an established GPS fix, while marking the position as an autopilot estimate. The live showcase remains three aircraft and preserves the original monochrome layout and satellite map.

Box allocation, five-foot layer inputs, separation interlocks, independent telemetry and the restored no-parameter-change Indoor bench profile are documented in [BOX_SEARCH_AND_INDOOR_BENCH.md](docs/BOX_SEARCH_AND_INDOOR_BENCH.md).
