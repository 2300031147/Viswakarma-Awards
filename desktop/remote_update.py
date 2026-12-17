"""Fixed maintenance transaction run on an enrolled Linux node over authenticated SSH."""

import base64
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = Path("/opt/aerovhyn")
STATE = Path("/var/lib/aerovhyn")


def read_line(seconds):
    if not select.select([sys.stdin], [], [], seconds)[0]:
        raise TimeoutError("Station timed out")
    return sys.stdin.buffer.readline(4000000).strip()


def unpack(bundle, release):
    digest = hashlib.sha256()
    for name, encoded in sorted(bundle["files"].items()):
        if not re.fullmatch(r"(edge|shared)/[a-zA-Z0-9_]+\.py", name):
            raise ValueError("Unexpected script path")
        data = base64.b64decode(encoded, validate=True)
        compile(data, name, "exec")
        dest = release / name
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(data)
        digest.update(
            name.encode() + b"\0" + hashlib.sha256(dest.read_bytes()).digest()
        )
    if digest.hexdigest() != bundle["version"]:
        raise ValueError("Script digest mismatch")
    for name in [
        "edge/usb_fc.py",
        "edge/device_profile.py",
        "shared/flight_protocol.py",
        "edge/flight_agent.py",
    ]:
        if not (release / name).is_file():
            raise ValueError("Incomplete release")


def switch(path):
    link = ROOT / (".switch-" + path.name)
    if link.is_symlink():
        link.unlink()
    link.symlink_to(path)
    link.replace(ROOT / "current")
    subprocess.run(
        ["systemctl", "restart", "aerovhyn-edge.service"], check=True, timeout=30
    )


def activate(old, new):
    committed = False
    try:
        switch(new)
        print("RESTARTED", flush=True)
        if read_line(75) != b"COMMIT":
            return False
        committed = True
        return True
    finally:
        if not committed:
            switch(old)


def main():
    os.umask(0o022)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    lock = open("/run/aerovhyn-install.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    old = (ROOT / "current").resolve(strict=True)
    if old.parent != ROOT or not old.name.startswith("release."):
        raise ValueError("Unsupported installation")
    identity = json.loads((STATE / "identity.json").read_text())
    print("READY", flush=True)
    nonce = read_line(20)
    proof = hmac.new(
        identity["key"].encode(), b"aerovhyn-update:" + nonce, hashlib.sha256
    ).hexdigest()
    print("PROOF " + proof, flush=True)
    bundle = json.loads(read_line(40))
    if (
        identity.get("station") != bundle["station"]
        or identity["drone_id"] != bundle["id"]
    ):
        raise ValueError("Node identity mismatch")
    if (
        hashlib.sha256((old / "edge/requirements.txt").read_bytes()).hexdigest()
        != bundle["dependencies"]
    ):
        raise ValueError("Dependencies changed")
    new = Path(tempfile.mkdtemp(prefix="release.", dir=ROOT))
    try:
        unpack(bundle, new)
        for name in [
            "station.crt",
            "aerovhyn-kit.json",
            "CHANGELOG.txt",
            "edge/requirements.txt",
        ]:
            shutil.copy2(old / name, new / name)
        shutil.chown(new / "aerovhyn-kit.json", group="aerovhyn")
        (new / "env").symlink_to((old / "env").resolve(strict=True))
        new.chmod(0o755)
        print("STAGED", flush=True)
        if read_line(20) != b"ACTIVATE":
            return
        if any((STATE / ".runtime/flight").glob("*-bench-restore.json")):
            raise ValueError("Pending restoration")
        print("COMMITTED" if activate(old, new) else "ROLLED_BACK", flush=True)
    finally:
        if (ROOT / "current").resolve() != new:
            shutil.rmtree(new, ignore_errors=True)


if __name__ == "__main__":
    main()
