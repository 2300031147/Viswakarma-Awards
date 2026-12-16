import sys
from pathlib import Path
import pytest
from shapely.geometry import shape, LineString
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from server import create_app
from mission_control import MissionControl, CHECKS, DEMO_BOUNDARY
from storage import Store
from planner import plan_mission

@pytest.fixture
def app(tmp_path,monkeypatch):
    monkeypatch.setenv('APEX_INGEST_TOKEN','test-token')
    a,s,c=create_app(str(tmp_path/'test.db'))
    return a,a.test_client(),s,c

def test_sim_lifecycle_and_return_home(app):
    _,client,_,c=app
    clock=[10000.];c.clock=lambda:clock[0]
    for d in c.drones.values():
        d['last_capture']=clock[0]
        for p in d['links'].values():p['last_received']=clock[0]
    assert client.post('/api/mission/action',json={'action':'pause'}).status_code==200
    before=[d['telemetry'].copy() for d in c.drones.values()]
    c.tick();assert [d['telemetry']['lon'] for d in c.drones.values()]==[d['lon'] for d in before]
    assert client.post('/api/mission/action',json={'action':'resume'}).status_code==200
    for _ in range(15):clock[0]+=1;c.tick()
    client.post('/api/mission/action',json={'action':'return'})
    for _ in range(250):clock[0]+=1;c.tick()
    assert c.snapshot()['mission']['status']=='aborted'
    for d in c.drones.values():
        assert not d['telemetry']['armed']
        assert [d['telemetry']['lon'],d['telemetry']['lat']]==d['home_coordinate']

def test_dual_path_faults(app):
    c=app[3];clock=[10000.];c.clock=lambda:clock[0];c.tick()
    c.set_fault('apex-01','mqtt',True)
    clock[0]+=6;c.tick();d=c.snapshot()['drones'][0]
    assert d['online'] and d['health']=='rf-only'
    c.set_fault('apex-01','radio',True);clock[0]+=6;c.tick()
    assert c.snapshot()['drones'][0]['health']=='offline'
    c.set_fault('apex-01','mqtt',False);c.tick()
    assert c.snapshot()['drones'][0]['online']

def test_triage_task_and_exports(app):
    _,client,_,c=app;key=next(iter(c.detections))
    assert client.post('/api/tasks',json={'detection_id':key,'team':'Rescue Alpha'}).status_code==400
    assert client.post(f'/api/detections/{key}/review',json={'status':'confirmed','note':'=unsafe formula'}).status_code==200
    r=client.post('/api/tasks',json={'detection_id':key,'team':'Rescue Alpha','priority':'P1'});assert r.status_code==201
    t=r.json['id']
    assert client.post('/api/tasks',json={'detection_id':key,'team':'Rescue Alpha'}).status_code==400
    assert client.post(f'/api/detections/{key}/review',json={'status':'dismissed','note':'x'}).status_code==400
    assert client.patch(f'/api/tasks/{t}',json={'status':'enroute'}).status_code==200
    assert client.patch(f'/api/tasks/{t}',json={'status':'resolved'}).status_code==200
    assert client.patch(f'/api/tasks/{t}',json={'status':'assigned'}).status_code==400
    assert "'=unsafe formula" in client.get('/api/export/report.csv').text
    assert client.get('/api/export/geojson').json['type']=='FeatureCollection'
    assert client.get('/api/export/handover.json').json['tasks'][0]['status']=='resolved'

def test_restart_preserves_review_and_pauses(tmp_path):
    db=str(tmp_path/'persist.db');c=MissionControl(Store(db));key=next(iter(c.detections));c.review(key,'confirmed','human review')
    again=MissionControl(Store(db));assert again.detections[key]['status']=='confirmed'
    assert again.snapshot()['mission']['status']=='paused'

def test_socket_initial_and_retired_commands(app):
    a,client,s,c=app;socket=s.test_client(a)
    assert socket.get_received()[0]['name']=='state'
    for url in ['/arm','/takeoff','/upload_mission','/rc_override','/api/swarm/command']:
        assert client.post(url,json={}).status_code==409
    assert client.post('/api/ingest',json={}).status_code==401
    assert client.post('/api/ingest',json={},headers={'Authorization':'Bearer test-token'}).status_code==400
    assert client.post('/api/missions',json=[]).status_code==400
    socket.disconnect()

def base_plan(**kw):
    return dict(name='test',boundary=DEMO_BOUNDARY,spacing_m=55,altitude_m=45,speed_mps=5,drone_ids=['d1','d2','d3'],**kw)

