"""Metric, bounded search-grid planning. Geometry is planning evidence, not flight clearance."""
import math
from heapq import heappop, heappush
from shapely.geometry import Polygon, box, LineString, mapping, Point, MultiPoint
from shapely import transform
from shapely.ops import nearest_points

EARTH_M_PER_DEG = 111320.0
MAX_CELLS = 600

def number(value, name, low, high):
    if isinstance(value, bool):
        raise ValueError(f'{name} must be a number')
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number') from None
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{name} must be between {low} and {high}')
    return value

def _path_within(poly, start, end):
    if poly.buffer(0.001).covers(LineString([start, end])):
        return [end]
    vertices = [start, end, *list(poly.exterior.coords)[:-1]]
    for ring in poly.interiors:
        vertices.extend(list(ring.coords)[:-1])
    queue, best = [(0.0, 0, [])], {0: 0.0}
    while queue:
        distance, i, route = heappop(queue)
        if i == 1:
            return [vertices[j] for j in route]
        if distance > best.get(i, float('inf')):
            continue
        for j, vertex in enumerate(vertices):
            if i == j or not poly.buffer(0.001).covers(LineString([vertices[i], vertex])):
                continue
            cost = distance + math.dist(vertices[i], vertex)
            if cost < best.get(j, float('inf')):
                best[j] = cost
                heappush(queue, (cost, j, route + [j]))
    raise ValueError('Search area is disconnected; split it into separate missions')

