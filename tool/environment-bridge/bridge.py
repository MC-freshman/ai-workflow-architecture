#!/usr/bin/env python3
# -*- coding: utf-8 -*-

'environment-bridge / bridge.py — 唯一薄桥门面（Map #45 P3）。\n\n所有动词向 stdout 输出单份 UTF-8 `ai-bridge-result/v1` JSON：machine 保留\n下游结构化载荷与错误码，humanSummary/header 由 environment-renderer 渲染。\n只用 Python 3.9 标准库；不导入 harness-adapters、内核或引擎代码。\n'

# GENERATED from tool/environment-bridge/src/ DO NOT EDIT

import argparse

import json

import os

import re

import sys

from pathlib import Path

ROOT_MARKERS = ('tool', 'agent', 'software')

ROOT_MAX_UP = 6

BASE = None

TOOL = None

TERMINAL_STATES = {'succeeded', 'failed', 'stopped', 'blocked'}

KNOWN_VERBS = ['summary', 'menu', 'guard', 'notice', 'env', 'upgrade-check', 'upgrade-apply', 'dispatch', 'next', 'execute', 'submit', 'status', 'stop', 'probe', 'delegate', 'run-trace', 'run-metrics']

CAPABILITY_REASONS = {'missing_capability', 'resource_unavailable', 'selection_out_of_pool', 'permission_denied', 'binding_missing', 'profile_invalid', 'probe_failed', 'render_failed'}

CLIENT_MAP_REL = 'config/client-map.json'

_DISPATCH_VALUES = ('runnable', 'delegated', 'cli', 'control-only')

_STATUS_VALUES = ('active', 'unverified')

_CLIENT_ID_RE = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')

_CLIENT_MAP_CACHE = None

_CLIENT_MAP_ERROR = None

class CliError(Exception):

    def __init__(self, code, message, reason=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.reason = None
        if code == 'CAPABILITY_UNAVAILABLE':
            self.reason = reason if reason in CAPABILITY_REASONS else 'resource_unavailable'

class _Parser(argparse.ArgumentParser):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **dict(kwargs, allow_abbrev=False))

    def error(self, message):
        if any((marker in message for marker in ('argument cmd: invalid choice', 'unrecognized arguments', 'the following arguments are required', 'expected one argument'))):
            raise CliError('VERSION_CONFLICT', '调用面不兼容：' + message)
        raise CliError('INVALID_REQUEST', message)

def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all(((here / marker).is_dir() for marker in ROOT_MARKERS)):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None

def _load_workspace_env():
    raw = os.environ.get('SUNMAO_WORKSPACE')
    if not raw or not raw.strip():
        return None
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    if not resolved.is_dir():
        raise CliError('ROOT_NOT_FOUND', 'SUNMAO_WORKSPACE is not a directory: ' + raw)
    manifest = resolved / 'sunmao.workspace.json'
    if not manifest.is_file():
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'SUNMAO_WORKSPACE has no sunmao.workspace.json: ' + raw)
    try:
        doc = json.loads(manifest.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'sunmao.workspace.json unreadable or invalid: ' + str(exc))
    if not isinstance(doc, dict) or doc.get('schema') != 'sunmao.workspace/v1':
        raise CliError('WORKSPACE_SCHEMA_INVALID', 'workspace schema must be sunmao.workspace/v1')
    engine = doc.get('engine')
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or (not engine.get('version')):
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', 'sunmao.engine.json')
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or ('..' in Path(manifest_name).parts):
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.manifest is invalid')
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        try:
            edoc = json.loads(engine_manifest.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise CliError('WORKSPACE_CONTRACT_INVALID', 'sunmao.engine.json unreadable or invalid: ' + str(exc))
        if not isinstance(edoc, dict) or edoc.get('schema') != 'sunmao.engine/v1':
            raise CliError('WORKSPACE_SCHEMA_INVALID', 'engine schema must be sunmao.engine/v1')
        if edoc.get('version') != engine['version']:
            raise CliError('ENGINE_VERSION_MISMATCH', 'workspace requires engine %s but engine manifest is %s' % (engine['version'], edoc.get('version')))
    return resolved

def _repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    workspace_root = _load_workspace_env()
    env_root = os.environ.get('AI_ROOT')
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all(((resolved / marker).is_dir() for marker in ROOT_MARKERS)):
            raise CliError('ROOT_NOT_FOUND', 'AI_ROOT does not contain tool/, agent/ and software/')
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if workspace_root is None or os.path.normcase(str(resolved)) != os.path.normcase(str(workspace_root)):
                raise CliError('ROOT_CONFLICT', f'AI_ROOT ({resolved}) does not match script workspace root ({script_root}); refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT.')
        return resolved
    if workspace_root is not None:
        return workspace_root
    if script_root is not None:
        return script_root
    raise CliError('ROOT_NOT_FOUND', 'cannot locate repo root containing tool/, agent/ and software/')

def _emit_obj(obj):
    try:
        sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    except (AttributeError, ValueError):
        pass
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + '\n')
    sys.stdout.flush()

def _base():
    if BASE is None:
        raise CliError('ROOT_NOT_FOUND', 'repository root is not resolved')
    return BASE

