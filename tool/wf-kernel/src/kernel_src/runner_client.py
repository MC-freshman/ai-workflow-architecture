# -*- coding: utf-8 -*-

import hashlib
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

from . import bootstrap
from . import platform_paths

def _record_history(state):
    return list(state.get('recordsArchive') or []) + list(state.get('records') or [])

def _latest_record(pid):
    state = platform_paths.ps.load(pid)
    history = _record_history(state)
    return (state, history[-1] if history else None)

def _runner_config(end, run_dir, runs_root):
    """每次从该端原配置派生，避免复用上次调用的运行根或信任旧临时配置。"""
    import uuid
    config = platform_paths.ENDS[end]['config']
    if runs_root is None or runs_root == platform_paths._runs_root(end):
        return config
    cfg = json.loads(Path(config).read_text(encoding='utf-8-sig'))
    cfg['runsRoot'] = runs_root.relative_to(bootstrap.BASE.resolve()).as_posix()
    path = run_dir / ('runner-config-' + uuid.uuid4().hex + '.json')
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(cfg, stream, ensure_ascii=False, indent=1)
    return str(path)

def select(end, ident, bridge_override=None, mode='workflow'):
    if mode not in ('workflow', 'agent', 'team'):
        raise ValueError('mode must be workflow/agent/team')
    platform_paths._prepare_runtime(end)
    spec = platform_paths.ENDS[end]
    contracts = platform_paths.Contracts(spec['contracts'], spec['scanner'])
    if bridge_override:
        bridge_path = bridge_override
    else:
        bridge_path = spec['bridge'] if Path(spec['bridge']).is_file() else spec['config']
    resolver = platform_paths.Resolver(contracts, bootstrap.TOOL_ROOT, bootstrap.AGENT_ROOT, bridge_path, spec['runner'], spec.get('environment'), None)
    if mode == 'agent':
        (kind, target_ident) = ('agent', ident)
    elif mode == 'team':
        kind = 'workflow'
        treg_path = Path(bootstrap.TOOL_ROOT) / 'team-group' / 'registry.json'
        if not treg_path.is_file():
            raise platform_paths.Rejected('UNAUTHORIZED', 'Team registry missing: tool/team-group/registry.json')
        treg = json.loads(treg_path.read_text(encoding='utf-8-sig'))
        rows = treg.get('teams') or []
        row = next((r for r in rows if r.get('id') == ident or r.get('id') == 'team-' + str(ident)), None)
        if row is None:
            raise platform_paths.Rejected('UNAUTHORIZED', 'Team is not registered: ' + str(ident))
        target_ident = row['id']
    else:
        (kind, target_ident) = ('workflow', ident)
    (selected, source) = resolver.choose(kind, target_ident)
    resolver.resolve(selected, source)
    closure_rows = []
    for key in resolver.scanner.closure(selected):
        rpath = Path(resolver.scanner.resources[key]['path'])
        sums = rpath / 'SHA256SUMS'
        fsha = hashlib.sha256(sums.read_bytes()).hexdigest() if sums.is_file() else ''
        closure_rows.append('%s:%s@%s' % (key[0], key[1], fsha))
    closure = sorted(closure_rows)
    result = {'end': end, 'mode': mode, 'kind': kind, 'workflow': selected[1], 'version': selected[2], 'source': (source or {}).get('kind'), 'engine': {'runner': Path(spec['runner']).name, 'scanner': Path(spec['scanner']).name}, 'closureCount': len(closure), 'closureSha256': hashlib.sha256('\n'.join(closure).encode('utf-8')).hexdigest()}
    if mode == 'agent':
        result['agent'] = selected[1]
    if mode == 'team':
        result['team'] = selected[1]
    return result

def _project_payload(args):
    """P1/T6: project context so the runner can write run-lock.environmentSnapshot."""
    state_path = Path(platform_paths.ps.ROOT) / args.project / 'state.json'
    return {'id': args.project, 'statePath': str(state_path)}

def _snapshot_pick(project):
    """T2/P14: prefer the project environment snapshot (pinned) over shared current."""
    try:
        state = platform_paths.ps.read(project)
    except platform_paths.ps.Reject as exc:
        if exc.code != 'UNKNOWN_PROJECT':
            raise
        return None
    env = state.get('environment')
    if not isinstance(env, dict) or env.get('mode') != 'pinned':
        return None
    pins = env.get('pins') or []
    return pins[0] if pins else None