def plan_mission(data, eligible):
    if data.get('route_type')=='points':return point_mission(data,eligible)
    ring = data.get('boundary')
    if not isinstance(ring, list) or not 3 <= len(ring) <= 64:
        raise ValueError('Draw a boundary with 3 to 64 vertices')
    points = []
    for point in ring:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError('Boundary vertices must be [longitude, latitude]')
        points.append((number(point[0], 'Longitude', -180, 180), number(point[1], 'Latitude', -75, 75)))
    if points[0] == points[-1]:
        points.pop()
    polygon = Polygon(points)
    if not polygon.is_valid or polygon.is_empty or polygon.area == 0:
        raise ValueError('Boundary must be a simple polygon without crossing edges')
    lon0, lat0 = polygon.centroid.coords[0]
    scale_x = EARTH_M_PER_DEG * math.cos(math.radians(lat0))
    project = lambda x, y, z=None: ((x - lon0) * scale_x, (y - lat0) * EARTH_M_PER_DEG)
    unproject = lambda x, y, z=None: (x / scale_x + lon0, y / EARTH_M_PER_DEG + lat0)
    metric = transform(polygon, project, interleaved=False)
    if not 1 <= metric.area <= 2_000_000:
        raise ValueError('Prototype search area must be between 10.8 square ft and 0.77 square miles')
    spacing = number(data.get('spacing_m', 45), 'Cell size', 1, 100)
    if data.get('auto_grid') is True:
        raw_ids=data.get('drone_ids',[])
        if not isinstance(raw_ids,list):raise ValueError('Select a list of registered aircraft')
        count=len(raw_ids)
        spacing=min(spacing,max(1,math.sqrt(metric.area/max(1,min(450,count*8)))))
    altitude = number(data.get('altitude_m', 45), 'Altitude', 1, 100)
    speed = number(data.get('speed_mps', 5), 'Speed', 1, 12)
    layer = number(data.get('altitude_step_m',5),'Altitude layer separation',.3,20)
    stagger = number(data.get('stagger_s',5),'Launch stagger',1,30)
    end_action=data.get('end_action','RTL')
    if end_action not in ['RTL','LAND_AT_END']:raise ValueError('Select RTL or LAND_AT_END')
    if end_action=='LAND_AT_END' and data.get('landing_sites_clear') is not True:raise ValueError('Confirm simulated landing sites before using land-at-end')
    selected = data.get('drone_ids', [])
    if not isinstance(selected, list) or not selected or any(not isinstance(d,str) for d in selected) or len(selected) != len(set(selected)):
        raise ValueError('Select distinct registered aircraft (at least one)')
    if any(not isinstance(d, str) or d not in eligible for d in selected):
        raise ValueError('Selected aircraft must be registered and ready')
    if altitude + layer * (len(selected) - 1) > 120:
        raise ValueError(f'Altitude layers exceed the prototype 120 m planning limit; select at most {int((120-altitude)//layer)+1} aircraft at these settings')
    minx, miny, maxx, maxy = metric.bounds
    homes=data.get('_launch_coordinates',{})
    known={d:project(*homes[d]) for d in selected if d in homes}
    if len(known)==len(selected) and len(selected)>1:
        spread_x=max(p[0] for p in known.values())-min(p[0] for p in known.values())
        spread_y=max(p[1] for p in known.values())-min(p[1] for p in known.values())
        axis='row' if spread_y>spread_x else 'column'
        ranked=sorted(selected,key=lambda d:known[d][1 if axis=='row' else 0])
    else:
        axis='row' if maxy-miny>maxx-minx else 'column';ranked=list(selected)
    if data.get('_launch_axis') in ['row','column'] and len(known)==len(selected):
        axis=data['_launch_axis'];ranked=sorted(selected,key=lambda d:known[d][1 if axis=='row' else 0])
    cols, rows = math.ceil((maxx-minx)/spacing), math.ceil((maxy-miny)/spacing)
    if cols * rows > MAX_CELLS * 2:
        raise ValueError('Use larger cells or a smaller boundary (maximum 600 searched cells)')
    cell_width=spacing;cell_height=spacing
    if data.get('auto_grid') is True and (cols if axis=='column' else rows)<len(selected):
        if axis=='column':
            cols=len(selected);rows=min(rows,max(1,MAX_CELLS//cols));cell_width=(maxx-minx)/cols;cell_height=(maxy-miny)/rows
        else:
            rows=len(selected);cols=min(cols,max(1,MAX_CELLS//rows));cell_width=(maxx-minx)/cols;cell_height=(maxy-miny)/rows
    cells = []
    for col in range(cols):
        for row in range(rows):
            clip = metric.intersection(box(minx+col*cell_width, miny+row*cell_height, minx+(col+1)*cell_width, miny+(row+1)*cell_height))
            if clip.is_empty or clip.area < .01:
                continue
            pieces = list(clip.geoms) if clip.geom_type == 'MultiPolygon' else [clip]
            for piece in pieces:
                if piece.geom_type != 'Polygon' or piece.area < .01:
                    continue
                cx=min(minx+(col+.5)*cell_width,(minx+col*cell_width+maxx)/2)
                cy=min(miny+(row+.5)*cell_height,(miny+row*cell_height+maxy)/2)
                grid_point=Point(cx,cy);point_source='grid-centre'
                if piece.covers(grid_point):representative=grid_point
                else:
                    sweep=LineString([(cx,miny),(cx,maxy)]) if axis=='column' else LineString([(minx,cy),(maxx,cy)])
                    clipped=sweep.intersection(piece)
                    if not clipped.is_empty:representative=nearest_points(clipped,grid_point)[0];point_source='clipped-lane'
                    else:representative=piece.representative_point();point_source='edge-adjustment' 
                owner = selected[min(len(selected)-1, int(col * len(selected) / cols))]
                cells.append({'id': f'cell-{len(cells)+1:03}', 'drone_id': owner, 'column': col, 'row': row,
                              'area_m2': round(piece.area, 2), 'geometry': mapping(transform(piece, unproject, interleaved=False)),
                              'center': list(unproject(representative.x, representative.y)), 'point_source':point_source, 'status': 'pending'})
    if not cells or len(cells) > MAX_CELLS:
        raise ValueError('Plan must contain 1 to 600 cells; adjust the cell size')
    if len(selected) > len(cells):
        raise ValueError('There are fewer search cells than selected aircraft; use smaller cells or select fewer aircraft')
    # Balanced contiguous sweeps, oriented to the actual launch-site spread.
    # This reduces crossing launch transits compared with fixed east/west sectors.
    other='column' if axis=='row' else 'row'
    ordered=sorted(cells,key=lambda c:(c[axis],c[other] if c[axis]%2==0 else -c[other]))
    strips=sorted({c[axis] for c in cells});strip_index={value:i for i,value in enumerate(strips)}
    for index,cell in enumerate(ordered):
        # Whole strips avoid interlocking convex transit/early-RTL envelopes at
        # close altitude layers. Narrow boxes fall back to cell allocation; the
        # physical corridor check still refuses an unsafe overlap.
        slot=strip_index[cell[axis]]*len(ranked)//len(strips) if len(strips)>=len(ranked) else index*len(ranked)//len(ordered)
        if data.get('_launch_nearest') and len(known)==len(selected):
            component=1 if axis=='row' else 0
            step=cell_height if axis=='row' else cell_width
            midpoint=min((miny if axis=='row' else minx)+(cell[axis]+.5)*step,((miny if axis=='row' else minx)+cell[axis]*step+(maxy if axis=='row' else maxx))/2)
            cell['drone_id']=min(ranked,key=lambda d:abs(known[d][component]-midpoint))
        else:cell['drone_id']=ranked[slot]
    assignments = []
    cross_component=1 if axis=='column' else 0
    centre=(miny+maxy)/2 if axis=='column' else (minx+maxx)/2
    forward=not known or sum(p[cross_component] for p in known.values())/len(known)<=centre
    first_heading=('north' if forward else 'south') if axis=='column' else ('east' if forward else 'west')
    for index, drone_id in enumerate(selected):
        own = [c for c in ordered if c['drone_id']==drone_id]
        own_strips=sorted({c[axis] for c in own});local_strip={value:i for i,value in enumerate(own_strips)}
        own.sort(key=lambda c:(c[axis],c[other] if (local_strip[c[axis]]%2==0)==forward else -c[other]))
        if not own:
            raise ValueError('Area is too narrow for this fleet; reduce aircraft or cell size')
        route, metric_route = [], [];previous_strip=None
        for cell in own:
            target = project(*cell['center'])
            if metric_route and previous_strip!=cell[axis]:
                previous=metric_route[-1]
                corner=(target[0],previous[1]) if axis=='column' else (previous[0],target[1])
                if metric.buffer(.001).covers(LineString([previous,corner,target])):
                    segment=([corner] if math.dist(previous,corner)>.001 and math.dist(corner,target)>.001 else [])+[target]
                else:segment=_path_within(metric,previous,target)
            else:segment=_path_within(metric,metric_route[-1],target) if metric_route else [target]
            for j, waypoint in enumerate(segment):
                metric_route.append(waypoint);last=j==len(segment)-1
                route.append({'coordinate':list(unproject(*waypoint)),'cell_id':cell['id'] if last else None,
                              'sequence':len(route)+1,'sweep_line':local_strip[cell[axis]]+1,
                              'segment_kind':'sweep' if last and cell['point_source']!='edge-adjustment' else 'boundary-connector'})
            previous_strip=cell[axis]
        if len(route)>600:raise ValueError('Search route exceeds 600 waypoints per aircraft; use a coarser grid')
        length = sum(math.dist(a,b) for a,b in zip(metric_route, metric_route[1:]))
        assignments.append({'drone_id': drone_id, 'cell_count': len(own), 'lane_index':ranked.index(drone_id)+1,
                            'grid_columns':[min(c['column'] for c in own)+1,max(c['column'] for c in own)+1],
                            'grid_rows':[min(c['row'] for c in own)+1,max(c['row'] for c in own)+1],
                            'sweep_axis':'north-south' if axis=='column' else 'east-west','first_heading':first_heading,
                            'altitude_m': altitude+index*layer,
                            'launch_delay_s': index*stagger, 'route': route, 'distance_m': round(length,1),
                            'estimated_minutes': round((length/speed+len(own)*2)/60,1)})
    if data.get('_enforce_corridor_spacing') and len(known)==len(selected) and len(selected)>1:
        from separation import check_corridors
        states={d:{'navigation':{'lon':homes[d][0],'lat':homes[d][1]}} for d in selected}
        try:check_corridors({'assignments':assignments},states)
        except ValueError as original:
            if data.get('_try_spacing_alternatives',True):
                for candidate_axis in [axis,other]:
                    candidate={**data,'_launch_nearest':True,'_launch_axis':candidate_axis,'_try_spacing_alternatives':False}
                    try:return plan_mission(candidate,eligible)
                    except ValueError:pass
                raise ValueError('Cannot divide this area into separated launch/search/RTL corridors for the selected fleet. Move launch sites, enlarge the area or select fewer drones. '+str(original)) from None
            raise
    return {'name': str(data.get('name', 'Search mission')).strip()[:90] or 'Search mission',
            'boundary': mapping(polygon), 'area_m2': round(metric.area,1), 'spacing_m': spacing,
            'altitude_m': altitude, 'speed_mps': speed,'altitude_step_m':layer,'stagger_s':stagger,'end_action':end_action,'landing_sites_clear':data.get('landing_sites_clear',False), 'cells': cells, 'assignments': assignments,
            'coverage_pct': 0, 'status': 'draft', 'simulation_only': True,
            'route_pattern':'parallel-grid-sweep','grid_layout':{'columns':cols,'rows':rows,'cell_width_m':cell_width,'cell_height_m':cell_height,'partition_axis':axis,'lane_order':ranked,'first_heading':first_heading},
            'allocation_strategy':'launch-proximity' if data.get('_launch_nearest') else 'balanced-strips',
            'planning_note': 'Cell visitation represents simulated coverage. Sensor footprint, transit paths and installed flight limits require field validation.'}


def point_mission(data,eligible):
    """Explicit ordered waypoints; marker polygons are not searched-area claims."""
    raw=data.get('points')
    if not isinstance(raw,list) or not 1<=len(raw)<=600:raise ValueError('Add 1–600 waypoints')
    points=[]
    for p in raw:
        if not isinstance(p,(list,tuple)) or len(p)!=2:raise ValueError('Waypoints must be [longitude, latitude]')
        points.append([number(p[0],'Longitude',-180,180),number(p[1],'Latitude',-75,75)])
    ids=data.get('drone_ids')
    if not isinstance(ids,list) or not ids or any(not isinstance(d,str) or d not in eligible for d in ids) or len(ids)!=len(set(ids)):raise ValueError('Select distinct ready aircraft')
    if len(ids)>len(points):raise ValueError('Add at least one waypoint per selected aircraft')
    alt=number(data.get('altitude_m',30),'Altitude',1,100);layer=number(data.get('altitude_step_m',5),'Altitude layer separation',.3,20)
    speed=number(data.get('speed_mps',5),'Speed',1,12);stagger=number(data.get('stagger_s',5),'Launch stagger',1,30)
    if alt+layer*(len(ids)-1)>120:raise ValueError('Assigned altitude layers exceed 120 m')
    if data.get('end_action','RTL')!='RTL':raise ValueError('Point missions currently end in RTL')
    lat0=sum(p[1] for p in points)/len(points);lon0=sum(p[0] for p in points)/len(points);sx=EARTH_M_PER_DEG*math.cos(math.radians(lat0))
    project=lambda x,y,z=None:((x-lon0)*sx,(y-lat0)*EARTH_M_PER_DEG)
    unproject=lambda x,y,z=None:(x/sx+lon0,y/EARTH_M_PER_DEG+lat0)
    metric=[project(*p) for p in points]
    if len(metric)>1 and max(math.dist(a,b) for a,b in zip(metric,metric[1:]))>2000:raise ValueError('Point-route legs must be at most 2 km')
    corridor=MultiPoint(metric).convex_hull.buffer(15)
    cells=[];assignments=[]
    for i,p in enumerate(points):
        owner=ids[i*len(ids)//len(points)];marker=Point(metric[i]).buffer(1,quad_segs=4)
        cells.append({'id':f'wp-{i+1:03}','drone_id':owner,'center':p,'area_m2':0,'column':i,'row':0,'geometry':mapping(transform(marker,unproject,interleaved=False)),'status':'pending','objective':'waypoint'})
    for i,drone_id in enumerate(ids):
        own=[c for c in cells if c['drone_id']==drone_id];coords=[project(*c['center']) for c in own]
        length=sum(math.dist(a,b) for a,b in zip(coords,coords[1:]))
        assignments.append({'drone_id':drone_id,'cell_count':len(own),'altitude_m':alt+i*layer,'launch_delay_s':i*stagger,'route':[{'coordinate':c['center'],'cell_id':c['id']} for c in own],'distance_m':length,'estimated_minutes':length/speed/60})
    return {'name':str(data.get('name','Waypoint mission'))[:90],'route_type':'points','coverage_metric':'waypoints visited','boundary':mapping(transform(corridor,unproject,interleaved=False)),'area_m2':0,'spacing_m':0,'altitude_m':alt,'speed_mps':speed,'altitude_step_m':layer,'stagger_s':stagger,'end_action':'RTL','landing_sites_clear':False,'cells':cells,'assignments':assignments,'coverage_pct':0,'status':'draft','simulation_only':True,'planning_note':'Explicit ordered waypoint routes; marker polygons do not represent searched area. Review launch-to-route transit and obstacles.'}
