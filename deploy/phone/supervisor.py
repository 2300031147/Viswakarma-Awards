#!/usr/bin/env python3
"""Phone chroot worker supervision. No launch or arming action at startup."""
import fcntl
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

ROOT=Path(__file__).resolve().parents[2]

def worker_config(root):
    config=json.loads((root/'phone-config.json').read_text())
    if not isinstance(config,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in config.items()):
        raise ValueError('phone-config.json must contain string environment values')
    required=['APEX_FLEET_PROFILE','MQTT_BROKER','MAVLINK_CONNECTION']
    if any(not config.get(k) for k in required):raise ValueError('Phone fleet, MQTT and FC configuration is required')
    env={**os.environ,**config,'PYTHONUNBUFFERED':'1'}
    return [str(root/'venv/bin/python'),'-u',str(root/'edge/usb_fc.py')],env

def main():
    os.umask(0o077)
    state=ROOT/'.runtime';state.mkdir(parents=True,exist_ok=True)
    lock=(state/'phone-supervisor.lock').open('a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return
    logger=logging.getLogger('phone');logger.setLevel(logging.INFO)
    handler=RotatingFileHandler(state/'phone.log',maxBytes=2_000_000,backupCount=3)
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'));logger.addHandler(handler)
    stopping=threading.Event();child=None
    def stop(signum,frame):stopping.set()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    pidfile=state/'phone-supervisor.pid';pidfile.write_text(str(os.getpid()))
    def output(pipe):
        for line in pipe:logger.info('%s',line.rstrip())
    try:
        command,env=worker_config(ROOT)
        while not stopping.is_set():
            try:
                logger.info('Starting USB companion worker; no automatic arm or mission resume')
                child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,start_new_session=True)
                reader=threading.Thread(target=output,args=(child.stdout,),daemon=True);reader.start()
                while child.poll() is None and not stopping.wait(.5):pass
                if stopping.is_set() and child.poll() is None:
                    child.terminate()
                    try:child.wait(timeout=10)
                    except subprocess.TimeoutExpired:child.kill();child.wait()
                reader.join(timeout=2);logger.info('USB worker exited (%s)',child.returncode)
            except OSError as error:logger.error('Worker unavailable: %s',type(error).__name__)
            stopping.wait(5)
    finally:
        pidfile.unlink(missing_ok=True);logger.info('Companion supervisor stopped')
        lock.close()

if __name__=='__main__':main()
