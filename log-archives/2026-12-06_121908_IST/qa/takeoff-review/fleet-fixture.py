"""Isolated simulated ground fleet for UI checks. No FC/network actuation."""
import sys,time
sys.path[:0]=['/app','/app/backend']
from server import create_app
app,sio,c=create_app('/tmp/fleet-ui.db',mode='simulation')
c.active_id=None
for d in c.drones.values():
    d['telemetry'].update(armed=False,altitude_m=0,mode='STANDBY')
    d['mission_state']='ready'
@app.before_request
def fresh():
    for d in c.drones.values():
        d['last_capture']=c.clock()
        for link in d['links'].values():link['last_received']=c.clock()
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