def _validate_client_map_doc(doc):
    if not isinstance(doc, dict):
        return 'root must be a JSON object'
    if set(doc) != {'schema', 'platforms', 'clients'}:
        return 'unknown or missing top-level field: ' + ','.join(sorted(doc))
    if doc.get('schema') != 'ai-client-map/v1':
        return 'schema must be ai-client-map/v1'
    platforms = doc.get('platforms')
    if not isinstance(platforms, list) or not platforms:
        return 'platforms must be a non-empty array'
    if any((not isinstance(item, str) or not _CLIENT_ID_RE.fullmatch(item) for item in platforms)):
        return 'platforms contains an invalid id'
    if len(set(platforms)) != len(platforms):
        return 'platforms contains a duplicate'
    clients = doc.get('clients')
    if not isinstance(clients, list) or not clients:
        return 'clients must be a non-empty array'
    allowed = {'client', 'platform', 'dispatch', 'status', 'displayName'}
    seen = set()
    for (index, row) in enumerate(clients):
        if not isinstance(row, dict):
            return 'clients[%d] must be an object' % index
        if set(row) - allowed:
            return 'clients[%d] has unknown field: %s' % (index, ','.join(sorted(set(row) - allowed)))
        for key in ('client', 'platform', 'dispatch', 'status'):
            if not isinstance(row.get(key), str) or not row[key]:
                return 'clients[%d].%s must be a non-empty string' % (index, key)
        if 'displayName' in row and (not isinstance(row['displayName'], str) or not row['displayName']):
            return 'clients[%d].displayName must be a non-empty string' % index
        name = row['client']
        if not _CLIENT_ID_RE.fullmatch(name):
            return 'clients[%d].client has an invalid id' % index
        if name in seen:
            return 'duplicate client ' + name
        seen.add(name)
        if row['platform'] not in platforms:
            return 'client %s references unknown platform %s' % (name, row['platform'])
        if row['dispatch'] not in _DISPATCH_VALUES:
            return 'client %s has invalid dispatch %s' % (name, row['dispatch'])
        if row['status'] not in _STATUS_VALUES:
            return 'client %s has invalid status %s' % (name, row['status'])
        if row['dispatch'] == 'runnable' and row['platform'] != name:
            return 'runnable client %s must use platform %s' % (name, name)
        if row['dispatch'] == 'delegated' and row['platform'] == name:
            return 'delegated client %s must use another platform' % name
    return None

def _client_map():
    global _CLIENT_MAP_CACHE, _CLIENT_MAP_ERROR
    if _CLIENT_MAP_CACHE is not None:
        return _CLIENT_MAP_CACHE
    if _CLIENT_MAP_ERROR:
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    path = _base() / 'config' / 'client-map.json'
    try:
        raw = path.read_text(encoding='utf-8-sig')
    except OSError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': missing or unreadable: ' + str(exc)
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': invalid JSON: ' + str(exc)
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    problem = _validate_client_map_doc(doc)
    if problem:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': ' + problem
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    _CLIENT_MAP_CACHE = doc
    return doc

def _default_end():
    """Omitted --end: auto-select single platform only; multi-platform workspace rejects."""
    platforms = _client_map()['platforms']
    if len(platforms) != 1:
        raise CliError('CLIENT_MAP_INVALID', '--end is required: config/client-map.json lists %d platforms (%s)' % (len(platforms), ', '.join(platforms)))
    return platforms[0]

def _validate_platform(end):
    platforms = _client_map()['platforms']
    if end not in platforms:
        raise CliError('INVALID_REQUEST', 'unknown platform "%s"; expected one of: %s' % (end, ', '.join(platforms)))
    return platforms

def _validate_client(end, client):
    if client is None:
        return None
    doc = _client_map()
    rows = {row['client']: row for row in doc['clients']}
    if not isinstance(client, str) or not client or client not in rows:
        raise CliError('INVALID_REQUEST', 'unknown client "%s"; expected one of: %s' % (client, ', '.join(rows)))
    platform = rows[client]['platform']
    if platform != end:
        raise CliError('INVALID_REQUEST', 'client "%s" belongs to platform "%s", not --end "%s"' % (client, platform, end))
    return client

def _validate_invocation(end, client):
    _validate_platform(end)
    return _validate_client(end, client)

import shutil

import subprocess

import tempfile

def _parse_json_output(text):
    text = (text or '').strip()
    if not text:
        return None
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    starts = []
    offset = 0
    for line in text.splitlines(True):
        stripped = line.lstrip()
        if stripped.startswith('{'):
            starts.append(offset + (len(line) - len(stripped)))
        offset += len(line)
    for pos in reversed(starts):
        try:
            (candidate, consumed) = decoder.raw_decode(text[pos:])
            if isinstance(candidate, dict) and (not text[pos + consumed:].strip()):
                return candidate
        except ValueError:
            continue
    for pos in reversed(starts):
        try:
            (candidate, _) = decoder.raw_decode(text[pos:])
            if isinstance(candidate, dict):
                return candidate
        except ValueError:
            continue
    return None

def _kill_proc_tree(proc):
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], capture_output=True, timeout=5)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass

