import socket
import time

# Configuration
CAMERA_IP = "192.168.144.108"
GIMBAL_PORT = 5000       # Typical for Gimbal
CAMERA_PORT = 12580      # Typical for C10Pro/C12 Camera Control
# Sometimes both listen on 5000 or 12580. You may need to try both.

# Commands (Reverse Engineered from SDK & HomeActivity.kt)
# These use the #TP protocol (likely "Transparent Protocol")

CMDS = {
    # --- Camera Controls (Send to CAMERA_PORT) ---
    "TAKE_PHOTO":       b"#TPUD2wCAP013E",
    "START_RECORD":     b"#TPUD2wREC0144",
    "STOP_RECORD":      b"#TPUD2wREC0043",
    
    # --- Gimbal Controls (Send to GIMBAL_PORT or CAMERA_PORT) ---
    # These often require a checksum or exact formatting. 
    # The strings below are from the demo app comments.
    
    # Yaw (Right/Left)
    "YAW_RIGHT_FAST":   b"#TPUG2wGSY6469", # Speed 100
    "YAW_LEFT_FAST":    b"#TPUG2wGSY9C7B", # Speed -100
    "YAW_STOP":         b"#TPUG2wGSY0064", # Speed 0 (Calculated guess)
    
    # Pitch (Up/Down)
    "PITCH_UP_FAST":    b"#TPUG2wGSP6460", # Speed 100
    "PITCH_DOWN_FAST":  b"#TPUG2wGSP9C72", # Speed -100
    "PITCH_STOP":       b"#TPUG2wGSP006C", # Speed 0 (Calculated guess)
    
    # Center / Home
    "GIMBAL_CENTER":    b"#TPUG2wGHO006B", # Guessing 'GHO' for Go HOme
    "GIMBAL_DOWN_90":   b"#TPUG2wGDP0073", # Guessing 'GDP' for Go Down Pitch? (Needs verification)
}

def send_cmd(name, byte_data, _):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Try Port 5000 (Standard Gimbal)
        print(f"Sending {name} -> {CAMERA_IP}:5000")
        sock.sendto(byte_data, (CAMERA_IP, 5000))
        
        # Try Port 12580 (Standard Camera/Payload)
        print(f"Sending {name} -> {CAMERA_IP}:12580")
        sock.sendto(byte_data, (CAMERA_IP, 12580))
        
        # Try Port 5001 (Just in case)
        # sock.sendto(byte_data, (CAMERA_IP, 5001))
    except Exception as e:
        print(f"Error: {e}")
    finally:
        sock.close()

if __name__ == "__main__":
    print("--- Skydroid C12 Hacker Control ---")
    print("1. Take Photo")
    print("2. Start Record")
    print("3. Stop Record")
    print("4. Pitch DOWN (Fast)")
    print("5. Pitch UP (Fast)")
    print("6. Yaw RIGHT (Fast)")
    print("7. Yaw LEFT (Fast)")
    print("8. EXPERIMENTAL: Look Down 90")
    print("9. EXPERIMENTAL: Try to center")
    print("9. EXPERIMENTAL: Try to center")
    
    while True:
        choice = input("\nEnter command # (q to quit): ")
        
        if choice == '1':
            send_cmd("TAKE_PHOTO", CMDS["TAKE_PHOTO"], CAMERA_PORT)
        elif choice == '2':
            send_cmd("START_RECORD", CMDS["START_RECORD"], CAMERA_PORT)
        elif choice == '3':
            send_cmd("STOP_RECORD", CMDS["STOP_RECORD"], CAMERA_PORT)
        elif choice == '4':
            print("Pitching DOWN (sending for 1s)...")
            t_end = time.time() + 1.0
            while time.time() < t_end:
                 send_cmd("PITCH_DOWN", CMDS["PITCH_DOWN_FAST"], GIMBAL_PORT)
                 time.sleep(0.02) # 50Hz Packet Rate
        elif choice == '5':
            print("Pitching UP (sending for 1s)...")
            t_end = time.time() + 1.0
            while time.time() < t_end:
                 send_cmd("PITCH_UP", CMDS["PITCH_UP_FAST"], GIMBAL_PORT)
                 time.sleep(0.02)
        elif choice == '6':
            print("Yawing RIGHT (sending for 1s)...")
            t_end = time.time() + 1.0
            while time.time() < t_end:
                 send_cmd("YAW_RIGHT", CMDS["YAW_RIGHT_FAST"], GIMBAL_PORT)
                 time.sleep(0.02)
        elif choice == '7':
            print("Yawing LEFT (sending for 1s)...")
            t_end = time.time() + 1.0
            while time.time() < t_end:
                 send_cmd("YAW_LEFT", CMDS["YAW_LEFT_FAST"], GIMBAL_PORT)
                 time.sleep(0.02)
        elif choice == '8':
            send_cmd("GIMBAL_DOWN_90", CMDS["GIMBAL_DOWN_90"], GIMBAL_PORT)
        elif choice == '9':
            send_cmd("GIMBAL_CENTER", CMDS["GIMBAL_CENTER"], GIMBAL_PORT)
        elif choice == 'q':
            break
        else:
            print("Invalid.")
