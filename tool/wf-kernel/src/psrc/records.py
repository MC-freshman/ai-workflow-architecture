# -*- coding: utf-8 -*-

import json
from pathlib import Path

from . import core
from . import io_lock
from . import sqlite_store

def load(pid):
    return sqlite_store.db_read_project(pid, core.ROOT)

def _checkpoint_source(lock):
    """新 checkpoint 只写仓根相对路径；历史绝对路径在读取侧归一。"""
    try:
        return Path(lock).resolve().relative_to(core._REPO_ROOT.resolve()).as_posix()
    except (OSError, ValueError) as exc:
        raise core.Reject('MISSING_INPUT', 'checkpoint lock must be inside the workspace') from exc

def _resolve_source(source, actor=None):
    """把 checkpoint.source 归一到当前仓根：相对路径按当前根解析；旧绝对路径存在则按原位置；
    失效且带合法运行目录锚点时映射当前根，目标存在才采用，否则保留原值交由 handoff 报错。"""
    if not isinstance(source, str) or not source:
        raise core.Reject('MISSING_EXECUTOR', 'checkpoint source missing')
    path = Path(source)
    parts = source.replace('\\', '/').split('/')
    ends = core._legal_ends()
    if '..' in parts or (actor and any((p in ends and p != actor and (parts[i + 1] == 'runtime') for (i, p) in enumerate(parts[:-1])))):
        raise core.Reject('MISSING_EXECUTOR', 'checkpoint outside the selected platform')
    if not path.is_absolute():
        candidate = (core._REPO_ROOT / source).resolve()
        try:
            candidate.relative_to(core._REPO_ROOT.resolve())
        except ValueError as exc:
            raise core.Reject('MISSING_EXECUTOR', 'checkpoint outside the workspace') from exc
        if candidate != core._REPO_ROOT / path:
            raise core.Reject('MISSING_EXECUTOR', 'checkpoint source must not redirect')
        return candidate
    if path.is_file():
        return path
    match = core._run_anchor_pattern().search(source.replace('\\', '/'))
    if match:
        candidate = (core._REPO_ROOT / match.group(1)).resolve()
        try:
            candidate.relative_to(core._REPO_ROOT.resolve())
        except ValueError:
            return path
        if candidate.is_file():
            return candidate
    return path

def init(pid, actor):
    return sqlite_store.db_init_project(pid, actor, core.ROOT)

def collect_artifacts(lock_path, limit=40):
    """从 run 目录收集产物摘要：evidence 下的输出与门禁证据。"""
    run_dir = Path(lock_path).parent
    evidence = run_dir / 'evidence'
    items = []
    if evidence.is_dir():
        for path in sorted(evidence.rglob('*.json')):
            rel = path.relative_to(run_dir).as_posix()
            items.append({'path': rel, 'sha256': io_lock.sha256_file(path), 'size': path.stat().st_size})
            if len(items) >= limit:
                break
    return items

def _split_ref(ref):
    """run-lock 的 selection / 资源行身份统一为 `kind:id`（#44）。"""
    (kind, _, ident) = str(ref or '').partition(':')
    return (kind, ident)

def _run_lock_summary(body, lock_sha):
    """#44 最小锁行：`{kind, id, sha256}`；摘要只留 `ref=kind:id` 与 `sha256`。"""
    resources = []
    for item in body.get('resources') or []:
        (kind, ident) = (item.get('kind'), item.get('id'))
        ref = '%s:%s' % (kind, ident) if kind and ident else item.get('key')
        resources.append({'ref': ref, 'sha256': item.get('sha256') or item.get('contentManifestSha256')})
    return {'lockSha': lock_sha, 'resources': resources}

