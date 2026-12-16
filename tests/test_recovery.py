import copy
import sys
from pathlib import Path
import pytest
from shapely.geometry import shape, LineString
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from server import create_app
from storage import Store
from mission_control import MissionControl

@pytest.fixture
def control(tmp_path):
    c=MissionControl(Store(str(tmp_path/'recovery.db')));clock=[10000.];c.clock=lambda:clock[0]
    for d in c.drones.values():
        d['last_capture']=clock[0]
        for link in d['links'].values():link['last_received']=clock[0]
    def tick(n=1):
        for _ in range(n):clock[0]+=1;c.tick()
    tick(12)
    return c,tick

def test_loss_transfers_only_pending_and_finishes(control):
    c,tick=control;m=c.missions[c.active_id];done={x['id']:copy.deepcopy(x) for x in m['cells'] if x['status']=='searched'}
    pending={x['id'] for x in m['cells'] if x['status']!='searched' and x['drone_id']=='apex-01'}
    c.aircraft_event('apex-01','unavailable','Training: aircraft removed and region clear',True)
    receipt=m['recovery']['receipts'][-1]
    assert {x['cell_id'] for x in receipt['transfers']}==pending
    assert all(x['to'] in ['apex-02','apex-03'] for x in receipt['transfers'])
    assert all(next(x for x in m['cells'] if x['id']==key)==old for key,old in done.items())
    assert len({x['id'] for x in m['cells']})==len(m['cells'])
    for a in m['assignments']:
        assert a['altitude_m'] in [45,50,55]
        if a['drone_id']=='apex-01':assert not a['route'];continue
        poly=shape(m['boundary'])
        assert all(poly.buffer(1e-8).covers(LineString([x['coordinate'],y['coordinate']])) for x,y in zip(a['route'],a['route'][1:]))
    tick(1800)
    assert m['coverage_pct']==100 and m['status']=='completed'
    for key in ['apex-02','apex-03']:
        d=c.drones[key];assert [d['telemetry']['lon'],d['telemetry']['lat']]==d['home_coordinate']
    assert c.drones['apex-01']['mission_state']=='unavailable'

def test_both_links_hold_and_require_clearance(control):
    c,tick=control;m=c.missions[c.active_id];owners=[x['drone_id'] for x in m['cells']]
    c.set_fault('apex-01','mqtt',True);c.set_fault('apex-01','radio',True);tick(6)
    assert m['status']=='paused' and m['recovery']['awaiting_confirmation']==['apex-01']
    assert [x['drone_id'] for x in m['cells']]==owners
    with pytest.raises(ValueError):c.action('resume')
    with pytest.raises(ValueError):c.aircraft_event('apex-01','unavailable','',True)
    with pytest.raises(ValueError):c.aircraft_event('apex-01','unavailable','note',False)
    c.aircraft_event('apex-01','unavailable','Region clear; simulated aircraft removed',True)
    assert m['status']=='active' and not m['recovery']['awaiting_confirmation']

def test_link_restoration_does_not_auto_resume(control):
    c,tick=control;m=c.missions[c.active_id]
    c.set_fault('apex-01','mqtt',True);c.set_fault('apex-01','radio',True);tick(6)
    c.set_fault('apex-01','radio',False);tick()
    assert m['status']=='paused' and not m['recovery']['awaiting_confirmation']
    c.action('resume');assert m['status']=='active'

def test_battery_return_then_handover(control):
    c,tick=control;m=c.missions[c.active_id]
    before={x['id'] for x in m['cells'] if x['drone_id']=='apex-01' and x['status']!='searched'}
    c.aircraft_event('apex-01','low-battery')
    assert c.drones['apex-01']['mission_state']=='returning'
    assert all(x['drone_id']=='apex-01' for x in m['cells'] if x['id'] in before)
    for _ in range(250):
        tick()
        if c.drones['apex-01']['mission_state']=='retired':break
    assert c.drones['apex-01']['mission_state']=='retired'
    assert not c.drones['apex-01']['telemetry']['armed']
    assert all(x['drone_id'] in ['apex-02','apex-03'] for x in m['cells'] if x['id'] in before)
    tick(1800);assert m['status']=='completed' and m['coverage_pct']==100

