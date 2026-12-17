"""One reusable Pi image. Device UUID/key are generated locally; fleet ID comes from GCS."""
import argparse
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import time
import uuid
import requests


def fingerprint():
    for path in ['/proc/device-tree/serial-number','/sys/class/dmi/id/product_uuid','/etc/machine-id']:
        try:
            raw=Path(path).read_bytes().strip(b'\0\n ')
            if raw:return hashlib.sha256(raw).hexdigest()
        except OSError:pass
    raise ValueError('No stable host identity available')


def save(path,data):
    tmp=path.with_suffix('.tmp')
    with open(tmp,'w',opener=lambda name,flags:os.open(name,flags,0o600)) as f:json.dump(data,f)
    tmp.chmod(0o600);tmp.replace(path)


def load_device(path,host_fingerprint=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    host_fingerprint=host_fingerprint or fingerprint()
    data=json.loads(path.read_text()) if path.exists() else {}
    if data.get('host_fingerprint')!=host_fingerprint:
        data={'device_id':uuid.uuid4().hex,'key':secrets.token_urlsafe(32),'host_fingerprint':host_fingerprint}
        save(path,data)
    return data


def resolve_identity(wait=False):
    profile_path=os.getenv('APEX_FLEET_PROFILE')
    if not profile_path:raise ValueError('Set APEX_FLEET_PROFILE to the shared GCS enrollment profile; no scripted drone ID is needed')
    profile=json.loads(Path(profile_path).read_text());url=profile['url']
    if not url.startswith('https://'):raise ValueError('Fleet enrollment requires HTTPS with the supplied pinned CA')
    state=Path(os.getenv('APEX_DEVICE_STATE',str(Path(__file__).resolve().parents[1]/'.runtime/device-identity.json')))
    state.parent.mkdir(parents=True,exist_ok=True)
    while True:
        try:
            # Flight and both cameras share one identity, even when started simultaneously.
            with state.with_suffix('.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                data=load_device(state)
                pin=profile.get('pin')
                if pin:
                    ca=Path(profile_path).with_name('station.crt')
                    if hashlib.sha256(ca.read_bytes()).hexdigest()!=pin:raise ValueError('Station certificate mismatch')
                    if data.get('station') not in (None,pin):raise ValueError('Different station')
                    profile['ca_file']=str(ca)
                if not pin or data.get('station')!=pin or not data.get('drone_id'):
                    r=requests.post(url,json={'device_id':data['device_id'],'key':data['key']},headers={'Authorization':'Bearer '+profile['token']},verify=profile['ca_file'],timeout=8,allow_redirects=False)
                    r.raise_for_status();result=r.json()
                    if result.get('device_id')!=data['device_id'] or not isinstance(result.get('drone_id'),str):raise ValueError('Invalid GCS enrollment response')
                    data.update({k:result[k] for k in ['drone_id','name','join_order','joined_at']})
                    if pin:data['station']=pin
                    save(state,data)
                if pin:
                    os.environ.update(MQTT_BROKER=profile['host'],MQTT_PORT='11883',MQTT_USERNAME=data['drone_id'],
                        MQTT_PASSWORD=hmac.new(data['key'].encode(),b'aerovhyn-mqtt',hashlib.sha256).hexdigest())
                os.environ['APEX_FLIGHT_KEY_FILE']=str(state)
                return data
        except (requests.RequestException,OSError,ValueError) as error:
            if not wait:raise
            print('Waiting for authenticated GCS fleet enrollment: '+type(error).__name__,file=sys.stderr,flush=True)
            time.sleep(5)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--wait',action='store_true');args=parser.parse_args()
    print(resolve_identity(args.wait)['drone_id'])
