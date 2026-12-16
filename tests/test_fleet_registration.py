from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import sys
import uuid
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend'),str(Path(__file__).resolve().parents[1]/'edge')]
from fleet_registry import FleetRegistry,enrollment_app,start_enrollment
from storage import Store
from hardware_flight import HardwareFlight
from mission_control import MissionControl
from device_profile import load_device,resolve_identity
from scripts.prepare_fleet import prepare
from shared.flight_protocol import envelope


def registry(tmp_path):
    path=tmp_path/'keys.json';path.write_text('{}')
    return FleetRegistry(Store(str(tmp_path/'fleet.db')),path,{})


def test_join_order_reconnect_and_restart(tmp_path):
    r=registry(tmp_path);one,two=uuid.uuid4().hex,uuid.uuid4().hex;k1,k2=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
    assert r.register(one,k1)['drone_id']=='drone-1'
    assert r.register(two,k2)['drone_id']=='drone-2'
    assert r.register(one,k1)['name']=='Drone 1'
    restarted=FleetRegistry(Store(str(tmp_path/'fleet.db')),tmp_path/'keys.json',json.loads((tmp_path/'keys.json').read_text()))
    assert restarted.register(two,k2)['join_order']==2
    assert restarted.register(uuid.uuid4().hex,secrets.token_urlsafe(32))['drone_id']=='drone-3'
    assert len(restarted.members())==3
    with pytest.raises(ValueError):restarted.register(one,secrets.token_urlsafe(32))
    assert 'key' not in json.dumps(restarted.members())


def test_100_concurrent_joins_have_unique_monotonic_ids(tmp_path):
    r=registry(tmp_path)
    def join(_):return r.register(uuid.uuid4().hex,secrets.token_urlsafe(32))
    with ThreadPoolExecutor(max_workers=16) as pool:records=list(pool.map(join,range(100)))
    assert sorted(x['join_order'] for x in records)==list(range(1,101))
    assert len({x['drone_id'] for x in records})==100
    assert (tmp_path/'keys.json').stat().st_mode&0o777==0o600


def test_credentials_do_not_create_phantom_fleet_entries(tmp_path):
    path=tmp_path/'keys.json';path.write_text(json.dumps({'old-a':'k'*42,'old-b':'j'*42}))
    h=HardwareFlight(MissionControl(Store(':memory:'),mode='monitor'),True,str(path))
    assert h.snapshot()['agents']=={}
    h.registry.observe('old-b');h.registry.observe('old-a')
    assert h.snapshot()['agents']['old-b']['registered_name']=='Drone 1'
    assert h.snapshot()['agents']['old-b']['name']=='Drone 1 · offline'
    assert h.snapshot()['agents']['old-a']['registered_name']=='Drone 2'
    assert h.snapshot()['agents']['old-a']['fleet_number'] is None


def test_newly_enrolled_device_key_is_used_by_live_controller(tmp_path):
    path=tmp_path/'keys.json';path.write_text('{}')
    h=HardwareFlight(MissionControl(Store(':memory:'),mode='monitor'),True,str(path))
    key=secrets.token_urlsafe(32);member=h.registry.register(uuid.uuid4().hex,key)
    packet=envelope(member['drone_id'],'status',{'ready':False,'fc_connected':True},key,session='fresh-session')
    msg=type('Message',(),{'retain':False,'topic':f'apex/flight/{member["drone_id"]}/status','payload':json.dumps(packet).encode()})()
    h.message(None,None,msg)
    assert h.snapshot()['agents']['drone-1']['online']
    assert h.snapshot()['agents']['drone-1']['name']=='Drone 1'
    bad={**packet,'drone_id':'drone-2'};msg.topic='apex/flight/drone-2/status';msg.payload=json.dumps(bad).encode();h.message(None,None,msg)
    assert len(h.registry.members())==1


def test_legacy_upgrade_preserves_id_key_order_and_saved_registry(tmp_path):
    r=registry(tmp_path);key=secrets.token_urlsafe(32)
    r.keys['scout-1']=key
    (tmp_path/'keys.json').write_text(json.dumps(r.keys))
    legacy=r.observe('scout-1');device=uuid.uuid4().hex
    upgraded=r.register(device,key)
    assert upgraded=={**legacy,'device_id':device}
    assert len(r.members())==1 and r.next_number==2
    restarted=FleetRegistry(Store(str(tmp_path/'fleet.db')),tmp_path/'keys.json',json.loads((tmp_path/'keys.json').read_text()))
    assert restarted.register(device,key)==upgraded
    assert restarted.observe('scout-1')==upgraded
    with pytest.raises(ValueError):restarted.register(device,secrets.token_urlsafe(32))
    assert restarted.register(uuid.uuid4().hex,secrets.token_urlsafe(32))['drone_id']=='drone-2'


def test_enrollment_token_alone_cannot_adopt_a_legacy_identity(tmp_path):
    r=registry(tmp_path);r.keys['scout-1']=secrets.token_urlsafe(32)
    r.observe('scout-1')
    new=r.register(uuid.uuid4().hex,secrets.token_urlsafe(32))
    assert new['drone_id']=='drone-2'
    assert r.by_drone['scout-1']['device_id']=='legacy:scout-1'


def test_identity_is_stable_and_clone_gets_a_different_uuid(tmp_path):
    path=tmp_path/'identity.json';one=load_device(path,'host-one')
    assert load_device(path,'host-one')==one
    two=load_device(path,'host-two')
    assert one['device_id']!=two['device_id'] and one['key']!=two['key']


def test_enrollment_requires_auth_and_rejects_id_takeover(tmp_path):
    r=registry(tmp_path);token=secrets.token_urlsafe(32);web=enrollment_app(r,token).test_client()
    device=uuid.uuid4().hex;key=secrets.token_urlsafe(32);body={'device_id':device,'key':key}
    assert web.post('/register',json=body).status_code==401
    headers={'Authorization':'Bearer '+token}
    assert web.post('/register',json=body,headers=headers).json['drone_id']=='drone-1'
    assert web.post('/register',json={**body,'key':secrets.token_urlsafe(32)},headers=headers).status_code==409
    assert len(r.members())==1


def test_real_tls_enrollment_and_three_services_share_one_identity(tmp_path,monkeypatch):
    # Containers have no Pi serial or persistent host machine-id. Keep real TLS
    # and inter-service locking, while supplying this test's stable host identity.
    monkeypatch.setattr('device_profile.fingerprint',lambda:'enrollment-test-host')
    folder,_=prepare('127.0.0.1',0,runtime=tmp_path/'tls')
    r=registry(tmp_path);server=start_enrollment(r,folder/'join-token','127.0.0.1',0,folder/'server.crt',folder/'server.key')
    profile={'url':f'https://127.0.0.1:{server.server_port}/register','token':(folder/'join-token').read_text(),'ca_file':str(folder/'server.crt')}
    path=tmp_path/'profile.json';path.write_text(json.dumps(profile))
    monkeypatch.setenv('APEX_FLEET_PROFILE',str(path));monkeypatch.setenv('APEX_DEVICE_STATE',str(tmp_path/'device.json'))
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:records=list(pool.map(lambda _:resolve_identity(),range(3)))
        assert {x['drone_id'] for x in records}=={'drone-1'}
        assert len(r.members())==1
    finally:server.shutdown();server.server_close()
