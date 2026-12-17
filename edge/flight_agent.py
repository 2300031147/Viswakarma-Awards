#!/usr/bin/env python3
"""One USB owner: telemetry, signed mission upload and reviewed ARM/GUIDED/takeoff/AUTO/RTL.
No force-arm or automatic launch after reconnect. Scoped bench parameter changes are journalled and restored.
"""
import argparse
import hashlib
from collections import deque
import json
import math
import os
from pathlib import Path
import queue
import signal
import sys
import threading
import time
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paho.mqtt.client as mqtt
from pymavlink import mavutil
from shared.flight_protocol import digest,envelope,verify
from telemetry_agent import normalize
from usb_fc import autopilot_heartbeat
from bench_profile import BenchProfile,GPS_RC_SKIP,COMPASS_SKIP,NAMES as BENCH_PARAMS

ACTIONS=['upload','launch','start-search','hold','resume','rtl','land','arm','disarm','takeoff','prepare-takeoff','set-mode','servo-open','servo-close','rc-test','rc-release','clear-mission','indoor-mode','outdoor-mode','bench-arm-test','bench-arm']
BENCH_MODES={'low-throttle':'STABILIZE','spring-centred':'ALT_HOLD','gps-rc-bench':'ALT_HOLD'}
READ_PARAMS=['ARMING_CHECK','ARMING_SKIPCHK','FS_GCS_ENABLE','SYSID_MYGCS','MAV_GCS_SYSID','RTL_ALT_M','RTL_ALT','RCMAP_THROTTLE','THR_DZ','PILOT_THR_BHV','FS_THR_ENABLE']
# Message rates are connection-local requests, never persistent FC parameters.
TELEMETRY_INTERVALS={
    'SYS_STATUS':(1,500000), 'GPS_RAW_INT':(24,500000),
    'ATTITUDE':(30,200000), 'GLOBAL_POSITION_INT':(33,200000),
    'RC_CHANNELS':(65,500000), 'VFR_HUD':(74,500000),
    'EKF_STATUS_REPORT':(193,1000000), 'EXTENDED_SYS_STATE':(245,1000000),
}

def distance(a,b):
    return math.hypot((a[0]-b[0])*111320,(a[1]-b[1])*111320*math.cos(math.radians(a[0])))


def wait_for_autopilot(link,timeout=20):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        message=link.recv_match(type='HEARTBEAT',blocking=True,timeout=min(.5,max(0,deadline-time.monotonic())))
        if message is not None and autopilot_heartbeat(message):return message
    raise TimeoutError('FC heartbeat unavailable')