def test_no_recipient_never_claims_complete(control):
    c,tick=control;m=c.missions[c.active_id]
    for key in ['apex-01','apex-02','apex-03']:c.aircraft_event(key,'unavailable','Simulation region clear',True)
    assert m['status']=='paused' and m['recovery']['blocked_reason']
    assert any(x['drone_id'] is None for x in m['cells'] if x['status']!='searched')
    tick(200);assert m['status']=='paused' and m['coverage_pct']<100
    with pytest.raises(ValueError):c.action('resume')

def test_manual_pause_is_preserved(control):
    c,tick=control;c.action('pause');m=c.missions[c.active_id]
    c.aircraft_event('apex-01','unavailable','Region clear',True)
    assert m['status']=='paused';c.action('resume');assert m['status']=='active'

def test_repeated_loss_rejected_and_restart_persists(control):
    c,tick=control;m=c.missions[c.active_id]
    c.aircraft_event('apex-01','unavailable','Region clear',True)
    with pytest.raises(ValueError):c.aircraft_event('apex-01','unavailable','Again',True)
    again=MissionControl(c.store)
    assert again.snapshot()['mission']['recovery']['receipts'] and again.drones['apex-01']['mission_state']=='unavailable'

def test_faults_cannot_actuate_monitor(tmp_path):
    app,_,_=create_app(str(tmp_path/'monitor.db'),mode='monitor')
    r=app.test_client().post('/api/simulation/aircraft-event',json={'drone_id':'d','event':'unavailable','note':'x','region_clear':True})
    assert r.status_code==400

def test_manual_flightdeck_guards_and_previews(control):
    c,tick=control
    with pytest.raises(ValueError,match='ground'):c.simulation_command({'target':'ALL','command':'disarm'})
    with pytest.raises(ValueError,match='landing area'):c.simulation_command({'target':'apex-01','command':'land'})
    with pytest.raises(ValueError):c.simulation_command({'target':'apex-01','command':'set-mode','mode':'STABILIZE'})
    r=c.simulation_command({'target':'apex-01','command':'rc-preview','channels':[1500,1500,1000,1500]})
    assert r['simulation_only'] and c.drones['apex-01']['rc_preview'][2]==1000
    c.simulation_command({'target':'apex-01','command':'rc-release'});assert c.drones['apex-01']['rc_preview'] is None
    c.simulation_command({'target':'apex-01','command':'servo-open'});assert c.drones['apex-01']['payload_preview']=='open'
    with pytest.raises(ValueError):c.simulation_command({'target':'apex-01','command':'rc-preview','channels':[500,1500,1000,1500]})

def test_operator_land_releases_cells_only_when_grounded(control):
    c,tick=control;m=c.missions[c.active_id]
    pending={x['id'] for x in m['cells'] if x['drone_id']=='apex-01' and x['status']!='searched'}
    c.simulation_command({'target':'apex-01','command':'land','landing_area_clear':True})
    assert all(x['drone_id']=='apex-01' for x in m['cells'] if x['id'] in pending)
    tick(20)
    assert c.drones['apex-01']['mission_state']=='retired'
    assert all(x['drone_id'] in ['apex-02','apex-03'] for x in m['cells'] if x['id'] in pending)

def test_grounded_arm_takeoff_and_land_without_search(tmp_path):
    c=MissionControl(Store(str(tmp_path/'deck.db')));c.active_id=None
    d=c.drones['apex-01'];d['telemetry'].update(altitude_m=0,armed=False)
    c.simulation_command({'target':'apex-01','command':'takeoff','altitude_m':20})
    assert d['telemetry']['armed'] and d['telemetry']['mode']=='GUIDED'
    for _ in range(6):c.tick()
    assert d['telemetry']['altitude_m']==20
    c.simulation_command({'target':'apex-01','command':'land','landing_area_clear':True})
    for _ in range(6):c.tick()
    assert d['telemetry']['altitude_m']==0 and not d['telemetry']['armed']

def test_single_aircraft_hold_and_resume_preserves_scope(control):
    c,tick=control
    c.simulation_command({'target':'apex-01','command':'set-mode','mode':'LOITER'});position=c.drones['apex-01']['telemetry']['lat']
    tick(5);assert c.drones['apex-01']['telemetry']['lat']==position
    c.simulation_command({'target':'apex-01','command':'set-mode','mode':'AUTO'});tick(5)
    assert not c.drones['apex-01']['manual_hold']