def _run_python(script, argv, env=None, cwd=None, input_text=None, timeout=None):
    merged_env = dict(os.environ if env is None else env)
    merged_env.setdefault('PYTHONUTF8', '1')
    merged_env.setdefault('PYTHONDONTWRITEBYTECODE', '1')
    cmd = [sys.executable, '-B', str(script)] + list(argv)
    if timeout is None:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=merged_env, cwd=cwd, input=input_text)
        return (_parse_json_output(proc.stdout), proc.returncode, proc.stdout, proc.stderr)
    kwargs = {'stdin': subprocess.PIPE if input_text is not None else None, 'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE, 'text': True, 'encoding': 'utf-8', 'env': merged_env, 'cwd': cwd}
    if os.name != 'nt':
        kwargs['start_new_session'] = True
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        (out, err) = proc.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_proc_tree(proc)
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        raise CliError('EXECUTION_TIMEOUT', 'downstream timed out after %ss' % timeout)
    return (_parse_json_output(out), proc.returncode, out, err)

def _kernel(argv, timeout=None):
    script = _base() / 'tool' / 'wf-kernel' / 'kernel.py'
    if not script.is_file():
        raise CliError('CAPABILITY_UNAVAILABLE', 'wf-kernel is missing', reason='resource_unavailable')
    (answer, rc, out, err) = _run_python(script, argv, timeout=timeout)
    if answer is None:
        raise CliError('CAPABILITY_UNAVAILABLE', 'kernel produced no JSON: ' + (err or out or '').strip()[-200:], reason='resource_unavailable')
    if rc and (not answer.get('error')) and ('verdict' not in answer):
        answer['ok'] = False
        answer['error'] = {'code': answer.get('code', 'EXECUTION_FAILED'), 'message': answer.get('message') or answer.get('reason') or 'kernel rejected'}
    return (answer, rc)

def _projector(argv, preview=None):
    script = _base() / 'tool' / 'harness-adapters' / 'projector.py'
    if not script.is_file():
        raise CliError('CAPABILITY_UNAVAILABLE', 'harness-adapters package is missing', reason='resource_unavailable')
    (answer, rc, out, err) = _run_python(script, argv, input_text=preview)
    if answer is None:
        raise CliError('CAPABILITY_UNAVAILABLE', 'harness-adapters returned no JSON: ' + (err or out or '').strip()[-200:], reason='resource_unavailable')
    if rc or not answer.get('ok', True):
        err_obj = answer.get('error') or {}
        raise CliError(err_obj.get('code') or 'VERSION_CONFLICT', err_obj.get('message') or 'harness-adapters rejected', reason=err_obj.get('reason'))
    return (answer, rc)

def _render_event(doc):
    renderer = _base() / 'tool' / 'environment-renderer' / 'render.py'
    if not renderer.is_file():
        return None
    tmp = Path(tempfile.mkdtemp(prefix='bridge-render-'))
    try:
        event_file = tmp / 'event.json'
        with open(str(event_file), 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(doc, ensure_ascii=False))
        render_env = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.run([sys.executable, '-B', str(renderer), '--input', str(event_file)], capture_output=True, text=True, encoding='utf-8', env=render_env)
        text = (proc.stdout or '').strip()
        if proc.returncode != 0 or not text:
            return None
        return text
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def _rejection_summary(code, message, reason=None, phase=None, run_id=None):
    doc = {'schemaVersion': 'ai-run-error/v2.1', 'code': code, 'message': message[:240], 'phase': phase or 'bridge'}
    if code == 'CAPABILITY_UNAVAILABLE' and reason:
        doc['reason'] = reason
    if run_id:
        doc['runId'] = run_id
    return _render_event(doc)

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
    _emit_obj(_make_result(command, False, machine, summary))
    return 2

def _state(project, state_root):
    if not project:
        return None
    root = Path(state_root).resolve()
    if project in ('.', '..') or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', project) or (root / project).resolve() != root / project:
        raise CliError('INVALID_REQUEST', 'invalid project id')
    path = root / project / 'state.json'
    if path.resolve() != path:
        raise CliError('INVALID_REQUEST', 'project state must not redirect')
    if not path.is_file():
        return None
    try:
        state = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise CliError('INVALID_STATE', 'project state is not readable JSON') from exc
    if not isinstance(state, dict) or type(state.get('rev')) is not int or state.get('projectId', project) != project:
        raise CliError('INVALID_STATE', 'project identity or revision is invalid')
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
        prev_terminal = prev.get('state') in TERMINAL_STATES
        cur_terminal = item.get('state') in TERMINAL_STATES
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
        item['current'] = item.get('state') not in TERMINAL_STATES and item.get('state') != 'unknown'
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
    state_root = args.state_root or str(_base() / 'share' / 'projects')
    state = _state(args.project, state_root)
    anchor = _anchor(args.project, state, args.anchor_state_rev)
    if not args.project:
        question = {'schemaVersion': 'ai-summary-event/v1', 'event': 'agent-question', 'topic': '需要项目编号', 'pendingDecision': '选择要继续的项目', 'detailRef': 'summary --project <id>'}
        summary = _render_event(question) or _fallback_summary('还没有选择项目。', '缺少项目编号。', '请指定项目编号，未确认时停止。', 'summary --project <id>')
        _emit_obj(_make_result('summary', True, {'command': 'summary', 'ok': True, 'project': None, 'anchor': anchor, 'runs': [], 'question': question}, summary))
        return 0
    if state is None:
        return _emit_error('summary', CliError('UNKNOWN_PROJECT', 'no state for ' + str(args.project)), answer={'project': args.project, 'anchor': anchor})
    runs = _runs(state)
    if any((item.get('current') for item in runs)) or any((item.get('state') in TERMINAL_STATES for item in runs)):
        next_step = '需要细节就说「详情」并带引用'
    elif runs:
        next_step = '有运行记录但终态未知：先看运行记录再判断'
    else:
        next_step = '还没有任务记录'
    event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'status-query', 'projectId': args.project, 'stateRev': state.get('rev'), 'runs': runs, 'nextStep': next_step}
    summary = _render_event(event) or _fallback_summary('项目状态可读。', '没有新的拒绝或升级提示。', next_step, '项目 ' + str(args.project) + ' · 状态版本 ' + str(state.get('rev')))
    machine = {'command': 'summary', 'ok': True, 'project': args.project, 'anchor': anchor, 'header': _header(args.project, state, next_step), 'summary': summary, 'stateRev': state.get('rev'), 'briefRev': state.get('rev'), 'runs': runs, 'brief': _brief(state), 'environment': state.get('environment')}
    _emit_obj(_make_result('summary', True, machine, summary, machine['header']))
    return 0

