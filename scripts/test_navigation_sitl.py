#!/usr/bin/env python3
"""GPS outages in harness-owned ArduCopter processes only; no external endpoint.
Record IMU/attitude/throttle, onboard estimate and separate simulator truth.
Onboard failsafes stay enabled. Dashboard estimates are never injected as GPS.
"""
import argparse
import concurrent.futures
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time
from test_sitl import ROOT,WORK,BIN_URL,PARAM_URL,EXPECTED_SHA256,download,distance
sys.path.insert(0,str(ROOT/'backend'))
from navigation import seed,advance,position,GRAVITY
from pymavlink import mavutil
QA=ROOT/'qa/navigation';QA.mkdir(exist_ok=True)

class Flight:
    def __init__(self,index,case):
        self.index=index;self.case=case;self.m=None;self.clock=0.;self.data={};self.att=None;self.truth=None;self.messages=[];self.reached=set();self.reached_truth=[];self.acks=[];self.parameters={};self.rows=[];self.imu=[];self.estimate=None;self.failed_at=None;self.restored_at=None;self.last_row=-1.;self.last_hb=0.;self.last_motion=None
        self.home=(16.5064+index*.0001,80.6473);self.alt=4 if case=='late-finish' else 12
    def pump(self,seconds=.1):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if time.monotonic()-self.last_hb>.4:self.m.mav.heartbeat_send(6,8,0,0,0);self.last_hb=time.monotonic()
            msg=self.m.recv_match(blocking=True,timeout=.02)
            if not msg:continue
            kind=msg.get_type()
            if kind=='ATTITUDE':self.clock=msg.time_boot_ms/1000;self.att=[msg.roll,msg.pitch,msg.yaw];self.att_time=self.clock
            elif kind=='HEARTBEAT':self.data.update(mode=mavutil.mode_string_v10(msg),armed=bool(msg.base_mode&128))
            elif kind=='GLOBAL_POSITION_INT':
                self.clock=max(self.clock,msg.time_boot_ms/1000)
                self.data.update(lat=msg.lat/1e7,lon=msg.lon/1e7,altitude_m=msg.relative_alt/1000,vn_mps=msg.vx/100,ve_mps=msg.vy/100)
            elif kind=='GPS_RAW_INT':self.data.update(gps_fix=msg.fix_type,gps_sats=msg.satellites_visible)
            elif kind=='SIMSTATE':self.truth={'lat':msg.lat/1e7,'lon':msg.lng/1e7}
            elif kind=='VFR_HUD':self.data['throttle_pct']=msg.throttle
            elif kind=='STATUSTEXT':self.messages.append({'time':self.clock,'text':msg.text})
            elif kind=='MISSION_ITEM_REACHED':
                self.reached.add(msg.seq)
                if self.truth:self.reached_truth.append({'seq':msg.seq,'time':self.clock,**self.truth})
            elif kind=='COMMAND_ACK':self.acks.append((msg.command,msg.result))
            elif kind=='PARAM_VALUE':self.parameters[msg.param_id]=msg.param_value
            elif kind=='RAW_IMU' and self.att is not None:
                when=msg.time_usec/1e6;force=[msg.xacc*GRAVITY/1000,msg.yacc*GRAVITY/1000,msg.zacc*GRAVITY/1000]
                if self.estimate and self.failed_at is not None and self.restored_at is None and when>self.estimate['time'] and abs(when-self.att_time)<.15:
                    advance(self.estimate,when,body_force=force,attitude=self.att)
                    self.imu.append({'time':when,'body_specific_force_mps2':force,'attitude_rpy_rad':self.att,'throttle_pct':self.data.get('throttle_pct')})
            if self.truth and 'lat' in self.data and self.clock-self.last_row>=.1:
                row={'time':self.clock,**self.data,'truth_lat':self.truth['lat'],'truth_lon':self.truth['lon']}
                row['autopilot_error_m']=distance((row['lat'],row['lon']),(row['truth_lat'],row['truth_lon']))
                if self.estimate:
                    lon,lat=position(self.estimate);row.update(dr_lat=lat,dr_lon=lon,dr_error_m=distance((lat,lon),(row['truth_lat'],row['truth_lon'])),dr_bound_m=self.estimate['error_bound_m'],dr_usable=self.estimate['usable'] and self.restored_at is None)
                self.rows.append(row);self.last_row=self.clock
    def until(self,test,timeout,label):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            self.pump()
            if test():return
        raise RuntimeError(f'{label} timeout: {self.data}; {self.messages[-6:]}')
    def sim_seconds(self,seconds):
        start=self.clock;self.until(lambda:self.clock-start>=seconds,seconds/2+10,'Simulated interval')
    def param(self,key,value):
        self.parameters.pop(key,None);self.m.mav.param_set_send(self.m.target_system,1,key.encode(),value,9)
        self.until(lambda:key in self.parameters and abs(self.parameters[key]-value)<.01,8,'Parameter '+key)
    def command(self,cmd,*args):
        self.m.mav.command_long_send(self.m.target_system,1,cmd,0,*(list(args)+[0]*7)[:7])
    def mode(self,name):
        self.m.set_mode(name);self.until(lambda:self.data.get('mode')==name,8,'Mode '+name)
    def upload(self):
        lat,lon=self.home;scale=111320*math.cos(math.radians(lat));route=[(lat+30/111320,lon),(lat+30/111320,lon+30/scale),(lat,lon+20/scale),(lat,lon+(18 if self.case=='late-finish' else 10)/scale)]
        self.route=route
        end=(21,route[-1][0],route[-1][1],0) if self.case=='late-finish' else (20,0,0,0)
        items=[(16,lat,lon,self.alt),*[(16,a,b,self.alt) for a,b in route],end]
        self.m.mav.mission_count_send(self.m.target_system,1,len(items));sent=set();deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            msg=self.m.recv_match(type=['MISSION_REQUEST','MISSION_REQUEST_INT','MISSION_ACK'],blocking=True,timeout=1)
            if not msg:continue
            if msg.get_type()=='MISSION_ACK':
                if msg.type!=0 or len(sent)!=len(items):raise RuntimeError('Mission upload incomplete')
                return
            i=msg.seq;cmd,a,b,h=items[i];sent.add(i)
            self.m.mav.mission_item_int_send(self.m.target_system,1,i,3,cmd,0,1,0,1,0,0,int(a*1e7),int(b*1e7),h)
        raise RuntimeError('Mission handshake timeout')
    def disable_gps(self):
        d=self.data;self.estimate=seed(d['lat'],d['lon'],self.clock,d['vn_mps'],d['ve_mps']);self.failed_at=self.clock
        self.param('SIM_GPS1_ENABLE',0)
    def run(self):
        folder=WORK/f'navigation-{self.case}';folder.mkdir(exist_ok=True)
        defaults=folder/'defaults.parm';defaults.write_text((WORK/'copter.parm').read_text()+f'\nSYSID_THISMAV {self.index+11}\nRTL_ALT_M 15\nRTL_LOIT_TIME 1000\nFS_DR_ENABLE 2\nFS_DR_TIMEOUT 12\nEK3_DRAG_BCOEF_X 9.5\nEK3_DRAG_BCOEF_Y 9.5\nEK3_DRAG_MCOEF 0.082\nSIM_WIND_SPD {3 if self.case=="long-wind" else 0}\nSIM_WIND_DIR 0\n')
        port=5840+self.index*10;log=(QA/f'{self.case}.log').open('w');proc=subprocess.Popen([str(WORK/'arducopter'),'--model','quad','--speedup','4','--instance',str(8+self.index),'--home',f'{self.home[0]},{self.home[1]},30,0','--defaults',str(defaults),'--serial0',f'tcp:{port}','--wipe'],cwd=folder,stdout=log,stderr=subprocess.STDOUT)
        result={'case':self.case,'passed':False}
        try:
            for _ in range(60):
                if proc.poll() is not None:raise RuntimeError('SITL exited')
                try:self.m=mavutil.mavlink_connection(f'tcp:127.0.0.1:{port}',source_system=230+self.index);break
                except OSError:time.sleep(.2)
            if not self.m:raise RuntimeError('Owned SITL endpoint unavailable')
            self.m.wait_heartbeat(timeout=10);self.m.mav.request_data_stream_send(self.m.target_system,1,0,10,1)
            for msgid,interval in [(27,20000),(30,20000),(33,100000),(24,100000),(164,100000),(74,100000)]:self.command(511,msgid,interval)
            self.until(lambda:self.data.get('gps_fix',0)>=3 and 'lat' in self.data,25,'GPS initialization');self.sim_seconds(40)
            if self.case=='late-finish':
                self.param('LAND_SPD_MS',1.5);self.param('LAND_SPD_HIGH_MS',1.5)
            self.upload();self.mode('GUIDED');self.command(400,1);self.until(lambda:self.data.get('armed'),15,'Ordinary arming')
            self.command(22,0,0,0,0,0,0,self.alt);self.until(lambda:self.data.get('altitude_m',0)>self.alt*.92,20,'Takeoff')
            if self.case=='long-wind':self.sim_seconds(60)
            self.m.mav.mission_set_current_send(self.m.target_system,1,1);self.mode('AUTO')
            if self.case=='late-finish':self.until(lambda:3 in self.reached,45,'Penultimate search waypoint')
            else:self.until(lambda:distance(self.home,(self.data['lat'],self.data['lon']))>15,20,'Mid-flight progress')
            self.disable_gps()
            if self.case=='short-restore':
                self.sim_seconds(4);self.param('SIM_GPS1_ENABLE',1)
                self.until(lambda:self.data.get('gps_fix',0)>=3,15,'GPS recovery');self.restored_at=self.clock
            self.until(lambda:not self.data.get('armed'),100,'Autonomous landing and disarming')
            outage=[r for r in self.rows if r['time']>=self.failed_at and (self.restored_at is None or r['time']<=self.restored_at)]
            nofix=[r for r in self.rows if r['time']>=self.failed_at and r.get('gps_fix',0)<3]
            assert nofix,'GPS failure was not observed'
            assert self.imu,'No synchronized measured IMU/attitude samples recorded'
            if self.case in ['short-restore','late-finish']:assert all(i in self.reached for i in range(1,5)),'Search route did not finish'
            else:assert any(x['time']>=self.failed_at and 'dead reckoning' in x['text'].lower() for x in self.messages),'No post-outage onboard dead-reckoning failsafe evidence'
            errors=[distance((r['lat'],r['lon']),self.route[r['seq']-1]) for r in self.reached_truth if 1<=r['seq']<=4]
            if self.case in ['short-restore','late-finish']:
                assert errors and max(errors)<5,f'Waypoint truth error exceeds 5 m: {errors}'
                assert max(r['autopilot_error_m'] for r in outage)<15,'Autopilot position estimate exceeded 15 m during outage'
            trusted=[r for r in outage if r.get('dr_usable')]
            diagnostics={'max_dr_error_while_model_usable_m':round(max((r.get('dr_error_m',0) for r in trusted),default=0),3),'dr_bound_violations_while_usable':sum(r.get('dr_error_m',0)>r.get('dr_bound_m',0) for r in trusted)}
            result.update(diagnostics)
            result.update(passed=True,waypoint_truth_max_error_m=round(max(errors,default=0),3),completion_verified_against_simulator_truth=self.case in ['short-restore','late-finish'],landing_policy='4 m test altitude, 2 m final leg, reviewed end-site landing at 1.5 m/s in generic SITL' if self.case=='late-finish' else 'Autopilot return/failsafe',normal_arming=True,landed_disarmed=True,search_waypoints_reached=sorted(self.reached&set(range(1,5))),all_search_waypoints_reached=all(i in self.reached for i in range(1,5)),gps_unavailable_samples=len(nofix),imu_samples=len(self.imu),max_autopilot_error_during_outage_m=round(max(r['autopilot_error_m'] for r in outage),3),max_dashboard_dr_error_m=round(max((r.get('dr_error_m',0) for r in outage),default=0),3),onboard_events=[x for x in self.messages if any(w in x['text'].lower() for w in ['dead reckoning','ekf','failsafe'])],failsafes_enabled=True,failed_at_s=self.failed_at,restored_at_s=self.restored_at)
        except Exception as e:result['error']=str(e)
        finally:
            if self.m:self.m.close()
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            log.close();(QA/f'{self.case}-track.json').write_text(json.dumps(self.rows,indent=2));(QA/f'{self.case}-imu.json').write_text(json.dumps(self.imu,indent=2))
        print(json.dumps(result),flush=True);return result

