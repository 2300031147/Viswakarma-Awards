"""Disposable UI fixture. No MQTT, FC connection or hardware dispatch."""
import sys
sys.path[:0]=['/app','/app/backend']
from server import create_app
app,sio,control=create_app('/tmp/centred-ui.db',mode='monitor')
hardware=app.extensions['hardware_flight']
agents={f'fixture-{i}':{'name':f'Drone {i+1}','online':True,'fc_connected':True,'agent_update_status':'current' if i==0 else 'update-required','armed':False,'indoor_bench':False,'mode':'STABILIZE','phase':'connected','actions':['indoor-mode','outdoor-mode','bench-arm-test','arm','disarm','set-mode'],'bench_blockers':[],'rc':{'fresh':True,'receiver_healthy':True,'channels_pwm':[1500,1500,1501,1500]}} for i in range(2)}
last=None
hardware.snapshot=lambda:{'enabled':True,'agents':agents,'checks':[],'phase':'idle','last_action':last}
def action(name,target,clear,details):
    global last
    assert name in ['indoor-mode','outdoor-mode'],'Only fixture profile controls allowed'
    for agent in agents.values():
        agent['indoor_bench']=name=='indoor-mode'
        agent['bench_rc_profile']=details.get('bench_rc_profile','low-throttle')
        agent['mode']='ALT_HOLD' if agent['indoor_bench'] and agent['bench_rc_profile']=='spring-centred' else 'STABILIZE'
    last={'action':name,'request_id':name,'status':'finished','targets':list(agents),'results':{i:{'ok':True} for i in agents}}
    sio.emit('state',control.snapshot())
    return {'request_id':name,'targets':list(agents),'accepted':True}
hardware.action=action
@app.post('/fixture/expire')
def expire():
    agents.clear();sio.emit('state',control.snapshot());return {'expired':True}
sio.run(app,host='0.0.0.0',port=5056,allow_unsafe_werkzeug=True,use_reloader=False)
