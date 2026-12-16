#!/usr/bin/env python3
"""Read framed JSON-lines from a decoded RF serial link; retain stable detection event IDs.
This adapter does not implement RF modulation, encryption, CRC, addressing or radio firmware.
"""
import argparse
import json
import sys
from common import IngestClient

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',help='Serial device; omit to read stdin');p.add_argument('--baud',type=int,default=57600);a=p.parse_args();client=IngestClient(via='http')
    if a.serial:
        import serial
        stream=serial.Serial(a.serial,a.baud,timeout=1)
    else:stream=sys.stdin.buffer
    try:
        while True:
            line=stream.readline(8193)
            if not line:
                if not a.serial:break
                continue
            if len(line)>8192 or not line.endswith(b'\n'):
                print('Dropped oversized or incomplete RF record',file=sys.stderr)
                # Drain the remainder so a suffix cannot be interpreted as a new packet.
                while line and not line.endswith(b'\n'):line=stream.readline(8193)
                continue
            try:
                record=json.loads(line)
                if not isinstance(record,dict) or record.get('type','telemetry') not in ['telemetry','detection']:raise ValueError('RF accepts telemetry or detection records')
                record['transport']='radio';client.send(record)
            except Exception as e:print('RF record rejected:',type(e).__name__,file=sys.stderr)
    finally:
        if a.serial:stream.close()
if __name__=='__main__':main()
