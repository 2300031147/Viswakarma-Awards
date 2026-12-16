# Outdoor configuration maintenance

`edge/outdoor_setup.py` is an explicit administrator maintenance tool, never a
boot action. Stop the companion USB owner before opening the same FC. Restart
it in a shell EXIT trap so errors do not leave telemetry stopped. Backups and
receipts are private, and every maintenance run requires a new backup path.

Without `--apply`, the tool only reads the FC identity and failsafe options,
requiring fresh disarmed and landed state. Applying a reviewed plan requires
`--expected-uid`, `--changes` and `--backup`. It accepts only native arming checks
on (`ARMING_CHECK=1` or `ARMING_SKIPCHK=0`), approved RTL failsafe values, and the
spring-centred throttle behaviour when appropriate. It never sends an arming,
mode, takeoff, mission or reboot command. Every write has a ground/disarmed
guard and readback. Do not run it during flight.

Existing `FS_OPTIONS` are read before writing. Only continuation bits conflicting
with the explicitly selected GCS/radio loss responses may be cleared; other
options are preserved. The recorded before/after values describe configuration,
not proof that a physical loss-of-link test passed. Assess RTL heights, home,
receiver behaviour, battery monitoring and site clearances separately.

A bench journal can be restored only against its saved FC hardware identity.
When an FC moved to another companion, copy that exact journal to the companion
owning the original FC, preserve it inside a maintenance backup, restore/read
back the original values, then apply the approved outdoor targets. The original
pending record on the previous companion may be archived only with the exact
verified restoration receipt. `bench_profile.archive_verified_recovery` checks
the source bytes, hardware identity and restored values. It retains the original
record as an archive. A failed or mismatched receipt cannot clear the block.

The GCS and agent readiness checks remain enabled. A clear software readiness
list does not establish that all native FC prearm checks or flight tests pass.

## Confirmed phone battery, 2026-12-06

The user confirmed a standard 11.1 V 3S LiPo, 4200 mAh, and normal (non-centred) phone/Pi throttle; only the Jetson uses spring-centred throttle. The phone is currently USB powered without its flight battery. Its native low-voltage arming rejection is therefore expected and must remain enabled.

`lipo_battery_plan(3,4200)` supplies an explicit initial profile: 10.5 V low threshold with RTL, 10.2 V critical threshold with Land, 11.1 V minimum arming voltage, 10-second low-voltage timer, and 4200 mAh rated capacity. These baseline voltage settings are not calibrated measurements or a flight-validated reserve. The utility rejects incomplete profiles, disabled failsafe actions, wrong FC identity and armed/not-landed state, backs up original values before writes, and verifies float32 voltage readback with a strict tolerance. It never arms or changes battery-monitor calibration.

Before actual flight, connect the pack and verify its FC voltage against a trusted measurement, check power-module/current calibration and native pre-arm diagnostics, and validate reserve requirements. Battery percentage alone is insufficient: while USB-powered the phone FC reported 97% alongside only 0.614 V. Backup/readback reports reside in the private maintenance directory and the phone's `.runtime/updates/`.

Reference: https://ardupilot.org/copter/docs/failsafe-battery.html
