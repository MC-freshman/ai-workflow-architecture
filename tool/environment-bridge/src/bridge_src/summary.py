# -*- coding: utf-8 -*-

import json
import re
from pathlib import Path

from . import paths_client
from . import subproc

def _rejection_summary(code, message, reason=None, phase=None, run_id=None):
    doc = {'schemaVersion': 'ai-run-error/v2.1', 'code': code, 'message': message[:240], 'phase': phase or 'bridge'}
    if code == 'CAPABILITY_UNAVAILABLE' and reason:
        doc['reason'] = reason
    if run_id:
        doc['runId'] = run_id
    return subproc._render_event(doc)

def _fallback_summary(happened, why, nxt, evidence):
    return '\n'.join((' '.join(line.splitlines())[:80] for line in ('发生了什么：' + happened, '为什么：' + why, '下一步：' + nxt, '证据：' + evidence)))

def _make_result(command, ok, machine, human_summary=None, header=None):
    out = {'schema': 'ai-bridge-result/v1', 'ok': bool(ok), 'command': command, 'machine': machine}
    if header is not None:
        out['header'] = [' '.join(str(line).splitlines())[:80] for line in header[:3]]
    if human_summary is not None:
        out['humanSummary'] = '\n'.join((line[:80] for line in human_summary.splitlines()[:5]))
    return out

def _emit_error(command, exc, phase='bridge', run_id=None, answer=None):
    machine = dict(answer or {})
    error = dict(machine.get('error') or {})
    error.update(code=exc.code, message=exc.message)
    error.pop('reason', None)
    if exc.reason:
        error['reason'] = exc.reason
    if run_id:
        machine['runId'] = run_id
    machine.update(ok=False, command=command, error=error)
    summary = _rejection_summary(exc.code, exc.message, getattr(exc, 'reason', None), phase, run_id)
    if run_id and summary:
        summary = '\n'.join(['发生了什么：本次操作被拒，请核对已有运行状态。'] + summary.splitlines()[1:])
    if machine.get('projectSync', {}).get('ok') is False:
        summary = _fallback_summary('运行状态为 ' + str(machine.get('runStatus') or '未知') + '，项目回写失败。', exc.message, '先核对运行锁和项目记录，避免重复执行。', exc.code + ' · ' + str(run_id))
    if summary is None:
        summary = _fallback_summary('本次操作未完成，请按证据检查运行状态。', '桥侧校验未通过：' + exc.message[:60], '可以重选、跳过、修环境或停止（默认停）。', exc.code)
    paths_client._emit_obj(_make_result(command, False, machine, summary))
    return 2

def _state(project, state_root):
    if not project:
        return None
    root = Path(state_root).resolve()
    if project in ('.', '..') or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', project) or (root / project).resolve() != root / project:
        raise paths_client.CliError('INVALID_REQUEST', 'invalid project id')
    path = root / project / 'state.json'
    if path.resolve() != path:
        raise paths_client.CliError('INVALID_REQUEST', 'project state must not redirect')
    if not path.is_file():
        return None
    try:
        state = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise paths_client.CliError('INVALID_STATE', 'project state is not readable JSON') from exc
    if not isinstance(state, dict) or type(state.get('rev')) is not int or state.get('projectId', project) != project:
        raise paths_client.CliError('INVALID_STATE', 'project identity or revision is invalid')
    return state

def _runs(state):
    items = []
    for cp in state.get('checkpoints') or []:
        if not isinstance(cp, dict):
            continue
        items.append({'runId': cp.get('taskId'), 'state': cp.get('runStatus') or 'unknown', 'source': 'checkpoint', 'rev': cp.get('rev')})
    for rec in (state.get('recordsArchive') or []) + (state.get('records') or []):
        if not isinstance(rec, dict):
            continue
        payload = rec.get('payload') if isinstance(rec.get('payload'), dict) else {}
        run_id = payload.get('runId')
        if not run_id:
            continue
        selection = payload.get('selection') if isinstance(payload.get('selection'), dict) else {}
        status = payload.get('runStatus') or payload.get('status')
        item = {'runId': run_id, 'state': status or 'unknown', 'source': 'record', 'rev': rec.get('rev')}
        if selection.get('end'):
            item['end'] = selection.get('end')
        completed = payload.get('completed')
        if isinstance(completed, list):
            item['completedCount'] = len(completed)
        if not isinstance(status, str) or not status:
            item['summaryMissing'] = 'no-terminal-state'
        items.append(item)
    (merged, order) = ({}, [])
    for item in items:
        key = item.get('runId')
        if not key:
            continue
        if key not in merged:
            merged[key] = item
            order.append(key)
            continue
        prev = merged[key]
        prev_terminal = prev.get('state') in paths_client.TERMINAL_STATES
        cur_terminal = item.get('state') in paths_client.TERMINAL_STATES
        if prev_terminal and cur_terminal and (prev.get('state') != item.get('state')):
            prev['conflict'] = {prev.get('source'): prev.get('state'), item.get('source'): item.get('state')}
            prev['state'] = 'unknown'
            prev['summaryMissing'] = 'checkpoint-record-conflict'
        elif cur_terminal and (not prev_terminal):
            item['rev'] = max(prev.get('rev') or 0, item.get('rev') or 0)
            merged[key] = item
        elif not prev_terminal and (not cur_terminal) and (not prev.get('conflict')) and ((item.get('rev') or 0) > (prev.get('rev') or 0)):
            merged[key] = dict(prev, **item)
        elif not prev.get('conflict') and prev.get('state') == 'unknown' and (item.get('state') != 'unknown'):
            prev['state'] = item['state']
            prev.pop('summaryMissing', None)
    runs = sorted((merged[key] for key in order), key=lambda it: it.get('rev') or 0, reverse=True)
    for item in runs:
        item['current'] = item.get('state') not in paths_client.TERMINAL_STATES and item.get('state') != 'unknown'
    return runs

