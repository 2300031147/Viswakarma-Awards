import os
from pathlib import Path
import pty
import select
import sys
import threading
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'edge'))
import usb_fc


def port(path, description='USB ACM', vid=0x26ac):
    return SimpleNamespace(device=str(path), description=description, vid=vid)


def test_usb_only_radio_excluded_and_aliases_deduplicated(tmp_path):
    tty = tmp_path / 'ttyACM0'; tty.touch()
    alias = tmp_path / 'by-id' / 'usb-Pixhawk'; alias.parent.mkdir(); alias.symlink_to(tty)
    ports = [port(tty), port(alias), port('/dev/ttyUSB0', 'CP2102 radio', 0x10c4),
             port('/dev/ttyS0', 'platform UART', None)]
    assert usb_fc.candidates(ports=ports) == [str(alias)]
    # pyserial may return only ttyACM, without nested /dev/serial/by-id links.
    assert usb_fc.candidates(ports=[port(tty)], stable_links=[alias]) == [str(alias)]


def test_stale_pin_falls_back_and_ambiguous_controllers_wait(tmp_path):
    first = tmp_path / 'one'; first.touch()
    second = tmp_path / 'two'; second.touch()
    ports = [port(first), port(second)]
    assert usb_fc.discover(str(tmp_path/'absent'), ports=ports,
                           verify=lambda path, *_: path == str(second)) == str(second)
    assert usb_fc.discover(ports=ports, verify=lambda *_: True) is None
    assert usb_fc.discover(str(first), ports=ports, verify=lambda *_: True) == str(first)


def test_probe_is_passive_and_requires_autopilot_heartbeat():
    """Actual MAVLink bytes over a pseudo USB serial terminal, no physical FC."""
    master, slave = pty.openpty()
    stop = threading.Event()

    class Writer:
        def write(self, data):
            os.write(master, data)

    sender = usb_fc.mavutil.mavlink.MAVLink(Writer(), srcSystem=1, srcComponent=1)

    def feed():
        while not stop.wait(.02):
            sender.heartbeat_send(2, 3, 0, 0, 3)

    thread = threading.Thread(target=feed); thread.start()
    try:
        assert usb_fc.probe(os.ttyname(slave), timeout=1)
        # Detector has no reason to write even a heartbeat or stream request.
        assert not select.select([master], [], [], .05)[0]
    finally:
        stop.set(); thread.join(); os.close(master); os.close(slave)


def test_gcs_or_companion_heartbeat_does_not_qualify():
    def heartbeat(component=1, autopilot=3, kind=2):
        return SimpleNamespace(get_srcComponent=lambda: component, autopilot=autopilot, type=kind)
    assert not usb_fc.autopilot_heartbeat(heartbeat(autopilot=8))
    assert not usb_fc.autopilot_heartbeat(heartbeat(kind=6))
    assert not usb_fc.autopilot_heartbeat(heartbeat(component=191))


def test_two_acm_interfaces_of_one_physical_fc_are_not_two_aircraft(tmp_path):
    first=tmp_path/'ttyACM0';first.touch()
    second=tmp_path/'ttyACM1';second.touch()
    ports=[port(first),port(second)]
    for index,p in enumerate(ports):
        p.pid=0x5740;p.serial_number='one-physical-board';p.location=f'1-1.2:1.{index*2}'
    assert usb_fc.discover(ports=ports,verify=lambda *_:True)==str(first)
    assert usb_fc.discover(ports=ports,verify=lambda path,*_:path==str(second))==str(second)


def test_distinct_usb_boards_remain_ambiguous_even_with_cloned_serials(tmp_path):
    first=tmp_path/'ttyACM0';first.touch()
    second=tmp_path/'ttyACM1';second.touch()
    ports=[port(first),port(second)]
    for index,p in enumerate(ports):
        p.pid=0x5740;p.serial_number='cloned-serial';p.location=f'1-{index+1}:1.0'
    assert usb_fc.discover(ports=ports,verify=lambda *_:True) is None


def test_bad_serial_port_is_closed():
    class Broken:
        closed = False
        def recv_match(self, **kwargs): raise OSError('USB removed')
        def close(self): self.closed = True
    link = Broken()
    assert not usb_fc.probe('/dev/example', connect=lambda *args, **kwargs: link)
    assert link.closed
