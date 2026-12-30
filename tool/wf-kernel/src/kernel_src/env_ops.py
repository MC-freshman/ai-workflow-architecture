# -*- coding: utf-8 -*-

import json
from pathlib import Path, PureWindowsPath

from . import bootstrap
from . import platform_paths
from . import runner_client

def _missing_ident(cmd, message):
    print(json.dumps({'command': cmd, 'ok': False, 'error': {'code': 'INVALID_REQUEST', 'message': message}}, ensure_ascii=False))
    return 3

def cmd_env(args):
    """T2/P13: open the project environment (auto-pin on first open) and print it."""
    if not args.follow_current and not args.ident:
        return _missing_ident('env', 'env requires --ident unless --follow-current is set')
    try:
        platform_paths.ps.init(args.project, args.end)
    except platform_paths.ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    if args.follow_current:
        (mode, pins) = ('follow-current', [])
    else:
        picked = runner_client.select(args.end, args.ident)
        (mode, pins) = ('pinned', [{'id': picked['workflow'], 'version': picked['version']}])
    (env, changed) = platform_paths.ps.ensure_environment(args.project, pins, Path(platform_paths.ENDS[args.end]['contracts']).name, args.end, mode=mode)
    print(json.dumps({'command': 'env', 'project': args.project, 'changed': changed, 'environment': env}, ensure_ascii=False))
    return 0

def cmd_env_upgrade(args):
    """T2/P15: upgrade the environment snapshot; prior snapshot becomes previous."""
    if not args.ident:
        return _missing_ident('env-upgrade', 'env-upgrade requires --ident')
    picked = runner_client.select(args.end, args.ident)
    env = platform_paths.ps.upgrade_environment(args.project, [{'id': picked['workflow'], 'version': picked['version']}], Path(platform_paths.ENDS[args.end]['contracts']).name, args.end)
    print(json.dumps({'command': 'env-upgrade', 'project': args.project, 'environment': env}, ensure_ascii=False))
    return 0

def cmd_env_rollback(args):
    """T2/P15: swap current and previous."""
    env = platform_paths.ps.rollback_environment(args.project, args.end)
    print(json.dumps({'command': 'env-rollback', 'project': args.project, 'environment': env}, ensure_ascii=False))
    return 0

