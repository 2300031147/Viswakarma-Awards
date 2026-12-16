from pymavlink import mavutil
import time
m=mavutil.mavlink_connection('tcp:127.0.0.1:5760',source_system=250);m.wait_heartbeat(timeout=10);print('HEARTBEAT',m.target_system,flush=True)
m.mav.request_data_stream_send(m.target_system,1,mavutil.mavlink.MAV_DATA_STREAM_ALL,5,1)
start=time.monotonic();last=0
while time.monotonic()-start<12:
    m.mav.heartbeat_send(6,8,0,0,0)
    msg=m.recv_match(blocking=True,timeout=1)
    if msg and msg.get_type() in ['STATUSTEXT','EKF_STATUS_REPORT','GLOBAL_POSITION_INT','SYS_STATUS']:
        if msg.get_type()=='STATUSTEXT' or time.monotonic()-last>2: print(msg,flush=True);last=time.monotonic()
m.set_mode('GUIDED');time.sleep(1)
m.mav.command_long_send(m.target_system,1,400,0,1,0,0,0,0,0,0)
end=time.monotonic()+12
while time.monotonic()<end:
    msg=m.recv_match(type=['STATUSTEXT','COMMAND_ACK','HEARTBEAT'],blocking=True,timeout=1)
    if msg:print(msg,flush=True)
    if msg and msg.get_type()=='HEARTBEAT' and msg.base_mode&128:print('ARMED',flush=True);break
m.close()
