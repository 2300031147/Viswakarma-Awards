#!/usr/bin/env python3
"""Launch ONLY child-owned local ArduCopter simulations, upload planned routes and record evidence.
No user-supplied MAVLink endpoint is accepted. Never connect this harness to aircraft.
"""
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from pymavlink import mavutil
from server import create_app
from planner import plan_mission
from werkzeug.serving import make_server
import requests

BIN_URL='https://firmware.ardupilot.org/Copter/stable/SITL_x86_64_linux_gnu/arducopter'
EXPECTED_SHA256='caed35e4cb796ec06cac40b09566a18251771486b1cbac5e2bf16b7a5ed5045d'
PARAM_URL='https://raw.githubusercontent.com/ArduPilot/ardupilot/Copter-4.7.2/Tools/autotest/default_params/copter.parm'
WORK=ROOT/'.runtime/sitl';QA=ROOT/'qa';WORK.mkdir(parents=True,exist_ok=True);QA.mkdir(exist_ok=True)

def download(url,path):
    if not path.exists():
        with urlopen(url,timeout=60) as r:path.write_bytes(r.read())

def distance(a,b):return math.hypot((a[0]-b[0])*111320,(a[1]-b[1])*111320*math.cos(math.radians(a[0])))

class Vehicle:
    def __init__(self,index,assignment,token):
        self.index=index;self.assignment=assignment;self.token=token;self.messages=[];self.acks=[];self.reached=[];self.rows=[];self.sent=0;self.max_alt=0;self.armed_seen=False
        self.home=(16.5064+index*.00006,80.6473)
        self.data={'drone_id':f'sitl-{index+1}','name':f'SITL Sentinel {index+1}','transport':'sitl','battery_pct':100,'gps_sats':0,'gps_fix':0,'lat':self.home[0],'lon':self.home[1]}
        self.last_heartbeat=0;self.last_push=0;self.phase='initializing';self.m=None
    def pump(self,seconds=.1):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            now=time.monotonic()
            if now-self.last_heartbeat>.5:
                self.m.mav.heartbeat_send(6,8,0,0,0);self.last_heartbeat=now
            msg=self.m.recv_match(blocking=True,timeout=.05)
            if not msg:continue
            t=msg.get_type()
            if t=='GLOBAL_POSITION_INT':
                self.data.update(lat=msg.lat/1e7,lon=msg.lon/1e7,altitude_m=msg.relative_alt/1000,speed_mps=math.hypot(msg.vx,msg.vy)/100,heading_deg=(msg.hdg/100 if msg.hdg!=65535 else 0))
                self.max_alt=max(self.max_alt,self.data['altitude_m'])
            elif t=='GPS_RAW_INT':self.data.update(gps_fix=msg.fix_type,gps_sats=msg.satellites_visible)
            elif t=='SYS_STATUS':self.data.update(battery_pct=max(0,msg.battery_remaining),voltage_v=msg.voltage_battery/1000)
            elif t=='HEARTBEAT':
                self.data.update(mode=mavutil.mode_string_v10(msg),armed=bool(msg.base_mode&128));self.armed_seen|=self.data['armed']
            elif t=='STATUSTEXT':self.messages.append(msg.text)
            elif t=='COMMAND_ACK':self.acks.append((msg.command,msg.result))
            elif t=='MISSION_ITEM_REACHED':
                route=self.assignment['route'];waypoint=route[msg.seq-1] if 1<=msg.seq<=len(route) else {}
                self.reached.append({'seq':msg.seq,'cell_id':waypoint.get('cell_id'),'phase':self.phase,'time':time.time()})
            if now-self.last_push>getattr(self,'record_interval',.5) and 'altitude_m' in self.data and self.data.get('gps_fix',0)>=3:
                packet={**self.data,'timestamp':time.time()}
                r=requests.post('http://127.0.0.1:5051/api/ingest',json=packet,headers={'Authorization':f'Bearer {self.token}'},timeout=3)
                r.raise_for_status();self.sent+=1;self.last_push=now
                self.rows.append({'time':packet['timestamp'],'phase':self.phase,**{k:packet.get(k) for k in ['lat','lon','altitude_m','mode','armed','gps_fix']}})
    def until(self,test,timeout,description):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            self.pump(.15)
            if test():return
        raise RuntimeError(f'{description} timed out; state={self.data}; recent={self.messages[-6:]}')
    def command(self,command,*params):
        params=list(params)+[0]*7
        self.m.mav.command_long_send(self.m.target_system,1,command,0,*params[:7])
    def set_mode(self,mode):
        self.m.set_mode(mode);self.until(lambda:self.data.get('mode')==mode,8,f'{mode} mode')
    def upload(self):
        a=self.assignment;alt=a['altitude_m'];lat,lon=self.home
        items=[(16,lat,lon,alt),*[(16,w['coordinate'][1],w['coordinate'][0],alt) for w in a['route']],(20,0,0,0)]
        self.m.mav.mission_count_send(self.m.target_system,1,len(items))
        deadline=time.monotonic()+15;requested=set();ack=None
        while time.monotonic()<deadline:
            msg=self.m.recv_match(type=['MISSION_REQUEST','MISSION_REQUEST_INT','MISSION_ACK'],blocking=True,timeout=1)
            if not msg:continue
            if msg.get_type()=='MISSION_ACK':ack=msg.type;break
            seq=msg.seq;cmd,x,y,z=items[seq];requested.add(seq)
            self.m.mav.mission_item_int_send(self.m.target_system,1,seq,3,cmd,0,1,0,2,0,0,int(x*1e7),int(y*1e7),z)
        if ack!=0 or len(requested)!=len(items):raise RuntimeError(f'Mission upload incomplete: ack={ack},items={len(requested)}/{len(items)}')
        return len(items)
    def run(self):
        folder=WORK/f'vehicle-{self.index+1}';folder.mkdir(exist_ok=True)
        defaults=folder/'defaults.parm';defaults.write_text((WORK/'copter.parm').read_text()+f'\nSYSID_THISMAV {self.index+1}\nRTL_ALT {int(self.assignment["altitude_m"]*100)}\nRTL_LOIT_TIME 1000\n')
        port=5770+self.index*10
        log=(QA/f'sitl-vehicle-{self.index+1}.log').open('w')
        proc=subprocess.Popen([str(WORK/'arducopter'),'--model','quad','--speedup','4','--instance',str(self.index+1),'--home',f'{self.home[0]},{self.home[1]},30,0','--defaults',str(defaults),'--serial0',f'tcp:{port}','--wipe'],cwd=folder,stdout=log,stderr=subprocess.STDOUT)
        result={'drone_id':self.data['drone_id'],'passed':False}
        try:
            for _ in range(60):
                if proc.poll() is not None:raise RuntimeError('SITL process exited')
                try:self.m=mavutil.mavlink_connection(f'tcp:127.0.0.1:{port}',source_system=240+self.index);break
                except OSError:time.sleep(.25)
            if self.m is None:raise RuntimeError('SITL endpoint unavailable')
            self.m.wait_heartbeat(timeout=10)
            self.m.mav.request_data_stream_send(self.m.target_system,1,0,5,1)
            self.until(lambda:self.data.get('gps_fix',0)>=3 and self.data.get('mode') is not None,25,'GPS readiness')
            self.pump(12)
            count=self.upload();self.set_mode('GUIDED')
            self.phase='arming';self.command(400,1)
            self.until(lambda:self.data.get('armed'),15,'Normal arming (no force-arm)')
            self.phase='takeoff';self.command(22,0,0,0,0,0,0,self.assignment['altitude_m'])
            self.until(lambda:self.data.get('altitude_m',0)>=self.assignment['altitude_m']*.92,30,'Takeoff')
            self.m.mav.mission_set_current_send(self.m.target_system,1,1);self.set_mode('AUTO');self.phase='search';self.pump(2)
            self.acks.clear();self.command(193,0);self.phase='pause';self.until(lambda:(193,0) in self.acks,8,'Pause acknowledgement');self.pump(2)
            pause_mode=self.data['mode'];pause_start=(self.data['lat'],self.data['lon']);self.pump(2)
            pause_drift=distance(pause_start,(self.data['lat'],self.data['lon']))
            self.acks.clear();self.command(193,1);self.until(lambda:(193,0) in self.acks,8,'Resume acknowledgement');self.phase='search-resumed'
            self.until(lambda:any(t.startswith('Mission:') and t.endswith(' RTL') for t in self.messages),75,'Execution of mission RTL command')
            self.phase='rtl';self.until(lambda:not self.data.get('armed'),50,'Automatic landing and disarming')
            error=distance(self.home,(self.data['lat'],self.data['lon']))
            assert error<5,f'Landing outside 5 m tolerance: {error}'
            assert pause_drift<5,f'Pause drift outside 5 m tolerance: {pause_drift}'
            result.update(passed=True,mission_items=count,telemetry_packets=self.sent,max_altitude_m=round(self.max_alt,2),landing_error_m=round(error,2),pause_mode=pause_mode,pause_drift_m=round(pause_drift,2),pause_resume_acknowledged=True,rtl_evidence=[t for t in self.messages if t.startswith('Mission:') and t.endswith(' RTL')],normal_arming=True,autonomous_rtl=True,landed_disarmed=True)
        except Exception as e:result['error']=str(e)
        finally:
            if self.m:self.m.close()
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            log.close();(QA/f'sitl-track-{self.index+1}.json').write_text(json.dumps(self.rows,indent=2))
        print(json.dumps(result),flush=True);return result

