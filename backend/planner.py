"""Metric, bounded search-grid planning. Geometry is planning evidence, not flight clearance."""
import math
from heapq import heappop, heappush
from shapely.geometry import Polygon, box, LineString, mapping
from shapely.ops import transform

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
    metric = transform(project, polygon)
    if not 400 <= metric.area <= 2_000_000:
        raise ValueError('Prototype search area must be between 400 m² and 2 km²')
    spacing = number(data.get('spacing_m', 45), 'Cell size', 10, 100)
    altitude = number(data.get('altitude_m', 45), 'Altitude', 10, 100)
    speed = number(data.get('speed_mps', 5), 'Speed', 1, 12)
    selected = data.get('drone_ids', [])
    if not isinstance(selected, list) or not 1 <= len(selected) <= 10 or len(selected) != len(set(selected)):
        raise ValueError('Select 1 to 10 distinct aircraft')
    if any(not isinstance(d, str) or d not in eligible for d in selected):
        raise ValueError('Selected aircraft must be registered and ready')
    if altitude + 5 * (len(selected) - 1) > 120:
        raise ValueError('Altitude layers exceed the prototype 120 m planning limit')
    minx, miny, maxx, maxy = metric.bounds
    cols, rows = math.ceil((maxx-minx)/spacing), math.ceil((maxy-miny)/spacing)
    if cols * rows > MAX_CELLS * 2:
        raise ValueError('Use larger cells or a smaller boundary (maximum 600 searched cells)')
    cells = []
    for col in range(cols):
        for row in range(rows):
            clip = metric.intersection(box(minx+col*spacing, miny+row*spacing, minx+(col+1)*spacing, miny+(row+1)*spacing))
            if clip.is_empty or clip.area < 1:
                continue
            pieces = list(clip.geoms) if clip.geom_type == 'MultiPolygon' else [clip]
            for piece in pieces:
                if piece.geom_type != 'Polygon' or piece.area < 1:
                    continue
                representative = piece.representative_point()
                owner = selected[min(len(selected)-1, int(col * len(selected) / cols))]
                cells.append({'id': f'cell-{len(cells)+1:03}', 'drone_id': owner, 'column': col, 'row': row,
                              'area_m2': round(piece.area, 2), 'geometry': mapping(transform(unproject, piece)),
                              'center': list(unproject(representative.x, representative.y)), 'status': 'pending'})
    if not cells or len(cells) > MAX_CELLS:
        raise ValueError('Plan must contain 1 to 600 cells; adjust the cell size')
    assignments = []
    for index, drone_id in enumerate(selected):
        own = sorted([c for c in cells if c['drone_id'] == drone_id], key=lambda c: (c['column'], c['row'] if c['column'] % 2 == 0 else -c['row']))
        if not own:
            raise ValueError('Area is too narrow for this fleet; reduce aircraft or cell size')
        route, metric_route = [], []
        for cell in own:
            target = project(*cell['center'])
            segment = _path_within(metric, metric_route[-1], target) if metric_route else [target]
            for j, waypoint in enumerate(segment):
                metric_route.append(waypoint)
                route.append({'coordinate': list(unproject(*waypoint)), 'cell_id': cell['id'] if j == len(segment)-1 else None})
        length = sum(math.dist(a,b) for a,b in zip(metric_route, metric_route[1:]))
        assignments.append({'drone_id': drone_id, 'cell_count': len(own), 'altitude_m': altitude+index*5,
                            'launch_delay_s': index*5, 'route': route, 'distance_m': round(length,1),
                            'estimated_minutes': round((length/speed+len(own)*2)/60,1)})
    return {'name': str(data.get('name', 'Search mission')).strip()[:90] or 'Search mission',
            'boundary': mapping(polygon), 'area_m2': round(metric.area,1), 'spacing_m': spacing,
            'altitude_m': altitude, 'speed_mps': speed, 'cells': cells, 'assignments': assignments,
            'coverage_pct': 0, 'status': 'draft', 'simulation_only': True,
            'planning_note': 'Cell visitation represents simulated coverage. Sensor footprint, transit paths and installed flight limits require field validation.'}
