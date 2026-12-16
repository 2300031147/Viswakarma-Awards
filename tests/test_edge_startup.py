from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'edge')]
import flight_agent


def heartbeat(component=1,kind=2):
    return SimpleNamespace(autopilot=3,type=kind,get_srcComponent=lambda:component,get_srcSystem=lambda:7)


def test_startup_uses_received_autopilot_heartbeat_without_component_cache(tmp_path,monkeypatch):
    link=Mock();link.messages={}
    valid=heartbeat()
    link.recv_match.side_effect=[heartbeat(component=191),heartbeat(kind=6),valid]
    client=Mock()
    monkeypatch.setattr(flight_agent.mavutil,'mavlink_connection',lambda *a,**kw:link)
    monkeypatch.setattr(flight_agent.mqtt,'Client',lambda *a,**kw:client)
    agent=flight_agent.FlightAgent('/dev/test','test-drone','k'*43,'localhost',state_dir=tmp_path)
    assert agent.cache['HEARTBEAT'] is valid
    assert (link.target_system,link.target_component)==(7,1)
    link.mav.request_data_stream_send.assert_called_once_with(7,1,0,5,1)


def test_startup_timeout_closes_usb_and_mqtt(tmp_path,monkeypatch):
    link=Mock();client=Mock()
    monkeypatch.setattr(flight_agent.mavutil,'mavlink_connection',lambda *a,**kw:link)
    monkeypatch.setattr(flight_agent.mqtt,'Client',lambda *a,**kw:client)
    def timeout(*args):raise TimeoutError('FC heartbeat unavailable')
    monkeypatch.setattr(flight_agent,'wait_for_autopilot',timeout)
    with pytest.raises(TimeoutError):
        flight_agent.FlightAgent('/dev/test','test-drone','k'*43,'localhost',state_dir=tmp_path)
    link.close.assert_called_once();client.disconnect.assert_called_once();client.loop_stop.assert_called_once()


def test_rc_diagnostics_separate_fresh_frames_from_receiver_health():
    agent=flight_agent.FlightAgent.__new__(flight_agent.FlightAgent)
    agent.cache={'RC_CHANNELS':SimpleNamespace(chancount=4,chan1_raw=1500,chan2_raw=1500,chan3_raw=1000,chan4_raw=65535,rssi=255),
                 'SYS_STATUS':SimpleNamespace(onboard_control_sensors_present=1<<16,onboard_control_sensors_health=0)}
    agent.fresh=lambda name:True
    result=agent.rc_status()
    assert result['fresh'] and result['receiver_present'] and result['receiver_healthy'] is False
    assert result['channels_pwm']==[1500,1500,1000,None] and result['rssi'] is None
    agent.fresh=lambda name:False
    assert agent.rc_status()=={'fresh':False,'receiver_present':None,'receiver_healthy':None,'channels_pwm':[],'rssi':None}


def test_missing_stream_requests_recover_after_loss_without_flooding(monkeypatch):
    agent=flight_agent.FlightAgent.__new__(flight_agent.FlightAgent)
    agent.m=Mock(target_system=7,target_component=1)
    agent.seen={};agent.stream_requests={}
    now=[100.0];monkeypatch.setattr(flight_agent.time,'monotonic',lambda:now[0])
    agent.request_missing_telemetry()
    requested={c.args[4] for c in agent.m.mav.command_long_send.call_args_list}
    assert requested=={1,24,30,33,65,74,193,245}
    assert all(c.args[:4]==(7,1,511,0) for c in agent.m.mav.command_long_send.call_args_list)
    agent.m.mav.command_long_send.reset_mock()
    # A lost request is retried only after the cooldown.
    now[0]=109;agent.request_missing_telemetry()
    agent.m.mav.command_long_send.assert_not_called()
    # All but GPS arrive. Re-request GPS without touching healthy streams.
    now[0]=110
    agent.seen={name:110 for name in flight_agent.TELEMETRY_INTERVALS if name!='GPS_RAW_INT'}
    agent.request_missing_telemetry()
    agent.m.mav.command_long_send.assert_called_once_with(7,1,511,0,24,500000,0,0,0,0,0)
    # A later FC stream reset can also recover.
    agent.m.mav.command_long_send.reset_mock();now[0]=121
    agent.request_missing_telemetry()
    assert agent.m.mav.command_long_send.call_count==8

def test_native_prearm_health_is_not_confused_with_agent_connectivity(monkeypatch):
    flag=flight_agent.mavutil.mavlink.MAV_SYS_STATUS_PREARM_CHECK
    a=flight_agent.FlightAgent.__new__(flight_agent.FlightAgent)
    a.cache={'SYS_STATUS':SimpleNamespace(battery_remaining=99,onboard_control_sensors_present=flag,onboard_control_sensors_health=0),
             'GPS_RAW_INT':SimpleNamespace(fix_type=3,satellites_visible=12),
             'EKF_STATUS_REPORT':SimpleNamespace(flags=16),
             'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=1)}
    a.fresh=lambda *args:True;a.armed=lambda:False;a.last_gcs=100
    a.params={'ARMING_SKIPCHK':0,'FS_GCS_ENABLE':1,'MAV_GCS_SYSID':255}
    monkeypatch.setattr(flight_agent.time,'monotonic',lambda:100)
    assert a.native_prearm_status() is False
    assert 'Native FC pre-arm checks have not passed; review FC alerts' in a.blockers()
    a.cache['SYS_STATUS'].onboard_control_sensors_health=flag
    assert a.native_prearm_status() is True and a.blockers()==[]
    a.fresh=lambda *args:False
    assert a.native_prearm_status() is None


def test_absent_native_prearm_flag_is_unknown_instead_of_passed():
    a=flight_agent.FlightAgent.__new__(flight_agent.FlightAgent)
    a.cache={'SYS_STATUS':SimpleNamespace(onboard_control_sensors_present=0)};a.fresh=lambda *args:True
    assert a.native_prearm_status() is None
