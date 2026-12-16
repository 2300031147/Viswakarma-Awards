"""Container-only runtime initialization; no host pip/npm installs."""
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
    if os.geteuid()==0:
        for path in [RUNTIME,*RUNTIME.rglob('*')]:
            if not path.is_symlink():os.chown(path,10001,10001)
    RUNTIME.chmod(0o700)
    print('Persistent Docker runtime initialized; existing keys/data preserved.',flush=True)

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
