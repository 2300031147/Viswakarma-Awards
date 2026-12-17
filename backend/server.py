"""ApexSentinel local prototype service: simulation or telemetry monitoring, never live actuation."""
import base64
import csv
import io
import json
import os
import sys
import secrets
import threading
import time
from pathlib import Path
from functools import wraps
from flask import Flask, request, jsonify, Response, send_from_directory
from flask_socketio import SocketIO, emit
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from docker_logs import install_process_capture, query_docker_logs
install_process_capture()
from mission_control import MissionControl
from storage import Store
from planner import number


def create_app(database=None, mode=None, start_background=False):
    install_process_capture()
    mode=mode or os.getenv('APEX_MODE','simulation')
    if mode not in ['simulation','monitor','sitl']:raise ValueError('APEX_MODE must be simulation, monitor or sitl')
    app=Flask(__name__,static_folder=str(ROOT/'frontend/dist'),static_url_path='/assets-build')
    app.config['MAX_CONTENT_LENGTH']=2*1024*1024
    ports={'5173','5050',os.getenv('APEX_PORT','5050')}
    allowed=[f'http://{host}:{port}' for host in ['127.0.0.1','localhost'] for port in ports]
    sio=SocketIO(app,async_mode='threading',cors_allowed_origins=allowed,logger=False,engineio_logger=False,max_http_buffer_size=2*1024*1024)
    try:simulation_count=int(os.getenv('APEX_SIM_DRONES','3'))
    except ValueError:raise ValueError('APEX_SIM_DRONES must be a positive integer') from None
    control=MissionControl(Store(database or os.getenv('APEX_DB',str(ROOT/'.runtime'/f'{mode}.db'))),mode,simulation_count=simulation_count)
    app.extensions.update(control=control,socketio=sio)
    from hardware_flight import HardwareFlight
    hardware=HardwareFlight(control,os.getenv('APEX_FLIGHT_CONTROL')=='1',os.getenv('APEX_FLIGHT_KEYS'))
    control.hardware=hardware;app.extensions['hardware_flight']=hardware
    if start_background:hardware.start()
    if start_background and hardware.enabled and os.getenv('APEX_FLEET_ENROLLMENT')=='1':
        from fleet_registry import start_enrollment
        app.extensions['fleet_enrollment']=start_enrollment(hardware.registry,os.environ['APEX_FLEET_JOIN_TOKEN_FILE'],os.getenv('APEX_FLEET_HOST','100.99.48.29'),int(os.getenv('APEX_FLEET_PORT','5052')),os.environ['APEX_FLEET_CERT'],os.environ['APEX_FLEET_TLS_KEY'])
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
    @app.get('/api/simulation/sitl-run')
    def sitl_run():
        report=ROOT/'qa/sitl-results.json'
        tracks=[ROOT/'qa'/f'sitl-track-{i}.json' for i in range(1,4)]
        if not report.exists() or not all(p.exists() for p in tracks):return jsonify(error='Run scripts/test_sitl.py to record a virtual flight first'),404
        return jsonify(report=json.loads(report.read_text()),tracks=[json.loads(p.read_text()) for p in tracks])
    @app.get('/api/health')
    def health():return jsonify(status='ok',mode=mode,version='2.4.0-prototype',hardware_commands_enabled=hardware.enabled)
    @app.get('/api/docker/logs')
    def docker_logs_route():
        service=request.args.get('service','all')
        search=request.args.get('search','')
        limit=request.args.get('limit','500')
        return jsonify(query_docker_logs(service=service,search=search,limit=limit)),200,{'Cache-Control':'no-store'}
    def flight_body():
        origin=request.headers.get('Origin')
        if origin and origin not in allowed:raise ValueError('Flight controls require the local GCS origin')
        if not request.is_json:raise ValueError('Flight controls require JSON')
        return body()
    @app.post('/api/hardware/prepare')
    def hardware_prepare():
        d=flight_body();return jsonify(hardware.prepare(d.get('mission_id'),d.get('checks'))),202
    @app.post('/api/hardware/launch')
    def hardware_launch():
        d=flight_body();return jsonify(hardware.launch(d.get('mission_id'),d.get('confirmation'))),202
    @app.post('/api/hardware/action')
    def hardware_action():
        d=flight_body();return jsonify(hardware.action(d.get('action'),d.get('target','ALL'),d.get('landing_area_clear',False),d)),202
    @app.post('/api/hardware/indoor')
    def hardware_indoor():
        d=flight_body()
        if type(d.get('enabled')) is not bool:raise ValueError('Indoor enabled must be true or false')
        return jsonify(hardware.action('indoor-mode' if d['enabled'] else 'outdoor-mode',d.get('target','ALL'),False,d)),202
    @app.get('/api/state')
    def state():return jsonify(control.snapshot())
    @app.get('/api/fleet')
    def fleet():return jsonify(members=hardware.registry.members(),next_join_order=hardware.registry.next_number)
    @app.post('/api/missions')
    def create_plan():
        result=control.create_plan(body());broadcast();return jsonify(result),201
    @app.get('/api/missions/<mission_id>')
    def saved_plan(mission_id):
        with control.lock:
            plan=control.missions.get(mission_id)
            if not plan:return jsonify(error='Mission not found'),404
            return jsonify(plan)
    @app.post('/api/missions/<mission_id>/start')
    def start(mission_id):
        data=body();result=control.start(mission_id,data.get('checks',[]),review_required=data.get('direct_start') is not True);broadcast();return jsonify(result)
    @app.post('/api/mission/action')
    def action():
        result=control.action(body().get('action'));broadcast();return jsonify(result)
    @app.post('/api/simulation/replan')
    def retry_recovery():
        result=control.retry_recovery();broadcast();return jsonify(result)
    @app.post('/api/simulation/command')
    def simulation_command():
        result=control.simulation_command(body());broadcast();return jsonify(result)
    @app.post('/api/simulation/clear-mission')
    def clear_simulation_mission():
        d=body()
        with control.lock:
            if mode!='simulation':raise ValueError('Use the signed FC clear command for hardware')
            mission=control.missions.get(d.get('mission_id'))
            if not mission:raise ValueError('Select a saved virtual mission')
            if any(control.drones[a['drone_id']]['telemetry']['armed'] for a in mission['assignments']):raise ValueError('Land and disarm all assigned aircraft before clearing')
            mission['status']='cleared';control.store.put('missions',mission['id'],mission)
            if control.active_id==mission['id']:control.active_id=None
            control.event('command','Virtual FC mission cleared; draft coordinates are unchanged')
        broadcast();return jsonify(accepted=True)
    @app.post('/api/simulation/aircraft-event')
    def aircraft_event():
        data=body();result=control.aircraft_event(data.get('drone_id'),data.get('event'),data.get('note',''),data.get('region_clear',False));broadcast();return jsonify(result)
    @app.post('/api/simulation/navigation')
    def navigation_fault():
        d=body();result=control.navigation_fault(d.get('drone_id'),d.get('enabled'),d.get('profile'));broadcast();return jsonify(result)
    @app.get('/api/navigation/evidence')
    def navigation_evidence():
        folder=ROOT/'qa/navigation'
        reports={name:json.loads((folder/name).read_text()) for name in ['sitl-results.json','scenario-results.json'] if (folder/name).exists()}
        return jsonify(reports=reports)
    @app.post('/api/navigation/replay')
    def navigation_replay():
        from navigation import replay_history
        d=body();index=int(number(d.get('aircraft',1),'Recorded aircraft',1,3))
        path=ROOT/'qa'/f'sitl-track-{index}.json'
        if not path.exists():raise ValueError('Record an initial SITL flight first')
        return jsonify(replay_history(json.loads(path.read_text()),d.get('start_s',60),d.get('duration_s',10)))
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
                if (drone_id not in control.drones and not hardware.registry.metadata(drone_id)) or sensor not in ['rgb','thermal']:raise ValueError('Register an aircraft and select rgb or thermal')
                captured=number(data.get('timestamp'),'Frame timestamp',time.time()-5,time.time()+1)
                encoded=data.get('jpeg_base64','')
                if not isinstance(encoded,str) or len(encoded)>1_500_000:raise ValueError('Frame exceeds the prototype frame-size limit')
                try:frame=base64.b64decode(encoded,validate=True)
                except Exception:raise ValueError('Invalid base64 frame') from None
                if not frame.startswith(b'\xff\xd8') or not frame.endswith(b'\xff\xd9'):raise ValueError('Frame must be a JPEG')
                inference=data.get('inference_enabled')
                if inference is not None and type(inference) is not bool:raise ValueError('inference_enabled must be boolean')
                previous=control.frames.get((drone_id,sensor))
                if previous and captured<previous.get('captured_at',0):return {'accepted':False,'reason':'out_of_order'}
                control.frames[(drone_id,sensor)]={'bytes':frame,'received_at':time.time(),'captured_at':captured,'inference_enabled':inference,'model_name':str(data.get('model_name',''))[:80]}
                return {'accepted':True}
            raise ValueError('Ingest type must be telemetry, detection or frame')
    app.extensions['ingest']=ingest
    app.extensions['desktop_ingest']=ingest
    @app.post('/api/ingest')
    @guarded
    def ingest_route():
        data=body();result=ingest(data,data.get('transport','mqtt'));broadcast();return jsonify(result)
    @app.get('/api/drones/<drone_id>/frame')
    def frame(drone_id):
        sensor=request.args.get('sensor','rgb')
        if sensor not in ['rgb','thermal']:raise ValueError('Select rgb or thermal')
        with control.lock:
            record=control.frames.get((drone_id,sensor))
            age=max(time.time()-record['received_at'],time.time()-record.get('captured_at',record['received_at'])) if record else None
            if age is None or age>5:return jsonify(error='No fresh camera frame available'),404
            return Response(record['bytes'],mimetype='image/jpeg',headers={'Cache-Control':'no-store','X-Frame-Age':str(round(max(0,age),2))})
    @app.get('/api/cameras')
    def cameras():
        snapshot=control.snapshot();now=time.time()
        fleet={d['id']:d['name'] for d in snapshot['drones']}
        fleet.update({key:a['name'] for key,a in snapshot['hardware'].get('agents',{}).items()})
        with control.lock:
            for (drone_id,_),record in control.frames.items():
                if now-record['received_at']<=600:
                    member=hardware.registry.metadata(drone_id)
                    fleet.setdefault(drone_id,member.get('name',drone_id) if member else drone_id)
            feeds=[]
            for drone_id,name in fleet.items():
                for sensor in ['rgb','thermal']:
                    record=control.frames.get((drone_id,sensor),{});received=record.get('received_at')
                    age=max(0,now-received,now-record.get('captured_at',received)) if received is not None else None
                    fresh=age is not None and age<=5
                    feeds.append({'drone_id':drone_id,'drone_name':name,'sensor':sensor,'status':'connected' if fresh else 'stale' if received is not None else 'unavailable','frame_age_s':round(age,1) if age is not None else None,'received_at':received,'captured_at':record.get('captured_at'),'inference_enabled':record.get('inference_enabled') if fresh else None,'model_name':record.get('model_name','') if fresh else ''})
        return jsonify(feeds=feeds,connected_count=sum(f['status']=='connected' for f in feeds),drone_count=len(fleet),simulation=mode=='simulation',preview_interval_s=2),200,{'Cache-Control':'no-store'}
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
                control.tick();hardware.reconcile();sio.emit('state',control.snapshot());sio.sleep(1)
        sio.start_background_task(loop)
        if os.getenv('MQTT_ENABLED')=='1':
            from transports import MQTTBridge
            bridge=MQTTBridge(control,ingest);app.extensions['mqtt_bridge']=bridge;bridge.start()
    return app,sio,control

if __name__=='__main__':
    app,sio,_=create_app(start_background=True)
    sio.run(app,host=os.getenv('APEX_HOST','127.0.0.1'),port=int(os.getenv('APEX_PORT','5050')),allow_unsafe_werkzeug=True,use_reloader=False)
