#!/usr/bin/env python3
"""Actual signed fleet path against TWO child-owned ArduPilot SITLs only.
No aircraft endpoint argument, no force-arm or disabled arming checks.
"""
import asyncio
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'backend'),str(ROOT/'edge')]
from amqtt.broker import Broker
from server import create_app
from transports import MQTTBridge
from edge.flight_agent import FlightAgent
from backend.hardware_flight import CHECKS
from planner import plan_mission
CLASSIC=False
LOW=os.getenv("APEX_QA_FIVE_FOOT")=="1"
CENTRED=os.getenv('APEX_QA_CENTRED_RC')=='1'
SCOPED=os.getenv('APEX_QA_SCOPED_BENCH')=='1'
COMPASS_BENCH=os.getenv('APEX_QA_COMPASS_BENCH')=='1'
TEST_BASE=5*.3048 if LOW else 10
TEST_LAYER=5*.3048 if LOW else 10

def run():
    binary=ROOT/'.runtime/sitl/arducopter'
    if hashlib.sha256(binary.read_bytes()).hexdigest()!='caed35e4cb796ec06cac40b09566a18251771486b1cbac5e2bf16b7a5ed5045d':raise ValueError('Unexpected SITL firmware')
    work=Path(tempfile.mkdtemp(prefix='dispatch-',dir=ROOT/'.runtime'))
    keys={f'sitl-flight-{i}':secrets.token_urlsafe(32) for i in range(2)}
    key_file=work/'keys.json';key_file.write_text(json.dumps(keys));key_file.chmod(0o600)
    os.environ.update(APEX_FLIGHT_CONTROL='1',APEX_FLIGHT_KEYS=str(key_file),MQTT_BROKER='127.0.0.1',MQTT_PORT='18888')
    if CLASSIC:os.environ.update(APEX_SERVO_CHANNEL='9',APEX_SERVO_OPEN_PWM='1900',APEX_SERVO_CLOSE_PWM='1100')
    app,_,control=create_app(str(work/'monitor.db'),mode='monitor');web=app.test_client();hw=app.extensions['hardware_flight'];hw.start();bridge=MQTTBridge(control,app.extensions['ingest']);bridge.start()
    processes=[];agents=[];report={'passed':False,'environment':'Two child-owned ArduCopter 4.7.2 SITLs; no physical endpoints','events':[],'base_height_ft':TEST_BASE/.3048,'layer_gap_ft':TEST_LAYER/.3048}
    def wait(test,timeout,label):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            hw.reconcile()
            if test():return
            time.sleep(.2)
        raise TimeoutError(label+' '+json.dumps(hw.snapshot()))
    try:
        for i,(drone_id,key) in enumerate(keys.items()):
            folder=work/drone_id;folder.mkdir();params=folder/'defaults.parm'
            transmitter_fixture=('PILOT_THR_BHV 1\n' if CENTRED else '')+('GPS1_TYPE 0\nGPS2_TYPE 0\nSIM_RC_FAIL 1\nDISARM_DELAY 0\n' if SCOPED else '')
            params.write_text(transmitter_fixture+(ROOT/'.runtime/sitl/copter.parm').read_text()+f'\nSYSID_THISMAV {101+i}\nARMING_CHECK 1\nSYSID_MYGCS 255\nMAV_GCS_SYSID 255\nFS_GCS_ENABLE 1\nFS_GCS_TIMEOUT 10\nRTL_ALT_M {TEST_BASE+i*TEST_LAYER}\n')
            port=5870+i*10
            log=(folder/'sitl.log').open('w')
            proc=subprocess.Popen([str(binary),'--model','quad','--speedup','2','--instance',str(11+i),'--home',f'{16.5064+i*(.0009 if LOW else .0003)},80.6473,30,0','--defaults',str(params),'--serial0',f'tcp:{port}','--wipe'],cwd=folder,stdout=log,stderr=subprocess.STDOUT)
            processes.append(proc)
            agent=None
            for attempt in range(60):
                try:agent=FlightAgent(f'tcp:127.0.0.1:{port}',drone_id,key,'127.0.0.1',18888,state_dir=str(folder));break
                except (OSError,ConnectionError):time.sleep(.25)
            if agent is None:raise RuntimeError('SITL failed to start')
            agents.append(agent);threading.Thread(target=agent.run,daemon=True).start()
        wait(lambda:len(hw.states)==2,20,'Signed status registration')
        if SCOPED:
            # Unique identities are synthetic only for these child-owned SITLs.
            for agent in agents:agent.fc_identity=lambda a=agent:'child-sitl-'+a.id
            wait(lambda:all(a.fresh('EXTENDED_SYS_STATE',5) and a.instrument_status()['voltage_v'] for a in agents),35,'Bench ground/battery status')
            wait(lambda:all(all(k in a.params for k in ['ARMING_SKIPCHK','FS_THR_ENABLE','PILOT_THR_BHV']) for a in agents),35,'Bench parameter snapshots')
            names=['ARMING_SKIPCHK','FS_THR_ENABLE','PILOT_THR_BHV']
            original={a.id:{k:a.params[k] for k in names} for a in agents}
            def scoped_action(action,profile=None):
                response=web.post('/api/hardware/action',json={'action':action,'target':'ALL','props_removed':True,**({'bench_rc_profile':profile,'compass_override':COMPASS_BENCH} if profile else {})})
                assert response.status_code==202,response.json
                rid=response.json['request_id']
                wait(lambda:hw.last_action and hw.last_action['request_id']==rid and hw.last_action['status']=='finished',70,action)
                assert all('error' not in r for r in hw.last_action['results'].values()),hw.last_action
            # Let the native IMU/altitude estimator settle; never skip INS checks.
            warmup=time.monotonic()+20
            while time.monotonic()<warmup:hw.reconcile();time.sleep(.2)
            scoped_action('indoor-mode','gps-rc-bench')
            wait(lambda:all(not s['bench_blockers'] for s in hw.snapshot()['agents'].values()),15,'Scoped bench readiness without GPS/RC')
            assert all(not a.navigation_status()['valid'] for a in agents)
            if COMPASS_BENCH:
                assert all(a.params['ARMING_SKIPCHK']==4172 and a.bench_compass_override for a in agents)
                assert all(not int(a.params['ARMING_SKIPCHK'])&((1<<7)|(1<<8)|(1<<11)|(1<<4)) for a in agents)
                report['events'].append('Optional compass bypass acknowledged with only GPS/RC/compass bits skipped; battery, voltage, IMU and safety switch retained')
            scoped_action('bench-arm')
            until=time.monotonic()+12
            while time.monotonic()<until:
                assert all(a.armed() for a in agents),'Unexpected app timed disarm'
                hw.reconcile();time.sleep(.2)
            report['events'].append('Both no-GPS/no-RC SITLs remained natively armed beyond 10 seconds; no app timer; native fixture DISARM_DELAY unchanged')
            scoped_action('disarm');assert all(not a.armed() for a in agents)
            scoped_action('outdoor-mode')
            assert all({k:a.params[k] for k in names}==original[a.id] for a in agents)
            assert all(not a.bench_profile.pending() for a in agents)
            report['events'].append('Normal DISARM acknowledged and exact original GPS/RC parameters restored on Indoor OFF; battery/safety-switch checks retained')
            report['passed']=True
            return
        print('Waiting for normal FC/GPS/arming readiness...',flush=True)
        wait(lambda:all(s['ready'] for s in hw.snapshot()['agents'].values()),70,'Readiness')
        if CLASSIC:
            first=next(iter(keys))
            def action(name,extra=None,expect_error=False):
                response=web.post('/api/hardware/action',json={'action':name,'target':first,**(extra or {})})
                assert response.status_code==202,response.json
                wait(lambda:hw.last_action and hw.last_action['action']==name and hw.last_action['status']=='finished',110,'Classic control '+name)
                result=hw.last_action['results'][first]
                assert ('error' in result)==expect_error,result
                return result
            action('set-mode',{'mode':'STABILIZE'})
            action('rc-test',{'channels':[1400,1600,1000,1500]});action('rc-release')
            action('servo-open');action('servo-close')
            action('arm');action('takeoff',{'altitude_m':10});action('land',{'landing_area_clear':True})
            wait(lambda:not agents[0].armed(),70,'Manual GO/LAND cycle')
            action('set-mode',{'mode':'STABILIZE'});action('arm');action('disarm');action('clear-mission')
            wait(lambda:all(s['ready'] and not s['armed'] for s in hw.snapshot()['agents'].values()),10,'Ground readiness after manual controls')
            report['events'].append('Classic SET, RC TEST/RELEASE, mapped servo OPEN/CLOSE, ARM/DISA, GO/LAND, and FC mission CLEAR verified through API/MQTT/MAVLink')
        if LOW or CENTRED:
            wait(lambda:all(all(n in a.params for n in ['PILOT_THR_BHV','THR_DZ','RC3_MIN','RC3_MAX','RC3_DZ','RC3_REVERSED']) for a in agents),35,'Read-only throttle calibration')
            before={a.id:dict(a.params) for a in agents}
            def bench_action(action,props=False,profile='low-throttle'):
                response=web.post('/api/hardware/action',json={'action':action,'target':'ALL','props_removed':props,'bench_rc_profile':profile})
                assert response.status_code==202,response.json
                wait(lambda:hw.last_action and hw.last_action['action']==action and hw.last_action['status']=='finished',60,action)
                assert all('error' not in r for r in hw.last_action['results'].values()),hw.last_action
            bench_action('indoor-mode',True)
            assert all(a.indoor_bench for a in agents)
            bench_action('bench-arm-test',True)
            assert all(not a.armed() for a in agents)
            bench_action('outdoor-mode')
            wait(lambda:all(s['ready'] for s in hw.snapshot()['agents'].values()),10,'Readiness after bench profile')
            assert all(a.params==before[a.id] for a in agents),'Bench profile changed parameters'
            report['events'].append('Indoor bench entry, native ARM test, confirmed DISARM and exit passed for both SITLs with unchanged FC parameters')
            if CENTRED:
                # RC fixture for our two child-owned simulator processes only.
                # Never exposed as an application control or a physical endpoint.
                stop_rc=threading.Event()
                def simulated_centred_transmitter():
                    while not stop_rc.is_set():
                        for a in agents:a.m.mav.rc_channels_override_send(a.m.target_system,1,1500,1500,1501,1500,65535,65535,65535,65535)
                        stop_rc.wait(.1)
                rc_thread=threading.Thread(target=simulated_centred_transmitter,daemon=True);rc_thread.start()
                try:
                    wait(lambda:all(a.rc_status()['channels_pwm'][2]==1501 for a in agents),5,'Simulated spring-centred RC input')
                    bench_action('indoor-mode',True,'spring-centred')
                    wait(lambda:all(s.get('bench_rc_profile')=='spring-centred' and not s['bench_blockers'] for s in hw.snapshot()['agents'].values()),8,'Neutral ALT_HOLD bench readiness')
                    bench_action('bench-arm-test',True)
                    assert all(not a.armed() and a.mode()=='ALT_HOLD' for a in agents)
                    assert all(a.params==before[a.id] for a in agents),'Centred profile changed FC parameters'
                    report['events'].append('1501 PWM spring-centred RC: both native ALT_HOLD ARM tests and timed DISARM confirmed; FC parameters unchanged')
                    bench_action('outdoor-mode')
                finally:
                    stop_rc.set();rc_thread.join(timeout=2)
                    for a in agents:a.m.mav.rc_channels_override_send(a.m.target_system,1,0,0,0,0,0,0,0,0)
                wait(lambda:all(a.rc_status()['channels_pwm'][2]<=1100 for a in agents),8,'Simulator RC input released')
                wait(lambda:all(s['ready'] and not s.get('indoor_bench') for s in hw.snapshot()['agents'].values()),10,'Signed outdoor readiness after centred bench exit')
        print('Both FCs ready; generating and uploading physical-path plan.',flush=True)
        wait(lambda:len(control.drones)==2,10,'Live telemetry registration')
        plan=control.create_plan({'name':'Signed two-aircraft dispatch test','boundary':([[80.6470,16.5061],[80.6476,16.5061],[80.6476,16.5076],[80.6470,16.5076]] if LOW else [[80.64715,16.5063],[80.6475,16.5063],[80.6475,16.50675],[80.64715,16.50675]]),'drone_ids':list(keys),'spacing_m':20,'altitude_m':TEST_BASE,'altitude_step_m':TEST_LAYER,'speed_mps':3,'stagger_s':2,'end_action':'RTL'})
        response=web.post('/api/hardware/prepare',json={'mission_id':plan['id'],'checks':CHECKS})
        assert response.status_code==202,response.json
        wait(lambda:hw.phase in ['prepared','attention-required'],150,'Upload/readback')
        assert hw.phase=='prepared',hw.error
        report['events'].append('Both missions uploaded, ACKed and read back while disarmed')
        assert all(not a.armed() for a in agents)
        response=web.post('/api/hardware/launch',json={'mission_id':plan['id'],'confirmation':'LAUNCH '+plan['id']})
        assert response.status_code==202,response.json
        wait(lambda:hw.phase in ['searching','attention-required'],150,'Fleet launch')
        assert hw.phase=='searching',hw.error
        if CLASSIC:
            action('hold');action('disarm',expect_error=True)
            assert agents[0].armed(),'Airborne disarm guard failed'
            action('resume')
            report['events'].append('Airborne HOLD and Resume AUTO verified; airborne DISA was refused')
        report['events'].append('ARM → GUIDED → TAKEOFF → AUTO acknowledged for both; launches sequenced')
        print('Both missions searching; awaiting automatic RTL and landing.',flush=True)
        wait(lambda:hw.phase=='completed',180,'AUTO/RTL/landing completion')
        report['events'].append('Both FCs completed AUTO, returned to launch and landed/disarmed')
        report['vehicles']={k:{x:s.get(x) for x in ['phase','mode','armed','home_distance_m','reached_items']} for k,s in hw.states.items()}
        assert all(s['phase']=='completed' and not s['armed'] and s['home_distance_m']<=10 for s in hw.states.values())
        report['passed']=True
    except Exception as error:
        report['error']=str(error);report['separation_alerts']=hw.separation_alerts;report['audit']=control.audit[-15:];report['agent_states']={k:{p:s.get(p) for p in ['phase','mode','armed','navigation','blockers']} for k,s in hw.states.items()};raise
    finally:
        report['work_directory']=str(work);out=ROOT/'qa'/('classic-controls' if CLASSIC else 'flight-dispatch');out.mkdir(exist_ok=True);(out/'sitl-results.json').write_text(json.dumps(report,indent=2))
        for agent in agents:agent.client.disconnect();agent.client.loop_stop()
        for proc in processes:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        bridge.client.disconnect();bridge.client.loop_stop();hw.client.disconnect();hw.client.loop_stop()
    print(json.dumps(report,indent=2),flush=True)

async def main():
    broker=Broker({'listeners':{'default':{'type':'tcp','bind':'127.0.0.1:18888'}},'plugins':{'amqtt.plugins.authentication.AnonymousAuthPlugin':{'allow_anonymous':True}}})
    await broker.start()
    try:await asyncio.to_thread(run)
    finally:await broker.shutdown()
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--classic-controls',action='store_true');args=parser.parse_args();CLASSIC=args.classic_controls
    asyncio.run(main())
