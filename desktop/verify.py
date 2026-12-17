from pathlib import Path
import tempfile,os,time,threading,sys,json,subprocess
import main
from paho.mqtt import client as mqtt
root=Path(tempfile.mkdtemp())
runtime=main.main(root,'127.0.0.1',True)
c=runtime.control
for _ in range(60):
    if runtime.station:break
    time.sleep(.1)
assert runtime.station, runtime.error
main.export(root,runtime.station)
if runtime.station:
    path=root/'Aerovhyn'
    sys.path.insert(0,str(path/'edge'))
    import device_profile
    os.environ.update(APEX_DEVICE_STATE=str(root/'id.json'),APEX_FLEET_PROFILE=str(path/'aerovhyn-kit.json'))
    d=device_profile.resolve_identity()
    runtime.station.pairing(True)
    assert device_profile.resolve_identity()==d
    os.environ['APEX_DEVICE_STATE']=str(root/'other.json')
    try:device_profile.resolve_identity()
    except device_profile.requests.HTTPError as e:assert e.response.status_code==401
    else:raise AssertionError('revocation failed')
    import shared.flight_protocol as protocol
    m=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='apex-flight-'+d['drone_id'])
    m.username_pw_set(d['drone_id'],os.environ['MQTT_PASSWORD'])
    m.connect('127.0.0.1',11883);m.loop_start()
    for i in range(30):
        time.sleep(.15)
        if m.is_connected() and c.hardware.link_diagnostics['connected']:
            packet=protocol.envelope(d['drone_id'],'status',{'fc_connected':True,'armed':False,'landed_state':1,'phase':'connected'},d['key'],session='test-session')
            m.publish('apex/flight/'+d['drone_id']+'/status',json.dumps(packet))
            time.sleep(.2)
            if c.snapshot()['connected_drone_count']==1:break
    assert c.snapshot()['connected_drone_count']==1
    print('USB export, certificate, registration, cached reconnect, revocation, signed MQTT status passed')
    api=app=runtime.app.test_client()
    info=api.get('/api/desktop/devices')
    assert info.status_code==200 and d['key'] not in info.text
    row=info.json['devices'][0]
    assert row['address']=='127.0.0.1' and row['online'] and not row['reason'],row
    key=d['drone_id']
    url='/api/desktop/devices/'+key
    assert api.post(url,json={'action':'inspect'}).status_code==400  # not a tailnet peer
    assert api.post(url,json={'action':'revoke','confirm':'wrong'}).status_code==400
    c.hardware.states[key]['armed']=True
    assert api.post(url,json={'action':'revoke','confirm':key}).status_code==400
    c.hardware.states[key]['armed']=False
    assert api.post(url,json={'action':'revoke','confirm':key}).status_code==200
    assert key not in json.loads((root/'keys.json').read_text())
    assert api.get('/api/desktop/devices').json['devices'][0]['revoked']
    time.sleep(.5)
    assert not m.is_connected()
    print('Device list, session IP, credential redaction, maintenance gate and revocation passed')
    m.disconnect();m.loop_stop()
