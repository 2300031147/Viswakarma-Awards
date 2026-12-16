"""Grounded simulation for start → search → RTL → landed/disarmed UI contracts."""
import sys,time
sys.path[:0]=['/app','/app/backend']
from flask import request,jsonify
from server import create_app
app,sio,c=create_app('/tmp/parity-simulation.db',mode='simulation',start_background=False)
c.active_id=None;c.missions.clear()
clock=[time.time()];c.clock=lambda:clock[0]
for d in c.drones.values():
    d['telemetry'].update(armed=False,altitude_m=0,mode='STANDBY')
    d['mission_state']='ready'
@app.before_request
def fresh():
    for d in c.drones.values():
        d['last_capture']=c.clock()
        for link in d['links'].values():link['last_received']=c.clock()
@app.post('/_qa/complete')
def complete():
    for _ in range(6000):
        clock[0]+=1;c.tick()
        if c.active_id is None:break
    s=c.snapshot();sio.emit('state',s);return jsonify(s)
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
