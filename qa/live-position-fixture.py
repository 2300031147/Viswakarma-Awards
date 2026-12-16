"""Local map freshness fixture. No FC, MQTT or flight commands."""
import sys,time
sys.path[:0]=['/app','/app/backend']
from server import create_app
app,sio,c=create_app('/tmp/map-freshness.db',mode='monitor');h=c.hardware
h.keys['fixture-unit']='k'*43;h.registry.observe('fixture-unit')
flags={'stale':False,'lat':16.5,'lon':80.6}
def update():
    now=time.time()
    h.states['fixture-unit']={'received_at':now,'connected_at':1,'fc_connected':True,'armed':False,'mode':'STABILIZE','ready':False,'bench_restore_pending':True,'bench_recovery_error':'Saved bench record belongs to another FC','navigation':{'valid':not flags['stale']}}
    if not flags['stale']:c.ingest_telemetry({'drone_id':'fixture-unit','timestamp':now,'lat':flags['lat'],'lon':flags['lon'],'gps_fix':3})
@app.before_request
def fresh():update()
@app.post('/fixture/move')
def move():
    flags.update(lat=16.501,lon=80.601);update();sio.emit('state',c.snapshot());return {'moved':True}
@app.post('/fixture/stale')
def stale():
    flags['stale']=True
    d=c.drones['fixture-unit'];d['last_capture']=time.time()-60
    for link in d['links'].values():link['last_received']=time.time()-60
    update();sio.emit('state',c.snapshot());return {'stale':True}
update();sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
