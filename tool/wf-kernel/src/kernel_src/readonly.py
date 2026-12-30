# -*- coding: utf-8 -*-

import hashlib
import json
from pathlib import Path, PureWindowsPath

from . import bootstrap
from . import platform_paths
from . import runner_client

def cmd_status(args):
    """一条命令回答四个问题：有效版本 / 当前步骤 / 阻塞原因 / 恢复选择。"""
    try:
        (state, entry) = runner_client._latest_record(args.project)
    except platform_paths.ps.Reject as exc:
        if exc.code == 'UNKNOWN_PROJECT':
            print(json.dumps({'project': args.project, 'versions': None, 'currentStep': None, 'blocking': None, 'recovery': 'NO_CHECKPOINT (project not initialized; smoke OK)', 'delegationSmoke': 'delegation chain reached kernel', 'stateRev': None}, ensure_ascii=False, indent=1))
            return 0
        print(json.dumps({'project': args.project, 'error': {'code': exc.code, 'message': exc.message}, 'recovery': 'BLOCKED: ' + exc.code}, ensure_ascii=False, indent=1))
        return 2
    payload = (entry or {}).get('payload') or {}
    selection = payload.get('selection') or {}
    run_id = payload.get('runId')
    runs_root = Path(args.runs_root) if args.runs_root is not bootstrap.DEFAULT_RUNS else platform_paths._runs_root(args.end)
    (run_state, lock) = ({}, {})
    if run_id:
        state_path = runs_root / run_id / 'state.json'
        lock_path = runs_root / run_id / 'run-lock.json'
        if state_path.is_file():
            run_state = json.loads(state_path.read_text(encoding='utf-8'))
        if lock_path.is_file():
            lock = json.loads(lock_path.read_text(encoding='utf-8'))
    status = run_state.get('status')
    completed = run_state.get('completed') or []
    error = run_state.get('error')
    if not entry:
        recovery = 'NO_CHECKPOINT'
    elif error:
        recovery = 'BLOCKED: ' + str((error or {}).get('code') if isinstance(error, dict) else error)
    elif status in ('succeeded', 'failed', 'stopped'):
        recovery = 'TERMINAL, nothing to resume'
    elif status == 'unknown-side-effect':
        recovery = 'UNKNOWN_SIDE_EFFECT: read-only inspect only, no replay'
    elif status == 'interrupted':
        recovery = 'INTERRUPTED: 等待人工决定（仅协议 resume）'
    elif status == 'waiting-children':
        recovery = 'WAITING_CHILDREN: 等待分支子运行汇合'
    elif status:
        last_completed = completed[-1] if completed else 'start'
        if isinstance(last_completed, dict):
            last_completed = last_completed.get('stageId') or last_completed.get('id') or 'unknown'
        recovery = 'RESUMABLE from ' + str(last_completed)
    else:
        recovery = 'UNKNOWN (no run state on disk)'
    print(json.dumps({'project': args.project, 'versions': {'workflow': selection.get('workflow'), 'version': selection.get('version'), 'source': selection.get('source'), 'closureSha256': (selection.get('closureSha256') or '')[:16], 'runner': [{'id': r.get('id'), 'sha256': (r.get('sha256') or r.get('contentManifestSha256') or '')[:12]} for r in lock.get('resources') or [] if r.get('kind') == 'runner'] or None}, 'currentStep': {'runId': run_id, 'status': status, 'completed': [c.get('stageId') for c in completed if isinstance(c, dict)], 'completedCount': len(completed), 'activeAttempt': (run_state.get('activeAttempt') or {}).get('stageId')}, 'blocking': error, 'recovery': recovery, 'stateRev': state.get('rev')}, ensure_ascii=False, indent=1))
    return 0

