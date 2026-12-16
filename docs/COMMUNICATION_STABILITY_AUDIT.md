# Communication and command audit

Evidence from the saved operational logs includes broker keepalive timeouts and MQTT session takeover, expired-message rejections and stale signed status. Pi/Jetson services had no crash loop when inspected; only one flight-agent process was found on each. Session takeover can occur after transport reconnection with an old broker-side socket; this evidence does not prove duplicate software or isolate the Wi-Fi/Tailscale cause. Onboard attitude/motor logs are still needed to diagnose the reported violent motion.

The audit fixes these reproducible code paths:

- Replay-journal OSError is contained inside the MQTT callback. Failed persistence cannot mark a command accepted or queue it for execution; the callback can still process keepalives.
- A full command queue does not consume a command replay ID. HOLD/RTL/LAND/DISARM interrupt current work, reject queued commands with receipts, and supersede those queued actions. Native ground-only disarm restrictions are unchanged.
- Signed status older than the latest accepted timestamp is ignored. Once a new session is accepted, packets from the retired session cannot restore old state. Duplicate latest status packets cannot refresh freshness.
- An identical signed keepalive cannot repeatedly extend GCS freshness.
- After telemetry becomes stale, authenticated status probes request another report without extending the FC/GCS watchdog, granting readiness or permitting stale flight commands. A bad record cannot terminate the entire GCS keepalive worker.
- MQTT callbacks record connection/disconnection counts and reasons. Companion status includes transport diagnostics and keepalive age. The GCS exposes diagnostics in readiness details.

Unchanged controls include signature verification, packet expiry, current-session matching, five-second command-dispatch freshness, native pre-arm checks and failsafe configuration. No timeout increase or forced arming was used to conceal a broken link. Recovery has no automatic mission resume/re-arm operation.

Verification: isolated loopback MQTT broker restart with three mock companions, no USB/FC access; regression tests for callback I/O failures, queue overflow, superseding commands, out-of-order status, retired sessions, replayed keepalives and watchdog-independent probes. These do not establish field network reliability or aerodynamic safety. The physical companions are offline and still require deployment and stationary props-off link testing.

Paho callback/network-loop reference: https://eclipse.dev/paho/clients/python/docs/
