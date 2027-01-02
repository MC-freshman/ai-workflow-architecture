# -*- coding: utf-8 -*-

import json
import os
import subprocess
import sys

from . import paths_client
from . import subproc
from . import summary

def cmd_menu(args):
    (answer, rc) = subproc._kernel(['menu'])
    machine = {'command': 'menu', 'ok': bool(answer.get('ok', True)), 'count': answer.get('count'), 'items': answer.get('items')}
    paths_client._emit_obj(summary._make_result('menu', machine['ok'], machine))
    return 0 if machine['ok'] else 2

def cmd_guard(args):
    if args.memory_check:
        argv = ['memory-check']
        if args.memory_root:
            argv += ['--memory-root', args.memory_root]
        (answer, rc) = subproc._kernel(argv)
        if rc or answer.get('ok') is False:
            err = answer.get('error')
            if not isinstance(err, dict):
                err = {'code': 'INVALID_REQUEST', 'message': str(err or answer.get('status'))}
                answer['error'] = err
            return summary._emit_error('guard', paths_client.CliError(err.get('code') or 'INVALID_REQUEST', err.get('message') or answer.get('status') or 'memory check failed'), answer=answer)
        paths_client._emit_obj(summary._make_result('guard', True, answer))
        return 0
    if not args.path:
        raise paths_client.CliError('INVALID_REQUEST', 'guard requires --path or --memory-check')
    if not args.policy:
        raise paths_client.CliError('INVALID_REQUEST', 'guard requires explicit --policy; default policy lives in read-only runtime')
    (answer, rc) = subproc._kernel(['guard', '--path', args.path, '--policy', args.policy])
    ok = answer.get('verdict') == 'ALLOWED'
    machine = {'command': 'guard', 'ok': ok, 'path': answer.get('path'), 'verdict': answer.get('verdict'), 'matched': answer.get('matched'), 'policy': answer.get('policy')}
    if not ok:
        err = answer.get('error')
        if isinstance(err, dict):
            return summary._emit_error('guard', paths_client.CliError(err.get('code') or 'INVALID_REQUEST', err.get('message') or 'guard failed'), answer=machine)
        return summary._emit_error('guard', paths_client.CliError('UNAUTHORIZED', '写策略未授权该路径。'), answer=machine)
    paths_client._emit_obj(summary._make_result('guard', True, machine))
    return 0

def _notice(text, detail_ref):
    event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'environment-notice', 'text': text, 'notice': text, 'detailRef': detail_ref}
    return (event, ' '.join((subproc._render_event(event) or '环境变化：' + text).splitlines())[:80])

def cmd_notice(args):
    (event, line) = _notice(args.text, args.detail_ref)
    machine = {'command': 'notice', 'ok': True, 'event': event, 'line': line}
    paths_client._emit_obj(summary._make_result('notice', True, machine, human_summary=line))
    return 0

def cmd_env(args):
    if args.action == 'upgrade':
        if args.ident is None:
            raise paths_client.CliError('INVALID_REQUEST', 'env --action upgrade requires --ident')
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
            raise paths_client.CliError('INVALID_REQUEST', 'env requires --ident unless --follow-current is set')
        argv = ['env', '--project', args.project, '--end', args.end]
        if args.ident is not None:
            argv += ['--ident', args.ident]
        if args.follow_current:
            argv.append('--follow-current')
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = subproc._kernel(argv)
    if answer.get('error'):
        err = answer['error']
        raise paths_client.CliError(err.get('code', 'INVALID_REQUEST'), err.get('message', 'env failed'))
    machine = {'command': 'env', 'action': 'profile' if args.profile else args.action, 'ok': bool(answer.get('ok', True)), 'answer': answer}
    paths_client._emit_obj(summary._make_result('env', machine['ok'], machine))
    return 0 if machine['ok'] else 2

