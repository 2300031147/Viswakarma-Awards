import base64
import json
from pathlib import Path
import sys
import time
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend')]
from server import create_app

JPEG=base64.b64encode(b'\xff\xd8camera-fixture\xff\xd9').decode()

def setup(tmp_path,monkeypatch,count=3):
    keys=tmp_path/'keys.json';keys.write_text(json.dumps({f'unit-{i}':'k'*43 for i in range(count)}))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(keys));monkeypatch.setenv('APEX_INGEST_TOKEN','camera-fixture-token')
    app,_,control=create_app(str(tmp_path/'cameras.db'),mode='monitor');hw=app.extensions['hardware_flight']
    for key in hw.keys:hw.registry.observe(key)
    return app,app.test_client(),control,hw

def upload(client,drone='unit-0',sensor='rgb',**extra):
    return client.post('/api/ingest',json={'type':'frame','drone_id':drone,'sensor':sensor,'timestamp':time.time(),'jpeg_base64':JPEG,**extra},headers={'Authorization':'Bearer camera-fixture-token'})

@pytest.mark.parametrize('count',[1,3,17])
def test_camera_inventory_includes_both_sensors_for_every_recent_drone(tmp_path,monkeypatch,count):
    app,web,c,hw=setup(tmp_path,monkeypatch,count)
    response=web.get('/api/cameras');data=response.json
    assert response.status_code==200 and len(data['feeds'])==count*2 and data['connected_count']==0
    assert all(f['status']=='unavailable' and f['inference_enabled'] is None for f in data['feeds'])
    assert 'jpeg_base64' not in response.text and 'bytes' not in response.text
    assert response.headers['Cache-Control']=='no-store'

def test_registered_camera_works_without_gps_telemetry_and_reports_inference(tmp_path,monkeypatch):
    _,web,c,hw=setup(tmp_path,monkeypatch)
    assert not c.drones
    assert upload(web,inference_enabled=True,model_name='person.pt').status_code==200
    data=web.get('/api/cameras').json;feed=next(f for f in data['feeds'] if f['drone_id']=='unit-0' and f['sensor']=='rgb')
    assert data['connected_count']==1 and feed['inference_enabled'] is True and feed['model_name']=='person.pt'
    assert feed['status']=='connected' and web.get('/api/drones/unit-0/frame').mimetype=='image/jpeg'
    assert upload(web,sensor='thermal',inference_enabled=False).status_code==200
    assert web.get('/api/cameras').json['connected_count']==2
    assert upload(web,drone='unknown').status_code==400
    assert upload(web,inference_enabled='true').status_code==400
    assert web.get('/api/drones/unit-0/frame?sensor=unknown').status_code==400

def test_camera_freshness_uses_capture_time_and_does_not_replay_older_frame(tmp_path,monkeypatch):
    _,web,c,hw=setup(tmp_path,monkeypatch)
    now=time.time();monkeypatch.setattr('server.time.time',lambda:now)
    assert upload(web,timestamp=now-4,inference_enabled=True).status_code==200
    assert upload(web,timestamp=now-4.5).json['reason']=='out_of_order'
    monkeypatch.setattr('server.time.time',lambda:now+2)
    assert web.get('/api/drones/unit-0/frame').status_code==404
    rgb=next(f for f in web.get('/api/cameras').json['feeds'] if f['drone_id']=='unit-0' and f['sensor']=='rgb')
    assert rgb['status']=='stale' and rgb['inference_enabled'] is None

def test_camera_only_drone_disappears_after_ten_minutes(tmp_path,monkeypatch):
    _,web,c,hw=setup(tmp_path,monkeypatch,count=1);now=time.time()
    assert upload(web).status_code==200
    monkeypatch.setattr('server.time.time',lambda:now+601);c.clock=lambda:now+601
    assert web.get('/api/cameras').json['feeds']==[]
    assert hw.registry.metadata('unit-0')

def test_camera_ingest_remains_authenticated_and_simulation_does_not_fake_images(tmp_path,monkeypatch):
    _,web,_,_=setup(tmp_path,monkeypatch)
    assert web.post('/api/ingest',json={'type':'frame'}).status_code==401
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','0')
    app,_,_=create_app(str(tmp_path/'simulation.db'),mode='simulation')
    data=app.test_client().get('/api/cameras').json
    assert data['simulation'] and data['connected_count']==0 and len(data['feeds'])==6