def cmd_menu(args):
    (answer, rc) = _kernel(['menu'])
    machine = {'command': 'menu', 'ok': bool(answer.get('ok', True)), 'count': answer.get('count'), 'items': answer.get('items')}
    _emit_obj(_make_result('menu', machine['ok'], machine))
    return 0 if machine['ok'] else 2

def cmd_guard(args):
    if args.memory_check:
        argv = ['memory-check']
        if args.memory_root:
            argv += ['--memory-root', args.memory_root]
        (answer, rc) = _kernel(argv)
        if rc or answer.get('ok') is False:
            err = answer.get('error')
            if not isinstance(err, dict):
                err = {'code': 'INVALID_REQUEST', 'message': str(err or answer.get('status'))}
                answer['error'] = err
            return _emit_error('guard', CliError(err.get('code') or 'INVALID_REQUEST', err.get('message') or answer.get('status') or 'memory check failed'), answer=answer)
        _emit_obj(_make_result('guard', True, answer))
        return 0
    if not args.path:
        raise CliError('INVALID_REQUEST', 'guard requires --path or --memory-check')
    if not args.policy:
        raise CliError('INVALID_REQUEST', 'guard requires explicit --policy; default policy lives in read-only runtime')
    (answer, rc) = _kernel(['guard', '--path', args.path, '--policy', args.policy])
    ok = answer.get('verdict') == 'ALLOWED'
    machine = {'command': 'guard', 'ok': ok, 'path': answer.get('path'), 'verdict': answer.get('verdict'), 'matched': answer.get('matched'), 'policy': answer.get('policy')}
    if not ok:
        err = answer.get('error')
        if isinstance(err, dict):
            return _emit_error('guard', CliError(err.get('code') or 'INVALID_REQUEST', err.get('message') or 'guard failed'), answer=machine)
        return _emit_error('guard', CliError('UNAUTHORIZED', '写策略未授权该路径。'), answer=machine)
    _emit_obj(_make_result('guard', True, machine))
    return 0

def _notice(text, detail_ref):
    event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'environment-notice', 'text': text, 'notice': text, 'detailRef': detail_ref}
    return (event, ' '.join((_render_event(event) or '环境变化：' + text).splitlines())[:80])

def cmd_notice(args):
    (event, line) = _notice(args.text, args.detail_ref)
    machine = {'command': 'notice', 'ok': True, 'event': event, 'line': line}
    _emit_obj(_make_result('notice', True, machine, human_summary=line))
    return 0

def cmd_env(args):
    if args.action == 'upgrade':
        if args.ident is None:
            raise CliError('INVALID_REQUEST', 'env --action upgrade requires --ident')
        argv = ['env-upgrade', '--project', args.project, '--end', args.end]
        if args.ident is not None:
            argv += ['--ident', args.ident]
    elif args.action == 'rollback':
        argv = ['env-rollback', '--project', args.project, '--end', args.end]
    elif args.profile:
        argv = ['profile', '--project', args.project, '--file', args.profile, '--end', args.end]
        if args.ident is not None:
            argv += ['--ident', args.ident]
    else:
        if not args.follow_current and args.ident is None:
            raise CliError('INVALID_REQUEST', 'env requires --ident unless --follow-current is set')
        argv = ['env', '--project', args.project, '--end', args.end]
        if args.ident is not None:
            argv += ['--ident', args.ident]
        if args.follow_current:
            argv.append('--follow-current')
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = _kernel(argv)
    if answer.get('error'):
        err = answer['error']
        raise CliError(err.get('code', 'INVALID_REQUEST'), err.get('message', 'env failed'))
    machine = {'command': 'env', 'action': 'profile' if args.profile else args.action, 'ok': bool(answer.get('ok', True)), 'answer': answer}
    _emit_obj(_make_result('env', machine['ok'], machine))
    return 0 if machine['ok'] else 2

