#!/usr/bin/env python3
"""Prepare one private enrollment profile/bundle usable by any number of Pis."""
import argparse
import ipaddress
import json
from pathlib import Path
import secrets
import subprocess
import tarfile

ROOT=Path(__file__).resolve().parents[1]

def prepare(host='100.99.48.29',port=5052,runtime=None):
    ipaddress.ip_address(host)
    folder=Path(runtime or ROOT/'.runtime/fleet-enrollment');folder.mkdir(parents=True,exist_ok=True);folder.chmod(0o700)
    cert,key,token=folder/'server.crt',folder/'server.key',folder/'join-token'
    if not cert.exists() or not key.exists():
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','365','-keyout',str(key),'-out',str(cert),'-subj','/CN=ApexSentinel Fleet Enrollment','-addext',f'subjectAltName=IP:{host}','-addext','basicConstraints=critical,CA:TRUE'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        key.chmod(0o600)
    if not token.exists():token.write_text(secrets.token_urlsafe(32));token.chmod(0o600)
    profile={'url':f'https://{host}:{port}/register','token':token.read_text().strip(),'ca_file':'/home/scout/apexsentinel/enrollment-ca.crt'}
    path=folder/'fleet-profile.json';path.write_text(json.dumps(profile,indent=2));path.chmod(0o600)
    return folder,{'APEX_FLEET_ENROLLMENT':'1','APEX_FLEET_HOST':host,'APEX_FLEET_PORT':str(port),'APEX_FLEET_JOIN_TOKEN_FILE':str(token.resolve()),'APEX_FLEET_CERT':str(cert.resolve()),'APEX_FLEET_TLS_KEY':str(key.resolve())}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--gcs-host',default='100.99.48.29');p.add_argument('--port',type=int,default=5052);a=p.parse_args()
    folder,env=prepare(a.gcs_host,a.port)
    bundle=folder/'edge-fleet-update.tar.gz'
    with tarfile.open(bundle,'w:gz') as tar:
        for name in ['flight_agent.py','bench_profile.py','usb_fc.py','device_profile.py','telemetry_agent.py','common.py','perception_agent.py','outbox.py','geotag.py']:tar.add(ROOT/'edge'/name,arcname='edge/'+name)
        for name in ['__init__.py','flight_protocol.py']:tar.add(ROOT/'shared'/name,arcname='shared/'+name)
        for name in ['boot-telemetry.sh','boot-camera.sh']:tar.add(ROOT/'deploy/scout-2'/name,arcname='deploy/scout-2/'+name)
        tar.add(folder/'fleet-profile.json',arcname='fleet-profile.json');tar.add(folder/'server.crt',arcname='enrollment-ca.crt')
    bundle.chmod(0o600)
    envpath=folder/'gcs-enrollment.env';envpath.write_text('\n'.join(f'{k}="{v}"' for k,v in env.items())+'\n');envpath.chmod(0o600)
    print(f'Prepared generic private edge bundle: {bundle}')
    print(f'GCS enrollment environment: {envpath}')
    print('Use the same bundle on every authorized Pi; no DRONE_ID setting is required.')

if __name__=='__main__':main()
