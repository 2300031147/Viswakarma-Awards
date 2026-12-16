import sys,json,time,queue,threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend'),str(Path(__file__).resolve().parents[1]/'edge')]
from shared.flight_protocol import envelope,sign
from flight_agent import FlightAgent
from hardware_flight import HardwareFlight
from server import create_app
KEY='communication-resilience-key-at-least-32-chars'


def agent(tmp_path):
    a=FlightAgent.__new__(FlightAgent);a.id='unit';a.session='session';a.key=KEY
    a.queue=queue.Queue(maxsize=2);a.used=[];a.replay_path=tmp_path/'commands.json'
    a.interrupt=threading.Event();a.last_gcs=0.;a.last_keepalive_issued=float('-inf')
    a.link_diagnostics={'connected':False,'connect_count':0,'disconnect_count':0,'rejected_messages':0,'last_error':''}
    a.publish=Mock();return a


def incoming(a,action,**changes):
    packet=envelope(a.id,'command',{'action':action},KEY,session=a.session)
    packet=sign({**packet,**changes},KEY)
    a.incoming(None,None,SimpleNamespace(retain=False,payload=json.dumps(packet).encode()))
    return packet


def test_journal_io_failure_is_contained_and_not_marked_executed(tmp_path):
    a=agent(tmp_path);a.replay_path=tmp_path/'missing'/'commands.json'
    p=incoming(a,'arm')
    assert a.queue.empty() and not a.used
    assert a.link_diagnostics['rejected_messages']==1
    incoming(a,'keepalive');assert a.last_gcs>0


def test_full_command_queue_does_not_consume_replay_id(tmp_path):
    a=agent(tmp_path);incoming(a,'arm');incoming(a,'takeoff');before=list(a.used)
    packet=incoming(a,'set-mode')
    assert a.used==before and packet['id'] not in a.used


def test_hold_supersedes_queued_flight_commands_without_executing_them(tmp_path):
    a=agent(tmp_path);first=incoming(a,'arm');second=incoming(a,'takeoff');incoming(a,'hold')
    assert a.interrupt.is_set() and a.queue.qsize()==1
    assert a.queue.get_nowait()['payload']['action']=='hold'
    assert {c.kwargs['command_id'] for c in a.publish.call_args_list}=={first['id'],second['id']}


def test_replayed_keepalive_cannot_extend_gcs_freshness(tmp_path):
    a=agent(tmp_path);packet=incoming(a,'keepalive');a.last_gcs=42.
    a.incoming(None,None,SimpleNamespace(retain=False,payload=json.dumps(packet).encode()))
    assert a.last_gcs==42.
    incoming(a,'keepalive');assert a.last_gcs>42


def hardware(tmp_path):
    _,_,c=create_app(str(tmp_path/'state.db'),mode='monitor');h=c.hardware
    h.keys['unit']=KEY;return h


def status(h,session,issued,mode):
    packet=envelope('unit','status',{'fc_connected':True,'mode':mode,'ready':False},KEY,session=session)
    packet=sign({**packet,'issued_at':issued,'expires_at':issued+12},KEY)
    h.message(None,None,SimpleNamespace(retain=False,topic='apex/flight/unit/status',payload=json.dumps(packet).encode()))


def test_out_of_order_status_cannot_roll_back_current_mode(tmp_path):
    h=hardware(tmp_path);now=time.time();status(h,'one',now,'GUIDED');status(h,'one',now-1,'STABILIZE')
    assert h.states['unit']['mode']=='GUIDED'


def test_retired_agent_session_cannot_reappear_and_flip_state(tmp_path):
    h=hardware(tmp_path);now=time.time()
    status(h,'old',now-1,'STABILIZE');status(h,'new',now,'GUIDED');status(h,'old',now+.1,'STABILIZE')
    assert h.states['unit']['session']=='new' and h.states['unit']['mode']=='GUIDED'


def test_keepalive_recovery_continues_without_marking_stale_agent_online(tmp_path):
    h=hardware(tmp_path);now=time.time();status(h,'s',now,'GUIDED');h.states['unit']['received_at']=now-30
    h.client=Mock();h.keepalive_once()
    assert h.client.publish.call_count==1
    probe=json.loads(h.client.publish.call_args.args[1]);assert probe['payload']['action']=='status-probe'
    assert not h.snapshot()['agents']['unit']['online']
    h.states['unit']['received_at']=now-601;h.client.reset_mock();h.keepalive_once()
    h.client.publish.assert_not_called()


def test_bad_agent_record_does_not_stop_other_keepalive_probes(tmp_path):
    h=hardware(tmp_path);h.states={'bad':{'received_at':time.time()},'unit':{'received_at':time.time(),'session':'ok'}};h.client=Mock()
    h.keepalive_once();assert h.client.publish.call_count==1


def test_malformed_topic_cannot_raise_in_gcs_callback(tmp_path):
    h=hardware(tmp_path);h.message(None,None,SimpleNamespace(retain=False,topic='bad',payload=b'{}'))
    assert not h.states


def test_connection_diagnostics_record_disconnect_reason(tmp_path):
    a=agent(tmp_path);client=Mock();a.mqtt_connected(client,None,None,0,None)
    a.mqtt_disconnected(client,None,None,'connection lost',None)
    assert a.link_diagnostics['connect_count']==1 and a.link_diagnostics['disconnect_count']==1
    assert not a.link_diagnostics['connected'] and a.link_diagnostics['last_error']=='connection lost'


def test_status_probe_never_extends_authenticated_gcs_watchdog(tmp_path):
    a=agent(tmp_path);a.last_gcs=42.;a.last_publish=100.
    incoming(a,'status-probe')
    assert a.last_gcs==42. and a.last_publish==0. and a.queue.empty()
