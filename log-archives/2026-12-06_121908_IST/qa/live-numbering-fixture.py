"""Isolated connection-label fixture; no MQTT or physical commands."""
import sys,time
sys.path[:0]=['/app','/app/backend']
from server import create_app
app,sio,c=create_app('/tmp/labels.db',mode='monitor');h=c.hardware
for key in ['old-pi-a','old-pi-b','phone-permanent-3']:
    h.keys[key]='k'*43;h.registry.observe(key)
h.states['phone-permanent-3']={'received_at':time.time(),'connected_at':time.time(),'fc_connected':True,'armed':False,'mode':'STABILIZE','actions':[]}
def loop():
    while True:
        h.states['phone-permanent-3']['received_at']=time.time()
        sio.emit('state',c.snapshot());sio.sleep(1)
sio.start_background_task(loop)
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
