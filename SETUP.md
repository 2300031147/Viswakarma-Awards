# 🚁 ApexSentinel (Auto-Scalable Multi-Agent Drone System)

**Team:** Ravuri Rithesh  
**Objective:** Autonomous Aerial Survey & Multi-Drone Swarm Operation

---

## 🌟 Swarm Architecture & Capabilities

Every edge node runs the **exact same Python script** (`scout_tailscale.py`). The GCS Backend dynamically auto-discovers and registers new drones as soon as they come online, with no manual IP or drone configuration required.

### Key Swarm Features:
1. **Auto-Scalable Edge Nodes**: Every Raspberry Pi runs identical code. Drone IDs are resolved dynamically via `--id`, environment variable `DRONE_ID`, hostname, or MAVLink System ID.
2. **Swarm Auto-Discovery**: Backend subscribes to `skylink/drone/+/telemetry` and registers fleet units with automatic health watchdogs and color coding.
3. **Swarm Grid Partitioning**: Draw an area survey polygon on the map, generate the zigzag grid, and click **"Distribute to Swarm"** $\rightarrow$ automatically slices the mission across all active drones and uploads concurrently.
4. **Mass Broadcast & Direct Targeting**: Send commands to **ALL SWARM** (Mass ARM, Mass Takeoff, Mass Land, Mass RTL) or switch directly to a single drone for granular control (RC Override, Servo drops, Mode selection).

```
   [ Laptop GCS (Docker) ]
   - Mosquitto Broker (:1883)
   - Flask + Socket.IO Backend (:5000)
   - React Multi-Drone Dashboard (:3000)
             |
             +==== Tailscale VPN Mesh Network ====
             |                                  |
     [ Raspberry Pi 1 ]                 [ Raspberry Pi N ]
   scout_tailscale.py --id drone-1     scout_tailscale.py --id drone-N
```

---

## 🚀 Quick Setup Guide

### Phase 1: Laptop (Mission Control)

1. **Tailscale IP Check:**
   * Verify your Laptop's Tailscale IP: `tailscale ip -4` (e.g. `100.99.48.29`).
   * Pass it as an argument or environment variable if different.

2. **Start Docker GCS Stack:**
   ```bash
   docker-compose up --build
   ```

3. **Access Swarm Dashboard:**
   * Open Chrome: `http://localhost:3000`

---

### Phase 2: Deploying Drone Nodes (Raspberry Pis)

Run the script on any number of Raspberry Pis:

#### Drone 1:
```bash
python3 pi_scripts/scout_tailscale.py --id drone-1 --name "Alpha" --broker 100.99.48.29
```

#### Drone 2:
```bash
python3 pi_scripts/scout_tailscale.py --id drone-2 --name "Bravo" --broker 100.99.48.29
```

#### Drone N (Automatic Hostname Fallback):
If you set the Raspberry Pi hostname to `scout-03` or similar, you can simply run:
```bash
python3 pi_scripts/scout_tailscale.py --broker 100.99.48.29
```

---

## 🎮 Swarm Mission Runbook

1. **View Active Fleet:** Open `http://localhost:3000`. You will see all connected drones in the Fleet Status matrix with live battery, GPS sats, altitude, and mode.
2. **Draw Survey Area:** Switch to **"Area Grid"** mode and click 3+ vertices on the map to define the survey polygon.
3. **Generate Grid:** Click **"Generate Swarm Grid"** to calculate the zig-zag coverage pattern.
4. **Auto-Partition & Upload:** Click **"🚀 Distribute & Upload to Swarm"**. The backend slices the waypoints evenly across active drones and uploads directly to their autopilots.
5. **Mass Takeoff & Mission Execution:**
   * Select **"ALL SWARM"** scope.
   * Click **ARM** $\rightarrow$ Click **🛫 TAKEOFF** or **▶️ Trigger Mission Start**.
   * All drones execute their designated mission routes concurrently.
6. **Return / Emergency:** Click **RTL** (Return to Launch) or **LAND** to recall all swarm units simultaneously.

---

## 🔧 Troubleshooting

### ❌ Error: "No heartbeat yet..." (On Pi)
* Unplug & replug flight controller USB cable (`ls /dev/ttyACM*`).
* Restart MAVLink router: `sudo systemctl restart mavlink-router`.

### ❌ Error: Red Dot / Drone Not Appearing on GCS
* Verify network reachability: `ping 100.99.48.29` (Laptop Tailscale IP).
* Ensure port `1883` and `5000` are open on the laptop.
* Run `python3 debug_mqtt.py` on the laptop to inspect live MQTT packets on `skylink/#`.