def cmd_upgrade_check(args):
    if args.shell:
        (plan, rc) = _projector(['plan', '--shell', args.shell])
        machine = dict(plan)
        machine['command'] = 'upgrade-check'
        upgrade_available = any((item.get('action') not in ('noop', None) for item in plan.get('diff') or [])) or plan['from'].get('status') != 'in-sync'
        human_summary = None
        status = plan['from'].get('status')
        if status == 'local-tamper':
            return _emit_error('upgrade-check', CliError('VERSION_CONFLICT', 'local-tamper：入口内容或注册项与受管投射不符，请先核对差异。'), 'upgrade', answer=machine)
        if status == 'stale-upstream':
            ref = 'bridge.py upgrade-check --shell ' + args.shell
            (_, human_summary) = _notice('入口有更新，请核对 ' + ref, ref)
        elif upgrade_available:
            rollback_point = 'inbox/backup/harness-shell-vault/' + args.shell
            try:
                host_file = _base() / 'tool' / 'harness-adapters' / 'hosts' / (args.shell + '.json')
                if host_file.is_file():
                    slot = json.loads(host_file.read_text(encoding='utf-8')).get('rollbackSlot') or {}
                    slot_path = slot.get('path')
                    if isinstance(slot_path, str) and slot_path:
                        rollback_point = slot_path
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                pass
            event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'upgrade-available', 'shellId': args.shell, 'changeCount': sum((d.get('action') not in ('noop', None) for d in plan.get('diff') or [])), 'currentVersion': str(plan['from'].get('status') or '未记录'), 'latestVersion': str(plan['to'].get('sourceSha256', ''))[:12], 'changelogRef': 'projector.py plan --shell ' + args.shell, 'rollbackPoint': rollback_point}
            human_summary = _render_event(event) or _fallback_summary('入口需要同步。', '受管文件与投射结果不同。', '核对差异并取得本次授权。', event['changelogRef'])
        _emit_obj(_make_result('upgrade-check', True, machine, human_summary))
        return 0
    argv = ['upgrade-check', '--project', args.project, '--end', args.end, '--session', args.session]
    if args.ident is not None:
        argv += ['--ident', args.ident]
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = _kernel(argv)
    if answer.get('error'):
        err = answer['error']
        raise CliError(err.get('code', 'INVALID_REQUEST'), err.get('message', 'upgrade-check failed'))
    human_summary = None
    if answer.get('prompt'):
        event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'upgrade-available', 'currentVersion': answer.get('current'), 'latestVersion': answer.get('latest'), 'changelogRef': 'upgrade-check --project ' + str(args.project)}
        human_summary = _render_event(event)
    machine = dict(answer)
    machine['command'] = 'upgrade-check'
    _emit_obj(_make_result('upgrade-check', True, machine, human_summary))
    return 0

def cmd_upgrade_apply(args):
    if args.shell:
        if args.rollback:
            argv = ['apply', '--shell', args.shell, '--rollback']
        else:
            argv = ['apply', '--shell', args.shell, '--source', args.source or '', '--renderer', args.renderer or '']
            if args.overwrite_tamper:
                argv.append('--overwrite-tamper')
            if args.retire_shadows:
                argv.append('--retire-shadows')
        preview = None
        if not args.rollback:
            if sys.stdin is None or sys.stdin.isatty():
                raise CliError('VERSION_CONFLICT', '需通过标准输入交接本次 upgrade-check 的原始 JSON')
            preview = sys.stdin.read(4 * 1024 * 1024 + 1)
            if not preview.strip() or len(preview) > 4 * 1024 * 1024:
                raise CliError('VERSION_CONFLICT', '预览缺失或过大，请重新预览')
        (answer, rc) = _projector(argv, preview)
        machine = dict(answer)
        machine['command'] = 'upgrade-apply'
        _emit_obj(_make_result('upgrade-apply', True, machine))
        return 0
    if args.ident is None:
        raise CliError('INVALID_REQUEST', 'upgrade-apply --project requires --ident')
    argv = ['upgrade-apply', '--project', args.project, '--end', args.end]
    if args.ident is not None:
        argv += ['--ident', args.ident]
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = _kernel(argv)
    if answer.get('error'):
        exc = CliError(answer['error'].get('code', 'INVALID_REQUEST'), answer['error'].get('message', 'upgrade-apply failed'))
        return _emit_error('upgrade-apply', exc, 'upgrade')
    machine = dict(answer)
    machine['command'] = 'upgrade-apply'
    _emit_obj(_make_result('upgrade-apply', bool(answer.get('ok', True)), machine))
    return 0

def cmd_dispatch(args):
    _validate_invocation(args.end, args.client)
    argv = ['dispatch', '--project', args.project, '--ident', args.ident, '--mode', args.mode, '--end', args.end, '--objective', args.objective, '--rigor', args.rigor]
    if args.client is not None:
        argv += ['--client', args.client]
    if args.runs_root:
        argv += ['--runs-root', args.runs_root]
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = _kernel(argv)
    if not answer.get('ok'):
        if getattr(args, 'client', None) is not None and 'client' not in answer:
            answer = dict(answer, client=args.client)
        err = answer.get('error') or {}
        exc = CliError(err.get('code', answer.get('code', 'EXECUTION_FAILED')), err.get('message', answer.get('reason', 'dispatch failed')), err.get('reason'))
        return _emit_error('dispatch', exc, 'dispatch', answer.get('runId'), answer)
    machine = dict(answer)
    machine['command'] = 'dispatch'
    header = None
    if args.project:
        header = ['项目 ' + args.project + ' · run ' + str(answer.get('runId')), '模式：' + args.mode + ' · 资源 ' + str(answer.get('workflow')), '下一步：' + ('已取得阶段任务' if answer.get('task') else '运行状态 ' + str(answer.get('runStatus')))]
    _emit_obj(_make_result('dispatch', True, machine, header=header))
    return 0

def _terminal_summary(command, answer, run_id):
    status = answer.get('runStatus')
    if command in ('submit', 'stop') and status in TERMINAL_STATES:
        sync = answer.get('projectSync') or {}
        revision = sync.get('stateRev') if sync.get('ok') else None
        next_step = '项目已回写到修订 ' + str(revision) + '，可用 summary 核对。' if revision is not None else '请核对项目回写结果。'
        extra = {'workflowName': '运行', 'nextStep': next_step, 'detailRef': 'status --run-id ' + str(run_id)}
        if command == 'stop' and status == 'stopped':
            extra['reason'] = '已按本次请求停止，未记为成功。'
        event = {'schemaVersion': 'ai-run-event/v1.2', 'type': status, 'status': status, 'runId': run_id, 'x-summary': extra}
        return _render_event(event) or _fallback_summary('运行已结束。', '状态为 ' + status, next_step, run_id)
    return None

