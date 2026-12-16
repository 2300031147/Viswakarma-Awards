"""Bounded horizontal dead reckoning, never a fabricated GPS receiver.
NED frame: north/east/down, body axes forward/right/down, angles in radians.
Error bounds are configurable modelling assumptions, not calibrated confidence.
"""
import math
from planner import number, EARTH_M_PER_DEG

GRAVITY=9.80665
MAX_OUTAGE_S=20.
MAX_ERROR_M=15.
MAX_SAMPLE_GAP_S=1.


def body_to_ned(force, attitude):
    if len(force)!=3 or len(attitude)!=3:raise ValueError('Provide three body-force and roll/pitch/yaw components')
    f=[number(x,'Specific force',-100,100) for x in force]
    r,p,y=[number(x,'Attitude radians',-math.tau,math.tau) for x in attitude]
    cr,sr,cp,sp,cy,sy=math.cos(r),math.sin(r),math.cos(p),math.sin(p),math.cos(y),math.sin(y)
    matrix=((cp*cy,sr*sp*cy-cr*sy,cr*sp*cy+sr*sy),(cp*sy,sr*sp*sy+cr*cy,cr*sp*sy-sr*cy),(-sp,sr*cp,cr*cp))
    return [sum(a*b for a,b in zip(row,f))+(GRAVITY if i==2 else 0) for i,row in enumerate(matrix)]


def seed(lat,lon,timestamp,vn=0.,ve=0.):
    return {'origin_lat':number(lat,'Latitude',-75,75),'origin_lon':number(lon,'Longitude',-180,180),
            'time':number(timestamp,'Time',0,1e12),'anchor_time':float(timestamp),'north_m':0.,'east_m':0.,
            'vn_mps':number(vn,'North velocity',-100,100),'ve_mps':number(ve,'East velocity',-100,100),
            'accel_bias_bound_mps2':.08,'distance_m':0.,'outage_s':0.,'error_bound_m':2.,'usable':True,'source':'DEAD_RECKONING',
            'reason':'Within modelled position budget','max_gap_s':0.}


def position(state):
    return [state['origin_lon']+state['east_m']/(EARTH_M_PER_DEG*math.cos(math.radians(state['origin_lat']))),state['origin_lat']+state['north_m']/EARTH_M_PER_DEG]


def advance(state,timestamp,accel_ne=(0.,0.),*,body_force=None,attitude=None,history_only=False):
    """In-place propagation from motion only; deliberately has no GPS-position input."""
    timestamp=number(timestamp,'Time',0,1e12)
    if timestamp<=state['time']:raise ValueError('Motion samples must have increasing timestamps')
    dt=timestamp-state['time'];state['max_gap_s']=max(dt,state['max_gap_s'])
    if body_force is not None:
        if attitude is None:raise ValueError('Body acceleration requires synchronized attitude')
        accel_ne=body_to_ned(body_force,attitude)[:2]
    if len(accel_ne)!=2:raise ValueError('Provide north/east acceleration')
    an,ae=[number(x,'Acceleration',-100,100) for x in accel_ne]
    # Never extrapolate across a missing IMU interval and call it fresh motion.
    if dt<=MAX_SAMPLE_GAP_S or history_only:
        dn=state['vn_mps']*dt+.5*an*dt*dt;de=state['ve_mps']*dt+.5*ae*dt*dt
        state['north_m']+=dn;state['east_m']+=de;state['distance_m']+=math.hypot(dn,de)
        state['vn_mps']+=an*dt;state['ve_mps']+=ae*dt
    state['time']=timestamp;age=timestamp-state['anchor_time'];state['outage_s']=round(age,3)
    # Includes velocity bias, acceleration bias and heading error terms; grows even in hover.
    state['error_bound_m']=round(2.+.2*age+.5*state.get('accel_bias_bound_mps2',.08)*age*age+math.sin(math.radians(2))*state['distance_m']+(1.*age if history_only else 0),3)
    reason=('Motion sample gap exceeded' if state['max_gap_s']>MAX_SAMPLE_GAP_S and not history_only else
            'Outage time budget exceeded' if age>MAX_OUTAGE_S else
            'Position error budget exceeded' if state['error_bound_m']>MAX_ERROR_M else None)
    state['usable']=reason is None and not history_only;state['source']='HISTORY_BASELINE' if history_only else ('DEAD_RECKONING' if not reason else 'UNRELIABLE')
    state['reason']=reason or ('History-only baseline: no fresh IMU; not usable for flight' if history_only else 'Within modelled position budget')
    return state


def replay_history(rows,start_s,duration_s,clock_scale=4.):
    """Old recordings lack IMU/attitude: use ONLY pre-outage positions for a baseline.
    Post-cut GPS is used exclusively for error scoring, never to update the estimate.
    """
    valid=[r for r in rows if r.get('gps_fix',0)>=3]
    if len(valid)<3:raise ValueError('Recording needs at least three GPS-valid samples')
    start_s=number(start_s,'Outage start',0,(valid[-1]['time']-valid[0]['time'])*clock_scale)
    duration_s=number(duration_s,'Outage duration',1,60)
    cut=valid[0]['time']+start_s/clock_scale
    past=[r for r in valid if r['time']<=cut]
    if len(past)<2:raise ValueError('Choose an outage after at least two recorded fixes')
    a,b=past[-2:];dt=(b['time']-a['time'])*clock_scale
    if dt<=0:raise ValueError('Recording timestamps must increase')
    vn=(b['lat']-a['lat'])*EARTH_M_PER_DEG/dt
    ve=(b['lon']-a['lon'])*EARTH_M_PER_DEG*math.cos(math.radians(b['lat']))/dt
    s=seed(b['lat'],b['lon'],b['time']*clock_scale,vn,ve);samples=[]
    for row in valid:
        elapsed=(row['time']-b['time'])*clock_scale
        if elapsed<=0 or elapsed>duration_s:continue
        advance(s,row['time']*clock_scale,history_only=True)
        lon,lat=position(s)
        error=math.hypot((lat-row['lat'])*EARTH_M_PER_DEG,(lon-row['lon'])*EARTH_M_PER_DEG*math.cos(math.radians(lat)))
        samples.append({'elapsed_s':round(elapsed,3),'estimated_lat':lat,'estimated_lon':lon,'reference_lat':row['lat'],'reference_lon':row['lon'],'error_m':round(error,3),'bound_m':s['error_bound_m'],'usable':s['usable']})
    if not samples:raise ValueError('No recorded samples after the selected outage')
    return {'method':'Pre-outage constant-velocity baseline','motion_available':False,'clock_scale':clock_scale,'source_note':'Original SITL logs contain positions, modes and GPS fix, but no IMU/attitude/thrust. Later GPS is scoring reference only.','samples':samples,'max_error_m':max(r['error_m'] for r in samples),'final_error_m':samples[-1]['error_m']}
