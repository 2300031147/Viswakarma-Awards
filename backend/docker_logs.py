"""Thread-safe ring buffer capturing container stdout/stderr, init logs, and MQTT broker logs."""
from collections import deque
from datetime import datetime, timezone
import logging
from pathlib import Path
import sys
import threading

MAX_DOCKER_LOG_LINES = 2500
_LOCK = threading.RLock()
_ENTRIES = deque(maxlen=MAX_DOCKER_LOG_LINES)
_SEQ = 0
_LOADED_INIT_MTIME = None


def _utc_stamp(ts=None):
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def record_docker_log(service, message, stream='stdout', level='info', timestamp=None):
    global _SEQ
    if not isinstance(message, str):
        message = str(message)
    lines = message.splitlines()
    if not lines:
        return
    stamp = timestamp if isinstance(timestamp, str) else _utc_stamp(timestamp)
    with _LOCK:
        for line in lines:
            if not line.strip():
                continue
            _SEQ += 1
            _ENTRIES.append({
                'seq': _SEQ,
                'timestamp': stamp,
                'service': service,
                'stream': stream,
                'level': level,
                'message': line,
            })


class _StreamTee:
    """Line-buffered tee preserving original stdout/stderr for Docker log drivers."""

    def __init__(self, target, service, stream_name):
        self._target = target
        self._service = service
        self._stream_name = stream_name
        self._buf = ''
        self._lock = threading.Lock()
        self.encoding = getattr(target, 'encoding', 'utf-8')
        self.errors = getattr(target, 'errors', 'replace')

    def write(self, data):
        if not data:
            return 0
        text = data.decode(self.encoding or 'utf-8', 'replace') if isinstance(data, (bytes, bytearray)) else str(data)
        self._target.write(text)
        to_record = []
        with self._lock:
            self._buf += text
            while '\n' in self._buf:
                line, self._buf = self._buf.split('\n', 1)
                line = line.rstrip('\r')
                if line:
                    to_record.append(line)
        for line in to_record:
            level = 'error' if self._stream_name == 'stderr' else 'info'
            record_docker_log(self._service, line, stream=self._stream_name, level=level)
        return len(data)

    def flush(self):
        self._target.flush()

    def isatty(self):
        return bool(getattr(self._target, 'isatty', lambda: False)())

    def fileno(self):
        return self._target.fileno()

    def writable(self):
        return True

    def __getattr__(self, name):
        return getattr(self._target, name)


def install_process_capture():
    """Redirect Python stdout/stderr and existing StreamHandlers through the log tee."""
    with _LOCK:
        orig_out = sys.stdout
        orig_err = sys.stderr
        tee_out = orig_out if isinstance(orig_out, _StreamTee) else _StreamTee(orig_out, 'gcs', 'stdout')
        tee_err = orig_err if isinstance(orig_err, _StreamTee) else _StreamTee(orig_err, 'gcs', 'stderr')
        if sys.stdout is not tee_out:
            sys.stdout = tee_out
        if sys.stderr is not tee_err:
            sys.stderr = tee_err
        # Rebind existing StreamHandlers (e.g. Flask/Werkzeug) created before capture was installed.
        for logger in [logging.getLogger(), *logging.Logger.manager.loggerDict.values()]:
            if not isinstance(logger, logging.Logger):
                continue
            for handler in logger.handlers:
                if isinstance(handler, logging.StreamHandler):
                    if handler.stream is orig_err and not isinstance(handler.stream, _StreamTee):
                        handler.stream = tee_err
                    elif handler.stream is orig_out and not isinstance(handler.stream, _StreamTee):
                        handler.stream = tee_out


def load_init_log(path=None):
    """Load persisted init-container log lines once per file modification."""
    global _LOADED_INIT_MTIME
    target = Path(path) if path else Path(__file__).resolve().parents[1] / '.runtime/init.log'
    try:
        stat = target.stat()
    except OSError:
        return
    with _LOCK:
        if _LOADED_INIT_MTIME == stat.st_mtime_ns:
            return
        _LOADED_INIT_MTIME = stat.st_mtime_ns
        text = target.read_text(encoding='utf-8', errors='replace')
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        ts, msg = (line.split(' ', 1) if ' ' in line and line[:4].isdigit() and 'T' in line[:25] else (None, line))
        record_docker_log('init', msg, stream='stdout', level='info', timestamp=ts)


def query_docker_logs(service='all', search='', limit=500):
    load_init_log()
    try:
        limit = max(1, min(MAX_DOCKER_LOG_LINES, int(limit)))
    except (TypeError, ValueError):
        limit = 500
    service = (service or 'all').lower()
    if service not in {'all', 'gcs', 'mqtt', 'init'}:
        raise ValueError('Select all, gcs, mqtt or init logs')
    needle = (search or '').strip().lower()
    with _LOCK:
        items = list(_ENTRIES)
    counts = {'all': len(items), 'gcs': 0, 'mqtt': 0, 'init': 0}
    for item in items:
        svc = item['service']
        if svc in counts:
            counts[svc] += 1
    if service != 'all':
        items = [item for item in items if item['service'] == service]
    if needle:
        items = [
            item for item in items
            if needle in item['message'].lower() or needle in item['service'].lower() or needle in item['level'].lower()
        ]
    return {
        'logs': items[-limit:],
        'counts': counts,
        'services': ['gcs', 'mqtt', 'init'],
        'total_buffered': counts['all'],
    }
