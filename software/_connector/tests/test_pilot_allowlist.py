# -*- coding: utf-8 -*-
"""Map 103 PC.2 (#112 S1 + E112-1/E112-2) unit tests for software/_connector."""

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

REPO = Path(__file__).resolve().parents[3]
CONNECTOR_DIR = REPO / 'software' / '_connector'
CONNECTOR_PATH = CONNECTOR_DIR / 'connector.py'
SW_REGISTRY = REPO / 'software' / 'registry.json'
NMAP_EXE = Path(r'<local-tool-body-path>')


def _load_connector():
    spec = importlib.util.spec_from_file_location('sw_connector_s1_test', str(CONNECTOR_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


C = _load_connector()


def _base_config(tmp_path, bodies=None):
    return {
        'softwareRoot': str(REPO / 'software'),
        'lockRoot': str(tmp_path / 'locks'),
        'evidenceRoot': str(tmp_path / 'evidence'),
        'bodies': bodies if bodies is not None else {},
    }


def _make_fake_repo(tmp_path, with_nmap_ml=False):
    fake = tmp_path / 'fake_repo'
    (fake / 'tool').mkdir(parents=True)
    (fake / 'agent').mkdir(parents=True)
    sw = fake / 'software'
    sw.mkdir(parents=True)
    shutil.copy2(SW_REGISTRY, sw / 'registry.json')
    shutil.copytree(REPO / 'software' / 'nmap', sw / 'nmap')
    conn_dir = sw / '_connector'
    conn_dir.mkdir(parents=True)
    shutil.copy2(CONNECTOR_PATH, conn_dir / 'connector.py')
    shutil.copy2(CONNECTOR_DIR / 'pilot-allowlist.json', conn_dir / 'pilot-allowlist.json')
    run_tmp = fake / 'workbuddy' / 'runtime' / 'tmp' / 's1'
    run_tmp.mkdir(parents=True)
    cfg_path = run_tmp / 'cfg.json'
    cfg_doc = {
        'softwareRoot': 'software',
        'lockRoot': 'workbuddy/runtime/tmp/s1/locks',
        'evidenceRoot': 'workbuddy/runtime/tmp/s1/evidence',
        'bodies': {},
        'softwareProfiles': {
            'readonly-version': {
                'filesystem': ['none', 'read'],
                'network': ['none'],
                'credentials': ['none'],
                'process': ['none', 'self'],
                'sideEffects': ['none'],
                'consent': 'auto',
            }
        },
    }
    cfg_path.write_text(json.dumps(cfg_doc), encoding='utf-8')
    if with_nmap_ml:
        ml_path = fake / 'workbuddy' / 'runtime' / 'machine-local.json'
        ml_doc = {
            'schema': 'ai-machine-local/v1',
            'platform': 'workbuddy',
            'bodies': {'nmap': str(NMAP_EXE)},
        }
        ml_path.write_text(json.dumps(ml_doc), encoding='utf-8')
    return fake, cfg_path


def _call_msg(software_id, capability='version', profile='readonly-version'):
    return {
        'schema': 'ai-software-call/v1',
        'kind': 'request',
        'softwareId': software_id,
        'capability': capability,
        'arguments': {},
        'idempotencyKey': 'a' * 64,
        'timeoutSeconds': 15,
        'profile': profile,
    }


def _inv_msg(software_id):
    return {
        'schema': 'ai-software-inventory/v1',
        'kind': 'request',
        'softwareId': software_id,
    }


def _send_subprocess(fake_repo, cfg_path, msg):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', AI_ROOT=str(fake_repo))
    script = Path(fake_repo) / 'software' / '_connector' / 'connector.py'
    proc = subprocess.run(
        [sys.executable, '-B', str(script), '--config', str(cfg_path)],
        input=json.dumps(msg, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=env,
    )
    assert proc.stdout.strip(), f'expected JSON envelope, stderr={proc.stderr}'
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_connector_has_no_hardcoded_recipe_names():
    txt = CONNECTOR_PATH.read_text(encoding='utf-8').lower()
    for name in (
        'nmap', 'wireshark', 'dirsearch', 'burp-suite', 'veracrypt',
        'mysql-cli', 'vmware-workstation', 'architecture-manager-mcp',
        'ai-novel-platform-mcp', 'xmind-mcp', 'research-workbench-mcp', 'packettracer',
    ):
        assert re.search(r'(?<![a-z0-9])' + re.escape(name) + r'(?![a-z0-9])', txt) is None, (
            f'hardcoded recipe name found in connector.py: {name}'
        )


def test_s1a_negative_matrix_all_rejected_zero_subprocess(tmp_path, monkeypatch):
    reg = json.loads(SW_REGISTRY.read_text(encoding='utf-8'))
    allowed_mcp_ids = {
        'ai-novel-platform-mcp',
        'architecture-manager-mcp',
        'research-workbench-mcp',
        'xmind-mcp',
    }
    blocked_ids = [row['id'] for row in reg['software'] if row['id'] not in (allowed_mcp_ids | {'nmap'})]
    assert len(blocked_ids) == 6

    conn = C.Connector(_base_config(tmp_path))
    C._PILOT_ALLOWLIST_CACHE = None

    def forbid_sub(*_a, **_kw):
        raise AssertionError('body subprocess must never start for blocked items')

    monkeypatch.setattr(subprocess, 'run', forbid_sub)

    cases = []
    for sid in blocked_ids:
        cases.append(_call_msg(sid, 'version'))
        cases.append(_inv_msg(sid))
        cases.append({'schema': 'ai-software-instance/v1', 'operation': 'status', 'softwareId': sid, 'key': 'k1'})
        cases.append({'schema': 'ai-software-admin/v1', 'operation': 'software.describe', 'softwareId': sid})
    for sid, cap in (
        ('architecture-manager-mcp', 'arch_call'),
        ('architecture-manager-mcp', 'arch_defects_status_plan'),
        ('architecture-manager-mcp', 'arch_plan'),
        ('architecture-manager-mcp', 'arch_apply'),
        ('architecture-manager-mcp', 'arch_relayout_apply'),
        ('ai-novel-platform-mcp', 'novel_call'),
        ('ai-novel-platform-mcp', 'novel_plan'),
        ('ai-novel-platform-mcp', 'novel_apply'),
        ('ai-novel-platform-mcp', 'novel_chapter_write'),
        ('research-workbench-mcp', 'research_next_task'),
        ('research-workbench-mcp', 'research_submit_result'),
        ('xmind-mcp', 'xmind_create'),
        ('xmind-mcp', 'xmind_save'),
        ('xmind-mcp', 'xmind_export'),
        ('xmind-mcp', 'xmind_web_search'),
        ('xmind-mcp', 'xmind_launch'),
    ):
        cases.append(_call_msg(sid, cap))
    cases.extend([
        _call_msg('nmap', 'scan'),
        _call_msg('nmap', 'serviceScan'),
        _call_msg('PacketTracer 8.0', 'version'),
        _inv_msg('PacketTracer 8.0'),
        _call_msg('random-unknown-id', 'version'),
        _inv_msg('random-unknown-id'),
        {
            'schema': 'ai-software-session/v1',
            'operation': 'open',
            'softwareId': 'nmap',
            'sessionKey': 's1',
            'timeoutSeconds': 10,
            'profile': 'readonly-observe',
        },
        {
            'schema': 'ai-software-session/v1',
            'operation': 'open',
            'softwareId': 'dirsearch',
            'sessionKey': 's2',
            'timeoutSeconds': 10,
            'profile': 'readonly-observe',
        },
        {
            'schema': 'ai-software-session/v1',
            'operation': 'open',
            'softwareId': 'xmind-mcp',
            'sessionKey': 's3',
            'timeoutSeconds': 10,
            'profile': 'readonly-observe',
        },
    ])

    for msg in cases:
        resp = conn.handle(msg)
        assert resp['ok'] is False, msg
        assert resp['error']['code'] == 'CAPABILITY_UNAVAILABLE', resp
        assert resp['error']['named'].get('gate') == 'pilot-allowlist', resp

    monkeypatch.undo()
    fake, cfg_path = _make_fake_repo(tmp_path, with_nmap_ml=False)
    for msg in (
        _call_msg('wireshark-cli', 'version'),
        _call_msg('nmap', 'scan'),
        _call_msg('ai-novel-platform-mcp', 'novel_call'),
        _call_msg('architecture-manager-mcp', 'arch_call'),
        _call_msg('architecture-manager-mcp', 'arch_defects_status_plan'),
        _inv_msg('PacketTracer 8.0'),
    ):
        resp = _send_subprocess(fake, cfg_path, msg)
        assert resp['ok'] is False
        assert resp['error']['code'] == 'CAPABILITY_UNAVAILABLE'
        assert resp['error']['named'].get('gate') == 'pilot-allowlist'


def test_s1a_51_readonly_allowlist_exact_membership_and_exclusions(tmp_path):
    C._PILOT_ALLOWLIST_CACHE = None
    doc = json.loads((CONNECTOR_DIR / 'pilot-allowlist.json').read_text(encoding='utf-8'))
    allowed_calls = {(sid, cap) for sid, cap in doc['allowedCalls']}
    allowed_sw = set(doc['allowedSoftware'])
    assert len(doc['allowedCalls']) == 51
    assert len(allowed_calls) == 51
    assert allowed_sw == {
        'nmap',
        'research-workbench-mcp',
        'xmind-mcp',
        'architecture-manager-mcp',
        'ai-novel-platform-mcp',
    }
    excluded = {
        ('architecture-manager-mcp', 'arch_call'),
        ('architecture-manager-mcp', 'arch_defects_status_plan'),
        ('ai-novel-platform-mcp', 'novel_call'),
    }
    assert allowed_calls.isdisjoint(excluded)

    # Every allowlisted call must be sideEffects=none and consent=auto in its live manifest.
    for sid, cap_name in sorted(allowed_calls):
        m = json.loads((REPO / 'software' / sid / 'manifest.json').read_text(encoding='utf-8'))
        cap = next((c for c in m['capabilities'] if c['name'] == cap_name), None)
        assert cap is not None, (sid, cap_name)
        assert cap.get('sideEffects') == 'none', (sid, cap_name, cap.get('sideEffects'))
        assert cap.get('consent') == 'auto', (sid, cap_name, cap.get('consent'))

    # All 51 calls and 5 inventories must pass the pilot-allowlist guard itself.
    conn = C.Connector(_base_config(tmp_path))
    for sid, cap_name in sorted(allowed_calls):
        conn._check_pilot_allowlist(C.CALL, _call_msg(sid, cap_name))
    for sid in sorted(allowed_sw):
        conn._check_pilot_allowlist(C.INVENTORY, _inv_msg(sid))


def test_s1a_missing_and_corrupt_allowlist_fail_closed_in_guard(tmp_path, monkeypatch):
    conn = C.Connector(_base_config(tmp_path))
    bad_variants = [
        None,
        '{not json',
        json.dumps({'schema': 'wrong/v1', 'allowedCalls': [['nmap', 'version']], 'allowedSoftware': ['nmap']}),
        json.dumps({'schema': 'ai-software-pilot-allowlist/v1', 'allowedCalls': [], 'allowedSoftware': ['nmap']}),
        json.dumps({'schema': 'ai-software-pilot-allowlist/v1', 'allowedCalls': [['nmap', 'version']], 'allowedSoftware': ['other']}),
    ]
    for idx, content in enumerate(bad_variants):
        p = tmp_path / f'allow-{idx}.json'
        if content is not None:
            p.write_text(content, encoding='utf-8')
        monkeypatch.setattr(C, '_PILOT_ALLOWLIST_PATH', p)
        monkeypatch.setattr(C, '_PILOT_ALLOWLIST_CACHE', None)
        resp = conn.handle(_call_msg('nmap', 'version'))
        assert resp['ok'] is False
        assert resp['error']['code'] == 'CAPABILITY_UNAVAILABLE'
        assert resp['error']['named'].get('gate') == 'pilot-allowlist'


def test_s1b_nmap_flat_addressing_and_uncropped_inventory(tmp_path):
    C._PILOT_ALLOWLIST_CACHE = None
    conn = C.Connector(_base_config(tmp_path))
    rel = conn.release('nmap')
    assert rel.directory.resolve() == (REPO / 'software' / 'nmap').resolve()
    assert rel.version == '1.0.2'
    assert rel.frozen is True

    inv = conn.handle(_inv_msg('nmap'))
    assert inv['ok'] is True
    assert inv['installedVersion'] == '1.0.2'
    assert inv['frozen'] is True
    assert [c['name'] for c in inv['capabilities']] == ['version', 'scan', 'serviceScan']


def test_s1c_empty_bodies_fails_safely_and_temp_bodies_executes(tmp_path):
    fake_empty, cfg_empty = _make_fake_repo(tmp_path / 'empty', with_nmap_ml=False)
    resp = _send_subprocess(fake_empty, cfg_empty, _call_msg('nmap', 'version'))
    assert resp['ok'] is False
    assert resp['error']['code'] == 'SOFTWARE_NOT_INSTALLED'

    if NMAP_EXE.is_file():
        fake_ok, cfg_ok = _make_fake_repo(tmp_path / 'ok', with_nmap_ml=True)
        ok_resp = _send_subprocess(fake_ok, cfg_ok, _call_msg('nmap', 'version'))
        assert ok_resp['ok'] is True, ok_resp
        assert 'Nmap version 7.95' in ok_resp['result']['output']['stdout']
