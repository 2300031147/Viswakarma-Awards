"""Operator-initiated maintenance for authenticated USB installations."""

import base64, hashlib, hmac, ipaddress, json, re, secrets, shlex, socket, threading, time
from pathlib import Path
from flask import request, jsonify
from fleet_registry import private_json
from shared.release import scripts, version

ROOT = Path(__file__).resolve().parents[1]


def block_reason(hw, key, state):
    if key in getattr(hw, "reading_logs", set()):
        return "Finish the log transfer first."
    if (
        hw.busy
        or hw.pending
        or hw.phase not in ("idle", "completed", "attention-required")
    ):
        return "Finish fleet operations first."
    if time.time() - state.get("received_at", 0) >= 5 or not state.get("fc_connected"):
        return "Waiting for fresh controller status."
    if state.get("armed") is not False or state.get("landed_state") != 1:
        return "Controller must report disarmed and on ground."
    if (
        state.get("indoor_bench")
        or state.get("bench_active")
        or state.get("bench_restore_pending")
    ):
        return "Resolve bench mode and recovery first."
    if state.get("phase") not in ("connected", "completed", "landed-away-from-launch"):
        return "Wait for idle aircraft status."
    return ""


def connect(host):
    import paramiko

    sock = socket.create_connection((host, 22), timeout=7)
    tr = paramiko.Transport(sock)
    try:
        tr.start_client(timeout=8)
        key = tr.get_remote_server_key()
        pin = "SHA256:" + base64.b64encode(
            hashlib.sha256(key.asbytes()).digest()
        ).decode().rstrip("=")
        return tr, pin, key.get_name()
    except Exception:
        tr.close()
        raise


def transaction(tr, user, password, bundle, secret, check, progress, verified):
    tr.auth_password(user, password, fallback=False)
    if not tr.is_authenticated():
        raise ValueError("SSH login failed.")
    ch = tr.open_session(timeout=8)
    ch.settimeout(40)
    ch.set_combine_stderr(True)
    helper = (ROOT / "desktop/remote_update.py").read_text()
    prefix = "" if user == "root" else "sudo -k -S -p 'AEROVHYN_PASSWORD' -- "
    ch.exec_command(prefix + "/usr/bin/python3 -I -u -c " + shlex.quote(helper))
    buf = b""

    def expect(tag):
        nonlocal buf
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline and len(buf) < 12000:
            if tag in buf:
                buf = buf.split(tag, 1)[1]
                return
            if b"AEROVHYN_PASSWORD" in buf:
                if not password_sent[0]:
                    password_sent[0] = True
                    ch.sendall((password + "\n").encode())
                    buf = b""
                else:
                    raise ValueError("Administrator authentication failed.")
            part = ch.recv(4096)
            if not part:
                break
            buf += part
        if b"Dependencies changed" in buf:
            raise ValueError("New dependencies require a full installer upgrade.")
        if b"Pending restoration" in buf:
            raise ValueError("Resolve pending bench restoration first.")
        raise ValueError(
            "Remote step failed at "
            + tag.split()[0].decode()
            + ". Check sudo, service and installation."
        )

    password_sent = [False]
    expect(b"READY\n")
    nonce = secrets.token_hex(32).encode()
    ch.sendall(nonce + b"\n")
    proof = hmac.new(
        secret.encode(), b"aerovhyn-update:" + nonce, hashlib.sha256
    ).hexdigest()
    expect(b"PROOF " + proof.encode() + b"\n")
    check()
    progress("Transferring and checking scripts", 40)
    ch.sendall(json.dumps(bundle).encode() + b"\n")
    expect(b"STAGED\n")
    check()
    progress("Restarting companion service", 65)
    ch.sendall(b"ACTIVATE\n")
    expect(b"RESTARTED\n")
    progress("Checking signed status from the new build", 85)
    deadline = time.monotonic() + 50
    while time.monotonic() < deadline:
        if verified():
            ch.sendall(b"COMMIT\n")
            expect(b"COMMITTED\n")
            return
        time.sleep(0.5)
    ch.sendall(b"ROLLBACK\n")
    expect(b"ROLLED_BACK\n")
    raise ValueError(
        "No verified reconnect. Previous scripts restored. Check controller status."
    )


