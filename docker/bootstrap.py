"""Container-only runtime initialization; no host pip/npm installs."""
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import secrets
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
RUNTIME=ROOT/'.runtime'

def private(path,value):
    path.write_text(value);path.chmod(0o600)

def init_volume():
    RUNTIME.mkdir(parents=True,exist_ok=True)
    captured=[]
    orig_out,orig_err=sys.stdout,sys.stderr
    class _InitTee:
        def __init__(self,target):self._target=target;self._buf=''
        def write(self,data):
            written=self._target.write(data)
            self._buf+=str(data)
            while '\n' in self._buf:
                line,self._buf=self._buf.split('\n',1)
                if line.strip():
                    captured.append(f"{datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')} {line.rstrip()}")
            return written
        def flush(self):self._target.flush()
    sys.stdout=_InitTee(orig_out);sys.stderr=_InitTee(orig_err)
    try:
        if not (RUNTIME/'flight-keys.json').exists():private(RUNTIME/'flight-keys.json','{}')
        token=RUNTIME/'ingest-token'
        if not token.exists():
            old=RUNTIME/'hardware-monitor.env';value=None
            if old.exists():
                value=next((line.split('=',1)[1].strip().strip('\"\'') for line in old.read_text().splitlines() if line.startswith('APEX_INGEST_TOKEN=')),None)
            private(token,value or secrets.token_urlsafe(32))
        if os.getenv('APEX_FLEET_ENROLLMENT')=='1':
            from scripts.prepare_fleet import main
            previous=sys.argv;sys.argv=['prepare_fleet','--gcs-host',os.getenv('GCS_TAILSCALE_IP','127.0.0.1')]
            try:main()
            finally:sys.argv=previous
        print('Persistent Docker runtime initialized; existing keys/data preserved.',flush=True)
    finally:
        sys.stdout=orig_out;sys.stderr=orig_err
    init_log=RUNTIME/'init.log'
    init_log.write_text('\n'.join(captured)+('\n' if captured else ''),encoding='utf-8')
    init_log.chmod(0o644)
    if os.geteuid()==0:
        for path in [RUNTIME,*RUNTIME.rglob('*')]:
            if not path.is_symlink():os.chown(path,10001,10001)
    RUNTIME.chmod(0o700)

def configure():
    token=RUNTIME/'ingest-token'
    if token.exists():os.environ.setdefault('APEX_INGEST_TOKEN',token.read_text().strip())
    if os.getenv('APEX_FLEET_ENROLLMENT')=='1':
        folder=RUNTIME/'fleet-enrollment'
        os.environ.update(APEX_FLEET_HOST='0.0.0.0',APEX_FLEET_PORT='5052',APEX_FLEET_JOIN_TOKEN_FILE=str(folder/'join-token'),APEX_FLEET_CERT=str(folder/'server.crt'),APEX_FLEET_TLS_KEY=str(folder/'server.key'))

if sys.argv[1:]==['--init-volume']:
    init_volume()
else:
    configure()
    if len(sys.argv)<2:raise SystemExit('Supply the container command')
    os.execvp(sys.argv[1],sys.argv[1:])
