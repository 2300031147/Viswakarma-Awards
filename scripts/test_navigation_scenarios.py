#!/usr/bin/env python3
"""Repeatable kinematic fault matrix. Truth is used for scoring only."""
import json
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from mission_control import MissionControl
from storage import Store
from navigation import EARTH_M_PER_DEG,replay_history


def run(name,profile,duration,link=None):
    clock=[10000.];c=MissionControl(Store(':memory:'),clock=lambda:clock[0]);mission=c.missions[c.active_id]
    def step():clock[0]+=.25;c.tick(.25)
    for _ in range(5):step()
    d=c.drones['apex-01'];c.navigation_fault(d['id'],True,profile)
    if link:
        c.set_fault(d['id'],'mqtt',True)
        if link=='both':c.set_fault(d['id'],'radio',True)
    samples=[]
    for _ in range(duration):
        step();nav=d['navigation'];t=d['telemetry'];truth=d['_navigation_truth']
        error=math.hypot((t['lat']-truth['lat'])*EARTH_M_PER_DEG,(t['lon']-truth['lon'])*EARTH_M_PER_DEG*math.cos(math.radians(t['lat'])))
        samples.append({'outage_s':nav['outage_s'],'error_m':round(error,4),'bound_m':nav['error_bound_m'],'usable':nav['usable'],'status':mission['status']})
        if mission['status']=='paused':break
    assert all(r['error_m']<=r['bound_m'] for r in samples if r['usable'])
    if duration<=4:assert mission['status']=='active'
    if duration>=30:assert mission['status']=='paused'
    c.navigation_fault(d['id'],False)
    assert d['telemetry']['gps_fix']>=3
    return {'case':name,'passed':True,'status_before_restore':samples[-1]['status'],'maximum_error_while_usable_m':max((r['error_m'] for r in samples if r['usable']),default=0),'samples':samples}


def main():
    configurations=[('brief-straight',{},3,None),('crosswind-east',{'wind_e_mps':1.5},4,None),('crosswind-north',{'wind_n_mps':-1.5},4,None),('larger-imu-bias',{'imu_bias_mps2':.12},4,None),('bias-budget-exhaustion',{'imu_bias_mps2':.3},30,None),('long-outage',{},30,None),('gps-and-primary-link-loss',{},4,'primary'),('gps-and-both-link-loss',{},30,'both')]
    cases=[run(*args) for args in configurations]
    replays=[]
    for n in range(1,4):
        rows=json.loads((ROOT/f'qa/sitl-track-{n}.json').read_text())
        for start in [20,40,60]:
            try:r=replay_history(rows,start,10)
            except ValueError:continue
            replays.append({'aircraft':n,'cut_s':start,'max_error_m':r['max_error_m'],'final_error_m':r['final_error_m'],'method':r['method'],'motion_available':r['motion_available']})
    report={'passed':all(c['passed'] for c in cases),'scope':'Kinematic scenario fault matrix, not custom-airframe physics. Truth is hidden from guidance and used here for scoring. Old-log replays are explicitly history-only baselines; they contain no IMU.','cases':cases,'old_log_replays':replays}
    output=ROOT/'qa/navigation/scenario-results.json';output.write_text(json.dumps(report,indent=2));print(json.dumps({'passed':report['passed'],'cases':len(cases),'previous_log_replays':len(replays)}))
if __name__=='__main__':main()
