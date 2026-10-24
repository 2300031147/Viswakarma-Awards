#!/usr/bin/env python3
import time
import sys
import os
from C12Driver import C12Driver

def main():
    print("=" * 65)
    print("🛸 SKYDROID C12 REAL-TIME TELEMETRY MONITOR")
    print("=" * 65)
    print("Connecting to C12 at 192.168.144.108:5000 (Local: 192.168.144.20)...")
    
    driver = C12Driver(ip="192.168.144.108", local_ip="192.168.144.20")
    
    # 1. Enable Real-Time Attitude Push Stream
    print("[1] Enabling 50Hz Real-Time Gimbal Attitude Push Stream...")
    driver.enable_attitude_push(True)
    time.sleep(0.3)
    
    # 2. Query Initial Gimbal State
    print("[2] Querying Laser Rangefinder & Gimbal Status...")
    driver.query_laser_ranging()
    time.sleep(0.3)
    
    print("\n" + "=" * 65)
    print("📡 LIVE TELEMETRY STREAM (Press Ctrl+C to stop)")
    print("=" * 65)
    
    last_lrf_query = time.time()
    
    try:
        while True:
            # Query Laser Rangefinder every 500ms
            if time.time() - last_lrf_query > 0.5:
                driver.query_laser_ranging()
                last_lrf_query = time.time()
                
            pitch, yaw, roll = driver.get_angle()
            mode = driver.mode
            dist = driver.laser_distance_m
            
            # Format live dashboard line
            sys.stdout.write(
                f"\r🎯 [PITCH: {pitch:+6.2f}°] | [YAW: {yaw:+6.2f}°] | [ROLL: {roll:+6.2f}°] | "
                f"[LRF: {dist:5.1f}m] | [MODE: {mode}]  "
            )
            sys.stdout.flush()
            time.sleep(0.05) # 20 Hz update
            
    except KeyboardInterrupt:
        print("\n\nStopping telemetry monitor...")
    finally:
        driver.close()
        print("Disconnected cleanly.")

if __name__ == "__main__":
    main()
