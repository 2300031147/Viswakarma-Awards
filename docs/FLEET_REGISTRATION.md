# Automatic fleet registration

The GCS no longer displays one aircraft per provisioned key. It lists actual registered/observed devices. There is no fixed two-drone list or fleet registration count limit. Concurrent mission size is still constrained by flight limits and route geometry.

Each authorized Pi uses the same enrollment profile, not a scripted DRONE_ID. On first boot it generates a persistent random device UUID and unique command key in `.runtime/device-identity.json`. The GCS assigns `drone-1` / `Drone 1`, then `drone-2` / `Drone 2`, and so on in first accepted join order. UUID and key persist across reboot, so reconnecting devices retain their IDs and do not consume new numbers. Numbers are not reassigned when another aircraft goes offline. Registry/counter data persists in the GCS database.

Flight and both camera services lock and share the same identity file; three services do not register three drones. The identity file also records a host fingerprint. A cloned image detected on different hardware generates a fresh UUID/key rather than impersonating the original device. Preserve both the GCS database/key storage and each Pi identity file. Losing credentials requires deliberate re-enrollment rather than automatic identity takeover.

## Preparing the common Pi bundle

The Docker initialization service runs `scripts/prepare_fleet.py` automatically. It creates a private generic bundle at `/app/.runtime/fleet-enrollment/edge-fleet-update.tar.gz` in `apexsentinel-data`. To regenerate it explicitly, run `docker compose run --rm init`. Export instructions are in [SETUP.md](../SETUP.md). The same bundle works for every authorized Pi. It contains agent code, a fleet enrollment profile and the public CA certificate; it does not contain the GCS TLS private key or other devices’ command keys. Keep the bundle private because it includes the enrollment credential.

Docker configures the GCS paths and enrollment environment automatically from the private runtime volume; no host `.runtime` folder or sourced host environment script is needed. The enrollment listener is HTTPS at the configured laptop Tailscale address, port 5052. Its only POST operation is registration; local flight-control endpoints are not exposed through that listener. The join token authorizes enrollment and TLS certificate verification protects per-device key transmission. Existing identities cannot be claimed with a different key.

On a Pi, extract the common bundle into `/home/scout/apexsentinel` and set:

```ini
APEX_FLEET_PROFILE=/home/scout/apexsentinel/fleet-profile.json
APEX_FLIGHT_CONTROL=1
```

Remove the old DRONE_ID assignment. No aircraft number is needed in the script or environment. Existing services use the updated boot wrappers. They register with the GCS before FC discovery; the newly assigned ID and unique key are then used for telemetry, both cameras and signed commands.

New fleet members join as standby, not automatically into an active mission. Existing authenticated legacy agents remain compatible and receive join-order display names when actually observed. Their old transport IDs remain valid for existing commands/plans. Key entries alone do not create fleet cards.

When upgrading an observed legacy device, the installer seeds its new local UUID profile with that device's existing private key. Authenticated enrollment recognizes that key and attaches the UUID to the existing registry entry. The transport ID, display name, join order, command history and saved mission references remain unchanged; subsequent boots obtain the ID from the GCS instead of `DRONE_ID` in the script. The enrollment token by itself cannot adopt an existing aircraft. Ambiguous shared legacy keys are rejected.

## Validation

Tests cover 100 concurrent registrations, unique monotonic numbering, reconnection and GCS restart, identity takeover rejection, clone detection, real HTTPS certificate validation, concurrent flight/camera enrollment and newly registered keys accepted by the live controller. No physical drone was launched by these tests.


## Live presence and Pi script updates

The live fleet is a view of recent contact, not the saved registration table. Signed flight-agent status becomes offline after 5 seconds. After more than 600 seconds without contact, backend snapshots omit the aircraft from live hardware agents, map telemetry, selectors and fleet cards. Telemetry over either IP or radio and fresh authenticated companion status count as contact. Simulation aircraft retain their scenario behavior. Historical missions, detections, device keys and join-order identities are preserved, so reconnecting devices reappear with the same ID. Restarting the GCS does not resurrect an old registration as an active aircraft.

The Pi flight script reports its SHA-256 build ID inside its signed status. The GCS compares it to its packaged flight-agent source and exposes `agent_update_status`: `current`, `update-required` for an old/missing build ID on a connected agent, or `offline-unverified`. These labels do not install code or issue any flight command. The private update bundle includes the new edge script and shared protocol. Offline Pis cannot be updated or verified until they reconnect.


## Live fleet numbers (updated 2026-12-01)

Permanent enrollment IDs and stored names identify credentials, command topics and mission history. They are not the live drone number. The GCS derives the display labels **Drone 1 … Drone N** from currently connected aircraft, in observed connection order, without a hard-coded fleet size. Historical registrations do not reserve live numbers. A lone phone registered internally as `drone-3` therefore displays as **Drone 1**. Disconnecting aircraft leave the live sequence; reconnecting aircraft join after the remaining connected aircraft. Offline cards in the ten-minute grace window have an explicit offline suffix and no `fleet_number`.

Signed status carries the permanent ID; the backend assigns `connected_at` from receipt time and never trusts a supplied connection-order timestamp. Heartbeats keep that connection order stable. Backend state, map telemetry, camera inventory and flight-deck labels use the same derived numbering. Command routing and saved allocations still use permanent IDs; no credentials, FC system IDs or past mission references are rewritten when labels change. Existing automatic fleet detection and mission allocation continue to use all fresh connected FCs.

UI display numbers are current fleet labels, not durable aircraft identifiers. Inspect the permanent ID when matching mission records across reconnections. The phone scripts need no hard-coded `DRONE_ID` change; automatic enrollment remains the source of its authenticated identity.