def cmd_upgrade_check(args):
    if args.shell:
        (plan, rc) = subproc._projector(['plan', '--shell', args.shell])
        machine = dict(plan)
        machine['command'] = 'upgrade-check'
        upgrade_available = any((item.get('action') not in ('noop', None) for item in plan.get('diff') or [])) or plan['from'].get('status') != 'in-sync'
        human_summary = None
        status = plan['from'].get('status')
        if status == 'local-tamper':
            return summary._emit_error('upgrade-check', paths_client.CliError('VERSION_CONFLICT', 'local-tamper：入口内容或注册项与受管投射不符，请先核对差异。'), 'upgrade', answer=machine)
        if status == 'stale-upstream':
            ref = 'bridge.py upgrade-check --shell ' + args.shell
            (_, human_summary) = _notice('入口有更新，请核对 ' + ref, ref)
        elif upgrade_available:
            rollback_point = 'inbox/backup/harness-shell-vault/' + args.shell
            try:
                host_file = paths_client._base() / 'tool' / 'harness-adapters' / 'hosts' / (args.shell + '.json')
                if host_file.is_file():
                    slot = json.loads(host_file.read_text(encoding='utf-8')).get('rollbackSlot') or {}
                    slot_path = slot.get('path')
                    if isinstance(slot_path, str) and slot_path:
                        rollback_point = slot_path
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                pass
            event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'upgrade-available', 'shellId': args.shell, 'changeCount': sum((d.get('action') not in ('noop', None) for d in plan.get('diff') or [])), 'currentVersion': str(plan['from'].get('status') or '未记录'), 'latestVersion': str(plan['to'].get('sourceSha256', ''))[:12], 'changelogRef': 'projector.py plan --shell ' + args.shell, 'rollbackPoint': rollback_point}
            human_summary = subproc._render_event(event) or summary._fallback_summary('入口需要同步。', '受管文件与投射结果不同。', '核对差异并取得本次授权。', event['changelogRef'])
        paths_client._emit_obj(summary._make_result('upgrade-check', True, machine, human_summary))
        return 0
    argv = ['upgrade-check', '--project', args.project, '--end', args.end, '--session', args.session]
    if args.ident is not None:
        argv += ['--ident', args.ident]
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = subproc._kernel(argv)
    if answer.get('error'):
        err = answer['error']
        raise paths_client.CliError(err.get('code', 'INVALID_REQUEST'), err.get('message', 'upgrade-check failed'))
    human_summary = None
    if answer.get('prompt'):
        event = {'schemaVersion': 'ai-summary-event/v1', 'event': 'upgrade-available', 'currentVersion': answer.get('current'), 'latestVersion': answer.get('latest'), 'changelogRef': 'upgrade-check --project ' + str(args.project)}
        human_summary = subproc._render_event(event)
    machine = dict(answer)
    machine['command'] = 'upgrade-check'
    paths_client._emit_obj(summary._make_result('upgrade-check', True, machine, human_summary))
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
                raise paths_client.CliError('VERSION_CONFLICT', '需通过标准输入交接本次 upgrade-check 的原始 JSON')
            preview = sys.stdin.read(4 * 1024 * 1024 + 1)
            if not preview.strip() or len(preview) > 4 * 1024 * 1024:
                raise paths_client.CliError('VERSION_CONFLICT', '预览缺失或过大，请重新预览')
        (answer, rc) = subproc._projector(argv, preview)
        machine = dict(answer)
        machine['command'] = 'upgrade-apply'
        paths_client._emit_obj(summary._make_result('upgrade-apply', True, machine))
        return 0
    if args.ident is None:
        raise paths_client.CliError('INVALID_REQUEST', 'upgrade-apply --project requires --ident')
    argv = ['upgrade-apply', '--project', args.project, '--end', args.end]
    if args.ident is not None:
        argv += ['--ident', args.ident]
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = subproc._kernel(argv)
    if answer.get('error'):
        exc = paths_client.CliError(answer['error'].get('code', 'INVALID_REQUEST'), answer['error'].get('message', 'upgrade-apply failed'))
        return summary._emit_error('upgrade-apply', exc, 'upgrade')
    machine = dict(answer)
    machine['command'] = 'upgrade-apply'
    paths_client._emit_obj(summary._make_result('upgrade-apply', bool(answer.get('ok', True)), machine))
    return 0

def cmd_dispatch(args):
    paths_client._validate_invocation(args.end, args.client)
    argv = ['dispatch', '--project', args.project, '--ident', args.ident, '--mode', args.mode, '--end', args.end, '--objective', args.objective, '--rigor', args.rigor]
    if args.client is not None:
        argv += ['--client', args.client]
    if args.runs_root:
        argv += ['--runs-root', args.runs_root]
    if args.state_root:
        argv += ['--state-root', args.state_root]
    (answer, rc) = subproc._kernel(argv)
    if not answer.get('ok'):
        if getattr(args, 'client', None) is not None and 'client' not in answer:
            answer = dict(answer, client=args.client)
        err = answer.get('error') or {}
        exc = paths_client.CliError(err.get('code', answer.get('code', 'EXECUTION_FAILED')), err.get('message', answer.get('reason', 'dispatch failed')), err.get('reason'))
        return summary._emit_error('dispatch', exc, 'dispatch', answer.get('runId'), answer)
    machine = dict(answer)
    machine['command'] = 'dispatch'
    header = None
    if args.project:
        header = ['项目 ' + args.project + ' · run ' + str(answer.get('runId')), '模式：' + args.mode + ' · 资源 ' + str(answer.get('workflow')), '下一步：' + ('已取得阶段任务' if answer.get('task') else '运行状态 ' + str(answer.get('runStatus')))]
    paths_client._emit_obj(summary._make_result('dispatch', True, machine, header=header))
    return 0

