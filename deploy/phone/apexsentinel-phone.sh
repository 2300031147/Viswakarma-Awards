#!/system/bin/sh
# Magisk late-start service: isolated Debian namespace, independent of SSH.
busybox=/data/local/debian-tools/busybox
service=/data/adb/service.d/apexsentinel-phone.sh
if [ "${1:-}" != --worker ]; then
    /system/bin/sh "$service" --worker </dev/null >/dev/null 2>&1 &
    exit 0
fi
exec "$busybox" flock -n /data/adb/apexsentinel-phone.lock /system/bin/sh -c '
    while [ "$(/system/bin/getprop sys.boot_completed)" != 1 ]; do /system/bin/sleep 5; done
    while :; do
        /data/local/enter-debian /usr/bin/python3 /opt/apexsentinel/deploy/phone/supervisor.py
        /system/bin/log -t ApexSentinel "Phone companion supervisor exited; retrying in 10 seconds"
        /system/bin/sleep 10
    done
'