def check_single_source(end):
    """P15：bridge 的 runner 与 config 的 runner 必须一致；不一致即拒。"""
    spec = platform_paths.ENDS[end]
    cfg_path = Path(spec['config'])
    bridge_path = Path(spec['bridge'])

    def ver(value):
        if isinstance(value, dict):
            return value.get('version')
        if isinstance(value, str):
            return Path(value.rstrip('\\/')).name
        return None
    if not cfg_path.is_file():
        return {'end': end, 'checked': False, 'reason': 'config missing'}
    if not bridge_path.is_file():
        cfg_only = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
        return {'end': end, 'checked': True, 'singleSource': True, 'note': 'bridge.json 不存在，仅有平台 config（结构上单来源）', 'configRunner': ver(cfg_only.get('runner'))}
    cfg = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
    bridge = json.loads(bridge_path.read_text(encoding='utf-8-sig'))
    cfg_runner = ver(cfg.get('runner'))
    bridge_runner = ver(bridge.get('runner'))
    if bridge_runner is None:
        return {'end': end, 'checked': True, 'singleSource': True, 'note': 'bridge 未声明 runner，单来源', 'configRunner': cfg_runner}
    agree = cfg_runner == bridge_runner
    return {'end': end, 'checked': True, 'singleSource': agree, 'configRunner': cfg_runner, 'bridgeRunner': bridge_runner, 'verdict': 'OK' if agree else 'BRIDGE_DRIFT'}

def cmd_select(args):
    """只做选版与单来源校验，不建 run。

    D1：解析拒绝（Rejected，如 HASH_MISMATCH / UNAUTHORIZED）与未知端输出结构化
    JSON 并以 exit 2 结束，不再把 traceback 泄漏给调用方。
    """
    end = args.end
    try:
        picked = runner_client.select(end, args.ident, args.bridge, mode=getattr(args, 'mode', 'workflow'))
        source = check_single_source(end)
    except KeyError:
        print(json.dumps({'end': end, 'accepted': False, 'error': {'code': 'END_UNSUPPORTED', 'message': 'no platform config for --end ' + str(end), 'hint': 'use one of: ' + ', '.join(sorted(platform_paths._CONFIG_FILES))}}, ensure_ascii=False))
        return 2
    except Exception as exc:
        if platform_paths.Rejected is not None and isinstance(exc, platform_paths.Rejected):
            print(json.dumps({'end': end, 'accepted': False, 'error': {'code': exc.code, 'message': str(exc)}}, ensure_ascii=False))
            return 2
        raise
    ok = source.get('singleSource') is not False
    out = {'end': end, 'mode': picked.get('mode'), 'workflow': picked['workflow'], 'version': picked['version'], 'chainSource': picked['source'], 'closureCount': picked['closureCount'], 'closureSha256': picked['closureSha256'][:16], 'singleSource': source, 'accepted': ok}
    if picked.get('agent'):
        out['agent'] = picked['agent']
    if picked.get('team'):
        out['team'] = picked['team']
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if ok else 1

MEMORY_ROOT = str(bootstrap.BASE / 'share' / 'memory')

def cmd_guard(args):
    """判定某路径是否允许写入：默认拒绝，仅显式 --policy 声明的写区放行。"""
    policy_path = getattr(args, 'policy', None)
    if not policy_path:
        print(json.dumps({'path': args.path, 'verdict': 'DENIED', 'matched': None, 'policy': None, 'error': {'code': 'INVALID_REQUEST', 'message': 'guard requires explicit --policy'}}, ensure_ascii=False, indent=1))
        return 2
    (ok, matched) = platform_paths.check_writable(args.path, policy_path)
    print(json.dumps({'path': args.path, 'verdict': 'ALLOWED' if ok else 'DENIED', 'matched': matched, 'policy': policy_path}, ensure_ascii=False, indent=1))
    return 0 if ok else 1

_MEM_TAG_RE = __import__('re').compile(r'^[a-z0-9][a-z0-9-]{0,31}$')
_MEM_TEAM_ID_RE = __import__('re').compile(r'^team-[a-z0-9][a-z0-9-]{0,63}$')
_MEM_NODE_ID_RE = __import__('re').compile(r'^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$')


