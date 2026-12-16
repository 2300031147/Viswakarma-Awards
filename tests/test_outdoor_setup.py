import json
from pathlib import Path
import sys
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'edge')]
from outdoor_setup import apply_plan,validate_changes
from bench_profile import targets

class FC:
    def __init__(self,uid='uid:test'):
        self.uid=uid;self.writes=[];self.armed=False
        self.values={'FS_OPTIONS':8,'ARMING_SKIPCHK':4172,'FS_GCS_ENABLE':0,'FS_THR_ENABLE':0,'PILOT_THR_BHV':1}
    def identity(self):return self.uid
    def ensure_ground(self):
        if self.armed:raise ValueError('armed')
    def read(self,name):return self.values[name]
    def write(self,name,value):self.ensure_ground();self.writes.append((name,value));self.values[name]=value

@pytest.mark.parametrize('changes',[{'ARMING_SKIPCHK':4172},{'ARMING_CHECK':0},{'FS_GCS_ENABLE':0},{'FS_GCS_ENABLE':True},{'BRD_SAFETY_DEFLT':0}])
def test_outdoor_plan_cannot_disable_checks(changes):
    with pytest.raises(ValueError):validate_changes(changes)

def test_wrong_controller_and_armed_aircraft_never_written(tmp_path):
    f=FC()
    with pytest.raises(ValueError,match='identity'):apply_plan(f,{'ARMING_SKIPCHK':0},'uid:other',tmp_path/'a.json')
    f.armed=True
    with pytest.raises(ValueError,match='armed'):apply_plan(f,{'ARMING_SKIPCHK':0},f.uid,tmp_path/'b.json')
    assert not f.writes and not list(tmp_path.iterdir())

def test_matching_recovery_is_backed_up_before_outdoor_targets(tmp_path):
    f=FC();original={'ARMING_SKIPCHK':2048,'FS_THR_ENABLE':0,'PILOT_THR_BHV':0}
    record={'fc_identity':f.uid,'original':original,'targets':targets(original,True),'compass_override':True}
    j=tmp_path/'pending.json';j.write_text(json.dumps(record));b=tmp_path/'backup.json'
    result=apply_plan(f,{'ARMING_SKIPCHK':0,'FS_GCS_ENABLE':1,'FS_THR_ENABLE':1,'PILOT_THR_BHV':1},f.uid,b,j)
    assert result['status']=='verified' and result['recovery_verified']
    assert not j.exists() and json.loads(b.read_text())['recovery_journal']==record
    assert f.values['ARMING_SKIPCHK']==0 and f.values['FS_THR_ENABLE']==1
    assert result['before']['ARMING_SKIPCHK']==4172

def test_foreign_journal_not_deleted_or_applied(tmp_path):
    f=FC();original={'ARMING_SKIPCHK':0,'FS_THR_ENABLE':1,'PILOT_THR_BHV':0}
    j=tmp_path/'pending.json';j.write_text(json.dumps({'fc_identity':'uid:other','original':original,'targets':targets(original)}))
    with pytest.raises(ValueError,match='different FC'):apply_plan(f,{'FS_GCS_ENABLE':1},f.uid,tmp_path/'backup.json',j)
    assert j.exists() and not f.writes

def test_failsafe_options_conflict_is_not_silently_changed(tmp_path):
    f=FC();f.values['FS_OPTIONS']=2
    with pytest.raises(ValueError,match='FS_OPTIONS'):apply_plan(f,{'FS_GCS_ENABLE':1},f.uid,tmp_path/'b.json')
    assert not f.writes

def test_backup_exists_before_first_write_and_existing_backup_is_preserved(tmp_path):
    f=FC();backup=tmp_path/'backup.json';old_write=f.write
    def write(name,value):
        assert backup.exists()
        saved=json.loads(backup.read_text());assert saved['before']['FS_GCS_ENABLE']==0
        old_write(name,value)
    f.write=write
    apply_plan(f,{'FS_GCS_ENABLE':1},f.uid,backup)
    before=backup.read_bytes()
    with pytest.raises(ValueError,match='new backup'):apply_plan(f,{'FS_GCS_ENABLE':1},f.uid,backup)
    assert backup.read_bytes()==before

def test_readback_failure_is_recorded_as_incomplete(tmp_path):
    f=FC();f.write=lambda name,value:None
    backup=tmp_path/'backup.json'
    with pytest.raises(ValueError,match='Readback'):apply_plan(f,{'FS_GCS_ENABLE':1},f.uid,backup)
    saved=json.loads(backup.read_text())
    assert saved['status']=='incomplete' and saved['before']['FS_GCS_ENABLE']==0
    assert saved['applied']==[]