def _menu():
    """Map 78 #92/#94/#95/#98/#101: default menu reads strictly the four management tables.

    Excludes temporary/declared/disabled entries and never scans unregistered market directories.
    """
    items = []
    root_tool = Path(bootstrap.TOOL_ROOT)
    root_agent = Path(bootstrap.AGENT_ROOT)

    def push(ident, kind, path):
        try:
            rel = path.resolve().relative_to(bootstrap.BASE.resolve()).as_posix()
        except ValueError:
            rel = str(path)
        items.append({'id': ident, 'kind': kind, 'version': runner_client._manifest_label(path), 'path': rel})
    team_reg = runner_client._read_json_file(root_tool / 'team-group' / 'registry.json', {}) or {}
    for row in sorted(team_reg.get('teams') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('enabled', True) is not False and row.get('path'):
            push(row['id'], 'team', root_tool / row['path'])
    tool_reg = runner_client._read_json_file(root_tool / 'registry.json', {}) or {}
    for row in sorted(tool_reg.get('workflows') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('enabled', True) is not False and (row.get('invocable', True) is not False) and row.get('path'):
            push(row['id'], 'workflow', root_tool / row['path'])
    for row in sorted(tool_reg.get('skills') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('path'):
            push(row['id'], 'skill', root_tool / row['path'])
    ag_reg = runner_client._read_json_file(root_agent / 'registry.json', {}) or {}
    for row in sorted(ag_reg.get('agents') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('enabled', True) is not False and row.get('path'):
            push(row['id'], 'expert', root_agent / row['path'])
    return items

def cmd_menu(args):
    items = _menu()
    print(json.dumps({'command': 'menu', 'count': len(items), 'items': items}, ensure_ascii=False))
    return 0

def cmd_profile(args):
    """T4/P16: write the inline domainProfile (pool membership enforced)."""
    try:
        existing_env = platform_paths.ps.environment(args.project)
    except platform_paths.ps.Reject:
        existing_env = None
    if not existing_env and not args.ident:
        return _missing_ident('profile', 'profile requires --ident when project environment is not initialized')
    try:
        platform_paths.ps.init(args.project, args.end)
    except platform_paths.ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    profile = json.loads(Path(args.file).read_text(encoding='utf-8-sig'))
    if not platform_paths.ps.environment(args.project):
        picked = runner_client.select(args.end, args.ident)
        platform_paths.ps.ensure_environment(args.project, [{'id': picked['workflow'], 'version': picked['version']}], Path(platform_paths.ENDS[args.end]['contracts']).name, args.end)
    menu_items = _menu()
    allowed_experts = {item['id'] for item in menu_items if item['kind'] == 'expert'}
    allowed_teams = {item['id'] for item in menu_items if item['kind'] == 'team'}
    try:
        env = platform_paths.ps.set_profile(args.project, profile, allowed_experts, args.end, allowed_teams=allowed_teams)
    except platform_paths.ps.Reject as exc:
        print(json.dumps({'command': 'profile', 'ok': False, 'error': {'code': exc.code, 'message': exc.message}}, ensure_ascii=False))
        return 2
    print(json.dumps({'command': 'profile', 'project': args.project, 'environment': env}, ensure_ascii=False))
    return 0

def cmd_upgrade_check(args):
    """T2/P18-P19: preview an upgrade; deduplicate per session + version."""
    try:
        state = platform_paths.ps.read(args.project)
    except platform_paths.ps.Reject as exc:
        print(json.dumps({'command': 'upgrade-check', 'ok': False, 'error': {'code': exc.code, 'message': exc.message}}, ensure_ascii=False))
        return 2
    env = state.get('environment')
    if not isinstance(env, dict):
        print(json.dumps({'command': 'upgrade-check', 'ok': False, 'error': {'code': 'NO_ENVIRONMENT', 'message': 'environment snapshot is not initialised'}}, ensure_ascii=False))
        return 2
    if env.get('mode') == 'follow-current':
        print(json.dumps({'command': 'upgrade-check', 'prompt': False, 'reason': 'follow-current'}, ensure_ascii=False))
        return 0
    if not args.ident:
        return _missing_ident('upgrade-check', 'upgrade-check requires --ident unless environment mode is follow-current')
    pins = {item.get('id'): item.get('version') for item in env.get('pins') or []}
    latest = runner_client.select(args.end, args.ident)
    newest = latest['version']
    current = pins.get(latest['workflow'])
    if current == newest:
        print(json.dumps({'command': 'upgrade-check', 'prompt': False, 'reason': 'up-to-date'}, ensure_ascii=False))
        return 0
    hint_root = bootstrap.BASE / args.end / 'runtime' / 'tmp' / 'upgrade-hints'
    hint_file = hint_root / ('upgrade-hint-' + args.project + '.json')
    hint = {}
    if hint_file.is_file():
        try:
            hint = json.loads(hint_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            hint = {}
    if hint.get('session') == args.session and hint.get('version') == newest:
        print(json.dumps({'command': 'upgrade-check', 'prompt': False, 'reason': 'already-prompted'}, ensure_ascii=False))
        return 0
    hint_root.mkdir(parents=True, exist_ok=True)
    hint_file.write_text(json.dumps({'session': args.session, 'version': newest}, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({'command': 'upgrade-check', 'prompt': True, 'project': args.project, 'current': current, 'latest': newest, 'newestLabel': '仓库最新', 'changes': [{'resource': latest['workflow'], 'from': current, 'to': newest, 'compat': 'compatible'}], 'inFlight': '当前 run 继续用旧版，下一 run 用新版', 'rollback': {'available': isinstance(env.get('previous'), dict)}, 'evidence': {'workflow': latest['workflow'], 'source': latest['source']}, 'actions': ['确认升级', '暂不']}, ensure_ascii=False))
    return 0

def cmd_upgrade_apply(args):
    """T2/P19: apply the upgrade atomically (new snapshot + previous + rev)."""
    if not args.ident:
        return _missing_ident('upgrade-apply', 'upgrade-apply requires --ident')
    try:
        picked = runner_client.select(args.end, args.ident)
        env = platform_paths.ps.upgrade_environment(args.project, [{'id': picked['workflow'], 'version': picked['version']}], Path(platform_paths.ENDS[args.end]['contracts']).name, args.end)
    except Exception as exc:
        code = getattr(exc, 'code', 'UPGRADE_FAILED')
        message = getattr(exc, 'message', str(exc))
        print(json.dumps({'command': 'upgrade-apply', 'ok': False, 'humanSummary': {'happened': '升级没有执行，项目保持原样。', 'why': '升级过程遇到问题：' + message[:80], 'next': '可以重试，或先看证据里的引用。', 'evidence': code}, 'error': {'code': code, 'message': message}}, ensure_ascii=False))
        return 3
    print(json.dumps({'command': 'upgrade-apply', 'ok': True, 'environment': env}, ensure_ascii=False))
    return 0
