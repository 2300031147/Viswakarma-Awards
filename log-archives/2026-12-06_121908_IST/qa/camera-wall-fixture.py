"""Isolated camera-wall QA: recorded JPEG fixture, no physical connections."""
import base64
import sys
import time
from pathlib import Path
sys.path[:0]=['/app','/app/backend']
from server import create_app
app,sio,c=create_app('/tmp/camera-wall-qa.db',mode='monitor')
hw=app.extensions['hardware_flight']
for i in range(3):
    key=f'camera-fixture-{i}';hw.keys[key]='k'*43;hw.registry.observe(key)
jpeg=base64.b64encode(Path('/test/frame.jpg').read_bytes()).decode()
flags={'stale':False}
@app.before_request
def update_fixture_frames():
    for drone,sensor,enabled in [('camera-fixture-0','rgb',True),('camera-fixture-1','thermal',False)]:
        if not flags['stale']:
            app.extensions['ingest']({'type':'frame','drone_id':drone,'sensor':sensor,'timestamp':time.time(),'jpeg_base64':jpeg,'inference_enabled':enabled,'model_name':'fixture-person.pt' if enabled else ''},'mqtt')
@app.post('/fixture/stale')
def stale():
    flags['stale']=True
    for frame in c.frames.values():frame['received_at']=time.time()-10;frame['captured_at']=time.time()-10
    return {'stale':True}
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