def _run_step(args, command, kernel_sub, extra_argv=None, check_peer=False):
    _validate_invocation(args.end, getattr(args, 'client', None))
    if check_peer:
        caps_path = _base() / args.end / 'bridge' / 'capabilities.json'
        peer = False
        try:
            caps = json.loads(caps_path.read_text(encoding='utf-8-sig'))
            peer = (caps.get('checks') or {}).get('peerDispatch') is True
        except (OSError, ValueError):
            peer = False
        if not peer:
            raise CliError('CAPABILITY_UNAVAILABLE', 'peerDispatch is not declared by platform ' + str(args.end), reason='missing_capability')
    argv = [kernel_sub, '--run-id', args.run_id, '--end', args.end]
    if getattr(args, 'client', None) is not None:
        argv += ['--client', args.client]
    if getattr(args, 'project', None):
        argv += ['--project', args.project]
    if getattr(args, 'runs_root', None):
        argv += ['--runs-root', args.runs_root]
    if getattr(args, 'state_root', None):
        argv += ['--state-root', args.state_root]
    if extra_argv:
        argv += extra_argv
    (answer, rc) = _kernel(argv)
    if not answer.get('ok'):
        if getattr(args, 'client', None) is not None and 'client' not in answer:
            answer = dict(answer, client=args.client)
        err = answer.get('error') or {}
        exc = CliError(err.get('code', answer.get('code', 'EXECUTION_FAILED')), err.get('message', answer.get('reason', command + ' failed')), err.get('reason'))
        return _emit_error(command, exc, 'step', args.run_id, answer)
    machine = dict(answer)
    machine['command'] = command
    summary = _terminal_summary(command, answer, args.run_id)
    _emit_obj(_make_result(command, True, machine, summary))
    return 0

def cmd_next(args):
    return _run_step(args, 'next', 'run-next')

def cmd_execute(args):
    extra = []
    if args.tool:
        extra += ['--tool', args.tool]
    if args.review:
        extra += ['--review', args.review]
    return _run_step(args, 'execute', 'execute', extra)

def cmd_submit(args):
    return _run_step(args, 'submit', 'run-submit', ['--payload', args.payload])

def cmd_status(args):
    extra = ['--verify-handoff'] if getattr(args, 'verify_handoff', False) else []
    return _run_step(args, 'status', 'run-status', extra)

def cmd_stop(args):
    return _run_step(args, 'stop', 'run-stop', ['--reason', args.reason])

def cmd_delegate(args):
    return _run_step(args, 'delegate', 'run-delegate', ['--payload', args.payload], check_peer=True)

def _run_audit_view(args, command):
    _validate_invocation(args.end, args.client)
    argv = [command, '--end', args.end, '--projection', args.projection]
    if args.runs_root:
        argv += ['--runs-root', args.runs_root]
    if command == 'run-trace':
        argv += ['--run-id', args.run_id, '--max-nodes', str(args.max_nodes)]
    else:
        if args.window_start_ms is not None:
            argv += ['--window-start-ms', str(args.window_start_ms)]
        if args.window_end_ms is not None:
            argv += ['--window-end-ms', str(args.window_end_ms)]
        if args.as_of_ms is not None:
            argv += ['--as-of-ms', str(args.as_of_ms)]
    (answer, rc) = _kernel(argv, timeout=30)
    machine = dict(answer)
    machine['command'] = command
    if rc or answer.get('ok') is not True:
        err = answer.get('error') or {}
        exc = CliError(err.get('code', answer.get('code', 'EXECUTION_FAILED')), err.get('message', answer.get('reason', command + ' failed')), err.get('reason'))
        return _emit_error(command, exc, 'audit', getattr(args, 'run_id', None), machine)
    _emit_obj(_make_result(command, True, machine))
    return 0

def cmd_run_trace(args):
    return _run_audit_view(args, 'run-trace')

def cmd_run_metrics(args):
    return _run_audit_view(args, 'run-metrics')

def cmd_probe(args):
    probe_root = _base() / 'tool' / 'environment-probe'
    if not probe_root.is_dir():
        raise CliError('CAPABILITY_UNAVAILABLE', 'environment-probe is missing', reason='resource_unavailable')
    argv = [args.probe_command]
    if args.state_dir:
        argv += ['--state-dir', args.state_dir]
    for (key, flag) in (('trigger', '--trigger'), ('fixture', '--fixture'), ('harness', '--harness'), ('interpreters', '--interpreters'), ('now', '--now'), ('probe', '--probe'), ('environment', '--environment'), ('run_lock', '--run-lock'), ('render_manifest', '--render-manifest'), ('spec', '--spec'), ('render_root', '--render-root'), ('kind', '--kind'), ('approver', '--approver'), ('reason', '--reason'), ('run_dir', '--run-dir')):
        value = getattr(args, key, None)
        if value:
            argv += [flag, value]
    for value in args.native or []:
        argv += ['--native', value]
    for value in args.mcp or []:
        argv += ['--mcp', value]
    env = dict(os.environ)
    env['PYTHONPATH'] = str(probe_root) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    proc = subprocess.run([sys.executable, '-B', '-m', 'environment_probe'] + argv, capture_output=True, text=True, encoding='utf-8', env=env, cwd=str(probe_root))
    parsed = _parse_json_output(proc.stdout)
    ok = proc.returncode == 0 and (not (isinstance(parsed, dict) and parsed.get('envelope')))
    if not ok:
        reason = 'probe_failed'
        if isinstance(parsed, dict):
            err = parsed.get('error') if isinstance(parsed.get('error'), dict) else {}
            if err.get('reason') in CAPABILITY_REASONS:
                reason = err['reason']
        exc = CliError('CAPABILITY_UNAVAILABLE', 'environment-probe failed: ' + (proc.stderr or proc.stdout or '').strip()[-180:], reason=reason)
        machine = {'ok': False, 'command': 'probe', 'error': {'code': exc.code, 'message': exc.message, 'reason': reason}, 'result': parsed}
        summary = _rejection_summary(exc.code, exc.message, reason, 'probe')
        _emit_obj(_make_result('probe', False, machine, summary))
        return 2
    machine = {'ok': True, 'command': 'probe', 'result': parsed}
    _emit_obj(_make_result('probe', True, machine))
    return 0

