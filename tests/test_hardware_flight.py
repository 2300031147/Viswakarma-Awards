import copy
import json
from pathlib import Path
import sys
import time
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend')]
from shared.flight_protocol import envelope,verify
from server import create_app
from hardware_flight import CHECKS

KEY='a-reviewed-test-key-with-at-least-32-characters'

def test_flight_signature_expiry_and_destination():
    p=envelope('test','command',{'action':'launch'},KEY)
    assert verify(p,KEY,'test','command')==p
    for mutation in [{'drone_id':'other'},{'payload':{'action':'land'}},{'expires_at':0}]:
        with pytest.raises(ValueError):verify({**p,**mutation},KEY,'test','command')
    with pytest.raises(ValueError):verify(p,KEY,'test','command',now=p['expires_at']+1)

def test_hardware_is_opt_in_and_cross_origin_rejected(tmp_path,monkeypatch):
    monkeypatch.delenv('APEX_FLIGHT_CONTROL',raising=False)
    app,_,_=create_app(str(tmp_path/'test.db'),mode='monitor');web=app.test_client()
    assert not web.get('/api/health').json['hardware_commands_enabled']
    assert web.post('/api/hardware/prepare',json={'mission_id':'x','checks':CHECKS}).status_code==400
    assert web.post('/api/hardware/action',json={'action':'rtl'},headers={'Origin':'https://untrusted.example'}).status_code==400

def test_unsigned_or_wrong_session_receipt_cannot_ack(tmp_path,monkeypatch):
    p=tmp_path/'keys.json';p.write_text(json.dumps({'test':KEY}))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(p))
    app,_,_=create_app(str(tmp_path/'test.db'),mode='monitor');h=app.extensions['hardware_flight']
    class Message:retain=False;topic='apex/flight/test/status'
    msg=Message();msg.payload=json.dumps({'drone_id':'test','kind':'status','payload':{'ready':True}}).encode();h.message(None,None,msg)
    assert not h.states
    msg.payload=json.dumps(envelope('test','status',{'ready':True},KEY,session='fresh')).encode();h.message(None,None,msg)
    assert h.states['test']['ready']
    assert 'session' not in h.snapshot()['agents']['test']
    h.states['test']['fc_connected']=True
    assert app.test_client().get('/api/state').json['connected_drone_count']==1
    h.states['test']['received_at']=time.time()-6
    assert app.test_client().get('/api/state').json['connected_drone_count']==0
    with pytest.raises(ValueError):h.action('land','ALL',False)

def test_unprepared_or_stale_agent_cannot_launch(tmp_path,monkeypatch):
    p=tmp_path/'keys.json';p.write_text(json.dumps({'test':KEY}))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(p))
    app,_,control=create_app(str(tmp_path/'test.db'),mode='monitor');h=app.extensions['hardware_flight']
    control.missions['m']={'id':'m','environment':'monitor','end_action':'RTL','assignments':[{'drone_id':'test'}]}
    with pytest.raises(ValueError):h.launch('m','LAUNCH m')
    with pytest.raises(ValueError):h.prepare('m',CHECKS)
    assert h.phase=='idle'
