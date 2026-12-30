# -*- coding: utf-8 -*-

import hashlib
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

from . import bootstrap
from . import platform_paths
from . import runner_client

_TERMINAL_STATUSES = ('succeeded', 'failed', 'stopped', 'cancelled')
_CLAIMABLE_STATUSES = ('prepared', 'running')

def _read_run_state(runs_root, run_id):
    return json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))

def _claimed_prompt_key(task):
    if isinstance(task, dict) and task.get('action') == 'prompt' and task.get('stageId'):
        return (task['stageId'], task.get('attempt', 1))
    return None

def _unsupported_status(actual_status, run_id=None, scope=None):
    detail = 'Unsupported run status for legacy driver: ' + repr(actual_status)
    payload = {'code': 'UNSUPPORTED_RUN_STATUS', 'message': detail, 'status': actual_status, 'stopCalled': False}
    if run_id is not None:
        payload['runId'] = run_id
    if scope is not None:
        payload['scope'] = scope
    return payload

def _guarded_stop(runs_root, run_id, reason, end, claimed_prompt=None):
    """#143 Q3 rule 2: allow stop ONLY when current state is prepared/running OR matches
    the prompt (stageId, attempt) just claimed in this loop iteration.
    Returns (outcome, info):
      - ('stopped', call_answer) when stop was lawfully sent;
      - ('terminal', status) when re-read saw a terminal state (no stop, no UNSUPPORTED_RUN_STATUS);
      - ('unsupported', payload) when fail-closed with zero stop called.
    """
    cur = _read_run_state(runs_root, run_id)
    cur_status = cur.get('status')
    if cur_status in _TERMINAL_STATUSES:
        return ('terminal', cur_status)
    allowed = cur_status in _CLAIMABLE_STATUSES
    if not allowed and cur_status == 'waiting-for-input' and claimed_prompt is not None:
        active = cur.get('activeAttempt') or {}
        if (active.get('stageId'), active.get('attempt', 1)) == claimed_prompt:
            allowed = True
    if not allowed:
        return ('unsupported', _unsupported_status(cur_status, run_id=run_id))
    (ans, _) = runner_client._call('stop', run_id, {'reason': reason}, expected_rev=cur['stateRevision'], end=end, runs_root=runs_root)
    return ('stopped', ans)

