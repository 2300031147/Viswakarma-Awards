#!/usr/bin/env python3
"""Retire one harness-owned SITL aircraft, replan pending cells, fly the two new routes.
Generic independent quad worlds; no physical endpoint is accepted.
"""
import concurrent.futures
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
from test_sitl import Vehicle, ROOT, WORK, QA, BIN_URL, PARAM_URL, EXPECTED_SHA256, download, distance
sys.path.insert(0,str(ROOT/'backend'))
from planner import plan_mission
from recovery import redistribute
from server import create_app
from werkzeug.serving import make_server
from pymavlink import mavutil

class Coordinator:
    def __init__(self,plan):self.plan=plan;self.vehicles=[];self.retired=threading.Event();self.barrier=threading.Barrier(2,action=self.replan,timeout=40);self.transfers=[];self.revised=None
    def replan(self):
        plan=copy.deepcopy(self.plan)
        for cell in plan['cells']:
            if any(distance((r['lat'],r['lon']),(cell['center'][1],cell['center'][0]))<3 for v in self.vehicles for r in v.rows if r.get('gps_fix',0)>=3):cell['status']='searched'
        drones={v.data['drone_id']:{'id':v.data['drone_id'],'online':True,'mission_state':'retired' if v.index==0 else 'searching','telemetry':dict(v.data)} for v in self.vehicles}
        revised,self.transfers,_=redistribute(plan,drones,{'sitl-1'});self.revised=revised
        assert self.transfers,'Test retired aircraft had no remaining cells'
        for v in self.vehicles[1:]:v.assignment=next(a for a in revised['assignments'] if a['drone_id']==v.data['drone_id'])

class RecoveryVehicle(Vehicle):
    def __init__(self,index,assignment,token,coordinator):super().__init__(index,assignment,token);self.coordinator=coordinator;self.record_interval=.1
    def run(self):
        folder=WORK/f'recovery-vehicle-{self.index+1}';folder.mkdir(exist_ok=True)
        defaults=folder/'defaults.parm';defaults.write_text((WORK/'copter.parm').read_text()+f'\nSYSID_THISMAV {self.index+1}\nRTL_ALT {int(self.assignment["altitude_m"]*100)}\nRTL_LOIT_TIME 1000\n')
        port=5800+self.index*10;log=(QA/f'recovery/sitl-vehicle-{self.index+1}.log').open('w')
        proc=subprocess.Popen([str(WORK/'arducopter'),'--model','quad','--speedup','4','--instance',str(self.index+4),'--home',f'{self.home[0]},{self.home[1]},30,0','--defaults',str(defaults),'--serial0',f'tcp:{port}','--wipe'],cwd=folder,stdout=log,stderr=subprocess.STDOUT)
        result={'drone_id':self.data['drone_id'],'passed':False}
        try:
            for _ in range(60):
                try:self.m=mavutil.mavlink_connection(f'tcp:127.0.0.1:{port}',source_system=240+self.index);break
                except OSError:time.sleep(.25)
            if not self.m:raise RuntimeError('SITL unavailable')
            self.m.wait_heartbeat(timeout=10);self.m.mav.request_data_stream_send(self.m.target_system,1,0,5,1)
            self.until(lambda:self.data.get('gps_fix',0)>=3 and self.data.get('mode') is not None,25,'GPS readiness');self.pump(12)
            self.upload();self.set_mode('GUIDED');self.command(400,1);self.until(lambda:self.data.get('armed'),15,'Ordinary arming')
            self.phase='takeoff';self.command(22,0,0,0,0,0,0,self.assignment['altitude_m']);self.until(lambda:self.data.get('altitude_m',0)>=self.assignment['altitude_m']*.92,30,'Takeoff')
            self.m.mav.mission_set_current_send(self.m.target_system,1,1);self.set_mode('AUTO');self.phase='initial-search';self.pump(1)
            self.acks.clear();self.command(193,0);self.until(lambda:(193,0) in self.acks,8,'Pause acknowledgement')
            if self.index==0:
                self.phase='retiring';self.set_mode('RTL');self.until(lambda:not self.data.get('armed'),50,'Retired aircraft landed')
                self.coordinator.retired.set();result.update(passed=True,outcome='retired-and-landed')
            else:
                self.phase='hold-for-clearance';self.until(lambda:self.coordinator.retired.is_set(),65,'Retired aircraft clearance')
                # Keep servicing telemetry/heartbeats while the other survivor reaches the barrier.
                future=concurrent.futures.ThreadPoolExecutor(max_workers=1)
                try:
                    task=future.submit(self.coordinator.barrier.wait)
                    self.until(lambda:task.done(),45,'Recovery planning barrier');task.result()
                finally:future.shutdown(wait=False)
                self.set_mode('GUIDED');count=self.upload();self.m.mav.mission_set_current_send(self.m.target_system,1,1)
                self.set_mode('AUTO');self.acks.clear();self.command(193,1);self.until(lambda:(193,0) in self.acks,8,'Recovery resume acknowledgement');self.phase='recovery-search'
                self.until(lambda:any(t.startswith('Mission:') and t.endswith(' RTL') for t in self.messages),100,'Recovery route completion and RTL')
                self.phase='recovery-rtl';self.until(lambda:not self.data.get('armed'),50,'Survivor landing')
                error=distance(self.home,(self.data['lat'],self.data['lon']));assert error<5
                result.update(passed=True,outcome='recovery-completed-and-landed',recovery_mission_items=count,landing_error_m=round(error,2))
        except Exception as e:
            result['error']=str(e);self.coordinator.retired.set();self.coordinator.barrier.abort()
        finally:
            if self.m:self.m.close()
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            log.close();(QA/f'recovery/sitl-track-{self.index+1}.json').write_text(json.dumps(self.rows,indent=2));(QA/f'recovery/sitl-reached-{self.index+1}.json').write_text(json.dumps(self.reached,indent=2))
        print(json.dumps(result),flush=True);return result