BRIDGE_EPILOG = 'grouped commands\n  Core / Lifecycle:\n    summary, menu, guard, notice, env, upgrade-check, upgrade-apply\n  Run / Dispatch:\n    dispatch, next, execute, submit, status, stop, delegate\n  Audit / Inspection:\n    run-trace, run-metrics, probe\n\nquickstart\n  1. python -B tool/environment-bridge/bridge.py summary\n  2. python -B tool/environment-bridge/bridge.py dispatch --project <id> --ident <id> --mode workflow --end <platform> --client <client> --objective "<text>"\n  3. python -B tool/environment-bridge/bridge.py status --run-id <run-id> --end <platform> --client <client>'

RUN_VERB_HELP = {'next': 'Run: advance a run to its next stage', 'execute': 'Run: execute a prepared run action', 'submit': 'Run: submit a run result', 'status': 'Run: show run status and handoff state', 'stop': 'Run: stop a run', 'delegate': 'Run: record delegated handoff for a run'}

def _build_parser():
    parser = _Parser(prog='bridge.py', description='environment-bridge CLI (ai-bridge-result/v1 JSON on stdout)', formatter_class=argparse.RawDescriptionHelpFormatter, epilog=BRIDGE_EPILOG)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sp = sub.add_parser('summary', help='Core: render the four-part bridge summary')
    sp.add_argument('--project', default=None)
    sp.add_argument('--state-root', default=None)
    sp.add_argument('--anchor-state-rev', type=int, default=None)
    sp.add_argument('--tmp-dir', default=None)
    sp.set_defaults(func=cmd_summary)
    sub.add_parser('menu', help='Core: show the bridge menu').set_defaults(func=cmd_menu)
    gp = sub.add_parser('guard', help='Core: check a write path against policy')
    gp.add_argument('--path', default=None)
    gp.add_argument('--policy', default=None)
    gp.add_argument('--memory-check', action='store_true')
    gp.add_argument('--memory-root', default=None)
    gp.set_defaults(func=cmd_guard)
    np_ = sub.add_parser('notice', help='Core: emit a notice')
    np_.add_argument('--text', required=True)
    np_.add_argument('--detail-ref', default=None)
    np_.add_argument('--tmp-dir', default=None)
    np_.set_defaults(func=cmd_notice)
    ep = sub.add_parser('env', help='Core: view/upgrade/rollback project environment')
    ep.add_argument('--project', required=True)
    ep.add_argument('--ident', default=None)
    ep.add_argument('--end', default=None)
    ep.add_argument('--follow-current', action='store_true')
    ep.add_argument('--action', choices=['view', 'upgrade', 'rollback'], default='view')
    ep.add_argument('--profile', default=None)
    ep.add_argument('--state-root', default=None)
    ep.set_defaults(func=cmd_env)
    uc = sub.add_parser('upgrade-check', help='Core: preview an environment upgrade')
    uc.add_argument('--shell', default=None)
    uc.add_argument('--project', default=None)
    uc.add_argument('--ident', default=None)
    uc.add_argument('--end', default=None)
    uc.add_argument('--session', default='bridge')
    uc.add_argument('--state-root', default=None)
    uc.set_defaults(func=cmd_upgrade_check)
    ua = sub.add_parser('upgrade-apply', help='Core: apply or roll back an environment upgrade')
    ua.add_argument('--shell', default=None)
    ua.add_argument('--source', default=None)
    ua.add_argument('--renderer', default=None)
    ua.add_argument('--overwrite-tamper', action='store_true')
    ua.add_argument('--retire-shadows', action='store_true')
    ua.add_argument('--rollback', action='store_true')
    ua.add_argument('--project', default=None)
    ua.add_argument('--ident', default=None)
    ua.add_argument('--end', default=None)
    ua.add_argument('--state-root', default=None)
    ua.set_defaults(func=cmd_upgrade_apply)
    dp = sub.add_parser('dispatch', help='Run: dispatch workflow/agent/team run')
    dp.add_argument('--project', required=True)
    dp.add_argument('--ident', required=True)
    dp.add_argument('--mode', required=True, choices=['workflow', 'agent', 'team'])
    dp.add_argument('--end', default=None)
    dp.add_argument('--objective', required=True)
    dp.add_argument('--rigor', choices=('fast', 'balanced', 'full'), default='balanced')
    dp.add_argument('--client', default=None)
    dp.add_argument('--runs-root', default=None)
    dp.add_argument('--state-root', default=None)
    dp.set_defaults(func=cmd_dispatch)
    for (name, func, needs_payload, is_exec) in (('next', cmd_next, False, False), ('execute', cmd_execute, False, True), ('submit', cmd_submit, True, False), ('status', cmd_status, False, False), ('stop', cmd_stop, False, False), ('delegate', cmd_delegate, True, False)):
        p = sub.add_parser(name, help=RUN_VERB_HELP[name])
        p.add_argument('--run-id', required=True)
        p.add_argument('--end', default=None)
        p.add_argument('--client', default=None)
        p.add_argument('--project', default=None)
        p.add_argument('--runs-root', default=None)
        p.add_argument('--state-root', default=None)
        if needs_payload:
            p.add_argument('--payload', required=True)
        if name == 'status':
            p.add_argument('--verify-handoff', action='store_true', help='verify the closed handoff and accepted evidence')
        if name == 'stop':
            p.add_argument('--reason', default='stop requested')
        if is_exec:
            p.add_argument('--tool', default=None, choices=['render-figure', 'record-visual-review'])
            p.add_argument('--review', default=None)
        p.set_defaults(func=func)
    rt = sub.add_parser('run-trace', help='Audit: inspect a run trace')
    rt.add_argument('--end', default=None)
    rt.add_argument('--client', required=True)
    rt.add_argument('--run-id', required=True)
    rt.add_argument('--projection', choices=['full', 'narrow'], default='full')
    rt.add_argument('--runs-root', default=None)
    rt.add_argument('--max-nodes', type=int, default=2000)
    rt.set_defaults(func=cmd_run_trace)
    rm = sub.add_parser('run-metrics', help='Audit: inspect run metrics')
    rm.add_argument('--end', default=None)
    rm.add_argument('--client', required=True)
    rm.add_argument('--projection', choices=['full', 'narrow'], default='full')
    rm.add_argument('--runs-root', default=None)
    rm.add_argument('--window-start-ms', type=int, default=None)
    rm.add_argument('--window-end-ms', type=int, default=None)
    rm.add_argument('--as-of-ms', type=int, default=None)
    rm.set_defaults(func=cmd_run_metrics)
    pp = sub.add_parser('probe', help='Audit: run environment probe commands')
    pp.add_argument('probe_command', choices=['probe', 'diff', 'model', 'rerender', 'reprobe', 'action', 'status'])
    pp.add_argument('--state-dir', default=None)
    pp.add_argument('--trigger', default=None)
    pp.add_argument('--fixture', default=None)
    pp.add_argument('--harness', default=None)
    pp.add_argument('--native', action='append', default=[])
    pp.add_argument('--interpreters', default=None)
    pp.add_argument('--mcp', action='append', default=[])
    pp.add_argument('--now', default=None)
    pp.add_argument('--probe', default=None)
    pp.add_argument('--environment', default=None)
    pp.add_argument('--run-lock', dest='run_lock', default=None)
    pp.add_argument('--render-manifest', dest='render_manifest', default=None)
    pp.add_argument('--spec', default=None)
    pp.add_argument('--render-root', dest='render_root', default=None)
    pp.add_argument('--kind', default=None)
    pp.add_argument('--approver', default=None)
    pp.add_argument('--reason', default=None)
    pp.add_argument('--run-dir', dest='run_dir', default=None)
    pp.set_defaults(func=cmd_probe)
    return parser

