#!/usr/bin/env python3
"""Read-only MAVLink companion adapter for the VENTUNO Q Linux environment.
Only stream requests and GCS heartbeats are sent; no arming, parameter writes or flight commands.
"""
import argparse
import math
import time
from pymavlink import mavutil
from common import IngestClient

def normalize(messages,drone_id,transport='mqtt',has_trusted_origin=False,gps_fresh=True):
    g=messages.get('GLOBAL_POSITION_INT');h=messages.get('HEARTBEAT');s=messages.get('SYS_STATUS');gps=messages.get('GPS_RAW_INT')
    if not g or not h or not gps or ((gps.fix_type<3 or not gps_fresh) and not has_trusted_origin):return None
    packet={'type':'telemetry','transport':transport,'drone_id':drone_id,'timestamp':time.time(),'lat':g.lat/1e7,'lon':g.lon/1e7,'altitude_m':g.relative_alt/1000,'heading_deg':0 if g.hdg==65535 else g.hdg/100,'speed_mps':math.hypot(g.vx,g.vy)/100,'battery_pct':max(0,s.battery_remaining) if s else 0,'voltage_v':s.voltage_battery/1000 if s else 0,'gps_sats':gps.satellites_visible if gps else 0,'gps_fix':gps.fix_type if gps_fresh else 0,'mode':mavutil.mode_string_v10(h),'armed':bool(h.base_mode&128)}
    packet.update(position_source='gps' if gps_fresh and gps.fix_type>=3 else 'autopilot-estimate',vn_mps=g.vx/100,ve_mps=g.vy/100)
    ekf=messages.get('EKF_STATUS_REPORT')
    if ekf:packet['ekf_position_ok']=bool(ekf.flags&16)
    return packet


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--connection',required=True,help='Explicit MAVLink endpoint, e.g. tcp:127.0.0.1:5760 or /dev/serial/by-id/…');p.add_argument('--drone-id');p.add_argument('--baud',type=int,default=115200);p.add_argument('--transport',choices=['mqtt','sitl'],default='mqtt');a=p.parse_args()
    if not a.drone_id:
        from device_profile import resolve_identity
        a.drone_id=resolve_identity(wait=True)['drone_id']
    client=IngestClient();m=mavutil.mavlink_connection(a.connection,baud=a.baud,source_system=249);cache={};received={};last_push=last_hb=0;has_trusted_origin=False
    if m.wait_heartbeat(timeout=30) is None:
        m.close();client.close();raise TimeoutError('No FC heartbeat; retry USB discovery')
    received['HEARTBEAT']=time.monotonic()
    m.mav.request_data_stream_send(m.target_system,1,0,4,1)
    try:
        while True:
            now=time.monotonic()
            if now-received.get('HEARTBEAT',now)>15:raise ConnectionError('FC heartbeat lost; retry USB discovery')
            if now-last_hb>1:m.mav.heartbeat_send(6,8,0,0,0);last_hb=now
            msg=m.recv_match(blocking=True,timeout=.2)
            if msg:cache[msg.get_type()]=msg;received[msg.get_type()]=now
            # Do not turn a cached old position into a fresh telemetry packet.
            if now-last_push<1 or now-received.get('GLOBAL_POSITION_INT',0)>2 or now-received.get('HEARTBEAT',0)>3:continue
            gps_fresh=now-received.get('GPS_RAW_INT',0)<=3
            if gps_fresh and cache.get('GPS_RAW_INT') and cache['GPS_RAW_INT'].fix_type>=3:has_trusted_origin=True
            fresh_cache=dict(cache)
            if now-received.get('EKF_STATUS_REPORT',0)>3:fresh_cache.pop('EKF_STATUS_REPORT',None)
            packet=normalize(fresh_cache,a.drone_id,a.transport,has_trusted_origin,gps_fresh)
            if packet:
                try:client.send(packet)
                except Exception as e:print('Telemetry upload unavailable:',type(e).__name__,flush=True)
            last_push=now
    finally:m.close()
if __name__=='__main__':main()
