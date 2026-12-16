# Real fleet mission testing

The monitor-mode GCS now has an opt-in signed hardware command channel. The boot agent uses one USB owner for telemetry, mission transfer and commands. Start performs normal ARM, GUIDED, takeoff, AUTO search, then the uploaded RTL item returns to the FC home and lands. No force-arm or FC parameter writes are implemented.

## Operator flow

1. Check **Drones connected** and each agent’s readiness/blockers. A live FC can be counted before a usable GPS fix; planning and launch still require GPS.
2. Define the actual search polygon in the existing mission planner. Review transit, terrain and landing/launch positions. The training boundary is not an actual operating site.
3. Select the saved mission in **Real fleet mission**, complete the physical review, then **Upload & verify mission**. This leaves aircraft disarmed and reads the mission back from each FC.
4. Enter the displayed launch confirmation, then **START MISSION · Launch fleet**. Each aircraft confirms takeoff and AUTO before the next launches, with at least the planned stagger.
5. Watch each agent’s stage, mode and altitude. HOLD uses LOITER, Resume uses AUTO, RTL requests return, and LAND requires explicit landing-area review. Outcomes are verified using FC acknowledgements and observed mode. A timeout means an uncertain outcome, not proof a command failed.

## FC readiness and current limits

- Fresh autopilot heartbeat, position, GPS 3D fix with at least 8 satellites, EKF absolute horizontal position and a configured battery monitor at 30% or higher.
- FC confirms on-ground and disarmed before upload/launch. Normal native arming checks apply; legacy ARMING_CHECK must be enabled, or newer ARMING_SKIPCHK must be zero.
- GCS system ID is 255 (SYSID_MYGCS or MAV_GCS_SYSID), and the native GCS link failsafe must be configured and enabled. The app reads these settings and does not change them.
- Preserve each FC’s validated native RTL altitude (RTL_ALT_M, or legacy RTL_ALT in centimetres). It may differ from the search layer. Upload requires a fresh, known value within the prototype envelope and launch rejects changes since upload. Non-intersecting horizontal return envelopes remain mandatory at every height. The user-selected launch/corridor minimum is 5 ft; this is unvalidated physical clearance, not a flight-safety recommendation.
- Initial test envelope: RTL end action, 3.3–196.9 ft relative altitude, 3.3–16.4 ft/s, at most 500 m from launch and at most 600 route waypoints per aircraft.
- Layered routes and staggered launch are planning aids. Obstacle avoidance, terrain following, dynamic inter-aircraft collision avoidance and physical fleet recovery/reallocation are not implemented in this hardware path. GPS/VIO fallback previously tested in simulation is not a new onboard navigation controller here.

## Command security and deployment

The laptop GCS now runs through Docker Compose. Paths under `.runtime` in this document mean `/app/.runtime` inside the persistent `apexsentinel-data` volume. Compose configures those paths and MQTT automatically. See [SETUP.md](../SETUP.md) for startup, bundle export and backups. Companion paths and boot services are unchanged.

The laptop key map is `.runtime/flight-keys.json` (0600). Each Pi receives only its own key in `/home/scout/apexsentinel/flight-key.json` (0600). Never include those files in a public submission. Commands and agent status are HMAC-signed, bound to drone ID and a fresh agent session, expire within seconds, and command IDs are durably recorded before execution. Retained commands are refused. The broker is bound to the laptop’s Tailscale address only.

GCS environment: `APEX_MODE=monitor`, `APEX_FLIGHT_CONTROL=1`, `APEX_FLIGHT_KEYS=/absolute/path/to/flight-keys.json`, and matching MQTT settings. Pi `edge.env`: `APEX_FLIGHT_CONTROL=1`, `APEX_FLIGHT_KEY_FILE=/home/scout/apexsentinel/flight-key.json`. Existing USB discovery selects `flight_agent.py` when enabled. Neither process starts a mission at boot or reconnect.

Authenticated GCS keepalives run through MQTT. After uplink loss, the agent stops its GCS heartbeat and the FC’s configured native GCS failsafe owns the response. RC takeover remains under FC control. Restarting the GCS/agent does not repeat queued launches.

## Evidence and boundaries

`scripts/test_flight_dispatch.py` exercises the real signed MQTT/API/agent path against two child-owned ArduCopter 4.7.2 instances, with normal arming checks and GCS failsafes enabled. It accepts no physical aircraft endpoint. The final report is in `qa/flight-dispatch/sitl-results.json`. It does not validate frame strength, propulsion, RF backup control, flight endurance or an actual outdoor fleet launch.

Primary protocol references: [MAVLink mission protocol](https://mavlink.io/en/services/mission.html), [MAVLink command protocol](https://mavlink.io/en/services/command.html), [ArduPilot Copter commands](https://ardupilot.org/dev/docs/copter-commands-in-guided-mode.html).

## Original full control sidebar (2026-11-08)

All original controls remain visible in their original order: ARM/DISA/LAND/RTL, Open/Close Servo, Set Indoor Mode, mode SET, four RC sliders with TEST SEND/RELEASE, takeoff altitude GO, Auto-Follow Map, Points/Area (Box), manual coordinates/Add WP, Upload Mission, Start Mission, Clear Mission (FC), Clear Points and KML import. Extra GCS pages remain available.

Points are explicit ordered routes, partitioned across the selected fleet. Area (Box) uses two diagonal corners to generate a search grid. KML Polygon, LineString and Point geometries are supported; GeoJSON Polygon, LineString and MultiPoint remain accepted. Point-route progress counts visited waypoints and makes no area-coverage claim. HEIGHT (FT) converts to relative metres for planning.

DISA and FC mission clear require a disarmed/on-ground state as applicable; no force-disarm is implemented. RC TEST SEND is a disarmed on-ground test with throttle 1000, readback verification and a two-second release. It is not an airborne web joystick. Indoor bench is implemented for props-off command/arming tests without FC parameter changes; autonomous indoor/VIO flight remains unavailable. Servo commands require explicitly configured APEX_SERVO_CHANNEL, APEX_SERVO_OPEN_PWM and APEX_SERVO_CLOSE_PWM on the Pi; no payload wiring is assumed.

The updated agent publishes supported actions. A GCS connected to an older agent disables newly unsupported actions and asks for an agent update instead of pretending to execute them. At completion on 2026-11-08, both physical Pis were offline, so new agent bundles were staged under the private .runtime/flight-deploy-scout-* directories. Keys in those bundles must remain private.

Validation: 88 unit/regression tests, production frontend build, browser checks without screenshots, and a two-aircraft ArduPilot SITL run exercising the restored controls. Results: qa/classic-controls/verification.json and qa/classic-controls/sitl-results.json. Servo ACKs in SITL do not validate a physical payload.