def _resource_root(kind, ident, base):
    """按 kind/id 在 base（仓根）下重建资源根；环境类行无法重建时返回 None。

    #44 扁平模型：skill=tool/skills/<id>、pack=tool/packs/<id>、
    workflow/tool/runner/contracts=tool/<id>、agent=agent/<id>、software=software/<id>。
    library / interpreter / environment 等环境类行没有 base 相对根，只能记 unverified。
    """
    if not kind or not ident:
        return None
    base = Path(base)
    tool = base / 'tool'
    if kind == 'skill':
        return tool / 'skills' / ident
    if kind == 'pack':
        return tool / 'packs' / ident
    if kind in ('workflow', 'tool', 'runner', 'contracts'):
        return tool / ident
    if kind == 'agent':
        return base / 'agent' / ident
    if kind == 'software':
        return base / 'software' / ident
    return None

def _pending_handoff(state, run_id):
    for item in state.get('handoffs') or []:
        if not isinstance(item, dict) or not item.get('remaining'):
            continue
        if item.get('from') == run_id or item.get('to') == run_id:
            return True
    return False

def checkpoint(pid, run_id, run_lock, actor, base=None):
    lock = Path(run_lock)
    source = _checkpoint_source(lock)
    _resolve_source(source, actor)
    if not lock.is_file():
        raise core.Reject('MISSING_INPUT', 'run lock not found: ' + str(lock))
    lock_sha = io_lock.sha256_file(lock)
    body = json.loads(lock.read_text(encoding='utf-8'))
    (stages, run_status, state_sha) = ([], None, None)
    state_file = lock.parent / 'state.json'
    if state_file.is_file():
        run_state = json.loads(state_file.read_text(encoding='utf-8'))
        stages = [c.get('stageId') for c in run_state.get('completed', []) if isinstance(c, dict)]
        run_status = run_state.get('status')
        state_sha = io_lock.sha256_file(state_file)
    artifacts = collect_artifacts(lock)
    summary = _run_lock_summary(body, lock_sha)

    def apply(state):
        keep = [c for c in state.get('checkpoints') or [] if c.get('taskId') != run_id]
        if run_status in {'succeeded', 'failed', 'stopped'} and (not _pending_handoff(state, run_id)):
            state['checkpoints'] = keep
            state['rev'] = int(state.get('rev', 0)) + 1
            return {'taskId': run_id, 'dropped': True, 'reason': 'terminal-no-pending-handoff'}
        cp = {'rev': int(state.get('rev', 0)) + 1, 'taskId': run_id, 'lockSha256': lock_sha, 'source': source, 'stages': stages, 'runStatus': run_status, 'stateSha256': state_sha, 'artifacts': artifacts, 'runLockSummary': summary}
        if keep and keep[-1].get('lockSha256') == lock_sha and (keep[-1].get('stateSha256') == state_sha):
            state['checkpoints'] = keep
            return keep[-1]
        state['rev'] = cp['rev']
        state['checkpoints'] = keep + [cp]
        return cp
    return sqlite_store.db_mutate_project(pid, actor, apply, op='checkpoint', state_root=core.ROOT)

def handoff_summary(pid, task=None):
    state = load(pid)
    items = []
    for cp in state.get('checkpoints') or []:
        if task is not None and cp.get('taskId') != task:
            continue
        items.append({'taskId': cp.get('taskId'), 'runStatus': cp.get('runStatus'), 'runLockSummary': cp.get('runLockSummary')})
    return {'project': pid, 'rev': state.get('rev'), 'items': items}

def verify_summary(pid, base=None, task=None):
    """按 kind/id 在 base（仓根）下重建资源根，比较其 SHA256SUMS 哈希。

    环境类行（library / interpreter / environment 等）无法在 base 下重建资源根，
    只记 unverified；不允许把它们当成通过。
    """
    data = handoff_summary(pid, task)
    base = Path(base) if base else core._REPO_ROOT
    for item in data['items']:
        summary = item.get('runLockSummary') or {}
        results = []
        for res in summary.get('resources') or []:
            ref = res.get('ref') or res.get('key')
            (kind, ident) = _split_ref(ref)
            expected = res.get('sha256') or res.get('contentManifestSha256')
            root = _resource_root(kind, ident, base)
            (actual, status) = (None, 'unverified')
            if root is not None:
                sums = root / 'SHA256SUMS'
                actual = io_lock.sha256_file(sums) if sums.is_file() else None
                status = 'match' if actual is not None and actual == expected else 'mismatch'
            results.append({'ref': ref, 'kind': kind, 'id': ident, 'expected': expected, 'actual': actual, 'match': status == 'match', 'status': status})
        has_unverified = any((r['status'] == 'unverified' for r in results))
        has_mismatched = any((r['status'] == 'mismatch' for r in results))
        item['verify'] = {'allMatch': bool(results) and all((r['match'] for r in results)), 'allVerifiedMatch': bool(results) and (not has_mismatched), 'noMismatch': not has_mismatched, 'empty': not results, 'unverified': has_unverified, 'mismatched': has_mismatched, 'resources': results}
    return data

