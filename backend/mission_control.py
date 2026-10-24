"""Persistent GCS domain service. Flight commands are never forwarded to real aircraft."""
import copy
import math
import threading
import time
import uuid
from datetime import datetime, timezone
from planner import plan_mission, number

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
    def __init__(self, store, mode='simulation', clock=time.time):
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
        self.faults = {}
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
        for i,name in enumerate(['Sentinel 01','Sentinel 02','Sentinel 03']):
            drone_id=f'apex-{i+1:02}'
            d={'id':drone_id,'name':name,'color':COLORS[i], 'source':'simulation','last_capture':now,
               'links':{'mqtt':{'last_received':now},'radio':{'last_received':now}},
               'telemetry':{'lat':16.5064+i*.0002,'lon':80.6473,'altitude_m':45+i*5,'battery_pct':92-i*4,'voltage_v':24.3-i*.1,'speed_mps':5,'heading_deg':0,'gps_sats':18+i,'gps_fix':3,'mode':'AUTO','armed':True},
               'track':[], 'sensor':{'rgb':'simulated','thermal':'simulated','compute':'VENTUNO Q','camera':'C12'},'last_seq':-1,'progress':{'index':0,'distance_m':0}}
            self.drones[drone_id]=d;self.store.put('drones',drone_id,d)
        plan=self.create_plan({'name':'Krishna sector · training exercise', 'boundary':DEMO_BOUNDARY, 'spacing_m':55,'altitude_m':45,'speed_mps':5,'drone_ids':list(self.drones)})
        self.start(plan['id'],CHECKS)
        self.event('exercise','Training scenario loaded. All aircraft, imagery indicators and detections are simulated.')
        examples=[('person',.94,80.64635,16.5068,'rgb'),('fire',.91,80.6495,16.5057,'thermal'),('person',.78,80.648,16.5073,'thermal')]
        for i,(kind,confidence,lon,lat,sensor) in enumerate(examples):
            self.ingest_detection({'id':f'demo-finding-{i+1}', 'drone_id':list(self.drones)[i], 'kind':kind,'confidence':confidence,'lon':lon,'lat':lat,'sensor':sensor,'uncertainty_m':12,'location_basis':'scenario ground truth','timestamp':now}, 'simulation')

    def snapshot(self):
        with self.lock:
            now=self.clock(); drones=[]
            for drone in self.drones.values():
                d=copy.deepcopy(drone)
                for path in ['mqtt','radio']:
                    age=now-d['links'].get(path,{}).get('last_received',0)
                    d['links'].setdefault(path,{})['age_s']=round(max(0,age),1)
                    d['links'][path]['healthy']=age<5
                d['age_s']=round(max(0,now-d.get('last_capture',0)),1)
                d['online']=any(v['healthy'] for v in d['links'].values()) and d['age_s']<10
                d['health']='offline' if not d['online'] else ('rf-only' if not d['links']['mqtt']['healthy'] else ('degraded' if not d['links']['radio']['healthy'] else 'nominal'))
                if d['telemetry'].get('battery_pct',100)<25 and d['online']:d['health']='low-battery'
                d['track']=d.get('track',[])[-120:]
                drones.append(d)
            mission=self.missions.get(self.active_id) if self.active_id else next(iter(reversed(list(self.missions.values()))),None)
            return copy.deepcopy({'server_time':now,'mode':self.mode,'simulation_rate':4,'hardware_commands_enabled':False,'drones':drones,'mission':mission,
                     'missions':[{'id':m['id'],'name':m['name'],'status':m['status'],'created_at':m['created_at']} for m in reversed(list(self.missions.values()))],
                     'detections':list(reversed(list(self.detections.values()))),'tasks':list(reversed(list(self.tasks.values()))),'audit':list(reversed(self.audit[-150:])),
                     'connections':self.connection,'preflight_checks':CHECKS,'faults':self.faults})

    def create_plan(self,data):
        with self.lock:
            eligible=[d['id'] for d in self.snapshot()['drones'] if d['online'] and d['telemetry'].get('battery_pct',0)>=25 and d['telemetry'].get('gps_fix',0)>=3]
            plan=plan_mission(data,eligible)
            plan.update(id=identifier('msn'),created_at=stamp(),environment=self.mode)
            self.missions[plan['id']]=plan;self.store.put('missions',plan['id'],plan)
            self.event('planning',f"Plan saved: {plan['name']} · {len(plan['cells'])} cells across {len(plan['assignments'])} aircraft")
            return copy.deepcopy(plan)

    def start(self,mission_id,checks):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Physical mission dispatch is disabled. Use the SITL test harness for virtual autopilot execution.')
            if set(checks)!=set(CHECKS):raise ValueError('Complete all preflight review items')
            mission=self.missions.get(mission_id)
            if not mission:raise ValueError('Mission not found')
            if mission['status'] not in ['draft','paused']:raise ValueError('Only draft or paused missions can start')
            if self.active_id and self.active_id!=mission_id and self.missions[self.active_id]['status'] in ['active','paused','returning']:
                raise ValueError('Return the current fleet before starting another mission')
            ready={d['id']:d for d in self.snapshot()['drones'] if d['online'] and d['telemetry'].get('battery_pct',0)>=25 and d['telemetry'].get('gps_fix',0)>=3}
            if any(a['drone_id'] not in ready for a in mission['assignments']):raise ValueError('An assigned aircraft is stale, low on battery or missing a GPS fix')
            if mission['status']=='draft':
                for a in mission['assignments']:
                    drone=self.drones[a['drone_id']];drone['progress']={'index':0,'distance_m':0,'delay':a['launch_delay_s']}
                    c=a['route'][0]['coordinate'];drone['telemetry'].update(lon=c[0],lat=c[1],altitude_m=a['altitude_m'],mode='AUTO',armed=True)
                    drone['track']=[]
            mission['status']='active';self.active_id=mission_id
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
                for d in self.drones.values():d['telemetry']['mode']='LOITER'
            elif action=='resume' and mission['status']=='paused':return self.start(mission['id'],CHECKS)
            elif action=='return' and mission['status'] in ['paused','active']:
                mission['status']='returning'
                for d in self.drones.values():d['telemetry']['mode']='RTL'
            else:raise ValueError('Action does not match current mission state')
            self.store.put('missions',mission['id'],mission);self.event('command',f'Simulation command acknowledged: {action.upper()}',command_id=identifier('cmd'),acknowledged=True)
            return copy.deepcopy(mission)

    def set_fault(self,drone_id,path,enabled):
        with self.lock:
            if self.mode!='simulation':raise ValueError('Fault injection is available only in simulation')
            if drone_id not in self.drones or path not in ['mqtt','radio']:raise ValueError('Unknown aircraft or link')
            if not isinstance(enabled,bool):raise ValueError('enabled must be true or false')
            self.faults.setdefault(drone_id,{})[path]=enabled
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
            d=self.drones.get(drone_id)
            if not d:
                d={'id':drone_id,'name':str(data.get('name',drone_id))[:48],'color':COLORS[len(self.drones)%len(COLORS)],'source':source,'links':{'mqtt':{},'radio':{}},'track':[],'sensor':{},'last_capture':0}
                self.drones[drone_id]=d;self.event('fleet',f'Aircraft registered: {d["name"]}',drone_id=drone_id)
            path='mqtt' if source=='sitl' else source;d['links'][path]['last_received']=now
            if captured < d.get('last_capture',0):return {'accepted':False,'reason':'out_of_order'}
            d['last_capture']=captured;d['telemetry']=telemetry;d['track']=(d.get('track',[])+[[telemetry['lat'],telemetry['lon']]])[-200:]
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
            self.sim_tick+=1; now=self.clock(); mission=self.missions.get(self.active_id)
            for d in self.drones.values():
                for link in ['mqtt','radio']:
                    if not self.faults.get(d['id'],{}).get(link):d['links'][link]['last_received']=now
                if not any(now-d['links'][p].get('last_received',0)<5 for p in ['mqtt','radio']):continue
                d['last_capture']=now
                a=next((a for a in mission['assignments'] if a['drone_id']==d['id']),None) if mission else None
                if not a:continue
                if mission['status']=='returning':
                    d['telemetry']['altitude_m']=max(0,d['telemetry']['altitude_m']-dt*8)
                    if d['telemetry']['altitude_m']==0:d['telemetry'].update(mode='STANDBY',armed=False,speed_mps=0)
                elif mission['status']=='active':
                    progress=d.setdefault('progress',{'index':0,'delay':0}); progress['delay']=max(0,progress.get('delay',0)-dt*4)
                    if progress['delay']>0:continue
                    i=progress['index']
                    if i>=len(a['route']):d['telemetry'].update(mode='LOITER',speed_mps=0);continue
                    target=a['route'][i];lon,lat=target['coordinate']; t=d['telemetry']
                    dx=(lon-t['lon'])*111320*math.cos(math.radians(lat));dy=(lat-t['lat'])*111320;dist=math.hypot(dx,dy);step=mission['speed_mps']*dt*4
                    if dist<=step:
                        t.update(lon=lon,lat=lat);progress['index']+=1
                        if target['cell_id']:
                            next(c for c in mission['cells'] if c['id']==target['cell_id'])['status']='searched'
                    else:
                        t['lon']+=(lon-t['lon'])*step/dist;t['lat']+=(lat-t['lat'])*step/dist
                    t.update(mode='AUTO',speed_mps=mission['speed_mps'],heading_deg=(math.degrees(math.atan2(dx,dy))+360)%360)
                    t['battery_pct']=max(20,round(t['battery_pct']-dt*.009,3))
                else:d['telemetry']['speed_mps']=0
                d['track']=(d.get('track',[])+[[d['telemetry']['lat'],d['telemetry']['lon']]])[-200:]
                self.store.put('drones',d['id'],d)
            if mission:
                searched=sum(c['area_m2'] for c in mission['cells'] if c['status']=='searched');total=sum(c['area_m2'] for c in mission['cells'])
                mission['coverage_pct']=round(100*searched/total,1)
                if mission['status']=='active' and all(self.drones[a['drone_id']]['progress']['index']>=len(a['route']) for a in mission['assignments']):
                    mission['status']='returning';self.event('mission','All simulated cells visited. Fleet returning to staging.')
                if mission['status']=='returning' and all(not self.drones[a['drone_id']]['telemetry']['armed'] for a in mission['assignments']):
                    mission['status']='completed';self.active_id=None;self.event('mission','Training sortie complete. All simulated aircraft at staging.')
                self.store.put('missions',mission['id'],mission)
