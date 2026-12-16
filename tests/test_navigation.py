import copy
import math
import sys
from pathlib import Path
from types import SimpleNamespace
from shapely.geometry import Point,shape
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from navigation import seed,advance,position,body_to_ned,GRAVITY,replay_history
from mission_control import MissionControl,CHECKS
from storage import Store
from server import create_app


def control(tmp_path,count=3):
    clock=[10000.];c=MissionControl(Store(str(tmp_path/'gps.db')),clock=lambda:clock[0],simulation_count=count)
    def tick(n=1):
        for _ in range(n):clock[0]+=1;c.tick(.25)
    tick(5)
    return c,tick


def test_level_hover_removes_gravity_and_rotates_yaw():
    assert body_to_ned([0,0,-GRAVITY],[0,0,0])==pytest.approx([0,0,0])
    assert body_to_ned([1,0,-GRAVITY],[0,0,math.pi/2])==pytest.approx([0,1,0])
    # A tilted stationary IMU: rotation must not turn gravity into horizontal motion.
    angle=.3;force=[GRAVITY*math.sin(angle),0,-GRAVITY*math.cos(angle)]
    assert body_to_ned(force,[0,angle,0])==pytest.approx([0,0,0])


def test_turn_integrates_motion_not_throttle_or_future_gps():
    s=seed(16.5,80.6,10,5,0)
    advance(s,10.5,(0,2));advance(s,11,(0,2))
    assert s['north_m']==pytest.approx(5) and s['east_m']==pytest.approx(1)
    assert s['vn_mps']==5 and s['ve_mps']==2
    assert position(s)[1]>16.5 and position(s)[0]>80.6


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),True])
def test_invalid_motion_does_not_silently_become_a_position(bad):
    with pytest.raises(ValueError):advance(seed(16,80,0),.2,(bad,0))


def test_gap_reordering_and_prolonged_outage_are_not_trusted():
    s=seed(16,80,10,4,0)
    with pytest.raises(ValueError):advance(s,9)
    advance(s,12,(0,0));assert not s['usable'] and s['north_m']==0 and 'gap' in s['reason'].lower()
    s=seed(16,80,0)
    for i in range(1,110):advance(s,i*.2)
    assert not s['usable'] and s['error_bound_m']>15


def test_history_replay_never_uses_later_gps_as_a_measurement():
    rows=[{'time':i,'lat':16+i*4/111320,'lon':80.,'gps_fix':3} for i in range(12)]
    a=replay_history(rows,12,10)
    changed=copy.deepcopy(rows)
    for r in changed:
        if r['time']>3:r['lat']+=.01
    b=replay_history(changed,12,10)
    assert [(r['estimated_lat'],r['estimated_lon']) for r in a['samples']]==[(r['estimated_lat'],r['estimated_lon']) for r in b['samples']]
    assert b['max_error_m']>a['max_error_m']+100
    assert a['motion_available'] is False


def test_no_launch_or_preflight_without_gps(tmp_path):
    c,tick=control(tmp_path);d=c.drones['apex-01'];c.active_id=None
    with pytest.raises(ValueError,match='Start a GPS-valid'):c.navigation_fault('apex-01',True)
    c,tick=control(tmp_path);m=c.missions[c.active_id];m['status']='paused';d=c.drones['apex-01'];d['telemetry']['gps_fix']=0
    with pytest.raises(ValueError,match='trusted GPS'):c.navigation_fault('apex-01',True)
    with pytest.raises(ValueError):c.simulation_command({'target':'apex-01','command':'takeoff'})


def test_brief_inflight_loss_continues_and_restores(tmp_path):
    c,tick=control(tmp_path);d=c.drones['apex-01'];m=c.missions[c.active_id];p=d['progress']['index'];start=[d['telemetry']['lat'],d['telemetry']['lon']]
    c.navigation_fault('apex-01',True);tick(4)
    assert m['status']=='active' and d['navigation']['source']=='DEAD_RECKONING' and d['navigation']['usable']
    assert [d['telemetry']['lat'],d['telemetry']['lon']]!=start and d['telemetry']['gps_fix']==0
    assert d['progress']['index']>=p
    assert '_navigation_truth' not in c.snapshot()['drones'][0]
    c.navigation_fault('apex-01',False);assert d['telemetry']['gps_fix']>=3 and m['status']=='active'


def test_long_outage_holds_and_needs_gps_then_explicit_resume(tmp_path):
    c,tick=control(tmp_path);d=c.drones['apex-01'];m=c.missions[c.active_id]
    c.navigation_fault('apex-01',True);tick(30)
    assert m['status']=='paused' and d['navigation_hold'] and not d['navigation']['usable']
    with pytest.raises(ValueError):c.action('resume')
    with pytest.raises(ValueError,match='Unreliable navigation'):c.action('return')
    before=sum(x['status']=='searched' for x in m['cells']);tick(4);assert sum(x['status']=='searched' for x in m['cells'])==before
    c.navigation_fault('apex-01',False);assert m['status']=='paused'
    c.action('resume');assert m['status']=='active'


