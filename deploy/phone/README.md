# Infinix Debian companion boot

The Magisk service `apexsentinel-phone.sh` starts after Android boot completes. It enters a private Debian mount namespace using the existing `/data/local/enter-debian` helper. It does not require SSH, an interactive terminal or systemd as PID 1.

Install the project under `/opt/apexsentinel` in Debian, dependencies in its `venv`, private enrollment profile plus CA, and `phone-config.json` (mode 0600). Copy the Android hook to `/data/adb/service.d/apexsentinel-phone.sh` (mode 0700). Existing Android SSH/GPU setup is preserved.

The companion registers a persistent device UUID with the GCS and uses its assigned drone ID. It passively discovers the FC at `/proc/1/root/dev/ttyACM0`; no global device mounts, USB driver changes or permissive SELinux changes are required. Missing GCS or FC causes waiting/retry, not automatic launch. After a worker exits or the USB link is lost, the supervisor retries it. Reconnection never resumes or launches a saved mission automatically. FC settings stay unchanged.

Debian state and rotating logs: `/opt/apexsentinel/.runtime/phone.log` (2 MB × four files). Exclusive Android and Debian locks prevent duplicate workers. Cameras and inference are separate; no camera URL or inference weights are invented or started by this hook. GPU bridge remains available through `android-gpu`.

To stop the current worker, send SIGTERM to the PID in `.runtime/phone-supervisor.pid`; the Android boot supervisor will restart it after ten seconds. To disable autostart, rename the Magisk hook outside `service.d` and stop its Android parent plus Debian supervisor. Do not stop a companion during flight; keep native FC failsafes configured and validated independently.


For a manual start from Debian SSH, enter Android's init mount namespace first (the same namespace used at actual Android boot):

```sh
chroot /proc/1/root /data/local/debian-tools/busybox nsenter -t 1 -m -r -- /system/bin/sh /data/adb/service.d/apexsentinel-phone.sh
```

Starting the helper directly inside the SSH private namespace is insufficient: it can fail at `mount --make-rprivate /`. The boot hook uses explicit Android executable paths and does not assume Debian PATH contains Android utilities.
