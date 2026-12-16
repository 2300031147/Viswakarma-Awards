# Box search and Indoor bench

Keep the original monochrome sidebar and satellite map. All laptop builds and tests run in Docker.

## Draw and allocate

1. Choose **Box**, **Polygon** or **Freehand**. Box uses a drag or two diagonal corners; Polygon adds each clicked corner and closes with **Finish outline**; Freehand traces a mouse stroke and simplifies it to at most 64 reviewable vertices. Concave simple polygons work. Crossed edges and holes are rejected.

Automatic grid density adapts the planning grid to the area and fleet size. Switch it off to enter cell spacing in feet. Edge cells are clipped to the reviewed outline, never expanded to a bounding rectangle. Camera footprint and overlap still need validation; automatic planning density is not a calibrated sensor-coverage guarantee.
2. Leave **Use all connected drones** enabled. **Auto-allocate** snapshots the connected FC fleet from the server, including aircraft waiting for a GPS fix. It does not invent a three-drone fleet or silently remove unready aircraft.
3. Review the displayed cells, per-aircraft routes, heights and launch delays. Sector order follows known launch-site locations to reduce crossing transit paths; contiguous sweeps balance cell counts.
4. Obtain real navigation/readiness, review launch/transit/landing sites, complete the physical checks, then **Upload Mission**. All FC mission items are read back and verified while disarmed.
5. **Start all N drones** opens the existing launch confirmation. The confirmed request launches the allocated fleet with staggered, acknowledged ARM → GUIDED → TAKEOFF → AUTO sequences. Each FC completes its uploaded RTL return and landing.

Joining or departing aircraft invalidate an automatic allocation. Regenerate it before upload or launch. A draft preview can be made without GPS; an actual launch cannot. Fleets exceeding the selected altitude envelope or cell count are rejected with an explanation rather than silently truncated. This prototype's physical envelope remains 3.3–196.9 ft relative altitude, up to 16.4 ft/s and 1640 ft from launch.

## Separation

Current prototype policy: editable 5 ft base and 5 ft between search layers, with separate spatial sectors and launch-site-aware allocation. Intersecting horizontal launch/search/direct-RTL envelopes are rejected at every height. The user-selected horizontal minimum is 5 ft; neither this nor GPS altitude layers is validated downwash clearance. Native FC RTL height is preserved independently of search layers, checked for fresh known configuration, recorded on upload and checked again before launch. The application does not rewrite that FC setting.

During an active hardware mission, signed position/velocity and absolute altitude telemetry feed a five-second conflict prediction. A predicted encounter within 32.8 ft horizontally and 16.4 ft vertically cancels remaining launches, marks the mission paused and requests native LOITER holds for the fresh, located airborne fleet. The conflict is latched to avoid repeated mode commands. Resume is rejected until the conflict clears. Hold acknowledgement failures are surfaced; stale or invalid positions are not treated as collision-free observations.

These are conservative interlocks, not obstacle avoidance or a guarantee of physical collision prevention. Navigation error, wind, unavailable links, obstacles, launch/return corridors and terrain require field validation and native FC failsafes. The GPS-based search path does not provide autonomous indoor search.

## Indoor bench (current: 2026-12-01)

Select **Indoor ON**, choose **GPS/RC bypass · props off only**, confirm all propellers removed and an operator beside grounded hardware, then confirm ON. This requests ALT_HOLD and applies a narrowly scoped FC profile. It does not arm the aircraft. The default profile bypasses GPS lock/configuration and RC prearm requirements, disables the RC-loss failsafe for this bench session and enables the centred-transmitter interpretation. Battery, board voltage, IMU, compass, parameter, logging and physical safety-switch checks remain enabled. No force-arm, RC override, motor-speed command, takeoff or mission start is part of profile activation.

The FC changes are limited to `ARMING_SKIPCHK` = GPS/RC/GPS-config bits only, `FS_THR_ENABLE` = 0 and `PILOT_THR_BHV` with its centred-transmitter bit set. This profile requires firmware exposing ARMING_SKIPCHK; unsupported firmware is rejected, not guessed. Original values are read freshly and stored in a mode-0600, fsynced journal keyed to the FC's unique hardware identity before any write. Every change is acknowledged and read back. Partial failure rolls back or retains a pending restoration journal. Indoor OFF, GCS-link loss while disarmed and agent recovery restore the exact originals. If the USB/phone loses power, restoration cannot happen until that same FC reconnects. A pending journal blocks outdoor readiness. No safety-switch, battery-failsafe or native disarm-delay parameter is changed.

**BENCH ARM** sends a normal native arm after explicit props-off confirmation. There is **no fixed ten-second app disarm timer**. Use **DISA** to stop. Authenticated GCS keepalive loss or invalid bench conditions requests normal disarm only with fresh on-ground confirmation; no forced airborne disarm is sent. The FC's own automatic disarm rules remain unchanged and can still disarm it. After a crash/restart with a pending journal, the agent verifies the original FC identity and ground state, requests normal disarm if necessary, then restores the original values. Reconnecting a different FC does not receive the old settings or a recovery disarm.

