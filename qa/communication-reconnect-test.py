"""Three companion MQTT clients, local isolated broker restart, no FC/USB access."""
import asyncio,json,sys,time,tempfile,threading,queue
from pathlib import Path
sys.path[:0]=['/app','/app/backend','/app/edge']
import paho.mqtt.client as mqtt
from amqtt.broker import Broker
from flight_agent import FlightAgent
from server import create_app

async def main():
 root=Path(tempfile.mkdtemp());_,_,control=create_app(str(root/'state.db'),mode='monitor');h=control.hardware
 config={'listeners':{'default':{'type':'tcp','bind':'127.0.0.1:18889'}},'sys_interval':0,'plugins':{'amqtt.plugins.authentication.AnonymousAuthPlugin':{'allow_anonymous':True}}}
 broker=Broker(config);await broker.start();agents=[]
 h.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='isolated-gcs');h.client.on_connect=h.connected;h.client.on_disconnect=h.disconnected;h.client.on_message=h.message;h.client.reconnect_delay_set(1,2);h.client.connect_async('127.0.0.1',18889,5);h.client.loop_start()
 for i in range(3):
  a=FlightAgent.__new__(FlightAgent);a.id=f'isolated-{i}';a.key=str(i)*43;a.session='isolated-session';h.keys[a.id]=a.key
  a.link_diagnostics={'connected':False,'connect_count':0,'disconnect_count':0,'rejected_messages':0,'last_error':''}
  a.used=[];a.replay_path=root/(a.id+'.json');a.queue=queue.Queue(maxsize=20);a.interrupt=threading.Event();a.last_gcs=0;a.last_keepalive_issued=float('-inf')
  a.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='companion-'+a.id);a.client.on_connect=a.mqtt_connected;a.client.on_disconnect=a.mqtt_disconnected;a.client.on_message=a.incoming;a.client.reconnect_delay_set(1,2);a.client.connect_async('127.0.0.1',18889,5);a.client.loop_start();agents.append(a)
 async def wait_ready(reconnected=False):
  until=time.monotonic()+15
  while time.monotonic()<until:
   for a in agents:a.publish('status',{'fc_connected':False,'armed':False,'ready':False})
   h.keepalive_once();await asyncio.sleep(.2)
   if len(h.states)==3 and all(time.monotonic()-a.last_gcs<2 for a in agents) and (not reconnected or all(a.link_diagnostics['connect_count']>=2 for a in agents)):return
  raise AssertionError('Bidirectional signed status/keepalive recovery timeout')
 try:
  await wait_ready();await broker.shutdown();await asyncio.sleep(1)
  assert all(not a.link_diagnostics['connected'] for a in agents)
  broker=Broker(config);await broker.start();await wait_ready(True)
  result={'passed':True,'physical_commands':0,'environment':'loopback-only broker inside network-disabled container','clients':3,'broker_restart_recovered':True,'signed_keepalives_recovered':True,'diagnostics':{a.id:a.link_diagnostics for a in agents}}
  print('RESULT '+json.dumps(result),flush=True)
 finally:
  for a in agents:a.client.disconnect();a.client.loop_stop()
  h.client.disconnect();h.client.loop_stop();await broker.shutdown()
asyncio.run(main())
