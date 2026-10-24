from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_socketio import SocketIO
import paho.mqtt.client as mqtt
import json
import os
import time
import threading

app = Flask(__name__)
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

BROKER = os.getenv('MQTT_BROKER', 'mqtt')
BROKER_PORT = int(os.getenv('MQTT_PORT', 1883))

# Dynamic Swarm Topics
TOPIC_SWARM_TELEM_WILDCARD = "skylink/drone/+/telemetry"
TOPIC_SWARM_STATUS_WILDCARD = "skylink/drone/+/status"
TOPIC_SWARM_COMMAND = "skylink/swarm/command"
TOPIC_SWARM_MISSION = "skylink/swarm/mission"
TOPIC_LEGACY_TELEM = "skylink/scout/telemetry"
TOPIC_LEGACY_MISSION = "skylink/scout/mission"

# Swarm Palette for dynamic visual assignment in GCS
SWARM_COLORS = [
    "#3b82f6", # Blue
    "#10b981", # Emerald
    "#8b5cf6", # Purple
    "#f59e0b", # Amber
    "#f43f5e", # Rose
    "#06b6d4", # Cyan
    "#ec4899", # Pink
    "#14b8a6", # Teal
    "#eab308", # Yellow
    "#6366f1"  # Indigo
]

# Thread-safe in-memory swarm registry (RLock to allow re-entrant acquires)
swarm_lock = threading.RLock()
SWARM_STATE = {}
# Structure of SWARM_STATE:
# {
#    "drone-1": {
#        "drone_id": "drone-1",
#        "name": "Drone 1",
#        "sysid": 1,
#        "color": "#3b82f6",
#        "online": True,
#        "last_seen": 1690000000.0,
#        "data": { ...telemetry... }
#    }
# }

def get_or_create_drone_entry(drone_id, name=None, sysid=1):
    with swarm_lock:
        if drone_id not in SWARM_STATE:
            assigned_color = SWARM_COLORS[len(SWARM_STATE) % len(SWARM_COLORS)]
            SWARM_STATE[drone_id] = {
                "drone_id": drone_id,
                "name": name or drone_id.replace("-", " ").title(),
                "sysid": sysid,
                "color": assigned_color,
                "online": True,
                "last_seen": time.time(),
                "data": {
                    "drone_id": drone_id,
                    "name": name or drone_id.replace("-", " ").title(),
                    "lat": 0, "lon": 0, "alt": 0,
                    "bat": 0, "bat_voltage": 0, "bat_current": 0, "bat_time_min": 0,
                    "gps_sats": 0, "status": "DISARMED", "speed": 0, "mode": "UNKNOWN",
                    "heading": 0
                }
            }
            print(f"✨ [SWARM AUTO-DISCOVERY] Registered new drone: {drone_id} with color {assigned_color}")
        return SWARM_STATE[drone_id]

# --- MQTT CALLBACKS ---
def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        print(f"✅ Backend Connected to MQTT Broker ({BROKER}:{BROKER_PORT})")
        client.subscribe(TOPIC_SWARM_TELEM_WILDCARD)
        client.subscribe(TOPIC_SWARM_STATUS_WILDCARD)
        client.subscribe(TOPIC_LEGACY_TELEM)
        client.subscribe("skylink/drone/+/video")
        client.subscribe("skylink/drone/+/detections")
        print(f"👂 Subscribed to Wildcard Swarm Topics: {TOPIC_SWARM_TELEM_WILDCARD}, and Video/Detections")
    else:
        print(f"❌ Backend MQTT Connect Failed: Code {rc}")

def on_message(client, userdata, msg):
    try:
        topic = msg.topic
        payload_str = msg.payload.decode()
        data = json.loads(payload_str)
        
        # Determine Drone ID from topic or payload
        # skylink/drone/<drone_id>/telemetry
        parts = topic.split('/')
        if len(parts) >= 4 and parts[1] == "drone":
            drone_id = parts[2]
            action = parts[3]
        elif "scout" in topic:
            drone_id = "scout"
            action = "telemetry"
        else:
            drone_id = data.get("drone_id", "drone-1")
            action = "telemetry"
            
        drone_name = data.get("name", drone_id.replace("-", " ").title())
        sysid = data.get("sysid", 1)
        
        if action == "telemetry":
            now = time.time()
            with swarm_lock:
                entry = get_or_create_drone_entry(drone_id, drone_name, sysid)
                entry["online"] = True
                entry["last_seen"] = now
                entry["data"] = data
                entry["name"] = drone_name
                drone_snapshot = {
                    "drone_id": drone_id,
                    "name": drone_name,
                    "color": entry["color"],
                    "online": True,
                    "data": data,
                    "last_seen": now
                }
            
            # Emit telemetry update for this drone
            socketio.emit('telemetry_update', {
                "drone": drone_id,
                "drone_id": drone_id,
                "color": drone_snapshot["color"],
                "data": data
            })
            
        elif action == "status":
            status_val = data.get("status", "ONLINE")
            with swarm_lock:
                entry = get_or_create_drone_entry(drone_id, drone_name, sysid)
                entry["online"] = (status_val == "ONLINE")
                entry["last_seen"] = time.time()
                
            socketio.emit('drone_status_change', {
                "drone_id": drone_id,
                "online": (status_val == "ONLINE"),
                "status": status_val
            })
            
        elif action == "video":
            # Pass the video frame payload directly to the frontend
            socketio.emit('video_frame', data)
            
        elif action == "detections":
            # Pass YOLO detections to the frontend map/dashboard
            socketio.emit('detection_update', data)
            
    except Exception as e:
        print(f"❌ Error processing MQTT message: {e}")

mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

# --- WATCHDOG TASK (Monitors Heartbeat Liveness & Broadcasts Swarm State) ---
def swarm_watchdog():
    while True:
        try:
            time.sleep(1.0)
            now = time.time()
            active_list = []
            
            with swarm_lock:
                for drone_id, drone in SWARM_STATE.items():
                    # If no message for > 4.0 seconds, mark as offline
                    is_active = (now - drone["last_seen"] < 4.0)
                    if drone["online"] != is_active:
                        drone["online"] = is_active
                    active_list.append({
                        "drone_id": drone["drone_id"],
                        "name": drone["name"],
                        "sysid": drone.get("sysid", 1),
                        "color": drone["color"],
                        "online": drone["online"],
                        "last_seen": drone["last_seen"],
                        "data": drone["data"]
                    })
            
            # Emit periodic swarm state snapshot
            socketio.emit('swarm_update', {
                "count": len(active_list),
                "online_count": sum(1 for d in active_list if d["online"]),
                "drones": active_list
            })
            
        except Exception as e:
            print(f"⚠️ Watchdog Error: {e}")

# --- COMMAND ROUTING HELPERS ---
def dispatch_command(act, payload_extra=None, target="ALL"):
    """
    Publishes command either to swarm broadcast or specific drone topic.
    """
    act_str = str(act).upper()
    payload = {
        "type": "COMMAND", 
        "act": act_str, 
        "action": act_str, 
        "target": target or "ALL"
    }
    if payload_extra:
        payload.update(payload_extra)
    payload["act"] = act_str
    payload["action"] = act_str
    payload["target"] = target or "ALL"
    payload_json = json.dumps(payload)
    
    if target == "ALL" or not target:
        mqtt_client.publish(TOPIC_SWARM_COMMAND, payload_json)
        mqtt_client.publish(TOPIC_LEGACY_MISSION, payload_json)
        # Also broadcast to all registered active drones directly
        with swarm_lock:
            for drone_id in SWARM_STATE.keys():
                mqtt_client.publish(f"skylink/drone/{drone_id}/command", payload_json)
                mqtt_client.publish(f"skylink/drone/{drone_id}/mission", payload_json)
    elif isinstance(target, list):
        for drone_id in target:
            mqtt_client.publish(f"skylink/drone/{drone_id}/command", payload_json)
            mqtt_client.publish(f"skylink/drone/{drone_id}/mission", payload_json)
    else:
        # Single targeted drone
        mqtt_client.publish(f"skylink/drone/{target}/command", payload_json)
        mqtt_client.publish(f"skylink/drone/{target}/mission", payload_json)
        if target == "scout":
            mqtt_client.publish(TOPIC_LEGACY_MISSION, payload_json)

# --- SWARM REST API ROUTES ---

@app.route('/api/swarm/drones', methods=['GET'])
def get_swarm_drones():
    with swarm_lock:
        drone_list = list(SWARM_STATE.values())
    return jsonify({
        "status": "success",
        "count": len(drone_list),
        "drones": drone_list
    })

@app.route('/api/swarm/command', methods=['POST'])
def handle_swarm_command():
    data = request.json or {}
    act = data.get('act') or data.get('action')
    if not act:
        return jsonify({"status": "error", "message": "Missing 'act' parameter"}), 400
    target = data.get('target', 'ALL')
    dispatch_command(act, payload_extra=data, target=target)
    return jsonify({"status": "success", "act": act, "target": target})

