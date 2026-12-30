# -*- coding: utf-8 -*-
"""Map 103 PC.1 + #154/#155 S-09 unit and stdio integration tests for tool/wf-hub-mcp 0.2.0."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[3]
SERVER_PATH = REPO / 'tool' / 'wf-hub-mcp' / 'server.py'
BRIDGE_PATH = REPO / 'tool' / 'environment-bridge' / 'bridge.py'


def _load_server():
    spec = importlib.util.spec_from_file_location('wf_hub_mcp_test', str(SERVER_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


S = _load_server()


def _py_env():
    env = dict(os.environ)
    env['PYTHONUTF8'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    return env


class _FakeProc:
    def __init__(self, stdout='', stderr='', returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.pid = 4242

    def communicate(self, timeout=None):
        return self.stdout, self.stderr


def test_python_39_and_binding_validation_refuses_bad_pairs():
    for bad_end, bad_client in (('trae', 'trae'), ('doubao', 'trae-cn'), ('codex', 'trae')):
        proc = subprocess.run(
            [sys.executable, '-B', str(SERVER_PATH), '--end', bad_end, '--client', bad_client],
            input='',
            capture_output=True,
            text=True,
            encoding='utf-8',
            env=_py_env(),
        )
        assert proc.returncode == 2
        assert proc.stdout == ''
        err = json.loads(proc.stderr.strip())
        assert err['ok'] is False and err['code'] == 'INVALID_REQUEST'


def test_stdio_lifecycle_notifications_silent_and_tools_list_exact_3():
    reqs = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'ping'},
        {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'},
        {'jsonrpc': '2.0', 'id': 4, 'method': 'unknown/method'},
    ]
    raw_in = '\n'.join(json.dumps(r) for r in reqs) + '\n{not json\n'
    proc = subprocess.run(
        [sys.executable, '-B', str(SERVER_PATH), '--end', 'codex', '--client', 'codex'],
        input=raw_in,
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_py_env(),
    )
    assert proc.returncode == 0
    assert 'Content-Length' not in proc.stdout
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 5
    assert lines[0]['id'] == 1 and lines[0]['result']['serverInfo']['version'] == '0.2.0'
    assert lines[1]['id'] == 2 and lines[1]['result'] == {}
    tools = lines[2]['result']['tools']
    assert [t['name'] for t in tools] == ['wf_summary', 'wf_run_trace', 'wf_run_metrics']
    for t in tools:
        schema = t['inputSchema']
        assert schema['additionalProperties'] is False
        for forbidden in ('end', 'client', 'stateRoot', 'runsRoot', 'projection'):
            assert forbidden not in schema['properties']
    assert lines[3]['id'] == 4 and lines[3]['error']['code'] == -32601
    assert lines[4]['id'] is None and lines[4]['error']['code'] == -32700


def test_unknown_interrupt_and_write_tools_rejected():
    for bad_name in ('wf_interrupts_list', 'wf_interrupt_detail', 'wf_dispatch', 'wf_submit', 'wf_approve', 'wf_resume'):
        resp = S.handle_message(
            {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call', 'params': {'name': bad_name, 'arguments': {}}},
            REPO,
            pinned_end='codex',
            pinned_client='codex',
        )
        assert resp['error']['code'] == -32602


def test_wf_summary_argv_regex_and_no_end_client(monkeypatch):
    seen = {}

    def fake_popen(argv, **kwargs):
        seen['argv'] = argv
        seen['kwargs'] = kwargs
        payload = {'schema': 'ai-bridge-result/v1', 'ok': True, 'command': 'summary', 'humanSummary': 'OK'}
        return _FakeProc(stdout=json.dumps(payload, ensure_ascii=False), returncode=0)

    monkeypatch.setattr(subprocess, 'Popen', fake_popen)
    resp = S.handle_message(
        {'jsonrpc': '2.0', 'id': 10, 'method': 'tools/call', 'params': {'name': 'wf_summary', 'arguments': {'project': 'demo-proj_1.0'}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert resp['result']['isError'] is False
    assert seen['argv'] == [sys.executable, '-B', str(BRIDGE_PATH), 'summary', '--project', 'demo-proj_1.0']
    for forbidden in ('--end', '--client', '--state-root', '--anchor-state-rev', '--tmp-dir'):
        assert forbidden not in seen['argv']
    assert seen['kwargs']['shell'] is False

    for bad_pid in ('', '../escape', 'demo-中文', 'a b'):
        bad = S.handle_message(
            {'jsonrpc': '2.0', 'id': 11, 'method': 'tools/call', 'params': {'name': 'wf_summary', 'arguments': {'project': bad_pid}}},
            REPO,
            pinned_end='codex',
            pinned_client='codex',
        )
        assert bad['error']['code'] == -32602

    extra = S.handle_message(
        {'jsonrpc': '2.0', 'id': 12, 'method': 'tools/call', 'params': {'name': 'wf_summary', 'arguments': {'project': 'p1', 'end': 'qoder'}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert extra['error']['code'] == -32602


def test_wf_run_trace_and_metrics_forward_binding_and_check_owner(monkeypatch):
    seen = []

    def make_popen(owner_end, projection, cmd):
        def fake_popen(argv, **kwargs):
            seen.append(argv)
            payload = {
                'schema': 'ai-bridge-result/v1',
                'ok': True,
                'command': cmd,
                'machine': {'ok': True, 'ownerEnd': owner_end, 'projection': projection},
            }
            return _FakeProc(stdout=json.dumps(payload), returncode=0)
        return fake_popen

    monkeypatch.setattr(subprocess, 'Popen', make_popen('codex', 'narrow', 'run-trace'))
    resp_ok = S.handle_message(
        {'jsonrpc': '2.0', 'id': 20, 'method': 'tools/call', 'params': {'name': 'wf_run_trace', 'arguments': {'runId': 'run-1', 'maxNodes': 50}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert resp_ok['result']['isError'] is False
    assert seen[-1] == [sys.executable, '-B', str(BRIDGE_PATH), 'run-trace', '--end', 'codex', '--client', 'codex', '--run-id', 'run-1', '--projection', 'narrow', '--max-nodes', '50']

    # ownerEnd mismatch -> UNAUTHORIZED
    monkeypatch.setattr(subprocess, 'Popen', make_popen('qoder', 'narrow', 'run-trace'))
    resp_bad_owner = S.handle_message(
        {'jsonrpc': '2.0', 'id': 21, 'method': 'tools/call', 'params': {'name': 'wf_run_trace', 'arguments': {'runId': 'run-1'}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert resp_bad_owner['result']['isError'] is True
    assert json.loads(resp_bad_owner['result']['content'][0]['text'])['error']['code'] == 'UNAUTHORIZED'

    # projection mismatch -> UNAUTHORIZED
    monkeypatch.setattr(subprocess, 'Popen', make_popen('codex', 'full', 'run-metrics'))
    resp_bad_proj = S.handle_message(
        {'jsonrpc': '2.0', 'id': 22, 'method': 'tools/call', 'params': {'name': 'wf_run_metrics', 'arguments': {'windowStartMs': 0}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert resp_bad_proj['result']['isError'] is True
    assert json.loads(resp_bad_proj['result']['content'][0]['text'])['error']['code'] == 'UNAUTHORIZED'

    # valid metrics
    monkeypatch.setattr(subprocess, 'Popen', make_popen('codex', 'narrow', 'run-metrics'))
    resp_m = S.handle_message(
        {'jsonrpc': '2.0', 'id': 23, 'method': 'tools/call', 'params': {'name': 'wf_run_metrics', 'arguments': {'asOfMs': 123}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert resp_m['result']['isError'] is False
    assert seen[-1] == [sys.executable, '-B', str(BRIDGE_PATH), 'run-metrics', '--end', 'codex', '--client', 'codex', '--projection', 'narrow', '--as-of-ms', '123']


def test_timeout_kills_process_tree_and_returns_is_error_true(monkeypatch):
    killed = []

    class _TimeoutProc(_FakeProc):
        calls = 0

        def communicate(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired(cmd='bridge', timeout=30)
            return '', ''

    monkeypatch.setattr(subprocess, 'Popen', lambda *_a, **_kw: _TimeoutProc())
    monkeypatch.setattr(S, '_kill_proc_tree', lambda p: killed.append(p.pid))
    resp = S.handle_message(
        {'jsonrpc': '2.0', 'id': 30, 'method': 'tools/call', 'params': {'name': 'wf_summary', 'arguments': {'project': 'p1'}}},
        REPO,
        pinned_end='codex',
        pinned_client='codex',
    )
    assert killed == [4242]
    assert resp['result']['isError'] is True
    assert json.loads(resp['result']['content'][0]['text'])['error']['code'] == 'TIMEOUT'


def test_wf_summary_missing_project_matches_direct_bridge_deeply():
    missing_pid = 'nonexistent-probe-pc1'
    direct = subprocess.run(
        [sys.executable, '-B', str(BRIDGE_PATH), 'summary', '--project', missing_pid],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_py_env(),
    )
    req = json.dumps({
        'jsonrpc': '2.0', 'id': 99, 'method': 'tools/call',
        'params': {'name': 'wf_summary', 'arguments': {'project': missing_pid}},
    }) + '\n'
    hub = subprocess.run(
        [sys.executable, '-B', str(SERVER_PATH), '--end', 'codex', '--client', 'codex'],
        input=req,
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=_py_env(),
    )
    assert hub.returncode == 0
    resp = json.loads(hub.stdout.strip())
    direct_doc = json.loads(direct.stdout.strip())
    hub_doc = json.loads(resp['result']['content'][0]['text'])
    expected_is_error = (direct.returncode != 0) or (direct_doc.get('ok') is not True)
    assert resp['result']['isError'] is expected_is_error
    assert hub_doc == direct_doc
