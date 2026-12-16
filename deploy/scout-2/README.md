# Scout-2 boot deployment

Target observed on 2026-11-07: Raspberry Pi 4 Model B Rev 1.5, 2 GB RAM,
Debian 12 arm64, Python 3.11, login `scout`, OS hostname `scout1`.
Local Wi-Fi address at installation: `10.46.242.226` (DHCP; may change).
Tailscale device name requested: `scout-2`.

Code is deployed to `/home/scout/apexsentinel`. Runtime settings are in
`/home/scout/apexsentinel/edge.env`, permission 0600. Do not commit credentials.
Setup logs and installed Python package versions are in `/home/scout/apex-setup`.
Python packages are installed for user `scout` with `--break-system-packages`.

The same deployment is installed on the first Pi (`10.46.242.205`, Tailscale
`100.71.112.4`), with `DRONE_ID=scout-1`. Its old `scout-rfd.service` and code
were archived in `/home/scout/apex-setup/previous-scout-20261107.tar.gz`, then
disabled to avoid concurrent FC ownership. The new deployment uses the current
prototype's MQTT telemetry/capture adapters, not the old RFD9 command bridge.
That legacy RF command functionality is not provided by this deployment.

The user requested AI/person detection remain paused because cameras are not
available. Both weight paths are empty. NumPy 1.26.4 and OpenCV headless
4.11.0.86 are installed for capture; PyTorch, Ultralytics and TFLite installation
are deferred. No new UI switch was added after the user requested deployment
as it is. Do not claim detection is available until those runtimes and appropriate
models are installed and tested.

These system services start at boot without an interactive login:

- `apex-telemetry.service`: existing read-only edge telemetry adapter.
- `apex-camera@rgb.service`: RGB capture and optional local inference.
- `apex-camera@thermal.service`: thermal capture and optional local inference.

All workers retry after failure and are stopped together with their child processes.
No aircraft commands or legacy autopilot-control scripts are enabled.

At boot `edge/usb_fc.py` enumerates USB serial ports and passively verifies
a MAVLink autopilot HEARTBEAT before starting telemetry. It prefers stable
`/dev/serial/by-id/` links, deduplicates tty aliases, and skips common CP2102/FTDI
radio adapters unless explicitly selected or identified as an FC. GCS and
companion heartbeats do not qualify. The first Pi's previous Pixhawk6X path is
preferred when present and valid; a stale path falls back to USB discovery.
Two USB serial interfaces with the same board serial number and physical USB
location count as one FC after each interface is probed. Separate physical
controllers still require an explicit `MAVLINK_CONNECTION` selection.
Discovery retries every five seconds when no FC is available. Heartbeat loss
for 15 seconds or a USB I/O failure restarts the service and repeats discovery.
No arming or other flight commands are sent by discovery. Default 115200 baud
must match the FC. Actual physical FC detection still needs hardware validation.

The configured MQTT destination is this project's GCS Tailscale address
`100.99.48.29:1883`. The GCS must run its broker and monitor backend; matching
broker credentials belong in `edge.env`. Broker connectivity was not assumed.

C12 factory stream defaults from the manufacturer's manual:
https://file.skydroid.xin/shuomingshu/C12-Instructions.pdf section 5.3:

- RGB: `rtsp://192.168.144.108:554/stream=1`
- Thermal: `rtsp://192.168.144.108:555/stream=2`

Both Pis have an Ethernet profile at `192.168.144.200/24` with no default route
(the first Pi's existing setting was retained). This assumes separate camera
links on separate drones, not both Pi Ethernet ports on one shared network.
Ethernet was disconnected during setup. The Pi needs its Ethernet camera link
connected before capture can work.
Do not replace its Wi-Fi default route. Camera addresses were documented, not
verified on connected camera hardware. Empty weight paths mean capture-only;
no model is automatically downloaded. Set separately validated local RGB and
thermal weights before claiming survivor detection.

Inspect or restart services after changing settings:

```bash
systemctl status apex-telemetry apex-camera@rgb apex-camera@thermal --no-pager
journalctl -u apex-telemetry -u apex-camera@rgb -u apex-camera@thermal -n 50
sudo systemctl restart apex-telemetry apex-camera@rgb apex-camera@thermal
```

Tailscale enrollment requires the owner's browser sign-in. No auth keys or
account credentials are copied from the laptop.

The flight agent requests the required MAVLink messages individually. Missing
telemetry streams are retried at most once per ten seconds per message, while
fresh streams remain untouched. These are runtime message-rate requests, not
persistent FC parameter changes.
