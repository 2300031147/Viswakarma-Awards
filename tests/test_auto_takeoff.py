from pathlib import Path
from types import SimpleNamespace
import sys,time,threading
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'edge'),str(Path(__file__).resolve().parents[1]/'backend')]
from flight_agent import FlightAgent
from hardware_flight import HardwareFlight
from server import create_app


def agent(armed=False):
    a=FlightAgent.__new__(FlightAgent);a.indoor_bench=False
    a.cache={'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=1)}
    state={'armed':armed,'altitude':0.};events=[]
    a.fresh=lambda *args:True;a.armed=lambda:state['armed'];a.blockers=lambda:[]
    a.position=lambda:(16.,80.,state['altitude'])
    def command(cmd,*params,**kwargs):
        events.append(('command',cmd,params))
        if cmd==400:state['armed']=bool(params[0])
        if cmd==22:state['altitude']=params[-1];a.cache['EXTENDED_SYS_STATE'].landed_state=2
    def wait(predicate,*args):
        if not predicate():raise TimeoutError('state not confirmed')
    a.command=command;a.wait=wait;a.set_mode=lambda m:events.append(('mode',m))
    return a,state,events


def test_disarmed_takeoff_arms_then_guided_then_climbs():
    a,state,events=agent()
    result=a.manual('takeoff',{'altitude_m':6.096})
    assert events==[('mode','GUIDED'),('command',400,(1,0)),('command',22,(0,0,0,0,0,0,6.096))]
    assert result=={'mode':'GUIDED','altitude_m':6.096} and state['armed'] and a.flew


def test_already_armed_ground_takeoff_does_not_arm_again():
    a,_,events=agent(True);a.manual('takeoff',{'altitude_m':3})
    assert not any(e[:2]==('command',400) for e in events)

@pytest.mark.parametrize('height',[None,0,61,True,float('nan')])
def test_invalid_takeoff_altitude_never_arms(height):
    a,_,events=agent()
    with pytest.raises(ValueError):a.manual('takeoff',{'altitude_m':height})
    assert events==[]


def test_failed_readiness_never_arms():
    a,_,events=agent();a.blockers=lambda:['Native compass checks not passed']
    with pytest.raises(ValueError,match='compass'):a.manual('takeoff',{'altitude_m':3})
    assert events==[]


def test_native_arm_rejection_cannot_reach_takeoff():
    a,_,events=agent()
    def reject(*args,**kwargs):events.append(args);raise RuntimeError('FC rejected arming')
    a.command=reject
    with pytest.raises(RuntimeError):a.manual('takeoff',{'altitude_m':3})
    assert events==[('mode','GUIDED'),(400,1,0)]


def test_guided_failure_before_arming_sends_no_motor_commands():
    a,state,events=agent()
    def reject(mode):raise RuntimeError('GUIDED rejected')
    a.set_mode=reject
    with pytest.raises(RuntimeError):a.manual('takeoff',{'altitude_m':3})
    assert events==[] and not state['armed']


def test_airborne_timeout_never_sends_cleanup_disarm():
    a,state,events=agent();original=a.command
    def partial(cmd,*params,**kwargs):
        original(cmd,*params,**kwargs)
        if cmd==22:a.cache['EXTENDED_SYS_STATE'].landed_state=2;state['altitude']=1
    a.command=partial
    with pytest.raises(TimeoutError):a.manual('takeoff',{'altitude_m':3})
    assert ('command',400,(0,0)) not in events and state['armed']


def fleet(monkeypatch):
    import hardware_flight as module
    from unittest.mock import Mock
    from shared.flight_protocol import digest
    h=HardwareFlight.__new__(HardwareFlight);h.lock=threading.RLock()
    h.phase='prepared';h.busy=False;h.mission_id='m';h.cancel=threading.Event()
    assignments=[{'drone_id':key,'altitude_m':alt,'route':[]} for key,alt in [('a',6.),('b',7.524)]]
    p={'assignments':assignments,'speed_mps':2,'end_action':'RTL'}
    h.plan=Mock(return_value=p);h.states={};h.prepared={}
    for a in assignments:
        value=digest({**a,'speed_mps':2,'end_action':'RTL'})
        h.prepared[a['drone_id']]=value
        h.states[a['drone_id']]={'received_at':time.time(),'actions':['takeoff','prepare-takeoff'],'ready':True,'armed':False,'plan_hash':value}
    h.control=SimpleNamespace(event=Mock());h.begin=lambda phase,job:job() or {'accepted':True}
    monkeypatch.setattr(module,'check_layers',Mock());monkeypatch.setattr(module,'check_corridors',Mock())
    return h,module


def test_fleet_takeoff_dispatches_concurrently_at_assigned_heights(monkeypatch):
    h,module=fleet(monkeypatch);barrier=threading.Barrier(2);sent=[]
    def send(key,action,payload,timeout):
        sent.append((key,action,payload));barrier.wait(timeout=3);return {'ok':True,'armed':True,'mode':'GUIDED','takeoff_ready':True}
    h.send=send
    r=h.action('takeoff','ALL',details={'altitude_m':6})
    assert r['accepted'] and h.phase=='guided-hover'
    assert sorted(sent)==[('a','prepare-takeoff',{'altitude_m':6.}),('a','takeoff',{'altitude_m':6.,'prepared_only':True}),('b','prepare-takeoff',{'altitude_m':7.524}),('b','takeoff',{'altitude_m':7.524,'prepared_only':True})]
    assert all(action=='prepare-takeoff' for _,action,_ in sent[:2])
    module.check_layers.assert_called_once();module.check_corridors.assert_called_once()


@pytest.mark.parametrize('problem',['fleet-change','unready','wrong-height','unprepared','crossing'])
def test_fleet_takeoff_rejects_unreviewed_or_unsafe_launch(monkeypatch,problem):
    h,module=fleet(monkeypatch);from unittest.mock import Mock
    h.send=Mock();ids=['a','b'];alt=6
    if problem=='fleet-change':ids=['a','b','c']
    if problem=='unready':h.states['b']['ready']=False
    if problem=='wrong-height':alt=8
    if problem=='unprepared':h.phase='idle'
    if problem=='crossing':module.check_corridors.side_effect=ValueError('intersecting corridors')
    with pytest.raises(ValueError):h.fleet_takeoff(ids,{'altitude_m':alt})
    h.send.assert_not_called()


def test_spring_centred_throttle_requires_fresh_neutral_calibrated_input():
    a,_,events=agent();now=time.monotonic()
    a.params={'PILOT_THR_BHV':1,'RCMAP_THROTTLE':3,'RC3_MIN':1000,'RC3_MAX':2000}
    a.param_seen={key:now for key in a.params}
    rc={'fresh':True,'receiver_healthy':True,'channels_pwm':[1500,1500,1500,1500]}
    a.rc_status=lambda:rc
    assert a.flight_rc_checks()==[]
    rc['channels_pwm'][2]=1700
    with pytest.raises(ValueError,match='neutral'):a.manual('takeoff',{'altitude_m':3})
    assert events==[]
    rc['channels_pwm'][2]=1500;rc['fresh']=False
    assert a.flight_rc_checks()
    rc['fresh']=True;a.param_seen['RC3_MIN']=now-60
    assert a.flight_rc_checks()


def test_simulation_single_takeoff_automatically_arms(tmp_path):
    app,_,c=create_app(str(tmp_path/'sim.db'),mode='simulation')
    key=next(iter(c.drones));d=c.drones[key]
    d['telemetry'].update(armed=False,altitude_m=0,gps_fix=3,battery_pct=90);d['mission_state']='ready'
    d['last_capture']=c.clock()
    for link in d['links'].values():link['last_received']=c.clock()
    r=app.test_client().post('/api/simulation/command',json={'command':'takeoff','target':key,'altitude_m':1.524})
    assert r.status_code==200,r.json
    assert d['telemetry']['armed'] and d['telemetry']['mode']=='GUIDED'


def test_prepare_only_arms_and_never_climbs():
    a,state,events=agent()
    result=a.manual('prepare-takeoff',{'altitude_m':3})
    assert result=={'armed':True,'mode':'GUIDED','takeoff_ready':True}
    assert state['armed'] and not any(e[:2]==('command',22) for e in events)
    assert a.phase=='takeoff-ready'


def test_prepared_release_does_not_repeat_mode_or_arming_commands():
    a,state,events=agent(True);a.phase='takeoff-ready';a.mode=lambda:'GUIDED'
    a.manual('takeoff',{'altitude_m':3,'prepared_only':True})
    assert events==[('command',22,(0,0,0,0,0,0,3))]


def test_prepared_release_rejects_auto_disarmed_aircraft_without_rearming():
    a,_,events=agent();a.phase='takeoff-ready';a.mode=lambda:'GUIDED'
    with pytest.raises(ValueError,match='readiness changed'):a.manual('takeoff',{'altitude_m':3,'prepared_only':True})
    assert events==[]


def test_failed_group_preparation_never_releases_climb(monkeypatch):
    h,_=fleet(monkeypatch);sent=[]
    def send(key,action,payload,timeout):
        sent.append((key,action))
        if key=='b' and action=='prepare-takeoff':raise ValueError('FC rejected arming')
        return {'armed':True,'mode':'GUIDED','takeoff_ready':True}
    h.send=send
    with pytest.raises(ValueError,match='no takeoff commands'):h.action('takeoff','ALL',details={'altitude_m':6})
    assert not any(action=='takeoff' for _,action in sent)
    assert set(key for key,action in sent if action=='disarm')=={'a','b'}


def test_old_companion_cannot_join_group_takeoff(monkeypatch):
    h,_=fleet(monkeypatch);h.states['b']['actions']=['takeoff']
    with pytest.raises(ValueError,match='Update every companion'):h.fleet_takeoff(['a','b'],{'altitude_m':6})


def test_standalone_arm_confirms_guided_before_arming_without_takeoff():
    a,state,events=agent()
    result=a.manual('arm',{})
    assert events==[('mode','GUIDED'),('command',400,(1,0))]
    assert result=={'armed':True,'mode':'GUIDED','takeoff_started':False}
    assert state['armed'] and state['altitude']==0 and a.phase=='armed-ground'


def test_standalone_arm_guided_rejection_sends_no_arming_command():
    a,_,events=agent()
    def reject(mode):raise RuntimeError('GUIDED rejected')
    a.set_mode=reject
    with pytest.raises(RuntimeError,match='GUIDED rejected'):a.manual('arm',{})
    assert events==[]


def test_standalone_arm_preserves_native_arming_rejection():
    a,_,events=agent()
    def reject(*args,**kwargs):events.append(args);raise RuntimeError('Native FC arming rejected')
    a.command=reject
    with pytest.raises(RuntimeError,match='Native FC'):a.manual('arm',{})
    assert events==[('mode','GUIDED'),(400,1,0)]


def test_standalone_arm_neutral_check_failure_sends_no_commands():
    a,_,events=agent();a.flight_rc_checks=lambda:['Release spring-centred throttle to neutral']
    with pytest.raises(ValueError,match='neutral'):a.manual('arm',{})
    assert events==[]


def test_indoor_mode_cannot_use_outdoor_guided_arm():
    a,_,events=agent();a.indoor_bench=True
    with pytest.raises(ValueError,match='explicit bench'):a.manual('arm',{})
    assert events==[]