def main():
    download(BIN_URL,WORK/'arducopter')
    if hashlib.sha256((WORK/'arducopter').read_bytes()).hexdigest()!=EXPECTED_SHA256:raise RuntimeError('SITL binary differs from the reviewed 4.7.2 build; inspect its official version and source before updating the pinned hash')
    (WORK/'arducopter').chmod(0o755);download(PARAM_URL,WORK/'copter.parm')
    token=secrets.token_urlsafe(24);os.environ['APEX_INGEST_TOKEN']=token
    db=WORK/'sitl-test.db'
    if db.exists():db.unlink()
    app,_,control=create_app(str(db),mode='sitl',start_background=True)
    server=make_server('127.0.0.1',5051,app,threaded=True);threading.Thread(target=server.serve_forever,daemon=True).start()
    boundary=[[80.6470,16.5061],[80.6480,16.5061],[80.6480,16.5070],[80.6470,16.5070]]
    plan=plan_mission({'boundary':boundary,'spacing_m':30,'altitude_m':20,'speed_mps':5,'drone_ids':['sitl-1','sitl-2','sitl-3'],'name':'ArduPilot SITL validation'},['sitl-1','sitl-2','sitl-3'])
    plan.update(id='sitl-validation',environment='sitl',created_at=time.time(),status='active',simulation_only=True)
    control.missions[plan['id']]=plan;control.active_id=plan['id'];control.store.put('missions',plan['id'],plan)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            results=list(pool.map(lambda v:v.run(),[Vehicle(i,a,token) for i,a in enumerate(plan['assignments'])]))
        snapshot=control.snapshot();assert len(snapshot['drones'])==3
        report={'timestamp':time.time(),'simulator':'Official ArduCopter 4.7.2 / quad model / 4× time','binary_url':BIN_URL,'binary_sha256':hashlib.sha256((WORK/'arducopter').read_bytes()).hexdigest(),'parameters_url':PARAM_URL,'scope':'Three independent ArduPilot autopilots; planner-generated route upload, normal arming, takeoff, AUTO, pause/resume, RTL, landing, token-authenticated telemetry ingestion. No physical airframe, perception or RF propagation validation.','passed':all(r['passed'] for r in results),'vehicles':results,'gcs_registered_aircraft':len(snapshot['drones']),'mission':plan}
        (QA/'sitl-results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
        return 0 if report['passed'] else 1
    finally:server.shutdown()
if __name__=='__main__':raise SystemExit(main())
