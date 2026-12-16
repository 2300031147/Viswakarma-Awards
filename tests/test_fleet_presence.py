"""Live fleet expiry must not delete identities, evidence or mission history."""
import json
from pathlib import Path
import sys
import subprocess
import time
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend')]
from server import create_app
from shared.flight_protocol import envelope

KEY='presence-fixture-key-with-at-least-forty-characters'

def test_server_imports_with_only_backend_script_directory_on_path(tmp_path):
    backend=Path(__file__).resolve().parents[1]/'backend'
    code=f'import sys;sys.path.insert(0,{str(backend)!r});import server;assert server.ROOT.is_dir()'
    result=subprocess.run([sys.executable,'-I','-c',code],cwd=tmp_path,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr

def setup(tmp_path,monkeypatch):
    keys=tmp_path/'keys.json';keys.write_text(json.dumps({'unit':KEY}))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(keys))
    app,_,control=create_app(str(tmp_path/'monitor.db'),mode='monitor')
    hw=app.extensions['hardware_flight'];clock=[time.time()];control.clock=lambda:clock[0]
    monkeypatch.setattr('hardware_flight.time.time',lambda:clock[0])
    return app,control,hw,clock

def status(hw,**extra):
    p=envelope('unit','status',{'fc_connected':True,'ready':True,**extra},KEY,session='fixture')
    message=type('Message',(),{'retain':False,'topic':'apex/flight/unit/status','payload':json.dumps(p).encode()})()
    hw.message(None,None,message)

def test_signed_presence_expires_after_ten_minutes_and_reconnect_keeps_id(tmp_path,monkeypatch):
    app,c,h,clock=setup(tmp_path,monkeypatch);status(h,agent_build=h.expected_agent_build)
    member=h.registry.metadata('unit')
    assert app.test_client().get('/api/state').json['connected_drone_count']==1
    clock[0]+=6
    a=h.snapshot()['agents']['unit'];assert not a['online'] and not a['ready'] and a['agent_update_status']=='offline-unverified'
    clock[0]+=594
    assert 'unit' in h.snapshot()['agents']
    clock[0]+=.01
    assert app.test_client().get('/api/state').json['hardware']['agents']=={}
    assert h.registry.metadata('unit')==member and 'unit' in h.keys
    status(h)
    assert h.snapshot()['agents']['unit']['online'] and h.registry.metadata('unit')==member
    assert h.snapshot()['agents']['unit']['agent_update_status']=='update-required'
    status(h,agent_build=h.expected_agent_build)
    assert h.snapshot()['agents']['unit']['agent_update_status']=='current'

def test_old_registry_is_not_resurrected_by_gcs_restart(tmp_path,monkeypatch):
    _,c,h,clock=setup(tmp_path,monkeypatch);status(h)
    clock[0]+=601
    app,_,restarted=create_app(str(tmp_path/'monitor.db'),mode='monitor')
    assert app.test_client().get('/api/state').json['hardware']['agents']=={}
    assert restarted.hardware.registry.metadata('unit')['name']=='Drone 1'

def test_raw_telemetry_expires_from_maps_and_lists_but_is_saved(tmp_path,monkeypatch):
    app,c,h,clock=setup(tmp_path,monkeypatch)
    def telemetry(source='mqtt'):
        return c.ingest_telemetry({'drone_id':'unit','lat':16.5,'lon':80.6,'timestamp':clock[0],'seq':int(clock[0]*100)},source)
    telemetry()
    assert len(c.snapshot()['drones'])==1
    clock[0]+=600;assert len(c.snapshot()['drones'])==1
    clock[0]+=.01;assert c.snapshot()['drones']==[]
    assert 'unit' in c.drones and c.store.all('drones')
    telemetry('radio');assert c.snapshot()['drones'][0]['online']
    clock[0]+=601
    status(h,agent_build=h.expected_agent_build)
    # A live signed companion without a new GPS fix still belongs to the fleet.
    assert len(c.snapshot()['drones'])==1 and 'unit' in c.snapshot()['hardware']['agents']


def test_map_position_requires_fresh_usable_telemetry_even_with_live_companion(tmp_path,monkeypatch):
    app,c,h,clock=setup(tmp_path,monkeypatch)
    c.ingest_telemetry({'drone_id':'unit','lat':16.5,'lon':80.6,'timestamp':clock[0],'gps_fix':3})
    assert c.snapshot()['drones'][0]['map_position_valid'] is True
    clock[0]+=6;status(h)
    d=c.snapshot()['drones'][0]
    assert not d['map_position_valid'] and 'unit' in c.snapshot()['hardware']['agents']
    c.ingest_telemetry({'drone_id':'unit','lat':16.6,'lon':80.7,'timestamp':clock[0],'gps_fix':1})
    assert not c.snapshot()['drones'][0]['map_position_valid']
    c.ingest_telemetry({'drone_id':'unit','lat':16.6,'lon':80.7,'timestamp':clock[0],'gps_fix':3})
    assert c.snapshot()['drones'][0]['map_position_valid']