A low-battery/voltage failsafe or hardware safety switch can still prevent arming. Indoor bench is not indoor flight, VIO, position hold or a way to clear battery problems. Upload, takeoff, launch, autonomous flight and outdoor readiness remain blocked while the profile is active. Exit while disarmed before preparing a search mission.

The previous low-throttle and spring-centred profiles remain available for receiver-connected bench tests without FC parameter changes. The legacy timed API remains for existing validation scripts; the operator UI uses the explicit untimed bench-arm action.

API: `POST /api/hardware/indoor` with `{ "enabled": true, "target": "ALL", "props_removed": true, "bench_rc_profile": "gps-rc-bench" }`; `POST /api/hardware/action` with `{ "action": "bench-arm", "target": "ALL", "props_removed": true }`; ordinary `disarm` then Indoor OFF restore the original profile. State reports `bench_active`, `bench_restore_pending` and per-aircraft blockers.

## Independent instruments

Battery percentage, voltage/current, heading, attitude, GPS fix/satellites and RC data are published separately from usable map coordinates. Missing GPS no longer suppresses battery readings. Unavailable or stale sensor fields remain unknown; zero coordinates are not fabricated as a valid map position. Battery percentages require a configured battery monitor on the FC.

Validation on 2026-11-10: 121 Python regressions; a headless drag-box/auto-allocation/start test with 12 simulated aircraft and 5 ft increments; two actual ArduCopter SITLs completed the Indoor bench cycle and a 5 ft / 10 ft mission with native ACK/readback, RTL and landing. These are virtual flight results, not physical collision-clearance certification.

Indoor UI status is explicit: **Indoor ON / Indoor OFF** and per-aircraft bench blockers. Current RC throttle, mapping, receiver health and a running local disarm countdown are displayed separately from outdoor GPS readiness. An inappropriate actual throttle disables ARM TEST; the app does not override the transmitter. ALT_HOLD controls altitude, not horizontal position, and this profile never authorizes indoor flight. Battery, estimator, safety-switch and all other native FC checks still apply: a centred RC fix cannot clear a separate low-voltage failsafe.

The UI calls `POST /api/hardware/indoor` with JSON `{ "enabled": true, "target": "ALL", "props_removed": true, "bench_rc_profile": "spring-centred" }` for ON and `{ "enabled": false, "target": "ALL" }` for OFF. The backend sends signed `indoor-mode` / `outdoor-mode` commands; per-agent `indoor_bench` and `bench_blockers` are the acknowledged state.

Firmware references: [ArduCopter 4.7.2 arming checks](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/ArduCopter/AP_Arming_Copter.cpp), [pilot climb-rate calculation](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/ArduCopter/Attitude.cpp), [RC RANGE and midpoint calculation](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/libraries/RC_Channel/RC_Channel.cpp). STABILIZE uses manual throttle; ALT_HOLD accepts neutral climb input subject to native arming checks.

The vehicle-specific [RC arming policy](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/ArduCopter/RC_Channel_Copter.cpp) also checks the centred-transmitter configuration; ALT_HOLD alone does not satisfy it. Simulator fixtures explicitly configure the simulated transmitter before boot; this is never a parameter write by the application or a change to a real FC.

Offline update, 2026-11-11: 140 Python regressions passed. Isolated browser fixtures verified the centred selector, explicit profile payload, acknowledgement-driven ARM TEST enablement, blocked indoor takeoff and OFF transition with no physical commands. Two ArduCopter 4.7.2 simulators passed native spring-centred ALT_HOLD arming at 1501 PWM and timed disarming with unchanged parameters during the test. Their boot fixture explicitly enables PILOT_THR_BHV bit 0; real FC configuration remains unverified while the Pis are offline. The private Pi bundle is staged in the persistent Docker data volume, and the laptop GCS is updated.

The final two-SITL regression also completed both uploaded search missions, native takeoff/AUTO sequencing, RTL, landing and disarming after exiting the centred bench profile. See `qa/deployment/centred-rc-sitl-results.json` and `centred-rc-summary.json`.

The scoped profile was tested on two child-owned ArduCopter 4.7.2 SITLs with GPS and simulated RC unavailable. Both remained armed beyond ten seconds, acknowledged manual DISARM and restored exact original profile parameters. Virtual fixture DISARM_DELAY was set before boot to isolate app timing; real FC native disarm rules were not changed.


## Optional compass override

In the GPS/RC props-off profile, check **Override compass pre-arm checks for this props-off test** before confirming Indoor ON. It defaults off. With it checked, the sole additional skipped check is the compass bit in ARMING_SKIPCHK (4172 instead of 4168). The app does not disable compass devices, alter compass calibration or disable AHRS/IMU checks. Mandatory firmware attitude/heading health requirements can still reject arming. Battery/voltage and physical safety-switch checks remain enabled. The acknowledged per-drone status shows **COMPASS OVERRIDE ACTIVE**; the checkbox alone is not confirmation of application.

The signed `indoor-mode` payload uses `compass_override: true`; non-boolean values and requests for other profiles are rejected. The journal stores the optional choice, and Indoor OFF or recovery restores exact prior settings, including the prior compass-check bit. Earlier GPS/RC-only pending journals remain recoverable. A malformed journal is retained and blocks recovery instead of guessing settings. To change an already active profile, disarm, turn Indoor OFF, select the checkbox and confirm Indoor ON again.