def test_approved_options_only_clear_conflicting_continuation_bits(tmp_path):
    f=FC();f.values['FS_OPTIONS']=24
    result=apply_plan(f,{'FS_OPTIONS':8,'FS_GCS_ENABLE':1},f.uid,tmp_path/'b.json')
    assert result['after']['FS_OPTIONS']==8  # Preserve continue-landing bit.
    assert result['before']['FS_OPTIONS']==24

def test_unrelated_failsafe_options_cannot_be_cleared(tmp_path):
    f=FC();f.values['FS_OPTIONS']=24
    with pytest.raises(ValueError,match='only clear continuation'):
        apply_plan(f,{'FS_OPTIONS':0,'FS_GCS_ENABLE':1},f.uid,tmp_path/'b.json')
    assert not f.writes

def test_cross_companion_record_archives_only_with_exact_verified_receipt(tmp_path):
    from bench_profile import archive_verified_recovery
    f=FC();original={'ARMING_SKIPCHK':2048,'FS_THR_ENABLE':0,'PILOT_THR_BHV':0}
    record={'fc_identity':f.uid,'original':original,'targets':targets(original,True),'compass_override':True}
    transferred=tmp_path/'copy.json';source=tmp_path/'pending.json'
    raw=json.dumps(record).encode();transferred.write_bytes(raw);source.write_bytes(raw)
    receipt=tmp_path/'receipt.json'
    apply_plan(f,{'ARMING_SKIPCHK':0,'FS_GCS_ENABLE':1},f.uid,receipt,transferred)
    archive=tmp_path/'resolved.json'
    archive_verified_recovery(source,receipt,archive)
    assert not source.exists() and archive.read_bytes()==raw

@pytest.mark.parametrize('mutation',[{'status':'incomplete'},{'fc_identity':'other'},{'recovery_verified':False},{'recovery_journal_sha256':'wrong'}])
def test_invalid_remote_recovery_receipt_cannot_clear_pending(tmp_path,mutation):
    from bench_profile import archive_verified_recovery
    f=FC();original={'ARMING_SKIPCHK':0,'FS_THR_ENABLE':1,'PILOT_THR_BHV':0}
    record={'fc_identity':f.uid,'original':original,'targets':targets(original)}
    transferred=tmp_path/'copy.json';source=tmp_path/'pending.json'
    raw=json.dumps(record).encode();transferred.write_bytes(raw);source.write_bytes(raw)
    receipt=tmp_path/'receipt.json'
    apply_plan(f,{'FS_GCS_ENABLE':1},f.uid,receipt,transferred)
    d=json.loads(receipt.read_text());d.update(mutation);receipt.write_text(json.dumps(d))
    with pytest.raises(ValueError,match='evidence'):archive_verified_recovery(source,receipt,tmp_path/'resolved.json')
    assert source.read_bytes()==raw and not (tmp_path/'resolved.json').exists()


def test_confirmed_3s_lipo_profile_enables_two_stage_failsafes_with_backup(tmp_path):
    from outdoor_setup import lipo_battery_plan
    f=FC();plan=lipo_battery_plan(3,4200)
    for name in plan:f.values[name]=0
    result=apply_plan(f,plan,f.uid,tmp_path/'battery.json')
    assert result['status']=='verified'
    assert result['after']=={'BATT_CAPACITY':4200,'BATT_LOW_VOLT':10.5,'BATT_CRT_VOLT':10.2,'BATT_ARM_VOLT':11.1,'BATT_FS_LOW_ACT':2,'BATT_FS_CRT_ACT':1,'BATT_LOW_TIMER':10}
    assert json.loads((tmp_path/'battery.json').read_text())['before']['BATT_FS_LOW_ACT']==0


@pytest.mark.parametrize('mutation',[{'BATT_FS_LOW_ACT':0},{'BATT_CRT_VOLT':0},{'BATT_LOW_VOLT':5},{'BATT_ARM_VOLT':0},{'BATT_CAPACITY':True},{'BATT_LOW_TIMER':1000}])
def test_battery_profile_cannot_disable_or_weaken_supported_baseline(mutation):
    from outdoor_setup import lipo_battery_plan
    plan=lipo_battery_plan(3,4200);plan.update(mutation)
    with pytest.raises(ValueError):validate_changes(plan)


def test_incomplete_battery_profile_is_rejected_before_writes(tmp_path):
    f=FC()
    with pytest.raises(ValueError,match='complete'):apply_plan(f,{'BATT_FS_LOW_ACT':2},f.uid,tmp_path/'x.json')
    assert not f.writes


def test_float32_voltage_readback_tolerance_does_not_relax_integer_checks():
    from outdoor_setup import parameter_matches
    assert parameter_matches('BATT_CRT_VOLT',10.199999809265137,10.2)
    assert not parameter_matches('BATT_CRT_VOLT',10.1,10.2)
    assert not parameter_matches('FS_GCS_ENABLE',.999999,1)
