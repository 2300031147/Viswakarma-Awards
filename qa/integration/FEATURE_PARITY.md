# Old controls → current HUD integration audit

The developer's current Fly HUD, drawer positions, navigation, components and CSS are retained. The existing Return button is labelled **RTL** at the user's request. No extra control page was added.

| Old capability | Current entry point / integration | Verification |
| --- | --- | --- |
| Fleet discovery, connection count, IDs | Live snapshots + signed agent status; backend labels are display names, device IDs remain command targets | 1/3/12/50/100 selector tests; signed registration/reconnect backend tests; browser growth through 100 |
| Fleet/single-aircraft scope | Existing ALL selector and drone cards | Browser checks exact original device ID in requests; expired selection resets |
| ARM / DISARM | Actions → normal native-FC commands | Browser payload contract + backend/native command tests; no force-arm or airborne disarm |
| Takeoff | Existing HUD slider / Actions altitude control | Native staged-takeoff tests and simulated mission lifecycle; fleet takeoff requires verified plan |
| LAND / RTL / HOLD / Resume | HUD and Actions; confirmed landing-area clearance | Browser payloads; RTL remains mission end action |
| Flight modes | Existing mode selector / SET | Browser GUIDED request; backend validates supported mode |
| RC sliders / release | Existing Manual RC override details | Browser channels and release payloads; hardware RC remains a disarmed ground test |
| Payload servo | Existing Open/Close Servo controls | Browser request contract; actual channel/PWM mapping required by FC agent |
| Indoor ON / OFF | Existing props-off bench controls | Browser ON payload; scoped-bench backend/agent tests cover transitions and restoration |
| Area/points planning | Existing Box/Polygon/Freehand/Points controls | Polygon/box/route backend tests; KML and GeoJSON browser import |
| Automatic fleet allocation | Upload Mission uses actual connected FC IDs | Dynamic selector and allocation tests; excludes companion without FC; signed-status-only selected planning regression |
| Upload / clear / Start | Existing planner buttons | Direct upload, native mission readback, staged launch backend tests and simulated browser start |
| Search completion and return | Existing mission lifecycle, end_action=RTL | Browser scenario reaches 100% coverage and all simulated aircraft land disarmed |
| Satellite map / tracking / follow | Existing map controls | Signed-status-only markers tested through 100; missing/invalid positions are not invented |
| Battery/GPS/mode/heading/attitude | Existing cards and gauges use signed FC fields | Pure fleet-model tests plus rendered browser checks; unavailable readings stay unknown |
| RGB/thermal | Existing video preview and Cameras page | Dynamic camera inventory backend tests; browser slots match discovered IDs |
| Connections and saved-plan modal | Existing pages/modal use the same merged fleet model | Signed-only companions are included without requiring legacy telemetry |
| Docker logs | Existing logs page and endpoint | Backend ring-buffer/filter tests and browser page checks |

## Fixes made during this audit

- Excluded online companions without connected FCs from upload readiness scope.
- Required every saved assignment to have a connected, ready FC before Start is enabled.
- Allowed explicitly selected, eligible signed FCs to be planned before the older telemetry stream arrives.
- Unified map, cards, instruments, Connections, camera targeting and modal planning around device IDs and signed navigation data.
- Removed quadratic fleet merging; the UI no longer repeatedly scans the entire telemetry list for each companion.
- Kept launch controls unavailable for disconnected, unsupported, indoor or unprepared scopes. Emergency RTL/HOLD/LAND remain available during other fleet operations when their agent supports them.

## Scope and limits

The user chose RTL and to retain the current UI. The secondary planning modal retains its existing RTL/LAND_AT_END selector and clearance checkbox; the main fleet upload/start flow defaults to RTL. The separate Response Tasks page was not reintroduced. Task APIs remain available in the backend. Native STABILIZE/ALT_HOLD dynamics and continuous airborne RC override are not simulated; hardware RC testing retains its existing ground-only restriction.

Discovery/display was exercised with 100 devices; this is not a claim that 100 aircraft may fly simultaneously. Mission altitude, spacing, corridor, route-capacity and physical-controller limits remain enforced. Camera hardware availability, RF range, real aircraft motion and physical collision avoidance were not validated by these software tests.

Physical command dispatch was disabled or intercepted in all browser fixtures. No real aircraft were armed, flown or reconfigured.

## Completed validation

305 backend tests and 18 frontend transport/fleet tests passed. The production Docker build passed. The latest 100-device monitor browser scenario and the nine-page simulation mission scenario passed with no page errors. The simulation mission reached 100% coverage and landed all aircraft disarmed. See `parity-results.json`.
