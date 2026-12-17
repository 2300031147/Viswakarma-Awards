"""Signed fleet dispatch. Network operations run outside the domain lock."""
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paho.mqtt.client as mqtt
from shared.flight_protocol import digest,envelope,verify,FLEET_VISIBILITY_SECONDS
from fleet_registry import FleetRegistry,live_fleet_labels
from separation import check_layers,check_corridors,conflicts,HORIZONTAL_SEPARATION_M

CHECKS=['Boundary, launch sites and transit routes reviewed','Airspace and ground area clear for this test','Frame, arm locks, propellers and batteries inspected','RC takeover, RTL home and FC failsafes checked','Operator ready to supervise every assigned aircraft']

class HardwareFlight:
    def __init__(self,control,enabled=False,key_file=None):
        self.control=control;self.enabled=bool(enabled and control.mode=='monitor');self.lock=threading.RLock()
        self.keys=json.loads(Path(key_file).read_text()) if self.enabled and key_file and Path(key_file).exists() else {}
        self.registry=FleetRegistry(control.store,key_file,self.keys)
        self.states={};self.pending={};self.phase='idle';self.error='';self.mission_id=None;self.prepared={};self.busy=False;self.cancel=threading.Event();self.client=None;self.last_action=None
        self.separation_alerts=[];self.separation_latched=False;self.retired_sessions={};self.link_diagnostics={'connected':False,'connect_count':0,'disconnect_count':0,'last_error':''}
        self.updating=set()
        self.expected_agent_build=hashlib.sha256((Path(__file__).resolve().parents[1]/'edge/flight_agent.py').read_bytes()).hexdigest()[:12]
        if self.enabled and not key_file:raise ValueError('Configure GCS flight-key storage before enabling hardware control')

    def start(self):
        if not self.enabled:return
        self.client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='apex-reviewed-flight-control')
        if os.getenv('MQTT_USERNAME'):self.client.username_pw_set(os.getenv('MQTT_USERNAME'),os.getenv('MQTT_PASSWORD'))
        self.client.on_connect=self.connected
        self.client.on_disconnect=self.disconnected
        self.client.max_queued_messages_set(64)
        self.client.on_message=self.message;self.client.reconnect_delay_set(1,15)
        self.client.connect_async(os.getenv('MQTT_BROKER','127.0.0.1'),int(os.getenv('MQTT_PORT','1883')),30);self.client.loop_start()
        threading.Thread(target=self.keepalive,daemon=True).start()

    def connected(self,client,userdata,flags,reason,properties):
        self.link_diagnostics['connected']=reason==0
        self.link_diagnostics['connect_count']+=1
        self.link_diagnostics['last_error']='' if reason==0 else str(reason)
        print('Flight MQTT connected:',str(reason),flush=True)
        if reason==0:client.subscribe([('apex/flight/+/status',1),('apex/flight/+/receipt',1)])

    def disconnected(self,client,userdata,flags,reason,properties):
        self.link_diagnostics.update(connected=False,last_error=str(reason))
        self.link_diagnostics['disconnect_count']+=1
        print('Flight MQTT disconnected:',str(reason),flush=True)

    def keepalive_once(self):
        with self.lock:states=copy.deepcopy(self.states)
        for drone_id,state in states.items():
            # Recovery probes do not make telemetry ready or bypass stale-data gates.
            if time.time()-state.get('received_at',0)>=FLEET_VISIBILITY_SECONDS:continue
            try:
                action='keepalive' if time.time()-state.get('received_at',0)<5 else 'status-probe'
                packet=envelope(drone_id,'command',{'action':action},self.keys[drone_id],ttl=6,session=state['session'])
                self.client.publish(f'apex/flight/{drone_id}/command',json.dumps(packet),qos=0)
            except (KeyError,ValueError,TypeError,OSError) as error:
                self.link_diagnostics['last_error']=str(error)[:180]

    def keepalive(self):
        while True:
            self.keepalive_once();time.sleep(1)

    def message(self,client,userdata,message):
        try:
            if message.retain or len(message.payload)>16000:return
            parts=message.topic.split('/')
            if len(parts)!=4 or parts[:2]!=['apex','flight'] or parts[3] not in ['status','receipt']:return
            drone_id=parts[2];kind=parts[3]
            packet=verify(json.loads(message.payload),self.keys[drone_id],drone_id,kind)
            if kind=='status':self.registry.observe(drone_id)
            with self.lock:
                if kind=='status':
                    now=time.time();previous=self.states.get(drone_id,{})
                    if packet['issued_at']<previous.get('issued_at',-math.inf) or packet['id']==previous.get('status_packet_id'):return
                    retired=self.retired_sessions.setdefault(drone_id,set())
                    if packet['session'] in retired:return
                    if previous.get('session') and previous['session']!=packet['session']:retired.add(previous['session'])
                    continuing=(now-previous.get('received_at',0)<5 and previous.get('fc_connected') and previous.get('session')==packet['session'])
                    connected_at=previous.get('connected_at',now) if continuing else now
                    self.states[drone_id]={**packet['payload'],'session':packet['session'],'received_at':now,'connected_at':connected_at,'issued_at':packet['issued_at'],'status_packet_id':packet['id']}
                elif kind=='receipt':
                    pending=self.pending.get(packet.get('command_id'))
                    if pending and pending['drone_id']==drone_id and pending['session']==packet['session']:
                        pending['result']=packet['payload'];pending['event'].set()
        except (ValueError,KeyError,TypeError,IndexError,OSError) as error:
            self.link_diagnostics['last_error']=str(error)[:180]
            return

    def snapshot(self):
        members=self.registry.members()
        with self.lock:
            agents={};now=time.time()
            for member in members:
                drone_id=member['drone_id']
                s=copy.deepcopy(self.states.get(drone_id,{}));s.update(name=member['name'],registered_name=member['name'],join_order=member['join_order'],joined_at=member['joined_at'])
                last_seen=s.get('received_at',member['joined_at'])
                if now-last_seen>FLEET_VISIBILITY_SECONDS:continue
                s['last_seen_at']=last_seen;s['offline_age_s']=round(max(0,now-last_seen),1)
                s['online']=now-s.get('received_at',0)<5;s['ready']=bool(s.get('ready') and s['online'])
                s['agent_update_status']=('current' if s.get('agent_build')==self.expected_agent_build else 'update-required') if s['online'] else 'offline-unverified'
                s.pop('session',None);s.pop('status_packet_id',None);agents[drone_id]=s
            labels=live_fleet_labels({key:{'connected':a['online'] and a.get('fc_connected',False),'connected_at':a.get('connected_at',a.get('received_at',0)),'registered_name':a['registered_name']} for key,a in agents.items()})
            for key,a in agents.items():a.update(labels[key])
            return {'transport':copy.deepcopy(self.link_diagnostics),'enabled':self.enabled,'phase':self.phase,'busy':self.busy,'error':self.error,'last_action':copy.deepcopy(self.last_action),'mission_id':self.mission_id,'agents':agents,'prepared':dict(self.prepared),'checks':CHECKS,'separation_alerts':copy.deepcopy(self.separation_alerts),'test_limits':'RTL missions; 3.3–196.9 ft altitude, 3.3–16.4 ft/s speed, 1640 ft maximum radius from launch'}

    def reconcile(self):
        self.check_separation()
        with self.lock:
            mission_id=self.mission_id;states=copy.deepcopy(self.states);phase=self.phase
        if not mission_id or phase not in ['searching','returning','completed']:return
        with self.control.lock:
            mission=self.control.missions.get(mission_id)
            if not mission:return
            for a in mission['assignments']:
                state=states.get(a['drone_id'],{})
                if time.time()-state.get('received_at',0)>5 or state.get('plan_hash')!=self.prepared.get(a['drone_id']):continue
                ids={w['cell_id'] for i,w in enumerate(a['route']) if i+3 in state.get('reached_items',[]) and w.get('cell_id')}
                for cell in mission['cells']:
                    if cell['id'] in ids:cell['status']='searched'
            mission['coverage_pct']=100*sum(c['status']=='searched' for c in mission['cells'])/len(mission['cells'])
            if all(states.get(a['drone_id'],{}).get('phase')=='completed' and time.time()-states[a['drone_id']]['received_at']<5 for a in mission['assignments']):
                mission['status']='completed'
            elif any(states.get(a['drone_id'],{}).get('phase')=='returning' for a in mission['assignments']):mission['status']='returning'
            self.control.store.put('missions',mission_id,mission)
        if mission['status']=='completed':
            with self.lock:self.phase='completed'

    def check_separation(self):
        with self.lock:
            if not self.enabled or not self.mission_id:return
            alerts=conflicts(self.states);self.separation_alerts=alerts
            if not alerts or self.separation_latched:return
            self.separation_latched=True;self.cancel.set();self.error='Predicted fleet separation conflict; search hold requested. Review before resuming.'
            ids=[k for k,s in self.states.items() if s.get('armed') and time.time()-s.get('received_at',0)<3 and s.get('navigation',{}).get('valid')]
        self.control.event('separation',self.error,'warning')
        with self.control.lock:
            mission=self.control.missions.get(self.mission_id)
            if mission:
                mission['status']='paused';self.control.store.put('missions',self.mission_id,mission)
        def hold():
            for drone_id in ids:
                try:self.send(drone_id,'hold',{},20)
                except Exception as error:self.control.event('separation',f'{drone_id}: hold unconfirmed: {error}','warning')
        threading.Thread(target=hold,daemon=True).start()

    def send(self,drone_id,action,payload=None,timeout=30):
        if not self.enabled or self.client is None:raise ValueError('Hardware command channel is disabled')
        with self.lock:
            if drone_id in self.updating and action not in ('land','rtl','hold','disarm','rc-release'):
                raise ValueError('Edge update in progress')
            state=self.states.get(drone_id,{})
            if time.time()-state.get('received_at',0)>5:raise ValueError(f'{drone_id}: signed agent status is stale or unavailable')
            if action not in ['hold','rtl','land','rc-release','disarm'] and any(p['drone_id']==drone_id for p in self.pending.values()):raise ValueError(f'{drone_id}: wait for the current FC operation')
            packet=envelope(drone_id,'command',{'action':action,**(payload or {})},self.keys[drone_id],session=state['session'])
            pending={'drone_id':drone_id,'session':state['session'],'event':threading.Event(),'result':None};self.pending[packet['id']]=pending
        try:
            receipt=self.client.publish(f'apex/flight/{drone_id}/command',json.dumps(packet),qos=1,retain=False);receipt.wait_for_publish(5)
            if not pending['event'].wait(timeout):raise TimeoutError(f'{drone_id}: command outcome unconfirmed. Review telemetry; do not assume it failed.')
            result=pending['result']
            if not result.get('ok'):raise ValueError(f'{drone_id}: '+result.get('error','FC rejected operation'))
            return result
        finally:
            with self.lock:self.pending.pop(packet['id'],None)

    def plan(self,mission_id):
        with self.control.lock:
            p=copy.deepcopy(self.control.missions.get(mission_id))
        if not p:raise ValueError('Mission not found')
        if p['environment']!='monitor' or p['end_action']!='RTL':raise ValueError('Select a physical monitoring plan ending in RTL')
        return p

    def begin(self,phase,job):
        with self.lock:
            if self.busy:raise ValueError('A fleet operation is already in progress')
            self.busy=True;self.phase=phase;self.error='';self.cancel.clear()
        def run():
            try:job()
            except Exception as error:
                with self.lock:self.phase='attention-required';self.error=str(error)
                self.control.event('hardware',str(error),'warning')
            finally:
                with self.lock:self.busy=False
        threading.Thread(target=run,daemon=True).start()
        return {'accepted':True,'phase':phase}

    def prepare(self,mission_id,checks=None):
        if not self.enabled:raise ValueError('Hardware channel is disabled')
        # Legacy clients may still submit their checklist; direct upload omits it.
        if checks is not None and (not isinstance(checks,list) or set(checks)!=set(CHECKS)):raise ValueError('Invalid legacy preflight checklist')
        plan=self.plan(mission_id)
        check_layers(plan,physical=True)
        with self.lock:
            if plan.get('allocation_mode')=='connected':
                connected={k for k,s in self.states.items() if s.get('fc_connected') and time.time()-s.get('received_at',0)<5}
                if connected!={a['drone_id'] for a in plan['assignments']}:raise ValueError('Connected fleet changed; regenerate the box allocation before upload')
            if any(s.get('armed') for s in self.states.values()):raise ValueError('Return and disarm the active fleet before uploading another mission')
            homes=[]
            for a in plan['assignments']:
                s=self.states.get(a['drone_id'],{})
                if not s.get('ready') or time.time()-s.get('received_at',0)>5:raise ValueError(f'{a["drone_id"]}: not ready; review agent blockers')
                nav=s.get('navigation',{})
                if not nav.get('valid') or nav.get('altitude_msl_m') is None:raise ValueError('Update all agents and obtain valid position telemetry for separation monitoring')
                home=s.get('launch_coordinate')
                if home:
                    for other in homes:
                        gap=math.hypot((home[0]-other[0])*111320,(home[1]-other[1])*111320*math.cos(math.radians(home[0])))
                        if gap<HORIZONTAL_SEPARATION_M:raise ValueError('Separate assigned launch positions by at least 5 ft')
                    homes.append(home)
            check_corridors(plan,self.states)
        def job():
            self.prepared={};self.mission_id=mission_id;self.separation_latched=False
            for a in plan['assignments']:
                if self.cancel.is_set():raise ValueError('Preparation cancelled')
                payload={**a,'speed_mps':plan['speed_mps'],'end_action':plan['end_action']}
                result=self.send(a['drone_id'],'upload',{'plan':payload},120)
                if result.get('plan_hash')!=digest(payload):raise ValueError('Agent verified a different mission')
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    with self.lock:s=copy.deepcopy(self.states.get(a['drone_id'],{}))
                    if s.get('plan_hash')==result['plan_hash'] and s.get('ready') and time.time()-s.get('received_at',0)<5:break
                    time.sleep(.1)
                else:raise ValueError(f'{a["drone_id"]}: upload acknowledged but fresh prepared status was not confirmed')
                with self.lock:self.prepared[a['drone_id']]=result['plan_hash']
            with self.lock:self.phase='prepared'
            self.control.event('hardware',f'Physical mission uploaded and read back: {mission_id}. Aircraft remain disarmed.')
        return self.begin('uploading',job)

    def mission_stage(self,assignments,action,payload,timeout):
        from concurrent.futures import ThreadPoolExecutor
        def run(a):
            if self.cancel.is_set():return a['drone_id'],{'error':'Fleet operation cancelled before dispatch'}
            try:return a['drone_id'],self.send(a['drone_id'],action,payload(a),timeout)
            except Exception as error:return a['drone_id'],{'error':str(error)}
        with ThreadPoolExecutor(max_workers=len(assignments)) as pool:return dict(pool.map(run,assignments))

    def recover_mission_start(self,assignments,stage):
        # Preparation has released no climb: ordinary ground disarm only.
        # Later failures request HOLD for airborne/unknown states; never force disarm.
        from concurrent.futures import ThreadPoolExecutor
        def recover(a):
            key=a['drone_id']
            with self.lock:state=copy.deepcopy(self.states.get(key,{}))
            grounded=time.time()-state.get('received_at',0)<3 and state.get('landed_state')==1
            action='disarm' if stage=='prepare' or grounded else 'hold'
            try:return key,{'action':action,'receipt':self.send(key,action,{},20)}
            except Exception as error:return key,{'action':action,'error':str(error)}
        with ThreadPoolExecutor(max_workers=len(assignments)) as pool:return dict(pool.map(recover,assignments))

    def launch(self,mission_id,confirmation):
        plan=self.plan(mission_id);assignments=plan['assignments']
        if confirmation!=f'LAUNCH {mission_id}':raise ValueError('Enter the exact fleet launch confirmation')
        with self.lock:
            if plan.get('allocation_mode')=='connected':
                connected={k for k,s in self.states.items() if s.get('fc_connected') and time.time()-s.get('received_at',0)<5}
                if connected!={a['drone_id'] for a in assignments}:raise ValueError('Connected fleet changed; regenerate and verify the allocation')
            if self.phase not in ['prepared','guided-hover'] or self.mission_id!=mission_id:raise ValueError('Upload and verify this mission before launch')
            for a in assignments:
                payload={**a,'speed_mps':plan['speed_mps'],'end_action':plan['end_action']};state=self.states.get(a['drone_id'],{})
                if self.prepared.get(a['drone_id'])!=digest(payload) or state.get('plan_hash')!=digest(payload) or time.time()-state.get('received_at',0)>5:raise ValueError('An assigned aircraft changed or has stale mission status')
            check_layers(plan,physical=True);check_corridors(plan,self.states)
            grounded=all(not self.states[a['drone_id']].get('armed') and self.states[a['drone_id']].get('ready') for a in assignments)
            hovering=self.phase=='guided-hover' and all(self.states[a['drone_id']].get('armed') and self.states[a['drone_id']].get('mode')=='GUIDED' and self.states[a['drone_id']].get('phase')=='manual-flight' and self.states[a['drone_id']].get('navigation',{}).get('valid') and self.states[a['drone_id']].get('altitude_m',-1)>=a['altitude_m']*.9 for a in assignments)
            if not grounded and not hovering:raise ValueError('Fleet must be entirely ready on the ground or entirely in verified GUIDED hover')
            for a in assignments:
                if not {'prepare-takeoff','takeoff','start-search'}.issubset(self.states[a['drone_id']].get('actions',[])):raise ValueError('Update every companion for staged fleet mission start')
        def job():
            with self.control.lock:
                self.control.active_id=mission_id;self.control.missions[mission_id]['status']='launching'
            stage='prepare'
            try:
                if grounded:
                    self.phase='arming-fleet'
                    results=self.mission_stage(assignments,'prepare-takeoff',lambda a:{'plan_hash':self.prepared[a['drone_id']],'altitude_m':a['altitude_m']},40)
                    if any('error' in r or not r.get('armed') or r.get('mode')!='GUIDED' or not r.get('takeoff_ready') for r in results.values()):raise ValueError('Fleet preparation failed: '+str(results))
                    self.control.event('hardware','All assigned FCs confirmed GUIDED and armed; releasing coordinated climbs')
                    stage='climb';self.phase='climbing-fleet';self.check_separation()
                    if self.cancel.is_set():raise ValueError('Fleet start cancelled before climb')
                    results=self.mission_stage(assignments,'takeoff',lambda a:{'plan_hash':self.prepared[a['drone_id']],'altitude_m':a['altitude_m'],'prepared_only':True},100)
                    heights={a['drone_id']:a['altitude_m'] for a in assignments}
                    if any('error' in result or result.get('mode')!='GUIDED' or result.get('altitude_m',-1)<heights[key]*.9 for key,result in results.items()):raise ValueError('A fleet climb is unconfirmed: '+str(results))
                stage='search';self.phase='starting-search';self.check_separation()
                if self.cancel.is_set():raise ValueError('Fleet start cancelled before AUTO')
                self.control.event('hardware','All assigned aircraft at takeoff height; releasing AUTO search together')
                results=self.mission_stage(assignments,'start-search',lambda a:{'plan_hash':self.prepared[a['drone_id']]},35)
                if any('error' in result or result.get('mode')!='AUTO' for result in results.values()):raise ValueError('AUTO search is not confirmed for the complete fleet: '+str(results))
                with self.lock:self.phase='searching'
                with self.control.lock:
                    self.control.missions[mission_id]['status']='active';self.control.store.put('missions',mission_id,self.control.missions[mission_id])
            except Exception as error:
                self.cancel.set();recovery=self.recover_mission_start(assignments,stage)
                self.control.event('hardware',f'Fleet start stopped during {stage}: {error}; recovery receipts: {recovery}','warning')
                with self.control.lock:
                    self.control.missions[mission_id]['status']='paused';self.control.store.put('missions',mission_id,self.control.missions[mission_id])
                raise ValueError(f'Fleet start stopped during {stage}; inspect every aircraft. {error}') from error
        return self.begin('launching',job)

    def fleet_takeoff(self,ids,details):
        """Concurrent GUIDED climbs, only against a verified fleet allocation."""
        from concurrent.futures import ThreadPoolExecutor
        plan=self.plan(self.mission_id)
        assignments=plan['assignments']
        with self.lock:
            if self.busy or self.phase!='prepared':raise ValueError('Review and upload a fleet plan before fleet Takeoff')
            if set(ids)!={a['drone_id'] for a in assignments}:raise ValueError('Fleet changed; review and upload a new allocation')
            altitude=details.get('altitude_m')
            if isinstance(altitude,bool) or not isinstance(altitude,(float,int)) or not math.isfinite(altitude) or abs(altitude-min(a['altitude_m'] for a in assignments))>.05:
                raise ValueError('Takeoff base height must match the reviewed mission base height; assigned layers are used')
            for a in assignments:
                s=self.states.get(a['drone_id'],{})
                if 'prepare-takeoff' not in s.get('actions',[]):raise ValueError('Update every companion script before coordinated fleet takeoff')
                expected=digest({**a,'speed_mps':plan['speed_mps'],'end_action':plan['end_action']})
                if s.get('armed') or not s.get('ready') or time.time()-s.get('received_at',0)>5 or s.get('plan_hash')!=expected or self.prepared.get(a['drone_id'])!=expected:
                    raise ValueError('Every aircraft must be grounded, disarmed, ready and have the verified upload')
            check_layers(plan,physical=True);check_corridors(plan,self.states)
        request_id=uuid.uuid4().hex
        def job():
            with self.lock:self.last_action={'request_id':request_id,'action':'takeoff','status':'queued','targets':ids}
            def prepare(a):
                try:return a['drone_id'],self.send(a['drone_id'],'prepare-takeoff',{'altitude_m':a['altitude_m']},40)
                except Exception as error:return a['drone_id'],{'error':str(error)}
            with ThreadPoolExecutor(max_workers=len(assignments)) as pool:prepared=dict(pool.map(prepare,assignments))
            if self.cancel.is_set() or any('error' in r or not r.get('armed') or r.get('mode')!='GUIDED' or not r.get('takeoff_ready') for r in prepared.values()):
                # Native ground-only disarm: no forced disarm and no climb release.
                for key in ids:
                    try:prepared[key]['cleanup']=self.send(key,'disarm',{},15)
                    except Exception as error:prepared[key]['cleanup_error']=str(error)
                with self.lock:self.last_action={'request_id':request_id,'action':'takeoff','status':'finished','targets':ids,'results':{k:{**r,'error':r.get('error','Fleet preparation failed; no climb released')} for k,r in prepared.items()}}
                raise ValueError('Fleet arming preparation failed; no takeoff commands sent. Check ground disarm acknowledgements')
            self.control.event('hardware','All selected FCs confirmed GUIDED and armed; releasing concurrent climb commands')
            def climb(a):
                if self.cancel.is_set():return a['drone_id'],{'error':'Fleet takeoff cancelled before dispatch'}
                try:return a['drone_id'],self.send(a['drone_id'],'takeoff',{'altitude_m':a['altitude_m'],'prepared_only':True},100)
                except Exception as error:return a['drone_id'],{'error':str(error)}
            with ThreadPoolExecutor(max_workers=len(assignments)) as pool:results=dict(pool.map(climb,assignments))
            with self.lock:
                self.last_action={'request_id':request_id,'action':'takeoff','status':'finished','targets':ids,'results':results}
                self.phase='guided-hover' if not any('error' in r for r in results.values()) else 'attention-required'
                if self.phase=='attention-required':self.error='Partial or unconfirmed fleet takeoff; inspect each aircraft and use HOLD/RTL as appropriate'
            self.control.event('hardware',f'Concurrent TAKEOFF results: {results}')
        result=self.begin('taking-off',job)
        return {**result,'request_id':request_id,'targets':ids,'action':'takeoff'}

    def action(self,action,target,clear=False,details=None):
        supported=['hold','resume','rtl','land','arm','disarm','takeoff','set-mode','servo-open','servo-close','rc-test','rc-release','clear-mission','indoor-mode','outdoor-mode','bench-arm-test','bench-arm']
        if action not in supported:raise ValueError('Unsupported physical action')
        if action=='resume':
            with self.lock:
                if self.separation_alerts:raise ValueError('Resolve the predicted separation conflict before resuming')
                self.separation_latched=False
        if action=='land' and clear is not True:raise ValueError('Review and confirm the landing area')
        if action in ['hold','rtl','land']:self.cancel.set()
        with self.lock:
            ids=[d for d,s in self.states.items() if time.time()-s.get('received_at',0)<5 and (target=='ALL' or d==target) and (action not in ['hold','resume','rtl','land'] or s.get('armed'))]
            for drone_id in ids:
                if action not in self.states[drone_id].get('actions',['hold','resume','rtl','land']):raise ValueError(f'{drone_id}: update the Pi flight agent to use {action}')
        if not ids:raise ValueError('No eligible selected aircraft has fresh signed status')
        details=details or {}
        if action=='takeoff' and len(ids)>1:
            return self.fleet_takeoff(ids,details)
        if action=='indoor-mode' and details.get('bench_rc_profile','low-throttle') not in ['low-throttle','spring-centred','gps-rc-bench']:raise ValueError('Unknown bench RC profile')
        if action=='indoor-mode' and type(details.get('compass_override',False)) is not bool:raise ValueError('Compass override must be true or false')
        if action=='indoor-mode' and details.get('compass_override') and details.get('bench_rc_profile')!='gps-rc-bench':raise ValueError('Compass override requires the GPS/RC props-off profile')
        extra={k:details[k] for k in ['mode','altitude_m','channels','props_removed','bench_rc_profile','compass_override'] if k in details};extra['landing_area_clear']=clear
        if action in ['indoor-mode','bench-arm-test','bench-arm'] and details.get('props_removed') is not True:raise ValueError('Confirm all propellers removed for indoor bench testing')
        request_id=uuid.uuid4().hex
        with self.lock:self.last_action={'request_id':request_id,'action':action,'status':'queued','targets':ids}
        def run():
            results={}
            if action=='bench-arm-test':
                from concurrent.futures import ThreadPoolExecutor
                def bench(drone_id):
                    try:return drone_id,self.send(drone_id,action,extra,timeout=50)
                    except Exception as error:return drone_id,{'error':str(error)}
                with ThreadPoolExecutor(max_workers=min(32,len(ids))) as pool:results.update(pool.map(bench,ids))
            for drone_id in ids:
                if action=='bench-arm-test':continue
                try:
                    results[drone_id]=self.send(drone_id,action,extra,timeout=100 if action=='takeoff' else 25)
                    if action=='clear-mission':
                        with self.lock:self.prepared.pop(drone_id,None);self.phase='idle'
                except Exception as error:results[drone_id]={'error':str(error)}
            failed=any('error' in result for result in results.values())
            self.control.event('hardware',f'{action.upper()} results: {results}','warning' if failed else 'info')
            with self.lock:
                # An older completion must not overwrite a newer operator request.
                # Ordinary command failures belong to their receipt, not the
                # persistent mission/separation error banner.
                if self.last_action and self.last_action.get('request_id')==request_id:
                    self.last_action={'request_id':request_id,'action':action,'status':'finished','targets':ids,'results':results}
        threading.Thread(target=run,daemon=True).start()
        return {'accepted':True,'request_id':request_id,'targets':ids,'action':action,'status':'queued; watch FC acknowledgement in the mission log'}
