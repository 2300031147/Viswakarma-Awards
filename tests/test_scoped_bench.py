import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import Mock
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'backend'),str(ROOT/'edge')]
from bench_profile import BenchProfile,targets,GPS_RC_SKIP,NAMES
from flight_agent import FlightAgent
import flight_agent

ORIGINAL={'ARMING_SKIPCHK':2060,'FS_THR_ENABLE':1,'PILOT_THR_BHV':0}

def profile(tmp_path,fail=None):
    params=dict(ORIGINAL);writes=[]
    def write(name,value):
        writes.append((name,value))
        if fail and fail(name,value):raise RuntimeError('Rejected parameter write')
        params[name]=value
    return BenchProfile(tmp_path/'restore.json',lambda:'cube-unique-id',lambda k:params[k],write),params,writes

def test_only_gps_rc_checks_are_skipped_and_battery_switch_enabled(tmp_path):
    p,params,writes=profile(tmp_path);p.enter()
    assert params=={'ARMING_SKIPCHK':GPS_RC_SKIP,'FS_THR_ENABLE':0,'PILOT_THR_BHV':1}
    assert not params['ARMING_SKIPCHK']&((1<<7)|(1<<8)|(1<<11))
    assert set(k for k,v in writes)==set(NAMES)
    assert p.path.stat().st_mode&0o777==0o600
    p.restore();assert params==ORIGINAL and not p.pending()


def test_partial_failure_rolls_back_and_preserves_journal_if_restore_fails(tmp_path):
    p,params,_=profile(tmp_path,fail=lambda k,v:k=='FS_THR_ENABLE' and v==0)
    with pytest.raises(RuntimeError):p.enter()
    assert params==ORIGINAL and not p.pending()
    p,params,_=profile(tmp_path/'second',fail=lambda k,v:(k=='FS_THR_ENABLE' and v==0) or (k=='ARMING_SKIPCHK' and v==2060))
    with pytest.raises(RuntimeError):p.enter()
    assert p.pending()


def test_recovery_restores_exact_original_only_to_the_same_fc(tmp_path):
    p,params,_=profile(tmp_path);p.enter()
    wrong=BenchProfile(p.path,lambda:'another-fc',lambda k:params[k],Mock())
    with pytest.raises(ValueError,match='different FC'):wrong.restore()
    wrong.write.assert_not_called();assert p.pending()
    recovered=BenchProfile(p.path,lambda:'cube-unique-id',lambda k:params[k],lambda k,v:params.update({k:v}))
    recovered.restore();assert params==ORIGINAL


@pytest.mark.parametrize('bad',[{},dict(ORIGINAL,FS_THR_ENABLE=float('nan')),dict(ORIGINAL,ARMING_SKIPCHK=1.2)])
def test_invalid_snapshot_cannot_change_any_settings(bad):
    with pytest.raises(ValueError):targets(bad)


def agent(monkeypatch):
    a=FlightAgent.__new__(FlightAgent);a.indoor_bench=True;a.bench_rc_profile='gps-rc-bench';a.bench_active=False
    a.params={'ARMING_SKIPCHK':GPS_RC_SKIP,'FS_THR_ENABLE':0};a.last_gcs=100;a.ground=Mock();a.mode=lambda:'ALT_HOLD'
    armed=[False];a.armed=lambda:armed[0];a.instrument_status=lambda:{'voltage_v':24.0}
    a.bench_profile=Mock();commands=[]
    def command(cmd,*p,**kwargs):commands.append((cmd,p));armed[0]=bool(p[0])
    a.command=command;a.wait=lambda f,*args:f() or (_ for _ in ()).throw(TimeoutError())
    monkeypatch.setattr(flight_agent.time,'monotonic',lambda:100)
    return a,armed,commands


def test_manual_bench_arm_has_no_fixed_timer_and_uses_normal_arm(monkeypatch):
    a,armed,commands=agent(monkeypatch)
    result=a.manual('bench-arm',{'props_removed':True})
    assert result['fixed_disarm_timer'] is False and armed[0] and commands==[(400,(1,0))]
    a.bench_watchdog();assert armed[0] and commands==[(400,(1,0))]
    a.manual('disarm',{});assert not armed[0] and commands[-1]==(400,(0,0))


def test_scoped_bench_requires_voltage_confirmation_and_ground(monkeypatch):
    a,_,commands=agent(monkeypatch)
    with pytest.raises(ValueError,match='propellers'):a.manual('bench-arm',{})
    a.instrument_status=lambda:{'voltage_v':None}
    with pytest.raises(ValueError,match='voltage'):a.manual('bench-arm',{'props_removed':True})
    assert not commands


def test_gcs_loss_disarms_and_restores_only_after_ground_confirmation(monkeypatch):
    a,armed,commands=agent(monkeypatch);armed[0]=True;a.bench_active=True;a.last_gcs=90
    a.bench_watchdog()
    assert not armed[0] and commands==[(400,(0,0))]
    a.bench_profile.restore.assert_called_once();assert not a.indoor_bench


def test_no_forced_airborne_disarm_on_missing_ground_confirmation(monkeypatch):
    a,armed,commands=agent(monkeypatch);armed[0]=True;a.bench_active=True;a.last_gcs=90
    a.ground.side_effect=ValueError('Not on ground')
    with pytest.raises(ValueError):a.bench_watchdog()
    assert not commands and armed[0]
    a.bench_profile.restore.assert_not_called()


