#!/bin/bash
set -eu
cd /home/scout/apexsentinel
case "$1" in
    rgb) source=$C12_RGB_URL; weights=${RGB_WEIGHTS:-} ;;
    thermal) source=$C12_THERMAL_URL; weights=${THERMAL_WEIGHTS:-} ;;
    *) exit 2 ;;
esac
if [ -n "${APEX_FLEET_PROFILE:-}" ]; then
    drone_id=$(/usr/bin/python3 edge/device_profile.py --wait)
else
    drone_id=${DRONE_ID:?Configure APEX_FLEET_PROFILE for automatic IDs}
fi
args=(--source "$source" --drone-id "$drone_id" --sensor "$1" --outbox ".runtime/$1-detections.db" --interval 1)
if [ -n "$weights" ]; then args+=(--weights "$weights"); fi
exec /usr/bin/python3 -u edge/perception_agent.py "${args[@]}"