def test_geometry_coverage_and_concave_paths():
    ring=[[80,16],[80.004,16],[80.004,16.001],[80.001,16.001],[80.001,16.003],[80.004,16.003],[80.004,16.004],[80,16.004]]
    data=base_plan();data.update(boundary=ring,drone_ids=['d1'])
    p=plan_mission(data,['d1']);poly=shape(p['boundary']);route=p['assignments'][0]['route']
    assert all(poly.buffer(1e-8).covers(LineString([a['coordinate'],b['coordinate']])) for a,b in zip(route,route[1:]))
    assert sum(c['area_m2'] for c in p['cells'])==pytest.approx(p['area_m2'],abs=1)
    assert len({c['id'] for c in p['cells']})==len(p['cells'])

@pytest.mark.parametrize('change',[{'boundary':[[80,16],[80.001,16.001],[80,16.001],[80.001,16]]},{'spacing_m':float('nan')},{'speed_mps':True},{'drone_ids':['d1','d1']},{'drone_ids':['unknown']},{'spacing_m':10},{'altitude_m':150}])
def test_bad_plans_rejected(change):
    data=base_plan();data.update(change)
    with pytest.raises(ValueError):plan_mission(data,['d1','d2','d3'])

def test_monitor_ingestion_dedup_order_and_auth(tmp_path,monkeypatch):
    monkeypatch.setenv('APEX_INGEST_TOKEN','secret');a,_,c=create_app(str(tmp_path/'monitor.db'),mode='monitor');client=a.test_client();h={'Authorization':'Bearer secret'}
    packet={'drone_id':'real-01','lat':16.5,'lon':80.6,'timestamp':100,'battery_pct':80,'gps_fix':3,'gps_sats':15}
    assert client.post('/api/ingest',json=packet).status_code==401
    assert client.post('/api/ingest',json=packet,headers=h).json['accepted']
    older={**packet,'timestamp':99,'lat':15,'transport':'radio'}
    assert client.post('/api/ingest',json=older,headers=h).json['reason']=='out_of_order'
    assert c.drones['real-01']['telemetry']['lat']==16.5
    assert 'last_received' in c.drones['real-01']['links']['radio']
    det={'type':'detection','id':'ev1','drone_id':'real-01','kind':'person','confidence':.8}
    assert client.post('/api/ingest',json=det,headers=h).json['accepted']
    assert client.post('/api/ingest',json={**det,'transport':'radio'},headers=h).json['reason']=='duplicate'
    key='real-01:ev1';c.review(key,'confirmed','unlocated candidate')
    with pytest.raises(ValueError):c.task({'detection_id':key,'team':'Rescue Alpha'})
    assert client.post('/api/mission/action',json={'action':'return'}).status_code==400
    assert client.post('/api/ingest',json={**packet,'lat':float('inf')},headers=h).status_code==400

def test_sitl_cannot_mix_with_radio(tmp_path,monkeypatch):
    monkeypatch.setenv('APEX_INGEST_TOKEN','s');a,_,_=create_app(str(tmp_path/'sitl.db'),mode='sitl');client=a.test_client();h={'Authorization':'Bearer s'}
    p={'drone_id':'sitl-1','lat':16,'lon':80,'transport':'radio'}
    assert client.post('/api/ingest',json=p,headers=h).status_code==400
    p['transport']='sitl';assert client.post('/api/ingest',json=p,headers=h).status_code==200

def test_saved_draft_and_preflight_gate(app):
    _,client,_,c=app
    data=base_plan();data['drone_ids']=list(c.drones)
    r=client.post('/api/missions',json=data);assert r.status_code==201
    assert client.get('/api/missions/'+r.json['id']).json['name']=='test'
    assert client.get('/api/missions/missing').status_code==404
    assert client.post('/api/missions/'+r.json['id']+'/start',json={'checks':[]}).status_code==400

def test_malformed_input_does_not_crash(app):
    client=app[1]
    for selected in [[{}],None,[['x']]]:
        data=base_plan();data['drone_ids']=selected
        assert client.post('/api/missions',json=data).status_code==400
    mission=app[3].snapshot()['mission']['id']
    for checks in [None,{},[{}]]:
        assert client.post('/api/missions/'+mission+'/start',json={'checks':checks}).status_code==400

