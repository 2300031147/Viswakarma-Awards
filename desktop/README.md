# Aerovhyn desktop prototype

Run one station per laptop. Electron 45.7.0 bundles Chromium and runs the existing React interface in a sandboxed window. A private Python child process hosts the backend and MQTT broker. The app requires no external WebView runtime. No Docker, separate browser, Node installation or system Python is required on the laptop. Keep the app open while connected. Closing it stops the broker. Desktop station records and credentials are independent of the development stack.

## Start

* Linux x86-64 requires a graphical desktop with GTK 3, NSS and support for the Chromium sandbox. From releases run `chmod +x Aerovhyn-x86_64.AppImage` and `./Aerovhyn-x86_64.AppImage`. If FUSE is unavailable try `./Aerovhyn-x86_64.AppImage --appimage-extract-and-run`.
* Windows x64 includes its own Electron runtime. Run Aerovhyn-Setup-x64.exe and open the Aerovhyn shortcut. The installer is unsigned.
* Install and sign in to Tailscale separately on the laptop and each node. The station reads its Tailscale IPv4 address. Allow the intended nodes to reach TCP 15052 for HTTPS enrollment and 11883 for MQTT over Tailscale. Keep those ports private. The local UI uses loopback port 15050.
* Preserve the station data directory in ~/.local/share/Aerovhyn (or XDG_DATA_HOME/Aerovhyn) or %LOCALAPPDATA%\Aerovhyn. It contains sensitive credentials and the station identity. For startup failures check startup-error.log there.

## Provision a grounded node

1. Open Edge USB and select Create USB installer. Choose a writable mounted drive you trust. The app creates an Aerovhyn directory without formatting. Move any previous Aerovhyn directory out of the way first.
2. Keep the drive secure. It contains a reusable enrollment token valid for up to 24 hours. Use it only on trusted devices. The station certificate and address are included automatically.
3. With the aircraft grounded, disarmed and propellers removed, open a terminal in the drive's Aerovhyn folder on the edge computer. Run `bash install.sh` and enter the local administrator password when prompted. Do not unplug during installation. Stock Linux needs this explicit launch. The password is handled by sudo.
4. The installer targets systemd on Debian, Raspberry Pi OS, Ubuntu including Jetson and Arch. It checks x86_64, aarch64, armv7l or i686 and downloads dependencies. Support depends on distro packages, Python and build tools. Camera and inference runtimes are separate. Updates replace the Aerovhyn service and disable recognized legacy companion units. Review CHANGELOG.txt before updating.
5. Check `systemctl status aerovhyn-edge` and `journalctl -u aerovhyn-edge -f`. The service looks for a USB flight controller and waits for the GCS. Confirm the expected node and fresh telemetry on the laptop before revoking enrollment. Installation success alone does not prove pairing.
6. Reuse the drive on the remaining nodes. Select Revoke pairing when all have joined. This closes enrollment for the kit. Already registered devices keep their identities under /var/lib/aerovhyn and reconnect on boot without the drive. Recreate the kit for new enrollments after expiration or revocation. If the laptop's Tailscale address changes, restart the app and regenerate the kit. A changed station identity requires separate re-pairing.

This is a prototype. Validate on the bench before operational use. No flight tests are implied by the installation checks.

## Device management

Open **Edge USB → Device management** in the desktop app. The permanent ID identifies a node even if the live display number changes. An earlier Aerovhyn USB install can receive this update directly. It needs the existing systemd service, an active authenticated flight-agent connection over Tailscale, SSH on TCP 22, a Linux password login and sudo using the same password. Restrict SSH to authorized operators. No fresh USB token is required. Nodes installed manually with other paths or older service names need migration first.

1. With the aircraft grounded, disarmed and clear for maintenance, let the controller report on-ground status. Exit bench mode and finish any fleet operations. Keep the GCS open.
2. Select Update scripts for a single device. Verify the SSH fingerprint independently on the node before entering credentials. For an Ed25519 host key use `ssh-keygen -l -E sha256 -f /etc/ssh/ssh_host_ed25519_key.pub`. Use the corresponding public key file for another key type. A changed pinned key blocks updates. Investigate host replacement before changing stored trust.
3. The desktop transmits only bundled edge and shared Python scripts via SSH. The node proves possession of the paired key before transfer. Passwords are used in memory for the current operation. The first successful update saves the SSH host fingerprint in ssh-pins.json. The service uses the same virtual environment, station profile and device identity. A requirements change needs a full installer upgrade.
4. The helper checks syntax and SHA-256 hashes, switches the current release, and restarts only aerovhyn-edge. The GCS waits up to 50 seconds for a fresh signed status from the new session with matching script and agent hashes. Without confirmation the helper attempts rollback to the previous release. Power loss, process termination or service errors can interrupt recovery. Inspect the service and telemetry after any failure. Previous release directories are retained and may contain the shared virtual environment.
5. Revoke removes one persistent device credential and drops its broker sessions. This is separate from the USB enrollment window. Revoke the pairing token too if a kit is lost. Revocation cannot erase an offline device or prevent enrollment with a new identity and a still-valid kit.

The operator initiates each update. There is no unattended fleet-wide rollout. The app reports script update progress after pairing. Initial package installation logs remain on the node.

## Rebuild from Software on a Linux x86-64 host

Use a private clean staging directory. package.py replaces aero-linux and aero-windows inside it. Requires uv, pip, Node/npm, curl, unzip and NSIS. Use a uv-managed standalone CPython 3.12 for the relocatable Linux runtime.

```sh
export AERO_STAGE="$(mktemp -d)"
s="$AERO_STAGE"
uv venv --managed-python --python 3.12 "$s/aeroenv"
uv pip install --python "$s/aeroenv/bin/python" -r backend/requirements.txt amqtt==0.12.2 paramiko==4.0.0 cryptography==51.0.1
python3 -m pip install --target "$s/aero-wlibs" --platform win_amd64 --python-version 3.12 --only-binary=:all: -r backend/requirements.txt cryptography==51.0.1 amqtt==0.12.2 paramiko==4.0.0
curl -fsSL https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip -o "$s/aero-win.zip"
curl -fsSL https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -o "$s/aero-tool"
curl -fsSL https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 -o "$s/aero-runtime"
for target in linux win32; do
  file="electron-v45.7.0-$target-x64.zip"
  curl -fsSL "https://github.com/electron/electron/releases/download/v45.7.0/$file" -o "$s/$file"
done
chmod +x "$s/aero-tool"
mkdir "$s/aero-nsis"
ln -s /usr "$s/aero-nsis/usr"
mkdir "$s/aero-ui"
cp frontend/package*.json "$s/aero-ui/"
npm ci --prefix "$s/aero-ui"
"$s/aeroenv/bin/python" desktop/package.py
(cd releases && sha256sum *.AppImage *.exe > SHA256SUMS)
```

After packaging, install the test dependency with `uv pip install --python "$s/aeroenv/bin/python" requests`. Run `"$s/aeroenv/bin/python" desktop/verify.py` with the desktop app closed for a loopback-only enrollment and telemetry smoke test. It uses a temporary station and simulated node.

Run `"$s/aeroenv/bin/python" desktop/verify_update.py` on Linux for a temporary SSH transaction with simulated sudo and systemd.
