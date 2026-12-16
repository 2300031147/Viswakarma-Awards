"""GPS outage exercise around the existing kinematic scenario, not aircraft physics.
Truth is private scoring state; guidance reads the estimated position. No generated
position is transmitted as GPS or sent to an autopilot.
"""
import math
from functools import lru_cache
from shapely.geometry import Polygon, Point
from shapely import transform
from navigation import seed, advance, position
from planner import EARTH_M_PER_DEG


def record_fix(drone,previous,seconds):
    t=drone['telemetry'];lat=t['lat'];dn=(lat-previous[1])*EARTH_M_PER_DEG;de=(t['lon']-previous[0])*EARTH_M_PER_DEG*math.cos(math.radians(lat))
    drone['motion_ne']=[dn/seconds,de/seconds]
    drone['nav_sim_time']=drone.get('nav_sim_time',0.)+seconds
    history=drone.setdefault('navigation_history',[])
    history.append({'time':drone['nav_sim_time'],'lat':lat,'lon':t['lon'],'vn_mps':dn/seconds,'ve_mps':de/seconds})
    del history[:-30]
    drone['navigation']={'source':'GPS','usable':True,'error_bound_m':2.,'outage_s':0.,'reason':'GPS-backed scenario position'}


def begin(drone):
    t=drone['telemetry'];history=drone.get('navigation_history',[])
    if not history or t.get('gps_fix',0)<3 or not t.get('armed'):raise ValueError('Fallback needs trusted GPS and recorded motion from this active flight')
    last=history[-1]
    vn,ve=(last['vn_mps'],last['ve_mps']) if t.get('speed_mps',0)>.01 else (0.,0.)
    state=seed(t['lat'],t['lon'],drone.get('nav_sim_time',0.),vn,ve)
    state['accel_bias_bound_mps2']=max(.08,2*abs(drone.get('navigation_profile',{}).get('imu_bias_mps2',.02)))
    drone['navigation']=state
    drone['_navigation_truth']={'lat':t['lat'],'lon':t['lon'],'vn':vn,'ve':ve}
    drone['gps_before_outage']={'gps_fix':t['gps_fix'],'gps_sats':t['gps_sats']}
    t.update(gps_fix=0,gps_sats=0)


def restore(drone):
    truth=drone.pop('_navigation_truth',None);t=drone['telemetry']
    if truth:t.update(lat=truth['lat'],lon=truth['lon'])
    t.update(drone.pop('gps_before_outage',{'gps_fix':3,'gps_sats':12}))
    drone.pop('navigation_hold',None)
    if t.get('mode')=='NAV_UNCERTAIN':t.update(mode='LOITER',speed_mps=0)
    drone['navigation']={'source':'GPS_RESTORED','usable':True,'error_bound_m':2.,'outage_s':0.,'reason':'GPS restored. A held mission requires operator resume; estimated visits retain their provenance.'}


def move(drone,target,seconds,speed):
    """Return arrival based on estimated position; integrate a biased simulated IMU."""
    state=drone['navigation'];truth=drone['_navigation_truth'];t=drone['telemetry'];profile=drone.get('navigation_profile',{})
    remaining=seconds;arrived=False
    while remaining>1e-8:
        h=min(.2,remaining);remaining-=h
        lon,lat=position(state)
        dn=(target[1]-lat)*EARTH_M_PER_DEG;de=(target[0]-lon)*EARTH_M_PER_DEG*math.cos(math.radians(lat));distance=math.hypot(dn,de)
        velocity=min(speed,distance/h)
        vn=dn/distance*velocity if distance else 0.;ve=de/distance*velocity if distance else 0.
        actual_vn=vn+profile.get('wind_n_mps',0.);actual_ve=ve+profile.get('wind_e_mps',0.)
        an=(actual_vn-truth['vn'])/h;ae=(actual_ve-truth['ve'])/h
        truth['lat']+=actual_vn*h/EARTH_M_PER_DEG
        truth['lon']+=actual_ve*h/(EARTH_M_PER_DEG*math.cos(math.radians(truth['lat'])))
        bias=profile.get('imu_bias_mps2',.02)
        advance(state,state['time']+h,(an+bias,ae-bias))
        truth.update(vn=actual_vn,ve=actual_ve)
        lon,lat=position(state);t.update(lon=lon,lat=lat,speed_mps=math.hypot(state['vn_mps'],state['ve_mps']),heading_deg=math.degrees(math.atan2(ve,vn))%360)
        if not state['usable']:break
        if distance<=speed*h:arrived=True
    drone['nav_sim_time']=state['time']
    return arrived


def coast(drone,seconds):
    """Age the model during an operator/scenario hold; no coverage is credited."""
    state=drone['navigation'];remaining=seconds
    while remaining>1e-8:
        h=min(.2,remaining);remaining-=h
        advance(state,state['time']+h,(0.,0.))
    drone['nav_sim_time']=state['time']
    lon,lat=position(state);drone['telemetry'].update(lon=lon,lat=lat)


@lru_cache(maxsize=16)
def _metric_region(ring):
    polygon=Polygon(ring);lon,lat=polygon.centroid.coords[0];sx=EARTH_M_PER_DEG*math.cos(math.radians(lat))
    return transform(polygon,lambda x,y,z=None:((x-lon)*sx,(y-lat)*EARTH_M_PER_DEG),interleaved=False),lon,lat,sx


def inside_error_region(drone,boundary):
    poly,lon0,lat0,sx=_metric_region(tuple(tuple(p) for p in boundary['coordinates'][0]))
    t=drone['telemetry'];p=Point((t['lon']-lon0)*sx,(t['lat']-lat0)*EARTH_M_PER_DEG)
    return poly.covers(p.buffer(drone['navigation']['error_bound_m'],quad_segs=8))
