# -*- coding: utf-8 -*-

import hashlib
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

from . import bootstrap
from . import platform_paths
from . import runner_client

def cmd_run(args):
    work = platform_paths._work_root(args.end)
    work.mkdir(parents=True, exist_ok=True)
    pin = runner_client._snapshot_pick(args.project)
    picked = runner_client.select(args.end, pin['id'] if pin else args.ident)
    if pin:
        picked['version'] = pin['version']
        picked['source'] = 'environment-snapshot'
    try:
        platform_paths.ps.init(args.project, args.end)
    except platform_paths.ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    before = platform_paths.ps.read(args.project)['rev']
    entry = platform_paths.ps.record(args.project, args.end, {'selection': picked})
    after = platform_paths.ps.read(args.project)['rev']
    canonical = json.dumps(entry['payload'], ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    package = work / (args.project + '-handoff.json')
    package.write_text(json.dumps({'from': args.end, 'to': 'second-end', 'statePath': str(platform_paths.ps.ROOT / args.project / 'state.json'), 'stateRev': after, 'selectionSha256': digest, 'selectionRev': entry['rev']}, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    print(json.dumps({'command': 'run', 'project': args.project, 'workflow': picked['workflow'], 'version': picked['version'], 'source': picked['source'], 'closureCount': picked['closureCount'], 'closureSha256': picked['closureSha256'][:16], 'stateRevBefore': before, 'stateRevAfter': after, 'selectionRev': entry['rev'], 'selectionSha256': digest[:16], 'handoff': str(package)}, ensure_ascii=False))
    return 0

def cmd_dispatch(args):
    """K4：把选版结果变成一次真实的引擎 prepare 调用，并把 run-lock 写进项目状态。"""
    import subprocess
    import uuid
    mode = getattr(args, 'mode', 'workflow')
    requested_client = platform_paths._validate_invocation(args.end, getattr(args, 'client', None))
    runs_root = platform_paths._run_paths(args)
    picked = runner_client.select(args.end, args.ident, mode=mode)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    (objective, effective_client) = platform_paths._apply_client_prefix(args.objective, args.end, requested_client)
    if mode == 'agent':
        target = {'mode': 'agent', 'id': picked.get('agent') or args.ident, 'version': picked['version']}
    else:
        target = {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}
    schema_version = 'ai-run-protocol/v1.3' if args.rigor == 'fast' else 'ai-run-protocol/v1.2'
    body = {'schemaVersion': schema_version, 'kind': 'request', 'operation': 'prepare', 'runId': run_id, 'requestId': 'prepare-' + run_id + '-' + uuid.uuid4().hex[:10], 'idempotencyKey': 'prepare-' + run_id + '-' + uuid.uuid4().hex[:10], 'payload': {'platform': args.end, 'parentRunId': None, 'target': target, 'parameters': {'objective': objective}, 'inputSources': [], 'rigor': args.rigor, 'x-project': runner_client._project_payload(args)}}
    run_dir = platform_paths._request_dir(args.end, run_id)
    req = run_dir / (body['requestId'] + '.json')
    req.write_bytes(json.dumps(body, ensure_ascii=True).encode('utf-8'))
    config = runner_client._runner_config(args.end, run_dir, runs_root)
    try:
        proc = subprocess.run([sys.executable, '-B', str(Path(platform_paths.ENDS[args.end]['runner']) / 'cli.py'), '--config', config, '--request', str(req)], capture_output=True, text=True, encoding='utf-8', env=platform_paths._py_env())
    finally:
        platform_paths._cleanup_tmp_config(config, platform_paths.ENDS[args.end]['config'])
    lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip().startswith('{')]
    if not lines:
        print(json.dumps({'command': 'dispatch', 'ok': False, 'reason': 'no JSON response', 'stderr': (proc.stderr or '')[-300:]}, ensure_ascii=False))
        return 2
    answer = json.loads(lines[-1])
    if proc.returncode or answer.get('ok') is not True:
        print(json.dumps({'command': 'dispatch', 'ok': False, 'error': answer.get('error'), 'runId': run_id}, ensure_ascii=False))
        return 3
    lock_path = runs_root / run_id / 'run-lock.json'
    if not lock_path.is_file():
        print(json.dumps({'command': 'dispatch', 'ok': False, 'code': 'RUN_LOCK_MISSING', 'runId': run_id}, ensure_ascii=False))
        return 3
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest()
    try:
        lock_body = json.loads(lock_path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        lock_body = {}
    expected_root = (runs_root / run_id).resolve()
    actual_root = lock_body.get('runRoot')
    if not isinstance(actual_root, str) or Path(actual_root).resolve() != expected_root:
        print(json.dumps({'command': 'dispatch', 'ok': False, 'code': 'RUN_LOCK_ROOT_MISMATCH', 'runId': run_id}, ensure_ascii=False))
        return 3
    returned_sha = answer.get('lockSha256')
    if returned_sha is None and isinstance(answer.get('result'), dict):
        returned_sha = answer['result'].get('lockSha256')
    canonical_sha = None
    if lock_body:
        canonical_sha = platform_paths.Contracts(platform_paths.ENDS[args.end]['contracts'], platform_paths.ENDS[args.end]['scanner']).hash(lock_body)
    if not canonical_sha or returned_sha != canonical_sha or lock_body.get('runId') != run_id or (lock_body.get('platform') != args.end):
        print(json.dumps({'command': 'dispatch', 'ok': False, 'code': 'RUN_LOCK_SHA_MISMATCH', 'runId': run_id}, ensure_ascii=False))
        return 3
    run_state = runner_client._read_json_file(runs_root / run_id / 'state.json') or {}
    if run_state.get('runId') != run_id or run_state.get('lockSha256') != canonical_sha or (not run_state.get('status')):
        raise platform_paths.ps.Reject('INVALID_STATE', 'prepared state does not match the returned run lock')
    try:
        try:
            platform_paths.ps.init(args.project, args.end)
        except platform_paths.ps.Reject as exc:
            if exc.code != 'PROJECT_EXISTS':
                raise
        record_payload = {'selection': picked, 'runId': run_id, 'lockSha256': lock_sha, 'mode': mode, 'dispatched': True, 'runStatus': run_state.get('status')}
        if effective_client is not None:
            record_payload['client'] = effective_client
        entry = platform_paths.ps.record(args.project, args.end, record_payload)
    except (platform_paths.ps.Reject, OSError) as exc:
        error = {'code': getattr(exc, 'code', 'INVALID_STATE'), 'message': getattr(exc, 'message', str(exc))}
        print(json.dumps({'command': 'dispatch', 'ok': False, 'runId': run_id, 'lockShaFull': lock_sha, 'runStatus': run_state['status'], 'engineAnswerOk': True, 'error': error, 'projectSync': {'ok': False, 'error': error}}, ensure_ascii=False))
        return 3
    task = (answer.get('result') or {}).get('task') if isinstance(answer.get('result'), dict) else None
    result = {'command': 'dispatch', 'ok': True, 'runId': run_id, 'mode': mode, 'kind': picked.get('kind'), 'workflow': picked['workflow'], 'version': picked['version'], 'target': target, 'lockSha256': (lock_sha or '')[:16], 'lockShaFull': lock_sha, 'stateRev': entry['rev'], 'runStatus': run_state.get('status'), 'task': task, 'engineAnswerOk': answer.get('ok')}
    if effective_client is not None:
        result['client'] = effective_client
    print(json.dumps(result, ensure_ascii=False))
    return 0

def cmd_advance(args):
    """K5：prepare（若未建）→ next 认领一个阶段 → 记录 → 停止。"""
    import uuid
    runs_root = Path(args.runs_root).resolve() if args.runs_root else platform_paths._runs_root(args.end)
    if not platform_paths.is_under(runs_root, bootstrap.BASE / args.end / 'runtime'):
        raise bootstrap.ConfigPathError(str(runs_root), 'runsRoot must belong to the selected platform')
    picked = runner_client.select(args.end, args.ident)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    prep_payload = {'platform': args.end, 'parentRunId': None, 'target': {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}, 'parameters': {'objective': args.objective}, 'inputSources': [], 'rigor': args.rigor}
    prep_payload['x-project'] = runner_client._project_payload(args)
    (answer, rc) = runner_client._call('prepare', run_id, prep_payload, end=args.end, runs_root=runs_root)
    if not answer.get('ok'):
        print(json.dumps({'command': 'advance', 'stage': 'prepare', 'ok': False, 'error': answer.get('error')}, ensure_ascii=False))
        return 3
    state = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    (next_answer, rc2) = runner_client._call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
    if not next_answer.get('ok'):
        runner_client._call('stop', run_id, {'reason': 'advance probe abort'}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
        print(json.dumps({'command': 'advance', 'stage': 'next', 'ok': False, 'error': next_answer.get('error')}, ensure_ascii=False))
        return 4
    task = (next_answer.get('result') or {}).get('task') or {}
    reason = (next_answer.get('result') or {}).get('reason')
    lock_path = runs_root / run_id / 'run-lock.json'
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest() if lock_path.is_file() else None
    try:
        platform_paths.ps.init(args.project, args.end)
    except platform_paths.ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    entry = platform_paths.ps.record(args.project, args.end, {'selection': picked, 'runId': run_id, 'lockSha256': lock_sha, 'claimedStage': task.get('stageId'), 'claimedAction': task.get('action'), 'inputSha256': task.get('inputSha256'), 'reason': reason})
    after = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    runner_client._call('stop', run_id, {'reason': 'K5 advance probe finished'}, expected_rev=after['stateRevision'], end=args.end, runs_root=runs_root)
    final = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    print(json.dumps({'command': 'advance', 'ok': True, 'runId': run_id, 'workflow': picked['workflow'], 'version': picked['version'], 'claimedStage': task.get('stageId'), 'claimedAction': task.get('action'), 'inputSha256': (task.get('inputSha256') or '')[:16], 'reason': reason, 'stateRev': entry['rev'], 'runStatusAfterStop': final.get('status')}, ensure_ascii=False))
    return 0

def cmd_submitprobe(args):
    """K6 探针：prepare → next 认领 → submit 一个空完成 → 报告下一阶段 → 停止。"""
    import uuid
    runs_root = Path(args.runs_root).resolve() if args.runs_root else platform_paths._runs_root(args.end)
    if not platform_paths.is_under(runs_root, bootstrap.BASE / args.end / 'runtime'):
        raise bootstrap.ConfigPathError(str(runs_root), 'runsRoot must belong to the selected platform')
    picked = runner_client.select(args.end, args.ident)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    prep = {'platform': args.end, 'parentRunId': None, 'target': {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}, 'parameters': {'objective': args.objective}, 'inputSources': [], 'rigor': args.rigor}
    if getattr(args, 'project', None):
        prep['x-project'] = runner_client._project_payload(args)
    (answer, _) = runner_client._call('prepare', run_id, prep, end=args.end, runs_root=runs_root)
    if not answer.get('ok'):
        print(json.dumps({'command': 'submitprobe', 'stage': 'prepare', 'ok': False, 'error': answer.get('error')}, ensure_ascii=False))
        return 3
    state = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    (nxt, _) = runner_client._call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
    task = (nxt.get('result') or {}).get('task') or {}
    if not nxt.get('ok') or not task:
        print(json.dumps({'command': 'submitprobe', 'stage': 'next', 'ok': False, 'error': nxt.get('error')}, ensure_ascii=False))
        runner_client._call('stop', run_id, {'reason': 'submit probe abort'}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
        return 4
    stage_id = task['stageId']
    attempt = task.get('attempt', 1)
    evdir = runs_root / run_id / 'evidence' / stage_id / str(attempt)
    evdir.mkdir(parents=True, exist_ok=True)
    evidence_file = evdir / 'output.json'
    body_text = json.dumps({'stage': stage_id, 'status': 'pass', 'summary': '内核 K6 提交探针：认领 INTAKE 并产出合规输出，用于验证 submit 链路', 'objective': '验证内核能提交阶段输出并推进', 'constraints': ['仅探针，不产出业务交付', '提交后立即停止']}, ensure_ascii=False, indent=1) + '\n'
    evidence_file.write_text(body_text, encoding='utf-8', newline='\n')
    rel = 'evidence/%s/%d/output.json' % (stage_id, attempt)
    outputs = [{'path': rel, 'sha256': hashlib.sha256(body_text.encode('utf-8')).hexdigest(), 'size': len(body_text.encode('utf-8'))}]
    completion = {'stageId': stage_id, 'attempt': attempt, 'inputSha256': task['inputSha256'], 'artifacts': [], 'outputs': outputs, 'gates': []}
    state2 = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    (sub, _) = runner_client._call('submit', run_id, completion, expected_rev=state2['stateRevision'], end=args.end, runs_root=runs_root)
    state3 = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    runner_client._call('stop', run_id, {'reason': 'K6 submit probe finished'}, expected_rev=state3['stateRevision'], end=args.end, runs_root=runs_root)
    final = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    result = {'command': 'submitprobe', 'ok': bool(sub.get('ok')), 'runId': run_id, 'claimedStage': task.get('stageId'), 'claimedAction': task.get('action'), 'submitError': None if sub.get('ok') else sub.get('error'), 'accepted': (sub.get('result') or {}).get('accepted'), 'nextReason': (sub.get('result') or {}).get('reason'), 'completedCount': len(final.get('completed') or []), 'runStatusAfterStop': final.get('status')}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if sub.get('ok') else 5

def cmd_run_next(args):
    return runner_client._run_operation(args, 'next', {})

def cmd_run_status(args):
    if getattr(args, 'verify_handoff', False) and (not args.client):
        raise platform_paths.ps.Reject('INVALID_REQUEST', '--verify-handoff requires --client')
    return runner_client._run_operation(args, 'status', {})

def cmd_run_stop(args):
    return runner_client._run_operation(args, 'stop', {'reason': args.reason or 'stop requested'})

def cmd_run_submit(args):
    payload = runner_client._read_json_file(args.payload)
    if not isinstance(payload, dict):
        result = {'command': 'submit', 'ok': False, 'runId': args.run_id, 'error': {'code': 'INVALID_REQUEST', 'message': 'payload must be a JSON object'}}
        if getattr(args, 'client', None) is not None:
            result['client'] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    return runner_client._run_operation(args, 'submit', payload)

def cmd_run_delegate(args):
    payload = runner_client._read_json_file(args.payload)
    if not isinstance(payload, dict):
        result = {'command': 'delegate', 'ok': False, 'runId': args.run_id, 'error': {'code': 'INVALID_REQUEST', 'message': 'payload must be a JSON object'}}
        if getattr(args, 'client', None) is not None:
            result['client'] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    return runner_client._run_operation(args, 'delegate', payload)

def cmd_execute(args):
    client = platform_paths._validate_invocation(args.end, getattr(args, 'client', None))
    (runs_root, state) = runner_client._checked_run(args)
    config = runner_client._runner_config(args.end, platform_paths._request_dir(args.end, args.run_id), runs_root)
    cmd = [sys.executable, '-B', str(Path(platform_paths.ENDS[args.end]['runner']) / 'cli.py'), '--config', config, '--execute', args.run_id]
    if getattr(args, 'tool', None):
        cmd += ['--tool', args.tool]
    if getattr(args, 'review', None):
        cmd += ['--review', args.review]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=platform_paths._py_env())
    finally:
        platform_paths._cleanup_tmp_config(config, platform_paths.ENDS[args.end]['config'])
    lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip().startswith('{')]
    answer = None
    if lines:
        try:
            answer = json.loads(lines[-1])
        except ValueError:
            answer = None
    after = runner_client._read_json_file(runs_root / args.run_id / 'state.json', {}) or {}
    result = {'command': 'execute', 'ok': bool(proc.returncode == 0 and answer and answer.get('ok', True)), 'runId': args.run_id, 'runStatus': after.get('status'), 'answer': answer}
    if client is not None:
        result['client'] = client
    if answer is None:
        result['error'] = {'code': 'NO_RESPONSE', 'message': (proc.stderr or '')[-200:]}
    elif answer.get('error'):
        result['error'] = answer['error']
    elif answer.get('exitCode', 0) != 0 or after.get('status') in {'blocked', 'failed'}:
        result['ok'] = False
        result['error'] = after.get('error') or {'code': 'EXECUTION_FAILED', 'message': 'managed execution did not succeed'}
    if args.project and after.get('status') in {'failed', 'blocked', 'stopped', 'succeeded'} and (after.get('stateRevision') != state.get('stateRevision')):
        runner_client._record_step(result, args, runs_root, after, 'execute')
    runner_client._maybe_capture_terminal_sidecar(result, args, runs_root, state, after)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 3
