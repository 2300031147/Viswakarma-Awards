"""Optional fixed ground-plane calibration. Never uses aircraft GPS as a victim location.
H maps rectified image pixels into east/north metres about a surveyed origin.
Valid only for the same fixed camera pose, ground plane and lens used in calibration.
"""
import math

def project_ground(u,v,calibration):
    h=calibration['pixel_to_ground'];lat,lon=calibration['origin_lat_lon'];uncertainty=float(calibration['uncertainty_m'])
    if len(h)!=3 or any(len(row)!=3 for row in h) or not all(math.isfinite(float(x)) for row in h for x in row):raise ValueError('Expected a finite 3×3 homography')
    if not (-75<=lat<=75 and -180<=lon<=180 and uncertainty>0):raise ValueError('Invalid calibration origin or uncertainty')
    w=h[2][0]*u+h[2][1]*v+h[2][2]
    if abs(w)<1e-9:raise ValueError('Point lies on the projection horizon')
    east=(h[0][0]*u+h[0][1]*v+h[0][2])/w;north=(h[1][0]*u+h[1][1]*v+h[1][2])/w
    if math.hypot(east,north)>1000:raise ValueError('Projection exceeds the 1 km calibration envelope')
    return {'lat':lat+north/111320,'lon':lon+east/(111320*math.cos(math.radians(lat))),'uncertainty_m':uncertainty,'location_basis':'surveyed fixed-camera ground-plane calibration'}
