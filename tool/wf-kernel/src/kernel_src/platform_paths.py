# -*- coding: utf-8 -*-

import json
import os
import re
import sys
from pathlib import Path, PureWindowsPath

from . import bootstrap

Contracts = None

Resolver = None

Rejected = None

ps = None

_RUNTIME_CACHE = {}

def _path(value):
    """config 磁盘路径必须是仓根相对的 / 路径；拒绝旧盘符、UNC、前导 /、占位符与越界值。"""
    if not isinstance(value, str) or not value.strip():
        raise bootstrap.ConfigPathError(value, 'config path must be a non-empty string')
    if '${' in value or value.startswith('~'):
        raise bootstrap.ConfigPathError(value, 'config path must not be a placeholder')
    path = Path(value)
    if path.is_absolute() or PureWindowsPath(value).drive or value != value.strip() or any((c in value for c in ('\\', '$', '{', '}', '<', '>', '%', ':', '\x00', '\r', '\n'))) or any((part in ('', '.', '..') for part in value.split('/'))):
        raise bootstrap.ConfigPathError(value, 'config path must use repository-relative / segments')
    candidate = (bootstrap.BASE / path).resolve()
    try:
        candidate.relative_to(bootstrap.BASE.resolve())
    except ValueError:
        raise bootstrap.ConfigPathError(value, 'config path escapes the repo root')
    return candidate

def _prepare_state():
    """延迟导入 project_state（随本内核发布的状态模块；与 runner 无关）。"""
    global ps
    if ps is not None:
        return ps
    if bootstrap.STATE_MOD not in sys.path:
        sys.path.insert(0, bootstrap.STATE_MOD)
    import project_state as _state
    ps = _state
    return ps

def _prepare_runtime(end):
    """延迟导入：按所选端 config 的 runner 入 sys.path 后载入 Contracts / Resolver。"""
    global Contracts, Resolver, Rejected, ps
    spec = ENDS[end]
    runner_dir = spec['runner']
    cached = _RUNTIME_CACHE.get(runner_dir)
    if cached is None:
        for entry in (runner_dir, bootstrap.STATE_MOD):
            if entry in sys.path:
                sys.path.remove(entry)
            sys.path.insert(0, entry)
        from runtime_core import Contracts as _contracts
        from runtime_core import Rejected as _rejected
        from resolution import Resolver as _resolver
        cached = (_contracts, _resolver, _rejected, _prepare_state())
        _RUNTIME_CACHE[runner_dir] = cached
    (Contracts, Resolver, Rejected, ps) = cached

