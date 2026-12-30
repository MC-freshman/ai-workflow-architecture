# -*- coding: utf-8 -*-
"""Tests for #140 P1 (P0-6a): connector.py isomorphic fail-closed profile & consent checks."""
from __future__ import annotations

import datetime
import hashlib
import hmac
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[3]
CONNECTOR_PATH = REPO / 'software' / '_connector' / 'connector.py'
RUNNER_ROOT = REPO / 'tool' / 'wf-runner'


def _load_connector():
    spec = importlib.util.spec_from_file_location('sw_connector_p1_test', str(CONNECTOR_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_gate():
    if str(RUNNER_ROOT) not in sys.path:
        sys.path.insert(0, str(RUNNER_ROOT))
    import software_gate
    return software_gate


C = _load_connector()
G = _load_gate()


def _ro(**over):
    p = {
        'filesystem': ['none', 'read'],
        'network': ['none'],
        'credentials': ['none'],
        'process': ['none', 'self'],
        'sideEffects': ['none'],
        'consent': 'auto',
    }
    p.update(over)
    return p


def _admin(**over):
    p = {
        'filesystem': ['none', 'read', 'system'],
        'network': ['none'],
        'credentials': ['none'],
        'process': ['none', 'self'],
        'sideEffects': ['none', 'local-write', 'external'],
        'consent': 'confirm-call',
    }
    p.update(over)
    return p


def _cfg(tmp_path, profiles, **extra):
    cfg = {
        'softwareRoot': str(REPO / 'software'),
        'lockRoot': str(tmp_path / 'locks'),
        'evidenceRoot': str(tmp_path / 'evidence'),
        'bodies': {},
        'softwareProfiles': profiles,
    }
    cfg.update(extra)
    return cfg


def _call(profile='readonly-version', **extra):
    msg = {
        'schema': 'ai-software-call/v1',
        'kind': 'request',
        'softwareId': 'nmap',
        'capability': 'version',
        'arguments': {},
        'idempotencyKey': 'b' * 64,
        'timeoutSeconds': 15,
    }
    if profile is not None:
        msg['profile'] = profile
    msg.update(extra)
    return msg


def test_shared_vector_parity_with_software_gate(tmp_path):
    ro_legacy = _ro()
    del ro_legacy['consent']
    ro_lw_no_c = _ro(sideEffects=['local-write'])
    del ro_lw_no_c['consent']
    ro_ext_no_c = _ro(sideEffects=['external'])
    del ro_ext_no_c['consent']
    ro_sys_no_c = _ro(filesystem=['system'])
    del ro_sys_no_c['consent']

    vectors = [
        ({'readonly-version': _ro(), 'administrator': _admin()}, True),
        ({'ro': ro_legacy}, True),
        ([], False),
        (None, False),
        ({'bad': 'not-dict'}, False),
        ({'bad name!': _ro()}, False),
        ({'p': _ro(consentPolicy='per-call-user-confirmation')}, False),
        ({'p': _ro(consent=None)}, False),
        ({'p': _ro(consent='')}, False),
        ({'p': _ro(consent='bogus')}, False),
        ({'p': _ro(filesystem=['notnone'])}, False),
        ({'p': _ro(credentials=[])}, False),
        ({'p': _ro(hosts=['*'])}, False),
        ({'p': _ro(ports=[True])}, False),
        ({'p': _ro(ports=[0])}, False),
        ({'p': ro_lw_no_c}, False),
        ({'p': ro_ext_no_c}, False),
        ({'p': ro_sys_no_c}, False),
        ({'p': _ro(sideEffects=['local-write'], consent='auto')}, False),
        ({'p': _ro(sideEffects=['external'], consent='confirm-stage')}, False),
        ({'p': _ro(filesystem=['system'], consent='confirm-stage')}, False),
        ({'p': _ro(sideEffects=['local-write'], consent='confirm-stage')}, True),
    ]
    for profiles, should_pass in vectors:
        conn = C.Connector(_cfg(tmp_path, profiles))
        gate_ok = True
        gate_res = None
        try:
            gate_res = G.validate_profiles(profiles)
        except G.Rejected as exc:
            assert exc.code == 'PROFILE_NOT_DECLARED'
            gate_ok = False
        conn_ok = True
        conn_res = None
        try:
            conn_res = conn.validate_profiles()
        except C.Refuse as ref:
            assert ref.code == 'PROFILE_NOT_DECLARED'
            conn_ok = False
        assert conn_ok == should_pass == gate_ok, profiles
        if should_pass:
            assert conn_res == gate_res, profiles


def test_handle_call_blackbox_negative_matrix_and_strict_bool_consent(tmp_path):
    C._PILOT_ALLOWLIST_CACHE = None

    bad_cfgs = [
        _cfg(tmp_path / 'c1', []),
        _cfg(tmp_path / 'c2', {'readonly-version': _ro(), 'administrator': _admin(consent=None)}),
        _cfg(tmp_path / 'c3', {'readonly-version': _ro(consentPolicy='per-call-user-confirmation')}),
        _cfg(tmp_path / 'c4', {'readonly-version': _ro(sideEffects=['external'], consent='auto')}),
        _cfg(tmp_path / 'c5', {'other': _ro(filesystem=['none'])}),
    ]
    for cfg in bad_cfgs:
        conn = C.Connector(cfg)
        resp = conn.handle(_call('readonly-version'))
        assert resp['ok'] is False, cfg
        assert resp['error']['code'] == 'PROFILE_NOT_DECLARED', resp

    # Missing or undeclared profile rejected with PROFILE_NOT_DECLARED
    conn_ok = C.Connector(_cfg(tmp_path / 'ok', {'readonly-version': _ro(), 'administrator': _admin()}))
    for msg in (_call(profile=None), _call(profile=''), _call(profile='missing')):
        resp = conn_ok.handle(msg)
        assert resp['ok'] is False
        assert resp['error']['code'] == 'PROFILE_NOT_DECLARED'

    # administrator has consent=confirm-call: missing/non-bool/bare consented=True MUST be refused
    for bad_consented in (None, False, 1, 'yes', True):
        msg = _call(profile='administrator')
        if bad_consented is not None:
            msg['consented'] = bad_consented
        resp = conn_ok.handle(msg)
        assert resp['ok'] is False
        assert resp['error']['code'] == 'CONSENT_REQUIRED', (bad_consented, resp)

    # S-15: valid HMAC consentAssertion passes consent gate and reaches SOFTWARE_NOT_INSTALLED
    test_secret = 'unit-test-ephemeral-secret-' + tmp_path.name
    key_id = 'test-k1'
    expires_at = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')
    conn_signed = C.Connector(_cfg(
        tmp_path / 'signed',
        {'readonly-version': _ro(), 'administrator': _admin()},
        consentAssertionKeys={key_id: test_secret},
    ))

    def _sign_call(msg, kid=key_id, sec=test_secret, exp=expires_at):
        payload = {
            'softwareId': msg.get('softwareId'),
            'softwareVersion': msg.get('softwareVersion'),
            'capability': msg.get('capability'),
            'arguments': msg.get('arguments') if msg.get('arguments') is not None else {},
            'idempotencyKey': msg.get('idempotencyKey'),
            'profile': msg.get('profile'),
            'runId': msg.get('runId'),
            'holder': msg.get('holder'),
        }
        req_sha = C.canonical_sha256(payload)
        sig_in = '\n'.join([
            C.CONSENT_ASSERTION_SCHEME, 'call', kid,
            str(payload['softwareId']), str(payload['capability']), str(payload['profile']),
            req_sha, exp,
        ]).encode('utf-8')
        mac = hmac.new(sec.encode('utf-8'), sig_in, hashlib.sha256).hexdigest()
        return {
            'scheme': C.CONSENT_ASSERTION_SCHEME,
            'keyId': kid,
            'expiresAt': exp,
            'requestSha256': req_sha,
            'mac': mac,
        }

    signed_msg = _call(profile='administrator')
    signed_msg['consentAssertion'] = _sign_call(signed_msg)
    resp_pass = conn_signed.handle(signed_msg)
    assert resp_pass['ok'] is False
    assert resp_pass['error']['code'] == 'SOFTWARE_NOT_INSTALLED', resp_pass

    # Tampered arguments, expired timestamp, unknown keyId, wrong mac -> CONSENT_REQUIRED
    tampered = dict(signed_msg, arguments={'flag': '--help'})
    assert conn_signed.handle(tampered)['error']['code'] == 'CONSENT_REQUIRED'
    past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')
    expired_msg = _call(profile='administrator')
    expired_msg['consentAssertion'] = _sign_call(expired_msg, exp=past)
    assert conn_signed.handle(expired_msg)['error']['code'] == 'CONSENT_REQUIRED'
    unknown_key_msg = _call(profile='administrator')
    unknown_key_msg['consentAssertion'] = _sign_call(unknown_key_msg, kid='unknown')
    assert conn_signed.handle(unknown_key_msg)['error']['code'] == 'CONSENT_REQUIRED'
    bad_mac_msg = _call(profile='administrator')
    bad_a = _sign_call(bad_mac_msg)
    bad_a['mac'] = '0' * 64
    bad_mac_msg['consentAssertion'] = bad_a
    assert conn_signed.handle(bad_mac_msg)['error']['code'] == 'CONSENT_REQUIRED'

    # auto capability (readonly-version) remains unaffected with no consentAssertion
    resp_auto = conn_signed.handle(_call(profile='readonly-version'))
    assert resp_auto['ok'] is False
    assert resp_auto['error']['code'] == 'SOFTWARE_NOT_INSTALLED', resp_auto


def test_session_direct_validation_open_status_close(tmp_path):
    conn = C.Connector(_cfg(tmp_path / 'sess', {'readonly-version': _ro(), 'administrator': _admin()}))

    # status / close with bad profile MUST fail before early return
    for op in ('status', 'close'):
        with pytest.raises(C.Refuse) as exc:
            conn.session({
                'schema': 'ai-software-session/v1',
                'operation': op,
                'softwareId': 'nmap',
                'sessionKey': 'k1',
                'timeoutSeconds': 10,
                'profile': 'no-such-profile',
            })
        assert exc.value.code == 'PROFILE_NOT_DECLARED'

    # open without profile fails with PROFILE_NOT_DECLARED (NOT INVALID_REQUEST in check_envelope)
    open_no_prof = {
        'schema': 'ai-software-session/v1',
        'operation': 'open',
        'softwareId': 'nmap',
        'sessionKey': 'k1',
        'timeoutSeconds': 10,
    }
    assert conn.check_envelope(open_no_prof) is open_no_prof
    with pytest.raises(C.Refuse) as exc2:
        conn.session(open_no_prof)
    assert exc2.value.code == 'PROFILE_NOT_DECLARED'

    # open with administrator (confirm-call) rejects bare consented=True and arbitrary consentToken
    for bad in ({'consented': 1}, {'consented': True}, {'consentToken': 'fake-nonempty-token'}):
        msg = {
            'schema': 'ai-software-session/v1',
            'operation': 'open',
            'softwareId': 'nmap',
            'sessionKey': 'k1',
            'timeoutSeconds': 10,
            'profile': 'administrator',
        }
        msg.update(bad)
        with pytest.raises(C.Refuse) as exc3:
            conn.session(msg)
        assert exc3.value.code == 'CONSENT_REQUIRED', bad

    # Valid session HMAC assertion passes consent gate and reaches pilot/body check (not CONSENT_REQUIRED)
    sec = 'sess-ephemeral-' + tmp_path.name
    exp = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')
    conn_s = C.Connector(_cfg(
        tmp_path / 'sess_signed',
        {'readonly-version': _ro(), 'administrator': _admin()},
        consentAssertionKeys={'k-sess': sec},
    ))
    open_msg = {
        'schema': 'ai-software-session/v1',
        'operation': 'open',
        'softwareId': 'nmap',
        'sessionKey': 'k1',
        'timeoutSeconds': 10,
        'profile': 'administrator',
    }
    s_payload = {
        'operation': 'open',
        'sessionKey': 'k1',
        'softwareId': 'nmap',
        'softwareVersion': None,
        'profile': 'administrator',
        'runId': None,
        'holder': None,
    }
    s_sha = C.canonical_sha256(s_payload)
    s_sig = '\n'.join([
        C.CONSENT_ASSERTION_SCHEME, 'session', 'k-sess',
        'open', 'k1', 'nmap', 'administrator', s_sha, exp,
    ]).encode('utf-8')
    open_msg['consentAssertion'] = {
        'scheme': C.CONSENT_ASSERTION_SCHEME,
        'keyId': 'k-sess',
        'expiresAt': exp,
        'requestSha256': s_sha,
        'mac': hmac.new(sec.encode('utf-8'), s_sig, hashlib.sha256).hexdigest(),
    }
    resp_sess = conn_s.session(open_msg)
    assert resp_sess['ok'] is False, resp_sess
    assert resp_sess['state'] == 'NOT_INSTALLED', resp_sess
    assert resp_sess['error']['code'] == 'SOFTWARE_NOT_INSTALLED', resp_sess

    # Tampered sessionKey or wrong mac -> CONSENT_REQUIRED
    tampered_s = dict(open_msg, sessionKey='k2')
    with pytest.raises(C.Refuse) as exc5:
        conn_s.session(tampered_s)
    assert exc5.value.code == 'CONSENT_REQUIRED'
    bad_s_assert = dict(open_msg['consentAssertion'], mac='f' * 64)
    with pytest.raises(C.Refuse) as exc6:
        conn_s.session(dict(open_msg, consentAssertion=bad_s_assert))
    assert exc6.value.code == 'CONSENT_REQUIRED'


def test_native_mcp_attest_rejects_bad_profile_before_origin_check(tmp_path):
    conn = C.Connector(_cfg(tmp_path / 'mcp', {'readonly-version': _ro()}))
    fake_rel = SimpleNamespace(
        software_id='fake-mcp',
        frozen=True,
        manifest={'transport': {'protocol': 'mcp-streamable-http', 'endpoint': 'http://127.0.0.1:9999/mcp'}, 'capabilities': []},
        snapshot={'runtime': {'tools': []}},
        snapshot_capability=lambda _name: {'frozen': True},
        capability=lambda _name: {
            'name': 'ping',
            'permissionRequests': {'filesystem': 'none', 'network': 'loopback', 'process': 'self', 'credentials': 'none'},
            'sideEffects': 'none',
            'consent': 'auto',
        },
    )
    decl = {'operations': {'ping': {'capability': 'ping', 'credentials': ['none']}}}
    for bad_msg in ({'arguments': {}}, {'arguments': {}, 'profile': 'ghost'}):
        with pytest.raises(C.Refuse) as exc:
            conn.attest(fake_rel, 'ping', decl, bad_msg)
        assert exc.value.code == 'PROFILE_NOT_DECLARED'


def test_check_profile_checks_side_effects_and_credentials_axes(tmp_path):
    conn = C.Connector(_cfg(tmp_path / 'axes', {'ro': _ro()}))
    fake_rel = SimpleNamespace(software_id='demo')
    with pytest.raises(C.Refuse) as exc:
        conn.check_profile(fake_rel, {'filesystem': 'none', 'network': 'none', 'process': 'self', 'credentials': ['none'], 'sideEffects': 'local-write'}, {'profile': 'ro'})
    assert exc.value.code == 'PROFILE_NOT_DECLARED'
    with pytest.raises(C.Refuse) as exc2:
        conn.check_profile(fake_rel, {'filesystem': 'none', 'network': 'none', 'process': 'self', 'credentials': ['reference:tok'], 'sideEffects': 'none'}, {'profile': 'ro'})
    assert exc2.value.code == 'PROFILE_NOT_DECLARED'


def test_consent_assertion_keys_env_connector_and_gateway(tmp_path, monkeypatch):
    env_name = 'AI_TEST_CONSENT_KEY_ENV_1'
    env_secret = 'ephemeral-env-secret-' + tmp_path.name
    exp = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')

    def _sign_call(msg, kid, sec, expires_at):
        payload = {
            'softwareId': msg.get('softwareId'),
            'softwareVersion': msg.get('softwareVersion'),
            'capability': msg.get('capability'),
            'arguments': msg.get('arguments') if msg.get('arguments') is not None else {},
            'idempotencyKey': msg.get('idempotencyKey'),
            'profile': msg.get('profile'),
            'runId': msg.get('runId'),
            'holder': msg.get('holder'),
        }
        req_sha = C.canonical_sha256(payload)
        sig_in = '\n'.join([
            C.CONSENT_ASSERTION_SCHEME, 'call', kid,
            str(payload['softwareId']), str(payload['capability']), str(payload['profile']),
            req_sha, expires_at,
        ]).encode('utf-8')
        mac = hmac.new(sec.encode('utf-8'), sig_in, hashlib.sha256).hexdigest()
        return {
            'scheme': C.CONSENT_ASSERTION_SCHEME,
            'keyId': kid,
            'expiresAt': expires_at,
            'requestSha256': req_sha,
            'mac': mac,
        }

    # Connector: missing env var -> CONSENT_REQUIRED (fail-closed)
    monkeypatch.delenv(env_name, raising=False)
    conn_env = C.Connector(_cfg(
        tmp_path / 'env_conn',
        {'readonly-version': _ro(), 'administrator': _admin()},
        consentAssertionKeysEnv={'k-env': env_name},
        consentAssertionKeys={'k-env': 'stale-fallback-secret'},
    ))
    msg = _call(profile='administrator')
    msg['consentAssertion'] = _sign_call(msg, 'k-env', env_secret, exp)
    resp_miss = conn_env.handle(msg)
    assert resp_miss['ok'] is False and resp_miss['error']['code'] == 'CONSENT_REQUIRED'

    # Connector: empty env var -> does not match env_secret (CONSENT_REQUIRED)
    monkeypatch.setenv(env_name, '')
    resp_empty = conn_env.handle(msg)
    assert resp_empty['ok'] is False and resp_empty['error']['code'] == 'CONSENT_REQUIRED'

    # Connector: valid env var takes precedence over consentAssertionKeys -> passes consent gate
    monkeypatch.setenv(env_name, env_secret)
    resp_ok = conn_env.handle(msg)
    assert resp_ok['ok'] is False and resp_ok['error']['code'] == 'SOFTWARE_NOT_INSTALLED', resp_ok

    # Gateway: parity check with consentAssertionKeysEnv
    gw_path = REPO / 'software' / '_gateway' / 'gateway.py'
    spec = importlib.util.spec_from_file_location('sw_gateway_env_test', str(gw_path))
    gw_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw_mod)

    gw_cfg = {'consentAssertionKeysEnv': {'k-env': env_name}}
    gw_mod._verify_gateway_consent_assertion(msg, gw_cfg, 'nmap', 'version')

    monkeypatch.delenv(env_name, raising=False)
    with pytest.raises(gw_mod.Reply) as exc_miss:
        gw_mod._verify_gateway_consent_assertion(msg, gw_cfg, 'nmap', 'version')
    assert exc_miss.value.code == 'CONSENT_REQUIRED'

    monkeypatch.setenv(env_name, '')
    with pytest.raises(gw_mod.Reply) as exc_empty:
        gw_mod._verify_gateway_consent_assertion(msg, gw_cfg, 'nmap', 'version')
    assert exc_empty.value.code == 'CONSENT_REQUIRED'

    monkeypatch.setenv(env_name, env_secret)
    gw_bad = dict(msg, arguments={'tampered': True})
    with pytest.raises(gw_mod.Reply) as exc_tamp:
        gw_mod._verify_gateway_consent_assertion(gw_bad, gw_cfg, 'nmap', 'version')
    assert exc_tamp.value.code == 'CONSENT_REQUIRED'
