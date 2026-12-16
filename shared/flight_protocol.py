"""Authenticated, expiring flight-control envelopes. Keys never enter browser state."""
import hashlib
import hmac
import json
import math
import time
import uuid

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def sign(value,key):
    if not isinstance(key,str) or len(key)<32:raise ValueError('Flight key must contain at least 32 characters')
    value={k:v for k,v in value.items() if k!='mac'}
    value['mac']=hmac.new(key.encode(),json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode(),hashlib.sha256).hexdigest()
    return value

def verify(value,key,drone_id,kind,now=None):
    now=time.time() if now is None else now
    if not isinstance(value,dict) or value.get('drone_id')!=drone_id or value.get('kind')!=kind:raise ValueError('Incorrect flight envelope destination/type')
    if not hmac.compare_digest(str(value.get('mac','')),sign(value,key)['mac']):raise ValueError('Invalid flight signature')
    issued=value.get('issued_at');expires=value.get('expires_at')
    if any(isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) for v in [issued,expires]):raise ValueError('Invalid flight timestamps')
    if issued>now+2 or expires<now or not 0<expires-issued<=20:raise ValueError('Flight message expired or clock mismatch')
    return value

def envelope(drone_id,kind,payload,key,ttl=12,**extra):
    now=time.time()
    return sign({'id':uuid.uuid4().hex,'drone_id':drone_id,'kind':kind,'issued_at':now,'expires_at':now+ttl,'payload':payload,**extra},key)
FLEET_VISIBILITY_SECONDS=600
