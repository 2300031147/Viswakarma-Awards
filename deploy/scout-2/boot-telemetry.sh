#!/bin/bash
set -eu
cd /home/scout/apexsentinel
echo 'Edge boot worker started; registering with the GCS and discovering the USB flight controller.'
exec /usr/bin/python3 -u edge/usb_fc.py
