import os
import sys
import argparse
import socket
import json
import time
import threading
import math
import base64
from pymavlink import mavutil
import paho.mqtt.client as mqtt

try:
    sys.path.append(os.path.dirname(os.path.abspath(__file__)) + "/..") # Ensure root can be imported
    from C12Driver import C12Driver
    from C12VideoStream import C12VideoStream
    import cv2
    from ultralytics import YOLO
except ImportError:
    C12Driver = None
    C12VideoStream = None
    cv2 = None
    YOLO = None

# --- CLI & CONFIGURATION PARSING ---
parser = argparse.ArgumentParser(description="ApexSentinel Swarm Drone Edge Agent")
parser.add_argument("--id", type=str, default=None, help="Drone ID (e.g. drone-1, scout-alpha)")
parser.add_argument("--name", type=str, default=None, help="Human-readable Drone Name")
parser.add_argument("--broker", type=str, default=None, help="MQTT Broker IP (defaults to env or 100.99.48.29)")
parser.add_argument("--port", type=int, default=1883, help="MQTT Broker Port")
parser.add_argument("--mavlink", type=str, default=None, help="MAVLink connection string (e.g. /dev/ttyACM0 or udpin:0.0.0.0:14550)")
parser.add_argument("--baud", type=int, default=115200, help="MAVLink Serial Baud Rate (default: 115200)")

args, unknown = parser.parse_known_args()

# Resolve Broker IP
BROKER_IP = args.broker or os.getenv("MQTT_BROKER_IP") or os.getenv("BROKER_IP") or "100.99.48.29"
BROKER_PORT = args.port or int(os.getenv("MQTT_BROKER_PORT", 1883))

import glob