class Devices:
    def __init__(self, runtime, folder):
        self.rt = runtime
        self.hw = runtime.control.hardware
        self.registry = self.hw.registry
        self.path = folder / "ssh-pins.json"
        self.pins = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.jobs = {}
        files = scripts(ROOT)
        self.build = version(files)
        self.files = {k: base64.b64encode(v).decode() for k, v in files.items()}
        self.dependencies = hashlib.sha256(
            (ROOT / "edge/requirements.txt").read_bytes()
        ).hexdigest()

    def list(self):
        st = self.rt.station
        peers = st.peers() if st else {}
        agents = self.hw.snapshot()["agents"]
        rows = []
        for member in self.registry.members():
            key = member["drone_id"]
            state = agents.get(key, {})
            rows.append(
                dict(
                    id=key,
                    name=state.get("name", member["name"]),
                    joined=member["joined_at"],
                    address=peers.get(key),
                    online=bool(state.get("online")),
                    connected=bool(state.get("fc_connected")),
                    age=state.get("offline_age_s"),
                    build=state.get("agent_build"),
                    current=state.get("script_build") == self.build,
                    revoked=key not in self.hw.keys,
                    pinned=key in self.pins,
                    job=self.jobs.get(key),
                    reason=block_reason(self.hw, key, state),
                )
            )
        return dict(
            devices=rows, version=self.build[:12], agent=self.hw.expected_agent_build
        )

    def peer(self, key):
        if not self.rt.station:
            raise ValueError("Station unavailable")
        host = self.rt.station.peers().get(key)
        if (
            not host
            or ipaddress.ip_address(host) not in ipaddress.ip_network("100.64.0.0/10")
            or host == self.rt.station.host
        ):
            raise ValueError("A connected Tailscale companion is required.")
        return host

    def check(self, key):
        with self.hw.lock:
            state = self.hw.states.get(key, {})
            reason = block_reason(self.hw, key, state)
            if reason:
                raise ValueError(reason)
            return state["session"]

    def submit(self, key, body):
        if key not in self.hw.keys or not self.registry.metadata(key):
            raise ValueError("Unknown or revoked device.")
        cmd = body.get("action")
        if cmd == "revoke":
            if body.get("confirm") != key:
                raise ValueError("Confirm the permanent ID.")
            with self.registry.lock, self.hw.lock:
                if (
                    key in self.hw.updating
                    or self.hw.pending
                    or self.hw.busy
                    or self.hw.phase not in ("idle", "completed", "attention-required")
                ):
                    raise ValueError(
                        "Device maintenance or fleet operation in progress."
                    )
                state = self.hw.states.get(key, {})
                if state.get("armed") or (
                    time.time() - state.get("received_at", 0) < 5
                    and block_reason(self.hw, key, state)
                ):
                    raise ValueError("Resolve aircraft status first.")
                private_json(
                    self.registry.keys_path,
                    {k: v for k, v in self.hw.keys.items() if k != key},
                )
                self.hw.keys.pop(key, None)
                self.hw.states.pop(key, None)
            if self.rt.station:
                self.rt.station.peers(key)
            self.rt.control.event("maintenance", f"{key} device credential revoked")
            return {"message": "Device credential revoked."}
        if cmd not in ("inspect", "update"):
            raise ValueError("Unknown operation.")
        host = self.peer(key)
        if cmd == "inspect":
            tr, pin, kind = connect(host)
            tr.close()
            if self.pins.get(key, pin) != pin:
                raise ValueError("SSH host key changed. Check the device locally.")
            return dict(pin=pin, kind=kind, address=host, pinned=key in self.pins)
        user, password, pin = (body.get(k, "") for k in ("user", "password", "pin"))
        if (
            not all(isinstance(v, str) and v for v in (user, password, pin))
            or not re.fullmatch("[a-zA-Z0-9_.-]{1,64}", user)
            or any(c in password for c in "\r\n\0")
        ):
            raise ValueError("Check Linux login and fingerprint.")
        if body.get("confirmed") is not True or body.get("address") != host:
            raise ValueError("Check device address and maintenance conditions.")
        with self.hw.lock:
            if self.hw.updating:
                raise ValueError("An update is already running.")
            if key not in self.hw.keys:
                raise ValueError("Device revoked.")
            session = self.check(key)
            self.hw.updating.add(key)
            self.jobs[key] = dict(
                message="Connecting over SSH", progress=10, running=True
            )
        threading.Thread(
            target=self.worker,
            args=(key, host, session, user, password, pin),
            daemon=True,
        ).start()
        return {"message": "Update started."}

    def worker(self, key, host, session, user, password, pin):
        tr = None

        def check():
            if self.check(key) != session or self.peer(key) != host:
                raise ValueError("Device reconnected. Verify again.")

        def verified():
            with self.hw.lock:
                s = self.hw.states.get(key, {})
                return (
                    s.get("session") != session
                    and s.get("script_build") == self.build
                    and s.get("agent_build") == self.hw.expected_agent_build
                    and s.get("fc_connected")
                    and time.time() - s.get("received_at", 0) < 5
                )

        def progress(message, value):
            self.jobs[key] = dict(message=message, progress=value, running=True)

        try:
            tr, actual, _ = connect(host)
            if pin != actual or self.pins.get(key, pin) != actual:
                raise ValueError("SSH fingerprint mismatch.")
            check()
            progress("Verifying node identity", 20)
            bundle = dict(
                files=self.files,
                id=key,
                version=self.build,
                station=self.rt.station.pin,
                dependencies=self.dependencies,
            )
            transaction(
                tr, user, password, bundle, self.hw.keys[key], check, progress, verified
            )
            self.pins[key] = actual
            private_json(self.path, self.pins)
            self.jobs[key] = dict(
                message="Updated and verified", progress=100, running=False
            )
            self.rt.control.event(
                "maintenance", f"{key} updated and verified · {self.build[:12]}"
            )
        except Exception as exc:
            message = (
                str(exc)
                if type(exc) == ValueError
                else "SSH or transfer failed. Check login, service and connectivity."
            )
            self.jobs[key] = dict(
                message=message, progress=0, running=False, failed=True
            )
            self.rt.control.event(
                "maintenance",
                f"{key} update unconfirmed. Inspect the companion service.",
                "warning",
            )
        finally:
            if tr:
                tr.close()
            with self.hw.lock:
                self.hw.updating.discard(key)


def attach(runtime, folder):
    manager = Devices(runtime, folder)

    @runtime.app.get("/api/desktop/devices")
    def devices():
        return jsonify(manager.list())

    @runtime.app.post("/api/desktop/devices/<key>")
    def manage(key):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ValueError("Invalid request.")
        try:
            return jsonify(manager.submit(key, body))
        except ValueError:
            raise
        except Exception:
            return jsonify(
                error="SSH unavailable. Check SSH on port 22 and Tailscale access."
            ), 503

    return manager
