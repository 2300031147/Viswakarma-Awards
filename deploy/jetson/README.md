# Jetson USB companion

The Jetson uses the same `edge/` and `shared/` code as the other companions.
Code and a dedicated Python virtual environment live in
`/home/jetsonorinnano/apexsentinel`. `apex-agent.service` runs at system boot,
without a desktop login, and retries after a worker or USB failure. A process
lock prevents duplicate instances of this service.

The private `fleet-profile.json` and public enrollment CA come from the existing
GCS enrollment configuration. Each device generates its own persistent UUID and
command key in `.runtime/device-identity.json`; do not clone another companion's
identity or bench recovery journals. No drone number is hard-coded. The UI
assigns live display numbers separately from permanent enrollment IDs.

`edge.env` selects the GCS, automatic USB discovery, and the signed command
agent. The worker waits when the GCS or FC is missing. Boot, restart and reconnect
do not arm, launch, resume a mission or enable bench mode. Native FC settings
remain unchanged unless the operator explicitly selects an existing supported
control. No camera address, model or GPU inference runtime is assumed here.
Jetson CUDA/JetPack libraries and unrelated system services are preserved.

At initial deployment, the conflicting legacy `scout.service` and
`mavlink-router.service` are backed up and disabled so they cannot also own the
FC. Backups remain on the target under `apex-setup/`. Do not start a legacy
service alongside the new agent. Inspect/restart with:

```sh
systemctl status apex-agent --no-pager
journalctl -u apex-agent -n 50 --no-pager
sudo systemctl restart apex-agent
```

Keep enrollment files, `edge.env`, and device state private (0600 files and 0700
state directory). The laptop GCS and broker must be running before enrollment
and live reporting can be verified. Flight acceptance requires separate
supervised hardware validation.
