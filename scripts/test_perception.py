#!/usr/bin/env python3
"""End-to-end local perception integration with an explicitly labelled public sample video."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import requests
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser();p.add_argument('--inference-python',default=sys.executable);a=p.parse_args()
    token=secrets.token_urlsafe(24);env={**os.environ,'APEX_MODE':'monitor','APEX_PORT':'5053','APEX_DB':str(ROOT/'.runtime/perception-test.db'),'APEX_INGEST_TOKEN':token,'APEX_URL':'http://127.0.0.1:5053','APEX_UPLINK':'http'}
    db=Path(env['APEX_DB'])
    if db.exists():db.unlink()
    # Repeated public sample frames test transport and inference, not temporal tracking accuracy.
    subprocess.run([a.inference_python,'-c',"import cv2;from pathlib import Path;p=Path('.runtime/perception');f=cv2.imread(str(p/'bus.jpg'));h,w=f.shape[:2];v=cv2.VideoWriter(str(p/'sample.avi'),cv2.VideoWriter_fourcc(*'MJPG'),10,(w,h));[v.write(f) for _ in range(100)];v.release()"],cwd=ROOT,check=True)
    log=(ROOT/'qa/perception-pipeline.log').open('w');server=subprocess.Popen([sys.executable,'backend/server.py'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT);agent=None
    headers={'Authorization':'Bearer '+token}
    try:
        for _ in range(60):
            try:
                requests.get(env['APEX_URL']+'/api/health',timeout=.2).raise_for_status();break
            except requests.RequestException:time.sleep(.1)
        r=requests.post(env['APEX_URL']+'/api/ingest',headers=headers,json={'drone_id':'payload-test','lat':16.5064,'lon':80.6473,'battery_pct':90,'gps_fix':3,'gps_sats':15,'timestamp':time.time()},timeout=3);r.raise_for_status()
        agent=subprocess.Popen([a.inference_python,'edge/perception_agent.py','--source','.runtime/perception/sample.avi','--drone-id','payload-test','--weights','.runtime/perception/yolo11n.pt','--duration','12','--interval','.5'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        end=time.monotonic()+30;state=None;fresh=False
        while time.monotonic()<end:
            state=requests.get(env['APEX_URL']+'/api/state',timeout=3).json()
            if state['detections']:
                frame=requests.get(env['APEX_URL']+'/api/drones/payload-test/frame',timeout=3);fresh=frame.status_code==200
                if fresh:break
            if agent.poll() is not None:break
            time.sleep(.2)
        assert state and state['detections'],'No actual inference events reached the GCS'
        assert fresh and frame.content.startswith(b'\xff\xd8'),'Fresh JPEG transport failed'
        assert all(d['lat'] is None and d['lon'] is None for d in state['detections']),'Uncalibrated camera created geographic claims'
        report={'passed':True,'source':'Repeated official Ultralytics bus.jpg frames encoded into local MJPEG test video','checks':['OpenCV capture and fresh JPEG display endpoint','Real local YOLO inference events → token-authenticated HTTP → persistent GCS findings','Uncalibrated moving-camera events remain unlocated'],'candidate_count':len(state['detections']),'hardware':'No C12 or VENTUNO Q connected; desktop CPU test only'}
        (ROOT/'qa/perception-pipeline-results.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    finally:
        for process in [agent,server]:
            if process and process.poll() is None:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait()
        log.close()
if __name__=='__main__':main()
