"""ApexSentinel local prototype service: simulation or telemetry monitoring, never live actuation."""
import base64
import csv
import io
import json
import os
import secrets
import threading
import time
from pathlib import Path
from functools import wraps
from flask import Flask, request, jsonify, Response, send_from_directory
from flask_socketio import SocketIO, emit
from mission_control import MissionControl
from storage import Store

ROOT=Path(__file__).resolve().parents[1]

def create_app(database=None, mode=None, start_background=False):
    mode=mode or os.getenv('APEX_MODE','simulation')
    if mode not in ['simulation','monitor','sitl']:raise ValueError('APEX_MODE must be simulation, monitor or sitl')
    app=Flask(__name__,static_folder=str(ROOT/'frontend/dist'),static_url_path='/assets-build')
    app.config['MAX_CONTENT_LENGTH']=2*1024*1024
    allowed=['http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5050','http://localhost:5050']
    sio=SocketIO(app,async_mode='threading',cors_allowed_origins=allowed,logger=False,engineio_logger=False,max_http_buffer_size=2*1024*1024)
    control=MissionControl(Store(database or os.getenv('APEX_DB',str(ROOT/'.runtime'/f'{mode}.db'))),mode)
    app.extensions.update(control=control,socketio=sio)
    token=os.getenv('APEX_INGEST_TOKEN','')
    def guarded(fn):
        @wraps(fn)
        def wrapped(*args,**kwargs):
            supplied=request.headers.get('Authorization','').removeprefix('Bearer ')
            if not token or not secrets.compare_digest(supplied,token):return jsonify(error='A configured ingest bearer token is required'),401
            return fn(*args,**kwargs)
        return wrapped
    def body():
        data=request.get_json(silent=True)
        if not isinstance(data,dict):raise ValueError('Request body must be a JSON object')
        return data
    def broadcast():sio.emit('state',control.snapshot())
    @app.errorhandler(ValueError)
    def invalid(error):return jsonify(error=str(error)),400
    @app.errorhandler(404)
    def missing(error):return jsonify(error='Resource not found'),404
    @app.errorhandler(413)
    def too_large(error):return jsonify(error='Payload exceeds the 2 MB prototype limit'),413
    @app.get('/api/health')
    def health():return jsonify(status='ok',mode=mode,version='1.0.0-prototype',hardware_commands_enabled=False)
    @app.get('/api/state')
    def state():return jsonify(control.snapshot())
    @app.post('/api/missions')
    def create_plan():
        result=control.create_plan(body());broadcast();return jsonify(result),201
    @app.post('/api/missions/<mission_id>/start')
    def start(mission_id):
        result=control.start(mission_id,body().get('checks',[]));broadcast();return jsonify(result)
    @app.post('/api/mission/action')
    def action():
        result=control.action(body().get('action'));broadcast();return jsonify(result)
    @app.post('/api/simulation/fault')
    def fault():
        d=body();control.set_fault(d.get('drone_id'),d.get('path'),d.get('enabled'));broadcast();return jsonify(accepted=True)
    @app.post('/api/detections/<path:key>/review')
    def review(key):
        data=body();result=control.review(key,data.get('status'),data.get('note'));broadcast();return jsonify(result)
    @app.post('/api/tasks')
    def task():
        result=control.task(body());broadcast();return jsonify(result),201
    @app.patch('/api/tasks/<task_id>')
    def update_task(task_id):
        result=control.update_task(task_id,body().get('status'));broadcast();return jsonify(result)
    def ingest(data,source):
        if mode=='simulation':raise ValueError('Switch APEX_MODE to monitor or sitl before ingesting external data')
        if mode=='sitl' and source!='sitl':raise ValueError('SITL sessions accept only explicitly tagged SITL input')
        kind=data.get('type','telemetry')
        with control.lock:
            if kind=='telemetry':return control.ingest_telemetry(data,source)
            if kind=='detection':return control.ingest_detection(data,source)
            if kind=='frame':
                drone_id=data.get('drone_id');sensor=data.get('sensor','rgb')
                if drone_id not in control.drones or sensor not in ['rgb','thermal']:raise ValueError('Register an aircraft and select rgb or thermal')
                encoded=data.get('jpeg_base64','')
                if not isinstance(encoded,str) or len(encoded)>1_500_000:raise ValueError('Frame exceeds the prototype frame-size limit')
                try:frame=base64.b64decode(encoded,validate=True)
                except Exception:raise ValueError('Invalid base64 frame') from None
                if not frame.startswith(b'\xff\xd8') or not frame.endswith(b'\xff\xd9'):raise ValueError('Frame must be a JPEG')
                control.frames[(drone_id,sensor)]={'bytes':frame,'received_at':time.time()}
                return {'accepted':True}
            raise ValueError('Ingest type must be telemetry, detection or frame')
    app.extensions['ingest']=ingest
    @app.post('/api/ingest')
    @guarded
    def ingest_route():
        data=body();result=ingest(data,data.get('transport','mqtt'));broadcast();return jsonify(result)
    @app.get('/api/drones/<drone_id>/frame')
    def frame(drone_id):
        sensor=request.args.get('sensor','rgb')
        with control.lock:
            record=control.frames.get((drone_id,sensor))
            if not record or time.time()-record['received_at']>5:return jsonify(error='No fresh camera frame available'),404
            return Response(record['bytes'],mimetype='image/jpeg',headers={'Cache-Control':'no-store','X-Frame-Age':str(round(time.time()-record['received_at'],2))})
    @app.get('/api/export/geojson')
    def export_geojson():
        snapshot=control.snapshot();mission=snapshot['mission'];features=[]
        if mission:
            features.append({'type':'Feature','geometry':mission['boundary'],'properties':{'kind':'search_boundary','name':mission['name'],'environment':mode}})
            features.extend({'type':'Feature','geometry':c['geometry'],'properties':{k:c[k] for k in ['id','drone_id','status','area_m2']}} for c in mission['cells'])
        features.extend({'type':'Feature','geometry':{'type':'Point','coordinates':[d['lon'],d['lat']]},'properties':{k:d[k] for k in ['id','kind','confidence','status','uncertainty_m','location_basis','environment']}} for d in snapshot['detections'] if d['lat'] is not None)
        return Response(json.dumps({'type':'FeatureCollection','features':features}),mimetype='application/geo+json',headers={'Content-Disposition':'attachment; filename="apexsentinel-mission.geojson"'})
    @app.get('/api/export/report.csv')
    def export_csv():
        output=io.StringIO();fields=['id','drone_id','kind','confidence','lat','lon','uncertainty_m','location_basis','status','review_note','sensor','environment']
        writer=csv.DictWriter(output,fieldnames=fields,extrasaction='ignore');writer.writeheader()
        for d in control.snapshot()['detections']:
            # Spreadsheet injection protection applies even to operator-written notes.
            writer.writerow({k: ("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in d.items() if k in fields})
        return Response(output.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename="apexsentinel-findings.csv"'})
    @app.get('/api/export/handover.json')
    def handover():
        state=control.snapshot()
        return Response(json.dumps({'exported_at':time.time(),'mode':mode,'mission':state['mission'],'detections':state['detections'],'tasks':state['tasks'],'audit':state['audit']},indent=2),mimetype='application/json',headers={'Content-Disposition':'attachment; filename="apexsentinel-handover.json"'})
    @app.get('/api/swarm/drones')
    def legacy_fleet():return jsonify(drones=control.snapshot()['drones'],note='Prototype state; legacy flight dispatch is disabled')
    @app.post('/api/swarm/command')
    @app.post('/api/swarm/distribute_mission')
    @app.post('/arm')
    @app.post('/takeoff')
    @app.post('/upload_mission')
    @app.post('/rc_override')
    def retired():return jsonify(error='Legacy physical dispatch is disabled. Use simulation mission controls or the loopback-only SITL harness.'),409
    @sio.on('connect')
    def connected():emit('state',control.snapshot())
    @app.get('/')
    def index():
        if (ROOT/'frontend/dist/index.html').exists():return send_from_directory(ROOT/'frontend/dist','index.html')
        return jsonify(message='Start the frontend with npm run dev in frontend/'),200
    @app.get('/assets/<path:filename>')
    def assets(filename):return send_from_directory(ROOT/'frontend/dist/assets',filename)
    if start_background:
        def loop():
            while True:
                control.tick();sio.emit('state',control.snapshot());sio.sleep(1)
        sio.start_background_task(loop)
        if os.getenv('MQTT_ENABLED')=='1':
            from transports import MQTTBridge
            bridge=MQTTBridge(control,ingest);app.extensions['mqtt_bridge']=bridge;bridge.start()
    return app,sio,control

if __name__=='__main__':
    app,sio,_=create_app(start_background=True)
    sio.run(app,host=os.getenv('APEX_HOST','127.0.0.1'),port=int(os.getenv('APEX_PORT','5050')),allow_unsafe_werkzeug=True,use_reloader=False)
