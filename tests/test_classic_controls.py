import sys
from pathlib import Path
from types import SimpleNamespace
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'backend'),str(Path(__file__).resolve().parents[1]/'edge')]
from planner import plan_mission
from flight_agent import FlightAgent
from server import create_app

def test_ordered_waypoints_are_preserved_and_partitioned():
    points=[[80.647,16.506],[80.6471,16.5061],[80.6472,16.5062],[80.6473,16.5063]]
    p=plan_mission({'route_type':'points','points':points,'drone_ids':['a','b'],'altitude_m':30,'altitude_step_m':5},['a','b'])
    assert [w['coordinate'] for a in p['assignments'] for w in a['route']]==points
    assert [a['altitude_m'] for a in p['assignments']]==[30,35]
    assert p['area_m2']==0 and p['coverage_metric']=='waypoints visited'
    assert p['assignments'][0]['route'][0]['coordinate']==points[0]

@pytest.mark.parametrize('points,ids', [([],['a']),([[180,80]],['a']),([[0,0]],['a','b']),([[0,0],[20,20]],['a'])])
def test_bad_point_routes_are_rejected(points,ids):
    with pytest.raises(ValueError):plan_mission({'route_type':'points','points':points,'drone_ids':ids},['a','b'])

def bare(armed=False,landed=1):
    a=FlightAgent.__new__(FlightAgent);a.indoor_bench=False
    a.cache={'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=landed)}
    a.fresh=lambda *args:True;a.armed=lambda:armed
    a.command=lambda *args,**kwargs:pytest.fail('Must reject before sending MAVLink')
    return a

def test_airborne_disarm_and_mission_clear_are_rejected():
    with pytest.raises(ValueError):bare(True,2).manual('disarm',{})
    with pytest.raises(ValueError):bare(True,1).manual('clear-mission',{})

def test_rc_test_requires_disarmed_ground_and_idle_throttle():
    with pytest.raises(ValueError):bare(True).manual('rc-test',{'channels':[1500,1500,1000,1500]})
    with pytest.raises(ValueError):bare().manual('rc-test',{'channels':[1500,1500,1200,1500]})
    with pytest.raises(ValueError):bare(False,2).manual('rc-test',{'channels':[1500,1500,1000,1500]})

def test_servo_has_no_invented_hardware_defaults(monkeypatch):
    monkeypatch.delenv('APEX_SERVO_CHANNEL',raising=False)
    monkeypatch.delenv('APEX_SERVO_OPEN_PWM',raising=False)
    with pytest.raises(ValueError,match='Configure'):bare().manual('servo-open',{})

def test_simulation_fc_clear_is_ground_only(tmp_path):
    app,_,c=create_app(str(tmp_path/'sim.db'),mode='simulation');web=app.test_client();mission=c.active_id
    assert web.post('/api/simulation/clear-mission',json={'mission_id':mission}).status_code==400
    for d in c.drones.values():d['telemetry'].update(armed=False,altitude_m=0)
    assert web.post('/api/simulation/clear-mission',json={'mission_id':mission}).status_code==200
    assert c.missions[mission]['status']=='cleared'