def _call(op, run_id, payload, expected_rev=None, end=None, runs_root=None, memory_recall_text=None):
    import subprocess
    import uuid
    if end is None:
        end = platform_paths._default_end()
    body = {'schemaVersion': 'ai-run-protocol/v1.2', 'kind': 'request', 'operation': op, 'runId': run_id, 'requestId': op + '-' + run_id + '-' + uuid.uuid4().hex[:10], 'idempotencyKey': op + '-' + run_id + '-' + uuid.uuid4().hex[:10], 'payload': payload}
    if op == 'status':
        del body['idempotencyKey']
    elif expected_rev is not None:
        body['expectedStateRevision'] = expected_rev
    run_dir = platform_paths._request_dir(end, run_id)
    req = run_dir / (body['requestId'] + '.json')
    req.write_bytes(json.dumps(body, ensure_ascii=True).encode('utf-8'))
    config = _runner_config(end, run_dir, runs_root)
    recall_file = None
    cmd = [sys.executable, '-B', str(Path(platform_paths.ENDS[end]['runner']) / 'cli.py'), '--config', config, '--request', str(req)]
    if op == 'next' and isinstance(memory_recall_text, str) and memory_recall_text.strip():
        recall_file = run_dir / ('recall-' + body['requestId'] + '.txt')
        recall_file.write_text(memory_recall_text, encoding='utf-8')
        cmd += ['--memory-recall-file', str(recall_file)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=platform_paths._py_env())
    finally:
        if recall_file is not None:
            try:
                recall_file.unlink()
            except OSError:
                pass
        platform_paths._cleanup_tmp_config(config, platform_paths.ENDS[end]['config'])
    lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip().startswith('{')]
    raw = (proc.stdout or '').strip().replace('\n', ' ')[:160]
    with open(run_dir / 'call.log', 'a', encoding='utf-8') as log:
        log.write('%s|op=%s|run=%s|req=%s|rc=%s|out=%s\n' % (op, op, run_id, req.name, proc.returncode, raw or (proc.stderr or '')[:120]))
    if not lines:
        return ({'ok': False, 'error': {'code': 'NO_RESPONSE', 'message': (proc.stderr or '')[-200:]}}, proc.returncode)
    return (json.loads(lines[-1]), proc.returncode)

