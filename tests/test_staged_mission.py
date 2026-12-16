import threading,time,sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'backend')]
from hardware_flight import HardwareFlight
from shared.flight_protocol import digest


def fleet(monkeypatch,hover=False):
    import hardware_flight as module
    h=HardwareFlight.__new__(HardwareFlight);h.lock=threading.RLock();h.cancel=threading.Event()
    assignments=[{'drone_id':k,'altitude_m':10+i*2,'route':[{'coordinate':[80+i*.001,16]}]} for i,k in enumerate(['a','b','c'])]
    p={'id':'m','assignments':assignments,'speed_mps':2,'end_action':'RTL','stagger_s':5}
    h.plan=lambda _:p;h.phase='guided-hover' if hover else 'prepared';h.mission_id='m';h.states={};h.prepared={}
    for a in assignments:
        value=digest({**a,'speed_mps':2,'end_action':'RTL'});h.prepared[a['drone_id']]=value
        h.states[a['drone_id']]={'received_at':time.time(),'ready':not hover,'armed':hover,'plan_hash':value,'actions':['prepare-takeoff','takeoff','start-search'],'mode':'GUIDED','phase':'manual-flight','navigation':{'valid':True},'altitude_m':a['altitude_m'],'landed_state':2 if hover else 1}
    h.control=SimpleNamespace(lock=threading.RLock(),missions={'m':p},event=Mock(),store=SimpleNamespace(put=Mock()),active_id=None)
    h.begin=lambda phase,job:job() or {'accepted':True};h.check_separation=Mock()
    monkeypatch.setattr(module,'check_layers',Mock());monkeypatch.setattr(module,'check_corridors',Mock())
    return h


def test_all_three_mission_stages_are_concurrent_and_ordered(monkeypatch):
    h=fleet(monkeypatch);barriers={k:threading.Barrier(3) for k in ['prepare-takeoff','takeoff','start-search']};events=[]
    def send(key,action,payload,timeout):
        events.append((action,key));barriers[action].wait(timeout=3)
        if action=='prepare-takeoff':return {'armed':True,'mode':'GUIDED','takeoff_ready':True}
        if action=='takeoff':return {'mode':'GUIDED','altitude_m':payload['altitude_m']}
        return {'mode':'AUTO'}
    h.send=send;h.launch('m','LAUNCH m')
    assert [a for a,k in events]==['prepare-takeoff']*3+['takeoff']*3+['start-search']*3
    assert h.phase=='searching' and h.control.missions['m']['status']=='active'


@pytest.mark.parametrize('failed',['prepare-takeoff','takeoff','start-search'])
def test_failed_stage_blocks_later_stages_and_records_recovery(monkeypatch,failed):
    h=fleet(monkeypatch);events=[]
    def send(key,action,payload,timeout):
        events.append(action)
        if action==failed and key=='b':raise RuntimeError('native rejection')
        return {'armed':True,'mode':'AUTO' if action=='start-search' else 'GUIDED','takeoff_ready':True,'altitude_m':payload.get('altitude_m',10)}
    h.send=send
    with pytest.raises(ValueError,match='Fleet start stopped'):h.launch('m','LAUNCH m')
    order=['prepare-takeoff','takeoff','start-search']
    assert not any(k in events for k in order[order.index(failed)+1:])
    assert h.control.missions['m']['status']=='paused'
    assert 'disarm' in events


def test_verified_hover_skips_arming_and_climb(monkeypatch):
    h=fleet(monkeypatch,True);h.send=Mock(return_value={'mode':'AUTO'})
    h.launch('m','LAUNCH m')
    assert {c.args[1] for c in h.send.call_args_list}=={'start-search'}


def test_old_companion_blocks_staged_start_before_dispatch(monkeypatch):
    h=fleet(monkeypatch);h.states['b']['actions']=['launch'];h.send=Mock()
    with pytest.raises(ValueError,match='Update every companion'):h.launch('m','LAUNCH m')
    h.send.assert_not_called()
