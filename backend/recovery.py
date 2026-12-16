"""Pending-cell handover planner; returns a new plan without mutating input.
Static altitude layers are retained. This is not dynamic collision avoidance.
"""
import copy
import math
from shapely.geometry import shape, Point
from shapely import transform
from planner import _path_within, EARTH_M_PER_DEG

def redistribute(mission, drones, released_ids):
    result=copy.deepcopy(mission)
    polygon=shape(result['boundary']);lon0,lat0=polygon.centroid.coords[0]
    sx=EARTH_M_PER_DEG*math.cos(math.radians(lat0))
    project=lambda x,y,z=None:((x-lon0)*sx,(y-lat0)*EARTH_M_PER_DEG)
    unproject=lambda x,y:(x/sx+lon0,y/EARTH_M_PER_DEG+lat0)
    metric=transform(polygon,project,interleaved=False)
    assignments={a['drone_id']:a for a in result['assignments']}
    eligible=[]
    for drone_id,a in assignments.items():
        d=drones[drone_id];t=d['telemetry'];position=project(t['lon'],t['lat'])
        if (drone_id not in released_ids and d.get('mission_state','searching')=='searching'
            and not d.get('manual_hold') and d.get('online',False) and t.get('armed') and t.get('battery_pct',0)>=30
            and t.get('gps_fix',0)>=3 and metric.buffer(.001).covers(Point(position))):eligible.append(drone_id)
    orphaned=[c for c in result['cells'] if c['status']!='searched' and (c['drone_id'] in released_ids or c['drone_id'] is None)]
    loads={key:sum(c['area_m2'] for c in result['cells'] if c['status']!='searched' and c['drone_id']==key) for key in eligible}
    transfers=[]
    for cell in orphaned:
        previous=cell['drone_id']
        if eligible:
            # Balance outstanding area; distance breaks ties without claiming battery endurance.
            target=min(eligible,key=lambda key:(loads[key],math.dist(project(*cell['center']),project(drones[key]['telemetry']['lon'],drones[key]['telemetry']['lat'])),key))
            loads[target]+=cell['area_m2'];cell['drone_id']=target
            cell.setdefault('original_drone_id',previous)
            cell['reassignment_count']=cell.get('reassignment_count',0)+1
            transfers.append({'cell_id':cell['id'],'from':previous,'to':target})
        else:cell.setdefault('original_drone_id',previous);cell['drone_id']=None
    # Rebuild pending routes only for recipients. Existing healthy aircraft not eligible
    # for extra work retain their old route; their next battery failsafe is handled separately.
    recipients={t['to'] for t in transfers}
    for key in recipients:
        a=assignments[key];t=drones[key]['telemetry'];current=project(t['lon'],t['lat'])
        own=sorted([c for c in result['cells'] if c['status']!='searched' and c['drone_id']==key],key=lambda c:(c['column'],c['row'] if c['column']%2==0 else -c['row']))
        route=[{'coordinate':[t['lon'],t['lat']],'cell_id':None}];distance=0
        for cell in own:
            segment=_path_within(metric,current,project(*cell['center']))
            for i,p in enumerate(segment):
                distance+=math.dist(current,p);current=p
                route.append({'coordinate':list(unproject(*p)),'cell_id':cell['id'] if i==len(segment)-1 else None})
        a.update(route=route,cell_count=len(own),distance_m=round(distance,1),estimated_minutes=round((distance/result['speed_mps']+len(own)*2)/60,1),launch_delay_s=0)
    for key in released_ids:
        if key in assignments:assignments[key].update(route=[],cell_count=0,status='excluded')
    result['assignments']=list(assignments.values())
    return result,transfers,recipients