def read(pid, expected=None):
    state = load(pid)
    if expected:
        last = (state['checkpoints'] or [{}])[-1]
        if last.get('lockSha256') != expected:
            raise core.Reject('INTEGRITY_MISMATCH', 'checkpoint hash differs from expected')
    return state

def commit(pid, expected_rev, actor, unknown=False):
    def apply(state):
        if unknown:
            state['status'] = 'unknown-side-effect'
            raise core.Reject('UNKNOWN_SIDE_EFFECT', 'business action not replayed; manual confirmation required')
        state['rev'] += 1
        return {'rev': state['rev']}
    return sqlite_store.db_mutate_project(pid, actor, apply, op='commit', expected_rev=expected_rev, state_root=core.ROOT)

def record(pid, actor, payload, expected_rev=None, keep=20):
    """把任意事实（如选版结果）原子写入项目状态，并推进修订。"""
    def apply(state):
        state['rev'] += 1
        entry = {'rev': state['rev'], 'payload': payload}
        state.setdefault('records', []).append(entry)
        if len(state['records']) > keep:
            overflow = state['records'][:-keep]
            arch = state.setdefault('recordsArchive', [])
            arch.extend(overflow)
            state['recordsArchiveCount'] = len(arch)
            state['records'] = state['records'][-keep:]
        return entry
    return sqlite_store.db_mutate_project(pid, actor, apply, op='record', expected_rev=expected_rev, state_root=core.ROOT)

def latest(pid):
    state = load(pid)
    entries = state.get('records') or []
    return (state, entries[-1] if entries else None)

def handoff(pid, from_run, new_run, actor, expected_lock_sha=None):
    """从既有检查点建一条血缘交接记录，算出剩余阶段。"""
    def apply(state):
        cps = [c for c in state['checkpoints'] if c.get('taskId') == from_run]
        if not cps:
            raise core.Reject('NO_CHECKPOINT', 'no checkpoint for task ' + from_run)
        cp = cps[-1]
        if expected_lock_sha and cp['lockSha256'] != expected_lock_sha:
            raise core.Reject('VERSION_MISMATCH', 'checkpoint lock differs from the version the second end expects')
        lock = _resolve_source(cp.get('source'), actor)
        if not lock.is_file():
            raise core.Reject('MISSING_EXECUTOR', 'checkpoint lock missing; executor unavailable')
        if io_lock.sha256_file(lock) != cp['lockSha256']:
            raise core.Reject('VERSION_MISMATCH', 'checkpoint lock differs from the recorded bytes')
        run_dir = lock.parent
        plan_path = run_dir / 'plan.json'
        if not plan_path.is_file():
            raise core.Reject('MISSING_EXECUTOR', 'run plan not found; executor unavailable')
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        planned = [s.get('id') for s in plan.get('stages', []) if isinstance(s, dict)]
        done = cp.get('stages') or []
        remaining = [sid for sid in planned if sid not in done]
        rec = {'from': from_run, 'to': new_run, 'lockSha256': cp['lockSha256'], 'fromRev': cp.get('rev'), 'done': done, 'remaining': remaining, 'executorPresent': True}
        state['rev'] = state['rev'] + 1
        state.setdefault('handoffs', []).append(rec)
        return {'rev': state['rev'], 'handoff': rec}
    return sqlite_store.db_mutate_project(pid, actor, apply, op='handoff', state_root=core.ROOT)
