import json
from pathlib import Path
import sys
import time
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend')]
from server import create_app
from shared.flight_protocol import envelope

@pytest.mark.parametrize('count',[1,3,17,100])
def test_live_numbers_are_contiguous_and_do_not_change_command_identities(tmp_path,monkeypatch,count):
    keys={f'unit-{i}':str(i).zfill(43) for i in range(count+2)}
    path=tmp_path/'keys.json';path.write_text(json.dumps(keys))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(path))
    app,_,c=create_app(str(tmp_path/'live.db'),mode='monitor');h=app.extensions['hardware_flight']
    clock=[time.time()];monkeypatch.setattr('hardware_flight.time.time',lambda:clock[0]);c.clock=lambda:clock[0]
    for key in keys:h.registry.observe(key)
    identities=h.registry.members()
    def status(key,connected=True,session='one'):
        p=envelope(key,'status',{'ready':True,'fc_connected':connected,'connected_at':-999999},keys[key],session=session)
        msg=type('Message',(),{'retain':False,'topic':f'apex/flight/{key}/status','payload':json.dumps(p).encode()})()
        h.message(None,None,msg)
    active=list(keys)[2:][::-1]
    for key in active:
        status(key);clock[0]+=.01
    snap=c.snapshot();agents=snap['hardware']['agents']
    assert snap['connected_drone_count']==count
    assert [agents[k]['name'] for k in active]==[f'Drone {i+1}' for i in range(count)]
    assert all(agents[k]['connected_at']>0 for k in active)
    assert [agents[k]['fleet_number'] for k in active]==list(range(1,count+1))
    assert agents['unit-0']['fleet_number'] is None
    assert h.registry.members()==identities and h.keys==keys
    for key in active:status(key)
    assert [h.snapshot()['agents'][k]['name'] for k in active]==[f'Drone {i+1}' for i in range(count)]
    first=active.pop(0);status(first,connected=False)
    assert [h.snapshot()['agents'][k]['name'] for k in active]==[f'Drone {i+1}' for i in range(count-1)]
    status(first,session='two')
    assert h.snapshot()['agents'][first]['fleet_number']==count
    assert h.registry.members()==identities


def test_numbering_matches_telemetry_cameras_and_control_and_restarts(tmp_path,monkeypatch):
    keys={k:'k'*42+k for k in ['old','new']};path=tmp_path/'keys.json';path.write_text(json.dumps(keys))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(path))
    app,_,c=create_app(str(tmp_path/'live.db'),mode='monitor');h=c.hardware;now=time.time()
    for key in keys:h.registry.observe(key)
    h.states['new']={'received_at':now,'fc_connected':True,'connected_at':now}
    c.ingest_telemetry({'drone_id':'new','timestamp':now,'lat':16.5,'lon':80.6})
    snapshot=app.test_client().get('/api/state').json
    assert snapshot['drones'][0]['name']==snapshot['hardware']['agents']['new']['name']=='Drone 1'
    feeds=app.test_client().get('/api/cameras').json['feeds']
    assert all(f['drone_name']=='Drone 1' for f in feeds if f['drone_id']=='new')
    assert h.registry.metadata('new')['name']=='Drone 2'
    _,_,restarted=create_app(str(tmp_path/'live.db'),mode='monitor')
    restarted.hardware.states['new']={'received_at':now,'fc_connected':True,'connected_at':now}
    assert restarted.snapshot()['hardware']['agents']['new']['name']=='Drone 1'
