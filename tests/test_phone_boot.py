import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('phone_supervisor',ROOT/'deploy/phone/supervisor.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def test_phone_startup_waits_for_usb_and_preserves_config(tmp_path):
    config={'APEX_FLEET_PROFILE':'/opt/apexsentinel/fleet-profile.json','MQTT_BROKER':'100.99.48.29','MAVLINK_CONNECTION':'/proc/1/root/dev/ttyACM0','APEX_FLIGHT_CONTROL':'1'}
    (tmp_path/'phone-config.json').write_text(json.dumps(config))
    command,env=module.worker_config(tmp_path)
    assert command==[str(tmp_path/'venv/bin/python'),'-u',str(tmp_path/'edge/usb_fc.py')]
    assert all(env[k]==v for k,v in config.items())
    assert env['PYTHONUNBUFFERED']=='1'
    assert not any(s in command for s in ['arm','launch','takeoff','resume'])

@pytest.mark.parametrize('config',[{},[],{'MQTT_BROKER':123},{'MQTT_BROKER':'host'}])
def test_phone_startup_rejects_invalid_configuration(tmp_path,config):
    (tmp_path/'phone-config.json').write_text(json.dumps(config))
    with pytest.raises(ValueError):module.worker_config(tmp_path)

def test_magisk_hook_is_valid_shell_and_waits_for_boot():
    script=ROOT/'deploy/phone/apexsentinel-phone.sh'
    subprocess.run(['sh','-n',str(script)],check=True)
    text=script.read_text();assert 'sys.boot_completed' in text and 'flock -n' in text
    assert '/data/local/enter-debian' in text and '--worker' in text