def cmd_pipeline(args):
    """用现有工作流按 --outputs-dir 驱动多阶段执行。"""
    import uuid
    picked = runner_client.select(args.end, args.ident)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    prep = {'platform': args.end, 'parentRunId': None, 'target': {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}, 'parameters': {'objective': args.objective}, 'inputSources': [], 'rigor': args.rigor}
    prep['x-project'] = runner_client._project_payload(args)
    runs_root = Path(args.runs_root).resolve() if args.runs_root is not bootstrap.DEFAULT_RUNS else platform_paths._runs_root(args.end)
    if not platform_paths.is_under(runs_root, bootstrap.BASE / args.end / 'runtime'):
        raise bootstrap.ConfigPathError(str(runs_root), 'runsRoot must belong to the selected platform')
    (answer, _) = runner_client._call('prepare', run_id, prep, end=args.end, runs_root=runs_root)
    if not answer.get('ok'):
        print(json.dumps({'command': 'pipeline', 'stage': 'prepare', 'ok': False, 'error': answer.get('error')}, ensure_ascii=False))
        return 3
    (completed, log, failed, last_claimed_prompt, unsupported) = ([], [], False, None, None)
    for _ in range(args.stages):
        state = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
        entry_status = state.get('status')
        if entry_status in _TERMINAL_STATUSES:
            break
        if entry_status not in _CLAIMABLE_STATUSES:
            unsupported = _unsupported_status(entry_status, run_id=run_id, scope='pipeline')
            log.append(unsupported)
            failed = True
            break
        recall_txt = runner_client._recall_for_run(runs_root, run_id, args.end, fallback_objective=args.objective)
        if recall_txt.strip():
            (nxt, _) = runner_client._call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root, memory_recall_text=recall_txt)
        else:
            (nxt, _) = runner_client._call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
        task = (nxt.get('result') or {}).get('task') or {}
        if not nxt.get('ok') or not task:
            log.append({'next': nxt.get('ok'), 'error': nxt.get('error')})
            if not nxt.get('ok'):
                failed = True
            break
        last_claimed_prompt = _claimed_prompt_key(task)
        (sid, attempt) = (task['stageId'], task.get('attempt', 1))
        body = None
        if args.outputs_dir:
            candidate = Path(args.outputs_dir) / (sid + '.json')
            if candidate.is_file():
                body = json.loads(candidate.read_text(encoding='utf-8-sig'))
        if body is None:
            log.append({'stage': sid, 'skipped': 'no output for stage (provide --outputs-dir/<stageId>.json)'})
            failed = True
            break
        evdir = runs_root / run_id / 'evidence' / sid / str(attempt)
        evdir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(body, ensure_ascii=False, indent=1) + '\n'
        (evdir / 'output.json').write_text(text, encoding='utf-8', newline='\n')
        outputs = [{'path': 'evidence/%s/%d/output.json' % (sid, attempt), 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'size': len(text.encode('utf-8'))}]
        gate_entries = []
        workflow_root = Path(bootstrap.TOOL_ROOT) / picked['workflow']
        plan_path = runs_root / run_id / 'plan.json'
        (gate_defs, stage_gates) = ({}, [])
        if plan_path.is_file():
            plan_obj = json.loads(plan_path.read_text(encoding='utf-8'))
            gate_defs = plan_obj.get('gateDefinitions') or {}
            for stage_row in plan_obj.get('stages') or []:
                if stage_row.get('id') == sid:
                    stage_gates = stage_row.get('gates') or []
                    break
        spec = platform_paths.ENDS[args.end]
        contracts_obj = platform_paths.Contracts(spec['contracts'], spec['scanner'])
        manifest_sha = contracts_obj.hash(outputs)
        gate_failed = None
        for gate_id in stage_gates:
            decl = gate_defs.get(gate_id) or {}
            gate_type = decl.get('type')
            if gate_type == 'output-schema':
                evidence_path = evdir / 'output.json'
                gate_status = 'pass'
                log.append({'gate': gate_id, 'type': gate_type, 'status': 'pass'})
            elif gate_type == 'process':
                argv = []
                for token in decl.get('argv') or []:
                    if token.startswith('workflow:'):
                        argv.append(str(workflow_root / token.split(':', 1)[1]))
                    else:
                        argv.append(token)
                gate_proc = subprocess.run([sys.executable, '-B'] + argv, cwd=str(evdir), capture_output=True, text=True, encoding='utf-8', env=platform_paths._py_env())
                exit_ok = gate_proc.returncode in (decl.get('expectExit') or [0])
                evidence_path = None
                for artifact in decl.get('expectArtifacts') or []:
                    target = artifact.get('target') or ''
                    if target.startswith('evidence:'):
                        candidate = evdir / target.split(':', 1)[1]
                        if candidate.is_file() and candidate.stat().st_size >= int(artifact.get('minBytes') or 0):
                            evidence_path = candidate
                if evidence_path is None:
                    evidence_path = evdir / 'output.json'
                gate_status = 'pass' if exit_ok else 'fail'
                log.append({'gate': gate_id, 'type': gate_type, 'exit': gate_proc.returncode, 'evidence': evidence_path.name, 'tail': (gate_proc.stderr or gate_proc.stdout or '')[-120:]})
            else:
                log.append({'gate': gate_id, 'skipped': 'unsupported gate type ' + str(gate_type)})
                continue
            evidence_bytes = evidence_path.read_bytes()
            gate_entries.append({'gateId': gate_id, 'status': gate_status, 'inputSha256': task['inputSha256'], 'outputManifestSha256': manifest_sha, 'evidence': {'path': 'evidence/%s/%d/%s' % (sid, attempt, evidence_path.name), 'sha256': hashlib.sha256(evidence_bytes).hexdigest(), 'size': len(evidence_bytes)}})
            if gate_status != 'pass':
                gate_failed = gate_id
                break
        if gate_failed:
            log.append({'stage': sid, 'blockedByGate': gate_failed})
            failed = True
            break
        completion = {'stageId': sid, 'attempt': attempt, 'inputSha256': task['inputSha256'], 'artifacts': task.get('artifacts') or [], 'outputs': outputs, 'gates': gate_entries}
        st = _read_run_state(runs_root, run_id)
        (sub, _) = runner_client._call('submit', run_id, completion, expected_rev=st['stateRevision'], end=args.end, runs_root=runs_root)
        log.append({'stage': sid, 'accepted': (sub.get('result') or {}).get('accepted'), 'error': sub.get('error')})
        if not sub.get('ok'):
            failed = True
            break
        last_claimed_prompt = None
        completed.append(sid)
    if unsupported is None:
        (stop_outcome, stop_info) = _guarded_stop(runs_root, run_id, 'pipeline probe finished', args.end, claimed_prompt=last_claimed_prompt)
        if stop_outcome == 'unsupported':
            unsupported = stop_info
            log.append(unsupported)
            failed = True
    final = _read_run_state(runs_root, run_id)
    try:
        platform_paths.ps.init(args.project, args.end)
    except platform_paths.ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    entry = platform_paths.ps.record(args.project, args.end, {'selection': picked, 'runId': run_id, 'completed': completed, 'log': log, 'runStatus': final.get('status')})
    ok = not failed
    out = {'command': 'pipeline', 'ok': ok, 'runId': run_id, 'workflow': picked['workflow'], 'version': picked['version'], 'completed': completed, 'log': log, 'stateRev': entry['rev'], 'runStatus': final.get('status')}
    if unsupported is not None:
        out.update({'code': 'UNSUPPORTED_RUN_STATUS', 'status': unsupported['status'], 'stopCalled': False, 'error': {'code': 'UNSUPPORTED_RUN_STATUS', 'message': unsupported['message']}})
    print(json.dumps(out, ensure_ascii=False))
    return 0 if ok else 3

