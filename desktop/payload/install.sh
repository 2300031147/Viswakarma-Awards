#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if (( EUID )); then exec sudo bash ./install.sh; fi
umask 022
source /etc/os-release
case "$ID" in
  arch|archarm|debian|raspbian|ubuntu) ;;
  *) echo "Unsupported Linux distribution: $ID"; exit 1;;
esac
case "$(uname -m)" in x86_64|aarch64|armv7l|i686) ;; *) exit 1;; esac
command -v tailscale
test -d /run/systemd/system
exec 9>/run/aerovhyn-install.lock
flock -n 9
cat CHANGELOG.txt
if [[ "$ID" == arch* ]]; then
 pacman -S --needed --noconfirm python python-pip base-devel libxml2 libxslt
else
 apt-get update
 apt-get install -y python3-venv python3-dev build-essential libxml2-dev libxslt1-dev zlib1g-dev
fi
root=/opt/aerovhyn
state=/var/lib/aerovhyn
id aerovhyn &>/dev/null || useradd -r -U -d "$state" -s /usr/sbin/nologin aerovhyn
install -d -m 700 -o aerovhyn -g aerovhyn "$state"
install -d -m 755 "$root"
for group in dialout uucp video; do
 if getent group "$group" >/dev/null; then usermod -aG "$group" aerovhyn; fi
done
release=$(mktemp -d "$root/release.XXXXXXXX")
chmod 755 "$release"
cp -r edge shared "$release/"
python3 -m venv "$release/env"
"$release/env/bin/pip" install --disable-pip-version-check -r "$release/edge/requirements.txt"
"$release/env/bin/python" -c 'import pymavlink.mavutil, serial, requests, paho.mqtt.client'
install -m 644 station.crt "$release/"
install -m 640 -g aerovhyn aerovhyn-kit.json "$release/"
install -m 644 CHANGELOG.txt "$release/"
if [[ -d "$state/.runtime/flight" ]] && compgen -G "$state/.runtime/flight/*-bench-restore.json" >/dev/null; then
 echo 'Resolve pending bench restoration before updating.'; exit 1
fi
if [[ -f "$root/current/station.crt" ]] && ! cmp -s "$root/current/station.crt" station.crt; then
 echo "Different GCS. Explicit re-pairing required."; exit 1
fi
for legacy in /home/*/apexsentinel/.runtime; do
 if [[ -d "$legacy" ]] && compgen -G "$legacy/flight/*-bench-restore.json" >/dev/null; then
  echo 'Resolve pending legacy bench restoration before migration.'; exit 1
 fi
done
for unit in apex-agent.service apex-telemetry.service; do
 if systemctl cat "$unit" 2>/dev/null | grep -Eq '^ExecStart=.*apexsentinel/.*(boot-telemetry|usb_fc|flight_agent)'; then
  previous=$(systemctl show --value --property=WorkingDirectory "$unit")
  if [[ "$previous" == /home/*/apexsentinel && ! -e "$state/identity.json" ]]; then
   old="$previous/.runtime/device-identity.json"
   if [[ -f "$old" && ! -L "$old" ]]; then
    umask 077
    runuser -u aerovhyn -- python3 -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps({k:d[k] for k in ("host_fingerprint","key","device_id")}))' < "$old" > "$release/migrated"
    install -o aerovhyn -g aerovhyn -m 600 "$release/migrated" "$state/identity.json"
    rm "$release/migrated"
    umask 022
   fi
  fi
  systemctl disable --now "$unit"
 fi
done
systemctl stop aerovhyn-edge.service 2>/dev/null || true
ln -s "$release" "$root/next"
mv -Tf "$root/next" "$root/current"
install -m 644 aerovhyn-edge.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now aerovhyn-edge.service
echo 'Installed. Waiting for paired GCS and USB flight controller.'
echo 'Check status with journalctl -u aerovhyn-edge -f'
