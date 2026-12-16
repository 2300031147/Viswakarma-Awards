#!/usr/bin/env python3
"""C12/file capture + optional local YOLO inference. Local model weights are required.
No automatic model download. No invented survivor coordinates. Hardware acceleration is unvalidated.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import threading
import time
import uuid
from common import IngestClient
from geotag import project_ground
from outbox import Outbox

class LatestFrame:
    def __init__(self,source):
        import cv2
        self.capture=cv2.VideoCapture(source);self.period=1/max(1,self.capture.get(cv2.CAP_PROP_FPS)) if Path(str(source)).is_file() else .005;self.lock=threading.Lock();self.frame=None;self.captured=0;self.stop=False
        if not self.capture.isOpened():raise ValueError('Camera/file source could not be opened')
        self.thread=threading.Thread(target=self.read,daemon=True);self.thread.start()
    def read(self):
        while not self.stop:
            ok,frame=self.capture.read()
            if not ok:break
            with self.lock:self.frame=frame;self.captured=time.time()
            time.sleep(self.period)
    def latest(self):
        with self.lock:return (None if self.frame is None else self.frame.copy()),self.captured
    def close(self):self.stop=True;self.thread.join(timeout=2);self.capture.release()

class Uploader:
    def __init__(self,outbox):
        self.outbox=outbox;self.frame=None;self.lock=threading.Lock();self.stop=False
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def run(self):
        client=None
        while not self.stop:
            try:
                if client is None:client=IngestClient()
                for key,event in self.outbox.pending():client.send(event);self.outbox.remove(key)
                with self.lock:frame=self.frame;self.frame=None
                if frame and time.time()-frame['timestamp']<2:client.send(frame)
                time.sleep(.2)
            except Exception as e:
                print('Uplink unavailable; detections retained locally:',type(e).__name__,flush=True)
                if client:
                    try:client.close()
                    except Exception:pass
                client=None;time.sleep(1)
        if client:client.close()
    def latest(self,frame):
        with self.lock:self.frame=frame
    def close(self):self.stop=True;self.thread.join(timeout=2)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True,help='Verified C12 RTSP URL or local video path');p.add_argument('--drone-id');p.add_argument('--sensor',choices=['rgb','thermal'],default='rgb');p.add_argument('--weights',help='Existing local YOLO .pt or exported .tflite model');p.add_argument('--confidence',type=float,default=.6);p.add_argument('--interval',type=float,default=1);p.add_argument('--calibration',help='Surveyed FIXED camera ground-plane JSON; omit for a moving C12');p.add_argument('--outbox',default='.runtime/edge-detections.db');p.add_argument('--duration',type=float,default=0,help='Stop after N seconds; zero runs continuously');a=p.parse_args()
    if not a.drone_id:
        from device_profile import resolve_identity
        a.drone_id=resolve_identity(wait=True)['drone_id']
    import cv2
    if not .05<=a.confidence<=1 or a.interval<.2:raise ValueError('Confidence must be .05–1; interval at least .2 s')
    model=None;cal=None
    if a.weights:
        if not Path(a.weights).is_file():raise ValueError('Provide existing model weights; automatic downloads are disabled')
        from ultralytics import YOLO
        model=YOLO(a.weights,task='detect')
    if a.calibration:cal=json.loads(Path(a.calibration).read_text())
    outbox=Outbox(a.outbox);uploader=Uploader(outbox);stream=LatestFrame(a.source);end=time.monotonic()+a.duration if a.duration else float('inf');last_event={};last_frame=0
    try:
        while time.monotonic()<end:
            frame,captured=stream.latest()
            if frame is None or captured<=last_frame or time.time()-captured>2:time.sleep(.1);continue
            last_frame=captured
            # Deliberately cap display frame bandwidth; inference still uses the source frame.
            height,width=frame.shape[:2];preview=cv2.resize(frame,(min(960,width),max(1,round(height*min(960,width)/width))))
            ok,jpeg=cv2.imencode('.jpg',preview,[cv2.IMWRITE_JPEG_QUALITY,70])
            try:
                if ok:uploader.latest({'type':'frame','drone_id':a.drone_id,'sensor':a.sensor,'timestamp':captured,'inference_enabled':model is not None,'model_name':Path(a.weights).name if a.weights else '', 'jpeg_base64':base64.b64encode(jpeg).decode()})
                if model:
                    result=model.predict(frame,conf=a.confidence,verbose=False)[0]
                    for box in result.boxes:
                        name=result.names[int(box.cls[0])]
                        if name not in ['person','fire','hazard','obstacle']:continue
                        x1,y1,x2,y2=box.xyxy[0].tolist();bucket=(name,int((x1+x2)/100),int((y1+y2)/100))
                        if captured-last_event.get(bucket,0)<10:continue
                        event={'type':'detection','id':uuid.uuid4().hex,'drone_id':a.drone_id,'kind':name,'confidence':float(box.conf[0]),'timestamp':captured,'sensor':a.sensor,'location_basis':'unlocated; moving-camera pose calibration required'}
                        if cal:event.update(project_ground((x1+x2)/2,y2,cal))
                        outbox.put(event);last_event[bucket]=captured
            except Exception as e:print('Perception upload/inference unavailable:',type(e).__name__,flush=True)
            time.sleep(a.interval)
    finally:stream.close();uploader.close()
if __name__=='__main__':main()
