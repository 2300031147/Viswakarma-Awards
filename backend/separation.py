"""Configured prototype planning/telemetry interlocks, not an obstacle-avoidance controller."""
import math
import time
from itertools import combinations
from shapely.geometry import MultiPoint

HORIZONTAL_SEPARATION_M=5*.3048  # User-selected planning minimum; not flight validated.

def check_layers(plan,physical=False):
    try:heights=[a['altitude_m'] for a in plan['assignments']]
    except (KeyError,TypeError):raise ValueError('Mission assignments need explicit altitude layers') from None
    blockers=[]
    if any(abs(a-b)<1.524-1e-6 for a,b in combinations(heights,2)):blockers.append('Assigned altitude layers must be at least 5 ft apart')
    if any(h<1 or h>60 for h in heights):blockers.append('The hardware command height envelope is 3.3–196.9 ft')
    if physical and blockers:raise ValueError('; '.join(blockers))
    return {'vertical_m':5,'horizontal_m':HORIZONTAL_SEPARATION_M,'lookahead_s':5,'launch_stagger_s':0 if plan.get('launch_policy')=='staged-concurrent' else plan['stagger_s'],
            'hardware_compatible':not blockers,'hardware_blockers':blockers,
            'requires_horizontal_corridor_check':len(heights)>1,
            'horizontal_exclusion_all_heights':True,
            'downwash_clearance_validated':False,
            'requires_nonintersecting_corridors':True,
            'strategy':'Non-intersecting search/transit/RTL envelopes, altitude layers, staged fleet launch, telemetry conflict hold',
            'limits':'No obstacle sensing or guaranteed physical collision avoidance; native FC failsafes remain required.'}

def check_corridors(plan,states):
    """Cover every planned transit and straight-line early RTL with convex envelopes.

    All aircraft require non-intersecting horizontal envelopes with the configured horizontal
    clearance at every height. This prototype margin is not a validated
    aerodynamic model or a guaranteed safe downwash separation.
    These are convex envelopes, not just the displayed zigzag segments.
    """
    assignments=plan['assignments'];shapes={}
    reference=states[assignments[0]['drone_id']]['navigation'];sx=111320*math.cos(math.radians(reference['lat']))
    for a in assignments:
        s=states[a['drone_id']];nav=s['navigation']
        current=[nav['lon'],nav['lat']]
        launch=s.get('launch_coordinate')
        home=[launch[1],launch[0]] if isinstance(launch,(list,tuple)) and len(launch)==2 and all(isinstance(v,(int,float)) and math.isfinite(v) for v in launch) else current
        coords=[home,current]+[w['coordinate'] for w in a['route']]
        shapes[a['drone_id']]=MultiPoint([((lon-reference['lon'])*sx,(lat-reference['lat'])*111320) for lon,lat in coords]).convex_hull
    for a,b in combinations(assignments,2):
        if shapes[a['drone_id']].intersects(shapes[b['drone_id']]):
            raise ValueError(f'{a["drone_id"]} / {b["drone_id"]}: planned search/transit/RTL corridor envelopes intersect; different heights do not permit crossing paths. Move launch sites or regenerate separate search regions')
        if shapes[a['drone_id']].distance(shapes[b['drone_id']])<HORIZONTAL_SEPARATION_M:
            raise ValueError(f'{a["drone_id"]} / {b["drone_id"]}: all height layers need at least 5 ft horizontally between search/transit/RTL corridor envelopes; move the launch sites or regenerate separated regions; height alone does not clear downwash risk')

def _horizontal_window(x,y,vx,vy,radius,horizon):
    a=vx*vx+vy*vy;b=2*(x*vx+y*vy);c=x*x+y*y-radius*radius
    if a<1e-9:return (0,horizon) if c<=0 else None
    d=b*b-4*a*c
    if d<0:return None
    lo=max(0,(-b-math.sqrt(d))/(2*a));hi=min(horizon,(-b+math.sqrt(d))/(2*a))
    return (lo,hi) if lo<=hi else None

def conflicts(states,now=None,horizon=5):
    now=time.time() if now is None else now;alerts=[]
    valid={}
    for key,s in states.items():
        nav=s.get('navigation') or {}
        values=[nav.get(k) for k in ['lat','lon','altitude_msl_m','vn_mps','ve_mps','vu_mps']]
        if not s.get('armed') or now-s.get('received_at',0)>3 or not nav.get('valid'):continue
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):continue
        valid[key]=nav
    for (aid,a),(bid,b) in combinations(valid.items(),2):
        x=(a['lon']-b['lon'])*111320*math.cos(math.radians((a['lat']+b['lat'])/2));y=(a['lat']-b['lat'])*111320
        vx=a['ve_mps']-b['ve_mps'];vy=a['vn_mps']-b['vn_mps']
        window=_horizontal_window(x,y,vx,vy,HORIZONTAL_SEPARATION_M,horizon)
        if window is None:continue
        # No vertical exemption: a lower aircraft may enter the upper wake.
        # This is a prototype horizontal no-overflight policy, not a CFD model.
        z=a['altitude_msl_m']-b['altitude_msl_m']
        lo,_=window
        alerts.append({'aircraft':[aid,bid],'time_to_conflict_s':round(lo,2),'horizontal_m':round(math.hypot(x,y),1),'vertical_m':round(abs(z),1),'reason':'collision/downwash horizontal exclusion','clearance_validated':False})
    return alerts
