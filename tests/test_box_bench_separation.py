import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend'),str(Path(__file__).resolve().parents[1]/'edge')]
from server import create_app
from hardware_flight import CHECKS
from separation import conflicts,check_layers
from flight_agent import FlightAgent
import flight_agent

BOX=[[80.645,16.505],[80.647,16.505],[80.647,16.507],[80.645,16.507]]

def fleet(tmp_path,monkeypatch,count):
    keys={f'unit-{i}':'k'*43 for i in range(count)}
    path=tmp_path/'keys.json';path.write_text(json.dumps(keys))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(path))
    app,_,control=create_app(str(tmp_path/'test.db'),mode='monitor');h=app.extensions['hardware_flight']
    for key in keys:
        h.registry.observe(key);h.states[key]={'received_at':time.time(),'fc_connected':True,'ready':False,'armed':False}
    return app,control,h

@pytest.mark.parametrize('count',[1,2,3,11])
def test_connected_box_is_allocated_to_all_actual_fc_ids_without_gps_preview(tmp_path,monkeypatch,count):
    app,c,h=fleet(tmp_path,monkeypatch,count)
    plan=c.create_plan({'boundary':BOX,'fleet_mode':'connected','drone_ids':['fabricated-id'],'altitude_m':10,'spacing_m':25})
    assert plan['fleet_ids']==list(h.states)
    assert len(plan['assignments'])==count and all(a['cell_count']>0 for a in plan['assignments'])
    assert sum(a['cell_count'] for a in plan['assignments'])==len(plan['cells'])
    assert len({cell['id'] for cell in plan['cells']})==len(plan['cells'])
    assert plan['separation']['vertical_m']==5
    # Preview permission does not permit flight with missing GPS/readiness.
    with pytest.raises(ValueError,match='not ready'):h.prepare(plan['id'],CHECKS)
    assert not h.busy


def test_join_or_departure_requires_new_allocation(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,3)
    plan=c.create_plan({'boundary':BOX,'fleet_mode':'connected','altitude_m':20})
    h.states.pop('unit-2')
    with pytest.raises(ValueError,match='fleet changed'):h.prepare(plan['id'],CHECKS)


def test_no_connected_fc_and_excess_altitude_are_rejected(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,12)
    with pytest.raises(ValueError,match='60 m'):c.create_plan({'boundary':BOX,'fleet_mode':'connected','altitude_m':10,'spacing_m':25})
    h.states.clear()
    with pytest.raises(ValueError,match='Connect at least'):c.create_plan({'boundary':BOX,'fleet_mode':'connected'})


def vehicle(lon,altitude=30,east=0,armed=True,age=0):
    return {'armed':armed,'received_at':100-age,'navigation':{'valid':True,'lat':16.5,'lon':lon,'altitude_msl_m':altitude,'vn_mps':0,'ve_mps':east,'vu_mps':0}}


def test_prediction_detects_head_on_before_actual_loss_of_separation():
    state={'a':vehicle(80.6,east=5),'b':vehicle(80.6004,east=-5)}
    result=conflicts(state,now=100)
    assert result and result[0]['horizontal_m']>10 and result[0]['time_to_conflict_s']<5
    state['b']['navigation']['altitude_msl_m']=36
    assert conflicts(state,now=100)[0]['reason']=='collision/downwash horizontal exclusion'
    state['b']['navigation']['altitude_msl_m']=30;state['b']['received_at']=90
    assert not conflicts(state,now=100)
    state['b']['received_at']=100;state['a']['armed']=False
    assert not conflicts(state,now=100)


def bench(monkeypatch,throttle=1000,loss=False,reject=False):
    clock=[100.];commands=[];armed=[False]
    monkeypatch.setattr(flight_agent.time,'monotonic',lambda:clock[0])
    a=FlightAgent.__new__(FlightAgent);a.indoor_bench=True;a.params={'RCMAP_THROTTLE':3};a.last_gcs=100
    a.ground=Mock();a.mode=lambda:'STABILIZE';a.armed=lambda:armed[0]
    a.rc_status=lambda:{'fresh':True,'receiver_healthy':True,'channels_pwm':[1500,1500,throttle,1500]}
    def command(cmd,*params,**kwargs):
        commands.append((clock[0],cmd,params))
        if reject and params[0]==1:raise RuntimeError('Native FC rejected arm')
        armed[0]=bool(params[0])
    a.command=command
    def wait(predicate,*args):
        if not predicate():raise TimeoutError('State not confirmed')
    a.wait=wait
    def pump(seconds,interruptible):
        if loss:raise RuntimeError('Link lost')
        clock[0]+=seconds;a.last_gcs=clock[0]
    a.pump=pump
    return a,commands,armed


