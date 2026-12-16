"""Isolated UI contract fixture. No MQTT client, FC, enrollment or physical dispatch."""
import json,os,sys,time
from pathlib import Path
sys.path[:0]=['/app','/app/backend']
from flask import request,jsonify
from server import create_app
from shared.flight_protocol import envelope
keys={f'fixture-uid-{n:03}':'fixture-key-'+str(n).zfill(40) for n in range(100)}
Path('/tmp/parity-keys.json').write_text(json.dumps(keys))
os.environ.update(APEX_FLIGHT_CONTROL='1',APEX_FLIGHT_KEYS='/tmp/parity-keys.json')
app,sio,c=create_app('/tmp/parity.db',mode='monitor',start_background=False)
h=c.hardware
live=set()
ACTIONS=['upload','start-search','hold','resume','rtl','land','arm','disarm','takeoff','prepare-takeoff','set-mode','servo-open','servo-close','rc-test','rc-release','clear-mission','indoor-mode','outdoor-mode','bench-arm']

def configure(count=3,no_fc=(),expire=(),indoor=False):
    global live
    now=time.time();live=set(list(keys)[:count])
    for i,key in enumerate(list(keys)[:count]):
        packet=envelope(key,'status',dict(indoor_bench=indoor,ready=key not in no_fc,fc_connected=key not in no_fc,armed=False,mode='GUIDED',battery_pct=90,voltage_v=12.3,gps_sats=18,gps_fix=3,roll_deg=4,pitch_deg=-2,heading_deg=90,altitude_m=0,speed_mps=0,actions=ACTIONS,servo_configured=True,bench_blockers=[],agent_build=h.expected_agent_build,navigation={'valid':True,'lat':16.505+i*.00002,'lon':80.645+i*.00002,'altitude_msl_m':100}),keys[key],session='fixture-session')
        msg=type('Message',(),dict(retain=False,topic=f'apex/flight/{key}/status',payload=json.dumps(packet).encode()))()
        h.message(None,None,msg)
    for key in set(h.states)-live:h.states[key]['received_at']=now-20
    for key in expire:
        live.discard(key)
        if key in h.states:h.states[key]['received_at']=now-601
    return c.snapshot()

@app.before_request
def fixture_only():
    if request.method=='POST' and request.path.startswith('/api/hardware/'):
        return jsonify(error='UI fixture: physical dispatch is disabled'),403
    now=time.time()
    for key in live:h.states[key]['received_at']=now

@app.post('/_qa/fleet')
def change():
    d=request.get_json();state=configure(**d);sio.emit('state',state);return jsonify(state)

configure()
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