def main():
    (QA/'recovery').mkdir(exist_ok=True);download(BIN_URL,WORK/'arducopter');download(PARAM_URL,WORK/'copter.parm')
    assert hashlib.sha256((WORK/'arducopter').read_bytes()).hexdigest()==EXPECTED_SHA256
    token=secrets.token_urlsafe(24);os.environ['APEX_INGEST_TOKEN']=token
    app,_,_=create_app(':memory:',mode='sitl');server=make_server('127.0.0.1',5051,app,threaded=True);threading.Thread(target=server.serve_forever,daemon=True).start()
    plan=plan_mission({'boundary':[[80.6470,16.5061],[80.6480,16.5061],[80.6480,16.5070],[80.6470,16.5070]],'spacing_m':30,'altitude_m':20,'speed_mps':5,'drone_ids':['sitl-1','sitl-2','sitl-3']},['sitl-1','sitl-2','sitl-3'])
    coordinator=Coordinator(plan);coordinator.vehicles=[RecoveryVehicle(i,a,token,coordinator) for i,a in enumerate(plan['assignments'])]
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(lambda v:v.run(),coordinator.vehicles))
        verified={r['cell_id'] for v in coordinator.vehicles for r in v.reached if r['cell_id']}
        visited=[cell['id'] for cell in plan['cells'] if any(distance((r['lat'],r['lon']),(cell['center'][1],cell['center'][0]))<3 for v in coordinator.vehicles for r in v.rows if r.get('gps_fix',0)>=3)]
        report={'passed':all(r['passed'] for r in results) and len(verified)==len(plan['cells']),'simulator':'Official ArduCopter 4.7.2, generic independent quads, 4×','scenario':'One aircraft voluntarily retires via RTL and lands; two survivors upload and fly dynamically redistributed pending-cell routes. This models confirmed withdrawal, not an airborne crash.','vehicles':results,'transferred_cells':len(coordinator.transfers),'transfers':coordinator.transfers,'autopilot_verified_cells':len(verified),'planned_centres_visited':len(visited),'total_cells':len(plan['cells']),'position_tolerance_m':3,'limits':'No shared collision physics, custom-frame dynamics, physical crash, RF propagation, thermal accuracy or actual sensor-footprint coverage validation.'}
        (QA/'recovery/sitl-results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2),flush=True)
        return 0 if report['passed'] else 1
    finally:server.shutdown()
if __name__=='__main__':raise SystemExit(main())