def test_bench_uses_native_arm_and_locally_requests_disarm_after_ten_seconds(monkeypatch):
    a,commands,armed=bench(monkeypatch)
    result=a.bench_cycle({'props_removed':True})
    assert result['bench_test'] and not armed[0]
    assert [c[1:] for c in commands]==[(400,(1,0)),(400,(0,0))]
    assert commands[1][0]-commands[0][0]==pytest.approx(10)

@pytest.mark.parametrize('scenario',['link-loss','native-reject'])
def test_bench_failure_still_requests_normal_disarm(monkeypatch,scenario):
    a,commands,armed=bench(monkeypatch,loss=scenario=='link-loss',reject=scenario=='native-reject')
    with pytest.raises(RuntimeError):a.bench_cycle({'props_removed':True})
    assert commands[-1][1:]==(400,(0,0)) and not armed[0]


def test_bench_rejects_missing_prop_confirmation_and_high_actual_rc_throttle(monkeypatch):
    a,commands,_=bench(monkeypatch,throttle=1500)
    with pytest.raises(ValueError,match='propellers'):a.bench_cycle({})
    with pytest.raises(ValueError,match='throttle'):a.bench_cycle({'props_removed':True})
    assert not commands


def centred_bench(monkeypatch,throttle=1501,channel=3,reverse=0):
    a,commands,armed=bench(monkeypatch,throttle=throttle)
    a.bench_rc_profile='spring-centred';a.mode=lambda:'ALT_HOLD'
    a.params={'RCMAP_THROTTLE':channel,'THR_DZ':100,'PILOT_THR_BHV':1,**{f'RC{channel}_{k}':v for k,v in [('MIN',1000),('MAX',2000),('DZ',30),('REVERSED',reverse)]}}
    a.param_seen={k:100 for k in a.params}
    values=[1500]*18;values[channel-1]=throttle
    a.rc_status=lambda:{'fresh':True,'receiver_healthy':True,'channels_pwm':values}
    return a,commands,armed


@pytest.mark.parametrize('channel,reverse',[(3,0),(7,0),(3,1)])
def test_spring_centred_native_bench_uses_calibrated_neutral_not_low_pwm(monkeypatch,channel,reverse):
    a,commands,armed=centred_bench(monkeypatch,channel=channel,reverse=reverse)
    before=dict(a.params)
    assert a.bench_checks()==[]
    a.bench_cycle({'props_removed':True})
    assert not armed[0] and a.params==before
    assert [c[1:] for c in commands]==[(400,(1,0)),(400,(0,0))]
    assert commands[1][0]-commands[0][0]==pytest.approx(10)


@pytest.mark.parametrize('scenario',['high','low','wrong-mode','stale-params','missing-params','invalid-calibration','no-deadband','stale-rc','receiver-failed','native-low-throttle','unknown-native-profile'])
def test_spring_centred_bench_rejects_unsafe_or_unknown_inputs(monkeypatch,scenario):
    a,commands,_=centred_bench(monkeypatch,throttle=1700 if scenario=='high' else 1000 if scenario=='low' else 1501)
    if scenario=='wrong-mode':a.mode=lambda:'STABILIZE'
    if scenario=='stale-params':a.param_seen['RC3_MIN']=0
    if scenario=='missing-params':a.params.pop('RC3_DZ')
    if scenario=='invalid-calibration':a.params['RC3_MAX']=1000
    if scenario=='no-deadband':a.params['THR_DZ']=0
    if scenario=='native-low-throttle':a.params['PILOT_THR_BHV']=0
    if scenario=='unknown-native-profile':a.params.pop('PILOT_THR_BHV')
    if scenario in ['stale-rc','receiver-failed']:
        a.rc_status=lambda:{'fresh':scenario!='stale-rc','receiver_healthy':scenario!='receiver-failed','channels_pwm':[1500,1500,1501,1500]}
    with pytest.raises(ValueError):a.bench_cycle({'props_removed':True})
    assert not commands


def test_bench_neutral_change_during_test_requests_early_native_disarm(monkeypatch):
    a,commands,armed=centred_bench(monkeypatch);pump=a.pump
    def move_stick(seconds,interruptible):
        pump(seconds,interruptible)
        a.rc_status=lambda:{'fresh':True,'receiver_healthy':True,'channels_pwm':[1500,1500,1800,1500]}
    a.pump=move_stick
    with pytest.raises(RuntimeError,match='conditions changed'):a.bench_cycle({'props_removed':True})
    assert not armed[0] and commands[-1][1:]==(400,(0,0))
    assert commands[-1][0]-commands[0][0]<1