def _gate_entries_for(run_root, run_id, sid, attempt, task, outputs, workflow_root, end=None):
    """与 cmd_pipeline 同源的通用门禁：读 plan 声明，process/output-schema 分派。"""
    (gate_defs, stage_gates) = ({}, [])
    plan = json.loads((run_root / run_id / 'plan.json').read_text(encoding='utf-8'))
    gate_defs = plan.get('gateDefinitions') or {}
    for stage_row in plan.get('stages') or []:
        if stage_row.get('id') == sid:
            stage_gates = stage_row.get('gates') or []
            break
    target_end = end or platform_paths.ENDS_CURRENT[0]
    spec = platform_paths.ENDS[target_end]
    platform_paths._prepare_runtime(target_end)
    contracts_obj = platform_paths.Contracts(spec['contracts'], spec['scanner'])
    manifest_sha = contracts_obj.hash(outputs)
    entries = []
    for gate_id in stage_gates:
        decl = gate_defs.get(gate_id) or {}
        gate_type = decl.get('type')
        if gate_type == 'output-schema':
            evidence_path = run_root / run_id / 'evidence' / sid / str(attempt) / 'output.json'
            status = 'pass'
        elif gate_type == 'process':
            evdir = run_root / run_id / 'evidence' / sid / str(attempt)
            argv = []
            for token in decl.get('argv') or []:
                argv.append(str(workflow_root / token.split(':', 1)[1]) if token.startswith('workflow:') else token)
            gate_proc = subprocess.run([sys.executable, '-B'] + argv, cwd=str(evdir), capture_output=True, text=True, encoding='utf-8', env=platform_paths._py_env())
            exit_ok = gate_proc.returncode in (decl.get('expectExit') or [0])
            evidence_path = None
            for artifact in decl.get('expectArtifacts') or []:
                target = artifact.get('target') or ''
                if target.startswith('evidence:'):
                    cand = evdir / target.split(':', 1)[1]
                    if cand.is_file() and cand.stat().st_size >= int(artifact.get('minBytes') or 0):
                        evidence_path = cand
            if evidence_path is None:
                evidence_path = evdir / 'output.json'
            status = 'pass' if exit_ok else 'fail'
        else:
            continue
        data = evidence_path.read_bytes()
        entries.append({'gateId': gate_id, 'status': status, 'inputSha256': task['inputSha256'], 'outputManifestSha256': manifest_sha, 'evidence': {'path': 'evidence/%s/%d/%s' % (sid, attempt, evidence_path.name), 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}})
    return entries