def _anchor(project, state, anchor_rev):
    if not project:
        return {'action': 'reinject-ask-project', 'note': '缺少项目编号：重注入摘要并询问项目，不猜。'}
    if state is None:
        return {'action': 'reinject-ask-project', 'note': '项目状态不存在：重注入摘要并询问项目，不猜。'}
    if anchor_rev is None:
        return {'action': 'reinject', 'note': '缺少状态版本锚点：重注入摘要一次。'}
    current = int(state.get('rev', 0))
    if anchor_rev < current:
        return {'action': 'reinject-continue-read', 'note': '状态版本落后：重注入摘要一次；读继续，写前刷新。'}
    if anchor_rev > current:
        return {'action': 'stop-conflict', 'note': '状态版本超前：视为冲突，停下确认，不覆盖。'}
    return {'action': 'continue', 'note': '锚点一致。'}

def _header(project, state, next_step):
    rev = state.get('rev', 0) if state else 'unknown'
    env = (state or {}).get('environment') or {}
    pins = env.get('pins') or []
    goal = '项目 ' + str(project)
    if pins:
        goal += ' · ' + ','.join((str(p.get('id')) + '@' + str(p.get('version')) for p in pins[:3]))
    return ['项目 ' + str(project) + ' · 状态版本 ' + str(rev), '目标：' + goal, '下一步：' + (next_step or '等待指示')]

def _brief(state):
    brief = state.get('brief')
    if isinstance(brief, dict) and brief:
        return brief
    goal = state.get('goal') or state.get('objective') or ''
    return {'目标/范围': [goal] if goal else [], '决策/术语': [], '未决/下一步': [], '变更/对齐': [], '证据/验收': [], '环境/权限': [], '交接说明': []}

def cmd_summary(args):
    state_root = args.state_root or str(paths_client._base() / 'share' / 'projects')
    state = _state(args.project, state_root)
    anchor = _anchor(args.project, state, args.anchor_state_rev)
    if not args.project:
        question = {'schemaVersion': 'ai-summary-event/v1', 'event': 'agent-question', 'topic': '需要项目编号', 'pendingDecision': '选择要继续的项目', 'detailRef': 'summary --project <id>'}
        summary = subproc._render_event(question) or _fallback_summary('还没有选择项目。', '缺少项目编号。', '请指定项目编号，未确认时停止。', 'summary --project <id>')
        paths_client._emit_obj(_make_result('summary', True, {'command': 'summary', 'ok': True, 'project': None, 'anchor': anchor, 'runs': [], 'question': question}, summary))
        return 0
    if state is None:
        return _emit_error('summary', paths_client.CliError('UNKNOWN_PROJECT', 'no state for ' + str(args.project)), answer={'project': args.project, 'anchor': anchor})
    runs = _runs(state)
    if any((item.get('current') for item in runs)) or any((item.get('state') in paths_client.TERMINAL_STATES for item in runs)):
        next_step = '需要细节就说「详情」并带引用'
    elif runs:
        next_step = '有运行记录但终态未知：先看运行记录再判断'
    else:
        next_step = '还没有任务记录'
    event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'status-query', 'projectId': args.project, 'stateRev': state.get('rev'), 'runs': runs, 'nextStep': next_step}
    summary = subproc._render_event(event) or _fallback_summary('项目状态可读。', '没有新的拒绝或升级提示。', next_step, '项目 ' + str(args.project) + ' · 状态版本 ' + str(state.get('rev')))
    machine = {'command': 'summary', 'ok': True, 'project': args.project, 'anchor': anchor, 'header': _header(args.project, state, next_step), 'summary': summary, 'stateRev': state.get('rev'), 'briefRev': state.get('rev'), 'runs': runs, 'brief': _brief(state), 'environment': state.get('environment')}
    paths_client._emit_obj(_make_result('summary', True, machine, summary, machine['header']))
    return 0