def test_gps_lost_aircraft_is_not_recovery_recipient(tmp_path):
    c,tick=control(tmp_path);c.navigation_fault('apex-02',True)
    c.aircraft_event('apex-01','unavailable','Simulation: aircraft removed; region clear',True)
    receipt=c.missions[c.active_id]['recovery']['receipts'][-1]
    assert receipt['transfers'] and all(t['to']=='apex-03' for t in receipt['transfers'])


def test_restart_retains_outage_without_silent_resume(tmp_path):
    c,tick=control(tmp_path);c.navigation_fault('apex-01',True);tick(2)
    restored=MissionControl(Store(str(tmp_path/'gps.db')))
    assert restored.faults['apex-01']['gps'] and restored.snapshot()['mission']['status']=='paused'
    assert restored.drones['apex-01']['navigation']['outage_s']>0


def test_late_loss_can_complete_cleared_short_sortie_with_estimated_visits(tmp_path):
    c,tick=control(tmp_path,count=1);d=c.drones['apex-01'];m=c.missions[c.active_id]
    # Exercise fixture: last nearby cell, reviewed land-at-end and low altitude.
    a=m['assignments'][0];boundary=shape(m['boundary']).boundary;cell=max(m['cells'],key=lambda x:Point(*x['center']).distance(boundary))
    for x in m['cells']:x['status']='searched'
    cell['status']='pending';lon,lat=cell['center'];d['telemetry'].update(lon=lon,lat=lat,altitude_m=10)
    a['route']=[{'coordinate':[lon,lat+2/111320],'cell_id':cell['id']}];d['progress']={'index':0,'delay':0};m.update(end_action='LAND_AT_END',landing_sites_clear=True)
    c.navigation_fault('apex-01',True);tick(15)
    assert m['status']=='completed' and not d['telemetry']['armed']
    assert cell['position_basis']=='DEAD_RECKONING' and m['estimated_visit_count']==1
    # Repairing GPS on the ground remains possible after this sortie ended.
    c.navigation_fault('apex-01',False);assert d['telemetry']['gps_fix']>=3


def test_atomic_tick_batch_and_serialization_rollback(tmp_path):
    c,tick=control(tmp_path,count=12);trace=[];c.store.db.set_trace_callback(trace.append);tick()
    assert sum(s=='COMMIT' for s in trace)==1
    with pytest.raises(ValueError):c.store.put_many([('test','a',{'v':1}),('test','b',{'v':float('nan')})])
    assert c.store.all('test')==[]


def test_adapter_preserves_post_origin_no_gps_telemetry():
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'edge'))
    from telemetry_agent import normalize
    from pymavlink import mavutil
    m={'GLOBAL_POSITION_INT':SimpleNamespace(lat=165000000,lon=806000000,relative_alt=20000,hdg=9000,vx=0,vy=300),'HEARTBEAT':mavutil.mavlink.MAVLink_heartbeat_message(2,3,129,3,4,3),'GPS_RAW_INT':SimpleNamespace(fix_type=0,satellites_visible=0)}
    assert normalize(m,'test') is None
    p=normalize(m,'test',has_trusted_origin=True);assert p['gps_fix']==0 and p['position_source']=='autopilot-estimate' and p['ve_mps']==3
    m['GPS_RAW_INT'].fix_type=3
    p=normalize(m,'test',has_trusted_origin=True,gps_fresh=False);assert p['gps_fix']==0


def test_api_guards_and_previous_log_replay(tmp_path):
    app,_,c=create_app(str(tmp_path/'api.db'));client=app.test_client()
    assert client.post('/api/simulation/navigation',json={'drone_id':'apex-01','enabled':'yes'}).status_code==400
    assert client.post('/api/simulation/navigation',json={'drone_id':'apex-01','enabled':True,'profile':[]}).status_code==400
    assert client.post('/api/navigation/replay',json={'aircraft':1,'start_s':30,'duration_s':10}).status_code==200
    app,_,_=create_app(str(tmp_path/'monitor.db'),mode='monitor')
    assert app.test_client().post('/api/simulation/navigation',json={'drone_id':'apex-01','enabled':True}).status_code==400


def test_error_region_reaching_boundary_stops_coverage_credit(tmp_path):
    c,tick=control(tmp_path);d=c.drones['apex-01'];m=c.missions[c.active_id]
    edge=m['boundary']['coordinates'][0][0]
    d['telemetry'].update(lon=edge[0],lat=edge[1],speed_mps=0)
    c.navigation_fault('apex-01',True);tick()
    assert m['status']=='paused' and d['navigation_hold']
    assert 'boundary' in d['navigation']['reason']


def test_reviewed_local_landing_releases_work_without_relaunching_gps_lost_unit(tmp_path):
    c,tick=control(tmp_path);c.navigation_fault('apex-01',True);tick(30)
    c.simulation_command({'target':'apex-01','command':'land','landing_area_clear':True})
    tick(60);d=c.drones['apex-01'];m=c.missions[c.active_id]
    assert d['mission_state']=='retired' and not d['telemetry']['armed'] and d['telemetry']['gps_fix']==0
    assert all(cell['drone_id']!='apex-01' for cell in m['cells'] if cell['status']!='searched')
    c.action('resume');assert m['status']=='active' and not d['telemetry']['armed']
