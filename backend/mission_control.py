"""Persistent GCS domain service. Flight commands are never forwarded to real aircraft."""
import copy
import math
import threading
import time
import uuid
from shared.flight_protocol import FLEET_VISIBILITY_SECONDS
from fleet_registry import live_fleet_labels
from datetime import datetime, timezone
from planner import plan_mission, number
from recovery import redistribute
import simulation_navigation as simnav

COLORS = ['#43b8d8', '#70c9a6', '#edb85f', '#a8a2ec']
DEMO_BOUNDARY = [[80.6448,16.5082],[80.6506,16.5082],[80.6510,16.5047],[80.6450,16.5047]]
CHECKS = ['Boundary and assignments reviewed', 'Airspace and site clearance simulated', 'Arm retention / propulsion checks simulated', 'Battery reserve and return route reviewed', 'GPS and both telemetry paths available', 'Operator and responder team briefed']

def stamp():
    return datetime.now(timezone.utc).isoformat()

def identifier(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:12]}'

def require_id(value):
    if not isinstance(value, str) or not value or len(value)>64 or not all(c.isalnum() or c in '-_' for c in value):
        raise ValueError('Invalid drone ID')
    return value

class MissionControl:
    def __init__(self, store, mode='simulation', clock=time.time, simulation_count=3):
        if isinstance(simulation_count,bool) or not isinstance(simulation_count,int) or simulation_count<1:raise ValueError('Simulation fleet size must be a positive integer')
        self.simulation_count=simulation_count
        self.store, self.mode, self.clock = store, mode, clock
        self.lock = threading.RLock()
        self.drones = {d['id']:d for d in store.all('drones') if (d.get('source')=='simulation') == (mode=='simulation')}
        self.missions = {m['id']:m for m in store.all('missions') if m.get('environment', 'simulation')==mode}
        self.detections = {d['id']:d for d in store.all('detections') if d.get('environment', 'simulation')==mode}
        self.tasks = {t['id']:t for t in store.all('tasks') if t.get('environment', 'simulation')==mode}
        self.audit = [e for e in store.all('audit') if e.get('environment','simulation')==mode][-1000:]
        self.active_id = next((m['id'] for m in reversed(list(self.missions.values())) if m['status'] in ['active','paused','returning']), None)
        self.sim_tick = 0
        self.last_tick = self.clock()
        self.faults = {r['id']:r['paths'] for r in store.all('simulation_faults') if r.get('environment')==mode}
        self.frames = {}
        self.connection = {'mqtt': 'disabled', 'radio': 'awaiting data', 'last_error': None}
        # Restart never silently resumes a previous simulation run.
        if self.active_id:
            self.missions[self.active_id]['status'] = 'paused'
        if mode == 'simulation' and not self.drones:
            self.seed()

    def event(self, kind, message, level='info', **extra):
        record = {'id':identifier('evt'), 'timestamp':stamp(), 'kind':kind, 'message':message, 'level':level, 'environment':self.mode, **extra}
        self.audit.append(record)
        self.audit = self.audit[-1000:]
        self.store.put('audit',record['id'],record)
        return record

    def seed(self):
        now=self.clock()
        for i in range(self.simulation_count):
            name=f'Sentinel {i+1:02}'
            drone_id=f'apex-{i+1:02}'
            d={'id':drone_id,'name':name,'color':COLORS[i%len(COLORS)], 'source':'simulation','last_capture':now,
               'links':{'mqtt':{'last_received':now},'radio':{'last_received':now}},
               'telemetry':{'lat':16.5064+(i%3)*.0002,'lon':80.6473,'altitude_m':0,'battery_pct':92-(i%3)*4,'voltage_v':24.3-(i%3)*.1,'speed_mps':0,'heading_deg':0,'gps_sats':18+i%8,'gps_fix':3,'mode':'STANDBY','armed':False},
               'track':[], 'sensor':{'rgb':'simulated','thermal':'simulated','compute':'VENTUNO Q','camera':'C12'},'last_seq':-1,'progress':{'index':0,'distance_m':0}}
            self.drones[drone_id]=d;self.store.put('drones',drone_id,d)
        base_altitude,layer=45,5
        concurrent=int((120-base_altitude)//layer)+1
        plan=self.create_plan({'name':'Krishna sector · training exercise', 'boundary':DEMO_BOUNDARY, 'spacing_m':55,'altitude_m':base_altitude,'altitude_step_m':layer,'speed_mps':5,'drone_ids':list(self.drones)[:concurrent]})
        self.start(plan['id'],CHECKS)
        active={a['drone_id'] for a in plan['assignments']}
        for key,d in self.drones.items():
            if key not in active:d['mission_state']='standby';self.store.put('drones',key,d)
        self.event('exercise',f'Training scenario loaded: {len(self.drones)} registered aircraft, {len(plan["assignments"])} assigned; remaining aircraft are grounded standby. All telemetry and detections are simulated.')
        examples=[('person',.94,80.64635,16.5068,'rgb'),('fire',.91,80.6495,16.5057,'thermal'),('person',.78,80.648,16.5073,'thermal')]
        for i,(kind,confidence,lon,lat,sensor) in enumerate(examples):
            self.ingest_detection({'id':f'demo-finding-{i+1}', 'drone_id':list(self.drones)[i%len(self.drones)], 'kind':kind,'confidence':confidence,'lon':lon,'lat':lat,'sensor':sensor,'uncertainty_m':12,'location_basis':'scenario ground truth','timestamp':now}, 'simulation')

    def snapshot(self):
        with self.lock:
            now=self.clock(); drones=[]
            hardware=self.hardware.snapshot() if hasattr(self,'hardware') else {'enabled':False}
            for drone in self.drones.values():
                d=copy.deepcopy(drone)
                last_contact=max([v.get('last_received',0) for v in d['links'].values()]+[hardware.get('agents',{}).get(d['id'],{}).get('last_seen_at',0)])
                if self.mode!='simulation' and now-last_contact>FLEET_VISIBILITY_SECONDS:continue
                for path in ['mqtt','radio']:
                    age=now-d['links'].get(path,{}).get('last_received',0)
                    d['links'].setdefault(path,{})['age_s']=round(max(0,age),1)
                    d['links'][path]['healthy']=age<5
                d['age_s']=round(max(0,now-d.get('last_capture',0)),1)
                d['online']=any(v['healthy'] for v in d['links'].values()) and d['age_s']<10 and d.get('mission_state')!='unavailable'
                d['health']='offline' if not d['online'] else ('rf-only' if not d['links']['mqtt']['healthy'] else ('degraded' if not d['links']['radio']['healthy'] else 'nominal'))
                if d['telemetry'].get('battery_pct',100)<25 and d['online']:d['health']='low-battery'
                if d.get('mission_state') in ['unavailable','retired','returning']:d['health']=d['mission_state']
                d['track']=d.get('track',[])[-120:]
                d['navigation_ready']=bool(d.get('navigation_history')) and d['telemetry'].get('gps_fix',0)>=3 and d['telemetry'].get('armed',False)
                d['map_position_valid']=self.mode=='simulation' or bool(d['online'] and d['age_s']<5 and d.get('navigation',{}).get('usable'))
                d.pop('_navigation_truth',None);d.pop('navigation_history',None)
                if self.mode!='simulation' and hasattr(self,'hardware'):
                    member=self.hardware.registry.metadata(d['id'])
                    if member:d.update(name=member['name'],join_order=member['join_order'],joined_at=member['joined_at'])
                drones.append(d)
            if self.mode!='simulation':drones.sort(key=lambda d:d.get('join_order',float('inf')))
            mission=self.missions.get(self.active_id) if self.active_id else next(iter(reversed(list(self.missions.values()))),None)
            connected_ids={d['id'] for d in drones if d['online']}
            connected_ids.update(k for k,s in hardware.get('agents',{}).items() if s.get('online') and s.get('fc_connected'))
            if self.mode!='simulation':
                views={d['id']:{'connected':d['id'] in connected_ids,'connected_at':d.get('connected_at',0),'registered_name':d['name']} for d in drones}
                for key,a in hardware.get('agents',{}).items():
                    views[key]={'connected':key in connected_ids,'connected_at':views.get(key,{}).get('connected_at') or a.get('connected_at',a.get('received_at',0)),'registered_name':a['registered_name']}
                labels=live_fleet_labels(views)
                for d in drones:d.update(labels[d['id']])
                for key,a in hardware.get('agents',{}).items():a.update(labels[key])
            return copy.deepcopy({'server_time':now,'mode':self.mode,'simulation_rate':4,'connected_drone_count':len(connected_ids),'hardware_commands_enabled':hardware['enabled'],'hardware':hardware,'drones':drones,'mission':mission,
                     'missions':[{'id':m['id'],'name':m['name'],'status':m['status'],'created_at':m['created_at']} for m in reversed(list(self.missions.values()))],
                     'detections':list(reversed(list(self.detections.values()))),'tasks':list(reversed(list(self.tasks.values()))),'audit':list(reversed(self.audit[-150:])),
                     'connections':self.connection,'preflight_checks':CHECKS,'faults':self.faults})

    def create_plan(self,data):
        with self.lock:
            snapshot=self.snapshot();data=copy.deepcopy(data)
            eligible=[d['id'] for d in snapshot['drones'] if d['online'] and d['telemetry'].get('battery_pct',0)>=25 and d['telemetry'].get('gps_fix',0)>=3]
            if self.mode=='monitor':
                eligible=list(dict.fromkeys(eligible+[key for key,a in snapshot['hardware'].get('agents',{}).items() if a.get('online') and a.get('fc_connected') and (a.get('battery_pct') or 0)>=25 and (a.get('gps_fix') or 0)>=3]))
            if data.get('fleet_mode')=='connected':
                if self.mode=='monitor':
                    eligible=[k for k,a in snapshot['hardware'].get('agents',{}).items() if a.get('online') and a.get('fc_connected')]
                else:eligible=[d['id'] for d in snapshot['drones'] if d['online']]
                if not eligible:raise ValueError('Connect at least one aircraft before allocating a search area')
                data['drone_ids']=eligible
            data['_launch_coordinates']={d['id']:[d['telemetry']['lon'],d['telemetry']['lat']] for d in snapshot['drones'] if d['online'] and d['telemetry'].get('gps_fix',0)>=3}
            for key,a in snapshot['hardware'].get('agents',{}).items():
                nav=a.get('navigation',{})
                if a.get('online') and nav.get('valid'):data['_launch_coordinates'][key]=[nav['lon'],nav['lat']]
            for key in ['_launch_nearest','_launch_axis','_try_spacing_alternatives']:data.pop(key,None)
            data['_enforce_corridor_spacing']=self.mode=='monitor'
            plan=plan_mission(data,eligible)
            if self.mode=='monitor':
                plan['launch_policy']='staged-concurrent'
                for assignment in plan['assignments']:assignment['launch_delay_s']=0
            from separation import check_layers
            plan['separation']=check_layers(plan)
            plan['allocation_mode']=data.get('fleet_mode','selected')
            plan['fleet_ids']=[a['drone_id'] for a in plan['assignments']]
            if self.mode=='monitor' and any(a['altitude_m']>60 for a in plan['assignments']):
                raise ValueError('This fleet exceeds the 60 m hardware test ceiling at these heights; lower the base altitude or reduce the fleet before planning')
            plan.update(id=identifier('msn'),created_at=stamp(),environment=self.mode)
            plan['simulation_only']=self.mode=='simulation'
            self.missions[plan['id']]=plan;self.store.put('missions',plan['id'],plan)
            self.event('planning',f"Plan saved: {plan['name']} · {len(plan['cells'])} cells across {len(plan['assignments'])} aircraft")
            return copy.deepcopy(plan)

    def start(self,mission_id,checks,review_required=True):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Physical mission dispatch is disabled. Use the SITL test harness for virtual autopilot execution.')
            if review_required and (not isinstance(checks,list) or any(not isinstance(c,str) for c in checks) or set(checks)!=set(CHECKS)):raise ValueError('Complete all preflight review items')
            mission=self.missions.get(mission_id)
            if not mission:raise ValueError('Mission not found')
            if mission['status'] not in ['draft','paused']:raise ValueError('Only draft or paused missions can start')
            if self.active_id and self.active_id!=mission_id and self.missions[self.active_id]['status'] in ['active','paused','returning']:
                raise ValueError('Return the current fleet before starting another mission')
            ready={d['id']:d for d in self.snapshot()['drones'] if d['online'] and d['telemetry'].get('battery_pct',0)>=25 and d['telemetry'].get('gps_fix',0)>=3}
            if self._recovery(mission)['awaiting_confirmation']:raise ValueError('Resolve contact-loss clearance before resuming')
            if any(self.drones[a['drone_id']].get('navigation_hold') for a in mission['assignments'] if self.drones[a['drone_id']].get('mission_state') not in ['retired','unavailable']):raise ValueError('Restore trustworthy navigation before resuming')
            if self._recovery(mission)['blocked_reason']:raise ValueError('Coverage recovery is blocked; re-evaluate the remaining fleet before resuming')
            assigned=[a for a in mission['assignments'] if a.get('status')!='excluded' and (mission['status']=='draft' or self.drones[a['drone_id']].get('mission_state','searching')=='searching')]
            if not assigned or any(c['drone_id'] is None for c in mission['cells'] if c['status']!='searched'):raise ValueError('Unassigned cells or no remaining searchable aircraft; mission must stay held')
            if any(a['drone_id'] not in ready for a in assigned):raise ValueError('An assigned aircraft is stale, low on battery or missing a GPS fix')
            if mission['status']=='draft':
                for a in mission['assignments']:
                    drone=self.drones[a['drone_id']];drone['progress']={'index':0,'distance_m':0,'delay':a['launch_delay_s']}
                    c=a['route'][0]['coordinate'];drone['telemetry'].update(lon=c[0],lat=c[1],altitude_m=a['altitude_m'],mode='AUTO',armed=True)
                    drone['navigation_history']=[];drone['nav_sim_time']=0.;drone.pop('navigation_hold',None)
                    drone['track']=[];drone['home_coordinate']=list(c);drone['visited_waypoints']=[list(c)];drone['mission_state']='searching';drone['manual_hold']=False;drone.pop('manual_state',None);drone.pop('return_route',None)
            mission['status']='active';self.active_id=mission_id
            for a in assigned:
                d=self.drones[a['drone_id']]
                if not d.get('navigation_history') and d['telemetry'].get('gps_fix',0)>=3:simnav.record_fix(d,[d['telemetry']['lon'],d['telemetry']['lat']],.001)
            self.store.put('missions',mission_id,mission)
            self.event('mission',f"Simulation started: {mission['name']}")
            return copy.deepcopy(mission)

    def action(self, action):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Hardware actuation is unavailable in this prototype')
            mission=self.missions.get(self.active_id)
            if not mission:raise ValueError('No active mission')
            if action=='pause' and mission['status']=='active':
                mission['status']='paused'
                for a in mission['assignments']:
                    if self.drones[a['drone_id']].get('mission_state','searching')=='searching':self.drones[a['drone_id']]['telemetry'].update(mode='LOITER',speed_mps=0)
            elif action=='resume' and mission['status']=='paused':return self.start(mission['id'],CHECKS)
            elif action=='return' and mission['status'] in ['paused','active']:
                if any(self.drones[a['drone_id']].get('navigation_hold') for a in mission['assignments'] if self.drones[a['drone_id']].get('mission_state') not in ['retired','unavailable']):raise ValueError('Unreliable navigation cannot guide a return; restore GPS or review a local landing')
                mission['status']='returning'
                for a in mission['assignments']:
                    if self.drones[a['drone_id']].get('mission_state') not in ['unavailable','retired','landing']:self.drones[a['drone_id']]['telemetry']['mode']='RTL'
            else:raise ValueError('Action does not match current mission state')
            self.store.put('missions',mission['id'],mission);self.event('command',f'Simulation command acknowledged: {action.upper()}',command_id=identifier('cmd'),acknowledged=True)
            return copy.deepcopy(mission)

    def _recovery(self,mission):
        return mission.setdefault('recovery',{'revision':0,'excluded_ids':[],'awaiting_confirmation':[],'receipts':[],'blocked_reason':None,'resume_after_clearance':False})

    def _return_trail(self,d,a):
        trail=d.get('visited_waypoints')
        if trail is None:
            trail=[d.get('home_coordinate',a['route'][0]['coordinate'] if a['route'] else [d['telemetry']['lon'],d['telemetry']['lat']])]
            trail += [w['coordinate'] for w in a['route'][:d.get('progress',{}).get('index',0)]]
        return [list(p) for p in trail]

    def _redistribute(self,mission,reason):
        recovery=self._recovery(mission)
        released={key for key in recovery['excluded_ids'] if self.drones[key].get('mission_state') in ['unavailable','retired']}
        views={d['id']:d for d in self.snapshot()['drones']}
        try:
            revised,transfers,recipients=redistribute(mission,views,released)
        except ValueError as error:
            recovery['blocked_reason']=f'Replanning blocked: {error}'
            mission['status']='paused';self.store.put('missions',mission['id'],mission)
            self.event('recovery',recovery['blocked_reason'],'warning');return
        for a in mission['assignments']:
            if a['drone_id'] in recipients:
                d=self.drones[a['drone_id']];d['visited_waypoints']=self._return_trail(d,a)
                current=[d['telemetry']['lon'],d['telemetry']['lat']]
                if d['visited_waypoints'][-1]!=current:d['visited_waypoints'].append(current)
                d['progress']={'index':0,'delay':0,'distance_m':0};d.pop('return_route',None)
        mission.clear();mission.update(revised);recovery=self._recovery(mission)
        recovery['revision']+=1
        pending=[c for c in mission['cells'] if c['status']!='searched' and c['drone_id'] is None]
        recovery['blocked_reason']='No ready airborne recipient with GPS and at least 30% battery. Pending cells remain unassigned.' if pending else None
        receipt={'id':identifier('handover'),'timestamp':stamp(),'reason':reason,'transfers':transfers,'cell_count':len(transfers),'unassigned_cells':len(pending)}
        recovery['receipts'].append(receipt)
        if pending:
            mission['status']='paused'
            for d in self.drones.values():
                if d.get('mission_state','searching')=='searching':d['telemetry'].update(mode='LOITER',speed_mps=0)
        elif recovery['resume_after_clearance'] and not recovery['awaiting_confirmation']:
            mission['status']='active';recovery['resume_after_clearance']=False
        self.store.put('missions',mission['id'],mission)
        for d in self.drones.values():self.store.put('drones',d['id'],d)
        self.event('recovery',f"{len(transfers)} pending cells reassigned; {len(pending)} unassigned. {reason}",'warning',mission_id=mission['id'],receipt_id=receipt['id'])

    def aircraft_event(self,drone_id,event,note='',region_clear=False):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Aircraft failure controls are simulation-only; physical flight dispatch is disabled')
            mission=self.missions.get(self.active_id)
            if not mission or mission['status'] not in ['active','paused','returning']:raise ValueError('An active, held or returning mission is required')
            if mission['status']=='returning' and event!='unavailable':raise ValueError('The fleet is already returning')
            if drone_id not in {a['drone_id'] for a in mission['assignments']}:raise ValueError('Aircraft is not assigned to this mission')
            d=self.drones[drone_id];recovery=self._recovery(mission)
            if d.get('mission_state') in ['unavailable','retired'] or (event!='unavailable' and d.get('mission_state') in ['returning','landing']):raise ValueError('Aircraft has already left the search; it cannot be reintroduced automatically')
            if event=='unavailable':
                if region_clear is not True or not isinstance(note,str) or not note.strip():raise ValueError('Confirm the aircraft cannot re-enter its region and record a clearance note')
                d['mission_state']='unavailable';d['telemetry'].update(mode='UNAVAILABLE',speed_mps=0)
                if drone_id not in recovery['excluded_ids']:recovery['excluded_ids'].append(drone_id)
                recovery['awaiting_confirmation']=[key for key in recovery['awaiting_confirmation'] if key!=drone_id]
                self.event('failsafe',f'{d["name"]} confirmed unavailable: {note.strip()[:200]}','warning',drone_id=drone_id,note=note.strip()[:1000])
                if mission['status']!='returning':self._redistribute(mission,f'{d["name"]} unavailable; clearance recorded')
            elif event=='low-battery':
                if not self.snapshot()['drones'][list(self.drones).index(drone_id)]['online'] or d['telemetry'].get('gps_fix',0)<3:raise ValueError('Return simulation requires fresh position and a GPS fix')
                d['telemetry']['battery_pct']=24
                self._battery_return(mission,d)
            else:raise ValueError('Unknown aircraft event')
            self.store.put('drones',drone_id,d);self.store.put('missions',mission['id'],mission)
            return copy.deepcopy(mission)

    def _battery_return(self,mission,d,reason='Simulation battery reserve reached'):
        d['mission_state']='returning';d['telemetry']['mode']='RTL';d.pop('manual_state',None);d.pop('return_route',None)
        recovery=self._recovery(mission)
        if d['id'] not in recovery['excluded_ids']:recovery['excluded_ids'].append(d['id'])
        self.event('failsafe',f'{d["name"]}: {reason}; returning before its pending cells are released.','warning',drone_id=d['id'])
        self.store.put('drones',d['id'],d)

    def retry_recovery(self):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Recovery replanning is simulation-only')
            mission=self.missions.get(self.active_id)
            if not mission or mission['status'] not in ['active','paused']:raise ValueError('An active or held mission is required')
            recovery=self._recovery(mission)
            if not recovery['blocked_reason']:raise ValueError('No blocked coverage recovery needs retrying')
            if recovery['awaiting_confirmation']:raise ValueError('Resolve uncertain aircraft occupancy before retrying recovery')
            self._redistribute(mission,'Operator re-evaluated remaining fleet readiness')
            return copy.deepcopy(mission)

    def simulation_command(self,data):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Flight-deck commands are simulation-only. Physical command forwarding remains disabled.')
            action=data.get('command');target=data.get('target','ALL');views={d['id']:d for d in self.snapshot()['drones']}
            if target!='ALL' and target not in self.drones:raise ValueError('Select a registered target')
            scope=list(self.drones) if target=='ALL' else [target]
            targets=[key for key in scope if views[key]['online'] and self.drones[key].get('mission_state') not in ['unavailable','contact-lost','retired','returning','landing']]
            if not targets:raise ValueError('No reachable aircraft in this command scope')
            mission=self.missions.get(self.active_id)
            if action=='set-mode':
                mode=data.get('mode')
                if mode in ['RTL','LAND']:action='rtl' if mode=='RTL' else 'land'
                elif mode not in ['GUIDED','LOITER','AUTO']:raise ValueError('This model supports GUIDED, LOITER and AUTO. STABILIZE/indoor flight dynamics are not implemented.')
            if action=='disarm' and any(self.drones[key]['telemetry']['altitude_m']>.5 for key in targets):raise ValueError('Disarm is allowed only on the ground. Land or return first; force-disarm is unavailable.')
            if action in ['arm','takeoff'] and any(views[key]['telemetry']['gps_fix']<3 or views[key]['telemetry']['battery_pct']<30 for key in targets):raise ValueError('Arming/takeoff requires a GPS fix and at least 30% simulated battery')
            altitude=number(data.get('altitude_m',20),'Takeoff altitude',1,100) if action=='takeoff' else None
            if action=='takeoff' and altitude+(len(targets)-1)*1.524>100:raise ValueError('Fleet takeoff layers exceed the simulated altitude limit')
            if action=='takeoff' and any(self.drones[key]['telemetry']['altitude_m']>.5 for key in targets):raise ValueError('Takeoff requires grounded aircraft')
            if action=='land' and data.get('landing_area_clear') is not True:raise ValueError('Confirm the simulated landing area is clear before LAND')
            if action=='rtl' and any(views[key]['telemetry']['gps_fix']<3 for key in targets):raise ValueError('Return needs a valid position; review navigation before choosing a recovery action')
            if action=='set-mode' and data.get('mode')=='AUTO':
                if not mission or mission['status'] not in ['active','paused'] or self._recovery(mission)['awaiting_confirmation']:raise ValueError('AUTO requires a cleared active or held mission')
                assigned={a['drone_id'] for a in mission['assignments'] if a.get('status')!='excluded'}
                if any(key not in assigned or not self.drones[key]['telemetry']['armed'] or self.drones[key]['telemetry']['gps_fix']<3 for key in targets):raise ValueError('AUTO requires armed assigned aircraft with a valid position')
            if action=='rc-preview':
                channels=data.get('channels')
                if not isinstance(channels,list) or len(channels)!=4:raise ValueError('Provide four roll/pitch/throttle/yaw PWM preview values')
                channels=[int(number(v,'PWM preview',1000,2000)) for v in channels]
            supported=['arm','disarm','takeoff','land','rtl','set-mode','servo-open','servo-close','rc-preview','rc-release']
            if action not in supported:raise ValueError('Unsupported simulation command')
            for index,key in enumerate(targets):
                d=self.drones[key];t=d['telemetry']
                if action=='arm':t['armed']=True
                elif action=='disarm':t.update(armed=False,mode='STANDBY');d.pop('manual_state',None)
                elif action=='takeoff':
                    d.update(manual_state='takeoff',manual_target_altitude=altitude+index*1.524,manual_hold=True,mission_state='searching',home_coordinate=[t['lon'],t['lat']],visited_waypoints=[[t['lon'],t['lat']]])
                    t.update(mode='GUIDED',armed=True)
                elif action=='land':
                    d.update(manual_state='landing',manual_hold=True,mission_state='landing');t['mode']='LAND'
                    if mission and key not in self._recovery(mission)['excluded_ids']:self._recovery(mission)['excluded_ids'].append(key)
                elif action=='rtl':
                    if mission:self._battery_return(mission,d,reason='Operator requested return; cells are released after landing')
                    else:d.update(manual_state='landing',manual_hold=True);t['mode']='RTL'
                elif action=='set-mode':d['manual_hold']=data['mode']!='AUTO';t['mode']=data['mode'];t['speed_mps']=0
                elif action in ['servo-open','servo-close']:d['payload_preview']='open' if action=='servo-open' else 'closed'
                elif action=='rc-preview':d['rc_preview']=channels
                elif action=='rc-release':d['rc_preview']=None
                self.store.put('drones',key,d)
            receipt={'id':identifier('cmd'),'command':action,'targets':targets,'skipped':[key for key in scope if key not in targets],'simulation_only':True}
            self.event('command',f"Simulation {action}: {', '.join(targets)}",command_id=receipt['id'],acknowledged=True)
            if mission:self.store.put('missions',mission['id'],mission)
            return receipt

    def navigation_fault(self,drone_id,enabled,profile=None):
        with self.lock:
            if self.mode!='simulation':raise ValueError('GPS outage injection is simulation-only')
            if not isinstance(enabled,bool):raise ValueError('enabled must be true or false')
            if drone_id not in self.drones:raise ValueError('Select a registered aircraft')
            d=self.drones[drone_id]
            current=self.faults.get(drone_id,{}).get('gps',False)
            if enabled==current:raise ValueError('GPS outage already has that state')
            mission=self.missions.get(self.active_id)
            if enabled and (not mission or mission['status'] not in ['active','paused','returning']):raise ValueError('Start a GPS-valid mission before exercising an in-flight outage')
            if enabled and drone_id not in {a['drone_id'] for a in mission['assignments']}:raise ValueError('Aircraft must be assigned to this flight')
            d=self.drones[drone_id]
            if enabled and (d.get('mission_state') in ['unavailable','retired','contact-lost'] or not d['telemetry'].get('armed')):raise ValueError('Aircraft must be reachable and in flight')
            if enabled:
                if not any(v['id']==drone_id and v['online'] for v in self.snapshot()['drones']):raise ValueError('Fresh telemetry is required to begin this exercise')
                if profile is not None and not isinstance(profile,dict):raise ValueError('Motion profile must be an object')
                profile=profile or {}
                d['navigation_profile']={k:number(profile.get(k,default),k,low,high) for k,default,low,high in [('wind_n_mps',0.,-5,5),('wind_e_mps',0.,-5,5),('imu_bias_mps2',.02,-.5,.5)]}
                simnav.begin(d);self._navigation_check(mission,d)
            else:simnav.restore(d)
            self.faults.setdefault(drone_id,{})['gps']=enabled
            self.store.put('simulation_faults',drone_id,{'id':drone_id,'paths':self.faults[drone_id],'environment':self.mode})
            self.store.put('drones',drone_id,d)
            if mission:self.store.put('missions',mission['id'],mission)
            self.event('navigation',f'{d["name"]}: '+('GPS lost in flight; bounded motion-based continuation active.' if enabled else 'GPS restored; held missions require explicit resume.'),'warning',drone_id=drone_id)
            return copy.deepcopy(d['navigation'])

    def _move_to(self,d,target,seconds,speed):
        t=d['telemetry']
        if self.faults.get(d['id'],{}).get('gps'):
            arrived=simnav.move(d,target,seconds,speed)
            return arrived and d['navigation']['usable']
        previous=[t['lon'],t['lat']];lon,lat=target
        dx=(lon-t['lon'])*111320*math.cos(math.radians(lat));dy=(lat-t['lat'])*111320;dist=math.hypot(dx,dy);step=speed*seconds
        if dist<=step:t.update(lon=lon,lat=lat)
        else:t['lon']+=(lon-t['lon'])*step/dist;t['lat']+=(lat-t['lat'])*step/dist
        t.update(speed_mps=speed,heading_deg=(math.degrees(math.atan2(dx,dy))+360)%360)
        simnav.record_fix(d,previous,seconds)
        return dist<=step

    def _navigation_check(self,mission,d):
        nav=d.get('navigation',{})
        if mission and nav.get('source')=='DEAD_RECKONING' and nav.get('usable') and not simnav.inside_error_region(d,mission['boundary']):
            nav.update(usable=False,source='UNRELIABLE',reason='Estimated error region reaches the search boundary')
        if not d.get('navigation',{}).get('usable',True) and not d.get('navigation_hold'):
            d['navigation_hold']=True
            if mission:mission['status']='paused'
            d['telemetry'].update(mode='NAV_UNCERTAIN',speed_mps=0)
            self.event('navigation',f'{d["name"]}: {d["navigation"]["reason"]}. Scenario held; no reliable position for further autonomous navigation.','warning',drone_id=d['id'])
        return not d.get('navigation_hold')

    def set_fault(self,drone_id,path,enabled):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Fault injection is available only in simulation')
            if drone_id not in self.drones or path not in ['mqtt','radio']:raise ValueError('Unknown aircraft or link')
            if not isinstance(enabled,bool):raise ValueError('enabled must be true or false')
            self.faults.setdefault(drone_id,{})[path]=enabled
            self.store.put('simulation_faults',drone_id,{'id':drone_id,'paths':self.faults[drone_id],'environment':self.mode})
            self.event('link',f"{self.drones[drone_id]['name']}: {path.upper()} {'interrupted' if enabled else 'restored'}",'warning' if enabled else 'info',drone_id=drone_id)

    def ingest_telemetry(self,data,source='mqtt'):
        with self.lock:
            if source not in ['mqtt','radio','sitl']:raise ValueError('Unknown transport')
            if self.mode=='simulation':raise ValueError('External telemetry cannot enter a simulation session')
            drone_id=require_id(data.get('drone_id'))
            if self.mode=='simulation' and drone_id in self.drones:raise ValueError('Real telemetry cannot overwrite a simulated aircraft')
            now=self.clock(); captured=number(data.get('timestamp',now),'Timestamp',0,now+30)
            # Reject future/replayed state rather than moving an aircraft backwards in time.
            telemetry={'lat':number(data.get('lat'),'Latitude',-90,90),'lon':number(data.get('lon',data.get('lng')),'Longitude',-180,180),
                'altitude_m':number(data.get('altitude_m',data.get('alt',0)),'Altitude',-500,10000),
                'battery_pct':number(data.get('battery_pct',data.get('bat',0)),'Battery',0,100),
                'voltage_v':number(data.get('voltage_v',data.get('bat_voltage',0)),'Voltage',0,100),
                'speed_mps':number(data.get('speed_mps',data.get('speed',0)),'Speed',0,100),
                'heading_deg':number(data.get('heading_deg',data.get('heading',0)),'Heading',0,360),
                'gps_sats':number(data.get('gps_sats',0),'Satellites',0,100),'gps_fix':number(data.get('gps_fix',0),'GPS fix',0,6),
                'mode':str(data.get('mode','UNKNOWN'))[:32],'armed':bool(data.get('armed',data.get('status')=='ARMED'))}
            telemetry['position_source']='gps' if telemetry['gps_fix']>=3 else 'autopilot-estimate'
            for key in ['vn_mps','ve_mps']:
                if key in data:telemetry[key]=number(data[key],key,-100,100)
            if 'ekf_position_ok' in data:
                if not isinstance(data['ekf_position_ok'],bool):raise ValueError('ekf_position_ok must be a boolean')
                telemetry['ekf_position_ok']=data['ekf_position_ok']
            d=self.drones.get(drone_id)
            if not d:
                d={'id':drone_id,'name':str(data.get('name',drone_id))[:48],'color':COLORS[len(self.drones)%len(COLORS)],'source':source,'links':{'mqtt':{},'radio':{}},'track':[],'sensor':{},'last_capture':0}
                self.drones[drone_id]=d;self.event('fleet',f'Aircraft registered: {d["name"]}',drone_id=drone_id)
            if not any(now-link.get('last_received',0)<5 for link in d['links'].values()):d['connected_at']=now
            path='mqtt' if source=='sitl' else source;d['links'][path]['last_received']=now
            if captured < d.get('last_capture',0):return {'accepted':False,'reason':'out_of_order'}
            d['last_capture']=captured;d['telemetry']=telemetry;d['navigation']={'source':'GPS' if telemetry['gps_fix']>=3 else 'AUTOPILOT_ESTIMATE','usable':telemetry['gps_fix']>=3 or telemetry.get('ekf_position_ok',False),'error_bound_m':None,'outage_s':None,'reason':'Autopilot telemetry; position uncertainty not provided'};d['track']=(d.get('track',[])+[[telemetry['lat'],telemetry['lon']]])[-200:]
            self.store.put('drones',drone_id,d)
            return {'accepted':True,'drone_id':drone_id}

    def ingest_detection(self,data,source='mqtt'):
        with self.lock:
            raw_id=data.get('id',data.get('event_id'))
            if not isinstance(raw_id,str) or not raw_id or len(raw_id)>128:raise ValueError('Detection requires a stable event ID for dual-path deduplication')
            drone_id=require_id(data.get('drone_id'))
            if drone_id not in self.drones:raise ValueError('Register the aircraft before submitting detections')
            key=f'{drone_id}:{raw_id}'
            if key in self.detections:return {'accepted':False,'reason':'duplicate','detection':self.detections[key]}
            kind=data.get('kind',data.get('class'))
            if kind not in ['person','survivor','fire','hazard','obstacle']:raise ValueError('Unsupported detection class')
            confidence=number(data.get('confidence'),'Confidence',0,1)
            now=self.clock();captured=number(data.get('timestamp',now),'Timestamp',0,now+30)
            lat,lon=data.get('lat'),data.get('lon')
            if (lat is None)!=(lon is None):raise ValueError('Detection needs both coordinates or neither')
            uncertainty=None
            if lat is not None:
                lat=number(lat,'Latitude',-90,90);lon=number(lon,'Longitude',-180,180)
                uncertainty=number(data.get('uncertainty_m'),'Location uncertainty',0,100000)
            d={'id':key,'event_id':raw_id,'drone_id':drone_id,'kind':kind,'confidence':confidence,'lat':lat,'lon':lon,'uncertainty_m':uncertainty,
               'location_basis':str(data.get('location_basis','unverified estimate'))[:100], 'sensor':str(data.get('sensor','rgb'))[:24],
               'timestamp':captured,'received_at':stamp(),'status':'new','review_note':'','source':source,'environment':self.mode}
            self.detections[key]=d;self.store.put('detections',key,d)
            self.event('detection',f"Candidate {'survivor' if kind in ['person','survivor'] else kind} · {round(confidence*100)}% confidence",'warning',detection_id=key,drone_id=drone_id)
            return {'accepted':True,'detection':copy.deepcopy(d)}

    def review(self,key,status,note):
        with self.lock:
            if key not in self.detections:raise ValueError('Detection not found')
            if status not in ['confirmed','dismissed','new']:raise ValueError('Unsupported review status')
            if not isinstance(note,str) or not note.strip():raise ValueError('Add a review note before changing a detection')
            d=self.detections[key]
            if status=='dismissed' and any(t['detection_id']==key and t['status']!='resolved' for t in self.tasks.values()):raise ValueError('Resolve the active response task before dismissing this finding')
            d.update(status=status,review_note=note.strip()[:1000],reviewed_at=stamp())
            self.store.put('detections',key,d);self.event('review',f"Finding {status}: {note.strip()[:100]}",detection_id=key)
            return copy.deepcopy(d)

    def task(self,data):
        with self.lock:
            key=data.get('detection_id');d=self.detections.get(key)
            if not d or d['status']!='confirmed':raise ValueError('Confirm a detection before assigning a response task')
            if d['lat'] is None:raise ValueError('A located finding is required for response tasking')
            if any(t['detection_id']==key and t['status']!='resolved' for t in self.tasks.values()):raise ValueError('This finding already has an active response task')
            team=data.get('team');priority=data.get('priority','P1')
            if team not in ['Rescue Alpha','Rescue Bravo','Fire & Hazard']:raise ValueError('Select a valid responder team')
            if priority not in ['P1','P2','P3']:raise ValueError('Invalid response priority')
            t={'id':identifier('task'),'detection_id':key,'team':team,'priority':priority,'status':'assigned','note':str(data.get('note',''))[:1000], 'created_at':stamp(),'environment':self.mode}
            self.tasks[t['id']]=t;self.store.put('tasks',t['id'],t);self.event('task',f'{priority} task assigned to {team}',task_id=t['id'])
            return copy.deepcopy(t)

    def update_task(self,key,status):
        with self.lock:
            t=self.tasks.get(key)
            transitions={'assigned':['enroute','resolved'],'enroute':['resolved'],'resolved':[]}
            if not t or status not in transitions.get(t['status'],[]):raise ValueError('Invalid response-task transition')
            t.update(status=status,updated_at=stamp());self.store.put('tasks',key,t);self.event('task',f"{t['team']}: {status}",task_id=key)
            return copy.deepcopy(t)

    def tick(self, dt=1.0):
        with self.lock:
            if self.mode!='simulation':return
            pending_writes=[]
            self.sim_tick+=1;now=self.clock();mission=self.missions.get(self.active_id)
            assignments={a['drone_id']:a for a in mission['assignments']} if mission else {}
            cells={c['id']:c for c in mission['cells']} if mission else {}
            # Update all path receipts before making a fleet-wide decision.
            for d in self.drones.values():
                if d.get('mission_state')=='unavailable':continue
                for link in ['mqtt','radio']:
                    if not self.faults.get(d['id'],{}).get(link):d['links'][link]['last_received']=now
                healthy=any(now-d['links'][p].get('last_received',0)<5 for p in ['mqtt','radio'])
                if healthy:d['last_capture']=now
                if not mission or d['id'] not in assignments:continue
                recovery=self._recovery(mission)
                if not healthy and d.get('mission_state') not in ['contact-lost','retired']:
                    d['state_before_contact_loss']=d.get('mission_state','searching');d['mission_state']='contact-lost'
                    recovery['awaiting_confirmation'].append(d['id'])
                    if mission['status']=='active':recovery['resume_after_clearance']=True;mission['status']='paused'
                    for other in self.drones.values():
                        if other.get('mission_state','searching')=='searching':other['telemetry'].update(mode='LOITER',speed_mps=0)
                    self.event('failsafe',f'{d["name"]}: both reporting paths lost. Search held; aircraft occupancy is uncertain.','warning',drone_id=d['id'])
                    pending_writes.append(('drones',d['id'],d))
                elif healthy and d.get('mission_state')=='contact-lost':
                    d['mission_state']=d.pop('state_before_contact_loss','searching')
                    if d['mission_state']=='searching':d['telemetry'].update(mode='LOITER',speed_mps=0)
                    recovery['awaiting_confirmation']=[key for key in recovery['awaiting_confirmation'] if key!=d['id']]
                    recovery['resume_after_clearance']=False
                    self.event('failsafe',f'{d["name"]}: contact restored. Review the fleet and explicitly resume search.','warning',drone_id=d['id'])
                    pending_writes.append(('drones',d['id'],d))
            landed=[]
            for d in self.drones.values():
                if d.get('mission_state') in ['unavailable','contact-lost']:continue
                if not any(now-d['links'][p].get('last_received',0)<5 for p in ['mqtt','radio']):continue
                a=assignments.get(d['id'])
                if d.get('manual_state') in ['takeoff','landing']:
                    t=d['telemetry']
                    if self.faults.get(d['id'],{}).get('gps'):
                        simnav.coast(d,dt*4);self._navigation_check(mission,d)
                    if d['manual_state']=='takeoff':
                        t['altitude_m']=min(d['manual_target_altitude'],t['altitude_m']+dt*4)
                        if t['altitude_m']==d['manual_target_altitude']:d['manual_state']='hold'
                    else:
                        t['altitude_m']=max(0,t['altitude_m']-dt*4)
                        if t['altitude_m']==0:
                            t.update(armed=False,mode='STANDBY');d['manual_state']='ground'
                            if a:d['mission_state']='retired';landed.append(d['id'])
                    t['speed_mps']=0;pending_writes.append(('drones',d['id'],d));continue
                if not a:continue
                t=d['telemetry']
                if self.faults.get(d['id'],{}).get('gps') and (mission['status']=='paused' or d.get('navigation_hold')):
                    simnav.coast(d,dt*4);self._navigation_check(mission,d);pending_writes.append(('drones',d['id'],d));continue
                if mission['status'] in ['active','paused'] and d.get('mission_state','searching')=='searching' and t.get('armed') and t.get('battery_pct',100)<25:
                    self._battery_return(mission,d)
                if d.get('mission_state')=='retired':continue
                returning=mission['status']=='returning' or d.get('mission_state')=='returning'
                if returning:
                    if 'return_route' not in d:d['return_route']=list(reversed(self._return_trail(d,a)))
                    targets=d['return_route']
                    if targets:
                        if self._move_to(d,targets[0],dt*4,mission['speed_mps']):targets.pop(0)
                        if self._navigation_check(mission,d):t['mode']='RTL'
                    else:
                        if self.faults.get(d['id'],{}).get('gps'):
                            simnav.coast(d,dt*4)
                            if not self._navigation_check(mission,d):continue
                        t['speed_mps']=0;t['altitude_m']=max(0,t['altitude_m']-dt*4)
                        if t['altitude_m']==0:
                            t.update(mode='STANDBY',armed=False)
                            if d.get('mission_state')=='returning':d['mission_state']='retired';landed.append(d['id'])
                elif mission['status']=='active' and not d.get('manual_hold'):
                    progress=d.setdefault('progress',{'index':0,'delay':0});progress['delay']=max(0,progress.get('delay',0)-dt*4)
                    if progress['delay']>0:continue
                    i=progress['index']
                    if i>=len(a['route']):t.update(mode='LOITER',speed_mps=0);continue
                    target=a['route'][i]
                    arrived=self._move_to(d,target['coordinate'],dt*4,mission['speed_mps'])
                    if not self._navigation_check(mission,d):pending_writes.append(('drones',d['id'],d));continue
                    if arrived:
                        progress['index']+=1
                        d.setdefault('visited_waypoints',[d.get('home_coordinate',[t['lon'],t['lat']])]).append([t['lon'],t['lat']])
                        if target['cell_id']:
                            cell=cells[target['cell_id']]
                            if cell['drone_id']==d['id']:
                                cell.update(status='searched',position_basis=d.get('navigation',{}).get('source','GPS'),position_error_bound_m=d.get('navigation',{}).get('error_bound_m',2.))
                    t['mode']='AUTO'
                    t['battery_pct']=max(0,round(t['battery_pct']-dt*.009,3))
                else:t['speed_mps']=0
                d['track']=(d.get('track',[])+[[t['lat'],t['lon']]])[-200:]
                pending_writes.append(('drones',d['id'],d))
            if mission:
                if landed and mission['status'] in ['active','paused']:self._redistribute(mission,'Withdrawn aircraft landed; region released for remaining fleet')
                searched=sum(c['area_m2'] for c in mission['cells'] if c['status']=='searched');total=sum(c['area_m2'] for c in mission['cells'])
                mission['coverage_pct']=round(100*searched/total,1)
                mission['estimated_visit_count']=sum(c.get('position_basis')=='DEAD_RECKONING' for c in mission['cells'] if c['status']=='searched')
                mission['coverage_basis']='includes estimated visits' if mission['estimated_visit_count'] else 'GPS-backed simulated visits'
                if mission['status']=='active' and all(c['status']=='searched' for c in mission['cells']):
                    mission['status']='returning'
                    if mission.get('end_action')=='LAND_AT_END':
                        for a in mission['assignments']:
                            if self.drones[a['drone_id']].get('mission_state') not in ['unavailable','retired']:self.drones[a['drone_id']]['return_route']=[]
                        self.event('mission','All cells visited. Simulated landing at operator-cleared end points.')
                    else:self.event('mission','All simulated cells visited. Available fleet returning to staging.')
                available=[self.drones[a['drone_id']] for a in mission['assignments'] if self.drones[a['drone_id']].get('mission_state') not in ['unavailable','retired']]
                if mission['status']=='returning' and all(not d['telemetry']['armed'] for d in available) and not self._recovery(mission)['awaiting_confirmation']:
                    mission['status']='completed' if all(c['status']=='searched' for c in mission['cells']) else 'aborted';self.active_id=None
                    self.event('mission',f"Training sortie {mission['status']}. Available aircraft recovered; exclusions and unfinished coverage remain in the record.")
                pending_writes.append(('missions',mission['id'],mission))

            self.store.put_many(pending_writes)
