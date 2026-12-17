"""Local SSH integration test using temporary releases. Never runs sudo or systemctl."""

import base64, hashlib, json, os, shlex, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import paramiko
import main, devices, remote_update
from shared.release import scripts, version

files = scripts(main.ROOT)
bundle = dict(
    id="drone-1",
    station="test-pin",
    version=version(files),
    dependencies=hashlib.sha256(b"").hexdigest(),
    files={k: base64.b64encode(v).decode() for k, v in files.items()},
)


def refuse(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("Unexpected acceptance")


class Server(paramiko.ServerInterface):
    def check_auth_password(self, user, password):
        return (
            paramiko.AUTH_SUCCESSFUL
            if (user, password) == ("operator", "example")
            else paramiko.AUTH_FAILED
        )

    def check_channel_request(self, kind, channel):
        return (
            paramiko.OPEN_SUCCEEDED
            if kind == "session"
            else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        )

    def check_channel_exec_request(self, ch, cmd):
        args = shlex.split(cmd.decode())
        assert args[-1] == (main.ROOT / "desktop/remote_update.py").read_text()
        self.start.set()
        return True


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    old = root / "release.old"
    (old / "edge").mkdir(parents=True)
    (old / "env").mkdir()
    for file in (
        "station.crt",
        "CHANGELOG.txt",
        "aerovhyn-kit.json",
        "edge/requirements.txt",
    ):
        (old / file).touch()
    (root / "current").symlink_to(old)
    (root / "identity.json").write_text(
        json.dumps(dict(key="test-secret", station="test-pin", drone_id="drone-1"))
    )
    refuse(
        lambda: remote_update.unpack(dict(bundle, files={"../evil.py": "QQ=="}), root)
    )
    (root / "invalid").mkdir()
    refuse(
        lambda: remote_update.unpack(dict(bundle, version="invalid"), root / "invalid")
    )
    hw = SimpleNamespace(busy=False, pending={}, phase="idle")
    state = dict(
        received_at=time.time(),
        armed=False,
        landed_state=1,
        fc_connected=True,
        phase="connected",
    )
    assert not devices.block_reason(hw, "drone-1", state)
    for field, value in [
        ("received_at", 0),
        ("armed", True),
        ("landed_state", 2),
        ("fc_connected", False),
        ("bench_restore_pending", True),
    ]:
        assert devices.block_reason(hw, "drone-1", {**state, field: value})
    with (
        patch.object(remote_update, "ROOT", root),
        patch.object(remote_update.subprocess, "run"),
        patch.object(remote_update, "read_line", return_value=b"ROLLBACK"),
    ):
        assert not remote_update.activate(old, root / "invalid")
        assert (root / "current").resolve() == old
    print("Ground checks, tamper refusal, path checks and rollback passed")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def serve():
        server = Server()
        server.start = threading.Event()
        tr = paramiko.Transport(listener.accept()[0])
        tr.add_server_key(paramiko.RSAKey.generate(2048))
        tr.start_server(server=server)
        ch = tr.accept(10)
        assert server.start.wait(10)
        ch.sendall(b"AEROVHYN_PASSWORD")
        f = ch.makefile("rb")
        assert f.readline() == b"example\n"
        shim = """import sys,shutil,subprocess
from pathlib import Path
import remote_update as helper
helper.ROOT=helper.STATE=Path(sys.argv[1])
helper.open=lambda *args:open(helper.ROOT/'test.lock','a')
shutil.chown=lambda *args,**kw:None
subprocess.run=lambda *args,**kw:None
helper.main()
"""
        p = subprocess.Popen(
            [sys.executable, "-B", "-c", shim, temp],
            cwd=main.ROOT / "desktop",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        for i in range(5):
            line = p.stdout.readline()
            assert line
            ch.sendall(line)
            if i < 4:
                p.stdin.write(f.readline())
                p.stdin.flush()
        assert p.wait(4) == 0
        ch.close()
        tr.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    dial = socket.create_connection
    with patch.object(
        devices.socket,
        "create_connection",
        lambda addr, timeout: dial(listener.getsockname(), timeout),
    ):
        tr, pin, kind = devices.connect("127.0.0.1")
    stages = []
    devices.transaction(
        tr,
        "operator",
        "example",
        bundle,
        "test-secret",
        lambda: None,
        lambda msg, n: stages.append(n),
        lambda: version(scripts(root / "current")) == bundle["version"],
    )
    t.join(4)
    tr.close()
    listener.close()
    assert stages == [40, 65, 85] and (root / "current").resolve() != old
    assert version(scripts(root / "current")) == bundle["version"]
    print(
        "Local SSH login, sudo prompt simulation, identity proof, script transfer and commit passed"
    )
