"""Fleet size is data; concurrent-flight geometry remains constrained."""
import copy
import sys
from pathlib import Path
import pytest
from shapely.geometry import shape, LineString
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from mission_control import MissionControl, DEMO_BOUNDARY
from storage import Store
from planner import plan_mission
from server import create_app

@pytest.mark.parametrize('count',[1,3,12,50])
def test_configurable_fleet_keeps_safe_active_subset(tmp_path,count):
    path=str(tmp_path/'fleet.db');c=MissionControl(Store(path),simulation_count=count)
    state=c.snapshot();assert len(state['drones'])==count
    assigned={a['drone_id'] for a in state['mission']['assignments']}
    assert len(assigned)==min(count,16)
    assert all(a['cell_count']>0 and a['altitude_m']<=120 for a in state['mission']['assignments'])
    for d in state['drones']:
        if d['id'] not in assigned:
            assert d['mission_state']=='standby' and not d['telemetry']['armed'] and d['telemetry']['altitude_m']==0
    # Reopening never drops an existing fleet back to the three-aircraft default.
    restored=MissionControl(Store(path));assert set(restored.drones)==set(c.drones)


def test_dynamic_registration_and_independent_paths_for_100_aircraft(tmp_path):
    c=MissionControl(Store(str(tmp_path/'monitor.db')),mode='monitor',clock=lambda:10000.)
    for n in range(100):
        d={'drone_id':f'rescue-unit-{n:03}','timestamp':10000.,'lat':16.5064,'lon':80.6473,'battery_pct':90,'gps_fix':3,'armed':False}
        c.ingest_telemetry(d,'mqtt');c.ingest_telemetry(d,'radio')
    state=c.snapshot();assert len(state['drones'])==100 and all(d['online'] for d in state['drones'])
    c.drones['rescue-unit-099']['links']['mqtt']['last_received']=0
    state=c.snapshot();assert next(d for d in state['drones'] if d['id']=='rescue-unit-099')['health']=='rf-only'
    assert sum(d['health']=='nominal' for d in state['drones'])==99
    restored=MissionControl(Store(str(tmp_path/'monitor.db')),mode='monitor');assert len(restored.drones)==100


def test_twenty_aircraft_can_share_narrow_grid_without_empty_assignments():
    ids=[f'unit-{n}' for n in range(20)]
    # Around 85 m wide; many more aircraft than grid columns, with enough cells.
    boundary=[[80.647,16.5],[80.6478,16.5],[80.6478,16.506],[80.647,16.506]]
    p=plan_mission(dict(boundary=boundary,drone_ids=ids,spacing_m=40,altitude_m=10),ids)
    assert len(p['assignments'])==20 and {c['drone_id'] for c in p['cells']}==set(ids)
    poly=shape(p['boundary'])
    for a in p['assignments']:
        assert a['cell_count']>0 and a['altitude_m']<=120
        assert all(poly.buffer(1e-8).covers(LineString([x['coordinate'],y['coordinate']])) for x,y in zip(a['route'],a['route'][1:]))


def test_large_registry_does_not_remove_concurrent_altitude_guard():
    ids=[f'unit-{n}' for n in range(50)]
    with pytest.raises(ValueError,match='select at most 16'):
        plan_mission(dict(boundary=DEMO_BOUNDARY,drone_ids=ids,altitude_m=45),ids)


def test_twelve_aircraft_recover_three_losses_and_complete(tmp_path):
    clock=[10000.];c=MissionControl(Store(str(tmp_path/'recovery.db')),clock=lambda:clock[0],simulation_count=12)
    m=c.missions[c.active_id]
    for _ in range(12):clock[0]+=1;c.tick()
    completed={cell['id']:copy.deepcopy(cell) for cell in m['cells'] if cell['status']=='searched'}
    lost={'apex-01','apex-07','apex-12'}
    for key in lost:c.aircraft_event(key,'unavailable','Virtual exercise: aircraft removed, region inspected and clear',True)
    assert len(m['recovery']['receipts'])==3
    assert all(cell['drone_id'] not in lost for cell in m['cells'] if cell['status']!='searched')
    assert all(next(cell for cell in m['cells'] if cell['id']==key)==original for key,original in completed.items())
    for _ in range(1200):
        clock[0]+=1;c.tick()
        if m['status']=='completed':break
    assert m['coverage_pct']==100 and m['status']=='completed'
    assert all(not c.drones[key]['telemetry']['armed'] for key in set(c.drones)-lost)


def test_simulation_fleet_configuration_reaches_service(tmp_path,monkeypatch):
    monkeypatch.setenv('APEX_SIM_DRONES','12')
    app,_,_=create_app(str(tmp_path/'service.db'));s=app.test_client().get('/api/state').get_json()
    assert len(s['drones'])==12 and len(s['mission']['assignments'])==12


def test_grounded_standby_aircraft_can_be_assigned_to_next_sortie(tmp_path):
    from mission_control import CHECKS
    clock=[10000.];c=MissionControl(Store(str(tmp_path/'standby.db')),clock=lambda:clock[0],simulation_count=20)
    c.action('return')
    for _ in range(1200):
        clock[0]+=1;c.tick()
        if c.active_id is None:break
    assert c.active_id is None
    ids=['apex-19','apex-20']
    plan=c.create_plan(dict(boundary=DEMO_BOUNDARY,drone_ids=ids,altitude_m=45))
    c.start(plan['id'],CHECKS)
    assert all(c.drones[key]['mission_state']=='searching' and c.drones[key]['telemetry']['armed'] for key in ids)
    assert all(not d['telemetry']['armed'] for key,d in c.drones.items() if key not in ids)
