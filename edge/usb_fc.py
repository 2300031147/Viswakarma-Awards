#!/usr/bin/env python3
"""Discover a USB flight controller by a passive autopilot HEARTBEAT.

Never arms, changes parameters, uploads missions or sends probe packets.
The existing telemetry adapter owns the port after discovery closes it.
"""
import argparse
import os
from pathlib import Path
import sys
import time

from pymavlink import mavutil
from serial.tools import list_ports

FC_NAMES = ('ardupilot', 'pixhawk', 'px4', 'cube', 'holybro')


def candidates(preferred='', ports=None, stable_links=None):
    """USB ports only; avoid treating common USB UART radios as an FC."""
    found = {}
    for port in list_ports.comports(include_links=True) if ports is None else ports:
        if port.vid is None:
            continue
        description = ' '.join(str(getattr(port, field, '') or '') for field in
                               ('device', 'description', 'manufacturer', 'product', 'hwid')).lower()
        named_fc = any(name in description for name in FC_NAMES)
        if not named_fc and (port.vid in (0x10c4, 0x0403) or
                             any(name in description for name in ('cp210', 'ftdi', 'rfd900'))):
            continue
        # Prefer stable by-id links, while deduplicating their tty aliases.
        key = os.path.realpath(port.device)
        previous = found.get(key)
        if previous is None or '/by-id/' in port.device:
            found[key] = port.device
    for link in Path('/dev/serial/by-id').glob('*') if stable_links is None else stable_links:
        key = os.path.realpath(link)
        if key in found:
            found[key] = str(link)
    if preferred and Path(preferred).exists():
        found[os.path.realpath(preferred)] = preferred
    return sorted(found.values(), key=lambda path: (path != preferred, '/by-id/' not in path, path))


def autopilot_heartbeat(message):
    return (message.get_srcComponent() == mavutil.mavlink.MAV_COMP_ID_AUTOPILOT1
            and message.autopilot != mavutil.mavlink.MAV_AUTOPILOT_INVALID
            and message.type not in (mavutil.mavlink.MAV_TYPE_GCS,
                                     mavutil.mavlink.MAV_TYPE_ONBOARD_CONTROLLER))


def probe(path, baud=115200, timeout=6, connect=None):
    """Read only. GCS/radio heartbeats cannot qualify a port."""
    link = None
    try:
        link = (connect or mavutil.mavlink_connection)(path, baud=baud, source_system=249)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = link.recv_match(type='HEARTBEAT', blocking=True,
                                      timeout=min(.5, max(0, deadline-time.monotonic())))
            if message is not None and autopilot_heartbeat(message):
                return True
        return False
    except (OSError, ValueError) as error:
        print(f'USB FC probe unavailable on {path}: {type(error).__name__}', flush=True)
        return False
    finally:
        if link is not None:
            link.close()


def discover(preferred='', baud=115200, timeout=6, ports=None, verify=None):
    verify = verify or probe
    ports = list(list_ports.comports(include_links=True) if ports is None else ports)
    # A Pixhawk/Cube may expose two ACM interfaces for the same physical board.
    # Keep aliases distinct until probing, so a silent interface cannot hide a
    # working one. USB topology also distinguishes boards with cloned serials.
    physical = {}
    for port in ports:
        serial = getattr(port, 'serial_number', None)
        location = getattr(port, 'location', None)
        if serial and location and getattr(port, 'vid', None) is not None:
            physical[os.path.realpath(port.device)] = (
                port.vid, getattr(port, 'pid', None), serial, location.split(':')[0])
    matches = {}
    for path in candidates(preferred, ports):
        if verify(path, baud, timeout):
            # A valid explicit setting takes precedence; stale settings fall back to discovery.
            if path == preferred:
                return path
            key = physical.get(os.path.realpath(path), ('path', os.path.realpath(path)))
            matches.setdefault(key, path)
    if len(matches) == 1:
        return next(iter(matches.values()))
    if len(matches) > 1:
        print('Multiple USB autopilots found; set MAVLINK_CONNECTION to select the FC.', flush=True)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true', help='Probe once, without starting telemetry')
    parser.add_argument('--timeout', type=float, default=6)
    args = parser.parse_args()
    if not 0 < args.timeout <= 30:
        parser.error('timeout must be between 0 and 30 seconds')
    preferred = os.getenv('MAVLINK_CONNECTION', '')
    baud = int(os.getenv('MAVLINK_BAUD', '115200'))
    if os.getenv('APEX_FLEET_PROFILE'):
        from device_profile import resolve_identity
        drone_id=resolve_identity(wait=True)['drone_id']
    else:
        drone_id=os.getenv('DRONE_ID')  # Compatibility for existing installations only.
    if not args.once and not drone_id:raise ValueError('Configure the GCS enrollment profile for automatic fleet IDs')
    while True:
        path = discover(preferred, baud, args.timeout)
        if path:
            print(f'USB autopilot heartbeat verified: {path} at {baud} baud', flush=True)
            if args.once:
                return 0
            agent = str(Path(__file__).with_name('flight_agent.py' if os.getenv('APEX_FLIGHT_CONTROL')=='1' else 'telemetry_agent.py'))
            os.execv(sys.executable, [sys.executable, '-u', agent, '--connection', path,
                                     '--baud', str(baud), '--drone-id', drone_id])
        print('Waiting for USB flight controller; checking again in 5 seconds.', flush=True)
        if args.once:
            return 1
        time.sleep(5)


if __name__ == '__main__':
    sys.exit(main())
