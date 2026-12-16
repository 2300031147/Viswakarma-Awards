import sys,time,threading
from pathlib import Path
from types import SimpleNamespace
from collections import deque
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'edge'))
from flight_agent import FlightAgent


def upload_agent(param='RTL_ALT_M',value=15):
    a=FlightAgent.__new__(FlightAgent);a.params={param:value};a.param_seen={param:time.monotonic()}
    a.armed=lambda:False;a.blockers=lambda:[];a.position=lambda:(16.,80.,0.)
    a.messages=deque();a.reached=set();a.indoor_bench=False;a.interrupt=threading.Event();a.flight_rc_checks=lambda:[]
    a.pump=lambda *args:None
    a.wait=lambda predicate,*args:predicate() or (_ for _ in ()).throw(TimeoutError('Missing acknowledgement'))
    state={'count':0,'requested':0,'sent':{},'read':None};events=[]
    def count(*args):state['count']=args[-1]
    def item(*args):
        state['sent'][args[2]]=SimpleNamespace(seq=args[2],command=args[4],x=args[11],y=args[12],z=args[13],param2=args[8])
    def request(*args):state['read']=args[-1]
    def take(kind,predicate=lambda x:True):
        if kind=='MISSION_REQUEST_INT' and state['requested']<state['count']:
            seq=state['requested'];state['requested']+=1;return SimpleNamespace(seq=seq)
        if kind=='MISSION_ACK' and len(state['sent'])==state['count']:return SimpleNamespace(type=0)
        if kind=='MISSION_ITEM_INT' and state['read'] is not None:
            reply=state['sent'][state['read']];return reply if predicate(reply) else None
    a.take=take
    a.m=SimpleNamespace(target_system=1,mav=SimpleNamespace(mission_count_send=count,mission_item_int_send=item,mission_request_int_send=request,mission_ack_send=lambda *args:None))
    a.command=lambda *args,**kwargs:events.append(args)
    a.set_mode=lambda mode:events.append(('mode',mode))
    return a,state,events


@pytest.mark.parametrize('parameter,value',[('RTL_ALT_M',15),('RTL_ALT',1500)])
def test_low_search_layer_upload_preserves_native_fifteen_metre_rtl(parameter,value):
    a,state,events=upload_agent(parameter,value)
    plan={'altitude_m':2.1336,'speed_mps':2,'route':[{'coordinate':[80.0001,16.]}],'end_action':'RTL'}
    result=a.upload(plan)
    assert result['rtl_altitude_m']==15 and a.verified_rtl_altitude_m==15
    assert a.params=={parameter:value} and not events
    assert state['sent'][1].z==2.1336 and state['sent'][4].command==20


@pytest.mark.parametrize('value',[0,-1,61,float('nan'),True,None])
def test_invalid_native_rtl_cannot_transfer_any_mission_items(value):
    a,state,events=upload_agent(value=value)
    with pytest.raises(ValueError):a.upload({'altitude_m':2,'speed_mps':2,'route':[{'coordinate':[80.,16.]}],'end_action':'RTL'})
    assert not state['sent'] and not events


def test_stale_rtl_configuration_cannot_transfer_items():
    a,state,_=upload_agent();a.param_seen['RTL_ALT_M']=time.monotonic()-46
    with pytest.raises(ValueError,match='fresh'):a.rtl_altitude()
    assert not state['sent']


def test_rtl_change_after_upload_blocks_launch_before_mode_or_arming():
    a,_,events=upload_agent();a.upload({'altitude_m':2,'speed_mps':2,'route':[{'coordinate':[80.,16.]}],'end_action':'RTL'})
    a.params['RTL_ALT_M']=20
    with pytest.raises(ValueError,match='configuration changed'):a.execute({'payload':{'action':'launch','plan_hash':a.plan_hash}})
    assert not events


def test_guided_to_auto_starts_first_search_waypoint_not_takeoff_item():
    a,_,events=upload_agent();a.upload({'altitude_m':3,'speed_mps':2,'route':[{'coordinate':[80.,16.]}],'end_action':'RTL'})
    a.armed=lambda:True;a.mode=lambda:'GUIDED';a.fresh=lambda *args:True
    a.position=lambda:(16.,80.,3.);a.phase='manual-flight';a.flew=True
    a.cache={'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=2)}
    def select(*args):a.cache['MISSION_CURRENT']=SimpleNamespace(seq=args[-1]);events.append(('mission-index',args[-1]))
    a.m.mav.mission_set_current_send=select
    result=a.execute({'payload':{'action':'start-search','plan_hash':a.plan_hash}})
    assert events==[(178,1,2,-1),('mission-index',3),('mode','AUTO')]
    assert result['mission_start_index']==3


@pytest.mark.parametrize('landed,fresh,armed,height,expected',[(1,True,True,3,False),(3,True,True,3,False),(2,False,True,3,False),(2,True,False,3,False),(2,True,True,1,False),(2,True,True,3,True)])
def test_takeoff_requires_airborne_confirmation_not_altitude_alone(landed,fresh,armed,height,expected):
    a,_,_=upload_agent();a.cache={'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=landed)}
    a.fresh=lambda *args:fresh;a.armed=lambda:armed;a.position=lambda:(16.,80.,height)
    assert a.takeoff_confirmed(3) is expected


def test_auto_start_waits_for_delayed_airborne_report():
    a,_,events=upload_agent();a.upload({'altitude_m':3,'speed_mps':2,'route':[{'coordinate':[80.,16.]}],'end_action':'RTL'})
    a.armed=lambda:True;a.mode=lambda:'GUIDED';a.fresh=lambda *args:True
    a.position=lambda:(16.,80.,3.);a.phase='manual-flight';a.flew=True
    a.cache={'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=3)}
    def wait(predicate,timeout,*args):
        if timeout==8 and not predicate():a.cache['EXTENDED_SYS_STATE'].landed_state=2
        assert predicate()
    a.wait=wait
    def select(*args):a.cache['MISSION_CURRENT']=SimpleNamespace(seq=args[-1])
    a.m.mav.mission_set_current_send=select
    assert a.start_search({'plan_hash':a.plan_hash})['mode']=='AUTO'


def test_auto_start_never_bypasses_missing_airborne_report():
    a,_,events=upload_agent();a.upload({'altitude_m':3,'speed_mps':2,'route':[{'coordinate':[80.,16.]}],'end_action':'RTL'})
    a.armed=lambda:True;a.mode=lambda:'GUIDED';a.fresh=lambda *args:True
    a.position=lambda:(16.,80.,3.);a.phase='manual-flight';a.flew=True
    a.cache={'EXTENDED_SYS_STATE':SimpleNamespace(landed_state=1)}
    with pytest.raises(TimeoutError):a.start_search({'plan_hash':a.plan_hash})
    assert events==[]