def _read_json_file(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default

def _checked_run(args):
    runs = platform_paths._run_paths(args)
    directory = runs / args.run_id
    lock_path = directory / 'run-lock.json'
    if any(((directory / name).resolve() != directory / name for name in ('state.json', 'run-lock.json', 'prepare-request.json'))):
        raise platform_paths.ps.Reject('INVALID_REQUEST', 'run files must not redirect')
    state = _read_json_file(directory / 'state.json') or {}
    lock = _read_json_file(lock_path) or {}
    if not isinstance(state, dict) or not isinstance(lock, dict) or state.get('runId') != args.run_id or (lock.get('runId') != args.run_id) or (lock.get('platform') != args.end) or (not isinstance(lock.get('runRoot'), str)) or (not Path(lock['runRoot']).is_absolute()) or (Path(lock['runRoot']).resolve() != directory):
        raise platform_paths.ps.Reject('INVALID_REQUEST', 'run not found or lock belongs to another run root')
    platform_paths._prepare_runtime(args.end)
    spec = platform_paths.ENDS[args.end]
    if state.get('lockSha256') != platform_paths.Contracts(spec['contracts'], spec['scanner']).hash(lock):
        raise platform_paths.ps.Reject('HASH_MISMATCH', 'run lock differs from the current state')
    if not args.project and getattr(args, 'cmd', '') in {'execute', 'run-stop', 'run-submit'}:
        request = _read_json_file(directory / 'prepare-request.json', {}) or {}
        payload = request.get('payload') if isinstance(request, dict) else None
        context = payload.get('x-project') if isinstance(payload, dict) else None
        if not isinstance(context, dict) or not context.get('id'):
            raise platform_paths.ps.Reject('INVALID_REQUEST', 'project required to synchronize this run')
        args.project = context['id']
    if args.project:
        project = platform_paths.ps.load(args.project)
        digest = hashlib.sha256(lock_path.read_bytes()).hexdigest()
        history = project.get('records', []) + project.get('recordsArchive', [])
        if not any((isinstance(p, dict) and p.get('runId') == args.run_id and (p.get('lockSha256') == digest) and (p.get('dispatched') is True) for p in (r.get('payload') for r in history if isinstance(r, dict)))):
            raise platform_paths.ps.Reject('INVALID_REQUEST', 'run lock is not recorded by this project')
    return (runs, state)

def _sync_project_record(args, runs_root, state, op):
    lock_path = runs_root / args.run_id / 'run-lock.json'
    if state.get('runId') != args.run_id or not state.get('status'):
        raise platform_paths.ps.Reject('INVALID_STATE', 'post-operation state is unavailable')
    payload = {'runId': args.run_id, 'lockSha256': hashlib.sha256(lock_path.read_bytes()).hexdigest(), 'runStatus': state['status'], 'runRevision': state['stateRevision'], 'completed': [c['stageId'] for c in state.get('completed', []) if isinstance(c, dict)], 'dispatched': True, 'op': op}
    if getattr(args, 'client', None) is not None:
        payload['client'] = args.client
    entry = platform_paths.ps.record(args.project, args.end, payload)
    return {'ok': True, 'stateRev': entry['rev'], 'runStatus': state['status']}

def _record_step(result, args, runs_root, after, op):
    try:
        result['projectSync'] = _sync_project_record(args, runs_root, after, op)
    except (platform_paths.ps.Reject, OSError) as exc:
        error = {'code': getattr(exc, 'code', 'INVALID_STATE'), 'message': getattr(exc, 'message', str(exc))}
        result['projectSync'] = {'ok': False, 'error': error}
        result.setdefault('error', error)
        result['ok'] = False

def _team_claims(store, state, workflow):
    peers = []
    if workflow.split(':', 1)[-1].startswith('team-'):
        for step in state['completed']:
            for ref in step['outputs']:
                if not ref['path'].endswith('/output.json'):
                    continue
                body = store.read(ref['path'])
                if not isinstance(body, dict) or body.get('schema') != 'ai-team-handoff/v1':
                    continue
                if body.get('parentRunId') != state['runId'] or body.get('parentStageId') != step['stageId']:
                    raise platform_paths.ps.Reject('HASH_MISMATCH', 'peer handoff belongs to a different parent or stage')
                keys = ('schema', 'parentRunId', 'parentStageId', 'worker', 'peerId', 'peerVersion', 'childRunId', 'childRunLockSha256', 'resultRef', 'resultSha256', 'parentEffectiveRigor', 'childEffectiveRigor', 'rigorInheritance', 'status', 'inline')
                peers.append({k: body[k] for k in keys if k in body and isinstance(body[k], (str, bool))})
    return peers

def _handoff_receipt(store, state, platform):
    """Check a closed projection against the locked run. Never return task or result bodies."""
    from runtime_core import record, relative_path, verify_files

    def require(matches, message):
        if not matches:
            raise platform_paths.ps.Reject('HASH_MISMATCH', message)
    if state['status'] != 'succeeded':
        raise platform_paths.ps.Reject('INVALID_STATE', 'handoff verification requires a succeeded run')
    lock = store.read('run-lock.json')
    require(store.c.hash(lock) == state['lockSha256'], 'handoff verification saw a different lock')
    doc = store.read('run-handoff.json')
    if 'run-handoff.schema.json' not in store.c.validators:
        raise platform_paths.ps.Reject('CAPABILITY_UNAVAILABLE', 'run handoff schema is unavailable')
    store.c.validate('run-handoff', doc)
    out = doc.get('out')
    if not out:
        raise platform_paths.ps.Reject('INVALID_STATE', 'run handoff is not closed')
    identity = doc['in']['identity']
    require(doc['runId'] == identity['runId'] == out['runId'] == lock['runId'] == state['runId'] and identity['platform'] == out['platform'] == lock['platform'] == platform and (identity.get('parentRunId') == out.get('parentRunId') == lock.get('parentRunId')) and (out['lockSha'] == state['lockSha256']) and (out['outcome']['status'] == state['status']), 'run handoff identity or outcome differs from the locked run')
    lock_ref = record(store.root, relative_path(store.root, 'run-lock.json'))
    require(doc['in']['promptRef'] == lock_ref, 'run handoff refers to a different lock file')
    (acceptance, evidence) = ([], {})
    for step in state['completed']:
        for gate in step.get('gates', []):
            acceptance.append({'gate': gate['gateId'], 'evidence': gate['evidence'], 'result': gate['status'] if gate['status'] in ('pass', 'fail') else 'not-verified'})
        for ref in step['outputs']:
            require(evidence.setdefault(ref['path'], ref) == ref, 'conflicting stage output digests')
    acceptance.sort(key=lambda row: (row['gate'], row['evidence']['path']))
    outputs = [evidence[k] for k in sorted(evidence)]
    finals = state.get('finalOutput') or []
    final = next((r for r in finals if r['path'].endswith('/output.json')), finals[0] if finals else None)
    require(out['acceptance'] == acceptance and out['evidence'] == outputs and (out['finalOutput'] == final) and all((row in outputs for row in finals)), 'run handoff gates, stage outputs or final output differ from accepted state')
    verify_files(store.root, outputs + [row['evidence'] for row in acceptance])
    params = lock['input'].get('parameters') or {}
    objective = params.get('objective')
    marker = platform_paths._LEADING_CLIENT_RE.match(objective) if isinstance(objective, str) else None
    (selection, execution) = (lock['selection'], lock['execution'])
    peers = _team_claims(store, state, selection['workflow'])
    return {'runId': state['runId'], 'platform': platform, 'parentRunId': lock.get('parentRunId'), 'lockShaFull': lock_ref['sha256'], 'objectiveClient': marker.group(1) if marker else None, 'objectiveSha256': hashlib.sha256(objective.encode('utf-8')).hexdigest() if isinstance(objective, str) else None, 'handoff': record(store.root, relative_path(store.root, 'run-handoff.json')), 'out': {'outcome': {'status': out['outcome']['status']}, 'lockSha': out['lockSha'], 'acceptance': acceptance, 'finalOutput': final, 'durationMs': out['durationMs']}, 'selection': {'workflow': selection['workflow'], 'agent': selection.get('agent')}, 'effectiveRigor': execution.get('rigor'), 'expandedGraphSha256': execution.get('expandedGraphSha256'), 'checkedOutputs': len(outputs), 'peerClaims': peers}

def _verify_handoff(args, runs_root, state):
    from jsonschema.exceptions import ValidationError
    from runtime_core import Store
    spec = platform_paths.ENDS[args.end]
    try:
        store = Store(runs_root / args.run_id, platform_paths.Contracts(spec['contracts'], spec['scanner']))
        return _handoff_receipt(store, state, args.end)
    except platform_paths.ps.Reject:
        raise
    except platform_paths.Rejected as exc:
        raise platform_paths.ps.Reject(exc.code, str(exc)) from exc
    except ValidationError as exc:
        raise platform_paths.ps.Reject('INVALID_STATE', 'run handoff does not satisfy its schema') from exc
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise platform_paths.ps.Reject('INVALID_STATE', 'run handoff or evidence is unavailable or invalid') from exc

def _resolve_capture_fn():
    fn = globals().get('memory_capture_after_run')
    if callable(fn):
        return fn
    if __package__:
        import importlib
        return importlib.import_module('.memory_flywheel', __package__).memory_capture_after_run
    return None


def _terminal_workflow_id(runs_root, run_id):
    lock = _read_json_file(Path(runs_root) / run_id / 'run-lock.json')
    if not isinstance(lock, dict):
        return '__none__'
    sel = lock.get('selection')
    wf = sel.get('workflow') if isinstance(sel, dict) else None
    if isinstance(wf, str) and wf.startswith('workflow:'):
        wf = wf.split(':', 1)[1]
    return wf if isinstance(wf, str) and wf else '__none__'


def _maybe_capture_terminal_sidecar(result, args, runs_root, before_state, after_state):
    """Post-commit terminal sidecar hook (#151 §3.1-3.3; NEVER call on read-only ops)."""
    before_st = (before_state or {}).get('status') if isinstance(before_state, dict) else None
    after_st = (after_state or {}).get('status') if isinstance(after_state, dict) else None
    after_err = (after_state or {}).get('error') if isinstance(after_state, dict) else None
    before_rev = (before_state or {}).get('stateRevision') if isinstance(before_state, dict) else None
    after_rev = (after_state or {}).get('stateRevision') if isinstance(after_state, dict) else None
    if not (isinstance(before_rev, int) and not isinstance(before_rev, bool)):
        return
    if not (isinstance(after_rev, int) and not isinstance(after_rev, bool)):
        return
    if after_rev <= before_rev:
        return
    if before_st in ('failed', 'stopped'):
        return
    is_collectable = (after_st == 'failed') or (after_st == 'stopped' and isinstance(after_err, dict) and bool(after_err))
    if not is_collectable:
        return
    capture_fn = _resolve_capture_fn()
    if capture_fn is None:
        return
    summary = {
        'status': after_st,
        'error': after_err,
        'errorCode': after_err.get('code') if isinstance(after_err, dict) else None,
        'sourceEnd': args.end,
        'runId': args.run_id,
        'workflowId': _terminal_workflow_id(runs_root, args.run_id),
        'stageId': '__none__',
        'hadRepair': False,
        'maxAttempt': 1,
        'evidenceFile': None,
    }
    diag = {}
    counts = capture_fn(summary, diag=diag)
    result['memoryCapture'] = {
        'created': int(counts.get('created', 0)),
        'merged': int(counts.get('merged', 0)),
        'skippedQueueFull': int(counts.get('skippedQueueFull', 0)),
        'skippedRejectedByPolicy': int(counts.get('skippedRejectedByPolicy', 0)),
    }
    if diag:
        line = json.dumps({'diag': 'memory-capture', 'errorType': str(diag.get('errorType', 'Error')), 'summary': str(diag.get('summary', ''))[:160]}, ensure_ascii=False)
        try:
            sys.stderr.write(line.replace('\n', ' ') + '\n')
            sys.stderr.flush()
        except OSError:
            pass


def _resolve_recall_fn():
    fn = globals().get('recall_for_objective')
    if callable(fn):
        return fn
    if __package__:
        import importlib
        try:
            return importlib.import_module('.audit_ops', __package__).recall_for_objective
        except Exception:
            return None
    return None


def _recall_for_run(runs_root, run_id, end, fallback_objective=None):
    recall_fn = _resolve_recall_fn()
    if recall_fn is None:
        return ''
    obj = fallback_objective
    if not (isinstance(obj, str) and obj.strip()):
        lock = _read_json_file(Path(runs_root) / run_id / 'run-lock.json') or {}
        params = (lock.get('input') or {}).get('parameters') if isinstance(lock, dict) else None
        obj = params.get('objective') if isinstance(params, dict) else None
    if not (isinstance(obj, str) and obj.strip()):
        return ''
    try:
        val = recall_fn(obj, end)
        return val if isinstance(val, str) else ''
    except Exception:
        return ''


def _run_operation(args, op, payload):
    client = platform_paths._validate_invocation(args.end, getattr(args, 'client', None))
    (runs_root, state) = _checked_run(args)
    if op == 'next':
        recall_txt = _recall_for_run(runs_root, args.run_id, args.end)
        if recall_txt.strip():
            (answer, rc) = _call(op, args.run_id, payload, expected_rev=state.get('stateRevision'), end=args.end, runs_root=runs_root, memory_recall_text=recall_txt)
        else:
            (answer, rc) = _call(op, args.run_id, payload, expected_rev=state.get('stateRevision'), end=args.end, runs_root=runs_root)
    else:
        (answer, rc) = _call(op, args.run_id, payload, expected_rev=state.get('stateRevision'), end=args.end, runs_root=runs_root)
    result = {'command': op, 'ok': rc == 0 and answer.get('ok') is True, 'runId': args.run_id, 'answer': answer}
    if client is not None:
        result['client'] = client
    if answer.get('error'):
        result['error'] = answer['error']
    after = _read_json_file(runs_root / args.run_id / 'state.json') or {}
    result['runStatus'] = after.get('status')
    if op == 'status' and result['ok'] and getattr(args, 'verify_handoff', False):
        if after != answer['result']['state'] or after != state:
            raise platform_paths.ps.Reject('INVALID_STATE', 'run changed during handoff verification')
        result['handoffVerification'] = _verify_handoff(args, runs_root, after)
    changed = after.get('stateRevision') != state.get('stateRevision')
    if op in ('submit', 'stop') and args.project and (result['ok'] or changed):
        _record_step(result, args, runs_root, after, op)
    if op in ('submit', 'stop', 'next', 'delegate'):
        _maybe_capture_terminal_sidecar(result, args, runs_root, state, after)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 3

def _manifest_label(root):
    """资源根的 manifest.version 只作标签（#44：身份 = id + sha256，不再用指针文件）。"""
    manifest = Path(root) / 'manifest.json'
    if not manifest.is_file():
        return None
    try:
        return json.loads(manifest.read_text(encoding='utf-8-sig')).get('version')
    except (OSError, ValueError):
        return None

def _rev(runs_root, run_id):
    try:
        return json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))['stateRevision']
    except Exception:
        return 0