def main(argv=None):
    global BASE, TOOL
    command = None
    try:
        try:
            BASE = _repo_root()
            TOOL = BASE / 'tool'
        except CliError as exc:
            machine = {'ok': False, 'command': None, 'error': {'code': exc.code, 'message': exc.message}}
            summary = _fallback_summary('桥无法定位仓根，未调用任何下游。', '根解析失败：' + exc.message[:60], '设置 AI_ROOT 或从仓内运行。', exc.code)
            _emit_obj(_make_result(None, False, machine, summary))
            return 2
        raw = list(sys.argv[1:] if argv is None else argv)
        if raw:
            first = raw[0]
            command = first if not first.startswith('-') else None
            if not first.startswith('-') and first not in KNOWN_VERBS:
                raise CliError('VERSION_CONFLICT', '调用面不兼容：未知动词 ' + first)
        parser = _build_parser()
        args = parser.parse_args(raw)
        command = args.cmd
        if hasattr(args, 'end') and args.end is None and (not (args.cmd in ('upgrade-check', 'upgrade-apply') and getattr(args, 'shell', None))):
            args.end = _default_end()
        if args.cmd in ('upgrade-check', 'upgrade-apply'):
            if bool(args.shell) == bool(args.project):
                raise CliError('INVALID_REQUEST', 'choose exactly one of --shell and --project')
            if args.shell and any((t.split('=')[0] in {'--project', '--ident', '--end', '--session', '--state-root'} for t in raw)):
                raise CliError('INVALID_REQUEST', 'shell and project arguments cannot be combined')
        if args.cmd == 'upgrade-apply':
            supplied = {token.split('=')[0] for token in raw}
            risk = supplied & {'--overwrite-tamper', '--retire-shadows', '--source', '--renderer'}
            if args.rollback and risk or (not args.shell and (args.rollback or risk)):
                raise CliError('INVALID_REQUEST', 'rollback, install and project options are exclusive')
        if args.cmd == 'upgrade-apply' and args.shell and (not args.rollback):
            if not args.source or not args.renderer:
                raise CliError('VERSION_CONFLICT', 'upgrade-apply requires --source and --renderer (full 64-hex SHA-256)')
        if args.cmd == 'guard' and (not getattr(args, 'path', None)) and (not getattr(args, 'memory_check', False)):
            raise CliError('INVALID_REQUEST', 'guard requires --path or --memory-check')
        return args.func(args)
    except CliError as exc:
        return _emit_error(command, exc)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        return _emit_error(command, CliError('INTERNAL_ERROR', str(exc)[:200]))

if __name__ == '__main__':
    sys.exit(main())
