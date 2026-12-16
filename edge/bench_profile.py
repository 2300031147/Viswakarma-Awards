"""Journalled GPS/RC bench profile with an explicit optional compass override."""
import json
import hashlib
import math
import os
from pathlib import Path

GPS_RC_SKIP=(1<<3)|(1<<6)|(1<<12)
COMPASS_SKIP=1<<2
NAMES=('ARMING_SKIPCHK','FS_THR_ENABLE','PILOT_THR_BHV')


def archive_verified_recovery(path,receipt_path,archive_path):
    """Explicit admin handover after another companion restored this exact FC."""
    path,receipt_path,archive_path=map(Path,(path,receipt_path,archive_path))
    if path.is_symlink() or archive_path.exists():raise ValueError('Use a new recovery archive path')
    raw=path.read_bytes();record=json.loads(raw);receipt=json.loads(receipt_path.read_text())
    if record.get('targets')!=targets(record['original'],record.get('compass_override',False)):
        raise ValueError('Invalid source recovery record')
    valid=(receipt.get('status')=='verified' and receipt.get('recovery_verified') is True
           and receipt.get('fc_identity')==record.get('fc_identity')
           and receipt.get('recovery_journal_sha256')==hashlib.sha256(raw).hexdigest()
           and receipt.get('recovery_journal')==record
           and receipt.get('restored_original')==record['original'])
    if not valid:raise ValueError('Verified restoration evidence does not match this recovery record')
    # Retain the exact original bytes. If interrupted, the still-pending record
    # continues to block controls rather than losing recovery information.
    os.link(path,archive_path)
    if path.read_bytes()!=raw:raise ValueError('Recovery record changed during archival')
    path.unlink()
    return str(archive_path)

def targets(original,compass_override=False):
    if type(compass_override) is not bool:raise ValueError('Compass override must be explicitly true or false')
    if set(original)!=set(NAMES) or any(not isinstance(v,(int,float)) or not math.isfinite(v) or int(v)!=v for v in original.values()):
        raise ValueError('GPS/RC bench requires verified integer FC parameters')
    # All other prearm checks, including battery/voltage and hardware switch,
    # are enabled during this profile, even if previously configured skipped.
    return {'ARMING_SKIPCHK':GPS_RC_SKIP|(COMPASS_SKIP if compass_override else 0),'FS_THR_ENABLE':0,'PILOT_THR_BHV':int(original['PILOT_THR_BHV'])|1}

class BenchProfile:
    def __init__(self,path,identity,read,write):
        self.path=Path(path);self.identity=identity;self.read=read;self.write=write
    def pending(self):return self.path.exists()
    def save(self,record):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix('.tmp')
        with open(tmp,'w',opener=lambda name,flags:os.open(name,flags,0o600)) as stream:
            json.dump(record,stream);stream.flush();os.fsync(stream.fileno())
        tmp.replace(self.path)
        fd=os.open(self.path.parent,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def enter(self,compass_override=False):
        if self.pending():raise ValueError('Restore the previous bench profile before enabling a new one')
        uid=self.identity()
        if not uid:raise ValueError('A verified FC hardware identity is required for recoverable bench changes')
        original={name:self.read(name) for name in NAMES};desired=targets(original,compass_override)
        self.save({'fc_identity':uid,'original':original,'targets':desired,'compass_override':compass_override})
        try:
            for name,value in desired.items():
                if original[name]!=value:self.write(name,value)
        except BaseException:
            # A partially applied profile must be restored, or remain journalled.
            try:self.restore()
            except Exception:pass
            raise
        return desired
    def verify_identity(self):
        record=json.loads(self.path.read_text())
        if record.get('fc_identity')!=self.identity():raise ValueError('Pending bench restoration belongs to a different FC; reconnect the original controller')
        expected=targets(record['original'],record.get('compass_override',False))
        if record.get('targets')!=expected:raise ValueError('Invalid bench recovery journal; parameter targets do not match the saved profile')
        return record
    def restore(self):
        if not self.pending():return
        record=self.verify_identity();original=record['original']
        for name,value in original.items():
            if self.read(name)!=value:self.write(name,value)
        self.path.unlink()