def test_restart_recovers_armed_bench_only_with_verified_ground_state(monkeypatch):
    a,armed,commands=agent(monkeypatch);armed[0]=True;a.fresh=lambda *args:True
    a.bench_profile.pending.return_value=True
    a.recover_bench()
    assert commands==[(400,(0,0))] and not armed[0]
    a.bench_profile.restore.assert_called_once()
    a,armed,commands=agent(monkeypatch);armed[0]=True;a.fresh=lambda *args:True
    a.bench_profile.pending.return_value=True;a.ground.side_effect=ValueError('Airborne')
    with pytest.raises(ValueError):a.recover_bench()
    assert not commands and armed[0]
    a.bench_profile.restore.assert_not_called()


def test_restart_does_not_disarm_a_different_controller(monkeypatch):
    a,armed,commands=agent(monkeypatch);armed[0]=True
    a.bench_profile.pending.return_value=True;a.bench_profile.verify_identity.side_effect=ValueError('Different FC')
    with pytest.raises(ValueError,match='Different FC'):a.recover_bench()
    assert not commands and armed[0]
    a.bench_profile.restore.assert_not_called()


def test_recovery_can_read_fc_identity_before_first_gcs_keepalive(monkeypatch):
    from types import SimpleNamespace
    a=FlightAgent.__new__(FlightAgent);a.cache={};a.last_gcs=0
    calls=[]
    def command(cmd,*params,**kwargs):
        calls.append((cmd,params,kwargs))
        assert kwargs.get('interruptible') is False
        a.cache['AUTOPILOT_VERSION']=SimpleNamespace(uid=123456,uid2=[0]*18)
    a.command=command;a.wait=lambda predicate,*args:predicate()
    assert a.fc_identity()=='uid:123456'
    assert calls==[(512,(148,),{'interruptible':False})]


def test_optional_compass_override_adds_only_compass_bit_and_restores(tmp_path):
    from bench_profile import COMPASS_SKIP
    p,params,writes=profile(tmp_path);p.enter(compass_override=True)
    assert params['ARMING_SKIPCHK']==GPS_RC_SKIP|COMPASS_SKIP
    assert not params['ARMING_SKIPCHK']&((1<<7)|(1<<8)|(1<<11)|(1<<4))
    assert json.loads(p.path.read_text())['compass_override'] is True
    p.restore();assert params==ORIGINAL and not p.pending()


def test_legacy_pending_profile_remains_recoverable_and_corruption_rejected(tmp_path):
    p,params,_=profile(tmp_path);p.enter()
    record=json.loads(p.path.read_text());record.pop('compass_override');p.save(record)
    p.restore();assert params==ORIGINAL
    p.enter();record=json.loads(p.path.read_text());record['targets']['ARMING_SKIPCHK']=-1;p.save(record)
    with pytest.raises(ValueError,match='Invalid bench recovery'):p.restore()
    assert p.pending()


@pytest.mark.parametrize('value',['true',1,None])
def test_compass_override_requires_explicit_boolean(value):
    with pytest.raises(ValueError,match='explicitly'):targets(ORIGINAL,value)


def test_agent_checks_the_acknowledged_compass_profile(monkeypatch):
    from bench_profile import COMPASS_SKIP
    a,_,_=agent(monkeypatch);a.bench_compass_override=True
    assert a.bench_checks()
    a.params['ARMING_SKIPCHK']|=COMPASS_SKIP
    assert a.bench_checks()==[]


def test_backend_forwards_explicit_compass_override_and_rejects_non_boolean(tmp_path,monkeypatch):
    import time
    from server import create_app
    path=tmp_path/'keys.json';path.write_text(json.dumps({'unit':'k'*43}))
    monkeypatch.setenv('APEX_FLIGHT_CONTROL','1');monkeypatch.setenv('APEX_FLIGHT_KEYS',str(path))
    app,_,_=create_app(str(tmp_path/'api.db'),mode='monitor');h=app.extensions['hardware_flight']
    h.registry.observe('unit');h.states['unit']={'received_at':time.time(),'actions':['indoor-mode']}
    class Worker:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
    monkeypatch.setattr('hardware_flight.threading.Thread',Worker);h.send=Mock(return_value={'ok':True})
    data={'enabled':True,'props_removed':True,'bench_rc_profile':'gps-rc-bench','compass_override':True}
    assert app.test_client().post('/api/hardware/indoor',json=data).status_code==202
    assert h.send.call_args.args[2]['compass_override'] is True
    data['compass_override']='true'
    assert app.test_client().post('/api/hardware/indoor',json=data).status_code==400
    data.update(compass_override=True,bench_rc_profile='low-throttle')
    assert app.test_client().post('/api/hardware/indoor',json=data).status_code==400


def test_foreign_recovery_journal_blocks_controls_without_crashing_telemetry(monkeypatch):
    a,armed,commands=agent(monkeypatch);a.indoor_bench=False;a.interrupt=Mock()
    a.recover_bench=Mock(side_effect=ValueError('Pending restoration belongs to a different FC'))
    a.startup_recovery()
    assert a.phase=='bench-recovery-blocked' and 'different FC' in a.bench_recovery_error
    assert not commands and not armed[0]
    for action in ['arm','takeoff','bench-arm','launch','set-mode','indoor-mode','upload']:
        with pytest.raises(ValueError,match='recovery must be resolved'):a.execute({'payload':{'action':action}})
    a.manual=Mock(return_value={'armed':False})
    assert a.execute({'payload':{'action':'disarm'}})=={'armed':False}


def test_successful_startup_recovery_clears_prior_recovery_error(monkeypatch):
    a,_,_=agent(monkeypatch);a.recover_bench=Mock();a.bench_recovery_error='previous'
    a.startup_recovery();assert a.bench_recovery_error==''