def test_centred_profile_selects_alt_hold_without_parameter_writes(monkeypatch):
    a,_,armed=centred_bench(monkeypatch);a.indoor_bench=False;a.set_mode=Mock()
    before=dict(a.params)
    receipt=a.manual('indoor-mode',{'props_removed':True,'bench_rc_profile':'spring-centred'})
    a.set_mode.assert_called_once_with('ALT_HOLD')
    assert receipt['bench_rc_profile']=='spring-centred' and receipt['parameters_changed'] is False and a.params==before
    with pytest.raises(ValueError,match='Unknown'):a.manual('indoor-mode',{'props_removed':True,'bench_rc_profile':'invalid'})
    armed[0]=True
    with pytest.raises(ValueError,match='Disarm'):a.manual('outdoor-mode',{})


def test_indoor_profile_changes_no_parameters_and_refuses_autonomous_flight():
    a=FlightAgent.__new__(FlightAgent);a.indoor_bench=False;a.ground=Mock();a.armed=lambda:False;a.mode=lambda:'STABILIZE';a.set_mode=Mock()
    assert a.manual('indoor-mode',{'props_removed':True})['parameters_changed'] is False
    for action in ['takeoff','arm']:
        with pytest.raises(ValueError,match='Indoor bench'):a.manual(action,{})
    for action in ['upload','launch','resume']:
        a.interrupt=Mock()
        with pytest.raises(ValueError,match='Autonomous flight'):a.execute({'payload':{'action':action}})
    assert a.manual('outdoor-mode',{})['indoor_bench'] is False


def test_live_guard_latches_hold_and_blocks_resume_until_conflict_clears(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,2)
    h.mission_id='test-search';h.phase='searching'
    c.missions['test-search']={'id':'test-search','status':'active'}
    h.states={'unit-0':vehicle(80.6),'unit-1':vehicle(80.60001)}
    for a in h.states.values():a['received_at']=time.time()
    h.send=Mock(return_value={'ok':True})
    # Exercise worker synchronously so no test thread can outlive the fixture.
    class Worker:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
    monkeypatch.setattr('hardware_flight.threading.Thread',Worker)
    h.check_separation()
    assert h.cancel.is_set() and h.separation_latched and c.missions['test-search']['status']=='paused'
    assert h.send.call_count==2 and all(call.args[1]=='hold' for call in h.send.call_args_list)
    h.check_separation();assert h.send.call_count==2
    with pytest.raises(ValueError,match='Resolve'):h.action('resume','ALL')


def test_partial_telemetry_reports_battery_and_no_gps_without_fake_position():
    a=FlightAgent.__new__(FlightAgent);a.fresh=lambda _:True
    a.cache={'SYS_STATUS':SimpleNamespace(battery_remaining=76,voltage_battery=22400,current_battery=315),
             'GPS_RAW_INT':SimpleNamespace(fix_type=1,satellites_visible=0)}
    data=a.instrument_status()
    assert data['battery_pct']==76 and data['voltage_v']==22.4 and data['current_a']==3.15
    assert data['gps_fix']==1 and data['gps_sats']==0
    assert data['speed_mps'] is None and data['altitude_m'] is None
    a.fresh=lambda _:False
    stale=a.instrument_status()
    assert stale['battery_pct'] is None and stale['gps_fix'] is None and stale['voltage_v'] is None


def test_sector_order_follows_launch_sites_and_balances_work():
    from planner import plan_mission
    plan=plan_mission({'boundary':BOX,'drone_ids':['north','south'],'spacing_m':25,'_launch_coordinates':{'north':[80.646,16.507],'south':[80.646,16.505]}},['north','south'])
    north=[c['center'][1] for c in plan['cells'] if c['drone_id']=='north']
    south=[c['center'][1] for c in plan['cells'] if c['drone_id']=='south']
    assert sum(north)/len(north)>sum(south)/len(south)
    assert abs(len(north)-len(south))<=len({c['column'] for c in plan['cells']})


