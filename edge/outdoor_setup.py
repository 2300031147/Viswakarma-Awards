#!/usr/bin/env python3
"""Explicit, ground-only outdoor configuration maintenance. Never run at boot."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import time

from pymavlink import mavutil
from bench_profile import BenchProfile
from usb_fc import autopilot_heartbeat

OUTDOOR_VALUES={'ARMING_CHECK':1,'ARMING_SKIPCHK':0,'FS_GCS_ENABLE':1,
                'FS_THR_ENABLE':1,'PILOT_THR_BHV':1,'FS_OPTIONS':None}


BATTERY_KEYS={'BATT_CAPACITY','BATT_LOW_VOLT','BATT_CRT_VOLT','BATT_ARM_VOLT',
              'BATT_FS_LOW_ACT','BATT_FS_CRT_ACT','BATT_LOW_TIMER'}

def lipo_battery_plan(cells,capacity_mah):
    """Explicit standard LiPo baseline; calibration/flight validation is separate."""
    if type(cells) is not int or not 2<=cells<=12:raise ValueError('Confirm LiPo cell count (2–12)')
    if type(capacity_mah) is not int or not 100<=capacity_mah<=100000:raise ValueError('Confirm rated battery capacity in mAh')
    return {'BATT_CAPACITY':capacity_mah,'BATT_LOW_VOLT':round(3.5*cells,2),
            'BATT_CRT_VOLT':round(3.4*cells,2),'BATT_ARM_VOLT':round(3.7*cells,2),
            'BATT_FS_LOW_ACT':2,'BATT_FS_CRT_ACT':1,'BATT_LOW_TIMER':10}

def parameter_matches(name,actual,target):
    if name in {'BATT_LOW_VOLT','BATT_CRT_VOLT','BATT_ARM_VOLT'}:
        return math.isfinite(actual) and math.isclose(actual,target,rel_tol=0,abs_tol=1e-5)
    return actual==target


def validate_changes(changes):
    if not isinstance(changes,dict) or not changes:
        raise ValueError('An explicit outdoor parameter plan is required')
    battery=BATTERY_KEYS.intersection(changes)
    if battery:
        if battery!=BATTERY_KEYS:raise ValueError('A complete confirmed LiPo battery profile is required')
        try:
            cells=round(changes['BATT_LOW_VOLT']/3.5)
            expected=lipo_battery_plan(cells,changes['BATT_CAPACITY'])
            if any(type(changes[k]) not in (int,float) or not math.isfinite(changes[k]) or not parameter_matches(k,changes[k],expected[k]) for k in BATTERY_KEYS):raise ValueError('Invalid LiPo battery profile')
        except (TypeError,OverflowError,KeyError):raise ValueError('Invalid LiPo battery profile') from None
    for name,value in changes.items():
        if name in BATTERY_KEYS:continue
        if name=='FS_OPTIONS' and type(value) in (int,float) and math.isfinite(value) and int(value)==value and 0<=value<2**31:continue
        if name not in OUTDOOR_VALUES or type(value) not in (int,float) or not math.isfinite(value) or value!=OUTDOOR_VALUES[name]:
            raise ValueError('Unsupported outdoor parameter target: '+str(name))


def save_record(path,record):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with open(tmp,'w',opener=lambda name,flags:os.open(name,flags,0o600)) as f:
        json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
    tmp.replace(path)


def apply_plan(fc,changes,expected_uid,backup_path,journal_path=None):
    validate_changes(changes)
    path=Path(backup_path)
    if path.exists():raise ValueError('Use a new backup path for every maintenance run')
    fc.ensure_ground()
    if fc.identity()!=expected_uid:raise ValueError('Connected FC identity does not match the approved controller')
    # Preserve existing options, but refuse a misleading RTL setup if another
    # setting tells the FC to continue on loss instead.
    options=int(fc.read('FS_OPTIONS'))
    mask=((1<<1)|(1<<4)) if 'FS_GCS_ENABLE' in changes else 0
    if 'FS_THR_ENABLE' in changes:mask|=(1<<0)|(1<<2)
    if 'FS_OPTIONS' in changes and changes['FS_OPTIONS']!=options&~mask:
        raise ValueError('FS_OPTIONS may only clear continuation bits for the approved failsafes')
    if options&mask and 'FS_OPTIONS' not in changes:
        raise ValueError('Existing FS_OPTIONS override the proposed link-loss response; review them first')
    record={'fc_identity':expected_uid,'created_at':time.time(),'before':{},'targets':changes,
            'fs_options':options,'applied':[],'status':'prepared','arming_commands_sent':False}
    profile=None
    if journal_path:
        raw=Path(journal_path).read_bytes()
        profile=BenchProfile(journal_path,fc.identity,fc.read,fc.write)
        saved=profile.verify_identity()
        record['recovery_journal']=json.loads(raw)
        record['recovery_journal_sha256']=hashlib.sha256(raw).hexdigest()
        names=set(changes)|set(saved['original'])
    else:names=set(changes)
    record['before']={name:fc.read(name) for name in sorted(names)}
    save_record(path,record)  # Must succeed before the first parameter write.
    try:
        if profile:
            profile.restore()
            record['restored_original']=dict(saved['original'])
            record['recovery_verified']=True
            save_record(path,record)
        for name,value in changes.items():
            fc.ensure_ground()
            if not parameter_matches(name,fc.read(name),value):fc.write(name,value)
            if not parameter_matches(name,fc.read(name),value):raise ValueError('Readback did not confirm '+name)
            record['applied'].append(name);save_record(path,record)
        if fc.identity()!=expected_uid:raise ValueError('FC identity changed during maintenance')
        record['after']={name:fc.read(name) for name in sorted(names)}
        record['status']='verified'
        save_record(path,record)
        return record
    except BaseException as error:
        record['status']='incomplete';record['error']=str(error)
        save_record(path,record)
        raise


class SerialFC:
    def __init__(self,path,baud=115200):
        self.m=mavutil.mavlink_connection(path,baud=baud,source_system=254)
        self.cache={};self.seen={};self.target=None
        end=time.monotonic()+10
        while time.monotonic()<end:
            msg=self.m.recv_match(type='HEARTBEAT',blocking=True,timeout=.5)
            if msg and autopilot_heartbeat(msg):
                self.target=(msg.get_srcSystem(),msg.get_srcComponent())
                self.cache['HEARTBEAT']=msg;self.seen['HEARTBEAT']=time.monotonic();break
        if self.target is None:raise TimeoutError('Autopilot heartbeat unavailable')
        self.m.mav.command_long_send(*self.target,511,0,245,1000000,0,0,0,0,0)
        self.ensure_ground()

    def receive(self,seconds=.1):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            msg=self.m.recv_match(blocking=True,timeout=min(.1,max(0,end-time.monotonic())))
            if msg and (msg.get_srcSystem(),msg.get_srcComponent())==self.target:
                self.cache[msg.get_type()]=msg;self.seen[msg.get_type()]=time.monotonic()
                yield msg

    def ensure_ground(self):
        # A fresh heartbeat AND explicit landed state are required for writes.
        end=time.monotonic()+5
        while time.monotonic()<end:
            for _ in self.receive(.1):pass
            h=self.cache.get('HEARTBEAT');g=self.cache.get('EXTENDED_SYS_STATE');now=time.monotonic()
            if h and h.base_mode&128:raise ValueError('Aircraft armed; maintenance refused')
            if h and g and now-self.seen['HEARTBEAT']<3 and now-self.seen['EXTENDED_SYS_STATE']<3:
                if g.landed_state!=1:raise ValueError('FC has not confirmed on-ground state')
                return
        raise TimeoutError('Fresh disarmed and landed state required')

    def identity(self):
        def uid(msg):
            uid2=bytes(getattr(msg,'uid2',[]));legacy=int(getattr(msg,'uid',0))
            if any(uid2):return 'uid2:'+uid2.hex()
            if legacy:return 'uid:'+str(legacy)
            return None
        # The response may already have arrived while checking landed state.
        cached=self.cache.get('AUTOPILOT_VERSION')
        if cached and time.monotonic()-self.seen.get('AUTOPILOT_VERSION',0)<3:
            value=uid(cached)
            if value:return value
        for _ in range(3):
            self.m.mav.command_long_send(*self.target,512,0,148,0,0,0,0,0,0)
            # Read-only capabilities request is supported by older firmwares.
            self.m.mav.command_long_send(*self.target,520,0,1,0,0,0,0,0,0)
            for msg in self.receive(2):
                if msg.get_type()=='AUTOPILOT_VERSION':
                    value=uid(msg)
                    if value:return value
        raise TimeoutError('Verified FC hardware identity unavailable')

    def read(self,name):
        for _ in range(3):
            self.m.mav.param_request_read_send(*self.target,name.encode(),-1)
            for msg in self.receive(2):
                if msg.get_type()=='PARAM_VALUE' and str(msg.param_id).strip('\0')==name:
                    value=float(msg.param_value)
                    if not math.isfinite(value):raise ValueError('Non-finite parameter '+name)
                    return value
        raise TimeoutError('Parameter unavailable: '+name)

    def write(self,name,value):
        if name not in OUTDOOR_VALUES and name not in BATTERY_KEYS:raise ValueError('Unsupported maintenance parameter')
        self.ensure_ground()
        self.m.mav.param_set_send(*self.target,name.encode(),float(value),9)
        if not parameter_matches(name,self.read(name),value):raise ValueError('FC did not confirm '+name)

    def close(self):self.m.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--connection',required=True);p.add_argument('--baud',type=int,default=115200)
    p.add_argument('--expected-uid');p.add_argument('--changes');p.add_argument('--backup')
    p.add_argument('--restore-journal');p.add_argument('--apply',action='store_true')
    a=p.parse_args();os.umask(0o077)
    fc=SerialFC(a.connection,a.baud)
    try:
        if not a.apply:
            print(json.dumps({'fc_identity':fc.identity(),'fs_options':fc.read('FS_OPTIONS'),'disarmed_on_ground':True}));return
        if not a.expected_uid or not a.changes or not a.backup:p.error('Apply requires approved identity, changes and backup path')
        result=apply_plan(fc,json.loads(a.changes),a.expected_uid,a.backup,a.restore_journal)
        print(json.dumps({'status':result['status'],'after':result['after'],'backup':a.backup,'recovery_verified':result.get('recovery_verified',False)}))
    finally:fc.close()


if __name__=='__main__':main()