def _validate_page_optional_meta(pg):
    """Validate optional tags/teamId/nodeId on index.json pages[] (#151 §1.3 & §2.1)."""
    if 'tags' in pg:
        tags = pg['tags']
        if not isinstance(tags, list) or len(tags) > 8 or len(set(tags)) != len(tags):
            return False
        if not all(isinstance(t, str) and _MEM_TAG_RE.fullmatch(t) for t in tags):
            return False
    if 'teamId' in pg:
        tid = pg['teamId']
        if not isinstance(tid, str) or not _MEM_TEAM_ID_RE.fullmatch(tid):
            return False
    if 'nodeId' in pg:
        nid = pg['nodeId']
        if not isinstance(nid, str) or not _MEM_NODE_ID_RE.fullmatch(nid):
            return False
    return True


def _is_non_meta_mismatch(idx_res):
    """Return True iff index check failed with INVALID_INDEX or any mismatch other than invalid_meta."""
    if not isinstance(idx_res, dict):
        return True
    if idx_res.get('status') == 'INVALID_INDEX':
        return True
    for m in (idx_res.get('mismatch') or []):
        if not isinstance(m, dict) or m.get('error') != 'invalid_meta':
            return True
    return False


def _check_memory_index(root):
    """Shared read-only index consistency check (extracted from cmd_memcheck without changing contract)."""
    root = Path(root)
    idx = root / 'index.json'
    if not idx.is_file():
        return {'status': 'EMPTY_LIBRARY', 'memoryRoot': str(root), 'pages': 0, 'mismatch': [], 'ok': True, 'data': None}
    try:
        data = json.loads(idx.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        return {'status': 'INVALID_INDEX', 'memoryRoot': str(root), 'error': str(exc), 'pages': 0, 'mismatch': [], 'ok': False, 'data': None}
    if not isinstance(data, dict) or not isinstance(data.get('pages', []), list):
        return {'status': 'INVALID_INDEX', 'memoryRoot': str(root), 'error': 'index.json must be an object with a pages array', 'pages': 0, 'mismatch': [], 'ok': False, 'data': None}
    pages = data.get('pages') or []
    root_resolved = root.resolve()
    (mismatch, indexed) = ([], set())
    for pg in pages:
        if not isinstance(pg, dict):
            mismatch.append({'path': str(pg)[:120], 'error': 'invalid_page'})
            continue
        rel = pg.get('path') or ''
        if not _validate_page_optional_meta(pg):
            mismatch.append({'path': rel, 'error': 'invalid_meta'})
        target = (root / rel).resolve()
        if root_resolved != target and root_resolved not in target.parents:
            mismatch.append({'path': rel, 'error': 'outside_root'})
            continue
        indexed.add(str(target))
        if not target.is_file():
            mismatch.append({'path': rel, 'error': 'missing'})
            continue
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest != pg.get('sha256'):
            mismatch.append({'path': rel, 'error': 'sha_mismatch'})
    for pattern in ('global.md', 'wiki/**/*.md', 'notes/**/*.md'):
        for path in root.glob(pattern):
            if path.is_file() and str(path.resolve()) not in indexed:
                mismatch.append({'path': path.relative_to(root).as_posix(), 'error': 'orphan'})
    ok = not mismatch
    return {'status': 'OK' if ok else 'INDEX_MISMATCH', 'pages': len(pages), 'mismatch': mismatch, 'ok': ok, 'data': data}

def cmd_memcheck(args):
    """P-share-memory：只读校验 index 与盘面；D-189/190/191 修越界、孤儿与结构错误。"""
    res = _check_memory_index(args.memory_root)
    status = res['status']
    if status == 'EMPTY_LIBRARY':
        print(json.dumps({'command': 'memory-check', 'status': 'EMPTY_LIBRARY', 'memoryRoot': res['memoryRoot']}, ensure_ascii=False))
        return 0
    if status == 'INVALID_INDEX':
        print(json.dumps({'command': 'memory-check', 'status': 'INVALID_INDEX', 'memoryRoot': res['memoryRoot'], 'error': res['error']}, ensure_ascii=False, indent=1))
        return 2
    print(json.dumps({'command': 'memory-check', 'status': status, 'pages': res['pages'], 'mismatch': res['mismatch'], 'ok': res['ok']}, ensure_ascii=False, indent=1))
    return 0 if res['ok'] else 1

def cmd_handoff_summary(args):
    """T3/P20: read the run-lock summary stored in project checkpoints."""
    if args.verify:
        data = platform_paths.ps.verify_summary(args.project, str(bootstrap.BASE), args.task)
    else:
        data = platform_paths.ps.handoff_summary(args.project, args.task)
    print(json.dumps({'command': 'handoff-summary', **data}, ensure_ascii=False))
    return 0

def cmd_verify(args):
    work = platform_paths._work_root(getattr(args, 'end', 'workbuddy'))
    package = json.loads((work / (args.project + '-handoff.json')).read_text(encoding='utf-8'))
    (state, entry) = runner_client._latest_record(args.project)
    if entry is None:
        print(json.dumps({'command': 'verify', 'acceptable': False, 'reason': 'state carries no selection record'}, ensure_ascii=False))
        return 1
    canonical = json.dumps(entry['payload'], ensure_ascii=False, sort_keys=True)
    actual = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    match = actual == package['selectionSha256']
    not_rolled_back = state['rev'] >= package['stateRev']
    selection = entry['payload'].get('selection') or {}
    result = {'command': 'verify', 'hashMatch': match, 'selectionSource': 'state.json', 'selectionRev': entry['rev'], 'stateRevNow': state['rev'], 'stateRevInPackage': package['stateRev'], 'stateNotRolledBack': not_rolled_back, 'workflow': selection.get('workflow'), 'version': selection.get('version'), 'acceptable': bool(match and not_rolled_back)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['acceptable'] else 1

def _load_resource_store():
    import importlib.util
    rs_path = bootstrap.BASE / 'tool' / 'wf-runner' / 'resource_store.py'
    if not rs_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location('wf_runner_resource_store', str(rs_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm_status(value):
    if not isinstance(value, str) or not value.strip():
        return 'unknown'
    return value.strip().lower()


def _resolve_owning_runs_root(end, explicit_runs_root=None):
    spec = platform_paths.ENDS[end]
    cfg_path = Path(spec['config'])
    if not cfg_path.is_file():
        return (None, 'config missing: ' + str(cfg_path))
    cfg = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
    if explicit_runs_root:
        rr = Path(explicit_runs_root)
    else:
        runs_raw = cfg.get('runsRoot')
        rr = platform_paths._path(runs_raw) if runs_raw else bootstrap.BASE / end / 'runtime' / 'runs'
    allowed_base = (bootstrap.BASE / end / 'runtime').resolve()
    try:
        resolved = rr.resolve()
        resolved.relative_to(allowed_base)
    except (OSError, ValueError):
        return (None, 'runsRoot escapes platform runtime boundary')
    return (resolved, None)


def _scan_runs_and_db(end, resolved_runs, terminal, state_filename='state.json'):
    """Bidirectional platform.db <-> disk reconciliation (#142 Q10)."""
    import sqlite3
    mismatches = []
    db_path = resolved_runs.parent / 'state' / 'platform.db'
    db_statuses = {}
    has_db = db_path.is_file()
    if has_db:
        conn = None
        try:
            conn = sqlite3.connect('file:' + db_path.resolve().as_posix() + '?mode=ro', uri=True)
            conn.row_factory = sqlite3.Row
            for row in conn.execute('SELECT run_id, state_json FROM run_state').fetchall():
                rid = str(row['run_id'])
                try:
                    st = json.loads(row['state_json'])
                    db_statuses[rid] = _norm_status(st.get('status') if isinstance(st, dict) else None)
                except (ValueError, TypeError):
                    db_statuses[rid] = 'unknown'
                    mismatches.append({'kind': 'db-unreadable-state', 'runId': rid})
        except sqlite3.Error as exc:
            mismatches.append({'kind': 'db-open-failed', 'detail': str(exc)})
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    disk_runs = {}
    if resolved_runs.exists():
        if not resolved_runs.is_dir():
            mismatches.append({'kind': 'runs-root-not-dir', 'detail': str(resolved_runs)})
            return (disk_runs, db_statuses, has_db, mismatches)
        for entry in sorted(resolved_runs.iterdir(), key=lambda p: p.name):
            if not entry.is_dir():
                continue
            lock_file = entry / 'run-lock.json'
            state_file = entry / state_filename
            if not lock_file.is_file() and not state_file.is_file():
                continue
            lock_obj = None
            lock_err = None
            if lock_file.is_file():
                try:
                    lock_obj = json.loads(lock_file.read_text(encoding='utf-8-sig'))
                    if not isinstance(lock_obj, dict):
                        lock_obj = None
                        lock_err = 'lock-not-object'
                except (OSError, ValueError):
                    lock_err = 'lock-unreadable'
            else:
                lock_err = 'missing-lock'
            disk_status = None
            state_err = None
            if state_file.is_file():
                try:
                    st = json.loads(state_file.read_text(encoding='utf-8-sig'))
                    disk_status = _norm_status(st.get('status') if isinstance(st, dict) else None)
                except (OSError, ValueError):
                    disk_status = 'unknown'
                    state_err = 'state-unreadable'
            rid = str((lock_obj or {}).get('runId') or entry.name)
            disk_runs[entry.name] = {
                'dirName': entry.name,
                'runId': rid,
                'lock': lock_obj,
                'lockErr': lock_err,
                'diskStatus': disk_status,
                'stateErr': state_err,
            }
            if has_db:
                db_st = db_statuses.get(rid)
                if db_st is None and entry.name in db_statuses:
                    db_st = db_statuses.get(entry.name)
                if db_st is None:
                    mismatches.append({'kind': 'db-missing-run', 'runId': rid})
                elif disk_status is not None and db_st != disk_status:
                    mismatches.append({'kind': 'status-drift', 'runId': rid, 'dbStatus': db_st, 'diskStatus': disk_status})

    if has_db:
        known_disk_ids = set(disk_runs.keys()) | {v['runId'] for v in disk_runs.values()}
        for rid, db_st in sorted(db_statuses.items()):
            if db_st in terminal:
                continue
            if rid not in known_disk_ids:
                mismatches.append({'kind': 'db-run-missing-lock', 'runId': rid, 'dbStatus': db_st})
            else:
                rec = disk_runs.get(rid) or next((v for v in disk_runs.values() if v['runId'] == rid), None)
                if rec and (rec['lockErr'] or rec['diskStatus'] is None):
                    mismatches.append({'kind': 'db-run-missing-lock', 'runId': rid, 'dbStatus': db_st, 'detail': rec['lockErr'] or 'missing-state'})

    return (disk_runs, db_statuses, has_db, mismatches)


def cmd_inflight_query(args):
    """Map 78 P2.2 + #142 P0-7b: owning-end query with scope, store checks, and DB<->disk reconciliation."""
    end = args.end
    kind = args.kind
    ident = args.id
    scope = getattr(args, 'scope', 'any') or 'any'
    emb_parent_filter = getattr(args, 'embedded_parent', None)
    (resolved_runs, err) = _resolve_owning_runs_root(end, getattr(args, 'runs_root', None))
    if err:
        print(json.dumps({'ok': False, 'platform': end, 'error': err, 'mismatches': []}, ensure_ascii=False))
        return 1
    if not resolved_runs.exists():
        print(json.dumps({'ok': True, 'platform': end, 'scope': scope, 'runs': [], 'mismatches': []}, ensure_ascii=False))
        return 0
    if not resolved_runs.is_dir():
        print(json.dumps({'ok': False, 'platform': end, 'error': 'runsRoot is not a directory', 'mismatches': []}, ensure_ascii=False))
        return 1
    terminal = {'succeeded', 'failed', 'stopped'}
    (disk_runs, db_statuses, has_db, mismatches) = _scan_runs_and_db(end, resolved_runs, terminal, state_filename='state.json')
    rs_mod = _load_resource_store()
    store_root = None
    if rs_mod is not None:
        try:
            store_root = rs_mod.store_root_for_runs_root(resolved_runs, bootstrap.BASE / end)
        except ValueError:
            store_root = None

    hits = []
    for entry_name in sorted(disk_runs.keys()):
        rec = disk_runs[entry_name]
        lock = rec['lock']
        rid = rec['runId']
        eff_status = db_statuses.get(rid) if (has_db and rid in db_statuses) else (rec['diskStatus'] or 'unknown')
        if lock is None:
            if eff_status not in terminal:
                hits.append({'runId': rid, 'platform': end, 'status': eff_status, 'source': 'unknown', 'embeddedParent': None, 'isolated': False, 'storeOk': False, 'legacyCmdTeamRisk': True})
            continue
        ep = (lock.get('selection') or {}).get('x-embeddedParent')
        is_emb = isinstance(ep, dict) and bool(ep.get('id'))
        direct_match = any((isinstance(r, dict) and r.get('kind') == kind and r.get('id') == ident for r in lock.get('resources') or []))
        parent_match = is_emb and ep.get('kind') == kind and ep.get('id') == ident
        if scope == 'global':
            matched = (not is_emb) and direct_match
        elif scope == 'embedded':
            matched = is_emb and (direct_match or parent_match) and (emb_parent_filter is None or ep.get('id') == emb_parent_filter)
        else:
            if is_emb and emb_parent_filter is not None and ep.get('id') != emb_parent_filter:
                matched = False
            else:
                matched = direct_match or parent_match
        if not matched:
            continue
        if eff_status in terminal:
            continue
        isolated = False
        store_ok = False
        if rs_mod is not None:
            try:
                iso_meta = rs_mod.validate_isolation_meta(lock)
                if iso_meta is not None:
                    isolated = True
                    if store_root is not None:
                        all_ok = True
                        for rrow in iso_meta['rootResources']:
                            rdir = rs_mod.store_item_dir(store_root, rrow['kind'], rrow['id'], rrow['sha256'])
                            rs_mod.verify_tree_strict(rdir, expected_sums_sha256=rrow['sha256'], verify_subroots=True)
                        store_ok = all_ok
            except (OSError, ValueError):
                store_ok = False
        hits.append({
            'runId': rid,
            'platform': end,
            'status': eff_status,
            'source': 'embedded' if is_emb else 'global',
            'embeddedParent': ep if is_emb else None,
            'isolated': isolated,
            'storeOk': store_ok,
            'legacyCmdTeamRisk': (not isolated) or bool((lock.get('execution') or {}).get('x-legacyDriver')),
        })
    hits.sort(key=lambda r: r['runId'])
    ok = len(mismatches) == 0
    print(json.dumps({'ok': ok, 'platform': end, 'scope': scope, 'runs': hits, 'mismatches': mismatches}, ensure_ascii=False))
    return 0 if ok else 1


def cmd_store_gc(args):
    """#142 Q9/Q10: explicit store garbage collection. Default dry-run, NO --force bypass."""
    import time
    end = args.end
    (resolved_runs, err) = _resolve_owning_runs_root(end, getattr(args, 'runs_root', None))
    if err:
        print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'INVALID_REQUEST', 'message': err}}, ensure_ascii=False))
        return 1
    rs_mod = _load_resource_store()
    if rs_mod is None:
        print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'CAPABILITY_UNAVAILABLE', 'message': 'resource_store.py missing'}}, ensure_ascii=False))
        return 1
    try:
        store_root = rs_mod.store_root_for_runs_root(resolved_runs, bootstrap.BASE / end)
    except ValueError as exc:
        print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'INVALID_REQUEST', 'message': str(exc)}}, ensure_ascii=False))
        return 1
    terminal = {'succeeded', 'failed', 'stopped'}
    (disk_runs, db_statuses, has_db, mismatches) = _scan_runs_and_db(end, resolved_runs, terminal, state_filename='state.json')
    if mismatches:
        print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'IN_FLIGHT', 'message': 'store-gc aborted due to DB/disk mismatch'}, 'mismatches': mismatches}, ensure_ascii=False))
        return 1
    kept = set()
    for entry_name in sorted(disk_runs.keys()):
        rec = disk_runs[entry_name]
        if rec['lockErr'] or rec['lock'] is None or rec['stateErr']:
            print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'IN_FLIGHT', 'message': 'store-gc aborted: unreadable lock/state in ' + entry_name}}, ensure_ascii=False))
            return 1
        lock = rec['lock']
        rid = rec['runId']
        eff_status = db_statuses.get(rid) if (has_db and rid in db_statuses) else (rec['diskStatus'] or 'unknown')
        if eff_status == 'unknown':
            print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'IN_FLIGHT', 'message': 'store-gc aborted: unknown run status in ' + entry_name}}, ensure_ascii=False))
            return 1
        is_terminal = eff_status in terminal
        try:
            iso = rs_mod.validate_isolation_meta(lock)
        except ValueError as exc:
            print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'IN_FLIGHT', 'message': 'store-gc aborted: invalid x-resourceIsolation in ' + entry_name + ': ' + str(exc)}}, ensure_ascii=False))
            return 1
        if (not is_terminal) or (not args.prune_terminal):
            if iso is not None:
                for row in iso['rootResources']:
                    kept.add((row['kind'], row['id'], row['sha256']))
        # Always transitively retain parent whole tree anchored by ANY non-terminal child run
        if not is_terminal:
            ep = (lock.get('selection') or {}).get('x-embeddedParent')
            if isinstance(ep, dict) and ep.get('kind') in rs_mod.ISOLATED_KINDS and ep.get('id') and isinstance(ep.get('sha256'), str) and rs_mod.HEX64_RE.fullmatch(ep['sha256']):
                kept.add((ep['kind'], ep['id'], ep['sha256']))

    items_root = store_root / 'items'
    candidates = []
    if items_root.is_dir():
        for kind_dir in sorted(items_root.iterdir(), key=lambda p: p.name):
            if not kind_dir.is_dir() or rs_mod.is_reparse(kind_dir) or kind_dir.name not in rs_mod.ISOLATED_KINDS:
                continue
            for id_dir in sorted(kind_dir.iterdir(), key=lambda p: p.name):
                if not id_dir.is_dir() or rs_mod.is_reparse(id_dir):
                    continue
                for sha_dir in sorted(id_dir.iterdir(), key=lambda p: p.name):
                    if not sha_dir.is_dir() or rs_mod.is_reparse(sha_dir) or not rs_mod.HEX64_RE.fullmatch(sha_dir.name):
                        continue
                    key = (kind_dir.name, id_dir.name, sha_dir.name)
                    if key not in kept:
                        resolved_target = sha_dir.resolve()
                        resolved_target.relative_to(store_root.resolve())
                        candidates.append(str(resolved_target.relative_to(store_root.resolve()).as_posix()))

    tmp_candidates = []
    tmp_root = store_root / '.tmp'
    cutoff = time.time() - max(0, int(args.tmp_max_age_seconds))
    if tmp_root.is_dir() and not rs_mod.is_reparse(tmp_root):
        for child in sorted(tmp_root.iterdir(), key=lambda p: p.name):
            if rs_mod.is_reparse(child):
                continue
            try:
                if child.stat().st_mtime <= cutoff:
                    tmp_candidates.append(str(child.resolve().relative_to(store_root.resolve()).as_posix()))
            except OSError:
                continue

    removed = []
    tmp_removed = []
    if args.apply:
        for rel in candidates:
            target = (store_root / rel).resolve()
            target.relative_to(store_root.resolve())
            if target.exists() and not rs_mod.is_reparse(target):
                rs_mod.rmtree_readonly(target)
                removed.append(rel)
        for rel in tmp_candidates:
            target = (store_root / rel).resolve()
            target.relative_to(store_root.resolve())
            if target.exists() and not rs_mod.is_reparse(target):
                rs_mod.rmtree_readonly(target)
                tmp_removed.append(rel)

    print(json.dumps({
        'command': 'store-gc',
        'ok': True,
        'platform': end,
        'mode': 'apply' if args.apply else 'dry-run',
        'pruneTerminal': bool(args.prune_terminal),
        'kept': [{'kind': k, 'id': i, 'sha256': s} for (k, i, s) in sorted(kept)],
        'candidates': candidates,
        'removed': removed,
        'tmpCandidates': tmp_candidates,
        'tmpRemoved': tmp_removed,
    }, ensure_ascii=False))
    return 0