def test_five_foot_layers_require_horizontal_clearance_for_flight():
    from separation import check_corridors
    plan={'stagger_s':5,'assignments':[{'drone_id':'a','altitude_m':5*.3048,'route':[{'coordinate':[80.6001,16.5]}]}, {'drone_id':'b','altitude_m':10*.3048,'route':[{'coordinate':[80.6001,16.5005]}]}]}
    assert check_layers(plan,physical=True)['requires_horizontal_corridor_check']
    states={'a':vehicle(80.6,altitude=30),'b':vehicle(80.6,altitude=30)}
    states['a']['altitude_m']=0;states['b']['altitude_m']=0
    states['b']['navigation']['lat']=16.5005
    check_corridors(plan,states)
    states['b']['navigation']['lat']=16.5
    with pytest.raises(ValueError,match='corridor'):check_corridors(plan,states)


def test_five_foot_base_and_spacing_are_exactly_converted_for_preview(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,3)
    plan=c.create_plan({'boundary':BOX,'fleet_mode':'connected','altitude_m':5*.3048,'altitude_step_m':5*.3048})
    assert [a['altitude_m'] for a in plan['assignments']]==pytest.approx([1.524,3.048,4.572])
    assert plan['separation']['requires_horizontal_corridor_check']


def test_concave_free_outline_clips_every_cell_and_search_leg_inside_boundary(tmp_path,monkeypatch):
    from shapely.geometry import shape,LineString
    _,c,h=fleet(tmp_path,monkeypatch,3)
    outline=[[80.645,16.505],[80.648,16.505],[80.648,16.506],[80.646,16.506],[80.646,16.508],[80.645,16.508]]
    p=c.create_plan({'boundary':outline,'fleet_mode':'connected','auto_grid':True,'altitude_m':5*.3048,'altitude_step_m':5*.3048})
    polygon=shape(p['boundary']).buffer(1e-9)
    assert len(p['assignments'])==3
    for cell in p['cells']:assert polygon.covers(shape(cell['geometry']))
    for a in p['assignments']:
        points=[w['coordinate'] for w in a['route']]
        if len(points)>1:assert polygon.covers(LineString(points))


def test_small_custom_preview_refines_automatic_grid_without_faking_extra_aircraft(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,2)
    boundary=[[80.645,16.505],[80.64506,16.505],[80.64506,16.50506],[80.645,16.50506]]
    p=c.create_plan({'boundary':boundary,'fleet_mode':'connected','auto_grid':True,'altitude_m':5*.3048,'altitude_step_m':5*.3048})
    assert len(p['assignments'])==2 and p['spacing_m']<5
    with pytest.raises(ValueError):c.create_plan({'boundary':[boundary[0],boundary[2],boundary[1],boundary[3]],'fleet_mode':'connected','auto_grid':True})

@pytest.mark.parametrize('enabled,action',[(True,'indoor-mode'),(False,'outdoor-mode')])
def test_explicit_indoor_api_maps_on_off_to_signed_agent_actions(tmp_path,monkeypatch,enabled,action):
    app,c,h=fleet(tmp_path,monkeypatch,1);h.action=Mock(return_value={'accepted':True,'targets':['unit-0']})
    response=app.test_client().post('/api/hardware/indoor',json={'enabled':enabled,'target':'ALL','props_removed':True})
    assert response.status_code==202
    assert h.action.call_args.args[0]==action
    assert h.action.call_args.args[3]['props_removed'] is True
    assert app.test_client().post('/api/hardware/indoor',json={'enabled':'true'}).status_code==400


def test_successful_mode_receipt_does_not_leave_previous_arm_error(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,1)
    h.states['unit-0']['actions']=['arm','indoor-mode']
    class Worker:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
    monkeypatch.setattr('hardware_flight.threading.Thread',Worker)
    h.send=Mock(side_effect=ValueError('GPS missing'))
    first=h.action('arm','ALL')
    assert 'GPS missing' in h.last_action['results']['unit-0']['error']
    assert h.error==''

    h.send=Mock(return_value={'ok':True,'indoor_bench':True})
    second=h.action('indoor-mode','ALL',details={'props_removed':True})
    assert first['request_id']!=second['request_id']
    assert h.last_action['request_id']==second['request_id'] and 'error' not in h.last_action['results']['unit-0']
    assert h.error==''