def _terminal_summary(command, answer, run_id):
    status = answer.get('runStatus')
    if command in ('submit', 'stop') and status in paths_client.TERMINAL_STATES:
        sync = answer.get('projectSync') or {}
        revision = sync.get('stateRev') if sync.get('ok') else None
        next_step = '项目已回写到修订 ' + str(revision) + '，可用 summary 核对。' if revision is not None else '请核对项目回写结果。'
        extra = {'workflowName': '运行', 'nextStep': next_step, 'detailRef': 'status --run-id ' + str(run_id)}
        if command == 'stop' and status == 'stopped':
            extra['reason'] = '已按本次请求停止，未记为成功。'
        event = {'schemaVersion': 'ai-run-event/v1.2', 'type': status, 'status': status, 'runId': run_id, 'x-summary': extra}
        return subproc._render_event(event) or summary._fallback_summary('运行已结束。', '状态为 ' + status, next_step, run_id)
    return None

def _run_step(args, command, kernel_sub, extra_argv=None, check_peer=False):
    paths_client._validate_invocation(args.end, getattr(args, 'client', None))
    if check_peer:
        caps_path = paths_client._base() / args.end / 'bridge' / 'capabilities.json'
        peer = False
        try:
            caps = json.loads(caps_path.read_text(encoding='utf-8-sig'))
            peer = (caps.get('checks') or {}).get('peerDispatch') is True
        except (OSError, ValueError):
            peer = False
        if not peer:
            raise paths_client.CliError('CAPABILITY_UNAVAILABLE', 'peerDispatch is not declared by platform ' + str(args.end), reason='missing_capability')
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
    (answer, rc) = subproc._kernel(argv)
    if not answer.get('ok'):
        if getattr(args, 'client', None) is not None and 'client' not in answer:
            answer = dict(answer, client=args.client)
        err = answer.get('error') or {}
        exc = paths_client.CliError(err.get('code', answer.get('code', 'EXECUTION_FAILED')), err.get('message', answer.get('reason', command + ' failed')), err.get('reason'))
        return summary._emit_error(command, exc, 'step', args.run_id, answer)
    machine = dict(answer)
    machine['command'] = command
    summary = _terminal_summary(command, answer, args.run_id)
    paths_client._emit_obj(summary._make_result(command, True, machine, summary))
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
    paths_client._validate_invocation(args.end, args.client)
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
    (answer, rc) = subproc._kernel(argv, timeout=30)
    machine = dict(answer)
    machine['command'] = command
    if rc or answer.get('ok') is not True:
        err = answer.get('error') or {}
        exc = paths_client.CliError(err.get('code', answer.get('code', 'EXECUTION_FAILED')), err.get('message', answer.get('reason', command + ' failed')), err.get('reason'))
        return summary._emit_error(command, exc, 'audit', getattr(args, 'run_id', None), machine)
    paths_client._emit_obj(summary._make_result(command, True, machine))
    return 0

def cmd_run_trace(args):
    return _run_audit_view(args, 'run-trace')

def cmd_run_metrics(args):
    return _run_audit_view(args, 'run-metrics')

def cmd_probe(args):
    probe_root = paths_client._base() / 'tool' / 'environment-probe'
    if not probe_root.is_dir():
        raise paths_client.CliError('CAPABILITY_UNAVAILABLE', 'environment-probe is missing', reason='resource_unavailable')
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
    parsed = subproc._parse_json_output(proc.stdout)
    ok = proc.returncode == 0 and (not (isinstance(parsed, dict) and parsed.get('envelope')))
    if not ok:
        reason = 'probe_failed'
        if isinstance(parsed, dict):
            err = parsed.get('error') if isinstance(parsed.get('error'), dict) else {}
            if err.get('reason') in paths_client.CAPABILITY_REASONS:
                reason = err['reason']
        exc = paths_client.CliError('CAPABILITY_UNAVAILABLE', 'environment-probe failed: ' + (proc.stderr or proc.stdout or '').strip()[-180:], reason=reason)
        machine = {'ok': False, 'command': 'probe', 'error': {'code': exc.code, 'message': exc.message, 'reason': reason}, 'result': parsed}
        summary = summary._rejection_summary(exc.code, exc.message, reason, 'probe')
        paths_client._emit_obj(summary._make_result('probe', False, machine, summary))
        return 2
    machine = {'ok': True, 'command': 'probe', 'result': parsed}
    paths_client._emit_obj(summary._make_result('probe', True, machine))
    return 0
