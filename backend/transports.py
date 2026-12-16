"""Broker subscription adapter; no command topics are published by the GCS."""
import json
import logging
import os
import paho.mqtt.client as mqtt
from docker_logs import record_docker_log

_MQTT_LOG_LEVELS={'E':'error','W':'warning','N':'notice','I':'info','D':'debug','M':'info'}

class MQTTBridge:
    def __init__(self,control,ingest):
        self.control,self.ingest=control,ingest
        self.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='apex-gcs-monitor')
        self.client.on_connect=self.connected;self.client.on_disconnect=self.disconnected;self.client.on_message=self.message
        if os.getenv('MQTT_USERNAME'):self.client.username_pw_set(os.getenv('MQTT_USERNAME'),os.getenv('MQTT_PASSWORD'))
        if os.getenv('MQTT_TLS')=='1':self.client.tls_set(ca_certs=os.getenv('MQTT_CA') or None)
        self.client.reconnect_delay_set(1,30)
    def start(self):
        self.control.connection['mqtt']='connecting'
        self.client.connect_async(os.getenv('MQTT_BROKER','127.0.0.1'),int(os.getenv('MQTT_PORT','1883')),30)
        self.client.loop_start()
    def connected(self,client,userdata,flags,reason,properties):
        self.control.connection['mqtt']='connected' if reason==0 else 'rejected'
        if reason==0:
            client.subscribe([('skylink/drone/+/telemetry',1),('skylink/drone/+/detections',1),('skylink/drone/+/video',0),('apex/radio/+/telemetry',1),('$SYS/broker/log/#',0)])
    def disconnected(self,client,userdata,flags,reason,properties):self.control.connection['mqtt']='disconnected'
    def message(self,client,userdata,msg):
        try:
            if msg.topic.startswith('$SYS/broker/log/'):
                if len(msg.payload)<=16384:
                    level=_MQTT_LOG_LEVELS.get(msg.topic.rsplit('/',1)[-1].upper(),'info')
                    record_docker_log('mqtt',msg.payload.decode('utf-8','replace'),stream='stdout',level=level)
                return
            if msg.retain:raise ValueError('Retained telemetry and camera packets are not accepted')
            if len(msg.payload)>1_500_000:raise ValueError('Oversized MQTT packet')
            data=json.loads(msg.payload);parts=msg.topic.split('/')
            if not isinstance(data,dict):raise ValueError('MQTT payload must be an object')
            data['drone_id']=parts[2]
            data['type']={'detections':'detection','video':'frame'}.get(parts[3],'telemetry')
            source='radio' if parts[0]=='apex' else 'mqtt'
            result=self.ingest(data,source)
            if data['type']=='detection' and (result.get('accepted') or result.get('reason')=='duplicate'):
                client.publish(f"skylink/drone/{data['drone_id']}/receipts",json.dumps({'event_id':data.get('id',data.get('event_id')),'persisted':True}),qos=1,retain=False)
        except (ValueError,KeyError,IndexError,TypeError) as error:
            self.control.connection['last_error']=str(error)[:180]
            logging.warning('MQTT input rejected: %s',error)
