"""Persistent join-order IDs and authenticated, TLS-protected device enrollment."""
import hmac
import json
from pathlib import Path
import re
import threading
import time
from flask import Flask,request,jsonify
from werkzeug.serving import make_server

def live_fleet_labels(views):
    """Ephemeral labels only. Never reuse command IDs, credentials or history IDs."""
    active=sorted((key for key,v in views.items() if v.get('connected')),
                  key=lambda key:(views[key].get('connected_at',0),key))
    numbers={key:index+1 for index,key in enumerate(active)}
    return {key:{'fleet_number':numbers.get(key),'name':f'Drone {numbers[key]}' if key in numbers else v['registered_name']+' · offline'} for key,v in views.items()}


def private_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    with open(tmp,'w',opener=lambda name,flags:__import__('os').open(name,flags,0o600)) as f:json.dump(value,f)
    tmp.chmod(0o600);tmp.replace(path)


class FleetRegistry:
    def __init__(self,store,keys_path,keys):
        self.store,self.keys_path,self.keys=store,Path(keys_path) if keys_path else None,keys
        self.lock=threading.RLock()
        self.records={r.get('device_id',r['id']):r for r in store.all('fleet_registry')}
        self.by_drone={r['drone_id']:r for r in self.records.values()}
        counters=store.all('fleet_counter')
        self.next_number=max([r.get('join_order',0)+1 for r in self.records.values()]+[r.get('next_number',1) for r in counters]+[1])

    def _add(self,identity,drone_id,key=None):
        number=self.next_number
        record={'id':identity,'device_id':identity,'drone_id':drone_id,'name':f'Drone {number}','join_order':number,'joined_at':time.time()}
        if key is not None:
            if self.keys_path is None:raise ValueError('GCS key storage is not configured')
            updated={**self.keys,drone_id:key};private_json(self.keys_path,updated)
        self.store.put_many([('fleet_registry',identity,record),('fleet_counter','sequence',{'id':'sequence','next_number':number+1})])
        if key is not None:self.keys[drone_id]=key
        self.records[identity]=record;self.by_drone[drone_id]=record;self.next_number=number+1
        return dict(record)

    def register(self,device_id,key):
        if not isinstance(device_id,str) or not re.fullmatch(r'[0-9a-f]{32}',device_id):raise ValueError('A valid persistent device UUID is required')
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{40,128}',key):raise ValueError('A strong per-device key is required')
        with self.lock:
            existing=self.records.get(device_id)
            if existing:
                expected=self.keys.get(existing['drone_id'],'')
                if not expected or not hmac.compare_digest(expected,key):raise ValueError('Device identity is already registered with a different key')
                return dict(existing)
            # Upgrade an observed legacy agent without changing its transport ID,
            # key, join order or references in saved missions. Knowing the shared
            # enrollment token alone must never be sufficient to claim it.
            legacy=[r for r in self.records.values() if r['device_id'].startswith('legacy:')
                    and hmac.compare_digest(self.keys.get(r['drone_id'],''),key)]
            if len(legacy)>1:raise ValueError('Legacy credential matches multiple aircraft; provision unique keys first')
            if legacy:
                old=legacy[0];record={**old,'device_id':device_id}
                self.store.put('fleet_registry',record['id'],record)
                del self.records[old['device_id']]
                self.records[device_id]=record;self.by_drone[record['drone_id']]=record
                return dict(record)
            drone_id=f'drone-{self.next_number}'
            while drone_id in self.keys:  # Preserve any existing explicit provisioning.
                self.next_number+=1;drone_id=f'drone-{self.next_number}'
            return self._add(device_id,drone_id,key)

    def observe(self,drone_id):
        """Compatibility: count only authenticated legacy devices actually seen."""
        with self.lock:
            record=self.by_drone.get(drone_id)
            if record:return dict(record)
            if drone_id not in self.keys:raise ValueError('Unprovisioned agent')
            return self._add('legacy:'+drone_id,drone_id)

    def members(self):
        with self.lock:return sorted((dict(r) for r in self.records.values()),key=lambda r:r['join_order'])

    def metadata(self,drone_id):
        with self.lock:
            return dict(self.by_drone.get(drone_id,{}))


def enrollment_app(registry,token):
    if not isinstance(token,str) or len(token)<32:raise ValueError('Fleet enrollment token must be configured')
    app=Flask('apex-fleet-enrollment');app.config['MAX_CONTENT_LENGTH']=4096
    @app.post('/register')
    def register():
        supplied=request.headers.get('Authorization','').removeprefix('Bearer ')
        if not hmac.compare_digest(supplied,token):return jsonify(error='Fleet enrollment credential required'),401
        if not request.is_json:return jsonify(error='JSON required'),400
        d=request.get_json(silent=True)
        if not isinstance(d,dict):return jsonify(error='Object required'),400
        try:r=registry.register(d.get('device_id'),d.get('key'))
        except ValueError as error:return jsonify(error=str(error)),409
        return jsonify({k:r[k] for k in ['device_id','drone_id','name','join_order','joined_at']})
    return app


def start_enrollment(registry,token_file,host,port,cert,key):
    app=enrollment_app(registry,Path(token_file).read_text().strip())
    server=make_server(host,port,app,threaded=True,ssl_context=(str(cert),str(key)))
    threading.Thread(target=server.serve_forever,daemon=True,name='fleet-enrollment').start()
    return server
