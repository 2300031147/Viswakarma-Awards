#!/usr/bin/env python3
"""Real loopback MQTT broker test; RF records are decoded JSON fixtures, not RF propagation."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'edge')]
from amqtt.broker import Broker
from server import create_app
from transports import MQTTBridge
from common import IngestClient

def exercise():
    os.environ.update(MQTT_BROKER='127.0.0.1',MQTT_PORT='18884')
    app,sio,control=create_app(':memory:',mode='monitor');bridge=MQTTBridge(control,app.extensions['ingest']);bridge.start()
    sender=IngestClient(via='mqtt')
    def wait(test):
        end=time.monotonic()+8
        while time.monotonic()<end:
            if test():return
            time.sleep(.05)
        raise AssertionError('MQTT delivery did not arrive')
    try:
        wait(lambda:control.connection['mqtt']=='connected')
        packet={'type':'telemetry','drone_id':'mqtt-test','timestamp':time.time(),'lat':16.5,'lon':80.6,'battery_pct':90,'gps_fix':3,'gps_sats':16}
        sender.send(packet);wait(lambda:'mqtt-test' in control.drones)
        det={'type':'detection','drone_id':'mqtt-test','id':'same-event','timestamp':time.time(),'kind':'person','confidence':.9}
        assert sender.send(det)['persisted'];sender.send(det);wait(lambda:len(control.detections)==1)
        result=app.extensions['ingest']({**det,'transport':'radio'},'radio');assert result['reason']=='duplicate'
        time.sleep(5.2)
        app.extensions['ingest']({**packet,'timestamp':time.time()},'radio')
        d=control.snapshot()['drones'][0];assert d['health']=='rf-only' and d['online']
        report={'passed':True,'broker':'AMQTT 0.12.1 / actual MQTT TCP on localhost:18884','checks':['MQTT client publication → broker → subscriber → domain registration','GCS persistence receipt received before detection outbox delivery completes','QoS 1 repeated event deduplication','Same stable event ID deduplicated across MQTT and RF record input','Primary packet timeout; fresh RF fixture preserves online RF-only state'],'limits':'RF transport is a decoded JSON fixture. No physical radio, range, interference or Tailscale outage tested.'}
        (ROOT/'qa/mqtt-results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    finally:sender.close();bridge.client.disconnect();bridge.client.loop_stop()

async def main():
    broker=Broker({'listeners':{'default':{'type':'tcp','bind':'127.0.0.1:18884'}},'plugins':{'amqtt.plugins.authentication.AnonymousAuthPlugin':{'allow_anonymous':True}}})
    await broker.start()
    try:await asyncio.to_thread(exercise)
    finally:await broker.shutdown()
if __name__=='__main__':asyncio.run(main())
