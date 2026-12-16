# In-flight GPS outage workflow — prototype 2.2

The fallback activates only after an assigned aircraft has started a mission with valid GPS and recorded motion from that flight. It cannot enable a GPS-denied launch. The live showcase remains three aircraft; the navigation state is keyed by aircraft ID and uses the existing variable-fleet architecture.

## Try the workflow

1. Open **Navigation lab** and use **Resume GPS-valid scenario** when the training mission is held. No aircraft hardware is commanded.
2. Select an exercise (default motion, crosswind or larger IMU bias), then **Lose GPS in flight** for one aircraft.
3. GPS fix becomes zero. The source reads `DEAD_RECKONING`; the map shows an uncertainty circle, the position HUD marks `[EST]`, and the lab reports outage time and a model error bound. Guidance uses this estimated position, not the private scenario truth.
4. A brief outage can continue the search. Visits made using an estimate retain `position_basis: DEAD_RECKONING` and their error bound; the mission header counts estimated visits. They never silently become GPS-confirmed coverage.
5. **Restore GPS** returns to GPS-backed positioning. A mission already held by a navigation failure requires explicit resume. Returning GPS alone does not erase the earlier visit provenance.
6. An exhausted time/error budget or an estimated error region reaching the search boundary holds the scenario and blocks an unreliable autonomous return. A reviewed local landing can retire the affected simulated aircraft and release its pending cells to GPS-ready survivors. No automatic assumption of a crash or clear airspace is made.

For older data, **Run log replay** cuts the original SITL recording at the selected time. The default 60 simulated seconds includes movement and exposes the weakness of constant-velocity extrapolation. The original recordings have no IMU/attitude/throttle samples: the replay therefore uses only pre-cut fixes to estimate velocity and is explicitly **not flight-usable**. GPS after the cut is withheld from propagation and used solely for scoring. The original wall-clock records use a nominal 4× conversion, rather than claiming exact sensor-clock synchronization.

## What is implemented

`backend/navigation.py` implements horizontal NED dead reckoning, timestamp validation, body-to-NED rotation and gravity removal. With north/east acceleration `a`, it propagates `p += v·dt + 0.5·a·dt²` and `v += a·dt`. It deliberately accepts no new GPS position during prediction. Initial position and velocity come from the trusted flight anchor/history.

`backend/simulation_navigation.py` supplies a **kinematic** training model with private truth for scoring, a biased simulated motion sensor and disturbance presets. It is not a rigid-body, propulsion, aerodynamic or collision model of the custom frame. The estimator receives motion; guidance receives the estimate. Model truth is omitted from the public live snapshot. Recorded real SITL IMU/attitude data is evaluated separately by the test harness.

The scenario permits continuation only while its model is usable: at most 20 simulated seconds, a model error bound of at most 15 m, fresh motion samples and the error region inside the mission polygon. These are declared exercise assumptions, not certified confidence intervals or actual aircraft limits. The bound grows with time, travelled distance, velocity uncertainty and acceleration-bias assumptions; larger injected bias also increases the bound. A motion gap greater than one second is rejected as usable propagation. Heading/thrust commands alone do not provide an absolute position reference. PWM/throttle cannot establish actual thrust without a calibrated motor/propeller/power/mass model.

The read-only MAVLink adapter now keeps reporting after an established GPS origin loses its fix, labelling the autopilot's position as `autopilot-estimate` with `gps_fix: 0`. Initial no-GPS bootstrap remains blocked by the adapter. Stale GPS and stale EKF flags are not reused as fresh validity. The GCS does not replace ArduPilot's estimator, inject synthetic GPS, configure a physical failsafe or upload a physical mission.

## Genuine ArduPilot experiments

The new harness starts only its own loopback ArduCopter 4.7.2 generic quads and keeps onboard failsafes enabled. It disables the actual simulated GPS receiver (`SIM_GPS1_ENABLE`) after ordinary GPS-valid arming and takeoff. It records IMU specific force, roll/pitch/yaw, normalized throttle, the autopilot position and independent simulator truth. Prediction uses synchronized IMU/attitude; truth is scoring-only.

| Case | Observation |
|---|---|
| Brief loss, turn and GPS restoration | All four search waypoints reached, simulator-truth waypoint error below 5 m, then return/landing. Maximum autopilot position error during the outage: **0.943 m**. Offline inertial estimate: **1.555 m** maximum. The recorded outage includes about a 90° heading change. |
| Short final leg, GPS stays unavailable | All four search waypoints verified against simulator truth; landing and disarming. Maximum autopilot outage error **2.297 m**. This specific case uses **4 m test altitude, a 2 m final leg and a reviewed end-site landing at 1.5 m/s** in generic SITL. It does not demonstrate completing an arbitrary remaining mission or a long return without GPS. |
| Prolonged loss in wind | Dead-reckoning return and timeout/landing failsafes observed. Only two of four search waypoints acknowledged. Maximum autopilot error reached **39.311 m**; mission completion is not claimed. The model's usable interval ends much earlier. |

These are individual virtual experiments, not guarantees of physical accuracy. The initial permanent-loss case acknowledged every waypoint but drifted substantially during the subsequent long recovery. Its recordings and initial report are retained with `initial-` names. That historical report used weaker acknowledgement-only completion assertions; its passing flags must not be read as navigation validation. Completion checks were strengthened to require simulator-truth proximity, and the successful short final-leg case is explicitly scoped above. Retests also exposed an ignored legacy landing parameter name, which was replaced by acknowledged `LAND_SPD_MS`/`LAND_SPD_HIGH_MS` settings. Future harness defaults use the current metre-based RTL parameter name. No physical parameters were changed.

## Verification and code optimization

- `qa/navigation/pytest.log`: **70 tests passed**, including the original suite, rotation/gravity, turns, gaps, invalid samples, no future-GPS leakage, preflight gating, continuation, limits, restoration, restart, boundary rejection, completion provenance, reviewed landing and fleet recovery.
- `qa/navigation/scenario-results.json`: eight deterministic fault exercises and nine cuts of the previous three flight logs. Scenario truth is used for scoring, not guidance.
- `qa/navigation/sitl-results.json`: the three owned-autopilot experiments, with raw track/IMU files alongside them.
- `qa/navigation/browser-results.json`: current shell, in-flight controls, recovery, old-log replay and responsive checks.

The normal scenario tick now indexes assignments and cells once and batches its document updates into one SQLite transaction. Navigation history is bounded to 30 samples and omitted from routine live snapshots. Projected boundary geometry is cached. Tests check a single normal-tick commit and that a serialization failure cannot leave a partially committed batch. No unmeasured speed-up percentage is claimed.

Run the additional tests from `Software/`:

```bash
.venv/bin/python scripts/test_navigation_scenarios.py
.venv/bin/python scripts/test_navigation_sitl.py
```

SITL uses owned ports 5840/5850/5860 and instances 8–10; no external aircraft endpoint is accepted. A single case can be rerun with `--case short-restore`, `--case late-finish` or `--case long-wind`. Reports retain the other recorded cases. The main dashboard remains on port 5050.

Actual deployment still needs aircraft-specific calibration and onboard estimation/failsafe validation. Sustained non-GPS autonomy requires an independently observable aid such as validated optical flow/VIO, range sensing, beacons or another suitable reference. VIO integration remains future work; it has not been implemented under a new name.
