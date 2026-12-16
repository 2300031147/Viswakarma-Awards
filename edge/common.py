"""Authenticated HTTP or primary-path MQTT uplink. Never logs credentials."""
import os
import threading
import requests

class IngestClient:
    def __init__(self,url=None,token=None,via=None):
        self.via=via or os.getenv('APEX_UPLINK','http');self.mqtt=None
        if self.via=='mqtt':
            import paho.mqtt.client as mqtt
            ready=threading.Event();self.connected=False;self.receipts={};self.topics=set()
            self.mqtt=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            def on_connect(client,userdata,flags,reason,properties):
                self.connected=reason==0
                for topic in tuple(self.topics):client.subscribe(topic,1)
                ready.set()
            def on_message(client,userdata,message):
                import json
                try:
                    data=json.loads(message.payload);key=(message.topic.split('/')[2],data['event_id'])
                    if data.get('persisted') and key in self.receipts:self.receipts[key].set()
                except (ValueError,KeyError,IndexError,TypeError):pass
            self.mqtt.on_message=on_message
            self.mqtt.on_connect=on_connect
            if os.getenv('MQTT_USERNAME'):self.mqtt.username_pw_set(os.getenv('MQTT_USERNAME'),os.getenv('MQTT_PASSWORD'))
            if os.getenv('MQTT_TLS')=='1':self.mqtt.tls_set(ca_certs=os.getenv('MQTT_CA') or None)
            self.mqtt.connect(os.getenv('MQTT_BROKER','127.0.0.1'),int(os.getenv('MQTT_PORT','1883')),30);self.mqtt.loop_start()
            if not ready.wait(5) or not self.connected:raise ConnectionError('MQTT broker did not accept the connection')
        elif self.via=='http':
            self.url=(url or os.getenv('APEX_URL','http://127.0.0.1:5050')).rstrip('/')
            self.token=token or os.getenv('APEX_INGEST_TOKEN','')
            if not self.token:raise ValueError('Set APEX_INGEST_TOKEN before starting an HTTP adapter')
            self.session=requests.Session()
        else:raise ValueError('APEX_UPLINK must be http or mqtt')
    def send(self,packet):
        if self.mqtt:
            import json
            drone_id=packet.get('drone_id','')
            if not drone_id or not all(c.isalnum() or c in '-_' for c in drone_id):raise ValueError('Invalid drone ID')
            suffix={'telemetry':'telemetry','detection':'detections','frame':'video'}[packet.get('type','telemetry')]
            receipt=None;key=None
            if suffix=='detections':
                topic=f'skylink/drone/{drone_id}/receipts';self.topics.add(topic);self.mqtt.subscribe(topic,1)
                key=(drone_id,packet['id']);receipt=threading.Event();self.receipts[key]=receipt
            result=self.mqtt.publish(f'skylink/drone/{drone_id}/{suffix}',json.dumps(packet,allow_nan=False),qos=0 if suffix=='video' else 1,retain=False)
            result.wait_for_publish(timeout=5)
            try:
                if not result.is_published():raise ConnectionError('MQTT publication timed out')
                if receipt is not None and not receipt.wait(5):raise ConnectionError('GCS persistence receipt not received; detection retained locally')
                return {'published':True,'persisted':receipt is not None}
            finally:
                if key:self.receipts.pop(key,None)
        r=self.session.post(self.url+'/api/ingest',json=packet,headers={'Authorization':'Bearer '+self.token},timeout=5)
        r.raise_for_status();return r.json()
    def close(self):
        if self.mqtt:self.mqtt.disconnect();self.mqtt.loop_stop()
        else:self.session.close()