def test_frame_freshness_and_uncertainty(tmp_path,monkeypatch):
    import base64,time
    monkeypatch.setenv('APEX_INGEST_TOKEN','s');a,_,_=create_app(str(tmp_path/'frames.db'),mode='monitor');client=a.test_client();h={'Authorization':'Bearer s'}
    client.post('/api/ingest',json={'drone_id':'c12','lat':16,'lon':80},headers=h)
    frame={'type':'frame','drone_id':'c12','sensor':'rgb','jpeg_base64':base64.b64encode(b'\xff\xd8test\xff\xd9').decode(),'timestamp':time.time()-60}
    assert client.post('/api/ingest',json=frame,headers=h).status_code==400
    frame['timestamp']=time.time();assert client.post('/api/ingest',json=frame,headers=h).status_code==200
    assert client.get('/api/drones/c12/frame').content_type=='image/jpeg'
    assert client.post('/api/ingest',json={'type':'detection','drone_id':'c12','id':'bad-geo','kind':'person','confidence':.9,'lat':16,'lon':80},headers=h).status_code==400

def test_calibrated_ground_projection():
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'edge'))
    from geotag import project_ground
    cal={'pixel_to_ground':[[.1,0,0],[0,.1,0],[0,0,1]],'origin_lat_lon':[16,80],'uncertainty_m':5}
    p=project_ground(100,100,cal)
    assert (p['lat']-16)*111320==pytest.approx(10)
    assert p['uncertainty_m']==5
    with pytest.raises(ValueError):project_ground(100000,100000,cal)

def test_edge_outbox_survives_restart_and_deduplicates(tmp_path):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'edge'))
    from outbox import Outbox
    path=str(tmp_path/'outbox.db');event={'drone_id':'d1','id':'stable','kind':'person','confidence':.9}
    q=Outbox(path);q.put(event);q.put(event)
    assert len(q.pending())==1
    again=Outbox(path);key,payload=again.pending()[0];assert payload==event
    again.remove(key);assert not q.pending()

def test_inference_uploader_retains_events_until_delivery(tmp_path,monkeypatch):
    import time
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'edge'))
    import perception_agent
    from outbox import Outbox
    reachable=[False];delivered=[]
    class Link:
        def send(self,event):
            if not reachable[0]:raise ConnectionError('Injected virtual outage')
            delivered.append(event['id']);return {'accepted':True}
        def close(self):pass
    monkeypatch.setattr(perception_agent,'IngestClient',Link)
    q=Outbox(str(tmp_path/'retry.db'));q.put({'drone_id':'d','id':'survives-outage'})
    uploader=perception_agent.Uploader(q)
    try:
        time.sleep(.1);assert len(q.pending())==1 and not delivered
        reachable[0]=True;end=time.monotonic()+3
        while time.monotonic()<end and q.pending():time.sleep(.05)
        assert delivered==['survives-outage'] and not q.pending()
    finally:uploader.close()

def test_commands_only_affect_assigned_aircraft(app):
    c=app[3];c.missions[c.active_id]['status']='completed';c.active_id=None
    for d in c.drones.values():d['telemetry'].update(mode='STANDBY',armed=False)
    p=c.create_plan({'boundary':DEMO_BOUNDARY,'drone_ids':['apex-01']})
    c.start(p['id'],CHECKS);c.action('pause')
    assert c.drones['apex-01']['telemetry']['mode']=='LOITER'
    assert c.drones['apex-02']['telemetry']['mode']=='STANDBY'
    c.action('return');assert c.drones['apex-03']['telemetry']['mode']=='STANDBY'

def test_readonly_telemetry_units_and_gps_bootstrap():
    from types import SimpleNamespace
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'edge'))
    from telemetry_agent import normalize
    from pymavlink import mavutil
    m={'GLOBAL_POSITION_INT':SimpleNamespace(lat=165000000,lon=806000000,relative_alt=45000,hdg=12000,vx=500,vy=0),
       'HEARTBEAT':mavutil.mavlink.MAVLink_heartbeat_message(2,3,129,3,4,3),
       'SYS_STATUS':SimpleNamespace(battery_remaining=90,voltage_battery=24200),
       'GPS_RAW_INT':SimpleNamespace(fix_type=0,satellites_visible=0)}
    assert normalize(m,'d1') is None
    m['GPS_RAW_INT']=SimpleNamespace(fix_type=3,satellites_visible=18)
    p=normalize(m,'d1');assert p['altitude_m']==45 and p['speed_mps']==5 and p['voltage_v']==24.2 and p['lat']==16.5
