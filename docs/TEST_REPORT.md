# Verification report — 24 October 2026

The software was exercised locally on Linux x86_64 with Python 3.14.8 and Node 24.22.1. Evidence files are in `../qa/`. The report distinguishes tests of the software from evidence about the eventual aircraft.

## Automated and browser verification

**70 backend/domain tests passed** (`qa/navigation/pytest.log`). The previous 52-test result is retained in `qa/recovery-pytest.log`. The original 23-test evidence is retained in `qa/pytest.log`. They cover polygon validation, concave inside-boundary routes, grid area accounting, finite/range checks, malformed input, saved drafts, preflight gating, assigned-aircraft command scope, pause/resume/return, link expiry and recovery, out-of-order packets, cross-path event deduplication, detection review, task transitions, export protection, persistence across restart, frame freshness, mode isolation, disabled legacy flight endpoints, local outbox persistence/retry and MAVLink unit conversion/GPS bootstrap handling.

The production frontend builds successfully. Playwright used headless Chrome at **1440×900** and **390×844**. Actual UI flows created and reopened a mission draft, completed the preflight checklist, launched a virtual mission, held/resumed it, reviewed a finding, assigned and resolved a response task, downloaded CSV, injected primary-IP loss, observed RF-only state, restored the path, and inspected unavailable camera states. Native dialogs kept keyboard focus and closed with Escape. No horizontal page overflow or page JavaScript errors remained in the passing runs.

Separate network fixtures exercised initial loading and an unavailable API/reconnect state. An actual empty monitor-mode service showed no invented aircraft and disabled scenario flight controls. The flight replay loaded actual recorded data and supported play, pause and scrubbing. See `browser-results.json`, `state-results.json` and the matching screenshots. These are targeted functional/a11y observations, not a comprehensive assistive-technology or security audit.

`run.sh` was smoke-tested on a separate local port; the production build was then opened against the normal local service. Docker configuration is supplied but was not built here.

## Actual ArduPilot SITL

Source: official **ArduCopter 4.7.2** x86_64 binary, generic quad model, matching Copter-4.7.2 defaults, **4× simulator speed**. Firmware SHA-256:

`caed35e4cb796ec06cac40b09566a18251771486b1cbac5e2bf16b7a5ed5045d`

Three independent instances flew planner-generated assignments concurrently. The harness uploaded MAVLink mission items, used normal arming without force-arm or disabling arming checks, commanded Guided takeoff, entered AUTO, obtained pause/resume acknowledgements, observed the mission RTL command, and waited for automatic landing and disarming. Actual telemetry entered a separate token-authenticated SITL-mode GCS.

| Aircraft | Mission items | Packets recorded | Peak relative altitude | Pause drift | Landing error | Result |
|---|---:|---:|---:|---:|---:|---|
| SITL 1 | 10 | 86 | 20.42 m | 0.04 m | 0.03 m | Passed |
| SITL 2 | 6 | 81 | 25.46 m | 0.10 m | 0.02 m | Passed |
| SITL 3 | 6 | 85 | 30.51 m | 0.15 m | 0.05 m | Passed |

Evidence: `sitl-results.json`, three `sitl-track-*.json` recordings and simulator logs. The replay map omits position samples before GPS fix; raw records retain them. The first test attempt is preserved: it incorrectly required the flight-mode label to become RTL. ArduPilot executed the uploaded RTL mission command while retaining AUTO, completed return and disarmed. The corrected check requires observed RTL command execution plus successful landing/disarming and position tolerance; it did not bypass flight behaviour.

These are nominal generic-model tests. The instances do not share collision physics. They do not establish thrust margin, frame strength, a custom 750 mm flight model, wind tolerance, obstacle avoidance, GPS-denied behaviour, radio range or aircraft-level safety. Altitude layering and region allocation were exercised; a shared-world collision scenario and hardware dynamics remain separate work. The GCS training scenario's launch staggering was not a dedicated SITL assertion.

## Actual communication and perception integration

A real **AMQTT 0.12.1 TCP broker** on localhost carried primary MQTT telemetry and detection publications. The GCS registered the aircraft, persisted events, returned application receipts, and deduplicated repeated event IDs. After primary packet expiry, a fresh decoded RF telemetry fixture kept the aircraft online as RF-only. This validates message handling; the RF data was a decoded JSON fixture, not an over-the-air transmission or a Tailscale outage test.

