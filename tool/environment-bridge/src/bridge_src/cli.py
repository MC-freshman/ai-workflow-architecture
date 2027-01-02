# -*- coding: utf-8 -*-

import argparse
import sys

from . import paths_client
from . import summary
from . import verbs

BRIDGE_EPILOG = 'grouped commands\n  Core / Lifecycle:\n    summary, menu, guard, notice, env, upgrade-check, upgrade-apply\n  Run / Dispatch:\n    dispatch, next, execute, submit, status, stop, delegate\n  Audit / Inspection:\n    run-trace, run-metrics, probe\n\nquickstart\n  1. python -B tool/environment-bridge/bridge.py summary\n  2. python -B tool/environment-bridge/bridge.py dispatch --project <id> --ident <id> --mode workflow --end <platform> --client <client> --objective "<text>"\n  3. python -B tool/environment-bridge/bridge.py status --run-id <run-id> --end <platform> --client <client>'

RUN_VERB_HELP = {'next': 'Run: advance a run to its next stage', 'execute': 'Run: execute a prepared run action', 'submit': 'Run: submit a run result', 'status': 'Run: show run status and handoff state', 'stop': 'Run: stop a run', 'delegate': 'Run: record delegated handoff for a run'}

def _build_parser():
    parser = paths_client._Parser(prog='bridge.py', description='environment-bridge CLI (ai-bridge-result/v1 JSON on stdout)', formatter_class=argparse.RawDescriptionHelpFormatter, epilog=BRIDGE_EPILOG)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sp = sub.add_parser('summary', help='Core: render the four-part bridge summary')
    sp.add_argument('--project', default=None)
    sp.add_argument('--state-root', default=None)
    sp.add_argument('--anchor-state-rev', type=int, default=None)
    sp.add_argument('--tmp-dir', default=None)
    sp.set_defaults(func=summary.cmd_summary)
    sub.add_parser('menu', help='Core: show the bridge menu').set_defaults(func=verbs.cmd_menu)
    gp = sub.add_parser('guard', help='Core: check a write path against policy')
    gp.add_argument('--path', default=None)
    gp.add_argument('--policy', default=None)
    gp.add_argument('--memory-check', action='store_true')
    gp.add_argument('--memory-root', default=None)
    gp.set_defaults(func=verbs.cmd_guard)
    np_ = sub.add_parser('notice', help='Core: emit a notice')
    np_.add_argument('--text', required=True)
    np_.add_argument('--detail-ref', default=None)
    np_.add_argument('--tmp-dir', default=None)
    np_.set_defaults(func=verbs.cmd_notice)
    ep = sub.add_parser('env', help='Core: view/upgrade/rollback project environment')
    ep.add_argument('--project', required=True)
    ep.add_argument('--ident', default=None)
    ep.add_argument('--end', default=None)
    ep.add_argument('--follow-current', action='store_true')
    ep.add_argument('--action', choices=['view', 'upgrade', 'rollback'], default='view')
    ep.add_argument('--profile', default=None)
    ep.add_argument('--state-root', default=None)
    ep.set_defaults(func=verbs.cmd_env)
    uc = sub.add_parser('upgrade-check', help='Core: preview an environment upgrade')
    uc.add_argument('--shell', default=None)
    uc.add_argument('--project', default=None)
    uc.add_argument('--ident', default=None)
    uc.add_argument('--end', default=None)
    uc.add_argument('--session', default='bridge')
    uc.add_argument('--state-root', default=None)
    uc.set_defaults(func=verbs.cmd_upgrade_check)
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
    ua.set_defaults(func=verbs.cmd_upgrade_apply)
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
    dp.set_defaults(func=verbs.cmd_dispatch)
    for (name, func, needs_payload, is_exec) in (('next', verbs.cmd_next, False, False), ('execute', verbs.cmd_execute, False, True), ('submit', verbs.cmd_submit, True, False), ('status', verbs.cmd_status, False, False), ('stop', verbs.cmd_stop, False, False), ('delegate', verbs.cmd_delegate, True, False)):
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
    rt.set_defaults(func=verbs.cmd_run_trace)
    rm = sub.add_parser('run-metrics', help='Audit: inspect run metrics')
    rm.add_argument('--end', default=None)
    rm.add_argument('--client', required=True)
    rm.add_argument('--projection', choices=['full', 'narrow'], default='full')
    rm.add_argument('--runs-root', default=None)
    rm.add_argument('--window-start-ms', type=int, default=None)
    rm.add_argument('--window-end-ms', type=int, default=None)
    rm.add_argument('--as-of-ms', type=int, default=None)
    rm.set_defaults(func=verbs.cmd_run_metrics)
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
    pp.set_defaults(func=verbs.cmd_probe)
    return parser

def main(argv=None):
    command = None
    try:
        try:
            paths_client.BASE = paths_client._repo_root()
            paths_client.TOOL = paths_client.BASE / 'tool'
        except paths_client.CliError as exc:
            machine = {'ok': False, 'command': None, 'error': {'code': exc.code, 'message': exc.message}}
            summary = summary._fallback_summary('桥无法定位仓根，未调用任何下游。', '根解析失败：' + exc.message[:60], '设置 AI_ROOT 或从仓内运行。', exc.code)
            paths_client._emit_obj(summary._make_result(None, False, machine, summary))
            return 2
        raw = list(sys.argv[1:] if argv is None else argv)
        if raw:
            first = raw[0]
            command = first if not first.startswith('-') else None
            if not first.startswith('-') and first not in paths_client.KNOWN_VERBS:
                raise paths_client.CliError('VERSION_CONFLICT', '调用面不兼容：未知动词 ' + first)
        parser = _build_parser()
        args = parser.parse_args(raw)
        command = args.cmd
        if hasattr(args, 'end') and args.end is None and not (args.cmd in ('upgrade-check', 'upgrade-apply') and getattr(args, 'shell', None)):
            args.end = paths_client._default_end()
        if args.cmd in ('upgrade-check', 'upgrade-apply'):
            if bool(args.shell) == bool(args.project):
                raise paths_client.CliError('INVALID_REQUEST', 'choose exactly one of --shell and --project')
            if args.shell and any((t.split('=')[0] in {'--project', '--ident', '--end', '--session', '--state-root'} for t in raw)):
                raise paths_client.CliError('INVALID_REQUEST', 'shell and project arguments cannot be combined')
        if args.cmd == 'upgrade-apply':
            supplied = {token.split('=')[0] for token in raw}
            risk = supplied & {'--overwrite-tamper', '--retire-shadows', '--source', '--renderer'}
            if args.rollback and risk or (not args.shell and (args.rollback or risk)):
                raise paths_client.CliError('INVALID_REQUEST', 'rollback, install and project options are exclusive')
        if args.cmd == 'upgrade-apply' and args.shell and (not args.rollback):
            if not args.source or not args.renderer:
                raise paths_client.CliError('VERSION_CONFLICT', 'upgrade-apply requires --source and --renderer (full 64-hex SHA-256)')
        if args.cmd == 'guard' and (not getattr(args, 'path', None)) and (not getattr(args, 'memory_check', False)):
            raise paths_client.CliError('INVALID_REQUEST', 'guard requires --path or --memory-check')
        return args.func(args)
    except paths_client.CliError as exc:
        return summary._emit_error(command, exc)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        return summary._emit_error(command, paths_client.CliError('INTERNAL_ERROR', str(exc)[:200]))

if __name__ == '__main__':
    sys.exit(main())
