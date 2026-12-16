import sys
from pathlib import Path
from types import SimpleNamespace
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

import docker_logs
from server import create_app
from transports import MQTTBridge


def test_docker_logs_endpoint_captures_stdout_and_filters(tmp_path, monkeypatch):
    monkeypatch.setenv('APEX_INGEST_TOKEN', 'test-token')
    app, _, _ = create_app(str(tmp_path / 'logs.db'))
    client = app.test_client()

    print('docker-log-probe-stdout-line', flush=True)
    sys.stdout.write(b'docker-log-bytes-line\n')
    docker_logs.record_docker_log('mqtt', '1797403802: New connection from 127.0.0.1', level='notice')

    resp = client.get('/api/docker/logs?service=all&limit=200')
    assert resp.status_code == 200
    body = resp.get_json()
    messages = [entry['message'] for entry in body['logs']]
    assert any('docker-log-probe-stdout-line' in msg for msg in messages)
    assert any('docker-log-bytes-line' in msg for msg in messages)
    assert any('New connection from 127.0.0.1' in msg for msg in messages)

    mqtt_only = client.get('/api/docker/logs?service=mqtt&search=127.0.0.1').get_json()
    assert mqtt_only['logs']
    assert all(entry['service'] == 'mqtt' for entry in mqtt_only['logs'])

    assert client.get('/api/docker/logs?service=invalid').status_code == 400


def test_mqtt_bridge_records_sys_broker_logs(tmp_path):
    _, _, control = create_app(str(tmp_path / 'mqtt.db'), mode='monitor')
    bridge = MQTTBridge(control, lambda data, source: {'accepted': True})
    msg = SimpleNamespace(
        topic='$SYS/broker/log/N',
        payload=b'1797403900: Client test connected.',
        retain=False,
    )
    bridge.message(None, None, msg)
    body = docker_logs.query_docker_logs(service='mqtt', search='Client test connected.')
    assert body['logs']
    assert body['logs'][-1]['level'] == 'notice'


def test_load_init_log_reads_file_once(tmp_path):
    init_file = tmp_path / 'init.log'
    init_file.write_text('2026-12-16T06:50:00.000Z Persistent Docker runtime initialized.\n', encoding='utf-8')
    monkey_mtime = docker_logs._LOADED_INIT_MTIME
    try:
        docker_logs._LOADED_INIT_MTIME = None
        docker_logs.load_init_log(init_file)
        first = docker_logs.query_docker_logs(service='init', search='Persistent Docker runtime initialized.')
        assert len(first['logs']) >= 1
        count_before = len(first['logs'])
        docker_logs.load_init_log(init_file)
        count_after = len(docker_logs.query_docker_logs(service='init', search='Persistent Docker runtime initialized.')['logs'])
        assert count_after == count_before
    finally:
        docker_logs._LOADED_INIT_MTIME = monkey_mtime
