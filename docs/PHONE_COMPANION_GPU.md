# Infinix phone companion GPU

Verified over SSH on 2026-11-30: Debian on the Infinix can launch Android ARM64 GPU executables using `/usr/local/bin/android-gpu`. `android-gpu opencl-test` identified Mali-G610 MC6 and verified all 64 GPU-computed results. See `qa/phone/opencl-verification.log`.

The launcher runs a native Android executable against the installed vendor OpenCL/Mali libraries using Android's root filesystem. It preserves access to the current Debian project directory through `/data/local/debian-private/rootfs`. This is a working GPU compute bridge; it does not turn Debian's Python, OpenCV or PyTorch packages into GPU-accelerated packages.

## Detection integration

Keep telemetry, mission coordination, event queues and the GCS uplink in the Debian companion processes. Run the compatible model inference component as an Android ARM64 executable via `android-gpu run <executable> [args...]`. Define a bounded local IPC interface for image input and detection results before integrating it with `edge/perception_agent.py`; return class, confidence, image coordinates and timing. Do not infer a survivor's geographic position from the aircraft position alone.

The current perception script uses Python Ultralytics and is not connected to this launcher. A compatible Android inference runtime, exported model and real model benchmark are still required. OpenCL compute has been verified; object detection FPS, sustained thermals and full RGB/thermal workload have not. The GPU test does not validate USB FC access or flight behavior.

## Commands

```sh
ssh -p 2222 root@100.82.219.25
android-gpu opencl-test
android-gpu vulkan-info
android-gpu run ./your-android-arm64-program
```

Use an Android/Bionic ARM64 executable, not a standard Debian/glibc executable. Keep GPU workloads independent of flight-control timing and preserve native FC checks.