def test_custom_separation_stagger_and_end_action(control):
    c,tick=control
    p=c.create_plan({'boundary':list(c.snapshot()['mission']['boundary']['coordinates'][0]),'drone_ids':list(c.drones),'altitude_m':40,'altitude_step_m':10,'stagger_s':7})
    assert [a['altitude_m'] for a in p['assignments']]==[40,50,60]
    assert [a['launch_delay_s'] for a in p['assignments']]==[0,7,14]
    with pytest.raises(ValueError):c.create_plan({'boundary':list(p['boundary']['coordinates'][0]),'drone_ids':['apex-01'],'end_action':'LAND_AT_END'})

def test_monitor_rejects_flightdeck(tmp_path):
    app,_,_=create_app(str(tmp_path/'monitor-commands.db'),mode='monitor')
    assert app.test_client().post('/api/simulation/command',json={'command':'arm','target':'ALL'}).status_code==400

def test_held_aircraft_are_not_given_extra_cells_and_can_retry(control):
    c,tick=control;m=c.missions[c.active_id]
    c.simulation_command({'target':'ALL','command':'set-mode','mode':'LOITER'})
    c.aircraft_event('apex-01','unavailable','Aircraft removed, region clear',True)
    assert m['status']=='paused' and m['recovery']['blocked_reason']
    assert not m['recovery']['receipts'][-1]['transfers']
    c.simulation_command({'target':'ALL','command':'set-mode','mode':'AUTO'})
    c.retry_recovery();assert not m['recovery']['blocked_reason']
    assert not any(cell['drone_id'] is None for cell in m['cells'] if cell['status']!='searched')
    c.action('resume');tick(1800);assert m['status']=='completed'

def test_contact_loss_and_faults_survive_restart(control):
    c,tick=control
    c.set_fault('apex-01','mqtt',True);c.set_fault('apex-01','radio',True);tick(6)
    again=MissionControl(c.store,clock=c.clock);again.tick()
    assert again.faults['apex-01']=={'mqtt':True,'radio':True}
    assert again.drones['apex-01']['mission_state']=='contact-lost'
    assert again.snapshot()['mission']['recovery']['awaiting_confirmation']==['apex-01']

def test_recovery_concave_route_connectors():
    from planner import plan_mission
    from recovery import redistribute
    ring=[[80,16],[80.004,16],[80.004,16.001],[80.001,16.001],[80.001,16.003],[80.004,16.003],[80.004,16.004],[80,16.004]]
    ids=['d1','d2','d3'];m=plan_mission({'boundary':ring,'spacing_m':50,'drone_ids':ids},ids)
    drones={a['drone_id']:{'online':True,'mission_state':'searching','telemetry':{'lon':a['route'][0]['coordinate'][0],'lat':a['route'][0]['coordinate'][1],'armed':True,'battery_pct':80,'gps_fix':3}} for a in m['assignments']}
    drones['d1']['mission_state']='unavailable';r,transfers,_=redistribute(m,drones,{'d1'});poly=shape(r['boundary'])
    assert transfers
    for a in r['assignments']:
        assert all(poly.buffer(1e-8).covers(LineString([x['coordinate'],y['coordinate']])) for x,y in zip(a['route'],a['route'][1:]))

def test_land_at_end_requires_clearance_and_finishes_in_place(control):
    c,tick=control;m=c.missions[c.active_id];m['end_action']='LAND_AT_END';m['landing_sites_clear']=True
    for cell in m['cells']:cell['status']='searched'
    for a in m['assignments']:c.drones[a['drone_id']]['progress']['index']=len(a['route'])
    positions={key:[d['telemetry']['lon'],d['telemetry']['lat']] for key,d in c.drones.items()}
    tick(30);assert m['status']=='completed'
    assert all([d['telemetry']['lon'],d['telemetry']['lat']]==positions[key] for key,d in c.drones.items())

def test_loss_during_return_can_be_resolved_without_false_completion(control):
    c,tick=control;m=c.missions[c.active_id];c.action('return')
    c.set_fault('apex-01','mqtt',True);c.set_fault('apex-01','radio',True);tick(6)
    assert m['recovery']['awaiting_confirmation']==['apex-01']
    c.aircraft_event('apex-01','unavailable','Confirmed unavailable during withdrawal; region clear',True)
    tick(250);assert m['status']=='aborted' and m['coverage_pct']<100