def test_spring_centred_profile_is_forwarded_and_invalid_profile_rejected(tmp_path,monkeypatch):
    app,c,h=fleet(tmp_path,monkeypatch,1);h.states['unit-0']['actions']=['indoor-mode']
    class Worker:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
    monkeypatch.setattr('hardware_flight.threading.Thread',Worker)
    h.send=Mock(return_value={'ok':True})
    client=app.test_client()
    data={'enabled':True,'target':'ALL','props_removed':True,'bench_rc_profile':'spring-centred'}
    assert client.post('/api/hardware/indoor',json=data).status_code==202
    assert h.send.call_args.args[2]['bench_rc_profile']=='spring-centred'
    data['bench_rc_profile']='invalid'
    assert client.post('/api/hardware/indoor',json=data).status_code==400


def test_late_old_failure_cannot_replace_new_success_or_clear_mission_error(tmp_path,monkeypatch):
    _,c,h=fleet(tmp_path,monkeypatch,1)
    h.states['unit-0']['actions']=['arm','indoor-mode'];jobs=[]
    class Worker:
        def __init__(self,target,**kwargs):jobs.append(target)
        def start(self):pass
    monkeypatch.setattr('hardware_flight.threading.Thread',Worker)
    def send(drone,action,*args,**kwargs):
        if action=='arm':raise ValueError('Old GPS failure')
        return {'ok':True}
    h.send=send;h.error='Mission upload failed: review aircraft'
    h.action('arm','ALL')
    current=h.action('indoor-mode','ALL',details={'props_removed':True})
    jobs[1]();jobs[0]()
    assert h.last_action['request_id']==current['request_id']
    assert h.last_action['results']=={'unit-0':{'ok':True}}
    assert h.error=='Mission upload failed: review aircraft'


def test_direct_upload_without_checklist_only_sends_upload(tmp_path,monkeypatch):
    from shared.flight_protocol import digest
    app,c,h=fleet(tmp_path,monkeypatch,1)
    h.states['unit-0'].update(ready=True,altitude_m=0,navigation={'valid':True,'lat':16.505,'lon':80.645,'altitude_msl_m':100},launch_coordinate=[16.505,80.645])
    plan=c.create_plan({'boundary':BOX,'fleet_mode':'connected','altitude_m':10,'spacing_m':25})
    sent=[]
    def send(key,action,payload,timeout):
        sent.append(action);value=digest(payload['plan']);h.states[key]['plan_hash']=value
        return {'plan_hash':value}
    h.send=send
    def begin(phase,job):job();return {'accepted':True}
    h.begin=begin
    result=app.test_client().post('/api/hardware/prepare',json={'mission_id':plan['id']})
    assert result.status_code==202,result.json
    assert sent==['upload'] and h.phase=='prepared'
    assert not h.states['unit-0']['armed']


def test_direct_upload_still_rejects_unready_fc(tmp_path,monkeypatch):
    app,c,h=fleet(tmp_path,monkeypatch,1)
    plan=c.create_plan({'boundary':BOX,'fleet_mode':'connected','altitude_m':10})
    h.send=Mock()
    result=app.test_client().post('/api/hardware/prepare',json={'mission_id':plan['id']})
    assert result.status_code==400 and 'not ready' in result.json['error']
    h.send.assert_not_called()


def test_direct_simulated_start_retains_navigation_readiness(tmp_path):
    app,_,c=create_app(str(tmp_path/'direct-simulation.db'),mode='simulation')
    c.active_id=None
    p=c.create_plan({'boundary':BOX,'drone_ids':list(c.drones),'altitude_m':10})
    web=app.test_client()
    assert web.post('/api/missions/'+p['id']+'/start',json={'direct_start':True}).status_code==200
    c.active_id=None
    p=c.create_plan({'boundary':BOX,'drone_ids':list(c.drones),'altitude_m':10})
    for d in c.drones.values():d['telemetry']['gps_fix']=0
    assert web.post('/api/missions/'+p['id']+'/start',json={'direct_start':True}).status_code==400


def test_selected_signed_fc_can_plan_before_legacy_telemetry_arrives(tmp_path,monkeypatch):
    app,c,h=fleet(tmp_path,monkeypatch,2)
    assert not c.drones
    h.states['unit-1'].update(ready=True,battery_pct=85,gps_fix=3,navigation={'valid':True,'lat':16.505,'lon':80.645,'altitude_msl_m':100})
    data={'boundary':BOX,'fleet_mode':'selected','drone_ids':['unit-1'],'altitude_m':10,'spacing_m':25}
    response=app.test_client().post('/api/missions',json=data)
    assert response.status_code==201,response.json
    assert response.json['fleet_ids']==['unit-1']
    assert not h.busy and all(not a['armed'] for a in h.states.values())
    h.states['unit-1']['fc_connected']=False
    assert app.test_client().post('/api/missions',json=data).status_code==400