Actual **YOLO11n inference** on the official public RGB `bus.jpg` sample produced four person candidates over the configured confidence threshold. The first measurement explicitly used the desktop CPU. No inference-speed claim is transferred to VENTUNO Q. A repeated-frame local MJPEG fixture then exercised capture, inference, authenticated HTTP ingestion, persistent GCS findings and the fresh JPEG display endpoint. All uncalibrated detections remained unlocated, preventing aircraft coordinates from being presented as survivor coordinates.

A durable SQLite outbox was tested across reopen and injected link failure/recovery. Inference and encoding execute separately from the upload worker. MQTT event removal requires a GCS persistence receipt; HTTP removal requires a successful ingest response. Display JPEGs are replaceable, bounded and expire, rather than becoming an ever-growing replay backlog.

The model sample is neither a rescue benchmark nor thermal data. C12 streams, sensor fusion, a disaster-specific model, camera-pose geolocation and board acceleration remain unvalidated. Existing C12/Android/legacy flight scripts are preserved as supplied and are not part of the verified startup path.

## Recovery, original layout and variable fleet increment

The current production build passed the original-control and recovery browser suite (`qa/recovery/browser-results.json`). All seven workspaces retain the 384 px sidebar, shared navigation, monochrome controls and selected-tab style. Satellite imagery tiles from the original Esri service loaded with labels/attribution. At 390×844, the shared header/navigation and stacked content have no horizontal document overflow. The mission modal retains keyboard focus and closes with Escape. Scenario disarm guards, RC preview/release, KML Polygon import, preflight gating, both-link hold, clearance-confirmed handover and battery withdrawal were exercised. Separate loading, error/reconnect, empty monitor and disabled-control checks passed in `qa/recovery/state-results.json`.

The added domain tests cover persistent contact-loss state, operator-held aircraft, blocked retry, concave recovery routes, land-at-end, aborted incomplete returns and guarded per-aircraft controls. Fleet tests seed 1/3/12/50 aircraft, register 100 independent monitor IDs with path-specific health, plan 20 assignments on a narrow grid and enforce the altitude ceiling. A 12-aircraft scenario retains completed cells after three confirmed losses and finishes/lands the nine survivors. These are software/model checks, not 100-aircraft physical flight evidence. The separate 12-aircraft browser results are in `qa/recovery/fleet-results.json`.

A further genuine ArduCopter 4.7.2 test (`scripts/test_recovery_sitl.py`) withdrew one aircraft via RTL and waited for landing. The same recovery planner redistributed eight pending cells. The two surviving autopilots uploaded and flew their new routes, then landed with simulated errors of 0.02/0.05 m. Recorded positions and `MISSION_ITEM_REACHED` messages verified **16/16 cell-centre arrivals**. This is confirmed withdrawal, not an airborne crash; cell-centre arrival is not calibrated sensor-footprint coverage. The first attempt's coarse position sampling only evidenced 14/16 centres despite completed flights; it is preserved as `qa/recovery/sitl-first-attempt.json`. The passing run samples at 0.1 s and also records actual autopilot arrival messages.

The simulator instances remain independent generic quads. None of these results validates the custom frame, dynamic inter-aircraft collision avoidance, real battery thresholds, real RF failure, GPS-denied VIO or physical autonomous reassignment. Hardware dispatch remains disabled.


## GPS-loss increment (2.2)

See [NAVIGATION.md](NAVIGATION.md) for the in-flight-only activation rules and exact experiment profiles. Seventy domain tests pass; eight deterministic scenario cases and nine old-log replays are recorded. Browser checks cover the existing shell, GPS-valid resume, in-flight fallback/continuation, budget exhaustion, explicit recovery, history replay and mobile layout. Tests also verify one normal-tick database commit and atomic rollback on serialization failure.

Three genuine owned ArduCopter experiments preserve onboard failsafes. The brief outage included an approximately 90° heading change, recovered GPS and completed the route; its maximum autopilot outage error was 0.943 m against simulator truth. A specifically short final-leg/nearby landing case completed without GPS with 2.297 m maximum autopilot outage error. A prolonged wind case acknowledged only two search waypoints and reached 39.311 m position drift before landing; completion is not claimed. The short completion assertions check simulator truth rather than relying on waypoint acknowledgements alone. These numbers are observed virtual-run results, not physical accuracy guarantees. Raw IMU/attitude/normalized-throttle and position records are under `qa/navigation/`.

Initial permanent-loss trials exposed large drift during recovery. Their records are retained, and the limited successful completion profile is explicitly documented. Throttle is not a measured thrust input, and sustained VIO/GPS-denied autonomy remains unimplemented. No synthetic GPS was injected, no physical vehicle was contacted and no arming/failsafe checks were disabled.
