# Running and integrating ApexSentinel

## Docker-only GCS

Docker Engine and the Compose plugin are the only laptop prerequisites. Python packages are installed in the image; npm packages exist only in the frontend build stage. Nothing installs dependencies into this source folder.

```bash
cd '/home/ravuririthesh/Pictures/3D models/Software'
./run.sh -d
# Equivalent: docker compose up -d --build
docker compose ps
docker compose logs -f gcs
```

Open http://127.0.0.1:5050. Stop with `docker compose down`. This preserves data. Source changes require a rebuild with `docker compose up -d --build`. No host virtual environment, `node_modules` or `frontend/dist` is needed. The final GCS image contains only the built UI and application/runtime dependencies; Node and npm are confined to the build stage. Unit/integration test dependencies use a separate image.

The current `.env` retains monitor mode, the existing `hardware-test-20261107.db` database and laptop Tailscale IP. A new installation can copy `.env.example` to `.env`. Docker Compose loads it automatically. Configure `GCS_TAILSCALE_IP` with the actual local Tailscale IPv4 to accept existing Pi connections. Tailscale runs on the host; it is not installed again in the image. The web UI binds to loopback; MQTT port 1883 and enrollment HTTPS port 5052 bind to the configured address. If that address is unavailable, Docker will refuse that port binding.

In monitor mode, new aircraft join dynamically in authenticated enrollment order. There is no fixed two- or three-aircraft limit. Starting the containers does not arm or launch aircraft. Physical mission preparation and launch remain explicit operator actions; see [REAL_FLIGHT_TESTING.md](docs/REAL_FLIGHT_TESTING.md) for current readiness requirements and limits.

## Persistence and private material

- `apexsentinel-data`: all previous runtime data, mission databases, fleet identity/key map, enrollment CA/key/token, companion update bundles, recordings and simulator/model caches. Mounted at `/app/.runtime` inside the GCS.
- `apexsentinel-mqtt-data`: broker persistence.
- `apexsentinel-test-data`: independent test scratch data. Tests do not mount the operational data volume.

The initialization container creates missing credentials once, preserves existing ones and sets permissions for the non-root GCS. Existing aircraft keep their signing keys and pinned enrollment CA. The GCS uses a read-only root filesystem and a temporary `/tmp`.

Stop the stack before making a consistent complete backup. Store the archive privately outside the source folder:

```bash
docker compose down
docker run --rm --network none --mount type=volume,source=apexsentinel-data,target=/data,readonly alpine:3.22 tar -C /data -czf - . > /tmp/apexsentinel-runtime-backup.tar.gz
chmod 600 /tmp/apexsentinel-runtime-backup.tar.gz
```

`docker compose down` and image rebuilds preserve named volumes. Do not use `down -v` or delete the runtime volume unless intentionally erasing the fleet's private data. Share source or images separately from runtime backups. The `.dockerignore` excludes local runtime data, `.env`, dependencies, legacy code and generated host builds from the image context.

To export the current generic companion bundle after initialization, without a host runtime folder:

```bash
(umask 077; docker compose run --rm --no-deps --entrypoint cat gcs /app/.runtime/fleet-enrollment/edge-fleet-update.tar.gz > /tmp/edge-fleet-update.tar.gz)
```

That bundle contains private enrollment material; deploy it only to authorized companions. See [FLEET_REGISTRATION.md](docs/FLEET_REGISTRATION.md) for device identity and enrollment behavior.

## Virtual demonstrations

Use a separate database and disable physical flight/enrollment channels. Update `.env`:

```dotenv
APEX_MODE=simulation
APEX_DATABASE=simulation.db
APEX_FLIGHT_CONTROL=0
APEX_FLEET_ENROLLMENT=0
APEX_SIM_DRONES=3
```

Then run `docker compose up -d --build`. For a 12-aircraft scenario, set `APEX_SIM_DRONES=12` and a fresh `APEX_DATABASE=demo-12.db`. The fleet count applies only when seeding an empty simulation database. Existing incidents remain unchanged. The original black-and-white console and satellite map are served by the same container. Satellite tiles need internet access; local mission geometry does not.

## Container-only verification

```bash
./scripts/test.sh
# A selected test can be run instead of the default command:
./scripts/test.sh python -m pytest tests/test_fleet_registration.py -q -p no:cacheprovider
```

Building the test image also builds the production frontend. The suite covers mission planning, failover/reallocation, GPS outage behavior, signed commands, concurrent fleet registration and real TLS enrollment. Additional virtual checks can run without starting the operational GCS:

```bash
docker compose --profile test run --rm tests python scripts/test_mqtt.py
docker compose --profile test run --rm tests python scripts/test_navigation_scenarios.py
```

These scripts save reports inside the test container; copy out needed reports before removing a named test container. Saved earlier SITL tracks ship with the GCS for Flight replay. Full ArduPilot harnesses need a compatible simulator binary and system libraries in their selected test image; this migration does not automatically launch them. Navigation simulation does not establish safe physical GPS-denied navigation.

## Companion hardware and optional camera runtime

The laptop container migration does not change the Pi/VENTUNO Q boot services or install/remove software on those devices. USB FC discovery and the signed mission agent remain in `edge/` and `deploy/`. Existing physical flight readiness, no-force-arm behavior and native FC failsafes remain in force.

The optional `edge` Dockerfile target packages MAVLink, serial and HTTP/MQTT dependencies separately from the laptop GCS:

```bash
docker build --target edge -t apexsentinel-edge:local .
```

Running it on a companion additionally requires its private enrollment profile, a stable host identity and explicit access to the actual USB device. It is not started by the laptop Compose stack. Camera capture additionally needs a target-compatible OpenCV runtime; optional YOLO inference needs its supported accelerator/runtime and validated local weights. These optional device-specific packages are not GCS requirements. No C12 RTSP address, camera calibration or physical device path is assumed.

The decoded RF bridge accepts JSON-lines rather than implementing radio firmware. MQTT/Tailscale and RF behavior, camera inputs and packet contracts are described in [PROTOCOL.md](docs/PROTOCOL.md). Navigation simulation limits and original replay evidence are in [NAVIGATION.md](docs/NAVIGATION.md).
