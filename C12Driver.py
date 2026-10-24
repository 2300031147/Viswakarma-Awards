import socket
import time
import threading
import struct
from typing import Callable, Optional, Tuple

class C12Driver:
    """
    Reverse-Engineered High-Performance Driver for Skydroid C12 Gimbal & Camera.
    
    Provides DJI-grade capabilities:
    - Real-Time Angle Feedback / Telemetry (Pitch, Yaw, Roll in degrees)
    - Closed-Loop Absolute Angle Pointing (Goto Pitch, Yaw, Roll)
    - Smooth Continuous Speed Control (Dynamic Yaw & Pitch Velocity)
    - Stabilization Modes (Follow Mode, Lock Mode / Heading Lock)
    - Camera Payload Control (Photo, 4K/1080P Record, 4x Zoom, 11 Thermal Palettes)
    - Calibration & Mechanical Trim
    """
    
    SPEED_DEG_PER_SEC = 50.0 
    
    # Thermal Palettes
    PALETTE_WHITE_HOT = "01"
    PALETTE_SEPIA     = "03"
    PALETTE_IRONBOW   = "04"
    PALETTE_RAINBOW   = "05"
    PALETTE_NIGHT     = "06"
    PALETTE_AURORA    = "07"
    PALETTE_RED_HOT   = "08"
    PALETTE_JUNGLE    = "09"
    PALETTE_MEDICAL   = "0A"
    PALETTE_BLACK_HOT = "0B"
    PALETTE_GLORY_HOT = "0C"

    def __init__(self, ip: str = "192.168.144.108", local_ip: Optional[str] = "192.168.144.20"):
        self.ip = ip
        self.local_ip = local_ip
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except AttributeError:
            pass
        
        # Bind socket to local IP port 5000 so replies are received on the same port
        bind_ip = local_ip if local_ip else "0.0.0.0"
        try:
            self.sock.bind((bind_ip, 5000))
            print(f"[C12] UDP Socket bound to {bind_ip}:5000")
        except Exception as e:
            try:
                self.sock.bind(("0.0.0.0", 5000))
                print(f"[C12] UDP Socket bound to 0.0.0.0:5000")
            except Exception as ex:
                print(f"[C12] Warning: Could not bind port 5000: {ex}")
        
        # Real-Time State
        self.running = True
        self.active_cmd: Optional[bytes] = None
        self.lock = threading.Lock()
        
        # Telemetry Angles (in degrees)
        self.pitch: float = 0.0
        self.yaw: float = 0.0
        self.roll: float = 0.0
        self.mode: str = "FOLLOW"
        self.laser_distance_m: float = 0.0
        self.last_telemetry_time: float = 0.0
        self.on_attitude_callback: Optional[Callable[[float, float, float], None]] = None
        
        # Start persistent command sender loop (50Hz)
        self.sender_thread = threading.Thread(target=self._background_sender, daemon=True)
        self.sender_thread.start()
        
        # Start persistent telemetry listener on Port 5000
        self.listener_thread = threading.Thread(target=self._listen_telemetry, daemon=True)
        self.listener_thread.start()
        
        # Enable attitude stream push from gimbal
        time.sleep(0.1)
        self.enable_attitude_push(True)

    @staticmethod
    def calc_checksum(cmd_str: str) -> str:
        """Calculates 8-bit additive checksum formatted as 2-character Hex."""
        chk = sum(cmd_str.encode('utf-8')) & 0xFF
        return f"{chk:02X}"

    def build_packet(self, base_cmd: str) -> bytes:
        """Builds packet with calculated checksum."""
        full_str = base_cmd + self.calc_checksum(base_cmd)
        return full_str.encode('utf-8')

    # =========================================================================
    # Telemetry & Angle Reading
    # =========================================================================
    def enable_attitude_push(self, enable: bool = True):
        """Commands gimbal to continuously push attitude/angle telemetry."""
        cmd = "#TPUG2wGAA01" if enable else "#TPUG2wGAA00"
        self._send_udp(self.build_packet(cmd))

    def get_angle(self) -> Tuple[float, float, float]:
        """
        Returns the current real-time angles from telemetry: (pitch, yaw, roll) in degrees.
        """
        with self.lock:
            return (self.pitch, self.yaw, self.roll)

    def set_attitude_callback(self, callback: Callable[[float, float, float], None]):
        """Sets a callback function `fn(pitch, yaw, roll)` invoked on every telemetry update."""
        self.on_attitude_callback = callback

    def _listen_telemetry(self):
        """Listens for UDP telemetry packets from the gimbal/camera on port 5000."""
        self.sock.settimeout(0.5)
        while self.running:
            try:
                data, addr = self.sock.recvfrom(2048)
                if not data:
                    continue
                self._parse_telemetry_packet(data)
            except socket.timeout:
                continue
            except Exception as e:
                if self.running:
                    time.sleep(0.05)

    def _parse_telemetry_packet(self, data: bytes):
        """Parses both ASCII `#TPUG...` telemetry and Binary `0xAA 0xA5` frames."""
        try:
            # 1. ASCII #TPUG / #tpUGC packet
            if data.lower().startswith(b'#tp'):
                text = data.decode('utf-8', errors='ignore').strip()
                upper_text = text.upper()
                # Check for SLR Laser Distance response
                if "SLR" in upper_text:
                    idx = upper_text.find("SLR")
                    payload = upper_text[idx + 3:]
                    if len(payload) >= 4:
                        try:
                            # 4-character hex distance in cm / dm
                            dist_cm = int(payload[0:4], 16)
                            self.laser_distance_m = round(dist_cm / 100.0, 2)
                        except ValueError:
                            pass

                # Pattern: #tpUGCrGAC, #TPUGCaGAA, #TPUG...
                # Angles are encoded as 4-character Hex hundredths of a degree (Yaw, Pitch, Roll)
                for tag in ["GAC", "GAA", "GAM"]:
                    if tag in upper_text:
                        idx = upper_text.find(tag)
                        payload = upper_text[idx + 3:]
                        if len(payload) >= 8:
                            yaw_raw = int(payload[0:4], 16)
                            pitch_raw = int(payload[4:8], 16)
                            if yaw_raw >= 0x8000: yaw_raw -= 0x10000
                            if pitch_raw >= 0x8000: pitch_raw -= 0x10000
                            
                            roll_raw = 0
                            if len(payload) >= 12:
                                roll_raw = int(payload[8:12], 16)
                                if roll_raw >= 0x8000: roll_raw -= 0x10000
                            
                            with self.lock:
                                self.yaw = yaw_raw / 100.0
                                self.pitch = pitch_raw / 100.0
                                self.roll = roll_raw / 100.0
                                self.last_telemetry_time = time.time()
                                
                            if self.on_attitude_callback:
                                self.on_attitude_callback(self.pitch, self.yaw, self.roll)
                            return
                return

            # 2. Binary AI Camera / Gimbal Telemetry (Header: 0xAA, 0xA5 / 0xAA, 0x55)
            if len(data) >= 14 and data[0] == 0xAA and (data[1] == 0xA5 or data[1] == 0x55):
                control_id = data[6]
                if control_id == 2 and len(data) >= 13: # Attitude message
                    p_raw, r_raw, y_raw = struct.unpack('<hhh', data[7:13])
                    with self.lock:
                        self.pitch = p_raw / 100.0
                        self.roll = r_raw / 100.0
                        self.yaw = y_raw / 100.0
                        self.last_telemetry_time = time.time()
                    if self.on_attitude_callback:
                        self.on_attitude_callback(self.pitch, self.yaw, self.roll)
        except Exception:
            pass

    # =========================================================================
    # UDP Communication & Background Sender Loop
    # =========================================================================
    def _send_udp(self, data: bytes):
        try:
            self.sock.sendto(data, (self.ip, 5000))
            self.sock.sendto(data, (self.ip, 12580))
        except Exception as e:
            print(f"[C12] UDP send error: {e}")

    def _background_sender(self):
        """Sends active velocity/movement command at 50Hz for smooth gimbal travel."""
        while self.running:
            cmd = self.active_cmd
            if cmd:
                self._send_udp(cmd)
            time.sleep(0.02) # 50Hz rate

    # =========================================================================
    # DJI-Grade Absolute Angle Positioning (Goto Angle)
    # =========================================================================
    def goto_yaw(self, angle_deg: float):
        """Points gimbal yaw to absolute angle (-150.0° to +150.0°)."""
        raw_val = int(max(-150.0, min(150.0, angle_deg)) * 100.0) & 0xFFFF
        hex_str = f"{raw_val:04X}"
        base = f"#TPUG6wGAY{hex_str}10"
        self._send_udp(self.build_packet(base))

    def goto_pitch(self, angle_deg: float):
        """Points gimbal pitch to absolute angle (-90.0° to +90.0°)."""
        raw_val = int(max(-90.0, min(90.0, angle_deg)) * 100.0) & 0xFFFF
        hex_str = f"{raw_val:04X}"
        base = f"#TPUG6wGAP{hex_str}10"
        self._send_udp(self.build_packet(base))

    def goto_roll(self, angle_deg: float):
        """Sets roll angle trim / offset."""
        raw_val = int(max(-45.0, min(45.0, angle_deg)) * 100.0) & 0xFFFF
        hex_str = f"{raw_val:04X}"
        base = f"#TPUG6wGAR{hex_str}10"
        self._send_udp(self.build_packet(base))

    def goto_yaw_pitch(self, yaw_deg: float, pitch_deg: float):
        """Points gimbal yaw and pitch simultaneously to absolute angles."""
        y_raw = int(max(-150.0, min(150.0, yaw_deg)) * 100.0) & 0xFFFF
        p_raw = int(max(-90.0, min(90.0, pitch_deg)) * 100.0) & 0xFFFF
        base = f"#TPUGCwGAM{y_raw:04X}10{p_raw:04X}10"
        self._send_udp(self.build_packet(base))

    # =========================================================================
    # DJI-Grade Continuous Speed / Velocity Control
    # =========================================================================
    def control_yaw(self, speed_deg_s: float):
        """Controls yaw speed (-63.5°/s to +63.5°/s, negative: left, positive: right)."""
        raw = int(max(-127, min(127, speed_deg_s / 0.5))) & 0xFF
        base = f"#TPUG2wGSY{raw:02X}"
        self._send_udp(self.build_packet(base))

    def control_pitch(self, speed_deg_s: float):
        """Controls pitch speed (-63.5°/s to +63.5°/s, negative: down, positive: up)."""
        raw = int(max(-127, min(127, speed_deg_s / 0.5))) & 0xFF
        base = f"#TPUG2wGSP{raw:02X}"
        self._send_udp(self.build_packet(base))

    def control_yaw_pitch(self, yaw_speed: float, pitch_speed: float):
        """Controls synchronized yaw and pitch speed at once."""
        y_raw = int(max(-127, min(127, yaw_speed / 0.5))) & 0xFF
        p_raw = int(max(-127, min(127, pitch_speed / 0.5))) & 0xFF
        base = f"#TPUG4wGSM{y_raw:02X}{p_raw:02X}"
        self._send_udp(self.build_packet(base))

    def start_move(self, direction: str, speed_deg_s: float = 50.0):
        """Starts continuous movement in 'u' (up), 'd' (down), 'l' (left), 'r' (right)."""
        if direction == 'u':
            raw = int(max(-127, min(127, speed_deg_s / 0.5))) & 0xFF
            self.active_cmd = self.build_packet(f"#TPUG2wGSP{raw:02X}")
        elif direction == 'd':
            raw = int(max(-127, min(127, -speed_deg_s / 0.5))) & 0xFF
            self.active_cmd = self.build_packet(f"#TPUG2wGSP{raw:02X}")
        elif direction == 'r':
            raw = int(max(-127, min(127, speed_deg_s / 0.5))) & 0xFF
            self.active_cmd = self.build_packet(f"#TPUG2wGSY{raw:02X}")
        elif direction == 'l':
            raw = int(max(-127, min(127, -speed_deg_s / 0.5))) & 0xFF
            self.active_cmd = self.build_packet(f"#TPUG2wGSY{raw:02X}")

    def stop_movement(self):
        """Stops all gimbal movement immediately."""
        self.active_cmd = None
        self._send_udp(self.build_packet("#TPUG2wGSY00"))
        self._send_udp(self.build_packet("#TPUG2wGSP00"))

    # =========================================================================
    # One-Touch Presets & Modes
    # =========================================================================
    def center(self):
        """Returns gimbal to center position (0°, 0°)."""
        self.stop_movement()
        self._send_udp(self.build_packet("#TPUG2wPTZ05"))

    def look_down_90(self):
        """Points gimbal directly downwards (90° nadir)."""
        self.stop_movement()
        self._send_udp(self.build_packet("#TPUG2wPTZ02"))

    def look_up(self):
        """Points gimbal up to maximum pitch."""
        self.stop_movement()
        self._send_udp(self.build_packet("#TPUG2wPTZ01"))

    def set_follow_mode(self):
        """Enables DJI-style Follow Mode (yaw follows drone heading)."""
        self._send_udp(self.build_packet("#TPUG2wPTZ06"))

    def set_lock_mode(self):
        """Enables DJI-style Lock Mode (heading locked in world frame)."""
        self._send_udp(self.build_packet("#TPUG2wPTZ07"))

    def toggle_fpv_mode(self):
        """Toggles FPV mode."""
        self._send_udp(self.build_packet("#TPUG2wPTZ08"))

    def calibrate_horizontal(self):
        """Triggers horizontal / yaw IMU zero calibration."""
        self._send_udp(self.build_packet("#TPUG2wPTZ0C"))

    def calibrate_vertical(self):
        """Triggers vertical / pitch IMU zero calibration."""
        self._send_udp(self.build_packet("#TPUG2wPTZ0D"))

    # =========================================================================
    # Camera & Thermal Payload Controls
    # =========================================================================
    def take_photo(self):
        """Captures a high-resolution photo."""
        self._send_udp(self.build_packet("#TPUD2wCAP01"))

    def start_recording(self):
        """Starts video recording to onboard SD card."""
        self._send_udp(self.build_packet("#TPUD2wREC01"))

    def stop_recording(self):
        """Stops video recording."""
        self._send_udp(self.build_packet("#TPUD2wREC00"))

    def set_zoom(self, level: int):
        """Sets digital zoom level: 0 (1x), 1 (2x), 2 (3x), 3 (4x)."""
        clamped = max(0, min(4, level))
        self._send_udp(self.build_packet(f"#TPUD2wDZM0{clamped}"))

    def zoom_in(self):
        """Increases zoom ratio by one step."""
        self._send_udp(self.build_packet("#TPUD2wDZM0A"))

    def zoom_out(self):
        """Decreases zoom ratio by one step."""
        self._send_udp(self.build_packet("#TPUD2wDZM0B"))

    def set_thermal_palette(self, palette_id: str):
        """
        Sets thermal false-color palette:
        Use PALETTE_WHITE_HOT, PALETTE_IRONBOW, PALETTE_RAINBOW, PALETTE_BLACK_HOT, etc.
        """
        self._send_udp(self.build_packet(f"#TPUD2wIMG{palette_id}"))

    def sync_time(self):
        """Synchronizes camera RTC clock with current system time."""
        tim_str = time.strftime("%Y%m%d%H%M%S")
        self._send_udp(self.build_packet(f"#TPUDFwTIM{tim_str}"))

    def set_low_latency_video_config(self, fps: int = 30, gop: int = 15, bitrate_kbps: int = 2000, hflip: bool = False, vflip: bool = False):
        """
        Tunes the onboard C12 H.264/H.265 hardware encoder for minimum glass-to-glass latency:
        - fps: 30 or 60 fps
        - gop: 15 (short I-frame interval prevents decoder buffer stalls)
        - bitrate_kbps: 2000 kbps (prevents socket queue bloat over wireless links)
        """
        hf = "1" if hflip else "0"
        vf = "1" if vflip else "0"
        fps_hex = f"{fps & 0xFF:02X}"
        gop_hex = f"{gop & 0xFF:02X}"
        bitrate_hex = f"{bitrate_kbps:04X}"
        base = f"#TPUDBwVOM{hf}{vf}{fps_hex}{gop_hex}{bitrate_hex}1"
        self._send_udp(self.build_packet(base))
        print(f"[C12] Configured Low-Latency Video: {fps} FPS, GOP {gop}, {bitrate_kbps} Kbps")

    def set_resolution_1080p(self):
        """Sets resolution to 1080P (1920x1080)."""
        self._send_udp(self.build_packet("#TPUD2wVID02"))

    def set_resolution_720p(self):
        """Sets resolution to 720P (1280x720) for maximum framerate and lowest latency."""
        self._send_udp(self.build_packet("#TPUD2wVID01"))

    # =========================================================================
    # Deep Radiometric Thermal Signal Tuning & Scene Modes
    # =========================================================================
    # Thermal Scene Modes
    SCENE_DEFAULT       = "00"
    SCENE_PATROL        = "01"
    SCENE_MANUAL        = "02"
    SCENE_LOW_TEMP      = "03"
    SCENE_LINEAR        = "04"
    SCENE_LOW_CONTRAST  = "05"
    SCENE_HIGH_CONTRAST = "06"
    SCENE_HIGH_LIGHT    = "07"
    SCENE_RESCUE        = "0C"  # Search & Rescue human body heat enhancement
    SCENE_URBAN         = "0D"  # Structural concrete thermal analysis
    SCENE_TEMP_MEASURE  = "0E"  # Radiometric spot & area temperature measuring
    SCENE_OUTDOORS      = "0F"  # Wilderness / Foliage penetration

    def set_thermal_scene_mode(self, mode: str):
        """Sets thermal scene optimization mode (e.g. SCENE_RESCUE, SCENE_TEMP_MEASURE)."""
        self._send_udp(self.build_packet(f"#TPUD2wTSM{mode}"))

    def trigger_thermal_nuc(self):
        """Triggers mechanical solenoid shutter for 2-point Non-Uniformity Correction (NUC)."""
        self._send_udp(self.build_packet("#TPUD2wTAS01"))

    def set_thermal_dde(self, strength: int):
        """Sets Digital Detail Enhancement (DDE) filter strength (0-255)."""
        raw = max(0, min(255, strength))
        self._send_udp(self.build_packet(f"#TPUD2wTDI{raw:02X}"))

    def set_thermal_spatial_denoise(self, strength: int):
        """Sets spatial Gaussian/bilateral filter strength (0-255)."""
        raw = max(0, min(255, strength))
        self._send_udp(self.build_packet(f"#TPUD2wTAR{raw:02X}"))

    def set_thermal_temporal_denoise(self, strength: int):
        """Sets multi-frame temporal noise reduction (TNR) strength (0-255)."""
        raw = max(0, min(255, strength))
        self._send_udp(self.build_packet(f"#TPUD2wTTR{raw:02X}"))

    def set_thermal_gamma(self, gamma: int):
        """Sets radiometric gamma compression curve (0-255)."""
        raw = max(0, min(255, gamma))
        self._send_udp(self.build_packet(f"#TPUD2wTGM{raw:02X}"))

    def set_thermal_brightness_contrast(self, brightness: int, contrast: int):
        """Sets thermal window level & span histogram stretch (0-255)."""
        b_raw = max(0, min(255, brightness))
        c_raw = max(0, min(255, contrast))
        self._send_udp(self.build_packet(f"#TPUD2wTIB{b_raw:02X}"))
        self._send_udp(self.build_packet(f"#TPUD2wTIC{c_raw:02X}"))

    # =========================================================================
    # Image Quality Enhancement (IQE) & Hardware ISP
    # =========================================================================
    def set_image_quality_enhancement(self, brightness: int = 50, saturation: int = 50, contrast: int = 50, sharpness: int = 50, tone: int = 50, style: int = 0):
        """
        Sets hardware Image Signal Processor (ISP) tuning:
        - brightness: 0-100
        - saturation: 0-100
        - contrast: 0-100
        - sharpness: 0-100
        - tone: 0-100 (Color temperature)
        - style: 0 (Standard), 1 (Vivid), 2 (Soft), 3 (Custom)
        """
        b = max(0, min(100, brightness))
        s = max(0, min(100, saturation))
        c = max(0, min(100, contrast))
        sh = max(0, min(100, sharpness))
        t = max(0, min(100, tone))
        st = max(0, min(3, style))
        base = f"#TPUDCwIQE01{st:02X}{t:02X}{b:02X}{s:02X}{c:02X}{sh:02X}"
        self._send_udp(self.build_packet(base))

    # =========================================================================
    # Laser Rangefinder (LRF) & System Info
    # =========================================================================
    def query_laser_ranging(self):
        """Sends query to onboard Laser Rangefinder / ToF module."""
        self._send_udp(self.build_packet("#TPUD2rSLR00"))

    def query_sdcard_capacity(self):
        """Queries onboard SD card capacity, used space, and free space."""
        self._send_udp(self.build_packet("#TPUD2rSDC01"))

    def set_led_spotlight(self, enable: bool):
        """Controls auxiliary LED spotlight on camera payload."""
        state = "01" if enable else "00"
        self._send_udp(self.build_packet(f"#TPUD2wLED{state}"))

    def close(self):
        """Shuts down background threads and releases socket resources."""
        self.running = False
        self.stop_movement()
        self.sock.close()