class FlightAgent:
    def __init__(self,connection,drone_id,key,broker,port=1883,baud=115200,state_dir='.runtime/flight'):
        self.id,self.key=drone_id,key;self.session=uuid.uuid4().hex
        from shared.release import scripts,version
        self.script_build=version(scripts(Path(__file__).resolve().parents[1]))
        self.agent_build=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
        self.m=mavutil.mavlink_connection(connection,baud=baud,source_system=255)
        self.cache={};self.seen={};self.messages=deque(maxlen=1000);self.params={};self.queue=queue.Queue(maxsize=20)
        self.interrupt=threading.Event();self.last_keepalive_issued=-math.inf;self.link_diagnostics={'connected':False,'connect_count':0,'disconnect_count':0,'rejected_messages':0,'last_error':''};self.last_gcs=0.;self.last_publish=0.;self.last_hb=0.;self.last_params=0.
        self.phase='connected';self.error='';self.plan=None;self.plan_hash=None;self.home=None;self.flew=False;self.closed=False;self.verified_rtl_altitude_m=None
        self.reached=set()
        self.has_origin=False
        self.rc_release_at=0
        self.indoor_bench=False;self.bench_end_at=None;self.bench_rc_profile='low-throttle';self.param_seen={};self.bench_active=False;self.bench_compass_override=False;self.bench_recovery_error=''
        self.replay_path=Path(state_dir)/f'{drone_id}-commands.json';self.replay_path.parent.mkdir(parents=True,exist_ok=True)
        self.bench_profile=BenchProfile(Path(state_dir)/f'{drone_id}-bench-restore.json',self.fc_identity,self.read_parameter,self.write_bench_parameter)
        self.used=json.loads(self.replay_path.read_text()) if self.replay_path.exists() else []
        self.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id=f'apex-flight-{drone_id}')
        self.client.max_queued_messages_set(20)
        if os.getenv('MQTT_USERNAME'):self.client.username_pw_set(os.getenv('MQTT_USERNAME'),os.getenv('MQTT_PASSWORD'))
        self.client.reconnect_delay_set(1,15)
        self.client.on_connect=self.mqtt_connected
        self.client.on_disconnect=self.mqtt_disconnected
        self.client.on_message=self.incoming
        self.client.connect_async(broker,port,30);self.client.loop_start()
        try:heartbeat=wait_for_autopilot(self.m)
        except Exception:
            self.m.close();self.client.disconnect();self.client.loop_stop();raise
        self.m.target_system=heartbeat.get_srcSystem();self.m.target_component=heartbeat.get_srcComponent()
        self.cache['HEARTBEAT']=heartbeat;self.seen['HEARTBEAT']=time.monotonic()
        self.stream_requests={}
        self.m.mav.request_data_stream_send(self.m.target_system,1,0,5,1)
        self.m.mav.command_long_send(self.m.target_system,1,512,0,242,0,0,0,0,0,0)
        self.request_missing_telemetry()

    def mqtt_connected(self,client,userdata,flags,reason,properties):
        self.link_diagnostics['connected']=reason==0;self.link_diagnostics['connect_count']+=1
        self.link_diagnostics['last_error']='' if reason==0 else str(reason)
        print('Companion MQTT connected:',str(reason),flush=True)
        if reason==0:client.subscribe(f'apex/flight/{self.id}/command',1)

    def mqtt_disconnected(self,client,userdata,flags,reason,properties):
        self.link_diagnostics.update(connected=False,last_error=str(reason));self.link_diagnostics['disconnect_count']+=1
        print('Companion MQTT disconnected:',str(reason),flush=True)

    def incoming(self,client,userdata,message):
        try:
            if message.retain or len(message.payload)>200000:return
            packet=verify(json.loads(message.payload),self.key,self.id,'command')
            if packet.get('session')!=self.session:raise ValueError('Agent restarted; review fresh status')
            action=packet['payload'].get('action')
            if action=='status-probe':
                # Ask for a fresh report without extending the FC/GCS watchdog.
                self.last_publish=0.;return
            if action=='keepalive':
                if packet['issued_at']<=getattr(self,'last_keepalive_issued',-math.inf):return
                self.last_keepalive_issued=packet['issued_at'];self.last_gcs=time.monotonic();return
            if action not in ACTIONS:raise ValueError('Unsupported flight action')
            if packet['id'] in self.used:return
            emergency=action in ['hold','rtl','land','disarm']
            if emergency:
                self.interrupt.set()
                while True:
                    try:old=self.queue.get_nowait()
                    except queue.Empty:break
                    self.publish('receipt',{'ok':False,'error':'Cancelled by operator safety command'},command_id=old['id'])
            if self.queue.full():raise queue.Full('Flight command queue is full')
            used=(self.used+[packet['id']])[-1000:]
            tmp=self.replay_path.with_suffix('.tmp');tmp.write_text(json.dumps(used));tmp.replace(self.replay_path)
            self.used=used;self.queue.put_nowait(packet)
        except (ValueError,KeyError,TypeError,OSError,queue.Full) as error:
            self.link_diagnostics['rejected_messages']+=1;self.link_diagnostics['last_error']=str(error)[:180]
            print('Flight request rejected:',str(error),flush=True)

    def publish(self,kind,payload,**extra):
        packet=envelope(self.id,kind,payload,self.key,session=self.session,**extra)
        self.client.publish(f'apex/flight/{self.id}/{kind}',json.dumps(packet),qos=0 if kind=='status' else 1,retain=False)

    def fresh(self,name,age=3):return time.monotonic()-self.seen.get(name,-10000)<age

    def request_missing_telemetry(self):
        """Recover a dropped startup request or streams reset by the autopilot."""
        now=time.monotonic()
        for name,(message_id,interval_us) in TELEMETRY_INTERVALS.items():
            if self.fresh(name) or now-self.stream_requests.get(name,-10000)<10:continue
            self.m.mav.command_long_send(self.m.target_system,self.m.target_component,
                                         511,0,message_id,interval_us,0,0,0,0,0)
            self.stream_requests[name]=now
    def armed(self):return bool(getattr(self.cache.get('HEARTBEAT'),'base_mode',0)&128)
    def mode(self):return mavutil.mode_string_v10(self.cache['HEARTBEAT']) if 'HEARTBEAT' in self.cache else 'UNKNOWN'
    def position(self):
        g=self.cache.get('GLOBAL_POSITION_INT')
        return (g.lat/1e7,g.lon/1e7,g.relative_alt/1000) if g else (0.,0.,0.)

    def rc_status(self):
        rc=self.cache.get('RC_CHANNELS');system=self.cache.get('SYS_STATUS')
        fresh=bool(rc is not None and self.fresh('RC_CHANNELS'))
        valid_system=bool(system is not None and self.fresh('SYS_STATUS'))
        receiver=1<<16
        present=bool(getattr(system,'onboard_control_sensors_present',0)&receiver) if valid_system else None
        healthy=bool(getattr(system,'onboard_control_sensors_health',0)&receiver) if present else None
        count=min(18,max(0,getattr(rc,'chancount',0))) if fresh else 0
        values=[getattr(rc,f'chan{i}_raw',65535) for i in range(1,count+1)]
        return {'fresh':fresh,'receiver_present':present,'receiver_healthy':healthy,
                'channels_pwm':[v if 800<=v<=2200 else None for v in values],
                'rssi':getattr(rc,'rssi',255) if fresh and getattr(rc,'rssi',255)!=255 else None}

    def navigation_status(self):
        g=self.cache.get('GLOBAL_POSITION_INT');gps=self.cache.get('GPS_RAW_INT')
        valid=bool(g and gps and self.fresh('GLOBAL_POSITION_INT') and self.fresh('GPS_RAW_INT') and gps.fix_type>=3)
        return {'valid':valid,'lat':g.lat/1e7 if g else None,'lon':g.lon/1e7 if g else None,
                'altitude_msl_m':g.alt/1000 if g else None,'vn_mps':g.vx/100 if g else None,
                've_mps':g.vy/100 if g else None,'vu_mps':-g.vz/100 if g else None}

    def native_prearm_status(self):
        system=self.cache.get('SYS_STATUS') if self.fresh('SYS_STATUS') else None
        flag=mavutil.mavlink.MAV_SYS_STATUS_PREARM_CHECK
        if system is None or not getattr(system,'onboard_control_sensors_present',0)&flag:return None
        return bool(getattr(system,'onboard_control_sensors_health',0)&flag)

    def instrument_status(self):
        battery=self.cache.get('SYS_STATUS') if self.fresh('SYS_STATUS') else None
        gps=self.cache.get('GPS_RAW_INT') if self.fresh('GPS_RAW_INT') else None
        g=self.cache.get('GLOBAL_POSITION_INT') if self.fresh('GLOBAL_POSITION_INT') else None
        vfr=self.cache.get('VFR_HUD') if self.fresh('VFR_HUD') else None
        attitude=self.cache.get('ATTITUDE') if self.fresh('ATTITUDE') else None
        remaining=getattr(battery,'battery_remaining',-1);voltage=getattr(battery,'voltage_battery',65535);current=getattr(battery,'current_battery',-1)
        satellites=getattr(gps,'satellites_visible',255)
        return {'battery_pct':remaining if 0<=remaining<=100 else None,
                'voltage_v':voltage/1000 if voltage!=65535 else None,'current_a':current/100 if current!=-1 else None,
                'gps_sats':satellites if satellites!=255 else None,'gps_fix':gps.fix_type if gps else None,
                'speed_mps':vfr.groundspeed if vfr else (math.hypot(g.vx,g.vy)/100 if g and gps and gps.fix_type>=3 else None),
                'heading_deg':(g.hdg/100 if g and g.hdg!=65535 else (vfr.heading if vfr else None)),
                'altitude_m':g.relative_alt/1000 if g else None,
                'roll_deg':math.degrees(attitude.roll) if attitude else None,'pitch_deg':math.degrees(attitude.pitch) if attitude else None,
                'yaw_deg':math.degrees(attitude.yaw)%360 if attitude else None,
                'native_prearm_ok':self.native_prearm_status(),
                'telemetry_fresh':{'battery':battery is not None,'gps':gps is not None,'position':g is not None,'attitude':attitude is not None}}

    def read_params(self):
        channel=int(self.params.get('RCMAP_THROTTLE',0))
        return READ_PARAMS+([f'RC{channel}_{suffix}' for suffix in ['MIN','MAX','DZ','REVERSED']] if 1<=channel<=18 else [])

    def fc_identity(self):
        if 'AUTOPILOT_VERSION' not in self.cache:
            # Recovery runs before the first signed status/keepalive exchange.
            # This read-only identity request must work without a GCS session.
            self.command(512,148,interruptible=False)
            self.wait(lambda:'AUTOPILOT_VERSION' in self.cache,5,'FC hardware identity unavailable',False)
        version=self.cache['AUTOPILOT_VERSION']
        uid2=bytes(getattr(version,'uid2',[]))
        uid=int(getattr(version,'uid',0))
        if any(uid2):return 'uid2:'+uid2.hex()
        if uid:return 'uid:'+str(uid)
        raise ValueError('FC did not provide a unique hardware ID; temporary bench changes unavailable')

    def read_parameter(self,name):
        if name not in BENCH_PARAMS:raise ValueError('Unsupported bench parameter')
        start=time.monotonic();self.param_seen.pop(name,None)
        self.m.mav.param_request_read_send(self.m.target_system,1,name.encode(),-1)
        self.wait(lambda:self.param_seen.get(name,-1)>=start,5,'Cannot read '+name,False)
        return self.params[name]

    def write_bench_parameter(self,name,value):
        if name not in BENCH_PARAMS:raise ValueError('Only GPS/RC bench parameters can be written')
        self.ground()
        if self.armed():raise ValueError('Disarm before changing bench parameters')
        self.param_seen.pop(name,None)
        self.m.mav.param_set_send(self.m.target_system,1,name.encode(),float(value),9)
        self.wait(lambda:self.params.get(name)==value and name in self.param_seen,5,'FC did not confirm '+name,False)
        if self.read_parameter(name)!=value:raise ValueError('FC readback mismatch for '+name)

    def bench_watchdog(self):
        if not self.indoor_bench:return
        lost=time.monotonic()-self.last_gcs>6
        if self.bench_active and not self.armed():self.bench_active=False;self.phase='indoor-bench'
        errors=self.bench_checks(require_disarmed=False) if self.bench_active else []
        if self.bench_active and (lost or errors):
            self.error='Bench stopped: '+('; '.join(errors) if errors else 'GCS link lost')
            self.ground();self.command(400,0,0,interruptible=False)
            self.wait(lambda:not self.armed(),5,'Bench disarm not confirmed',False)
            self.bench_active=False;self.phase='indoor-bench'
        if lost and not self.armed():
            self.ground();self.bench_profile.restore();self.indoor_bench=False;self.bench_compass_override=False;self.phase='connected'

    def recover_bench(self):
        if not self.bench_profile.pending():return
        self.bench_profile.verify_identity()
        self.wait(lambda:self.fresh('EXTENDED_SYS_STATE',5),10,'Ground state required for pending bench recovery')
        self.ground()
        if self.armed():
            self.command(400,0,0,interruptible=False)
            self.wait(lambda:not self.armed(),5,'Ground bench recovery disarm not confirmed',False)
        self.bench_profile.restore()

    def startup_recovery(self):
        try:
            self.recover_bench();self.bench_recovery_error=''
        except (ValueError,RuntimeError,TimeoutError) as error:
            # A foreign/unrestorable journal must block flight, not telemetry.
            # Retain it unchanged so only the original FC can be restored.
            self.bench_recovery_error=str(error)
            self.error='Bench recovery blocked: '+str(error)
            self.phase='bench-recovery-blocked'
            print(self.error,flush=True)

    def bench_checks(self,require_disarmed=True):
        errors=[]
        try:self.ground()
        except ValueError as error:errors.append(str(error))
        if not self.indoor_bench:errors.append('Enable Indoor Mode for bench testing')
        profile=getattr(self,'bench_rc_profile','low-throttle');expected=BENCH_MODES.get(profile)
        if expected is None:errors.append('Unknown bench RC profile')
        if (require_disarmed and self.armed()) or self.mode()!=expected:errors.append(f'Bench test requires {"disarmed " if require_disarmed else ""}{expected}')
        if profile=='gps-rc-bench':
            if any(self.params.get(k)!=v for k,v in {'ARMING_SKIPCHK':GPS_RC_SKIP|(COMPASS_SKIP if getattr(self,'bench_compass_override',False) else 0),'FS_THR_ENABLE':0}.items()):errors.append('GPS/RC bench override not verified; disable Indoor Mode to restore')
            battery=self.instrument_status()
            if battery['voltage_v'] is None or battery['voltage_v']<=0:errors.append('Fresh battery voltage is required; native battery checks remain active')
            if time.monotonic()-self.last_gcs>6:errors.append('Authenticated GCS keepalive stale')
            return errors
        rc=self.rc_status();channel=int(self.params.get('RCMAP_THROTTLE',0));values=rc['channels_pwm']
        if not rc['fresh'] or rc['receiver_healthy'] is not True:errors.append('Bench test requires a fresh, healthy RC receiver')
        if not 1<=channel<=len(values) or values[channel-1] is None:errors.append('Actual RC throttle channel/mapping is unavailable')
        elif profile=='spring-centred':
            behavior=self.params.get('PILOT_THR_BHV')
            if behavior is None or time.monotonic()-getattr(self,'param_seen',{}).get('PILOT_THR_BHV',-math.inf)>45:
                errors.append('Waiting for fresh FC spring-centred throttle configuration (PILOT_THR_BHV, read-only)')
            elif not math.isfinite(behavior) or not int(behavior)&1:
                errors.append('FC is not configured for spring-centred throttle (PILOT_THR_BHV bit 0). No settings changed. Use Low-throttle bench and hold the stick fully down, or review transmitter setup on the FC.')
            names=[f'RC{channel}_{suffix}' for suffix in ['MIN','MAX','DZ','REVERSED']]+['THR_DZ']
            if any(name not in self.params or time.monotonic()-getattr(self,'param_seen',{}).get(name,-math.inf)>45 for name in names):
                errors.append('Waiting for fresh FC throttle calibration and THR_DZ (read-only)')
            else:
                low,high,dz,reverse,throttle_dz=[self.params[name] for name in names]
                if not all(math.isfinite(v) for v in [low,high,dz,reverse,throttle_dz]) or not (800<=low<high<=2200 and high-low>=500 and 0<=dz<high-low and reverse in [0,1] and 0<=throttle_dz<=400):
                    errors.append('Invalid FC throttle calibration; review RC calibration on the FC')
                else:
                    # ArduCopter RANGE input and get_control_mid(), not RCx_TRIM.
                    pwm=values[channel-1];effective=high+low-pwm if reverse else pwm
                    control=max(0,min(1000,1000*(effective-low-dz)/(high-low-dz)))
                    middle=int(1000*(int((low+high)/2)-low-dz)/(high-low-dz))
                    if not low<=pwm<=high or abs(pwm-(low+high)/2)>25 or abs(control-middle)>throttle_dz:
                        errors.append(f'Release spring-centred throttle to neutral: CH{channel} reads {pwm}; calibrated centre {(low+high)/2:.0f} PWM')
        elif values[channel-1]>1100:errors.append(f'Lower the actual RC throttle fully: CH{channel} reads {values[channel-1]} (must be 1100 or lower)')
        if time.monotonic()-self.last_gcs>6:errors.append('Authenticated GCS keepalive stale')
        return errors

    def bench_cycle(self,data):
        if not self.indoor_bench or data.get('props_removed') is not True:raise ValueError('Enable Indoor bench and explicitly confirm all propellers removed')
        errors=self.bench_checks()
        if errors:raise ValueError('; '.join(errors))
        self.phase='bench-arming';attempted=False
        try:
            attempted=True
            self.command(400,1,0)
            self.wait(self.armed,3,'Normal FC arming not confirmed')
            self.phase='bench-armed';end=time.monotonic()+10;self.bench_end_at=end
            while time.monotonic()<end:
                self.pump(min(.05,end-time.monotonic()),True)
                if not self.armed():break
                errors=self.bench_checks(require_disarmed=False)
                if errors:raise RuntimeError('Bench conditions changed: '+'; '.join(errors))
            return {'bench_test':True,'disarm_requested_after_s':10,'armed':False}
        finally:
            self.bench_end_at=None
            if attempted:
                self.phase='bench-disarming'
                self.command(400,0,0,interruptible=False)
                self.wait(lambda:not self.armed(),5,'Bench disarm not confirmed',False)
            self.phase='indoor-bench'

    def flight_rc_checks(self):
        # Select the profile from the FC configuration, never from a guessed PWM.
        params=getattr(self,'params',{})
        if not int(params.get('PILOT_THR_BHV',0))&1:return []
        now=time.monotonic();seen=getattr(self,'param_seen',{})
        rc=self.rc_status();channel=int(params.get('RCMAP_THROTTLE',0));values=rc['channels_pwm']
        names=['PILOT_THR_BHV','RCMAP_THROTTLE',f'RC{channel}_MIN',f'RC{channel}_MAX']
        if any(name not in params or now-seen.get(name,-math.inf)>45 for name in names):return ['Waiting for fresh spring-centred RC mapping/calibration']
        if not rc['fresh'] or rc['receiver_healthy'] is not True:return ['Spring-centred RC requires a fresh, healthy receiver']
        if not 1<=channel<=len(values) or values[channel-1] is None:return ['Actual RC throttle channel unavailable']
        low,high=params[f'RC{channel}_MIN'],params[f'RC{channel}_MAX'];pwm=values[channel-1]
        if not all(math.isfinite(v) for v in [low,high,pwm]) or not 800<=low<high<=2200 or high-low<500:return ['Invalid spring-centred throttle calibration']
        if abs(pwm-(low+high)/2)>25:return ['Release spring-centred throttle to calibrated neutral before autonomous takeoff']
        return []

    def blockers(self):
        errors=[];gps=self.cache.get('GPS_RAW_INT');battery=self.cache.get('SYS_STATUS');ekf=self.cache.get('EKF_STATUS_REPORT')
        if not self.armed() and not getattr(self,'indoor_bench',False):errors.extend(self.flight_rc_checks())
        if getattr(self,'bench_profile',None) and self.bench_profile.pending():errors.append('Temporary bench parameters must be restored before outdoor flight')
        if getattr(self,'bench_recovery_error',''):errors.append(self.bench_recovery_error)
        if not self.armed() and self.native_prearm_status() is False:errors.append('Native FC pre-arm checks have not passed; review FC alerts')
        if not self.fresh('HEARTBEAT'):errors.append('FC heartbeat stale')
        if not self.fresh('GLOBAL_POSITION_INT'):errors.append('Position stale')
        if not self.fresh('GPS_RAW_INT') or not gps or gps.fix_type<3 or gps.satellites_visible<8:errors.append('Need GPS 3D fix and at least 8 satellites')
        if not self.fresh('SYS_STATUS') or not battery or battery.battery_remaining<30:errors.append('Need a configured battery monitor showing at least 30%')
        if not self.fresh('EKF_STATUS_REPORT') or not ekf or not ekf.flags&16:errors.append('EKF absolute horizontal position unavailable')
        if 'ARMING_CHECK' in self.params:
            if self.params['ARMING_CHECK']==0:errors.append('FC arming checks must be enabled')
        elif self.params.get('ARMING_SKIPCHK')!=0:errors.append('FC arming-check configuration is unavailable or checks are skipped')
        if self.params.get('FS_GCS_ENABLE',0)<=0:errors.append('Configure the FC GCS-link failsafe before testing')
        if self.params.get('SYSID_MYGCS',self.params.get('MAV_GCS_SYSID'))!=255:errors.append('FC GCS system ID must match 255')
        if time.monotonic()-self.last_gcs>6:errors.append('Authenticated GCS keepalive stale')
        landed=self.cache.get('EXTENDED_SYS_STATE')
        if not self.armed() and (not landed or not self.fresh('EXTENDED_SYS_STATE',5) or landed.landed_state!=1):errors.append('FC has not confirmed on-ground state')
        return errors

    def pump(self,seconds=.05,interruptible=False):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            now=time.monotonic()
            if self.rc_release_at and now>=self.rc_release_at:self.release_rc()
            if interruptible and (self.interrupt.is_set() or now-self.last_gcs>6):raise RuntimeError('Operation interrupted or GCS link lost')
            if interruptible and self.phase=='uploading' and self.armed():raise RuntimeError('FC armed during upload; mission transfer stopped')
            if now-self.seen.get('HEARTBEAT',now)>10:raise ConnectionError('FC heartbeat lost')
            # Native FC GCS failsafe can trigger when authenticated uplink is lost.
            if now-self.last_hb>1 and now-self.last_gcs<6:self.m.mav.heartbeat_send(6,8,0,0,0);self.last_hb=now
            msg=self.m.recv_match(blocking=True,timeout=.03)
            if msg and msg.get_srcSystem()==self.m.target_system and msg.get_srcComponent()==1:
                kind=msg.get_type();self.cache[kind]=msg;self.seen[kind]=now;self.messages.append(msg)
                if kind=='PARAM_VALUE' and str(msg.param_id).strip('\x00') in self.read_params():
                    self.params[str(msg.param_id).strip('\x00')]=float(msg.param_value)
                    self.param_seen[str(msg.param_id).strip('\x00')]=now
                if kind=='MISSION_ITEM_REACHED':self.reached.add(msg.seq)
                if kind=='STATUSTEXT' and msg.severity<=4:self.error=str(msg.text)[:180]
            if now-self.last_params>15:
                for name in self.read_params():
                    self.m.mav.param_request_read_send(self.m.target_system,1,name.encode(),-1)
                self.last_params=now
            self.request_missing_telemetry()
            if now-self.last_publish>1:
                self.last_publish=now
                if self.fresh('GPS_RAW_INT') and self.cache['GPS_RAW_INT'].fix_type>=3:self.has_origin=True
                packet=normalize(self.cache,self.id,has_trusted_origin=self.has_origin,gps_fresh=self.fresh('GPS_RAW_INT'))
                if packet and self.fresh('GLOBAL_POSITION_INT') and self.fresh('HEARTBEAT'):
                    self.client.publish(f'skylink/drone/{self.id}/telemetry',json.dumps(packet),qos=0)
                if self.flew and not self.armed() and self.fresh('EXTENDED_SYS_STATE',5) and self.cache['EXTENDED_SYS_STATE'].landed_state==1:
                    self.phase='completed' if self.home and distance(self.position(),self.home)<=10 else 'landed-away-from-launch'
                elif self.flew and (self.mode()=='RTL' or (self.plan and self.cache.get('MISSION_CURRENT') and self.cache['MISSION_CURRENT'].seq==len(self.plan['route'])+3)):self.phase='returning'
                self.publish('status',{**self.instrument_status(),'agent_build':self.agent_build,'script_build':getattr(self,'script_build',''),'transport':dict(self.link_diagnostics),'gcs_keepalive_age_s':round(time.monotonic()-self.last_gcs,2) if self.last_gcs else None,'phase':self.phase,'fc_connected':self.fresh('HEARTBEAT'),'landed_state':getattr(self.cache.get('EXTENDED_SYS_STATE'),'landed_state',None) if self.fresh('EXTENDED_SYS_STATE',5) else None,'mode':self.mode(),'armed':self.armed(),'ready':not self.indoor_bench and not self.blockers() and not self.armed(),'blockers':self.blockers(),'actions':ACTIONS,'rc':self.rc_status(),'navigation':self.navigation_status(),'indoor_bench':self.indoor_bench,'bench_rc_profile':self.bench_rc_profile,'bench_blockers':self.bench_checks() if self.indoor_bench else [],'bench_compass_override':self.bench_compass_override,'bench_active':self.bench_active,'bench_restore_pending':self.bench_profile.pending(),'bench_recovery_error':self.bench_recovery_error,'bench_remaining_s':max(0,round(self.bench_end_at-time.monotonic(),1)) if self.bench_end_at is not None else None,'servo_configured':all(os.getenv(n) for n in ['APEX_SERVO_CHANNEL','APEX_SERVO_OPEN_PWM','APEX_SERVO_CLOSE_PWM']),'plan_hash':self.plan_hash,'error':self.error,'fc_checks':dict(self.params),'launch_coordinate':list((self.home if self.armed() and self.home else self.position())[:2]),'reached_items':sorted(self.reached),'altitude_m':self.instrument_status()['altitude_m'],'home_distance_m':distance(self.position(),self.home) if self.home else None})

    def ground(self):
        s=self.cache.get('EXTENDED_SYS_STATE')
        if not self.fresh('HEARTBEAT') or not self.fresh('EXTENDED_SYS_STATE',5) or not s or s.landed_state!=1:raise ValueError('FC must confirm fresh on-ground state')

    def release_rc(self):
        self.m.mav.rc_channels_override_send(self.m.target_system,1,0,0,0,0,0,0,0,0);self.rc_release_at=0

    def manual(self,action,data):
        if action in ['indoor-mode','outdoor-mode']:
            self.ground()
            if self.armed():raise ValueError('Disarm before changing the bench profile')
            if action=='indoor-mode':
                if data.get('props_removed') is not True:raise ValueError('Confirm propellers removed before entering Indoor bench')
                profile=data.get('bench_rc_profile','low-throttle')
                if profile not in BENCH_MODES:raise ValueError('Unknown bench RC profile')
                compass_override=data.get('compass_override',False)
                if type(compass_override) is not bool:raise ValueError('Compass override must be true or false')
                if compass_override and profile!='gps-rc-bench':raise ValueError('Compass override is available only for the GPS/RC props-off profile')
                if self.indoor_bench:raise ValueError('Turn Indoor Mode off before changing its profile')
                self.set_mode(BENCH_MODES[profile])
                if profile=='gps-rc-bench':self.bench_profile.enter(compass_override=compass_override)
                self.bench_rc_profile=profile;self.bench_compass_override=compass_override;self.indoor_bench=True;self.phase='indoor-bench'
            else:
                if getattr(self,'bench_profile',None):self.bench_profile.restore()
                self.indoor_bench=False;self.bench_active=False;self.bench_compass_override=False;self.bench_recovery_error='';self.phase='connected'
            return {'indoor_bench':self.indoor_bench,'bench_rc_profile':getattr(self,'bench_rc_profile','low-throttle'),'mode':self.mode(),'compass_override':getattr(self,'bench_compass_override',False),'parameters_changed':getattr(self,'bench_rc_profile','low-throttle')=='gps-rc-bench'}
        if action=='bench-arm':
            if not self.indoor_bench or data.get('props_removed') is not True:raise ValueError('Enable Indoor Mode and confirm all propellers removed')
            errors=self.bench_checks()
            if errors:raise ValueError('; '.join(errors))
            self.bench_active=True
            try:self.command(400,1,0);self.wait(self.armed,5,'Native bench arming not confirmed')
            except BaseException:
                if self.armed():
                    self.ground();self.command(400,0,0,interruptible=False)
                    self.wait(lambda:not self.armed(),5,'Bench cleanup disarm not confirmed',False)
                self.bench_active=False
                raise
            self.phase='bench-armed';return {'armed':True,'bench_active':True,'fixed_disarm_timer':False}
        if action=='bench-arm-test':return self.bench_cycle(data)
        if self.indoor_bench and action in ['arm','takeoff','prepare-takeoff']:
            raise ValueError('Indoor bench permits only explicit bench arming; flight is disabled')
        if action=='arm':
            self.ground()
            if self.armed():raise ValueError('FC is already armed')
            errors=self.blockers()+self.flight_rc_checks()
            if errors:raise ValueError('; '.join(errors))
            # Outdoor ARM must not energise motors in manual-throttle STABILIZE.
            # Confirm GUIDED before normal arming; this does not request takeoff.
            self.phase='guided';self.set_mode('GUIDED')
            self.phase='arming';self.command(400,1,0)
            self.wait(self.armed,8,'FC arming not confirmed')
            self.phase='armed-ground'
            return {'armed':True,'mode':'GUIDED','takeoff_started':False}
        if action=='disarm':
            self.ground();self.command(400,0,0);self.wait(lambda:not self.armed(),8,'FC disarm not confirmed');self.bench_active=False;return {'armed':False}
        if action in ['takeoff','prepare-takeoff']:
            if data.get('prepared_only') and (not self.armed() or self.phase!='takeoff-ready' or self.mode()!='GUIDED'):
                raise ValueError('Fleet arming readiness changed; climb cancelled')
            if data.get('plan_hash') is not None and data['plan_hash']!=self.plan_hash:raise ValueError('Takeoff plan no longer matches the verified upload')
            altitude=data.get('altitude_m')
            if isinstance(altitude,bool) or not isinstance(altitude,(int,float)) or not math.isfinite(altitude) or not 1<=altitude<=60:raise ValueError('Takeoff altitude must be 3.3–196.9 ft')
            self.ground()
            errors=self.blockers()+self.flight_rc_checks()
            if errors:raise ValueError('; '.join(errors))
            arm_requested=False
            try:
                if not data.get('prepared_only'):self.home=self.position()
                # GUIDED owns throttle before motors arm, including sprung RCs.
                if not data.get('prepared_only'):
                    self.phase='guided';self.set_mode('GUIDED')
                if not self.armed():
                    self.phase='arming';arm_requested=True
                    self.command(400,1,0)
                    self.wait(self.armed,8,'FC arming not confirmed')
                if action=='prepare-takeoff':
                    self.phase='takeoff-ready'
                    return {'armed':True,'mode':'GUIDED','takeoff_ready':True}
                self.phase='taking-off';self.command(22,0,0,0,0,0,0,altitude)
                self.wait(lambda:self.takeoff_confirmed(altitude),80,'Takeoff not confirmed: need fresh airborne state and assigned altitude')
                self.flew=True;self.phase='manual-flight'
                return {'mode':'GUIDED','altitude_m':self.position()[2]}
            except BaseException:
                # Undo only this operation's arming, and only while the FC still
                # confirms it is on the ground. Never force-disarm in flight.
                landed=self.cache.get('EXTENDED_SYS_STATE')
                if arm_requested and self.armed() and self.fresh('EXTENDED_SYS_STATE',3) and landed and landed.landed_state==1:
                    try:
                        self.command(400,0,0,interruptible=False)
                        self.wait(lambda:not self.armed(),5,'Ground takeoff cleanup disarm not confirmed',False)
                    except Exception as error:print('Takeoff cleanup unconfirmed: '+str(error),flush=True)
                raise
        if action=='set-mode':
            mode=data.get('mode')
            if self.indoor_bench and (self.armed() or mode not in ['STABILIZE','ALT_HOLD']):raise ValueError('Exit Indoor bench before selecting a flight mode')
            if mode not in ['STABILIZE','ALT_HOLD','LOITER','GUIDED','AUTO','RTL','LAND']:raise ValueError('Unsupported flight mode')
            if mode=='LAND' and data.get('landing_area_clear') is not True:raise ValueError('Review the landing area before LAND')
            if mode=='AUTO' and (not self.plan or not self.armed()):raise ValueError('AUTO requires an armed FC and a verified mission')
            self.set_mode(mode);return {'mode':self.mode()}
        if action in ['servo-open','servo-close']:
            self.ground()
            if self.armed():raise ValueError('Servo bench controls require a disarmed FC')
            names=['APEX_SERVO_CHANNEL','APEX_SERVO_OPEN_PWM' if action=='servo-open' else 'APEX_SERVO_CLOSE_PWM']
            if not all(os.getenv(n) for n in names):raise ValueError('Configure the actual payload servo channel and PWM endpoints first')
            channel,pwm=[int(os.environ[n]) for n in names]
            if not 1<=channel<=16 or not 800<=pwm<=2200:raise ValueError('Invalid payload servo configuration')
            self.command(183,channel,pwm);return {'servo_command_acknowledged':True,'channel':channel,'pwm':pwm}
        if action=='rc-release':self.release_rc();return {'override_released':True}
        if action=='rc-test':
            self.ground()
            if self.armed():raise ValueError('TEST SEND is a ground-only disarmed RC test')
            values=data.get('channels')
            if not isinstance(values,list) or len(values)!=4 or any(isinstance(v,bool) or not isinstance(v,int) or not 1000<=v<=2000 for v in values):raise ValueError('Provide four integer PWM values from 1000–2000')
            if values[2]!=1000:raise ValueError('Ground RC test requires throttle at 1000')
            self.m.mav.rc_channels_override_send(self.m.target_system,1,*values,65535,65535,65535,65535);self.rc_release_at=time.monotonic()+2
            try:
                self.cache.pop('RC_CHANNELS',None)
                self.wait(lambda:self.cache.get('RC_CHANNELS') and self.fresh('RC_CHANNELS',1) and all(getattr(self.cache['RC_CHANNELS'],f'chan{i+1}_raw')==v for i,v in enumerate(values)),1.5,'RC values were not observed; override released')
                return {'rc_values_observed':True,'auto_release_s':2}
            except Exception:self.release_rc();raise
        if action=='clear-mission':
            self.ground()
            if self.armed():raise ValueError('Mission clear requires a disarmed FC')
            self.messages.clear();self.m.mav.mission_clear_all_send(self.m.target_system,1);ack=[None]
            self.wait(lambda:bool(ack.__setitem__(0,self.take('MISSION_ACK')) or ack[0]),8,'Mission clear acknowledgement timed out')
            if ack[0].type!=0:raise ValueError('FC rejected mission clear')
            self.messages.clear();self.m.mav.mission_request_list_send(self.m.target_system,1);count=[None]
            self.wait(lambda:bool(count.__setitem__(0,self.take('MISSION_COUNT')) or count[0]),8,'Mission clear readback timed out')
            if count[0].count>1:raise ValueError('FC still reports executable mission items')
            self.plan=None;self.plan_hash=None;self.reached.clear();self.phase='connected';return {'mission_cleared':True,'remaining_home_items':count[0].count}
        raise ValueError('Unsupported manual action')

    def wait(self,predicate,timeout,label,interruptible=True):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if predicate():return
            self.pump(.05,interruptible)
        raise TimeoutError(label+(': '+self.error if self.error else ''))

    def take(self,kind,match=lambda m:True):
        for msg in list(self.messages):
            if msg.get_type()==kind and match(msg):self.messages.remove(msg);return msg

    def command(self,command,*params,interruptible=True):
        self.messages.clear()
        self.m.mav.command_long_send(self.m.target_system,1,command,0,*(list(params)+[0]*(7-len(params))))
        ack=[None]
        def received():
            result=self.take('COMMAND_ACK',lambda m:m.command==command)
            if result and result.result!=5:ack[0]=result;return True
            return False
        self.wait(received,12,f'Command {command} acknowledgement timed out',interruptible)
        if ack[0].result!=0:raise RuntimeError(f'FC rejected command {command}: result {ack[0].result}; {self.error}')

    def set_mode(self,name,interruptible=True):
        self.command(176,1,self.m.mode_mapping()[name],interruptible=interruptible)
        self.wait(lambda:self.mode()==name,8,f'FC did not enter {name}',interruptible)

    def rtl_altitude(self):
        name='RTL_ALT_M' if 'RTL_ALT_M' in self.params else 'RTL_ALT'
        value=self.params.get(name)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
            raise ValueError('A known native FC RTL altitude is required before upload')
        if time.monotonic()-getattr(self,'param_seen',{}).get(name,-math.inf)>45:
            raise ValueError('Waiting for fresh native FC RTL altitude')
        altitude=value if name=='RTL_ALT_M' else value/100
        if not 1<=altitude<=60:raise ValueError('Native RTL altitude must be within the 3.3–196.9 ft prototype envelope')
        return altitude

    def upload(self,plan):
        if self.armed():raise ValueError('Upload is ground-only and requires disarmed FC')
        if self.blockers():raise ValueError('; '.join(self.blockers()))
        if plan.get('end_action')!='RTL':raise ValueError('Physical test missions must end with RTL')
        altitude=float(plan['altitude_m']);speed=float(plan['speed_mps']);route=plan['route']
        if not 1<=altitude<=60 or not 1<=speed<=5 or not 1<=len(route)<=600:raise ValueError('Test limits: altitude 3.3–196.9 ft, speed 1–5 m/s, 1–600 waypoints')
        # Search layers and native RTL height are separate. GCS checks all
        # horizontal search/transit/return envelopes regardless of altitude.
        rtl=self.rtl_altitude()
        home=self.position()
        self.phase='uploading'
        items=[(16,home[0],home[1],0,0),(22,home[0],home[1],altitude,0),(178,0,0,0,speed)]
        for waypoint in route:
            lon,lat=waypoint['coordinate']
            if not all(isinstance(v,(float,int)) and math.isfinite(v) for v in [lat,lon]) or abs(lat)>90 or abs(lon)>180 or distance(home,(lat,lon))>500:raise ValueError('Waypoint exceeds the 500 m launch-radius test limit')
            items.append((16,lat,lon,altitude,0))
        items.append((20,0,0,0,0));self.messages.clear()
        self.m.mav.mission_count_send(self.m.target_system,1,len(items));requested=set();end=time.monotonic()+60;last_progress=time.monotonic()
        while time.monotonic()<end:
            self.pump(.05,True)
            req=self.take('MISSION_REQUEST_INT') or self.take('MISSION_REQUEST')
            if req:
                seq=req.seq
                if not 0<=seq<len(items):raise ValueError('FC requested an invalid mission item')
                cmd,lat,lon,z,speed_value=items[seq];p1=1 if cmd==178 else 0;p2=speed_value if cmd==178 else 0
                # INT response is also used for deprecated float requests, avoiding float32 coordinate loss.
                self.m.mav.mission_item_int_send(self.m.target_system,1,seq,3,cmd,0,1,p1,p2,0,0,int(round(lat*1e7)),int(round(lon*1e7)),z)
                requested.add(seq);last_progress=time.monotonic()
            ack=self.take('MISSION_ACK')
            if ack:
                if ack.type!=0 or len(requested)!=len(items):raise RuntimeError('FC rejected or incompletely acknowledged mission upload')
                break
            if time.monotonic()-last_progress>3 and not requested:self.m.mav.mission_count_send(self.m.target_system,1,len(items));last_progress=time.monotonic()
        else:raise TimeoutError('Mission upload timed out')
        # Read back every executable item. FC owns home item zero.
        for seq,item in enumerate(items[1:],1):
            reply=[None]
            for attempt in range(3):
                self.messages.clear();self.m.mav.mission_request_int_send(self.m.target_system,1,seq)
                try:self.wait(lambda:bool(reply.__setitem__(0,self.take('MISSION_ITEM_INT',lambda m:m.seq==seq)) or reply[0]),3,'Mission readback timeout');break
                except TimeoutError:
                    if attempt==2:raise
            actual=reply[0];cmd,lat,lon,z,speed_value=item
            if actual.command!=cmd or abs(actual.z-z)>.1 or abs(actual.x-round(lat*1e7))>2 or abs(actual.y-round(lon*1e7))>2 or (cmd==178 and abs(actual.param2-speed_value)>.01):raise RuntimeError(f'Mission readback mismatch at item {seq}: got command={actual.command}, x={actual.x}, y={actual.y}, z={actual.z}; expected {item}')
        self.m.mav.mission_ack_send(self.m.target_system,1,0)
        self.plan,self.plan_hash,self.home=plan,digest(plan),home;self.phase='prepared';self.error='';self.reached.clear();self.flew=False;self.verified_rtl_altitude_m=rtl
        return {'plan_hash':self.plan_hash,'items_verified':len(items),'rtl_altitude_m':rtl}

    def takeoff_confirmed(self,altitude):
        landed=self.cache.get('EXTENDED_SYS_STATE')
        return bool(self.armed() and self.fresh('HEARTBEAT') and self.fresh('GLOBAL_POSITION_INT')
                    and self.fresh('EXTENDED_SYS_STATE',3) and landed and landed.landed_state==2
                    and self.position()[2]>=altitude*.9)

    def start_search(self,data):
        if not self.plan or data.get('plan_hash')!=self.plan_hash:raise ValueError('Search start requires the matching verified mission')
        if not self.armed() or self.mode()!='GUIDED' or self.phase!='manual-flight' or not self.flew:raise ValueError('Search start requires confirmed GUIDED flight')
        self.wait(lambda:self.takeoff_confirmed(self.plan['altitude_m']),8,'FC did not confirm fresh airborne state and assigned altitude before AUTO')
        if not self.armed() or self.mode()!='GUIDED':raise ValueError('Aircraft state changed while waiting for AUTO readiness')
        errors=self.blockers()
        if errors:raise ValueError('; '.join(errors))
        if getattr(self,'verified_rtl_altitude_m',None) is None or not math.isclose(self.rtl_altitude(),self.verified_rtl_altitude_m,rel_tol=0,abs_tol=.01):raise ValueError('Native RTL configuration changed; mission start stopped')
        # GUIDED has already executed takeoff. Start at the first search NAV item,
        # and apply speed explicitly instead of repeating NAV_TAKEOFF in AUTO.
        self.command(178,1,self.plan['speed_mps'],-1)
        self.cache.pop('MISSION_CURRENT',None)
        self.m.mav.mission_set_current_send(self.m.target_system,1,3)
        self.wait(lambda:bool(self.cache.get('MISSION_CURRENT') and self.cache['MISSION_CURRENT'].seq==3),8,'First search waypoint not confirmed')
        self.set_mode('AUTO');self.phase='searching'
        return {'plan_hash':self.plan_hash,'mode':'AUTO','mission_start_index':3}

    def execute(self,packet):
        data=packet['payload'];action=data['action'];self.interrupt.clear();self.error=''
        if getattr(self,'bench_recovery_error','') and action not in ['disarm','outdoor-mode']:
            raise ValueError('Bench recovery must be resolved before controls are available: '+self.bench_recovery_error)
        if self.indoor_bench and action in ['upload','launch','start-search','resume','hold','rtl','land']:
            raise ValueError('Autonomous flight is disabled in Indoor bench; no indoor positioning controller is configured')
        if action=='upload':return self.upload(data['plan'])
        if action=='start-search':return self.start_search(data)
        if action in ['arm','disarm','takeoff','prepare-takeoff','set-mode','servo-open','servo-close','rc-test','rc-release','clear-mission','indoor-mode','outdoor-mode','bench-arm-test','bench-arm']:return self.manual(action,data)
        if action=='launch':
            if self.armed() or not self.plan or data.get('plan_hash')!=self.plan_hash:raise ValueError('Launch requires a matching verified upload and disarmed FC')
            errors=self.blockers()+self.flight_rc_checks()
            if errors:raise ValueError('; '.join(errors))
            if getattr(self,'verified_rtl_altitude_m',None) is None or not math.isclose(self.rtl_altitude(),self.verified_rtl_altitude_m,rel_tol=0,abs_tol=.01):
                raise ValueError('Native RTL configuration changed since verification; upload the mission again')
            self.phase='guided';self.home=self.position();self.set_mode('GUIDED')
            self.phase='arming';self.command(400,1,0)
            self.wait(self.armed,8,'FC did not arm')
            self.phase='taking-off';self.command(22,0,0,0,0,0,0,self.plan['altitude_m'])
            self.wait(lambda:self.takeoff_confirmed(self.plan['altitude_m']),80,'Takeoff not confirmed: need fresh airborne state and assigned altitude')
            self.phase='manual-flight';self.flew=True
            return self.start_search(data)
        if action=='resume':
            if not self.armed() or not self.plan:raise ValueError('Resume requires an airborne FC with a verified mission')
            self.set_mode('AUTO');self.phase='searching'
        elif action in ['hold','rtl','land']:
            if not self.armed():raise ValueError('FC is not armed')
            self.set_mode({'hold':'LOITER','rtl':'RTL','land':'LAND'}[action],False)
            self.phase={'hold':'held','rtl':'returning','land':'landing'}[action]
        return {'mode':self.mode()}

    def run(self):
        try:
            self.startup_recovery()
            while True:
                self.pump(.1)
                self.bench_watchdog()
                try:packet=self.queue.get_nowait()
                except queue.Empty:continue
                if packet['expires_at']<time.time():self.publish('receipt',{'ok':False,'error':'Command expired before execution'},command_id=packet['id']);continue
                try:
                    result=self.execute(packet);self.publish('receipt',{'ok':True,**result},command_id=packet['id'])
                except Exception as error:
                    self.error=str(error)[:250];self.phase='operation-failed'
                    # Ordinary ground disarm only, never force-disarm or airborne disarm.
                    if packet['payload']['action']=='launch' and self.armed() and self.cache.get('EXTENDED_SYS_STATE') and self.cache['EXTENDED_SYS_STATE'].landed_state==1:
                        try:self.command(400,0,0,interruptible=False)
                        except Exception:pass
                    self.publish('receipt',{'ok':False,'error':self.error},command_id=packet['id'])
        finally:
            if self.indoor_bench and self.armed():
                try:
                    self.ground();self.command(400,0,0,interruptible=False)
                except Exception as error:print('Bench shutdown disarm unconfirmed: '+str(error),flush=True)
            if self.bench_profile.pending() and not self.armed():
                try:self.ground();self.bench_profile.restore()
                except Exception as error:print('Bench restoration remains pending: '+str(error),flush=True)
            self.m.close();self.client.disconnect();self.client.loop_stop()

def main():
    def shutdown(signum,frame):raise SystemExit(0)
    signal.signal(signal.SIGTERM,shutdown)
    p=argparse.ArgumentParser();p.add_argument('--connection',required=True);p.add_argument('--drone-id');p.add_argument('--baud',type=int,default=115200);a=p.parse_args()
    if not a.drone_id:
        from device_profile import resolve_identity
        a.drone_id=resolve_identity(wait=True)['drone_id']
    if os.getenv('APEX_FLIGHT_CONTROL')!='1':raise ValueError('APEX_FLIGHT_CONTROL=1 is required')
    key=json.loads(Path(os.environ['APEX_FLIGHT_KEY_FILE']).read_text())['key']
    FlightAgent(a.connection,a.drone_id,key,os.getenv('MQTT_BROKER','127.0.0.1'),int(os.getenv('MQTT_PORT','1883')),a.baud).run()
if __name__=='__main__':main()