def find_serial_ports():
    ports = glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*') + glob.glob('/dev/serial/by-id/*')
    return sorted(list(set(ports)))

# Resolve MAVLink URI and Baud
raw_uri = args.mavlink or os.getenv("MAVLINK_URI") or "udpin:0.0.0.0:14550"
baud_rate = args.baud or int(os.getenv("MAVLINK_BAUD", 115200))

if "," in raw_uri and not raw_uri.startswith("udp") and not raw_uri.startswith("tcp"):
    parts = raw_uri.split(",")
    device_path = parts[0]
    try:
        baud_rate = int(parts[1])
    except ValueError:
        pass
else:
    device_path = raw_uri

MAVLINK_URI = device_path
is_serial = device_path.startswith("/dev/") or "tty" in device_path or "COM" in device_path

# Auto-resolve Drone ID
hostname = socket.gethostname().lower().replace(" ", "-")
default_id = "drone-1"
if "scout" in hostname or "pi" in hostname or "drone" in hostname:
    default_id = hostname

DRONE_ID = args.id or os.getenv("DRONE_ID") or default_id
DRONE_NAME = args.name or os.getenv("DRONE_NAME") or DRONE_ID.replace("-", " ").title()

# Thread lock for thread-safe MAVLink UDP socket writes
mavlink_lock = threading.Lock()

# Dynamic Swarm Topics
TOPIC_MISSION_TARGET = f"skylink/drone/{DRONE_ID}/mission"
TOPIC_COMMAND_TARGET = f"skylink/drone/{DRONE_ID}/command"
TOPIC_TELEM = f"skylink/drone/{DRONE_ID}/telemetry"
TOPIC_STATUS = f"skylink/drone/{DRONE_ID}/status"

TOPIC_SWARM_MISSION = "skylink/swarm/mission"
TOPIC_SWARM_COMMAND = "skylink/swarm/command"
TOPIC_LEGACY_MISSION = "skylink/scout/mission"

COPTER_MODES = {
    0: 'STABILIZE', 3: 'AUTO', 4: 'GUIDED', 5: 'LOITER', 6: 'RTL', 9: 'LAND'
}

print("==================================================")
print(f"🚁 ApexSentinel.SWARM Edge Agent")
print(f"🆔 Drone ID   : {DRONE_ID} ({DRONE_NAME})")
print(f"🌐 MQTT Broker: {BROKER_IP}:{BROKER_PORT}")
print(f"📡 MAVLink    : {MAVLINK_URI} (Baud: {baud_rate if is_serial else 'N/A'})")
print(f"📬 Subscribed : {TOPIC_MISSION_TARGET}, {TOPIC_COMMAND_TARGET}, {TOPIC_SWARM_COMMAND}")
print(f"📤 Publishing : {TOPIC_TELEM}")
print("==================================================")

if is_serial:
    while not os.path.exists(device_path):
        available = find_serial_ports()
        if available:
            print(f"⚠️ Port {device_path} not found. Auto-detected available port: {available[0]}!")
            device_path = available[0]
            MAVLINK_URI = device_path
            break
        print(f"⚠️ Serial port '{device_path}' not found. Please check USB cable connection to Flight Controller... (Retrying in 2s)")
        time.sleep(2)

print(f"🔌 Connecting to Autopilot via {MAVLINK_URI}...")
if is_serial:
    drone = mavutil.mavlink_connection(device_path, baud=baud_rate, autoreconnect=True)
else:
    drone = mavutil.mavlink_connection(MAVLINK_URI)

print("⏳ Waiting for heartbeat...")
while True:
    try:
        msg = drone.recv_match(type='HEARTBEAT', blocking=True, timeout=1)
        if msg:
            # Only lock onto the actual autopilot heartbeat (component 1 or any active system)
            if msg.get_srcComponent() == mavutil.mavlink.MAV_COMP_ID_AUTOPILOT1 or msg.get_type() == 'HEARTBEAT':
                drone.target_system = msg.get_srcSystem()
                drone.target_component = msg.get_srcComponent()
                print(f"✅ Heartbeat from Autopilot - System {drone.target_system}, Component {drone.target_component}")
                # If default drone ID was not explicitly overridden by flag, append sysid if generic
                if args.id is None and os.getenv("DRONE_ID") is None and DRONE_ID == "drone-1" and drone.target_system != 1:
                    DRONE_ID = f"drone-{drone.target_system}"
                    DRONE_NAME = f"Drone {drone.target_system}"
                    TOPIC_MISSION_TARGET = f"skylink/drone/{DRONE_ID}/mission"
                    TOPIC_COMMAND_TARGET = f"skylink/drone/{DRONE_ID}/command"
                    TOPIC_TELEM = f"skylink/drone/{DRONE_ID}/telemetry"
                    TOPIC_STATUS = f"skylink/drone/{DRONE_ID}/status"
                    print(f"🔄 Auto-aligned Drone ID with System ID: {DRONE_ID}")
                break
        print("⚠️ No heartbeat yet... check cable and baud rate (115200 / 57600)")
    except Exception as e:
        time.sleep(0.5)

print(f"✅ Drone {DRONE_ID} Online")

# Request telemetry streams from the flight controller
print("📡 Requesting telemetry streams...")
with mavlink_lock:
    drone.mav.request_data_stream_send(
        drone.target_system, drone.target_component,
        mavutil.mavlink.MAV_DATA_STREAM_ALL,
        4, 1)  # 4Hz rate, enable=1
    time.sleep(0.1)
    drone.mav.request_data_stream_send(
        drone.target_system, drone.target_component,
        mavutil.mavlink.MAV_DATA_STREAM_POSITION,
        4, 1)
    time.sleep(0.1)
    drone.mav.request_data_stream_send(
        drone.target_system, drone.target_component,
        mavutil.mavlink.MAV_DATA_STREAM_EXTENDED_STATUS,
        4, 1)
    time.sleep(0.1)
    drone.mav.request_data_stream_send(
        drone.target_system, drone.target_component,
        mavutil.mavlink.MAV_DATA_STREAM_EXTRA1,
        4, 1)
    time.sleep(0.1)
    drone.mav.request_data_stream_send(
        drone.target_system, drone.target_component,
        mavutil.mavlink.MAV_DATA_STREAM_EXTRA2,
        4, 1)
time.sleep(0.2)

# Ensure AUTO_OPTIONS allows arm+takeoff in AUTO mode
print("⚙️ Ensuring AUTO_OPTIONS allows arm+takeoff in AUTO mode...")
with mavlink_lock:
    drone.mav.param_set_send(
        drone.target_system, drone.target_component,
        b'AUTO_OPTIONS', 3, mavutil.mavlink.MAV_PARAM_TYPE_INT32)
time.sleep(0.3)

# --- STATE ---
DRONE_DATA = {
    "drone_id": DRONE_ID,
    "name": DRONE_NAME,
    "sysid": getattr(drone, 'target_system', 1),
    "lat": 0, "lon": 0, "alt": 0, 
    "bat": 0,           # Battery percentage (0-100)
    "bat_voltage": 0,   # Voltage in volts
    "bat_current": 0,   # Current draw in amps
    "bat_time_min": 0,  # Estimated minutes remaining
    "gps_sats": 0,      # Number of GPS satellites
    "gps_fix": 0,
    "status": "DISARMED", "speed": 0, "mode": "UNKNOWN", "heading": 0, "pitch": 0.0
}
BATTERY_CAPACITY_MAH = 5000
LAST_HEARTBEAT = 0
MISSION_UPLOAD_IN_PROGRESS = False
AUTO_START_MISSION = False
AUTO_START_DELAY = 0.0
MISSION_ITEMS = []

# Thread-safe MAVLink ACK signaling variables
last_ack_cmd = None
last_ack_result = None
ack_event = threading.Event()

MAV_RESULT_NAMES = {
    mavutil.mavlink.MAV_RESULT_ACCEPTED: "Accepted",
    mavutil.mavlink.MAV_RESULT_TEMPORARILY_REJECTED: "Temp Rejected",
    mavutil.mavlink.MAV_RESULT_DENIED: "Denied",
    mavutil.mavlink.MAV_RESULT_UNSUPPORTED: "Unsupported",
    mavutil.mavlink.MAV_RESULT_FAILED: "Failed",
    mavutil.mavlink.MAV_RESULT_IN_PROGRESS: "In Progress",
    getattr(mavutil.mavlink, 'MAV_RESULT_CANCELLED', 6): "Cancelled"
}

# --- COMMAND HELPERS ---
def send_arm(force=True):
    print(f"⚠️ [{DRONE_ID}] Sending ARM Command (force={force}, Zeroing Throttle)...")
    magic_override = 21196 if force else 0
    with mavlink_lock:
        # Zero throttle (Channel 3 = 1000 PWM) to eliminate 'Throttle too high' error
        drone.mav.rc_channels_override_send(
            drone.target_system, drone.target_component,
            1500, 1500, 1000, 1500, 0, 0, 0, 0)
        time.sleep(0.05)
        
        # Send Arm MAVLink command with force override
        drone.mav.command_long_send(
            drone.target_system, drone.target_component,
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0, 1, magic_override, 0, 0, 0, 0, 0)

def send_disarm(force=True):
    print(f"⚠️ [{DRONE_ID}] Sending DISARM Command (force={force})...")
    magic_override = 21196 if force else 0
    if not force and DRONE_DATA.get('mode') != 'LAND':
        print("⚠️ Switching to LAND mode before DISARM...")
        drone.set_mode('LAND')
        time.sleep(1.5)
    
    with mavlink_lock:
        drone.mav.command_long_send(
            drone.target_system, drone.target_component,
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0, 0, magic_override, 0, 0, 0, 0, 0)

INDOOR_MODE = False

def set_indoor_mode():
    global INDOOR_MODE
    INDOOR_MODE = True
    print(f"⚠️ [{DRONE_ID}] SETTING INDOOR MODE (Safety Checks Disabled + GPS Bypass)")
    with mavlink_lock:
        drone.mav.param_set_send(drone.target_system, drone.target_component, b'ARMING_CHECK', 0, mavutil.mavlink.MAV_PARAM_TYPE_INT32)
        drone.mav.param_set_send(drone.target_system, drone.target_component, b'FS_THR_ENABLE', 0, mavutil.mavlink.MAV_PARAM_TYPE_INT32)
        drone.mav.param_set_send(drone.target_system, drone.target_component, b'FS_GCS_ENABLE', 0, mavutil.mavlink.MAV_PARAM_TYPE_INT32)
        drone.mav.param_set_send(drone.target_system, drone.target_component, b'DISARM_DELAY', 0, mavutil.mavlink.MAV_PARAM_TYPE_INT32)
        drone.mav.param_set_send(drone.target_system, drone.target_component, b'MOT_SPIN_ARM', 0.10, mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
        # Zero RC throttle (CH3 = 1000)
        drone.mav.rc_channels_override_send(drone.target_system, drone.target_component, 1500, 1500, 1000, 1500, 0, 0, 0, 0)

def override_rc(channels):
    pwm = [65535] * 8
    for i, val in enumerate(channels):
        if i < 8: pwm[i] = int(val)
    print(f"🎮 [{DRONE_ID}] RC OVERRIDE: {pwm}")
    with mavlink_lock:
        drone.mav.rc_channels_override_send(drone.target_system, drone.target_component, *pwm)

def upload_mission_to_fc(waypoints, speed_limit, height_limit, auto_start=False, end_action="RTL", launch_delay=0.0):
    global MISSION_ITEMS, MISSION_UPLOAD_IN_PROGRESS, AUTO_START_MISSION, AUTO_START_DELAY
    print(f"📤 [{DRONE_ID}] Uploading {len(waypoints)} points with Speed={speed_limit}m/s, Height={height_limit}ft, EndAction={end_action}, AutoStart={auto_start}")
    
    cruise_alt_m = float(height_limit) * 0.3048
    drop_alt_m = 1.524  # 5 feet
    
    seen = set()
    unique_wps = []
    for wp in waypoints:
        lat = wp.get('lat', 0)
        lng = wp.get('lng') if 'lng' in wp else wp.get('lon', 0)
        # Check if individual waypoint specifies a custom deconflicted altitude
        wp_alt = float(wp.get('alt', cruise_alt_m))
        key = (round(lat, 5), round(lng, 5))
        if key not in seen:
            seen.add(key)
            unique_wps.append({'lat': lat, 'lng': lng, 'alt': wp_alt})
    waypoints = unique_wps
    print(f"   [{DRONE_ID}] After dedup: {len(waypoints)} unique points")
    
    MISSION_ITEMS = []
    
    # Seq 0: Home Position
    MISSION_ITEMS.append({
        "cmd": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
        "param1": 0, "param2": 0, "param3": 0, "param4": 0,
        "lat": DRONE_DATA.get('lat', 0),
        "lng": DRONE_DATA.get('lon', 0),
        "alt": 0
    })
    
    # Seq 1: Auto Takeoff to cruise altitude
    MISSION_ITEMS.append({
        "cmd": mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
        "param1": 0, "param2": 0, "param3": 0, "param4": 0,
        "lat": 0, "lng": 0, "alt": cruise_alt_m
    })
    
    # Seq 2: Speed Limit
    MISSION_ITEMS.append({
        "cmd": mavutil.mavlink.MAV_CMD_DO_CHANGE_SPEED,
        "param1": 1, "param2": float(speed_limit), "param3": -1, "param4": 0,
        "lat": 0, "lng": 0, "alt": 0
    })
    
    # Waypoints
    for wp in waypoints:
        wp_target_alt = wp.get('alt', cruise_alt_m)
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
            "param1": 3, "param2": 0, "param3": 0, "param4": 0,
            "lat": wp['lat'], "lng": wp['lng'], "alt": wp_target_alt
        })
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
            "param1": 0, "param2": 0, "param3": 0, "param4": 0,
            "lat": wp['lat'], "lng": wp['lng'], "alt": drop_alt_m
        })
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_DO_SET_SERVO,
            "param1": 9, "param2": 2000, "param3": 0, "param4": 0,
            "lat": 0, "lng": 0, "alt": 0
        })
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_CONDITION_DELAY,
            "param1": 2, "param2": 0, "param3": 0, "param4": 0,
            "lat": 0, "lng": 0, "alt": 0
        })
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_DO_SET_SERVO,
            "param1": 9, "param2": 1000, "param3": 0, "param4": 0,
            "lat": 0, "lng": 0, "alt": 0
        })
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_CONDITION_DELAY,
            "param1": 1, "param2": 0, "param3": 0, "param4": 0,
            "lat": 0, "lng": 0, "alt": 0
        })
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
            "param1": 0, "param2": 0, "param3": 0, "param4": 0,
            "lat": wp['lat'], "lng": wp['lng'], "alt": wp_target_alt
        })
        
    # Collision-Free Return & Landing at Launch Point:
    home_lat = DRONE_DATA.get('lat', 0)
    home_lon = DRONE_DATA.get('lon', 0)
    
    if end_action == "LAND_AT_END":
        # Land on-site at final waypoint
        last_lat = waypoints[-1]['lat'] if waypoints else home_lat
        last_lng = waypoints[-1]['lng'] if waypoints else home_lon
        MISSION_ITEMS.append({
            "cmd": mavutil.mavlink.MAV_CMD_NAV_LAND,
            "param1": 0, "param2": 0, "param3": 0, "param4": 0,
            "lat": last_lat, "lng": last_lng, "alt": 0
        })
    else:
        # Standard: Return directly to Launch Point and Land
        # Step A: Fly back to launch coordinates at assigned deconflicted cruise altitude (avoids mid-air collision in transit)
        if home_lat != 0 and home_lon != 0:
            MISSION_ITEMS.append({
                "cmd": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
                "param1": 0, "param2": 0, "param3": 0, "param4": 0,
                "lat": home_lat, "lng": home_lon, "alt": cruise_alt_m
            })
            # Step B: Perform vertical landing straight down onto launch spot
            MISSION_ITEMS.append({
                "cmd": mavutil.mavlink.MAV_CMD_NAV_LAND,
                "param1": 0, "param2": 0, "param3": 0, "param4": 0,
                "lat": home_lat, "lng": home_lon, "alt": 0
            })
        else:
            # Fallback to RTL if home GPS wasn't locked prior to upload
            MISSION_ITEMS.append({
                "cmd": mavutil.mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH,
                "param1": 0, "param2": 0, "param3": 0, "param4": 0,
                "lat": 0, "lng": 0, "alt": 0
            })
    
    MISSION_UPLOAD_IN_PROGRESS = True
    AUTO_START_MISSION = auto_start
    AUTO_START_DELAY = launch_delay
    
    with mavlink_lock:
        drone.mav.mission_clear_all_send(drone.target_system, drone.target_component)
    time.sleep(0.2)
    with mavlink_lock:
        drone.mav.mission_count_send(drone.target_system, drone.target_component, len(MISSION_ITEMS))

def send_mission_item(seq):
    if seq < len(MISSION_ITEMS):
        item = MISSION_ITEMS[seq]
        cmd = item['cmd']
        print(f"   [{DRONE_ID}] sending Item {seq}: Cmd={cmd} Lat={item['lat']}, Lng={item['lng']}, Alt={item['alt']}")
        
        non_nav_cmds = (
            mavutil.mavlink.MAV_CMD_DO_CHANGE_SPEED, 
            mavutil.mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH,
            mavutil.mavlink.MAV_CMD_DO_SET_SERVO,
            mavutil.mavlink.MAV_CMD_CONDITION_DELAY
        )
        frame = mavutil.mavlink.MAV_FRAME_MISSION if cmd in non_nav_cmds else mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
        is_current = 1 if seq == 0 else 0
        
        with mavlink_lock:
            drone.mav.mission_item_int_send(
                drone.target_system, drone.target_component,
                seq,
                frame,
                cmd,
                is_current, 1,
                item.get('param1', 0),
                item.get('param2', 0),
                item.get('param3', 0),
                item.get('param4', 0),
                int(item.get('lat', 0) * 1e7),
                int(item.get('lng', 0) * 1e7),
                item.get('alt', 0)
            )

def handle_takeoff_command(alt):
    try:
        print(f"🛫 [{DRONE_ID}] TAKEOFF sequence starting (alt={alt}m)...")
        for _ in range(10):
            if DRONE_DATA.get('lat', 0) != 0 and DRONE_DATA.get('lon', 0) != 0:
                break
            time.sleep(0.1)
        
        lat = float(DRONE_DATA.get('lat', 0))
        lon = float(DRONE_DATA.get('lon', 0))
        
        if (lat == 0 or lon == 0) and not INDOOR_MODE:
            print("❌ TAKEOFF aborted: No valid GPS position (lat/lon=0)")
            return
        
        current_mode = DRONE_DATA.get('mode', '')
        if current_mode != 'GUIDED':
            print(f"⚠️ Switching from {current_mode} to GUIDED mode...")
            drone.set_mode('GUIDED')
            time.sleep(1.5)
        
        if DRONE_DATA.get('status') != 'ARMED':
            print("⚠️ Not armed; arming before takeoff...")
            send_arm()
            time.sleep(2)
        
        print(f"🛫 Sending TAKEOFF to {alt}m at ({lat:.6f}, {lon:.6f})")
        with mavlink_lock:
            drone.mav.command_long_send(
                drone.target_system, drone.target_component,
                mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
                0, 0, 0, 0, float('nan'), lat, lon, alt)
    except Exception as e:
        print(f"❌ TAKEOFF Error: {e}")

def wait_for_command_ack(command_id, timeout=3.0):
    global last_ack_cmd, last_ack_result
    start_time = time.time()
    while time.time() - start_time < timeout:
        remaining = timeout - (time.time() - start_time)
        if remaining <= 0:
            break
        if ack_event.wait(timeout=remaining):
            ack_event.clear()
            if last_ack_cmd == command_id:
                return last_ack_result == mavutil.mavlink.MAV_RESULT_ACCEPTED
    return False

def handle_start_mission_command():
    try:
        print(f"   ⚠️ [{DRONE_ID}] Switching to AUTO mode...")
        drone.set_mode('AUTO')
        mode_switched = False
        for _ in range(30):
            if DRONE_DATA.get('mode') == 'AUTO':
                mode_switched = True
                break
            time.sleep(0.1)
            
        if not mode_switched:
            print("❌ START_MISSION aborted: Failed to switch to AUTO mode")
            return
        
        print("   ⚠️ Arming for mission...")
        send_arm()
        armed_ok = wait_for_command_ack(mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, timeout=3.0)
        if not armed_ok:
            print("❌ START_MISSION aborted: ARM command was rejected")
            return
            
        print("🚀 Triggering mission execution (MISSION_START)...")
        with mavlink_lock:
            drone.mav.command_long_send(
                drone.target_system, drone.target_component,
                mavutil.mavlink.MAV_CMD_MISSION_START,
                0, 0, 0, 0, 0, 0, 0, 0)
                
        start_ok = wait_for_command_ack(mavutil.mavlink.MAV_CMD_MISSION_START, timeout=3.0)
        if start_ok:
            print(f"✅ [{DRONE_ID}] Mission started successfully!")
        else:
            print(f"❌ [{DRONE_ID}] START_MISSION warning: Timeout or rejected")
    except Exception as e:
        print(f"❌ START_MISSION Error: {e}")

# --- MQTT HANDLER ---
def process_command_payload(data):
    if not isinstance(data, dict):
        return

    act = str(data.get('act') or data.get('action') or data.get('command') or data.get('cmd') or '').upper()
    msg_type = str(data.get('type') or '').upper()
    
    # Check target: if target specified and not ALL and not DRONE_ID, ignore
    target = data.get('target', 'ALL')
    if target and target != "ALL" and target != DRONE_ID:
        if isinstance(target, list):
            if DRONE_ID not in target:
                return
        else:
            return
            
    if act or msg_type == "COMMAND":
        print(f"⚙️ [{DRONE_ID}] EXECUTING COMMAND: {act} (Target: {target})")
        if act == "ARM": 
            force = bool(data.get('force', True))
            send_arm(force=force)
        elif act == "DISARM":
            force = bool(data.get('force', True))
            send_disarm(force=force)
        elif act == "LAND": 
            drone.set_mode('LAND')
            print(f"🛬 [{DRONE_ID}] LANDING")
        elif act == "RTL": 
            drone.set_mode('RTL')
            print(f"🏠 [{DRONE_ID}] RETURNING TO LAUNCH")
        elif act == "TAKEOFF":
            alt = float(data.get('alt', 10))
            threading.Thread(target=handle_takeoff_command, args=(alt,), daemon=True).start()
        elif act == "INDOOR_MODE": 
            set_indoor_mode()
        elif act == "RC_OVERRIDE": 
            override_rc(data.get('channels', []))
        elif act == "SET_MODE":
            mode = data.get('mode', 'LOITER')
            print(f"⚠️ [{DRONE_ID}] Mode -> {mode}")
            drone.set_mode(mode)
        elif act == "CLEAR_MISSION":
            with mavlink_lock:
                drone.mav.mission_clear_all_send(drone.target_system, drone.target_component)
            print(f"🗑️ [{DRONE_ID}] CLEARED ALL MISSIONS")
        elif act == "START_MISSION":
            threading.Thread(target=handle_start_mission_command, daemon=True).start()
        elif act == "SERVO_OPEN":
            print(f"🔓 [{DRONE_ID}] Opening Servo (AUX1)...")
            with mavlink_lock:
                drone.mav.command_long_send(
                    drone.target_system, drone.target_component,
                    mavutil.mavlink.MAV_CMD_DO_SET_SERVO,
                    0, 9, 2000, 0, 0, 0, 0, 0)
        elif act == "SERVO_CLOSE":
            print(f"🔒 [{DRONE_ID}] Closing Servo (AUX1)...")
            with mavlink_lock:
                drone.mav.command_long_send(
                    drone.target_system, drone.target_component,
                    mavutil.mavlink.MAV_CMD_DO_SET_SERVO,
                    0, 9, 1000, 0, 0, 0, 0, 0)
    elif msg_type == "MISSION_UPLOAD":
        speed = float(data.get('speed_limit', 5))
        height = float(data.get('height_limit', 30))
        auto_start = bool(data.get('auto_start', False) or data.get('auto_launch', False))
        end_action = str(data.get('end_action', 'RTL')).upper()
        launch_delay = float(data.get('launch_delay', 0.0))
        upload_mission_to_fc(data.get('points', []), speed, height, auto_start=auto_start, end_action=end_action, launch_delay=launch_delay)

def on_message(client, userdata, msg):
    try:
        payload = msg.payload.decode()
        print(f"📩 [{DRONE_ID}] Received MQTT [{msg.topic}]: {payload}")
        data = json.loads(payload)
        process_command_payload(data)
    except Exception as e:
        print(f"❌ MQTT Message Error: {e}")

def delayed_start_mission(delay_sec):
    if delay_sec > 0:
        print(f"⏳ [{DRONE_ID}] Waiting launch delay of {delay_sec:.1f}s for collision buffer...")
        time.sleep(delay_sec)
    handle_start_mission_command()

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        print(f"✅ Connected to GCS MQTT Broker ({BROKER_IP})")
        # Subscribe to targeted topics and swarm topics
        client.subscribe(TOPIC_MISSION_TARGET)
        client.subscribe(TOPIC_COMMAND_TARGET)
        client.subscribe(TOPIC_SWARM_COMMAND)
        client.subscribe(TOPIC_SWARM_MISSION)
        if DRONE_ID in ("scout", "drone-1"):
            client.subscribe(TOPIC_LEGACY_MISSION)
        
        # Publish initial online status
        client.publish(TOPIC_STATUS, json.dumps({"drone_id": DRONE_ID, "status": "ONLINE", "name": DRONE_NAME}), retain=True)
    else:
        print(f"❌ Connection Failed: Code {rc}")

# Configure Last Will & Testament (LWT)
client.will_set(TOPIC_STATUS, json.dumps({"drone_id": DRONE_ID, "status": "OFFLINE"}), qos=1, retain=True)
client.on_connect = on_connect
client.on_message = on_message

while True:
    try:
        client.connect(BROKER_IP, BROKER_PORT, 60)
        break
    except Exception as e:
        print(f"⚠️ MQTT Connection Failed: {e}. Retrying in 5 seconds...")
        time.sleep(5)

# --- VISION & TARGETING THREAD ---
def vision_loop():
    if C12Driver is None or YOLO is None:
        print("⚠️ Vision libraries not installed. Skipping YOLO detection.")
        return
        
    print("🤖 Initializing C12 Gimbal & YOLOv8...")
    gimbal = C12Driver(ip="192.168.144.108", local_ip="192.168.144.20")
    gimbal.enable_attitude_push(True)
    time.sleep(0.5)
    
    # Set gimbal to -45 degrees pitch
    gimbal.goto_pitch(-45.0)
    gimbal.goto_yaw(0.0)
    
    stream = C12VideoStream(rtsp_url="rtsp://192.168.144.108:554/stream=1", use_udp=True)
    try:
        model = YOLO('yolov8n.pt')
    except Exception as e:
        print(f"⚠️ Failed to load YOLO model: {e}")
        return
    
    HFOV = 90.0
    VFOV = 60.0
    
    last_lrf_query = 0.0
    
    while True:
        # Query LRF every 500ms
        if time.time() - last_lrf_query > 0.5:
            gimbal.query_laser_ranging()
            last_lrf_query = time.time()
            
        ret, frame = stream.read()
        if not ret or frame is None:
            time.sleep(0.05)
            continue
            
        h, w = frame.shape[:2]
        
        # Run YOLO inference only if flying (alt > 3m) to save CPU on the ground
        best_box = None
        if DRONE_DATA.get("alt", 0) >= 3.0:
            results = model(frame, classes=[0], conf=0.40, verbose=False)
            
            max_area = 0
            for r in results:
                for box in r.boxes:
                    x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
                    conf = float(box.conf[0].cpu().numpy())
                    area = (x2 - x1) * (y2 - y1)
                    if area > max_area:
                        max_area = area
                        best_box = (int(x1), int(y1), int(x2), int(y2), conf)
                        
        if best_box:
            x1, y1, x2, y2, conf = best_box
            tx = (x1 + x2) // 2
            ty = (y1 + y2) // 2
            
            # Calculate angles
            dx = tx - (w / 2.0)
            dy = ty - (h / 2.0)
            
            alpha_x = dx * (HFOV / w)
            alpha_y = dy * (VFOV / h)
            
            # Use live gimbal pitch from telemetry for absolute accuracy.
            # If telemetry hasn't arrived yet (pitch == 0.0), fallback to manual tilt calculation.
            drone_pitch = DRONE_DATA.get("pitch", 0.0)
            if gimbal.pitch != 0.0:
                cam_pitch = gimbal.pitch
            else:
                cam_pitch = -45.0 + drone_pitch
                
            cam_yaw = gimbal.yaw
            
            # Target pitch: y increases downwards, so +dy means target is lower -> pitch should be more negative
            target_pitch = cam_pitch - alpha_y
            
            # Absolute yaw of camera = drone heading + gimbal yaw + pixel yaw offset
            abs_yaw = DRONE_DATA.get("heading", 0) + cam_yaw + alpha_x
            
            alt = DRONE_DATA.get("alt", 0)
            lrf_dist = gimbal.laser_distance_m
            
            ground_dist = 0
            if lrf_dist > 1.0:
                # Use highly accurate Laser Rangefinder slant distance
                # Horizontal ground distance = Slant Distance * cos(pitch)
                ground_dist = lrf_dist * math.cos(math.radians(abs(target_pitch)))
            elif alt > 0 and target_pitch < -1.0:
                # Fallback to barometric/GPS altitude trigonometry if LRF fails
                ground_dist = alt / math.tan(math.radians(abs(target_pitch)))
                
            if ground_dist > 0:
                lat = DRONE_DATA.get("lat", 0)
                lon = DRONE_DATA.get("lon", 0)
                
                # Haversine offsets
                # 1 degree lat = 111320 meters
                delta_lat = ground_dist * math.cos(math.radians(abs_yaw)) / 111320.0
                delta_lon = ground_dist * math.sin(math.radians(abs_yaw)) / (111320.0 * math.cos(math.radians(lat)))
                
                target_lat = lat + delta_lat
                target_lon = lon + delta_lon
                
                detection_payload = {
                    "drone_id": DRONE_ID,
                    "target_lat": target_lat,
                    "target_lon": target_lon,
                    "confidence": round(conf * 100, 1),
                    "distance_m": round(ground_dist, 1),
                    "lrf_active": lrf_dist > 1.0,
                    "timestamp": time.time()
                }
                
                client.publish(f"skylink/drone/{DRONE_ID}/detections", json.dumps(detection_payload))
                print(f"👁️ [{DRONE_ID}] Person Detected! Ground Dist: {ground_dist:.1f}m (LRF: {'YES' if lrf_dist > 1.0 else 'NO'}) -> Lat/Lon: {target_lat:.6f}, {target_lon:.6f}")
                
            # Draw bounding box for the live video stream
            cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), (0, 255, 0), 2)
            cv2.putText(frame, f"PERSON {conf*100:.0f}%", (int(x1), max(20, int(y1)-10)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
            
        # Broadcast the live video frame over MQTT
        try:
            resized_frame = cv2.resize(frame, (640, 360))
            _, buffer = cv2.imencode('.jpg', resized_frame, [cv2.IMWRITE_JPEG_QUALITY, 35])
            b64_img = base64.b64encode(buffer).decode('utf-8')
            
            video_payload = {
                "drone_id": DRONE_ID,
                "timestamp": time.time(),
                "frame": b64_img
            }
            client.publish(f"skylink/drone/{DRONE_ID}/video", json.dumps(video_payload), qos=0)
        except Exception as e:
            pass # Suppress encoding errors
                
        time.sleep(0.5) # Run at ~2 FPS to save CPU

threading.Thread(target=vision_loop, daemon=True).start()

client.loop_start()

# --- MAIN LOOP (Single Threaded MAVLink + Telemetry Dispatch) ---
last_telem_send = time.time()

try:
    while True:
        try:
            msg = drone.recv_match(blocking=False)
        except Exception:
            time.sleep(0.005)
            continue

        if msg:
            if msg.get_srcSystem() != drone.target_system:
                continue
                
            mtype = msg.get_type()
            
            if mtype == 'HEARTBEAT':
                LAST_HEARTBEAT = time.time()
                is_armed = msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED
                DRONE_DATA["status"] = "ARMED" if is_armed else "DISARMED"
                cid = msg.custom_mode
                DRONE_DATA["mode"] = COPTER_MODES.get(cid, str(cid))
                
            elif mtype == 'GLOBAL_POSITION_INT':
                DRONE_DATA["lat"] = msg.lat / 1e7
                DRONE_DATA["lon"] = msg.lon / 1e7
                DRONE_DATA["alt"] = msg.relative_alt / 1000.0
                
            elif mtype == 'SYS_STATUS':
                DRONE_DATA["bat"] = msg.battery_remaining
                DRONE_DATA["bat_voltage"] = msg.voltage_battery / 1000.0 if msg.voltage_battery != 65535 else 0
                DRONE_DATA["bat_current"] = msg.current_battery / 100.0 if msg.current_battery != -1 else 0
                
                if DRONE_DATA["bat_current"] > 0.1:
                    remaining_mah = BATTERY_CAPACITY_MAH * (DRONE_DATA["bat"] / 100.0)
                    time_hours = remaining_mah / (DRONE_DATA["bat_current"] * 1000)
                    DRONE_DATA["bat_time_min"] = round(time_hours * 60, 1)
                else:
                    DRONE_DATA["bat_time_min"] = 0
                
            elif mtype == 'VFR_HUD':
                DRONE_DATA["speed"] = round(msg.groundspeed, 1)
                DRONE_DATA["heading"] = msg.heading
                
            elif mtype == 'ATTITUDE':
                DRONE_DATA["pitch"] = math.degrees(msg.pitch)
            
            elif mtype == 'GPS_RAW_INT':
                DRONE_DATA["gps_sats"] = msg.satellites_visible
                DRONE_DATA["gps_fix"] = msg.fix_type
                
            elif mtype == 'COMMAND_ACK':
                res_text = MAV_RESULT_NAMES.get(msg.result, str(msg.result))
                print(f"🔔 [{DRONE_ID}] ACK Received: Cmd={msg.command} Res={msg.result} ({res_text})")
                last_ack_cmd = msg.command
                last_ack_result = msg.result
                ack_event.set()
            
            elif mtype == 'STATUSTEXT':
                print(f"🤖 [{DRONE_ID}] FC MSG: {msg.text}")
                
            elif mtype == 'MISSION_REQUEST':
                seq = msg.seq
                print(f"   [{DRONE_ID}] FC Requesting WP {seq}")
                send_mission_item(seq)
            
            elif mtype == 'MISSION_ACK':
                if MISSION_UPLOAD_IN_PROGRESS:
                    if msg.type == mavutil.mavlink.MAV_MISSION_ACCEPTED:
                        print(f"✅ [{DRONE_ID}] Mission Upload Complete!")
                        MISSION_UPLOAD_IN_PROGRESS = False
                        if AUTO_START_MISSION:
                            delay = globals().get('AUTO_START_DELAY', 0.0)
                            print(f"🚀 [{DRONE_ID}] Auto-starting mission (Launch delay: {delay:.1f}s)...")
                            threading.Thread(target=delayed_start_mission, args=(delay,), daemon=True).start()
                            AUTO_START_MISSION = False
                    else:
                        if msg.type == 13:
                            print(f"⚠️ [{DRONE_ID}] Duplicate WP sequence ACK (ignoring)")
                        else:
                            print(f"❌ [{DRONE_ID}] Mission Upload Failed: Error {msg.type}")
                            MISSION_UPLOAD_IN_PROGRESS = False
                            AUTO_START_MISSION = False

        # Periodic Telemetry Publish
        if time.time() - last_telem_send > 0.5:
            DRONE_DATA["drone_id"] = DRONE_ID
            DRONE_DATA["name"] = DRONE_NAME
            DRONE_DATA["timestamp"] = time.time()
            client.publish(TOPIC_TELEM, json.dumps(DRONE_DATA))
            last_telem_send = time.time()
            
        time.sleep(0.001)

except KeyboardInterrupt:
    print(f"🚨 [{DRONE_ID}] Agent Stopped")
    client.publish(TOPIC_STATUS, json.dumps({"drone_id": DRONE_ID, "status": "OFFLINE"}), retain=True)
    client.disconnect()
