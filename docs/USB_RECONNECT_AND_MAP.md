# USB reconnect, pending bench recovery and map freshness

The companion must continue publishing telemetry if a saved bench restoration record belongs to another flight controller. It now reports `bench_recovery_error` and keeps flight commands blocked while preserving the original journal. It does not apply the old controller's parameters to a replacement FC. Normal operator-requested ground disarm remains available. Reconnecting the original controller allows its own record to be restored after identity/ground checks.

Companions require pymavlink 2.4.50 or newer. The earlier 2.4.49 message-instance cache can raise a TypeError when switching between non-instance and instance-valued MAVLink messages. The upstream correction is included in 2.4.50. Do not treat a parser restart as a GPS position update.

A Tailscale connection establishes network reachability only. The live fleet additionally needs fresh signed companion status and a detected FC. The map additionally needs fresh usable GPS/autopilot-estimated position. Historical coordinates remain saved but do not produce a live map marker when stale or unusable. The position panel explicitly reports missing GPS/EKF while the fleet card can continue displaying battery, attitude and other telemetry.

Validated with backend regressions and an isolated browser fixture: fresh GPS coordinates update the map/HUD; stale positions disappear; the connected count remains independent of position validity; a recovery error is visible in readiness details. No physical arming or parameter overrides are required for this fix.
