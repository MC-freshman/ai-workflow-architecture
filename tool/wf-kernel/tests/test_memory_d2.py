# -*- coding: utf-8 -*-
"""Map 103 PD.2 (#113 + E113-1..4) isolated unit tests: T16..T37."""

from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest import mock

import pytest

REPO = Path(__file__).resolve().parents[3]
KERNEL_PATH = REPO / 'tool' / 'wf-kernel' / 'kernel.py'
BRIDGE_PATH = REPO / 'tool' / 'environment-bridge' / 'bridge.py'


def _load_kernel_module():
    spec = importlib.util.spec_from_file_location('wf_kernel_d2_test', str(KERNEL_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


K = _load_kernel_module()
K._prepare_state()
NOW = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)
NOW_TS = '2026-12-24T12:00:00Z'


def _sha(data_bytes):
    return hashlib.sha256(data_bytes).hexdigest()


def _init_memory_root(tmp_path):
    mroot = tmp_path / 'mem'
    (mroot / 'wiki').mkdir(parents=True)
    (mroot / 'notes' / 'architecture').mkdir(parents=True)
    global_b = b'# Global\n'
    note_b = (
        b'---\nkind: rule\nstatus: confirmed\n'
        b'evidence_ref: <workspace-root>\\versions\\legacy.md\n'
        b'updated_at: 2026-12-02T18:22:45+0800\n---\n# Legacy\n'
    )
    wiki_b = (
        b'---\nkind: fact\nstatus: confirmed\n'
        b'evidence_ref: <workspace-root>\\share\\memory\\global.md\n'
        b'updated_at: 2026-12-02\n---\n# Arch\n\n'
        b'- [Legacy](../notes/architecture/share-state.md)\n'
    )
    (mroot / 'global.md').write_bytes(global_b)
    (mroot / 'notes' / 'architecture' / 'share-state.md').write_bytes(note_b)
    (mroot / 'wiki' / 'architecture.md').write_bytes(wiki_b)
    idx = {
        'schema': 'ai-shared-memory/v1',
        'updatedAt': '2026-12-02T18:23:22+0800',
        'root': '<workspace-root>\\share\\memory',
        'rules': {
            'writeKinds': ['rule', 'plan', 'trap', 'fact'],
            'evidenceRefRequired': True,
            'forbidden': list(K.BUILTIN_FORBIDDEN),
        },
        'pages': [
            {'path': 'global.md', 'sha256': _sha(global_b), 'updatedAt': '2026-12-02T18:22:03+0800', 'links': []},
            {
                'path': 'wiki/architecture.md',
                'sha256': _sha(wiki_b),
                'updatedAt': '2026-12-02T18:23:06+0800',
                'links': ['../notes/architecture/share-state.md'],
            },
            {
                'path': 'notes/architecture/share-state.md',
                'sha256': _sha(note_b),
                'updatedAt': '2026-12-02T18:22:45+0800',
                'links': [],
            },
        ],
    }
    (mroot / 'index.json').write_bytes((json.dumps(idx, ensure_ascii=False, indent=1) + '\n').encode('utf-8'))
    return mroot


def _snapshot(root):
    snap = {}
    for p in sorted(Path(root).rglob('*'), key=lambda x: x.as_posix()):
        if p.is_file():
            snap[p.relative_to(root).as_posix()] = p.read_bytes()
    return snap


def _make_candidate(mroot, cid='mc-20261224110000-00000001', status='proposed', evidence=None, last_seen=NOW_TS,
                    promotion=None, approver=None, decided_at=None, reason=None, err_code='GATE_FAILED',
                    wf_id='se-pipeline', stage_id='s1', had_repair=False):
    doc = {
        'schema': K.CANDIDATE_SCHEMA,
        'candidateId': cid,
        'signalKind': 'run_failed',
        'sourceEnd': 'doubao',
        'runId': 'kernel-test0001',
        'hadRepair': had_repair,
        'maxAttempt': 2 if had_repair else 1,
        'evidenceFile': evidence,
        'summarySha256': '',
        'signature': {
            'signalKind': 'run_failed',
            'errorCode': err_code,
            'workflowId': wf_id,
            'stageId': stage_id,
            'hadRepair': had_repair,
        },
        'occurrences': 1,
        'firstSeen': last_seen,
        'lastSeen': last_seen,
        'status': status,
        'approver': approver,
        'decidedAt': decided_at,
        'promotion': promotion,
        'reason': reason,
        'evalTags': [],
        'proposalCategory': 'trap',
    }
    doc['summarySha256'] = K._mem_compute_summary_sha256(doc)
    cpath = mroot / 'dreaming' / 'candidates' / (cid + '.json')
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_bytes(K._mem_serialize_json_lf(K._mem_ordered_candidate(doc)))
    return cid, cpath, doc


def _read_decisions(mroot):
    p = mroot / 'dreaming' / 'decisions.jsonl'
    if not p.is_file():
        return []
    raw = p.read_bytes()
    assert not raw.startswith(b'\xef\xbb\xbf')
    assert b'\r' not in raw
    assert raw.endswith(b'\n')
    return [json.loads(line) for line in raw.decode('utf-8').splitlines()]


class _FakeTTY(io.StringIO):
    def isatty(self):
        return True


def _run_action(action, args, monkeypatch, confirm_text=None, repo_root=None, now_dt=NOW, capsys=None):
    monkeypatch.setattr(sys, 'stdin', _FakeTTY())
    if confirm_text is None:
        confirm_text = args.candidate_id[-8:]
    monkeypatch.setattr('builtins.input', lambda _prompt: confirm_text)
    rc = K._mem_run_manual_action(action, args, now_dt=now_dt, repo_root=repo_root)
    if capsys is not None:
        out = capsys.readouterr().out.strip()
        return rc, (json.loads(out) if out else None)
    return rc


def _approve_args(mroot, cid, body_file, kind='trap', topic='architecture', title='Avoid bad state', slug='avoid-bad-state'):
    return SimpleNamespace(
        candidate_id=cid,
        kind=kind,
        topic=topic,
        title=title,
        body_file=str(body_file),
        slug=slug,
        memory_root=str(mroot),
    )


def _reject_args(mroot, cid, reason=None):
    return SimpleNamespace(candidate_id=cid, reason=reason, memory_root=str(mroot))


def _withdraw_args(mroot, cid, reason='superseded by new check'):
    return SimpleNamespace(candidate_id=cid, reason=reason, memory_root=str(mroot))


def test_t16_approve_non_tty_rejected_required_gate_missing_zero_bytes_changed(tmp_path):
    mroot = _init_memory_root(tmp_path)
    old_ts = (NOW - timedelta(days=20)).strftime('%Y-%m-%dT%H:%M:%SZ')
    _make_candidate(mroot, cid='mc-20261201000000-aaaaaaaa', last_seen=old_ts)
    cid, _, _ = _make_candidate(mroot, cid='mc-20261224110000-bbbbbbbb')
    body = tmp_path / 'draft.md'
    body.write_text('Check gate inputs before submit.\n', encoding='utf-8')
    before = _snapshot(mroot)
    proc = subprocess.run(
        [
            sys.executable, '-B', str(KERNEL_PATH), 'memory-approve',
            '--candidate-id', cid, '--kind', 'trap', '--topic', 'architecture',
            '--title', 'Non TTY test', '--body-file', str(body), '--memory-root', str(mroot),
        ],
        input=cid + '\n',
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'),
    )
    assert proc.returncode == 2
    payload = json.loads(proc.stdout.strip())
    assert payload['code'] == 'REQUIRED_GATE_MISSING'
    assert _snapshot(mroot) == before
    assert not (mroot / '.memory.lock').exists()


def test_t17_approve_wrong_or_empty_confirmation_rejected(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    cid, cpath, _ = _make_candidate(mroot)
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    for bad in ('', 'y', '00000000'):
        with pytest.raises(K.ps.Reject) as exc:
            _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, confirm_text=bad, repo_root=tmp_path)
        assert exc.value.code == 'REQUIRED_GATE_MISSING'
    assert json.loads(cpath.read_text(encoding='utf-8'))['status'] == 'proposed'
    assert _read_decisions(mroot) == []


def test_t18_approve_success_card_wiki_index_ok_and_memory_check_ok(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    cid, cpath, _ = _make_candidate(mroot)
    body = tmp_path / 'draft.md'
    body.write_bytes(b'First line\r\nSecond line\n')
    rc, resp = _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, confirm_text=cid[-8:], repo_root=tmp_path, capsys=capsys)
    assert rc == 0
    assert resp == {
        'command': 'memory-approve',
        'ok': True,
        'candidateId': cid,
        'status': 'promoted',
        'cardPath': 'notes/architecture/avoid-bad-state.md',
        'wikiPath': 'wiki/architecture.md',
    }
    card_bytes = (mroot / 'notes' / 'architecture' / 'avoid-bad-state.md').read_bytes()
    assert not card_bytes.startswith(b'\xef\xbb\xbf') and b'\r' not in card_bytes and card_bytes.endswith(b'\n')
    fm_lines = card_bytes.decode('utf-8').splitlines()[1:8]
    assert [ln.split(': ', 1)[0] for ln in fm_lines] == [
        'kind', 'status', 'evidence_ref', 'updated_at', 'candidate_id', 'source_run_id', 'source_end'
    ]
    assert 'kind: trap' in fm_lines and 'status: confirmed' in fm_lines
    assert f'evidence_ref: share/memory/dreaming/candidates/{cid}.json' in fm_lines
    wiki_bytes = (mroot / 'wiki' / 'architecture.md').read_bytes()
    assert b'- [Avoid bad state](../notes/architecture/avoid-bad-state.md)\n' in wiki_bytes
    idx_bytes = (mroot / 'index.json').read_bytes()
    assert not idx_bytes.startswith(b'\xef\xbb\xbf') and b'\r' not in idx_bytes and idx_bytes.endswith(b'\n')
    idx = json.loads(idx_bytes.decode('utf-8'))
    assert list(idx.keys()) == ['schema', 'updatedAt', 'root', 'rules', 'pages']
    assert idx['root'] == '<workspace-root>\\share\\memory'
    assert [p['path'] for p in idx['pages']] == [
        'global.md', 'wiki/architecture.md', 'notes/architecture/share-state.md', 'notes/architecture/avoid-bad-state.md'
    ]
    assert idx['pages'][3]['sha256'] == _sha(card_bytes)
    assert idx['pages'][1]['sha256'] == _sha(wiki_bytes)
    assert '../notes/architecture/avoid-bad-state.md' in idx['pages'][1]['links']
    assert K._check_memory_index(mroot)['status'] == 'OK'
    decs = _read_decisions(mroot)
    assert len(decs) == 1 and decs[0]['action'] == 'approve' and decs[0]['approver'] == 'tty-human' and decs[0]['reason'] is None
    assert json.loads(cpath.read_text(encoding='utf-8'))['status'] == 'promoted'


def test_t19_approve_kind_topic_slug_constraints(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    cid, _, _ = _make_candidate(mroot)
    body = tmp_path / 'draft.md'
    body.write_text('Valid body.\n', encoding='utf-8')
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body, kind='plan'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INVALID_REQUEST'
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body, topic='missing-topic'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INVALID_REQUEST'
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body, slug='share-state'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INVALID_REQUEST'
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body, slug='BAD_SLUG'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INVALID_REQUEST'


def test_t20_approve_body_forbidden_or_path_ban_rolls_back_no_decision(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    cid, cpath, _ = _make_candidate(mroot)
    for bad_text in ('never leak secret values\n', 'read C:\\foo\\bar\n', 'check workbuddy/runtime/runs\n'):
        body = tmp_path / 'bad.md'
        body.write_text(bad_text, encoding='utf-8')
        with pytest.raises(K.ps.Reject) as exc:
            _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, repo_root=tmp_path)
        assert exc.value.code == 'INPUT_MISMATCH'
    assert json.loads(cpath.read_text(encoding='utf-8'))['status'] == 'proposed'
    assert _read_decisions(mroot) == []
    assert not (mroot / 'notes' / 'architecture' / 'avoid-bad-state.md').exists()


def test_t21_body_file_outside_repo_allowed_scanned_and_path_not_persisted(tmp_path, monkeypatch, capsys):
    repo_sim = tmp_path / 'repo_sim'
    repo_sim.mkdir()
    mroot = _init_memory_root(tmp_path / 'mem_holder')
    cid, cpath, _ = _make_candidate(mroot)
    outside = tmp_path / 'external_dir'
    outside.mkdir()
    body = outside / 'my-outside-draft.md'
    body.write_text('Keep contracts deterministic.\n', encoding='utf-8')
    rc, _ = _run_action('approve', _approve_args(mroot, cid, body, slug='outside-ok'), monkeypatch, repo_root=repo_sim, capsys=capsys)
    assert rc == 0
    for f in (cpath, mroot / 'index.json', mroot / 'notes' / 'architecture' / 'outside-ok.md', mroot / 'dreaming' / 'decisions.jsonl'):
        assert 'my-outside-draft' not in f.read_text(encoding='utf-8')


def test_t22_approve_non_proposed_rejected_revision_conflict(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    prom = {'kind': 'rule', 'topic': 'architecture', 'cardPath': 'notes/architecture/promo-x.md', 'wikiPath': 'wiki/architecture.md'}
    cases = [
        ('mc-20261224110000-00000011', 'stale', None, NOW_TS, 'evidence-missing-or-hash-mismatch', None),
        ('mc-20261224110000-00000012', 'promoted', 'tty-human', NOW_TS, None, prom),
        ('mc-20261224110000-00000013', 'rejected', 'tty-human', NOW_TS, 'no', None),
        ('mc-20261224110000-00000014', 'expired', None, NOW_TS, 'ttl-expired', None),
        ('mc-20261224110000-00000015', 'withdrawn', 'tty-human', NOW_TS, 'old', None),
    ]
    for cid, st, app, dat, rsn, pr in cases:
        _make_candidate(mroot, cid=cid, status=st, approver=app, decided_at=dat, reason=rsn, promotion=pr)
        with pytest.raises(K.ps.Reject) as exc:
            _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, repo_root=tmp_path)
        assert exc.value.code == 'REVISION_CONFLICT'


def test_t23_approve_stale_evidence_commits_mark_stale_then_fails_no_retry(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    ev_file = tmp_path / 'docs' / 'ev.txt'
    ev_file.parent.mkdir(parents=True)
    ev_file.write_bytes(b'original')
    ev = {'path': 'docs/ev.txt', 'sha256': _sha(b'original')}
    cid, cpath, _ = _make_candidate(mroot, evidence=ev)
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    ev_file.write_bytes(b'tampered')
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INTEGRITY_MISMATCH'
    assert json.loads(cpath.read_text(encoding='utf-8'))['status'] == 'stale'
    decs = _read_decisions(mroot)
    assert len(decs) == 1 and decs[0]['action'] == 'mark_stale' and decs[0]['reason'] == 'evidence-missing-or-hash-mismatch'
    # Restore evidence; retry must still fail with REVISION_CONFLICT.
    ev_file.write_bytes(b'original')
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'REVISION_CONFLICT'
    assert json.loads(cpath.read_text(encoding='utf-8'))['status'] == 'stale'


def test_t24_approve_null_evidence_never_reads_runtime_never_stale(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    cid, _, _ = _make_candidate(mroot, evidence=None)
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    real_read_bytes = Path.read_bytes

    def guarded_read(self):
        assert 'runtime' not in [s.lower() for s in self.parts]
        return real_read_bytes(self)

    monkeypatch.setattr(Path, 'read_bytes', guarded_read)
    rc, resp = _run_action('approve', _approve_args(mroot, cid, body, slug='null-ev'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0 and resp['status'] == 'promoted'


def test_t25_preflight_dirty_index_refuses_write_integrity_mismatch(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    cid, _, _ = _make_candidate(mroot)
    (mroot / 'global.md').write_bytes(b'# Tampered\n')
    before = _snapshot(mroot)
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INTEGRITY_MISMATCH'
    assert _snapshot(mroot) == before


def test_t26_crash_midway_restores_replaced_files_and_cleans_lock(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    old_ts = (NOW - timedelta(days=20)).strftime('%Y-%m-%dT%H:%M:%SZ')
    old_cid, old_path, _ = _make_candidate(mroot, cid='mc-20261201000000-11111111', last_seen=old_ts)
    cid, cpath, _ = _make_candidate(mroot, cid='mc-20261224110000-22222222')
    wiki_orig = (mroot / 'wiki' / 'architecture.md').read_bytes()
    idx_orig = (mroot / 'index.json').read_bytes()
    cand_orig = cpath.read_bytes()
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')

    real_write = K._mem_write_bytes_atomic
    calls = {'n': 0}

    def boom_on_third(memory_root, target, data):
        if Path(target).name == 'index.json':
            calls['n'] += 1
            raise RuntimeError('simulated crash')
        return real_write(memory_root, target, data)

    monkeypatch.setattr(K, '_mem_write_bytes_atomic', boom_on_third)
    with pytest.raises(RuntimeError, match='simulated crash'):
        _run_action('approve', _approve_args(mroot, cid, body, slug='crash-card'), monkeypatch, repo_root=tmp_path)
    assert not (mroot / 'notes' / 'architecture' / 'crash-card.md').exists()
    assert (mroot / 'wiki' / 'architecture.md').read_bytes() == wiki_orig
    assert (mroot / 'index.json').read_bytes() == idx_orig
    assert cpath.read_bytes() == cand_orig
    assert not (mroot / '.memory.lock').exists()
    # Phase A expiry MUST survive Phase B crash.
    assert json.loads(old_path.read_text(encoding='utf-8'))['status'] == 'expired'
    decs = _read_decisions(mroot)
    assert len(decs) == 1 and decs[0]['candidateId'] == old_cid and decs[0]['action'] == 'expire'


def test_t27_reject_maps_status_writes_decision_scans_reason(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    # Missing evidenceFile must NOT trigger mark_stale on reject (E113-1).
    ev_missing = {'path': 'docs/gone.txt', 'sha256': '0' * 64}
    cid1, c1p, _ = _make_candidate(mroot, cid='mc-20261224110000-00000021', evidence=ev_missing)
    cid2, c2p, _ = _make_candidate(
        mroot, cid='mc-20261224110000-00000022', status='stale', decided_at=NOW_TS, reason='evidence-missing-or-hash-mismatch'
    )
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('reject', _reject_args(mroot, cid1, reason='contains token bad'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INPUT_MISMATCH'
    assert json.loads(c1p.read_text(encoding='utf-8'))['status'] == 'proposed'
    rc, r1 = _run_action('reject', _reject_args(mroot, cid1, reason='not actionable'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0 and r1['status'] == 'rejected'
    rc, r2 = _run_action('reject', _reject_args(mroot, cid2, reason=None), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0 and r2['status'] == 'rejected'
    assert json.loads(c2p.read_text(encoding='utf-8'))['status'] == 'rejected'
    decs = _read_decisions(mroot)
    assert [(d['action'], d['fromStatus'], d['toStatus'], d['priorPromotion']) for d in decs] == [
        ('reject', 'proposed', 'rejected', None),
        ('reject', 'stale', 'rejected', None),
    ]


def test_t28_withdraw_proposed_or_stale_sets_withdrawn(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    ev_missing = {'path': 'docs/gone.txt', 'sha256': '1' * 64}
    cid1, c1p, _ = _make_candidate(mroot, cid='mc-20261224110000-00000031', evidence=ev_missing)
    cid2, c2p, _ = _make_candidate(
        mroot, cid='mc-20261224110000-00000032', status='stale', decided_at=NOW_TS, reason='evidence-missing-or-hash-mismatch'
    )
    rc, r1 = _run_action('withdraw', _withdraw_args(mroot, cid1, reason='withdrawn proposal'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0 and r1 == {'command': 'memory-withdraw', 'ok': True, 'candidateId': cid1, 'status': 'withdrawn'}
    rc, r2 = _run_action('withdraw', _withdraw_args(mroot, cid2, reason='stale withdrawn'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0 and r2['status'] == 'withdrawn'
    assert json.loads(c1p.read_text(encoding='utf-8'))['status'] == 'withdrawn'
    assert json.loads(c2p.read_text(encoding='utf-8'))['status'] == 'withdrawn'


def test_t29_withdraw_promoted_card_unconfirmed_reason_updated_index_keeps_wiki_link(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    cid, cpath, _ = _make_candidate(mroot, cid='mc-20261224110000-00000041')
    body = tmp_path / 'draft.md'
    body.write_text('Original approved guidance.\n', encoding='utf-8')
    rc, _ = _run_action('approve', _approve_args(mroot, cid, body, slug='promo-card'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0
    wiki_before = (mroot / 'wiki' / 'architecture.md').read_bytes()
    orig_prom = json.loads(cpath.read_text(encoding='utf-8'))['promotion']

    rc, resp = _run_action(
        'withdraw', _withdraw_args(mroot, cid, reason='replaced by newer workflow'),
        monkeypatch, repo_root=tmp_path, now_dt=NOW + timedelta(hours=1), capsys=capsys
    )
    assert rc == 0 and resp == {
        'command': 'memory-withdraw', 'ok': True, 'candidateId': cid,
        'status': 'withdrawn', 'cardPath': 'notes/architecture/promo-card.md',
    }
    card_bytes = (mroot / 'notes' / 'architecture' / 'promo-card.md').read_bytes()
    card_txt = card_bytes.decode('utf-8')
    assert 'status: unconfirmed\n' in card_txt
    assert '\n## 撤回原因\n\nreplaced by newer workflow\n' in card_txt
    assert (mroot / 'wiki' / 'architecture.md').read_bytes() == wiki_before
    cand_after = json.loads(cpath.read_text(encoding='utf-8'))
    assert cand_after['status'] == 'withdrawn' and cand_after['promotion'] == orig_prom
    idx = json.loads((mroot / 'index.json').read_text(encoding='utf-8'))
    card_pg = [p for p in idx['pages'] if p['path'] == 'notes/architecture/promo-card.md'][0]
    assert card_pg['sha256'] == _sha(card_bytes)
    assert K._check_memory_index(mroot)['status'] == 'OK'
    decs = _read_decisions(mroot)
    assert decs[-1]['action'] == 'withdraw' and decs[-1]['priorPromotion'] == orig_prom


def test_t30_withdraw_card_candidate_id_mismatch_fail_closed(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    cid, _, _ = _make_candidate(mroot, cid='mc-20261224110000-00000051')
    body = tmp_path / 'draft.md'
    body.write_text('Guidance.\n', encoding='utf-8')
    rc, _ = _run_action('approve', _approve_args(mroot, cid, body, slug='mismatch-card'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0
    card_path = mroot / 'notes' / 'architecture' / 'mismatch-card.md'
    tampered = card_path.read_text(encoding='utf-8').replace(cid, 'mc-20261224110000-99999999').encode('utf-8')
    card_path.write_bytes(tampered)
    # Re-sync index so preflight passes and Step 2 card candidate_id check triggers.
    idx = json.loads((mroot / 'index.json').read_text(encoding='utf-8'))
    for pg in idx['pages']:
        if pg['path'] == 'notes/architecture/mismatch-card.md':
            pg['sha256'] = _sha(tampered)
    (mroot / 'index.json').write_bytes(K._mem_serialize_json_lf(idx))
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('withdraw', _withdraw_args(mroot, cid, reason='attempt mismatch'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INTEGRITY_MISMATCH'
    assert card_path.read_bytes() == tampered


def test_t31_decisions_jsonl_schema_append_only_no_line_on_failed_ops(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    cid, _, _ = _make_candidate(mroot)
    dpath = mroot / 'dreaming' / 'decisions.jsonl'
    dpath.parent.mkdir(parents=True, exist_ok=True)
    dpath.write_bytes(b'{"broken": true\n')
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('reject', _reject_args(mroot, cid, reason='nope'), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INTEGRITY_MISMATCH'


def test_t32_memory_commands_unreachable_via_bridge_or_run_context():
    bridge_txt = BRIDGE_PATH.read_text(encoding='utf-8')
    for verb in ('memory-approve', 'memory-reject', 'memory-withdraw', 'memory-capture'):
        assert verb not in bridge_txt
    proc = subprocess.run(
        [sys.executable, '-B', str(KERNEL_PATH), '--help'],
        capture_output=True, text=True, encoding='utf-8',
        env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'),
    )
    assert proc.returncode == 0
    assert 'memory-approve' in proc.stdout and 'memory-reject' in proc.stdout and 'memory-withdraw' in proc.stdout
    assert 'memory-capture' not in proc.stdout


def test_t33_writes_contained_in_share_memory_and_zero_write_to_agent_tool(tmp_path, monkeypatch, capsys):
    mroot = _init_memory_root(tmp_path)
    cid, _, _ = _make_candidate(mroot)
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    real_replace = os.replace
    real_sub = subprocess.run

    def checked_replace(src, dst):
        d = Path(dst).resolve()
        d.relative_to(mroot.resolve())
        return real_replace(src, dst)

    def forbid_update_sub(*a, **kw):
        cmd_s = str(a[0]) if a else ''
        for bad in ('update_agent', 'update_skill', 'update_team', '--confirm-destructive'):
            assert bad not in cmd_s
        return real_sub(*a, **kw)

    monkeypatch.setattr(os, 'replace', checked_replace)
    monkeypatch.setattr(subprocess, 'run', forbid_update_sub)
    rc, _ = _run_action('approve', _approve_args(mroot, cid, body, slug='contained-card'), monkeypatch, repo_root=tmp_path, capsys=capsys)
    assert rc == 0


def test_t34_lock_reclaims_only_dead_pid_aged_and_timeout_rejects_writer(tmp_path):
    mroot = _init_memory_root(tmp_path)
    lock_path = mroot / '.memory.lock'
    # Alive PID -> never reclaimed, timeout raises TIMEOUT.
    lock_path.write_text(str(os.getpid()), encoding='utf-8')
    old_t = time.time() - 120
    os.utime(str(lock_path), (old_t, old_t))
    with pytest.raises(K.ps.Reject) as exc:
        with K._memory_lock(mroot, tries=3, delay=0.01):
            pass
    assert exc.value.code == 'TIMEOUT'
    # Dead PID + aged >= 30s -> reclaimed via ps._acquire.
    lock_path.write_text('99999999', encoding='utf-8')
    os.utime(str(lock_path), (old_t, old_t))
    with K._memory_lock(mroot, tries=5, delay=0.01):
        assert lock_path.exists()
    assert not lock_path.exists()


def test_t35_memory_check_index_mismatch_status_string_unchanged(tmp_path):
    mroot = _init_memory_root(tmp_path)
    (mroot / 'global.md').write_bytes(b'# Mutated\n')
    proc = subprocess.run(
        [sys.executable, '-B', str(KERNEL_PATH), 'memory-check', '--memory-root', str(mroot)],
        capture_output=True, text=True, encoding='utf-8',
        env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'),
    )
    assert proc.returncode == 1
    out = json.loads(proc.stdout.strip())
    assert out['status'] == 'INDEX_MISMATCH' and out['ok'] is False


def test_t36_lazy_expire_committed_in_phase_a_survives_phase_b_rejection(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    old_ts = (NOW - timedelta(days=20)).strftime('%Y-%m-%dT%H:%M:%SZ')
    old_cid, old_path, _ = _make_candidate(mroot, cid='mc-20261201000000-aaaaaaaa', last_seen=old_ts)
    cid, cpath, _ = _make_candidate(mroot, cid='mc-20261224110000-bbbbbbbb')
    body = tmp_path / 'bad.md'
    body.write_text('leaks password here\n', encoding='utf-8')
    with pytest.raises(K.ps.Reject) as exc:
        _run_action('approve', _approve_args(mroot, cid, body), monkeypatch, repo_root=tmp_path)
    assert exc.value.code == 'INPUT_MISMATCH'
    assert json.loads(cpath.read_text(encoding='utf-8'))['status'] == 'proposed'
    assert json.loads(old_path.read_text(encoding='utf-8'))['status'] == 'expired'
    decs = _read_decisions(mroot)
    assert len(decs) == 1 and decs[0]['candidateId'] == old_cid and decs[0]['action'] == 'expire'


def test_t37_approve_title_link_metachar_rejected_phase0_zero_write(tmp_path, monkeypatch):
    mroot = _init_memory_root(tmp_path)
    old_ts = (NOW - timedelta(days=20)).strftime('%Y-%m-%dT%H:%M:%SZ')
    _make_candidate(mroot, cid='mc-20261201000000-aaaaaaaa', last_seen=old_ts)
    cid, _, _ = _make_candidate(mroot, cid='mc-20261224110000-bbbbbbbb')
    body = tmp_path / 'draft.md'
    body.write_text('Safe text.\n', encoding='utf-8')
    before = _snapshot(mroot)
    lock_called = {'n': 0}

    def forbid_lock(*_a, **_kw):
        lock_called['n'] += 1
        raise AssertionError('lock must not be acquired in Phase 0')

    monkeypatch.setattr(K, '_memory_lock', forbid_lock)
    for bad_title in ('a[b', 'a]b', 'a<b', 'a>b', 'a`b', 'line1\nline2'):
        with pytest.raises(K.ps.Reject) as exc:
            _run_action('approve', _approve_args(mroot, cid, body, title=bad_title), monkeypatch, repo_root=tmp_path)
        assert exc.value.code == 'INVALID_REQUEST'
    assert lock_called['n'] == 0
    assert _snapshot(mroot) == before