if __name__ == "__main__":
    driver = C12Driver()
    try:
        print("=== Skydroid C12 Real-Time Gimbal Telemetry & Control ===")
        
        # Real-Time Telemetry Callback
        def on_angle_update(pitch, yaw, roll):
            print(f"\r[TELEMETRY] Pitch: {pitch:+6.2f}° | Yaw: {yaw:+6.2f}° | Roll: {roll:+6.2f}°", end="", flush=True)
            
        driver.set_attitude_callback(on_angle_update)
        
        print("\n1. Centering Gimbal...")
        driver.center()
        time.sleep(2)
        
        print(f"\nCurrent Angle -> Pitch: {driver.pitch:.2f}°, Yaw: {driver.yaw:.2f}°, Roll: {driver.roll:.2f}°")
        
        print("\n2. Moving to Pitch -45.0°, Yaw +30.0° (Absolute Angle Control)...")
        driver.goto_yaw_pitch(yaw_deg=30.0, pitch_deg=-45.0)
        time.sleep(3)
        
        print(f"\nArrived at -> Pitch: {driver.pitch:.2f}°, Yaw: {driver.yaw:.2f}°, Roll: {driver.roll:.2f}°")
        
        print("\n3. Returning to Center (0°, 0°)...")
        driver.center()
        time.sleep(2)
        
    finally:
        driver.close()
        print("\nDriver closed.")