@app.route('/api/swarm/distribute_mission', methods=['POST'])
def distribute_swarm_mission():
    """
    Distributes survey waypoints with spatial sectoring, altitude deconfliction,
    staggered launch delays, and automated takeoff->mission->landing execution.
    """
    data = request.json or {}
    waypoints = data.get('waypoints', [])
    speed_limit = float(data.get('speed_limit', 5))
    height_limit = float(data.get('height_limit', 30))
    target_drones = data.get('target_drones', None)
    auto_launch = bool(data.get('auto_launch', True) or data.get('auto_start', True))
    end_action = str(data.get('end_action', 'RTL')).upper() # 'RTL' (return to launch point & land) or 'LAND_AT_END'
    altitude_step_ft = float(data.get('altitude_step_ft', 8.0)) # ~2.5m separation
    stagger_delay_sec = float(data.get('stagger_delay_sec', 3.0)) # 3s delay between takeoffs
    
    if not waypoints:
        return jsonify({"status": "error", "message": "No waypoints provided"}), 400
        
    with swarm_lock:
        if target_drones:
            selected_drones = [d for d in target_drones if d in SWARM_STATE and SWARM_STATE[d]["online"]]
        else:
            selected_drones = [d_id for d_id, d in SWARM_STATE.items() if d["online"]]
            
    if not selected_drones:
        selected_drones = list(SWARM_STATE.keys()) or ["drone-1"]
        
    num_drones = len(selected_drones)
    total_wps = len(waypoints)
    
    # --- SPATIAL SECTORING & COLLISION AVOIDANCE ---
    # Determine dominant axis of dispersion to partition without path crossing
    lats = [wp.get('lat', 0) for wp in waypoints]
    lngs = [wp.get('lng') if 'lng' in wp else wp.get('lon', 0) for wp in waypoints]
    
    lat_span = max(lats) - min(lats) if lats else 0
    lng_span = max(lngs) - min(lngs) if lngs else 0
    
    # Sort waypoints along principal axis to create discrete geographic sectors
    if lng_span >= lat_span:
        sorted_wps = sorted(waypoints, key=lambda p: (p.get('lng', p.get('lon', 0)), p.get('lat', 0)))
    else:
        sorted_wps = sorted(waypoints, key=lambda p: (p.get('lat', 0), p.get('lng', p.get('lon', 0))))
        
    chunk_size = max(1, (total_wps + num_drones - 1) // num_drones)
    assignments = {}
    
    print(f"🌐 [SWARM DECONFLICTION] Slicing {total_wps} WPs into {num_drones} sectors with {altitude_step_ft}ft altitude steps")
    
    for i, drone_id in enumerate(selected_drones):
        start_idx = i * chunk_size
        end_idx = min(start_idx + chunk_size, total_wps)
        sector_wps = sorted_wps[start_idx:end_idx]
        
        # Deconflicted altitude layer for this drone
        deconflicted_height = height_limit + (i * altitude_step_ft)
        launch_delay = i * stagger_delay_sec
        
        if sector_wps:
            payload = json.dumps({
                "type": "MISSION_UPLOAD",
                "drone_id": drone_id,
                "target": drone_id,
                "points": sector_wps,
                "speed_limit": speed_limit,
                "height_limit": deconflicted_height,
                "auto_start": auto_launch,
                "end_action": end_action,
                "launch_delay": launch_delay
            })
            mqtt_client.publish(f"skylink/drone/{drone_id}/mission", payload)
            assignments[drone_id] = {
                "sector_index": i + 1,
                "count": len(sector_wps),
                "deconflicted_height_ft": deconflicted_height,
                "launch_delay_sec": launch_delay,
                "end_action": end_action,
                "auto_launch": auto_launch,
                "start_idx": start_idx,
                "end_idx": end_idx
            }
            
    return jsonify({
        "status": "success",
        "distributed_drones": selected_drones,
        "total_points": total_wps,
        "auto_launch": auto_launch,
        "end_action": end_action,
        "assignments": assignments
    })

# --- PER-DRONE TARGETED ROUTES ---

@app.route('/api/drones/<drone_id>/command', methods=['POST'])
def direct_drone_command(drone_id):
    data = request.json or {}
    act = data.get('act')
    if not act:
        return jsonify({"status": "error", "message": "Missing 'act'"}), 400
    dispatch_command(act, payload_extra=data, target=drone_id)
    return jsonify({"status": "success", "drone_id": drone_id, "act": act})

@app.route('/api/drones/<drone_id>/upload_mission', methods=['POST'])
def direct_drone_mission(drone_id):
    data = request.json or {}
    waypoints = data.get('waypoints', [])
    payload = json.dumps({
        "type": "MISSION_UPLOAD",
        "drone_id": drone_id,
        "target": drone_id,
        "points": waypoints,
        "speed_limit": data.get('speed_limit', 5),
        "height_limit": data.get('height_limit', 30)
    })
    mqtt_client.publish(f"skylink/drone/{drone_id}/mission", payload)
    return jsonify({"status": "Uploaded", "drone_id": drone_id, "count": len(waypoints)})

# --- BACKWARD-COMPATIBLE LEGACY ROUTES (Enhanced for Swarm Target Support) ---

@app.route('/upload_mission', methods=['POST'])
def upload_mission():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    waypoints = data.get('waypoints', [])
    
    if target == 'ALL' and len(SWARM_STATE) > 1:
        # Auto-distribute if multiple drones are present and target is ALL
        return distribute_swarm_mission()
    
    payload = json.dumps({
        "type": "MISSION_UPLOAD", 
        "target": target,
        "points": waypoints,
        "speed_limit": data.get('speed_limit', 5),
        "height_limit": data.get('height_limit', 30)
    })
    
    if target == 'ALL':
        mqtt_client.publish(TOPIC_SWARM_MISSION, payload)
        mqtt_client.publish(TOPIC_LEGACY_MISSION, payload)
    else:
        mqtt_client.publish(f"skylink/drone/{target}/mission", payload)
    return jsonify({"status": "Uploaded", "target": target})

@app.route('/arm', methods=['POST'])
def arm_drone():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("ARM", payload_extra=data, target=target)
    return jsonify({"status": "ARM Command Sent", "target": target})

@app.route('/disarm', methods=['POST'])
def disarm_drone():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("DISARM", payload_extra=data, target=target)
    return jsonify({"status": "DISARM Command Sent", "target": target})

@app.route('/takeoff', methods=['POST'])
def takeoff_drone():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    alt = data.get('alt', 10)
    dispatch_command("TAKEOFF", payload_extra={"alt": alt}, target=target)
    return jsonify({"status": f"TAKEOFF Command Sent (alt={alt}m)", "target": target})

@app.route('/land', methods=['POST'])
def land_drone():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("LAND", payload_extra=data, target=target)
    return jsonify({"status": "LAND Command Sent", "target": target})

@app.route('/rtl', methods=['POST'])
def rtl_drone():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("RTL", payload_extra=data, target=target)
    return jsonify({"status": "RTL Command Sent", "target": target})

@app.route('/clear_mission', methods=['POST'])
def clear_mission():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("CLEAR_MISSION", payload_extra=data, target=target)
    return jsonify({"status": "Clear Mission Sent", "target": target})

@app.route('/start_mission', methods=['POST'])
def start_mission():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("START_MISSION", payload_extra=data, target=target)
    return jsonify({"status": "Start Mission Sent", "target": target})

@app.route('/servo_open', methods=['POST'])
def servo_open():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("SERVO_OPEN", payload_extra=data, target=target)
    return jsonify({"status": "Servo Open Sent", "target": target})

@app.route('/servo_close', methods=['POST'])
def servo_close():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("SERVO_CLOSE", payload_extra=data, target=target)
    return jsonify({"status": "Servo Close Sent", "target": target})

@app.route('/indoor_mode', methods=['POST'])
def indoor_mode():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    dispatch_command("INDOOR_MODE", payload_extra=data, target=target)
    return jsonify({"status": "INDOOR MODE SET", "target": target})

@app.route('/set_mode', methods=['POST'])
def set_flight_mode():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    mode = data.get('mode', 'LOITER')
    dispatch_command("SET_MODE", payload_extra={"mode": mode}, target=target)
    return jsonify({"status": f"Mode {mode} Sent", "target": target})

@app.route('/rc_override', methods=['POST'])
def rc_override():
    data = request.json or {}
    target = data.get('target') or data.get('drone_id') or 'ALL'
    channels = data.get('channels', [])
    dispatch_command("RC_OVERRIDE", payload_extra={"channels": channels}, target=target)
    return jsonify({"status": "RC OVERRIDE SENT", "target": target})

def connect_mqtt_with_retry():
    while True:
        try:
            print(f"🔌 Connecting Backend to Broker: {BROKER}:{BROKER_PORT}...")
            mqtt_client.connect(BROKER, BROKER_PORT, 60)
            mqtt_client.loop_start()
            print(f"✅ Backend MQTT connected to {BROKER}:{BROKER_PORT}")
            break
        except Exception as e:
            print(f"⚠️ Backend MQTT connection failed: {e}. Retrying in 2s...")
            time.sleep(2)

if __name__ == '__main__':
    threading.Thread(target=connect_mqtt_with_retry, daemon=True).start()
    threading.Thread(target=swarm_watchdog, daemon=True).start()
    print("🚀 Starting Flask-SocketIO Swarm Server on port 5000...")
    socketio.run(app, host='0.0.0.0', port=5000, allow_unsafe_werkzeug=True)
