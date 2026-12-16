"""Isolated UI fixture; no FC, MQTT or parameter writes."""
import sys,time
sys.path[:0]=['/app','/app/backend']
from server import create_app
app,sio,c=create_app('/tmp/scoped-ui.db',mode='monitor');h=c.hardware
agents={'fixture-only':{'name':'Drone 1','registered_name':'Drone 1','online':True,'fc_connected':True,'connected_at':time.time(),'received_at':time.time(),'armed':False,'indoor_bench':False,'mode':'STABILIZE','phase':'connected','actions':['indoor-mode','outdoor-mode','bench-arm','disarm'],'bench_blockers':[]}}
last=None
h.snapshot=lambda:{'enabled':True,'agents':agents,'last_action':last,'checks':[],'phase':'idle'}
def action(name,target,clear,details):
    global last
    assert name in ['indoor-mode','outdoor-mode','bench-arm','disarm']
    a=agents['fixture-only']
    if name=='indoor-mode':
        assert details['bench_rc_profile']=='gps-rc-bench' and details['props_removed'] is True
        a.update(indoor_bench=True,bench_compass_override=details.get('compass_override',False),bench_rc_profile='gps-rc-bench',mode='ALT_HOLD',bench_restore_pending=True)
    if name=='outdoor-mode':a.update(indoor_bench=False,bench_restore_pending=False)
    if name=='bench-arm':a.update(armed=True,bench_active=True,bench_blockers=['Bench test requires disarmed ALT_HOLD'])
    if name=='disarm':a.update(armed=False,bench_active=False,bench_blockers=[])
    last={'action':name,'request_id':name,'status':'finished','targets':['fixture-only'],'results':{'fixture-only':{'ok':True}}}
    sio.emit('state',c.snapshot())
    return {'accepted':True,'request_id':name,'targets':['fixture-only']}
h.action=action
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