def main():
    download(BIN_URL,WORK/'arducopter');download(PARAM_URL,WORK/'copter.parm')
    if hashlib.sha256((WORK/'arducopter').read_bytes()).hexdigest()!=EXPECTED_SHA256:raise RuntimeError('Reviewed SITL hash mismatch')
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--case',choices=['short-restore','late-finish','long-wind']);args=parser.parse_args()
    cases=['short-restore','late-finish','long-wind'];flights=[Flight(i,case) for i,case in enumerate(cases) if args.case is None or case==args.case]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(lambda f:f.run(),flights))
    if args.case and (QA/'sitl-results.json').exists():
        previous=json.loads((QA/'sitl-results.json').read_text())
        results=[x for x in previous['cases'] if x['case']!=args.case]+results
    report={'passed':all(x['passed'] for x in results),'simulator':'Official ArduCopter 4.7.2, generic quad, 4×','binary_sha256':EXPECTED_SHA256,'cases':results,'scope':'GPS receiver disabled inside owned SITL after GPS-valid arming/takeoff. Native EKF/DR failsafes remain enabled. IMU/attitude integration evaluated offline against separate simulator truth; no artificial GPS injection. Throttle is a normalized command, not measured thrust. Generic dynamics do not validate the custom frame or real GPS-denied flight.'}
    (QA/'sitl-results.json').write_text(json.dumps(report,indent=2));return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