def _within(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False

def _platform_root_bridge(platform):
    """Resolve <BASE>/<platform> and its bridge dir; reject escapes or redirected bridge."""
    base = bootstrap.BASE
    try:
        base_real = base.resolve()
        root = (base / platform).resolve()
        if root == base_real or not _within(root, base_real):
            return None
        bridge = (base / platform / 'bridge').resolve()
        if bridge != root / 'bridge' or not _within(bridge, base_real):
            return None
        return (root, bridge)
    except (OSError, ValueError):
        return None

def _reject_client_map(message):
    _prepare_state()
    raise ps.Reject('CLIENT_MAP_INVALID', message)

def _end(platform, config_name):
    """D-187：平台钉版从该端 config 读取，不在共享工具里硬编码 runner/contracts/scanner。"""
    base = bootstrap.BASE
    try:
        base_real = base.resolve()
        platform_dir = base / platform
        bridge_dir = platform_dir / 'bridge'
        if not platform_dir.is_dir() or not bridge_dir.is_dir():
            _reject_client_map('missing platform config binding: ' + str(platform))
        root = platform_dir.resolve()
        if root == base_real or not _within(root, base_real):
            _reject_client_map('platform root escapes repo root: ' + str(platform))
        resolved_bridge = bridge_dir.resolve()
        if resolved_bridge != root / 'bridge' or not _within(resolved_bridge, base_real):
            _reject_client_map('platform bridge escapes repo root: ' + str(platform))
        config = bridge_dir / config_name
        if not config.is_file():
            _reject_client_map('missing platform config: ' + str(platform))
        resolved_config = config.resolve()
        if resolved_config == resolved_bridge or not _within(resolved_config, resolved_bridge) or not _within(resolved_config, base_real):
            _reject_client_map('platform config escapes platform bridge: ' + str(platform))
        cfg = json.loads(config.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        _reject_client_map('platform config unreadable: ' + str(platform) + ': ' + str(exc))
    if not isinstance(cfg, dict) or cfg.get('platform') != platform or cfg.get('platformRoot') != platform:
        raise bootstrap.ConfigPathError(platform, 'config platform mismatch')
    bridge = _path(cfg['bridge']) if cfg.get('bridge') else base / platform / 'bridge.json'
    environment = str(_path(cfg['environmentManifest'])) if cfg.get('environmentManifest') else None
    return {'contracts': str(_path(cfg['contracts'])), 'scanner': str(_path(cfg['scannerRelease'])), 'runner': str(_path(cfg['runner'])), 'bridge': str(bridge), 'environment': environment, 'config': str(config)}

_CONFIG_FILES = {'codex': 'runner-config.json', 'dsh': 'runner-config.json', 'workbuddy': 'workbuddy-config.json', 'zcode': 'zcode-config.json', 'qoder': 'qoder-config.json', 'doubao': 'doubao-config.json'}

_PLATFORM_NAME_RE = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')

def _config_name_for(platform):
    """六端按显式绑定；其余平台仅当 <platform>/bridge/ 下确有配置文件时可动态加载。"""
    if not isinstance(platform, str):
        return None
    if platform in _CONFIG_FILES:
        if _platform_root_bridge(platform) is None:
            return None
        return _CONFIG_FILES[platform]
    if not _PLATFORM_NAME_RE.match(platform):
        return None
    paths = _platform_root_bridge(platform)
    if paths is None:
        return None
    root, bridge = paths
    try:
        for name in ('runner-config.json', platform + '-config.json'):
            candidate = bootstrap.BASE / platform / 'bridge' / name
            if candidate.is_file():
                resolved = candidate.resolve()
                if resolved != bridge and _within(resolved, bridge):
                    return name
    except (OSError, ValueError):
        return None
    return None

class _Ends(dict):
    """按端懒加载平台 config：只读被请求的端（假根测试可只放所需配置）。"""

    def __missing__(self, key):
        name = _config_name_for(key)
        if name is None:
            raise KeyError(key)
        spec = _end(key, name)
        self[key] = spec
        return spec

ENDS = _Ends()

_LEADING_CLIENT_RE = re.compile('^\\s*\\[client:([^\\]]*)\\]')

def _client_map():
    _prepare_state()
    doc = ps.client_map()
    platforms = set(doc['platforms'])
    if any((_config_name_for(name) is None for name in sorted(platforms))):
        raise ps.Reject('CLIENT_MAP_INVALID', 'config/client-map.json: platforms do not match kernel platform config bindings')
    return doc

def _default_end():
    """Omitted --end: auto-select only when client-map lists exactly one platform; multi-platform rejects."""
    doc = _client_map()
    platforms = list(doc['platforms'])
    if len(platforms) != 1:
        raise ps.Reject('CLIENT_MAP_INVALID', '--end is required: config/client-map.json lists ' + str(len(platforms)) + ' platforms (' + ', '.join(platforms) + ')')
    return platforms[0]

def _validate_platform(end):
    platforms = _client_map()['platforms']
    if end not in platforms:
        raise ps.Reject('INVALID_REQUEST', 'unknown platform "%s"; expected one of: %s' % (end, ', '.join(platforms)))
    return platforms

def _validate_client(end, client):
    if client is None:
        return None
    doc = _client_map()
    rows = {row['client']: row for row in doc['clients']}
    if not isinstance(client, str) or not client or client not in rows:
        raise ps.Reject('INVALID_REQUEST', 'unknown client "%s"; expected one of: %s' % (client, ', '.join(rows)))
    platform = rows[client]['platform']
    if platform != end:
        raise ps.Reject('INVALID_REQUEST', 'client "%s" belongs to platform "%s", not --end "%s"' % (client, platform, end))
    return client

def _validate_invocation(end, client):
    _validate_platform(end)
    return _validate_client(end, client)

def _apply_client_prefix(objective, end, requested_client):
    match = _LEADING_CLIENT_RE.match(objective)
    if match:
        marker = match.group(1)
        _validate_client(end, marker)
        if requested_client is not None and requested_client != marker:
            raise ps.Reject('INVALID_REQUEST', 'objective client "%s" does not match --client "%s"' % (marker, requested_client))
        return (objective, marker)
    if requested_client is not None:
        return ('[client:' + requested_client + '] ' + objective, requested_client)
    return (objective, None)

_WORK_CACHE = {}

def _work_root(end):
    """P0.5：按 --end 的平台 config 派生 per-end 暂存根，优先 <平台>/runtime/tmp/。

    只读该端自己的 config，不读别端 runtime；派生结果必须落在 <仓根>/<端> 边界内，
    否则结构化报错——不回退固定平台，也不隐式换根。
    """
    cached = _WORK_CACHE.get(end)
    if cached is not None:
        return cached
    try:
        config_path = ENDS[end]['config']
    except KeyError:
        print(json.dumps({'ok': False, 'code': 'END_UNSUPPORTED', 'message': 'no platform config for --end ' + str(end), 'hint': 'use one of: ' + ', '.join(sorted(_CONFIG_FILES))}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
    try:
        cfg = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        cfg = {}
    root = _path(cfg['platformRoot']) if cfg.get('platformRoot') else bootstrap.BASE / end
    work = root / 'runtime' / 'tmp' / bootstrap.WORK_TAG
    try:
        work.resolve().relative_to((bootstrap.BASE / end).resolve())
    except ValueError:
        print(json.dumps({'ok': False, 'code': 'WORK_ROOT_OUT_OF_PLATFORM', 'message': 'derived work root is outside <repo>/' + str(end), 'work': str(work), 'config': str(config_path)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
    _WORK_CACHE[end] = work
    return work

def _runs_root(end):
    cfg = json.loads(Path(ENDS[end]['config']).read_text(encoding='utf-8-sig'))
    root = _path(cfg['runsRoot']) if 'runsRoot' in cfg else bootstrap.BASE / end / 'runtime' / 'runs'
    local = bootstrap.BASE / end / 'runtime'
    if local.resolve() != local or root == local or (not is_under(root, local)):
        raise bootstrap.ConfigPathError(str(root), 'runsRoot must belong to the selected platform')
    return root.resolve()

def _run_paths(args):
    """显式隔离须成对指定。建锁、步进与回写共用同一套校验。"""
    _validate_platform(args.end)
    standard = _runs_root(args.end)
    shared = (bootstrap.BASE / 'share' / 'projects').resolve()
    state = ps.ROOT.resolve()
    if args.runs_root is None:
        if state != shared:
            raise ps.Reject('DISPATCH_ROOT_INVALID', 'isolated state requires --runs-root')
        runs = standard
    else:
        runs = Path(args.runs_root).resolve()
        local = (bootstrap.BASE / args.end / 'runtime').resolve()
        if not is_under(local, bootstrap.BASE / args.end) or not is_under(runs, local) or (not is_under(state, local)) or is_under(runs, state) or is_under(state, runs) or any((is_under(p, standard) or is_under(standard, p) for p in (state, runs))):
            raise ps.Reject('DISPATCH_ROOT_INVALID', 'use disjoint, non-production runtime paths on ' + args.end)
    if getattr(args, 'project', None):
        ps.state_path(args.project)
    rid = getattr(args, 'run_id', None)
    if rid is not None and (not re.fullmatch('[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}', rid) or (runs / rid).resolve() != runs / rid):
        raise ps.Reject('INVALID_REQUEST', 'invalid run id')
    return runs

def _request_dir(end, run_id):
    work = _work_root(end)
    run_dir = work / run_id
    if not check_writable_end(run_dir, end)[0] or run_dir.resolve() != work.resolve() / run_id:
        raise ps.Reject('WRITE_POLICY', 'request directory outside the platform scratch root')
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir

def _py_env():
    return dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')

def _cleanup_tmp_config(path, orig_config):
    if path and path != orig_config:
        try:
            Path(path).unlink()
        except OSError:
            pass

POLICY_PATH = None

def load_policy(policy_path=None):
    if not policy_path:
        return {'readOnlyEnvironments': [], 'writeRoots': []}
    path = Path(policy_path)
    if not path.is_file():
        return {'readOnlyEnvironments': [], 'writeRoots': []}
    return json.loads(path.read_text(encoding='utf-8-sig'))

def is_under(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False

def check_writable(target, policy_path=None):
    """白名单语义：只命中 readOnly 拒；命中 writeRoot 放；其余一律拒。"""
    if not policy_path:
        return (False, None)
    policy = load_policy(policy_path)
    for root in policy.get('readOnlyEnvironments', []):
        if is_under(target, root):
            return (False, root)
    for root in policy.get('writeRoots', []):
        if is_under(target, root):
            return (True, root)
    return (False, None)

def check_writable_end(target, end):
    """P0.5：内核自己的 per-end 暂存根（<端>/runtime/tmp）是本端边界内的写区。

    只在派生根确实落在该端 runtime/tmp 下时放行，不读别端 policy；派生根越界时
    直接拒绝，不读取其他端的默认策略。
    """
    try:
        Path(target).resolve().relative_to((bootstrap.BASE / end / 'runtime' / 'tmp').resolve())
        return (True, str(bootstrap.BASE / end / 'runtime' / 'tmp'))
    except ValueError:
        return (False, None)
