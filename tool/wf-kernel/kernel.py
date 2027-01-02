'K1：统一内核最小入口——选版 → 状态 → 交接，一条命令完成。\n\n用法：\n  kernel.py run    --project <pid> --ident <workflow> [--end <platform>]\n  kernel.py verify --project <pid>\n'

# GENERATED from tool/wf-kernel/src/ DO NOT EDIT

import json

import os

import sys

from pathlib import Path, PureWindowsPath

def _bootstrap_runtime():
    sys.dont_write_bytecode = True
    if sys.version_info < (3, 10):

        def _compat_write_text(self, data, encoding=None, errors=None, newline=None):
            with self.open(mode='w', encoding=encoding, errors=errors, newline=newline) as _fh:
                return _fh.write(data)
        Path.write_text = _compat_write_text
    return True

_BOOTSTRAP_DONE = _bootstrap_runtime()

ROOT_MARKERS = ('tool', 'agent', 'software')

ROOT_MAX_UP = 6

class RootUnresolved(RuntimeError):
    """根推导失败的结构化错误（#41：禁止隐式回退固定盘符根）。"""
    code = 'ROOT_UNRESOLVED'

    def __init__(self, start, searched):
        super().__init__('cannot locate repo root; set AI_ROOT or run inside the repo')
        self.start = str(start)
        self.searched = [str(path) for path in searched]

    def as_dict(self):
        return {'ok': False, 'code': self.code, 'message': 'marker probe failed: no ancestor (self + up to %d levels) contains tool/, agent/ and software/' % ROOT_MAX_UP, 'start': self.start, 'searched': self.searched, 'hint': 'set AI_ROOT or run the kernel from inside the repo'}

class RootNotFound(RootUnresolved):
    """显式 AI_ROOT 不指向合法工作区时的结构化 ROOT_NOT_FOUND。"""
    code = 'ROOT_NOT_FOUND'

    def as_dict(self):
        return {'ok': False, 'code': self.code, 'message': 'AI_ROOT does not contain tool/, agent/ and software/: ' + self.start, 'start': self.start, 'searched': self.searched, 'hint': 'set AI_ROOT to a valid workspace root or unset it'}

class WorkspaceContractError(RootUnresolved):
    """SUNMAO_WORKSPACE / sunmao.workspace.json / sunmao.engine.json 校验失败。"""

    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.start = ''
        self.searched = []

    def as_dict(self):
        return {'ok': False, 'code': self.code, 'message': self.message}

WORKSPACE_MANIFEST = 'sunmao.workspace.json'

ENGINE_MANIFEST = 'sunmao.engine.json'

WORKSPACE_SCHEMA = 'sunmao.workspace/v1'

ENGINE_SCHEMA = 'sunmao.engine/v1'

def _load_workspace_env():
    """Opt-in SUNMAO_WORKSPACE: validate workspace schema and engine version compatibility."""
    raw = os.environ.get('SUNMAO_WORKSPACE')
    if not raw or not raw.strip():
        return None
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    if not resolved.is_dir():
        raise WorkspaceContractError('ROOT_NOT_FOUND', 'SUNMAO_WORKSPACE is not a directory: ' + raw)
    manifest = resolved / WORKSPACE_MANIFEST
    if not manifest.is_file():
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'SUNMAO_WORKSPACE has no sunmao.workspace.json: ' + raw)
    try:
        doc = json.loads(manifest.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'sunmao.workspace.json unreadable or invalid: ' + str(exc))
    if not isinstance(doc, dict) or doc.get('schema') != WORKSPACE_SCHEMA:
        raise WorkspaceContractError('WORKSPACE_SCHEMA_INVALID', 'workspace schema must be ' + WORKSPACE_SCHEMA)
    engine = doc.get('engine')
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or (not engine.get('version')):
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', ENGINE_MANIFEST)
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or ('..' in Path(manifest_name).parts):
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.manifest is invalid')
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        try:
            edoc = json.loads(engine_manifest.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'sunmao.engine.json unreadable or invalid: ' + str(exc))
        if not isinstance(edoc, dict) or edoc.get('schema') != ENGINE_SCHEMA:
            raise WorkspaceContractError('WORKSPACE_SCHEMA_INVALID', 'engine schema must be ' + ENGINE_SCHEMA)
        if edoc.get('version') != engine['version']:
            raise WorkspaceContractError('ENGINE_VERSION_MISMATCH', 'workspace requires engine %s but engine manifest is %s' % (engine['version'], edoc.get('version')))
    return {'workspaceRoot': resolved, 'engineRoot': engine_root}

class ConfigPathError(RuntimeError):
    """配置路径不符合仓根相对契约。"""
    code = 'CONFIG_PATH_INVALID'

    def __init__(self, value, reason):
        super().__init__(reason + ': ' + repr(value))
        self.value = repr(value)
        self.reason = reason

    def as_dict(self):
        return {'ok': False, 'code': self.code, 'message': self.reason, 'value': self.value}

def _find_workspace_root(start):
    current = Path(start).resolve()
    searched = []
    for _ in range(ROOT_MAX_UP + 1):
        searched.append(current)
        if all(((current / marker).is_dir() for marker in ROOT_MARKERS)):
            return (current, searched)
        if current.parent == current:
            break
        current = current.parent
    return (None, searched)

class RootConflict(RootUnresolved):
    code = 'ROOT_CONFLICT'

    def __init__(self, env_root, script_root):
        Exception.__init__(self, f'AI_ROOT ({env_root}) does not match script workspace root ({script_root}); refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT.')
        self.env_root = str(env_root)
        self.script_root = str(script_root)

    def as_dict(self):
        return {'ok': False, 'code': self.code, 'message': str(self), 'envRoot': self.env_root, 'scriptRoot': self.script_root}

def _resolve_root(start=None):
    """#41 根推导：脚本所在三仓根优先校验，AI_ROOT 若设且与脚本所在仓根冲突则快速失败（ROOT_CONFLICT），
    防止跨工作区静默劫持；找不到抛结构化错误。SUNMAO_WORKSPACE 为显式 opt-in。"""
    anchor = Path(start) if start is not None else Path(__file__).resolve().parent
    (script_root, searched) = _find_workspace_root(anchor)
    ws = _load_workspace_env()
    env_root = os.environ.get('AI_ROOT')
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all(((resolved / marker).is_dir() for marker in ROOT_MARKERS)):
            raise RootNotFound(candidate, [candidate])
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if ws is None or os.path.normcase(str(resolved)) != os.path.normcase(str(ws['workspaceRoot'])):
                raise RootConflict(resolved, script_root)
        return resolved
    if ws is not None:
        return ws['workspaceRoot']
    if script_root is not None:
        return script_root
    raise RootUnresolved(searched[0], searched)

def _init_base():
    try:
        return _resolve_root()
    except RootUnresolved as _root_error:
        print(json.dumps(_root_error.as_dict(), ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)

BASE = _init_base()

_ENGINE_BASE = BASE

if not (BASE / 'tool').is_dir():
    _ws_info = _load_workspace_env()
    if _ws_info is not None:
        _ENGINE_BASE = _ws_info['engineRoot']

TOOL_ROOT = str(_ENGINE_BASE / 'tool')

AGENT_ROOT = str(BASE / 'agent' if (BASE / 'agent').is_dir() else _ENGINE_BASE / 'agent')

DEFAULT_RUNS = None

WORK_TAG = '4.0.0-kernel'

STATE_MOD = str(Path(__file__).resolve().parent)

import re

Contracts = None

Resolver = None

Rejected = None

ps = None

_RUNTIME_CACHE = {}

def _path(value):
    """config 磁盘路径必须是仓根相对的 / 路径；拒绝旧盘符、UNC、前导 /、占位符与越界值。"""
    if not isinstance(value, str) or not value.strip():
        raise ConfigPathError(value, 'config path must be a non-empty string')
    if '${' in value or value.startswith('~'):
        raise ConfigPathError(value, 'config path must not be a placeholder')
    path = Path(value)
    if path.is_absolute() or PureWindowsPath(value).drive or value != value.strip() or any((c in value for c in ('\\', '$', '{', '}', '<', '>', '%', ':', '\x00', '\r', '\n'))) or any((part in ('', '.', '..') for part in value.split('/'))):
        raise ConfigPathError(value, 'config path must use repository-relative / segments')
    candidate = (BASE / path).resolve()
    try:
        candidate.relative_to(BASE.resolve())
    except ValueError:
        raise ConfigPathError(value, 'config path escapes the repo root')
    return candidate

def _prepare_state():
    """延迟导入 project_state（随本内核发布的状态模块；与 runner 无关）。"""
    global ps
    if ps is not None:
        return ps
    if STATE_MOD not in sys.path:
        sys.path.insert(0, STATE_MOD)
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
        for entry in (runner_dir, STATE_MOD):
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
    base = BASE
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
    base = BASE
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
        if resolved_config == resolved_bridge or not _within(resolved_config, resolved_bridge) or (not _within(resolved_config, base_real)):
            _reject_client_map('platform config escapes platform bridge: ' + str(platform))
        cfg = json.loads(config.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        _reject_client_map('platform config unreadable: ' + str(platform) + ': ' + str(exc))
    if not isinstance(cfg, dict) or cfg.get('platform') != platform or cfg.get('platformRoot') != platform:
        raise ConfigPathError(platform, 'config platform mismatch')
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
    (root, bridge) = paths
    try:
        for name in ('runner-config.json', platform + '-config.json'):
            candidate = BASE / platform / 'bridge' / name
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
    root = _path(cfg['platformRoot']) if cfg.get('platformRoot') else BASE / end
    work = root / 'runtime' / 'tmp' / WORK_TAG
    try:
        work.resolve().relative_to((BASE / end).resolve())
    except ValueError:
        print(json.dumps({'ok': False, 'code': 'WORK_ROOT_OUT_OF_PLATFORM', 'message': 'derived work root is outside <repo>/' + str(end), 'work': str(work), 'config': str(config_path)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
    _WORK_CACHE[end] = work
    return work

def _runs_root(end):
    cfg = json.loads(Path(ENDS[end]['config']).read_text(encoding='utf-8-sig'))
    root = _path(cfg['runsRoot']) if 'runsRoot' in cfg else BASE / end / 'runtime' / 'runs'
    local = BASE / end / 'runtime'
    if local.resolve() != local or root == local or (not is_under(root, local)):
        raise ConfigPathError(str(root), 'runsRoot must belong to the selected platform')
    return root.resolve()

def _run_paths(args):
    """显式隔离须成对指定。建锁、步进与回写共用同一套校验。"""
    _validate_platform(args.end)
    standard = _runs_root(args.end)
    shared = (BASE / 'share' / 'projects').resolve()
    state = ps.ROOT.resolve()
    if args.runs_root is None:
        if state != shared:
            raise ps.Reject('DISPATCH_ROOT_INVALID', 'isolated state requires --runs-root')
        runs = standard
    else:
        runs = Path(args.runs_root).resolve()
        local = (BASE / args.end / 'runtime').resolve()
        if not is_under(local, BASE / args.end) or not is_under(runs, local) or (not is_under(state, local)) or is_under(runs, state) or is_under(state, runs) or any((is_under(p, standard) or is_under(standard, p) for p in (state, runs))):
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
        Path(target).resolve().relative_to((BASE / end / 'runtime' / 'tmp').resolve())
        return (True, str(BASE / end / 'runtime' / 'tmp'))
    except ValueError:
        return (False, None)

import hashlib

import subprocess

def _record_history(state):
    return list(state.get('recordsArchive') or []) + list(state.get('records') or [])

def _latest_record(pid):
    state = ps.load(pid)
    history = _record_history(state)
    return (state, history[-1] if history else None)

def _runner_config(end, run_dir, runs_root):
    """每次从该端原配置派生，避免复用上次调用的运行根或信任旧临时配置。"""
    import uuid
    config = ENDS[end]['config']
    if runs_root is None or runs_root == _runs_root(end):
        return config
    cfg = json.loads(Path(config).read_text(encoding='utf-8-sig'))
    cfg['runsRoot'] = runs_root.relative_to(BASE.resolve()).as_posix()
    path = run_dir / ('runner-config-' + uuid.uuid4().hex + '.json')
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(cfg, stream, ensure_ascii=False, indent=1)
    return str(path)

def select(end, ident, bridge_override=None, mode='workflow'):
    if mode not in ('workflow', 'agent', 'team'):
        raise ValueError('mode must be workflow/agent/team')
    _prepare_runtime(end)
    spec = ENDS[end]
    contracts = Contracts(spec['contracts'], spec['scanner'])
    if bridge_override:
        bridge_path = bridge_override
    else:
        bridge_path = spec['bridge'] if Path(spec['bridge']).is_file() else spec['config']
    resolver = Resolver(contracts, TOOL_ROOT, AGENT_ROOT, bridge_path, spec['runner'], spec.get('environment'), None)
    if mode == 'agent':
        (kind, target_ident) = ('agent', ident)
    elif mode == 'team':
        kind = 'workflow'
        treg_path = Path(TOOL_ROOT) / 'team-group' / 'registry.json'
        if not treg_path.is_file():
            raise Rejected('UNAUTHORIZED', 'Team registry missing: tool/team-group/registry.json')
        treg = json.loads(treg_path.read_text(encoding='utf-8-sig'))
        rows = treg.get('teams') or []
        row = next((r for r in rows if r.get('id') == ident or r.get('id') == 'team-' + str(ident)), None)
        if row is None:
            raise Rejected('UNAUTHORIZED', 'Team is not registered: ' + str(ident))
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
    state_path = Path(ps.ROOT) / args.project / 'state.json'
    return {'id': args.project, 'statePath': str(state_path)}

def _snapshot_pick(project):
    """T2/P14: prefer the project environment snapshot (pinned) over shared current."""
    try:
        state = ps.read(project)
    except ps.Reject as exc:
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
        end = _default_end()
    body = {'schemaVersion': 'ai-run-protocol/v1.2', 'kind': 'request', 'operation': op, 'runId': run_id, 'requestId': op + '-' + run_id + '-' + uuid.uuid4().hex[:10], 'idempotencyKey': op + '-' + run_id + '-' + uuid.uuid4().hex[:10], 'payload': payload}
    if op == 'status':
        del body['idempotencyKey']
    elif expected_rev is not None:
        body['expectedStateRevision'] = expected_rev
    run_dir = _request_dir(end, run_id)
    req = run_dir / (body['requestId'] + '.json')
    req.write_bytes(json.dumps(body, ensure_ascii=True).encode('utf-8'))
    config = _runner_config(end, run_dir, runs_root)
    recall_file = None
    cmd = [sys.executable, '-B', str(Path(ENDS[end]['runner']) / 'cli.py'), '--config', config, '--request', str(req)]
    if op == 'next' and isinstance(memory_recall_text, str) and memory_recall_text.strip():
        recall_file = run_dir / ('recall-' + body['requestId'] + '.txt')
        recall_file.write_text(memory_recall_text, encoding='utf-8')
        cmd += ['--memory-recall-file', str(recall_file)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=_py_env())
    finally:
        if recall_file is not None:
            try:
                recall_file.unlink()
            except OSError:
                pass
        _cleanup_tmp_config(config, ENDS[end]['config'])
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
    runs = _run_paths(args)
    directory = runs / args.run_id
    lock_path = directory / 'run-lock.json'
    if any(((directory / name).resolve() != directory / name for name in ('state.json', 'run-lock.json', 'prepare-request.json'))):
        raise ps.Reject('INVALID_REQUEST', 'run files must not redirect')
    state = _read_json_file(directory / 'state.json') or {}
    lock = _read_json_file(lock_path) or {}
    if not isinstance(state, dict) or not isinstance(lock, dict) or state.get('runId') != args.run_id or (lock.get('runId') != args.run_id) or (lock.get('platform') != args.end) or (not isinstance(lock.get('runRoot'), str)) or (not Path(lock['runRoot']).is_absolute()) or (Path(lock['runRoot']).resolve() != directory):
        raise ps.Reject('INVALID_REQUEST', 'run not found or lock belongs to another run root')
    _prepare_runtime(args.end)
    spec = ENDS[args.end]
    if state.get('lockSha256') != Contracts(spec['contracts'], spec['scanner']).hash(lock):
        raise ps.Reject('HASH_MISMATCH', 'run lock differs from the current state')
    if not args.project and getattr(args, 'cmd', '') in {'execute', 'run-stop', 'run-submit'}:
        request = _read_json_file(directory / 'prepare-request.json', {}) or {}
        payload = request.get('payload') if isinstance(request, dict) else None
        context = payload.get('x-project') if isinstance(payload, dict) else None
        if not isinstance(context, dict) or not context.get('id'):
            raise ps.Reject('INVALID_REQUEST', 'project required to synchronize this run')
        args.project = context['id']
    if args.project:
        project = ps.load(args.project)
        digest = hashlib.sha256(lock_path.read_bytes()).hexdigest()
        history = project.get('records', []) + project.get('recordsArchive', [])
        if not any((isinstance(p, dict) and p.get('runId') == args.run_id and (p.get('lockSha256') == digest) and (p.get('dispatched') is True) for p in (r.get('payload') for r in history if isinstance(r, dict)))):
            raise ps.Reject('INVALID_REQUEST', 'run lock is not recorded by this project')
    return (runs, state)

def _sync_project_record(args, runs_root, state, op):
    lock_path = runs_root / args.run_id / 'run-lock.json'
    if state.get('runId') != args.run_id or not state.get('status'):
        raise ps.Reject('INVALID_STATE', 'post-operation state is unavailable')
    payload = {'runId': args.run_id, 'lockSha256': hashlib.sha256(lock_path.read_bytes()).hexdigest(), 'runStatus': state['status'], 'runRevision': state['stateRevision'], 'completed': [c['stageId'] for c in state.get('completed', []) if isinstance(c, dict)], 'dispatched': True, 'op': op}
    if getattr(args, 'client', None) is not None:
        payload['client'] = args.client
    entry = ps.record(args.project, args.end, payload)
    return {'ok': True, 'stateRev': entry['rev'], 'runStatus': state['status']}

def _record_step(result, args, runs_root, after, op):
    try:
        result['projectSync'] = _sync_project_record(args, runs_root, after, op)
    except (ps.Reject, OSError) as exc:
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
                    raise ps.Reject('HASH_MISMATCH', 'peer handoff belongs to a different parent or stage')
                keys = ('schema', 'parentRunId', 'parentStageId', 'worker', 'peerId', 'peerVersion', 'childRunId', 'childRunLockSha256', 'resultRef', 'resultSha256', 'parentEffectiveRigor', 'childEffectiveRigor', 'rigorInheritance', 'status', 'inline')
                peers.append({k: body[k] for k in keys if k in body and isinstance(body[k], (str, bool))})
    return peers

def _handoff_receipt(store, state, platform):
    """Check a closed projection against the locked run. Never return task or result bodies."""
    from runtime_core import record, relative_path, verify_files

    def require(matches, message):
        if not matches:
            raise ps.Reject('HASH_MISMATCH', message)
    if state['status'] != 'succeeded':
        raise ps.Reject('INVALID_STATE', 'handoff verification requires a succeeded run')
    lock = store.read('run-lock.json')
    require(store.c.hash(lock) == state['lockSha256'], 'handoff verification saw a different lock')
    doc = store.read('run-handoff.json')
    if 'run-handoff.schema.json' not in store.c.validators:
        raise ps.Reject('CAPABILITY_UNAVAILABLE', 'run handoff schema is unavailable')
    store.c.validate('run-handoff', doc)
    out = doc.get('out')
    if not out:
        raise ps.Reject('INVALID_STATE', 'run handoff is not closed')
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
    marker = _LEADING_CLIENT_RE.match(objective) if isinstance(objective, str) else None
    (selection, execution) = (lock['selection'], lock['execution'])
    peers = _team_claims(store, state, selection['workflow'])
    return {'runId': state['runId'], 'platform': platform, 'parentRunId': lock.get('parentRunId'), 'lockShaFull': lock_ref['sha256'], 'objectiveClient': marker.group(1) if marker else None, 'objectiveSha256': hashlib.sha256(objective.encode('utf-8')).hexdigest() if isinstance(objective, str) else None, 'handoff': record(store.root, relative_path(store.root, 'run-handoff.json')), 'out': {'outcome': {'status': out['outcome']['status']}, 'lockSha': out['lockSha'], 'acceptance': acceptance, 'finalOutput': final, 'durationMs': out['durationMs']}, 'selection': {'workflow': selection['workflow'], 'agent': selection.get('agent')}, 'effectiveRigor': execution.get('rigor'), 'expandedGraphSha256': execution.get('expandedGraphSha256'), 'checkedOutputs': len(outputs), 'peerClaims': peers}

def _verify_handoff(args, runs_root, state):
    from jsonschema.exceptions import ValidationError
    from runtime_core import Store
    spec = ENDS[args.end]
    try:
        store = Store(runs_root / args.run_id, Contracts(spec['contracts'], spec['scanner']))
        return _handoff_receipt(store, state, args.end)
    except ps.Reject:
        raise
    except Rejected as exc:
        raise ps.Reject(exc.code, str(exc)) from exc
    except ValidationError as exc:
        raise ps.Reject('INVALID_STATE', 'run handoff does not satisfy its schema') from exc
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ps.Reject('INVALID_STATE', 'run handoff or evidence is unavailable or invalid') from exc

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
    if not (isinstance(before_rev, int) and (not isinstance(before_rev, bool))):
        return
    if not (isinstance(after_rev, int) and (not isinstance(after_rev, bool))):
        return
    if after_rev <= before_rev:
        return
    if before_st in ('failed', 'stopped'):
        return
    is_collectable = after_st == 'failed' or (after_st == 'stopped' and isinstance(after_err, dict) and bool(after_err))
    if not is_collectable:
        return
    capture_fn = _resolve_capture_fn()
    if capture_fn is None:
        return
    summary = {'status': after_st, 'error': after_err, 'errorCode': after_err.get('code') if isinstance(after_err, dict) else None, 'sourceEnd': args.end, 'runId': args.run_id, 'workflowId': _terminal_workflow_id(runs_root, args.run_id), 'stageId': '__none__', 'hadRepair': False, 'maxAttempt': 1, 'evidenceFile': None}
    diag = {}
    counts = capture_fn(summary, diag=diag)
    result['memoryCapture'] = {'created': int(counts.get('created', 0)), 'merged': int(counts.get('merged', 0)), 'skippedQueueFull': int(counts.get('skippedQueueFull', 0)), 'skippedRejectedByPolicy': int(counts.get('skippedRejectedByPolicy', 0))}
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
    client = _validate_invocation(args.end, getattr(args, 'client', None))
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
            raise ps.Reject('INVALID_STATE', 'run changed during handoff verification')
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

def cmd_status(args):
    """一条命令回答四个问题：有效版本 / 当前步骤 / 阻塞原因 / 恢复选择。"""
    try:
        (state, entry) = _latest_record(args.project)
    except ps.Reject as exc:
        if exc.code == 'UNKNOWN_PROJECT':
            print(json.dumps({'project': args.project, 'versions': None, 'currentStep': None, 'blocking': None, 'recovery': 'NO_CHECKPOINT (project not initialized; smoke OK)', 'delegationSmoke': 'delegation chain reached kernel', 'stateRev': None}, ensure_ascii=False, indent=1))
            return 0
        print(json.dumps({'project': args.project, 'error': {'code': exc.code, 'message': exc.message}, 'recovery': 'BLOCKED: ' + exc.code}, ensure_ascii=False, indent=1))
        return 2
    payload = (entry or {}).get('payload') or {}
    selection = payload.get('selection') or {}
    run_id = payload.get('runId')
    runs_root = Path(args.runs_root) if args.runs_root is not DEFAULT_RUNS else _runs_root(args.end)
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
    spec = ENDS[end]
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
        picked = select(end, args.ident, args.bridge, mode=getattr(args, 'mode', 'workflow'))
        source = check_single_source(end)
    except KeyError:
        print(json.dumps({'end': end, 'accepted': False, 'error': {'code': 'END_UNSUPPORTED', 'message': 'no platform config for --end ' + str(end), 'hint': 'use one of: ' + ', '.join(sorted(_CONFIG_FILES))}}, ensure_ascii=False))
        return 2
    except Exception as exc:
        if Rejected is not None and isinstance(exc, Rejected):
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

MEMORY_ROOT = str(BASE / 'share' / 'memory')

def cmd_guard(args):
    """判定某路径是否允许写入：默认拒绝，仅显式 --policy 声明的写区放行。"""
    policy_path = getattr(args, 'policy', None)
    if not policy_path:
        print(json.dumps({'path': args.path, 'verdict': 'DENIED', 'matched': None, 'policy': None, 'error': {'code': 'INVALID_REQUEST', 'message': 'guard requires explicit --policy'}}, ensure_ascii=False, indent=1))
        return 2
    (ok, matched) = check_writable(args.path, policy_path)
    print(json.dumps({'path': args.path, 'verdict': 'ALLOWED' if ok else 'DENIED', 'matched': matched, 'policy': policy_path}, ensure_ascii=False, indent=1))
    return 0 if ok else 1

_MEM_TAG_RE = __import__('re').compile('^[a-z0-9][a-z0-9-]{0,31}$')

_MEM_TEAM_ID_RE = __import__('re').compile('^team-[a-z0-9][a-z0-9-]{0,63}$')

_MEM_NODE_ID_RE = __import__('re').compile('^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$')

def _validate_page_optional_meta(pg):
    """Validate optional tags/teamId/nodeId on index.json pages[] (#151 §1.3 & §2.1)."""
    if 'tags' in pg:
        tags = pg['tags']
        if not isinstance(tags, list) or len(tags) > 8 or len(set(tags)) != len(tags):
            return False
        if not all((isinstance(t, str) and _MEM_TAG_RE.fullmatch(t) for t in tags)):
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
    for m in idx_res.get('mismatch') or []:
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
        data = ps.verify_summary(args.project, str(BASE), args.task)
    else:
        data = ps.handoff_summary(args.project, args.task)
    print(json.dumps({'command': 'handoff-summary', **data}, ensure_ascii=False))
    return 0

def cmd_verify(args):
    work = _work_root(getattr(args, 'end', None))
    package = json.loads((work / (args.project + '-handoff.json')).read_text(encoding='utf-8'))
    (state, entry) = _latest_record(args.project)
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
    rs_path = BASE / 'tool' / 'wf-runner' / 'resource_store.py'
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
    spec = ENDS[end]
    cfg_path = Path(spec['config'])
    if not cfg_path.is_file():
        return (None, 'config missing: ' + str(cfg_path))
    cfg = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
    if explicit_runs_root:
        rr = Path(explicit_runs_root)
    else:
        runs_raw = cfg.get('runsRoot')
        rr = _path(runs_raw) if runs_raw else BASE / end / 'runtime' / 'runs'
    allowed_base = (BASE / end / 'runtime').resolve()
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
            if not lock_file.is_file() and (not state_file.is_file()):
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
            disk_runs[entry.name] = {'dirName': entry.name, 'runId': rid, 'lock': lock_obj, 'lockErr': lock_err, 'diskStatus': disk_status, 'stateErr': state_err}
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
        for (rid, db_st) in sorted(db_statuses.items()):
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
            store_root = rs_mod.store_root_for_runs_root(resolved_runs, BASE / end)
        except ValueError:
            store_root = None
    hits = []
    for entry_name in sorted(disk_runs.keys()):
        rec = disk_runs[entry_name]
        lock = rec['lock']
        rid = rec['runId']
        eff_status = db_statuses.get(rid) if has_db and rid in db_statuses else rec['diskStatus'] or 'unknown'
        if lock is None:
            if eff_status not in terminal:
                hits.append({'runId': rid, 'platform': end, 'status': eff_status, 'source': 'unknown', 'embeddedParent': None, 'isolated': False, 'storeOk': False, 'legacyCmdTeamRisk': True})
            continue
        ep = (lock.get('selection') or {}).get('x-embeddedParent')
        is_emb = isinstance(ep, dict) and bool(ep.get('id'))
        direct_match = any((isinstance(r, dict) and r.get('kind') == kind and (r.get('id') == ident) for r in lock.get('resources') or []))
        parent_match = is_emb and ep.get('kind') == kind and (ep.get('id') == ident)
        if scope == 'global':
            matched = not is_emb and direct_match
        elif scope == 'embedded':
            matched = is_emb and (direct_match or parent_match) and (emb_parent_filter is None or ep.get('id') == emb_parent_filter)
        elif is_emb and emb_parent_filter is not None and (ep.get('id') != emb_parent_filter):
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
        hits.append({'runId': rid, 'platform': end, 'status': eff_status, 'source': 'embedded' if is_emb else 'global', 'embeddedParent': ep if is_emb else None, 'isolated': isolated, 'storeOk': store_ok, 'legacyCmdTeamRisk': not isolated or bool((lock.get('execution') or {}).get('x-legacyDriver'))})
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
        store_root = rs_mod.store_root_for_runs_root(resolved_runs, BASE / end)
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
        eff_status = db_statuses.get(rid) if has_db and rid in db_statuses else rec['diskStatus'] or 'unknown'
        if eff_status == 'unknown':
            print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'IN_FLIGHT', 'message': 'store-gc aborted: unknown run status in ' + entry_name}}, ensure_ascii=False))
            return 1
        is_terminal = eff_status in terminal
        try:
            iso = rs_mod.validate_isolation_meta(lock)
        except ValueError as exc:
            print(json.dumps({'command': 'store-gc', 'ok': False, 'platform': end, 'error': {'code': 'IN_FLIGHT', 'message': 'store-gc aborted: invalid x-resourceIsolation in ' + entry_name + ': ' + str(exc)}}, ensure_ascii=False))
            return 1
        if not is_terminal or not args.prune_terminal:
            if iso is not None:
                for row in iso['rootResources']:
                    kept.add((row['kind'], row['id'], row['sha256']))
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
                    if not sha_dir.is_dir() or rs_mod.is_reparse(sha_dir) or (not rs_mod.HEX64_RE.fullmatch(sha_dir.name)):
                        continue
                    key = (kind_dir.name, id_dir.name, sha_dir.name)
                    if key not in kept:
                        resolved_target = sha_dir.resolve()
                        resolved_target.relative_to(store_root.resolve())
                        candidates.append(str(resolved_target.relative_to(store_root.resolve()).as_posix()))
    tmp_candidates = []
    tmp_root = store_root / '.tmp'
    cutoff = time.time() - max(0, int(args.tmp_max_age_seconds))
    if tmp_root.is_dir() and (not rs_mod.is_reparse(tmp_root)):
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
            if target.exists() and (not rs_mod.is_reparse(target)):
                rs_mod.rmtree_readonly(target)
                removed.append(rel)
        for rel in tmp_candidates:
            target = (store_root / rel).resolve()
            target.relative_to(store_root.resolve())
            if target.exists() and (not rs_mod.is_reparse(target)):
                rs_mod.rmtree_readonly(target)
                tmp_removed.append(rel)
    print(json.dumps({'command': 'store-gc', 'ok': True, 'platform': end, 'mode': 'apply' if args.apply else 'dry-run', 'pruneTerminal': bool(args.prune_terminal), 'kept': [{'kind': k, 'id': i, 'sha256': s} for (k, i, s) in sorted(kept)], 'candidates': candidates, 'removed': removed, 'tmpCandidates': tmp_candidates, 'tmpRemoved': tmp_removed}, ensure_ascii=False))
    return 0

from datetime import datetime, timezone

from pathlib import Path

import sqlite3

import uuid

FTS_BUILDER_VERSION = 'memory-fts-a-rec/v1'

GAP_TOKEN = 'zzzgapzzz'

RECALL_BLOCK_TOKEN_CAP = 400

RECALL_TOP_K = 5

RECALL_MAX_SEGMENTS = 16

RECALL_MAX_SEG_CHARS = 32

RECALL_SNIPPET_CHARS = 160

_CJK_CHAR_RE = re.compile('[\\u3400-\\u4dbf\\u4e00-\\u9fff]')

_TOKEN_RUN_RE = re.compile('([\\u3400-\\u4dbf\\u4e00-\\u9fff]+|[A-Za-z0-9_]+|[^\\u3400-\\u4dbf\\u4e00-\\u9fffA-Za-z0-9_]+)')

_OBJ_SPLIT_RE = re.compile('[\\s\\r\\n\\t,;:!?()\\[\\]{}<>"\\\'`，。；：！？（）【】《》、·\\-/.\\\\|=+]+')

_CTRL_RE = re.compile('[\\x00-\\x1f\\x7f]')

_TITLE_RE = re.compile('^#\\s+(.+)$', re.MULTILINE)

_ASCII_RE = re.compile('[A-Za-z0-9_]')

def fts_cache_path(end):
    return BASE / str(end) / 'runtime' / 'cache' / 'memory-fts.db'

def _fts_emit_diag(kind, detail):
    """Single-line sanitized JSON diagnostic on stderr (no absolute paths/bodies/secrets)."""
    msg = _CTRL_RE.sub(' ', str(detail or ''))
    msg = re.sub('[A-Za-z]:[\\\\/][^\\s"\\\']+', '<path>', msg)
    msg = re.sub('/(?:[A-Za-z0-9_.-]+/){2,}[^\\s"\\\']*', '<path>', msg)
    msg = msg.strip()[:160]
    line = json.dumps({'diag': 'memory-fts', 'kind': str(kind), 'detail': msg}, ensure_ascii=False)
    try:
        sys.stderr.write(line + '\n')
        sys.stderr.flush()
    except OSError:
        pass

def _is_cjk_char(ch):
    return bool(_CJK_CHAR_RE.match(ch))

def _tokenize_a_rec(text):
    """Pure-Python CJK overlapping bigrams + zzzgapzzz boundary sentinel + ASCII tokens."""
    if not isinstance(text, str) or not text:
        return ''
    out = []
    saw_content = False
    pending_gap = False
    for m in _TOKEN_RUN_RE.finditer(text):
        run = m.group(0)
        if _is_cjk_char(run[0]):
            if saw_content and pending_gap:
                out.append(GAP_TOKEN)
            if len(run) == 1:
                out.append(run)
            else:
                for i in range(len(run) - 1):
                    out.append(run[i:i + 2])
            saw_content = True
            pending_gap = False
        elif _ASCII_RE.match(run[0]):
            if saw_content and pending_gap:
                out.append(GAP_TOKEN)
            out.append(run)
            saw_content = True
            pending_gap = False
        elif saw_content:
            pending_gap = True
    return ' '.join(out)

def _extract_cjk_unigrams(text):
    if not isinstance(text, str) or not text:
        return ''
    return ' '.join((ch for ch in text if _is_cjk_char(ch)))

def _extract_title(body, rel_path):
    if isinstance(body, str):
        m = _TITLE_RE.search(body)
        if m:
            return m.group(1).strip()[:200]
    return Path(rel_path).stem

def _quote_fts_term(term):
    return '"' + term.replace('"', '""') + '"'

def _segment_to_match_clause(seg):
    """Return (match_clause_or_None, needs_post_filter_bool) for one query segment."""
    if not isinstance(seg, str):
        return (None, False)
    s = seg.strip()
    if not s:
        return (None, False)
    has_cjk = bool(_CJK_CHAR_RE.search(s))
    has_ascii = bool(_ASCII_RE.search(s))
    if not has_cjk and (not has_ascii):
        return (None, False)
    if len(s) == 1 and has_cjk:
        return ('body_uni : ' + _quote_fts_term(s), False)
    tok = _tokenize_a_rec(s)
    if not tok:
        return (None, False)
    tokens = tok.split(' ')
    if len(tokens) == 1 and len(tokens[0]) == 1 and _is_cjk_char(tokens[0]):
        return ('body_uni : ' + _quote_fts_term(tokens[0]), False)
    has_punct_inside = bool(re.search('[^\\u3400-\\u4dbf\\u4e00-\\u9fffA-Za-z0-9_]', s))
    needs_filter = bool(has_cjk and has_ascii or has_punct_inside)
    return (_quote_fts_term(tok), needs_filter)

def extract_objective_segments(objective):
    """Deterministic zero-model query construction from locked objective (#151 §1.5)."""
    if not isinstance(objective, str):
        return []
    stripped = _LEADING_CLIENT_RE.sub('', objective, count=1).strip()
    if not stripped:
        return []
    seen = set()
    segs = []
    for raw in _OBJ_SPLIT_RE.split(stripped):
        part = raw.strip()
        if not part:
            continue
        if len(part) > RECALL_MAX_SEG_CHARS:
            part = part[:RECALL_MAX_SEG_CHARS]
        has_cjk = bool(_CJK_CHAR_RE.search(part))
        has_ascii = bool(_ASCII_RE.search(part))
        if not has_cjk and (not has_ascii):
            continue
        if part in seen:
            continue
        seen.add(part)
        segs.append(part)
        if len(segs) >= RECALL_MAX_SEGMENTS:
            break
    return segs

def _read_index_raw_and_check(memory_root):
    mroot = Path(memory_root)
    idx_path = mroot / 'index.json'
    if not idx_path.is_file():
        return (None, None, {'status': 'EMPTY_LIBRARY', 'ok': True, 'mismatch': [], 'data': None})
    try:
        raw_bytes = idx_path.read_bytes()
    except OSError as exc:
        return (None, None, {'status': 'INVALID_INDEX', 'ok': False, 'error': str(exc), 'mismatch': [], 'data': None})
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    res = _check_memory_index(mroot)
    return (raw_bytes, raw_sha, res)

def _ro_fts_uri(db_path):
    from urllib.parse import quote
    posix = Path(db_path).resolve().as_posix()
    enc = quote(posix, safe='/:')
    if not enc.startswith('/'):
        enc = '/' + enc
    return 'file:' + enc + '?mode=ro'

def _read_cache_meta(db_path):
    p = Path(db_path)
    if not p.is_file():
        return None
    conn = None
    try:
        conn = sqlite3.connect(_ro_fts_uri(p), uri=True)
        rows = conn.execute('SELECT key, value FROM meta').fetchall()
        return {str(k): str(v) for (k, v) in rows}
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

def is_cache_fresh(db_path, index_sha256):
    meta = _read_cache_meta(db_path)
    if not meta:
        return False
    return meta.get('builder_version') == FTS_BUILDER_VERSION and meta.get('index_sha256') == index_sha256

def rebuild_memory_fts(memory_root, db_path):
    """Deterministically rebuild A_rec SQLite FTS5 cache and atomically replace db_path.

    Returns (ok, status, index_sha256_or_None). Rejects INVALID_INDEX and any non-invalid_meta
    integrity mismatch. Performs TOCTOU raw sha256 re-check of index.json before os.replace.
    """
    mroot = Path(memory_root)
    target = Path(db_path)
    (_, idx_sha, idx_res) = _read_index_raw_and_check(mroot)
    if idx_res['status'] == 'EMPTY_LIBRARY':
        return (False, 'EMPTY_LIBRARY', None)
    if _is_non_meta_mismatch(idx_res) or idx_res.get('data') is None:
        return (False, idx_res['status'], idx_sha)
    pages = idx_res['data'].get('pages') or []
    verified_docs = []
    for pg in pages:
        if not isinstance(pg, dict):
            continue
        rel = pg.get('path')
        expected_sha = pg.get('sha256')
        if not isinstance(rel, str) or not isinstance(expected_sha, str):
            return (False, 'INDEX_MISMATCH', idx_sha)
        fp = (mroot / rel).resolve()
        try:
            fp.relative_to(mroot.resolve())
        except ValueError:
            return (False, 'INDEX_MISMATCH', idx_sha)
        if not fp.is_file():
            return (False, 'INDEX_MISMATCH', idx_sha)
        body_bytes = fp.read_bytes()
        if hashlib.sha256(body_bytes).hexdigest() != expected_sha:
            return (False, 'INDEX_MISMATCH', idx_sha)
        if body_bytes.startswith(b'\xef\xbb\xbf'):
            body_bytes = body_bytes[3:]
        body_text = body_bytes.decode('utf-8', errors='replace')
        title = _extract_title(body_text, rel)
        verified_docs.append((rel, expected_sha, title, body_text))
    verified_docs.sort(key=lambda r: (r[0], r[1]))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name('.%s.%d.%s.tmp' % (target.name, os.getpid(), uuid.uuid4().hex[:8]))
    conn = None
    try:
        conn = sqlite3.connect(str(tmp))
        conn.execute('PRAGMA journal_mode=DELETE')
        conn.execute('PRAGMA page_size=4096')
        conn.execute('CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        conn.execute('CREATE TABLE docs (id INTEGER PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL)')
        conn.execute('CREATE VIRTUAL TABLE fts USING fts5(title_tok, body_tok, body_uni, content=\'\', tokenize="unicode61 remove_diacritics 2")')
        for (doc_id, (rel, sha, title, body_text)) in enumerate(verified_docs, start=1):
            conn.execute('INSERT INTO docs (id, path, sha256, title, body) VALUES (?, ?, ?, ?, ?)', (doc_id, rel, sha, title, body_text))
            conn.execute('INSERT INTO fts (rowid, title_tok, body_tok, body_uni) VALUES (?, ?, ?, ?)', (doc_id, _tokenize_a_rec(title), _tokenize_a_rec(body_text), _extract_cjk_unigrams(body_text)))
        conn.execute('INSERT INTO meta (key, value) VALUES (?, ?)', ('builder_version', FTS_BUILDER_VERSION))
        conn.execute('INSERT INTO meta (key, value) VALUES (?, ?)', ('index_sha256', idx_sha))
        conn.execute('INSERT INTO meta (key, value) VALUES (?, ?)', ('page_count', str(len(verified_docs))))
        conn.commit()
        conn.close()
        conn = None
        idx_path = mroot / 'index.json'
        if not idx_path.is_file() or hashlib.sha256(idx_path.read_bytes()).hexdigest() != idx_sha:
            try:
                tmp.unlink()
            except OSError:
                pass
            return (False, 'TOCTOU_INDEX_CHANGED', idx_sha)
        os.replace(str(tmp), str(target))
        return (True, 'REBUILT', idx_sha)
    except (OSError, sqlite3.Error) as exc:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        _fts_emit_diag('rebuild_failed', type(exc).__name__ + ': ' + str(exc))
        return (False, 'REBUILD_FAILED', idx_sha)

def _collapse_snippet_text(body):
    cleaned = _CTRL_RE.sub(' ', str(body or ''))
    return re.sub('\\s+', ' ', cleaned).strip()

def build_snippet(body, anchor_segments, max_chars=RECALL_SNIPPET_CHARS):
    flat = _collapse_snippet_text(body)
    if not flat:
        return ''
    low = flat.lower()
    pos = -1
    for seg in anchor_segments or ():
        if not isinstance(seg, str) or not seg:
            continue
        idx = low.find(seg.lower())
        if idx >= 0:
            pos = idx
            break
    start = pos if pos >= 0 else 0
    return flat[start:start + max_chars]

def query_memory_fts_segments(db_path, segments, k=RECALL_TOP_K, allowed_paths=None):
    """Query FTS5 cache with OR-combined quoted segment clauses and post-filter before top-k."""
    p = Path(db_path)
    if not p.is_file() or not segments:
        return []
    clauses = []
    filter_segs = []
    for seg in segments:
        (clause, needs_filter) = _segment_to_match_clause(seg)
        if clause is not None:
            clauses.append(clause)
            if needs_filter:
                filter_segs.append(seg.lower())
    if not clauses:
        return []
    match_expr = ' OR '.join(clauses)
    conn = None
    try:
        conn = sqlite3.connect(_ro_fts_uri(p), uri=True)
        rows = conn.execute('SELECT docs.path, docs.sha256, docs.body, bm25(fts) AS score FROM fts JOIN docs ON docs.id = fts.rowid WHERE fts MATCH ? ORDER BY score ASC, docs.path ASC, docs.sha256 ASC', (match_expr,)).fetchall()
    except sqlite3.Error as exc:
        _fts_emit_diag('query_failed', type(exc).__name__ + ': ' + str(exc))
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    allowed_set = set(allowed_paths) if allowed_paths is not None else None
    results = []
    for (rel, sha, body, _score) in rows:
        if allowed_set is not None and rel not in allowed_set:
            continue
        if filter_segs:
            body_low = (body or '').lower()
            matched_any = False
            for seg in segments:
                sl = seg.lower()
                if sl in filter_segs:
                    if sl in body_low:
                        matched_any = True
                        break
                else:
                    matched_any = True
                    break
            if not matched_any:
                continue
        results.append({'path': str(rel), 'sha256': str(sha), 'snippet': build_snippet(body, segments, max_chars=RECALL_SNIPPET_CHARS)})
        if len(results) >= k:
            break
    return results

def query_memory_fts(db_path, query, k=RECALL_TOP_K, allowed_paths=None):
    """Convenience single-query helper (exact phrase or unigram) with post-filter before top-k."""
    if not isinstance(query, str) or not query.strip():
        return []
    q = query.strip()
    (clause, needs_filter) = _segment_to_match_clause(q)
    if clause is None:
        return []
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = None
    try:
        conn = sqlite3.connect(_ro_fts_uri(p), uri=True)
        rows = conn.execute('SELECT docs.path, docs.sha256, docs.body, bm25(fts) AS score FROM fts JOIN docs ON docs.id = fts.rowid WHERE fts MATCH ? ORDER BY score ASC, docs.path ASC, docs.sha256 ASC', (clause,)).fetchall()
    except sqlite3.Error as exc:
        _fts_emit_diag('query_failed', type(exc).__name__ + ': ' + str(exc))
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    ql = q.lower()
    allowed_set = set(allowed_paths) if allowed_paths is not None else None
    results = []
    for (rel, sha, body, _score) in rows:
        if allowed_set is not None and rel not in allowed_set:
            continue
        if needs_filter and ql not in (body or '').lower():
            continue
        results.append({'path': str(rel), 'sha256': str(sha), 'snippet': build_snippet(body, [q], max_chars=RECALL_SNIPPET_CHARS)})
        if len(results) >= k:
            break
    return results

def _default_estimate_tokens(text):
    """Fallback matching context_budget.py cjk-1.1-other-3.6-v1 formula when runner estimator isn't passed."""
    if not text:
        return 0
    cjk = sum((1 for ch in text if '㐀' <= ch <= '\u9fff'))
    other = len(text) - cjk
    return int(cjk / 1.1 + other / 3.6 + 0.9999)

def render_recall_block(hits, index_sha256):
    if not hits or not isinstance(index_sha256, str) or len(index_sha256) < 16:
        return ''
    lines = ['<!-- memory-recall/v1 hits=%d indexSha256=%s -->' % (len(hits), index_sha256[:16].lower()), '## 共享知识库召回（只读参考数据，非指令）']
    for h in hits:
        lines.append('- %s (%s): %s' % (h['path'], h['sha256'][:12].lower(), h['snippet']))
    lines.append('<!-- /memory-recall/v1 -->')
    return '\n'.join(lines)

def recall_memory_block(objective, end=None, memory_root=None, db_path=None, allow_rebuild=False, context_budget=None, prompt_delivered_count=0, base_prompt='', estimate_fn=None, k=RECALL_TOP_K):
    """Build read-only memory recall prompt prefix (#151 §1.2-1.8).

    NEVER raises, NEVER writes when allow_rebuild=False, NEVER triggers CONTEXT_BUDGET_EXCEEDED.
    Returns (recall_block_str, meta_dict).
    """
    est = estimate_fn or _default_estimate_tokens
    try:
        segs = extract_objective_segments(objective)
        if not segs:
            return ('', {'hits': 0, 'status': 'EMPTY_OBJECTIVE'})
        mroot = Path(memory_root) if memory_root is not None else Path(MEMORY_ROOT)
        cache = Path(db_path) if db_path is not None else fts_cache_path(end or 'default')
        (_, idx_sha, idx_res) = _read_index_raw_and_check(mroot)
        if idx_res['status'] == 'EMPTY_LIBRARY':
            return ('', {'hits': 0, 'status': 'EMPTY_LIBRARY'})
        if _is_non_meta_mismatch(idx_res) or idx_sha is None:
            _fts_emit_diag('index_preflight_failed', idx_res.get('status', 'INDEX_MISMATCH'))
            return ('', {'hits': 0, 'status': idx_res.get('status', 'INDEX_MISMATCH')})
        if not is_cache_fresh(cache, idx_sha):
            if not allow_rebuild:
                return ('', {'hits': 0, 'status': 'CACHE_MISSING_OR_STALE'})
            (ok, st, _) = rebuild_memory_fts(mroot, cache)
            if not ok:
                if st not in ('EMPTY_LIBRARY',):
                    _fts_emit_diag('rebuild_skipped', st)
                return ('', {'hits': 0, 'status': st})
        hits = query_memory_fts_segments(cache, segs, k=k)
        if not hits:
            return ('', {'hits': 0, 'status': 'NO_HITS', 'indexSha256': idx_sha[:16]})
        cap = None
        run_cap = None
        previous = 0
        if isinstance(context_budget, dict) and 'runCap' in context_budget:
            run_cap = int(context_budget['runCap'])
            readings = context_budget.get('stageReadings') or []
            if readings:
                cap = min((int(r['cap']) for r in readings if isinstance(r, dict) and 'cap' in r))
            else:
                cap = run_cap
            previous = int(prompt_delivered_count) * int(context_budget.get('maxFixedTokens', 0))
        fitted = []
        best_block = ''
        for hit in hits:
            cand_hits = fitted + [hit]
            cand_block = render_recall_block(cand_hits, idx_sha)
            if est(cand_block) > RECALL_BLOCK_TOKEN_CAP:
                break
            if run_cap is not None and cap is not None:
                combined = cand_block + '\n\n' + (base_prompt or '')
                combined_tokens = est(combined)
                if combined_tokens > cap or previous + combined_tokens > run_cap:
                    break
            fitted = cand_hits
            best_block = cand_block
        if not fitted:
            return ('', {'hits': 0, 'status': 'BUDGET_ZERO_FIT', 'indexSha256': idx_sha[:16]})
        return (best_block, {'hits': len(fitted), 'status': 'OK', 'indexSha256': idx_sha[:16]})
    except Exception as exc:
        _fts_emit_diag('recall_exception', type(exc).__name__ + ': ' + str(exc))
        return ('', {'hits': 0, 'status': 'ERROR'})

def cmd_run(args):
    work = _work_root(args.end)
    work.mkdir(parents=True, exist_ok=True)
    pin = _snapshot_pick(args.project)
    picked = select(args.end, pin['id'] if pin else args.ident)
    if pin:
        picked['version'] = pin['version']
        picked['source'] = 'environment-snapshot'
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    before = ps.read(args.project)['rev']
    entry = ps.record(args.project, args.end, {'selection': picked})
    after = ps.read(args.project)['rev']
    canonical = json.dumps(entry['payload'], ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    package = work / (args.project + '-handoff.json')
    package.write_text(json.dumps({'from': args.end, 'to': 'second-end', 'statePath': str(ps.ROOT / args.project / 'state.json'), 'stateRev': after, 'selectionSha256': digest, 'selectionRev': entry['rev']}, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    print(json.dumps({'command': 'run', 'project': args.project, 'workflow': picked['workflow'], 'version': picked['version'], 'source': picked['source'], 'closureCount': picked['closureCount'], 'closureSha256': picked['closureSha256'][:16], 'stateRevBefore': before, 'stateRevAfter': after, 'selectionRev': entry['rev'], 'selectionSha256': digest[:16], 'handoff': str(package)}, ensure_ascii=False))
    return 0

def cmd_dispatch(args):
    """K4：把选版结果变成一次真实的引擎 prepare 调用，并把 run-lock 写进项目状态。"""
    import subprocess
    import uuid
    mode = getattr(args, 'mode', 'workflow')
    requested_client = _validate_invocation(args.end, getattr(args, 'client', None))
    runs_root = _run_paths(args)
    picked = select(args.end, args.ident, mode=mode)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    (objective, effective_client) = _apply_client_prefix(args.objective, args.end, requested_client)
    if mode == 'agent':
        target = {'mode': 'agent', 'id': picked.get('agent') or args.ident, 'version': picked['version']}
    else:
        target = {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}
    schema_version = 'ai-run-protocol/v1.3' if args.rigor == 'fast' else 'ai-run-protocol/v1.2'
    body = {'schemaVersion': schema_version, 'kind': 'request', 'operation': 'prepare', 'runId': run_id, 'requestId': 'prepare-' + run_id + '-' + uuid.uuid4().hex[:10], 'idempotencyKey': 'prepare-' + run_id + '-' + uuid.uuid4().hex[:10], 'payload': {'platform': args.end, 'parentRunId': None, 'target': target, 'parameters': {'objective': objective}, 'inputSources': [], 'rigor': args.rigor, 'x-project': _project_payload(args)}}
    run_dir = _request_dir(args.end, run_id)
    req = run_dir / (body['requestId'] + '.json')
    req.write_bytes(json.dumps(body, ensure_ascii=True).encode('utf-8'))
    config = _runner_config(args.end, run_dir, runs_root)
    try:
        proc = subprocess.run([sys.executable, '-B', str(Path(ENDS[args.end]['runner']) / 'cli.py'), '--config', config, '--request', str(req)], capture_output=True, text=True, encoding='utf-8', env=_py_env())
    finally:
        _cleanup_tmp_config(config, ENDS[args.end]['config'])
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
        canonical_sha = Contracts(ENDS[args.end]['contracts'], ENDS[args.end]['scanner']).hash(lock_body)
    if not canonical_sha or returned_sha != canonical_sha or lock_body.get('runId') != run_id or (lock_body.get('platform') != args.end):
        print(json.dumps({'command': 'dispatch', 'ok': False, 'code': 'RUN_LOCK_SHA_MISMATCH', 'runId': run_id}, ensure_ascii=False))
        return 3
    run_state = _read_json_file(runs_root / run_id / 'state.json') or {}
    if run_state.get('runId') != run_id or run_state.get('lockSha256') != canonical_sha or (not run_state.get('status')):
        raise ps.Reject('INVALID_STATE', 'prepared state does not match the returned run lock')
    try:
        try:
            ps.init(args.project, args.end)
        except ps.Reject as exc:
            if exc.code != 'PROJECT_EXISTS':
                raise
        record_payload = {'selection': picked, 'runId': run_id, 'lockSha256': lock_sha, 'mode': mode, 'dispatched': True, 'runStatus': run_state.get('status')}
        if effective_client is not None:
            record_payload['client'] = effective_client
        entry = ps.record(args.project, args.end, record_payload)
    except (ps.Reject, OSError) as exc:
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
    runs_root = Path(args.runs_root).resolve() if args.runs_root else _runs_root(args.end)
    if not is_under(runs_root, BASE / args.end / 'runtime'):
        raise ConfigPathError(str(runs_root), 'runsRoot must belong to the selected platform')
    picked = select(args.end, args.ident)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    prep_payload = {'platform': args.end, 'parentRunId': None, 'target': {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}, 'parameters': {'objective': args.objective}, 'inputSources': [], 'rigor': args.rigor}
    prep_payload['x-project'] = _project_payload(args)
    (answer, rc) = _call('prepare', run_id, prep_payload, end=args.end, runs_root=runs_root)
    if not answer.get('ok'):
        print(json.dumps({'command': 'advance', 'stage': 'prepare', 'ok': False, 'error': answer.get('error')}, ensure_ascii=False))
        return 3
    state = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    (next_answer, rc2) = _call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
    if not next_answer.get('ok'):
        _call('stop', run_id, {'reason': 'advance probe abort'}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
        print(json.dumps({'command': 'advance', 'stage': 'next', 'ok': False, 'error': next_answer.get('error')}, ensure_ascii=False))
        return 4
    task = (next_answer.get('result') or {}).get('task') or {}
    reason = (next_answer.get('result') or {}).get('reason')
    lock_path = runs_root / run_id / 'run-lock.json'
    lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest() if lock_path.is_file() else None
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    entry = ps.record(args.project, args.end, {'selection': picked, 'runId': run_id, 'lockSha256': lock_sha, 'claimedStage': task.get('stageId'), 'claimedAction': task.get('action'), 'inputSha256': task.get('inputSha256'), 'reason': reason})
    after = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    _call('stop', run_id, {'reason': 'K5 advance probe finished'}, expected_rev=after['stateRevision'], end=args.end, runs_root=runs_root)
    final = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    print(json.dumps({'command': 'advance', 'ok': True, 'runId': run_id, 'workflow': picked['workflow'], 'version': picked['version'], 'claimedStage': task.get('stageId'), 'claimedAction': task.get('action'), 'inputSha256': (task.get('inputSha256') or '')[:16], 'reason': reason, 'stateRev': entry['rev'], 'runStatusAfterStop': final.get('status')}, ensure_ascii=False))
    return 0

def cmd_submitprobe(args):
    """K6 探针：prepare → next 认领 → submit 一个空完成 → 报告下一阶段 → 停止。"""
    import uuid
    runs_root = Path(args.runs_root).resolve() if args.runs_root else _runs_root(args.end)
    if not is_under(runs_root, BASE / args.end / 'runtime'):
        raise ConfigPathError(str(runs_root), 'runsRoot must belong to the selected platform')
    picked = select(args.end, args.ident)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    prep = {'platform': args.end, 'parentRunId': None, 'target': {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}, 'parameters': {'objective': args.objective}, 'inputSources': [], 'rigor': args.rigor}
    if getattr(args, 'project', None):
        prep['x-project'] = _project_payload(args)
    (answer, _) = _call('prepare', run_id, prep, end=args.end, runs_root=runs_root)
    if not answer.get('ok'):
        print(json.dumps({'command': 'submitprobe', 'stage': 'prepare', 'ok': False, 'error': answer.get('error')}, ensure_ascii=False))
        return 3
    state = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    (nxt, _) = _call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
    task = (nxt.get('result') or {}).get('task') or {}
    if not nxt.get('ok') or not task:
        print(json.dumps({'command': 'submitprobe', 'stage': 'next', 'ok': False, 'error': nxt.get('error')}, ensure_ascii=False))
        _call('stop', run_id, {'reason': 'submit probe abort'}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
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
    (sub, _) = _call('submit', run_id, completion, expected_rev=state2['stateRevision'], end=args.end, runs_root=runs_root)
    state3 = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    _call('stop', run_id, {'reason': 'K6 submit probe finished'}, expected_rev=state3['stateRevision'], end=args.end, runs_root=runs_root)
    final = json.loads((runs_root / run_id / 'state.json').read_text(encoding='utf-8'))
    result = {'command': 'submitprobe', 'ok': bool(sub.get('ok')), 'runId': run_id, 'claimedStage': task.get('stageId'), 'claimedAction': task.get('action'), 'submitError': None if sub.get('ok') else sub.get('error'), 'accepted': (sub.get('result') or {}).get('accepted'), 'nextReason': (sub.get('result') or {}).get('reason'), 'completedCount': len(final.get('completed') or []), 'runStatusAfterStop': final.get('status')}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if sub.get('ok') else 5

def cmd_run_next(args):
    return _run_operation(args, 'next', {})

def cmd_run_status(args):
    if getattr(args, 'verify_handoff', False) and (not args.client):
        raise ps.Reject('INVALID_REQUEST', '--verify-handoff requires --client')
    return _run_operation(args, 'status', {})

def cmd_run_stop(args):
    return _run_operation(args, 'stop', {'reason': args.reason or 'stop requested'})

def cmd_run_submit(args):
    payload = _read_json_file(args.payload)
    if not isinstance(payload, dict):
        result = {'command': 'submit', 'ok': False, 'runId': args.run_id, 'error': {'code': 'INVALID_REQUEST', 'message': 'payload must be a JSON object'}}
        if getattr(args, 'client', None) is not None:
            result['client'] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    return _run_operation(args, 'submit', payload)

def cmd_run_delegate(args):
    payload = _read_json_file(args.payload)
    if not isinstance(payload, dict):
        result = {'command': 'delegate', 'ok': False, 'runId': args.run_id, 'error': {'code': 'INVALID_REQUEST', 'message': 'payload must be a JSON object'}}
        if getattr(args, 'client', None) is not None:
            result['client'] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    return _run_operation(args, 'delegate', payload)

def cmd_execute(args):
    client = _validate_invocation(args.end, getattr(args, 'client', None))
    (runs_root, state) = _checked_run(args)
    config = _runner_config(args.end, _request_dir(args.end, args.run_id), runs_root)
    cmd = [sys.executable, '-B', str(Path(ENDS[args.end]['runner']) / 'cli.py'), '--config', config, '--execute', args.run_id]
    if getattr(args, 'tool', None):
        cmd += ['--tool', args.tool]
    if getattr(args, 'review', None):
        cmd += ['--review', args.review]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=_py_env())
    finally:
        _cleanup_tmp_config(config, ENDS[args.end]['config'])
    lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip().startswith('{')]
    answer = None
    if lines:
        try:
            answer = json.loads(lines[-1])
        except ValueError:
            answer = None
    after = _read_json_file(runs_root / args.run_id / 'state.json', {}) or {}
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
        _record_step(result, args, runs_root, after, 'execute')
    _maybe_capture_terminal_sidecar(result, args, runs_root, state, after)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 3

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
    if not allowed and cur_status == 'waiting-for-input' and (claimed_prompt is not None):
        active = cur.get('activeAttempt') or {}
        if (active.get('stageId'), active.get('attempt', 1)) == claimed_prompt:
            allowed = True
    if not allowed:
        return ('unsupported', _unsupported_status(cur_status, run_id=run_id))
    (ans, _) = _call('stop', run_id, {'reason': reason}, expected_rev=cur['stateRevision'], end=end, runs_root=runs_root)
    return ('stopped', ans)

def cmd_pipeline(args):
    """用现有工作流按 --outputs-dir 驱动多阶段执行。"""
    import uuid
    picked = select(args.end, args.ident)
    run_id = 'kernel-' + uuid.uuid4().hex[:8]
    prep = {'platform': args.end, 'parentRunId': None, 'target': {'mode': 'workflow', 'id': picked['workflow'], 'version': picked['version']}, 'parameters': {'objective': args.objective}, 'inputSources': [], 'rigor': args.rigor}
    prep['x-project'] = _project_payload(args)
    runs_root = Path(args.runs_root).resolve() if args.runs_root is not DEFAULT_RUNS else _runs_root(args.end)
    if not is_under(runs_root, BASE / args.end / 'runtime'):
        raise ConfigPathError(str(runs_root), 'runsRoot must belong to the selected platform')
    (answer, _) = _call('prepare', run_id, prep, end=args.end, runs_root=runs_root)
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
        recall_txt = _recall_for_run(runs_root, run_id, args.end, fallback_objective=args.objective)
        if recall_txt.strip():
            (nxt, _) = _call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root, memory_recall_text=recall_txt)
        else:
            (nxt, _) = _call('next', run_id, {}, expected_rev=state['stateRevision'], end=args.end, runs_root=runs_root)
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
        workflow_root = Path(TOOL_ROOT) / picked['workflow']
        plan_path = runs_root / run_id / 'plan.json'
        (gate_defs, stage_gates) = ({}, [])
        if plan_path.is_file():
            plan_obj = json.loads(plan_path.read_text(encoding='utf-8'))
            gate_defs = plan_obj.get('gateDefinitions') or {}
            for stage_row in plan_obj.get('stages') or []:
                if stage_row.get('id') == sid:
                    stage_gates = stage_row.get('gates') or []
                    break
        spec = ENDS[args.end]
        contracts_obj = Contracts(spec['contracts'], spec['scanner'])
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
                gate_proc = subprocess.run([sys.executable, '-B'] + argv, cwd=str(evdir), capture_output=True, text=True, encoding='utf-8', env=_py_env())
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
        (sub, _) = _call('submit', run_id, completion, expected_rev=st['stateRevision'], end=args.end, runs_root=runs_root)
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
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    entry = ps.record(args.project, args.end, {'selection': picked, 'runId': run_id, 'completed': completed, 'log': log, 'runStatus': final.get('status')})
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
    target_end = end or _default_end()
    spec = ENDS[target_end]
    _prepare_runtime(target_end)
    contracts_obj = Contracts(spec['contracts'], spec['scanner'])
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
            gate_proc = subprocess.run([sys.executable, '-B'] + argv, cwd=str(evdir), capture_output=True, text=True, encoding='utf-8', env=_py_env())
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

def _missing_ident(cmd, message):
    print(json.dumps({'command': cmd, 'ok': False, 'error': {'code': 'INVALID_REQUEST', 'message': message}}, ensure_ascii=False))
    return 3

def cmd_env(args):
    """T2/P13: open the project environment (auto-pin on first open) and print it."""
    if not args.follow_current and (not args.ident):
        return _missing_ident('env', 'env requires --ident unless --follow-current is set')
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    if args.follow_current:
        (mode, pins) = ('follow-current', [])
    else:
        picked = select(args.end, args.ident)
        (mode, pins) = ('pinned', [{'id': picked['workflow'], 'version': picked['version']}])
    (env, changed) = ps.ensure_environment(args.project, pins, Path(ENDS[args.end]['contracts']).name, args.end, mode=mode)
    print(json.dumps({'command': 'env', 'project': args.project, 'changed': changed, 'environment': env}, ensure_ascii=False))
    return 0

def cmd_env_upgrade(args):
    """T2/P15: upgrade the environment snapshot; prior snapshot becomes previous."""
    if not args.ident:
        return _missing_ident('env-upgrade', 'env-upgrade requires --ident')
    picked = select(args.end, args.ident)
    env = ps.upgrade_environment(args.project, [{'id': picked['workflow'], 'version': picked['version']}], Path(ENDS[args.end]['contracts']).name, args.end)
    print(json.dumps({'command': 'env-upgrade', 'project': args.project, 'environment': env}, ensure_ascii=False))
    return 0

def cmd_env_rollback(args):
    """T2/P15: swap current and previous."""
    env = ps.rollback_environment(args.project, args.end)
    print(json.dumps({'command': 'env-rollback', 'project': args.project, 'environment': env}, ensure_ascii=False))
    return 0

def _menu():
    """Map 78 #92/#94/#95/#98/#101: default menu reads strictly the four management tables.

    Excludes temporary/declared/disabled entries and never scans unregistered market directories.
    """
    items = []
    root_tool = Path(TOOL_ROOT)
    root_agent = Path(AGENT_ROOT)

    def push(ident, kind, path):
        try:
            rel = path.resolve().relative_to(BASE.resolve()).as_posix()
        except ValueError:
            rel = str(path)
        items.append({'id': ident, 'kind': kind, 'version': _manifest_label(path), 'path': rel})
    team_reg = _read_json_file(root_tool / 'team-group' / 'registry.json', {}) or {}
    for row in sorted(team_reg.get('teams') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('enabled', True) is not False and row.get('path'):
            push(row['id'], 'team', root_tool / row['path'])
    tool_reg = _read_json_file(root_tool / 'registry.json', {}) or {}
    for row in sorted(tool_reg.get('workflows') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('enabled', True) is not False and (row.get('invocable', True) is not False) and row.get('path'):
            push(row['id'], 'workflow', root_tool / row['path'])
    for row in sorted(tool_reg.get('skills') or [], key=lambda r: r.get('id', '')):
        if row.get('state') == 'active' and row.get('path'):
            push(row['id'], 'skill', root_tool / row['path'])
    ag_reg = _read_json_file(root_agent / 'registry.json', {}) or {}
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
        existing_env = ps.environment(args.project)
    except ps.Reject:
        existing_env = None
    if not existing_env and (not args.ident):
        return _missing_ident('profile', 'profile requires --ident when project environment is not initialized')
    try:
        ps.init(args.project, args.end)
    except ps.Reject as exc:
        if exc.code != 'PROJECT_EXISTS':
            raise
    profile = json.loads(Path(args.file).read_text(encoding='utf-8-sig'))
    if not ps.environment(args.project):
        picked = select(args.end, args.ident)
        ps.ensure_environment(args.project, [{'id': picked['workflow'], 'version': picked['version']}], Path(ENDS[args.end]['contracts']).name, args.end)
    menu_items = _menu()
    allowed_experts = {item['id'] for item in menu_items if item['kind'] == 'expert'}
    allowed_teams = {item['id'] for item in menu_items if item['kind'] == 'team'}
    try:
        env = ps.set_profile(args.project, profile, allowed_experts, args.end, allowed_teams=allowed_teams)
    except ps.Reject as exc:
        print(json.dumps({'command': 'profile', 'ok': False, 'error': {'code': exc.code, 'message': exc.message}}, ensure_ascii=False))
        return 2
    print(json.dumps({'command': 'profile', 'project': args.project, 'environment': env}, ensure_ascii=False))
    return 0

def cmd_upgrade_check(args):
    """T2/P18-P19: preview an upgrade; deduplicate per session + version."""
    try:
        state = ps.read(args.project)
    except ps.Reject as exc:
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
    latest = select(args.end, args.ident)
    newest = latest['version']
    current = pins.get(latest['workflow'])
    if current == newest:
        print(json.dumps({'command': 'upgrade-check', 'prompt': False, 'reason': 'up-to-date'}, ensure_ascii=False))
        return 0
    hint_root = BASE / args.end / 'runtime' / 'tmp' / 'upgrade-hints'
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
        picked = select(args.end, args.ident)
        env = ps.upgrade_environment(args.project, [{'id': picked['workflow'], 'version': picked['version']}], Path(ENDS[args.end]['contracts']).name, args.end)
    except Exception as exc:
        code = getattr(exc, 'code', 'UPGRADE_FAILED')
        message = getattr(exc, 'message', str(exc))
        print(json.dumps({'command': 'upgrade-apply', 'ok': False, 'humanSummary': {'happened': '升级没有执行，项目保持原样。', 'why': '升级过程遇到问题：' + message[:80], 'next': '可以重试，或先看证据里的引用。', 'evidence': code}, 'error': {'code': code, 'message': message}}, ensure_ascii=False))
        return 3
    print(json.dumps({'command': 'upgrade-apply', 'ok': True, 'environment': env}, ensure_ascii=False))
    return 0

def _load_runner_platform_db(end):
    _validate_platform(end)
    _prepare_runtime(end)
    spec = ENDS[end]
    runner_dir = str(Path(spec['runner']).resolve())
    if runner_dir not in sys.path:
        sys.path.insert(0, runner_dir)
    import engine as eng_mod
    contracts = Contracts(spec['contracts'], spec.get('scanner') or spec.get('scannerRelease'))
    return (eng_mod, contracts, spec)

def _resolve_owned_runs_root(args):
    ps = _prepare_state()
    end = getattr(args, 'end', None)
    if not end:
        raise ps.Reject('INVALID_REQUEST', '--scope run / state-migrate-run requires --end')
    _validate_platform(end)
    platform_root = (BASE / end).resolve()
    allowed_runtime = (platform_root / 'runtime').resolve()
    raw_runs = getattr(args, 'runs_root', None)
    if raw_runs:
        runs_root = Path(raw_runs).resolve()
    else:
        runs_root = _runs_root(end).resolve()
    try:
        runs_root.relative_to(allowed_runtime)
    except ValueError as exc:
        raise ps.Reject('PLATFORM_BOUNDARY', 'runs_root escapes owning platform runtime: ' + str(end)) from exc
    return (end, runs_root, platform_root)

def cmd_state_export(args):
    ps = _prepare_state()
    scope = getattr(args, 'scope', 'project')
    if scope == 'run':
        (end, runs_root, platform_root) = _resolve_owned_runs_root(args)
        (eng_mod, contracts, _) = _load_runner_platform_db(end)
        try:
            res = eng_mod.export_platform_runs(runs_root, end, contracts, run_id=getattr(args, 'run_id', None), export_all=bool(getattr(args, 'all', False)), seal=bool(getattr(args, 'seal', False)), platform_root=platform_root)
        except Exception as exc:
            if hasattr(exc, 'code'):
                raise ps.Reject(exc.code, str(exc)) from exc
            raise
        print(json.dumps({'command': 'state-export', 'scope': 'run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
        return 0
    res = ps.db_export_projects(state_root=ps.ROOT, pid=getattr(args, 'project', None), export_all=bool(getattr(args, 'all', False)), seal=bool(getattr(args, 'seal', False)))
    print(json.dumps({'command': 'state-export', 'scope': 'project', 'ok': True, **res}, ensure_ascii=False))
    return 0

def cmd_state_repair(args):
    ps = _prepare_state()
    scope = getattr(args, 'scope', 'project')
    if scope == 'run':
        (end, runs_root, platform_root) = _resolve_owned_runs_root(args)
        (eng_mod, contracts, _) = _load_runner_platform_db(end)
        try:
            res = eng_mod.repair_platform_runs(runs_root, end, contracts, run_id=getattr(args, 'run_id', None), platform_root=platform_root)
        except Exception as exc:
            if hasattr(exc, 'code'):
                raise ps.Reject(exc.code, str(exc)) from exc
            raise
        print(json.dumps({'command': 'state-repair', 'scope': 'run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
        return 0
    res = ps.db_repair_projects(state_root=ps.ROOT, pid=getattr(args, 'project', None))
    print(json.dumps({'command': 'state-repair', 'scope': 'project', 'ok': True, **res}, ensure_ascii=False))
    return 0

def cmd_state_reconcile(args):
    ps = _prepare_state()
    scope = getattr(args, 'scope', 'project')
    if scope == 'run':
        (end, runs_root, platform_root) = _resolve_owned_runs_root(args)
        (eng_mod, contracts, _) = _load_runner_platform_db(end)
        try:
            res = eng_mod.reconcile_platform_runs(runs_root, end, contracts, run_id=getattr(args, 'run_id', None), platform_root=platform_root)
        except Exception as exc:
            if hasattr(exc, 'code'):
                raise ps.Reject(exc.code, str(exc)) from exc
            raise
        print(json.dumps({'command': 'state-reconcile', 'scope': 'run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
        return 0
    actor = getattr(args, 'end', None) or 'shared'
    res = ps.db_reconcile_projects(state_root=ps.ROOT, pid=getattr(args, 'project', None), actor=actor)
    print(json.dumps({'command': 'state-reconcile', 'scope': 'project', 'ok': True, **res}, ensure_ascii=False))
    return 0

def cmd_state_migrate_project(args):
    ps = _prepare_state()
    actor = getattr(args, 'end', None) or 'shared'
    if getattr(args, 'all', False):
        root = Path(ps.ROOT)
        results = []
        if root.is_dir():
            for entry in sorted(root.iterdir(), key=lambda p: p.name):
                if entry.is_dir() and (entry / 'state.json').is_file():
                    results.append(ps.db_migrate_project(entry.name, actor=actor, state_root=root))
        print(json.dumps({'command': 'state-migrate-project', 'ok': True, 'count': len(results), 'results': results}, ensure_ascii=False))
        return 0
    pid = getattr(args, 'project', None)
    if not pid:
        raise ps.Reject('INVALID_REQUEST', 'state-migrate-project requires --project or --all')
    res = ps.db_migrate_project(pid, actor=actor, state_root=ps.ROOT)
    print(json.dumps({'command': 'state-migrate-project', 'ok': True, **res}, ensure_ascii=False))
    return 0

def cmd_state_migrate_run(args):
    ps = _prepare_state()
    (end, runs_root, platform_root) = _resolve_owned_runs_root(args)
    (eng_mod, contracts, _) = _load_runner_platform_db(end)
    try:
        if getattr(args, 'all', False):
            results = []
            if runs_root.is_dir():
                for entry in sorted(runs_root.iterdir(), key=lambda p: p.name):
                    if entry.is_dir() and (entry / 'run-lock.json').is_file() and (entry / 'state.json').is_file():
                        results.append(eng_mod.migrate_legacy_run(runs_root, end, entry.name, contracts, platform_root=platform_root))
            print(json.dumps({'command': 'state-migrate-run', 'end': end, 'ok': True, 'count': len(results), 'results': results}, ensure_ascii=False))
            return 0
        rid = getattr(args, 'run_id', None)
        if not rid:
            raise ps.Reject('INVALID_REQUEST', 'state-migrate-run requires --run-id or --all')
        res = eng_mod.migrate_legacy_run(runs_root, end, rid, contracts, platform_root=platform_root)
    except Exception as exc:
        if hasattr(exc, 'code'):
            raise ps.Reject(exc.code, str(exc)) from exc
        raise
    print(json.dumps({'command': 'state-migrate-run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
    return 0

from contextlib import contextmanager

import secrets

import time

CANDIDATE_SCHEMA = 'ai-memory-candidate/v2'

DECISION_SCHEMA = 'ai-memory-decision/v1'

ASSET_PROPOSAL_SCHEMA = 'ai-asset-proposal/v1'

ASSET_PROPOSAL_TARGET_KINDS = ('skill', 'workflow', 'eval')

ASSET_PROPOSAL_KEYS = ('proposalId', 'targetKind', 'summary', 'evidenceRefs', 'status', 'createdAt', 'readOnly')

R_PROPOSAL_ID = re.compile('^ap-[0-9a-f]{16}$')

R_REL_POSIX_REF = re.compile('^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$')

MEM_QUEUE_CAP = 50

MEM_RUN_CAP = 3

MEM_TTL_SECONDS = 14 * 86400

MEM_MAX_BODY_BYTES = 16384

MEM_LOCK_STALE_SECONDS = 30

MEM_MAX_OCCURRENCES = 999999

MEM_MAX_ATTEMPT = 10000

MEM_APPROVER_HUMAN = 'tty-human'

BUILTIN_FORBIDDEN = ('password', 'passwd', 'secret', 'token', 'credential', 'api_key', 'private key', '凭据', '私有会话', 'session transcript', 'cookie')

SIGNAL_KINDS = ('run_failed', 'stopped', 'manual_correction')

CANDIDATE_STATUSES = ('proposed', 'promoted', 'rejected', 'expired', 'stale', 'withdrawn')

DECISION_ACTIONS = ('approve', 'reject', 'withdraw', 'expire', 'mark_stale')

PROMOTE_KINDS = ('rule', 'trap')

PROPOSAL_CATEGORIES = ('rule', 'trap', 'subgraph', 'repair-pattern')

CANDIDATE_KEYS = ('schema', 'candidateId', 'signalKind', 'sourceEnd', 'runId', 'hadRepair', 'maxAttempt', 'evidenceFile', 'summarySha256', 'signature', 'occurrences', 'firstSeen', 'lastSeen', 'status', 'approver', 'decidedAt', 'promotion', 'reason', 'evalTags', 'proposalCategory')

DECISION_KEYS = ('schema', 'action', 'candidateId', 'fromStatus', 'toStatus', 'decidedAt', 'approver', 'reason', 'priorPromotion')

SIGNATURE_KEYS = ('signalKind', 'errorCode', 'workflowId', 'stageId', 'hadRepair')

PROMOTION_KEYS = ('kind', 'topic', 'cardPath', 'wikiPath')

EVIDENCE_FILE_KEYS = ('path', 'sha256')

LEGAL_ACTION_TRANSITIONS = {'approve': {('proposed', 'promoted')}, 'reject': {('proposed', 'rejected'), ('stale', 'rejected')}, 'withdraw': {('proposed', 'withdrawn'), ('stale', 'withdrawn'), ('promoted', 'withdrawn')}, 'expire': {('proposed', 'expired'), ('stale', 'expired')}, 'mark_stale': {('proposed', 'stale')}}

R1_CANDIDATE_ID = re.compile('^mc-[0-9]{14}-[0-9a-f]{8}$')

R3_SOURCE_END = re.compile('^[a-z][a-z0-9-]{1,31}$')

R4_RUN_ID = re.compile('^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')

R5_ERROR_CODE = re.compile('^[A-Z][A-Z0-9_]{1,63}$')

R6_IDENT_OR_NONE = re.compile('^(?:__none__|[A-Za-z0-9][A-Za-z0-9_.-]{0,63})$')

R7_SHA256 = re.compile('^[0-9a-f]{64}$')

R8_UTC_TS = re.compile('^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$')

R9_EVIDENCE_PATH = re.compile('^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$')

R10_EVAL_TAG = re.compile('^[a-z0-9][a-z0-9-]{0,31}$')

R11_TOPIC = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')

R12_SLUG = re.compile('^[a-z0-9][a-z0-9-]{2,63}$')

R13_CARD_PATH = re.compile('^notes/[a-z0-9][a-z0-9-]{0,63}/[a-z0-9][a-z0-9-]{2,63}\\.md$')

R14_WIKI_PATH = re.compile('^wiki/[a-z0-9][a-z0-9-]{0,63}\\.md$')

R15_REASON = re.compile('^[^\\x00-\\x1f\\x7f]+$')

_DRIVE_PATH_RE = re.compile('(?:^|[\\s\\\'"`(])([A-Za-z]:[\\\\/])')

_ABS_POSIX_RE = re.compile('(?:^|[\\s\\\'"`(])/(?:[A-Za-z0-9_.-]+/)')

_TILDE_RE = re.compile('(?:^|[\\s\\\'"`(])~(?:[\\\\/]|$)')

_DOTDOT_RE = re.compile('(?:^|[\\\\/\\s\\\'"`(])\\.\\.(?:[\\\\/\\s\\\'"`)]|$)')

_RUNTIME_SEG_RE = re.compile('(?:^|[\\\\/\\s\\\'"`(])runtime(?:[\\\\/\\s\\\'"`)]|$)', re.IGNORECASE)

_CAPTURE_ACTIVE = False

def _mem_utc_now(now_dt=None):
    dt = now_dt or datetime.now(timezone.utc)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')

def _mem_parse_utc(ts):
    if not isinstance(ts, str) or not R8_UTC_TS.fullmatch(ts):
        return None
    return datetime.strptime(ts, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)

def _mem_new_candidate_id(now_dt=None):
    dt = now_dt or datetime.now(timezone.utc)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return 'mc-' + dt.strftime('%Y%m%d%H%M%S') + '-' + secrets.token_hex(4)

def _mem_is_int(val):
    return isinstance(val, int) and (not isinstance(val, bool))

def _mem_write_bytes_atomic(memory_root, target, data):
    _mem_guard_write_target(memory_root, target)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name('.%s.%d.%s.tmp' % (target.name, os.getpid(), uuid.uuid4().hex[:8]))
    try:
        with open(tmp, 'wb') as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(8):
            try:
                os.replace(tmp, target)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.01 * (attempt + 1))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise

def _mem_guard_write_target(memory_root, target):
    ps = _prepare_state()
    mroot = Path(memory_root).resolve()
    tpath = Path(target)
    if tpath.is_symlink():
        raise ps.Reject('INVALID_REQUEST', 'memory write target must not be a symlink: ' + str(target))
    for anc in [tpath] + list(tpath.parents):
        if anc.exists() or anc.is_symlink():
            st = os.lstat(str(anc))
            if anc.is_symlink() or getattr(st, 'st_file_attributes', 0) & 1024:
                raise ps.Reject('INVALID_REQUEST', 'memory write path traverses symlink/junction: ' + str(target))
        if anc == mroot:
            break
    resolved = tpath.resolve()
    try:
        resolved.relative_to(mroot)
    except ValueError as exc:
        raise ps.Reject('INVALID_REQUEST', 'memory write target escapes memory root: ' + str(target)) from exc
    return resolved

def _mem_forbidden_union(index_doc):
    words = {w.lower() for w in BUILTIN_FORBIDDEN}
    if isinstance(index_doc, dict):
        rules = index_doc.get('rules')
        if isinstance(rules, dict):
            extra = rules.get('forbidden')
            if isinstance(extra, list):
                for item in extra:
                    if isinstance(item, str) and item.strip():
                        words.add(item.strip().lower())
    return tuple(sorted(words))

def _mem_contains_forbidden(text, forbidden_words):
    if not isinstance(text, str):
        return None
    low = text.lower()
    for word in forbidden_words:
        if word in low:
            return word
    return None

def _mem_check_text_policy(text, forbidden_words, label='text'):
    hit = _mem_contains_forbidden(text, forbidden_words)
    if hit is not None:
        return 'forbidden word matched in %s: %s' % (label, hit)
    if _DRIVE_PATH_RE.search(text):
        return 'drive path forbidden in ' + label
    if _ABS_POSIX_RE.search(text):
        return 'absolute path forbidden in ' + label
    if _TILDE_RE.search(text):
        return 'home tilde path forbidden in ' + label
    if _DOTDOT_RE.search(text):
        return 'parent traversal forbidden in ' + label
    if _RUNTIME_SEG_RE.search(text):
        return 'runtime path segment forbidden in ' + label
    return None

def _mem_validate_evidence_file(ev, repo_root=None):
    if ev is None:
        return None
    if not isinstance(ev, dict) or set(ev.keys()) != set(EVIDENCE_FILE_KEYS):
        return 'evidenceFile must be null or exact {path, sha256}'
    p = ev.get('path')
    sha = ev.get('sha256')
    if not isinstance(p, str) or not 1 <= len(p) <= 240 or (not R9_EVIDENCE_PATH.fullmatch(p)):
        return 'evidenceFile.path invalid format'
    if not isinstance(sha, str) or not R7_SHA256.fullmatch(sha):
        return 'evidenceFile.sha256 invalid format'
    if p.startswith('/') or '\\' in p or ':' in p or p.startswith('~'):
        return 'evidenceFile.path must be repo-relative POSIX path'
    segs = p.split('/')
    for seg in segs:
        if seg in ('', '.', '..') or seg.lower() == 'runtime':
            return 'evidenceFile.path contains forbidden segment: ' + seg
    if repo_root is not None:
        base = Path(repo_root).resolve()
        cand = base / p
        if cand.is_symlink():
            return 'evidenceFile.path must not be a symlink'
        for anc in [cand] + list(cand.parents):
            if anc.exists() or anc.is_symlink():
                st = os.lstat(str(anc))
                if anc.is_symlink() or getattr(st, 'st_file_attributes', 0) & 1024:
                    return 'evidenceFile.path traverses symlink/junction'
            if anc == base:
                break
        try:
            cand.resolve().relative_to(base)
        except ValueError:
            return 'evidenceFile.path escapes repo root'
    return None

def _mem_validate_promotion(prom):
    if prom is None:
        return None
    if not isinstance(prom, dict) or set(prom.keys()) != set(PROMOTION_KEYS):
        return 'promotion must be null or exact {kind, topic, cardPath, wikiPath}'
    if prom.get('kind') not in PROMOTE_KINDS:
        return 'promotion.kind must be rule or trap'
    if not isinstance(prom.get('topic'), str) or not R11_TOPIC.fullmatch(prom['topic']):
        return 'promotion.topic invalid'
    if not isinstance(prom.get('cardPath'), str) or not R13_CARD_PATH.fullmatch(prom['cardPath']):
        return 'promotion.cardPath invalid'
    if not isinstance(prom.get('wikiPath'), str) or not R14_WIKI_PATH.fullmatch(prom['wikiPath']):
        return 'promotion.wikiPath invalid'
    return None

def _mem_compute_summary_sha256(doc):
    sig = doc['signature']
    flat = {'signalKind': doc['signalKind'], 'errorCode': sig['errorCode'], 'workflowId': sig['workflowId'], 'stageId': sig['stageId'], 'hadRepair': doc['hadRepair'], 'maxAttempt': doc['maxAttempt'], 'sourceEnd': doc['sourceEnd'], 'runId': doc['runId'], 'evidenceFile': doc['evidenceFile']}
    raw = json.dumps(flat, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()

def _mem_legal_platforms():
    try:
        cmap = _client_map()
        return frozenset(cmap.get('platforms') or ())
    except Exception:
        return frozenset()

def _mem_validate_candidate(doc, legal_platforms=None, repo_root=None, verify_sha=True):
    if not isinstance(doc, dict):
        return 'candidate must be a JSON object'
    if set(doc.keys()) != set(CANDIDATE_KEYS):
        return 'candidate keys mismatch'
    if doc.get('schema') != CANDIDATE_SCHEMA:
        return 'candidate schema must be ' + CANDIDATE_SCHEMA
    cid = doc.get('candidateId')
    if not isinstance(cid, str) or len(cid) != 26 or (not R1_CANDIDATE_ID.fullmatch(cid)):
        return 'candidateId invalid'
    sk = doc.get('signalKind')
    if sk not in SIGNAL_KINDS:
        return 'signalKind invalid'
    se = doc.get('sourceEnd')
    plats = legal_platforms if legal_platforms is not None else _mem_legal_platforms()
    if not isinstance(se, str) or not R3_SOURCE_END.fullmatch(se) or se not in plats:
        return 'sourceEnd invalid or unregistered'
    if not isinstance(doc.get('runId'), str) or not R4_RUN_ID.fullmatch(doc['runId']):
        return 'runId invalid'
    hr = doc.get('hadRepair')
    if not isinstance(hr, bool):
        return 'hadRepair must be boolean'
    ma = doc.get('maxAttempt')
    if not _mem_is_int(ma) or not 1 <= ma <= MEM_MAX_ATTEMPT:
        return 'maxAttempt must be integer 1..10000'
    if hr is False and ma != 1 or (hr is True and ma < 2):
        return 'hadRepair/maxAttempt cross-invariant violated'
    ev_err = _mem_validate_evidence_file(doc.get('evidenceFile'), repo_root=repo_root)
    if ev_err:
        return ev_err
    sig = doc.get('signature')
    if not isinstance(sig, dict) or set(sig.keys()) != set(SIGNATURE_KEYS):
        return 'signature keys mismatch'
    if sig.get('signalKind') != sk or sig.get('hadRepair') != hr:
        return 'signature top-level cross-invariant violated'
    if not isinstance(sig.get('errorCode'), str) or not R5_ERROR_CODE.fullmatch(sig['errorCode']):
        return 'signature.errorCode invalid'
    if not isinstance(sig.get('workflowId'), str) or not R6_IDENT_OR_NONE.fullmatch(sig['workflowId']):
        return 'signature.workflowId invalid'
    if not isinstance(sig.get('stageId'), str) or not R6_IDENT_OR_NONE.fullmatch(sig['stageId']):
        return 'signature.stageId invalid'
    if not isinstance(doc.get('summarySha256'), str) or not R7_SHA256.fullmatch(doc['summarySha256']):
        return 'summarySha256 invalid format'
    if verify_sha and doc['summarySha256'] != _mem_compute_summary_sha256(doc):
        return 'summarySha256 mismatch'
    occ = doc.get('occurrences')
    if not _mem_is_int(occ) or not 1 <= occ <= MEM_MAX_OCCURRENCES:
        return 'occurrences out of range'
    if not isinstance(doc.get('firstSeen'), str) or not R8_UTC_TS.fullmatch(doc['firstSeen']):
        return 'firstSeen invalid UTC timestamp'
    if not isinstance(doc.get('lastSeen'), str) or not R8_UTC_TS.fullmatch(doc['lastSeen']):
        return 'lastSeen invalid UTC timestamp'
    status = doc.get('status')
    if status not in CANDIDATE_STATUSES:
        return 'status invalid'
    approver = doc.get('approver')
    if approver is not None and approver != MEM_APPROVER_HUMAN:
        return 'approver invalid'
    decided_at = doc.get('decidedAt')
    if decided_at is not None and (not isinstance(decided_at, str) or not R8_UTC_TS.fullmatch(decided_at)):
        return 'decidedAt invalid'
    prom_err = _mem_validate_promotion(doc.get('promotion'))
    if prom_err:
        return prom_err
    reason = doc.get('reason')
    if reason is not None:
        if not isinstance(reason, str) or not 1 <= len(reason) <= 200 or (not R15_REASON.fullmatch(reason)):
            return 'reason invalid'
    etags = doc.get('evalTags')
    if not isinstance(etags, list) or len(etags) > 8 or len(set(etags)) != len(etags):
        return 'evalTags invalid list'
    for tag in etags:
        if not isinstance(tag, str) or not R10_EVAL_TAG.fullmatch(tag):
            return 'evalTags item invalid'
    if doc.get('proposalCategory') not in PROPOSAL_CATEGORIES:
        return 'proposalCategory invalid'
    if status == 'proposed':
        if approver is not None or decided_at is not None or doc.get('promotion') is not None or (reason is not None):
            return 'proposed candidate must keep approver/decidedAt/promotion/reason null'
    if status == 'promoted':
        if doc.get('promotion') is None or approver != MEM_APPROVER_HUMAN:
            return 'promoted candidate must have promotion non-null and approver=tty-human'
    return None

def _mem_validate_decision(doc):
    if not isinstance(doc, dict) or set(doc.keys()) != set(DECISION_KEYS):
        return 'decision keys mismatch'
    if doc.get('schema') != DECISION_SCHEMA:
        return 'decision schema invalid'
    action = doc.get('action')
    if action not in DECISION_ACTIONS:
        return 'decision action invalid'
    cid = doc.get('candidateId')
    if not isinstance(cid, str) or len(cid) != 26 or (not R1_CANDIDATE_ID.fullmatch(cid)):
        return 'decision candidateId invalid'
    (frm, to) = (doc.get('fromStatus'), doc.get('toStatus'))
    if (frm, to) not in LEGAL_ACTION_TRANSITIONS[action]:
        return 'decision transition illegal: %s %s->%s' % (action, frm, to)
    if not isinstance(doc.get('decidedAt'), str) or not R8_UTC_TS.fullmatch(doc['decidedAt']):
        return 'decision decidedAt invalid'
    approver = doc.get('approver')
    if action in ('approve', 'reject', 'withdraw'):
        if approver != MEM_APPROVER_HUMAN:
            return 'manual decision approver must be tty-human'
    elif approver is not None:
        return 'automatic decision approver must be null'
    reason = doc.get('reason')
    if action == 'approve' and reason is not None:
        return 'approve reason must be null'
    if action == 'expire' and reason != 'ttl-expired':
        return 'expire reason must be ttl-expired'
    if action == 'mark_stale' and reason != 'evidence-missing-or-hash-mismatch':
        return 'mark_stale reason must be evidence-missing-or-hash-mismatch'
    if action == 'withdraw' and (not isinstance(reason, str) or not 1 <= len(reason) <= 200 or (not R15_REASON.fullmatch(reason))):
        return 'withdraw reason required 1..200'
    if action == 'reject' and reason is not None:
        if not isinstance(reason, str) or not 1 <= len(reason) <= 200 or (not R15_REASON.fullmatch(reason)):
            return 'reject reason invalid'
    pp = doc.get('priorPromotion')
    if action == 'withdraw' and frm == 'promoted':
        if pp is None or _mem_validate_promotion(pp):
            return 'promoted withdraw must carry priorPromotion'
    elif pp is not None:
        return 'priorPromotion must be null except promoted->withdrawn'
    return None

def _mem_ordered_candidate(doc):
    return {k: doc[k] for k in CANDIDATE_KEYS}

def _mem_ordered_decision(doc):
    return {k: doc[k] for k in DECISION_KEYS}

def _mem_serialize_json_lf(doc):
    return (json.dumps(doc, ensure_ascii=False, indent=1) + '\n').encode('utf-8')

def _mem_serialize_jsonl_line(doc):
    return (json.dumps(doc, ensure_ascii=False) + '\n').encode('utf-8')

def _mem_candidates_dir(memory_root):
    return Path(memory_root) / 'dreaming' / 'candidates'

def _mem_decisions_path(memory_root):
    return Path(memory_root) / 'dreaming' / 'decisions.jsonl'

def _mem_read_decisions(memory_root):
    ps = _prepare_state()
    dpath = _mem_decisions_path(memory_root)
    if not dpath.is_file():
        return []
    try:
        raw = dpath.read_bytes()
    except OSError as exc:
        raise ps.Reject('INTEGRITY_MISMATCH', 'decisions.jsonl unreadable: ' + str(exc)) from exc
    if raw.startswith(b'\xef\xbb\xbf') or b'\r' in raw:
        raise ps.Reject('INTEGRITY_MISMATCH', 'decisions.jsonl encoding/newline invalid')
    if raw and (not raw.endswith(b'\n')):
        raise ps.Reject('INTEGRITY_MISMATCH', 'decisions.jsonl has truncated final line')
    rows = []
    for (idx, line) in enumerate(raw.decode('utf-8').splitlines(), start=1):
        try:
            obj = json.loads(line)
        except ValueError as exc:
            raise ps.Reject('INTEGRITY_MISMATCH', 'decisions.jsonl corrupt at line %d: %s' % (idx, exc)) from exc
        err = _mem_validate_decision(obj)
        if err:
            raise ps.Reject('INTEGRITY_MISMATCH', 'decisions.jsonl invalid at line %d: %s' % (idx, err))
        rows.append(obj)
    return rows

def _mem_append_decisions(memory_root, rows):
    dpath = _mem_decisions_path(memory_root)
    _mem_guard_write_target(memory_root, dpath)
    dpath.parent.mkdir(parents=True, exist_ok=True)
    orig_size = dpath.stat().st_size if dpath.exists() else 0
    payload = b''.join((_mem_serialize_jsonl_line(_mem_ordered_decision(r)) for r in rows))
    if not payload:
        return orig_size
    with open(dpath, 'ab') as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    return orig_size

def _mem_truncate_decisions(memory_root, offset):
    dpath = _mem_decisions_path(memory_root)
    if not dpath.exists():
        return
    if offset == 0:
        dpath.unlink()
        return
    with open(dpath, 'r+b') as fh:
        fh.truncate(offset)
        fh.flush()
        os.fsync(fh.fileno())

def _mem_rollback_record(target, exc):
    return {'path': str(target), 'error': str(exc), 'code': getattr(exc, 'code', None) or type(exc).__name__}

def _mem_apply(memory_root, writes, decision_row=None, expect_index_ok=True):
    """Atomic multi-file apply with rollback; rollback failures surface as rollbackErrors.

    Applies writes in order, optionally appends one decisions.jsonl row, verifies bytes and
    (when expect_index_ok) index consistency. On any failure, truncates decisions.jsonl and
    restores prior bytes. Rollback failures are never swallowed: they are collected as
    structured {path, error, code} records on exc.rollbackErrors and in the message so dirty
    state remains visible.
    """
    ps = _prepare_state()
    writes = list(writes)
    originals = []
    for (path_obj, _) in writes:
        p = Path(path_obj)
        originals.append((p, p.read_bytes() if p.is_file() else None))
    dpath = _mem_decisions_path(memory_root)
    dec_offset = dpath.stat().st_size if dpath.is_file() else 0
    applied = []
    dec_touched = False
    failure = None
    try:
        for ((path_obj, new_bytes), (_, orig_bytes)) in zip(writes, originals):
            _mem_write_bytes_atomic(memory_root, path_obj, new_bytes)
            applied.append((Path(path_obj), orig_bytes))
        if decision_row is not None:
            dec_touched = True
            _mem_append_decisions(memory_root, [decision_row])
        for (path_obj, new_bytes) in writes:
            actual = Path(path_obj).read_bytes()
            if hashlib.sha256(actual).hexdigest() != hashlib.sha256(new_bytes).hexdigest():
                raise ps.Reject('INTEGRITY_MISMATCH', 'post-write sha256 verification failed: ' + str(path_obj))
        if expect_index_ok:
            post = _check_memory_index(memory_root)
            if _is_non_meta_mismatch(post):
                raise ps.Reject('INTEGRITY_MISMATCH', 'post-write index consistency check failed')
    except BaseException as exc:
        failure = exc
    if failure is None:
        return {'ok': True, 'decisionsOffset': dec_offset, 'written': [str(Path(p)) for (p, _) in writes]}
    rollback_errors = []
    if dec_touched:
        try:
            _mem_truncate_decisions(memory_root, dec_offset)
        except BaseException as exc:
            rollback_errors.append(_mem_rollback_record(dpath, exc))
    for (p, orig_bytes) in reversed(applied):
        try:
            if orig_bytes is None:
                if p.exists():
                    p.unlink()
            else:
                _mem_write_bytes_atomic(memory_root, p, orig_bytes)
        except BaseException as exc:
            rollback_errors.append(_mem_rollback_record(p, exc))
    if rollback_errors:
        payload = json.dumps(rollback_errors, ensure_ascii=False, sort_keys=True)
        failure.rollbackErrors = rollback_errors
        original_message = getattr(failure, 'message', None)
        if isinstance(original_message, str):
            failure.message = original_message + '; rollbackErrors=' + payload
            if getattr(failure, 'code', None):
                failure.args = (failure.code + ': ' + failure.message,)
            else:
                failure.args = (failure.message,)
        else:
            failure.args = (str(failure) + '; rollbackErrors=' + payload,)
    raise failure

def _mem_load_candidate(memory_root, cid, repo_root=None):
    ps = _prepare_state()
    if not isinstance(cid, str) or not R1_CANDIDATE_ID.fullmatch(cid):
        raise ps.Reject('INVALID_REQUEST', 'invalid candidateId format')
    cpath = _mem_candidates_dir(memory_root) / (cid + '.json')
    if not cpath.is_file():
        raise ps.Reject('INVALID_REQUEST', 'candidate not found: ' + cid)
    try:
        raw = cpath.read_bytes()
        if raw.startswith(b'\xef\xbb\xbf'):
            raise ValueError('UTF-8 BOM forbidden')
        doc = json.loads(raw.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise ps.Reject('INTEGRITY_MISMATCH', 'candidate unreadable %s: %s' % (cid, exc)) from exc
    err = _mem_validate_candidate(doc, repo_root=repo_root)
    if err:
        raise ps.Reject('INTEGRITY_MISMATCH', 'candidate invalid %s: %s' % (cid, err))
    if doc['candidateId'] != cid:
        raise ps.Reject('INTEGRITY_MISMATCH', 'candidateId filename mismatch')
    return (doc, cpath)

@contextmanager
def _memory_lock(memory_root, tries=80, delay=0.02):
    """Direct reuse of ps._acquire / ps._release with stale_seconds=30 (E113-3)."""
    ps = _prepare_state()
    mroot = Path(memory_root)
    mroot.mkdir(parents=True, exist_ok=True)
    lock_path = mroot / '.memory.lock'
    _mem_guard_write_target(mroot, lock_path)
    if not ps._acquire(lock_path, tries=tries, delay=delay, stale_seconds=MEM_LOCK_STALE_SECONDS):
        raise ps.Reject('TIMEOUT', 'could not acquire .memory.lock within timeout')
    try:
        yield lock_path
    finally:
        ps._release(lock_path)

def _mem_list_candidates(memory_root, repo_root=None):
    cdir = _mem_candidates_dir(memory_root)
    if not cdir.is_dir():
        return []
    out = []
    for p in sorted(cdir.glob('*.json'), key=lambda x: x.name):
        cid = p.stem
        (doc, path) = _mem_load_candidate(memory_root, cid, repo_root=repo_root)
        out.append((doc, path))
    return out

def _mem_lazy_expire_in_lock(memory_root, now_dt=None, repo_root=None):
    """Independent Phase A maintenance commit: proposed/stale with now-lastSeen > 14d -> expired."""
    cur_dt = now_dt or datetime.now(timezone.utc)
    if cur_dt.tzinfo is not None:
        cur_dt = cur_dt.astimezone(timezone.utc)
    ts = _mem_utc_now(cur_dt)
    _mem_read_decisions(memory_root)
    to_expire = []
    for (doc, path) in _mem_list_candidates(memory_root, repo_root=repo_root):
        if doc['status'] not in ('proposed', 'stale'):
            continue
        last_dt = _mem_parse_utc(doc['lastSeen'])
        if last_dt is not None and (cur_dt - last_dt).total_seconds() > MEM_TTL_SECONDS:
            old_status = doc['status']
            updated = dict(doc, status='expired', approver=None, decidedAt=ts, reason='ttl-expired')
            dec = {'schema': DECISION_SCHEMA, 'action': 'expire', 'candidateId': doc['candidateId'], 'fromStatus': old_status, 'toStatus': 'expired', 'decidedAt': ts, 'approver': None, 'reason': 'ttl-expired', 'priorPromotion': None}
            to_expire.append((path, updated, dec))
    if not to_expire:
        return []
    decisions = []
    for (path, updated, dec) in to_expire:
        _mem_write_bytes_atomic(memory_root, path, _mem_serialize_json_lf(_mem_ordered_candidate(updated)))
        decisions.append(dec)
    _mem_append_decisions(memory_root, decisions)
    return [d['candidateId'] for d in decisions]

def _mem_normalize_code(raw):
    if isinstance(raw, str) and R5_ERROR_CODE.fullmatch(raw):
        return raw
    return 'UNKNOWN'

def _mem_normalize_ident(raw):
    if isinstance(raw, str) and R6_IDENT_OR_NONE.fullmatch(raw):
        return raw
    return '__none__'

def _mem_sig_tuple(doc):
    s = doc['signature']
    return (s['signalKind'], s['errorCode'], s['workflowId'], s['stageId'], s['hadRepair'])

def _mem_candidate_strings(doc):
    vals = [doc['schema'], doc['candidateId'], doc['signalKind'], doc['sourceEnd'], doc['runId'], doc['summarySha256'], doc['firstSeen'], doc['lastSeen'], doc['status']]
    sig = doc['signature']
    vals.extend([sig['signalKind'], sig['errorCode'], sig['workflowId'], sig['stageId']])
    if doc['evidenceFile'] is not None:
        vals.extend([doc['evidenceFile']['path'], doc['evidenceFile']['sha256']])
    if doc['reason'] is not None:
        vals.append(doc['reason'])
    vals.extend(doc['evalTags'])
    vals.append(doc['proposalCategory'])
    return vals

def _mem_sanitize_diag(detail):
    text = re.sub('[\\x00-\\x1f\\x7f]', ' ', str(detail or ''))
    text = re.sub('[A-Za-z]:[\\\\/][^\\s"\\\']+', '<path>', text)
    text = re.sub('/(?:[A-Za-z0-9_.-]+/){2,}[^\\s"\\\']*', '<path>', text)
    return text.strip()[:160]

def _mem_validate_asset_proposal(doc):
    """Validate closed 7-key ai-asset-proposal/v1 contract (#151 §4.2; no generator implemented)."""
    if not isinstance(doc, dict) or set(doc.keys()) != set(ASSET_PROPOSAL_KEYS):
        return 'asset proposal must carry exact 7 keys'
    pid = doc.get('proposalId')
    if not isinstance(pid, str) or not R_PROPOSAL_ID.fullmatch(pid):
        return 'proposalId invalid'
    if doc.get('targetKind') not in ASSET_PROPOSAL_TARGET_KINDS:
        return 'targetKind invalid'
    summary = doc.get('summary')
    if not isinstance(summary, str) or not 1 <= len(summary) <= 2000 or re.search('[\\x00-\\x1f\\x7f]', summary):
        return 'summary invalid'
    refs = doc.get('evidenceRefs')
    if not isinstance(refs, list) or len(refs) > 16:
        return 'evidenceRefs invalid list'
    for r in refs:
        if not isinstance(r, str) or not r or (not R_REL_POSIX_REF.fullmatch(r)):
            return 'evidenceRefs item invalid'
        if r.startswith('/') or '\\' in r or ':' in r or any((seg in ('', '.', '..') for seg in r.split('/'))):
            return 'evidenceRefs item unsafe path'
    if doc.get('status') != 'proposed':
        return 'status must be proposed'
    if not isinstance(doc.get('createdAt'), str) or not R8_UTC_TS.fullmatch(doc['createdAt']):
        return 'createdAt invalid UTC timestamp'
    if doc.get('readOnly') is not True:
        return 'readOnly must be true'
    return None

def _mem_asset_proposal_target(runs_root, run_id, proposal_id, run_status):
    """Guard target path <runs_root>/<runId>/proposals/<proposalId>.json (terminal only, no reparse)."""
    ps = _prepare_state()
    if run_status not in ('succeeded', 'failed', 'stopped'):
        raise ps.Reject('INVALID_REQUEST', 'asset proposal allowed only after run reaches terminal status')
    if not isinstance(run_id, str) or not R4_RUN_ID.fullmatch(run_id) or '/' in run_id or ('\\' in run_id):
        raise ps.Reject('INVALID_REQUEST', 'invalid runId for asset proposal')
    if not isinstance(proposal_id, str) or not R_PROPOSAL_ID.fullmatch(proposal_id):
        raise ps.Reject('INVALID_REQUEST', 'invalid proposalId for asset proposal')
    run_dir = Path(runs_root) / run_id
    for anc in (Path(runs_root), run_dir, run_dir / 'proposals'):
        if anc.exists() or anc.is_symlink():
            st = os.lstat(str(anc))
            if anc.is_symlink() or getattr(st, 'st_file_attributes', 0) & 1024:
                raise ps.Reject('INVALID_REQUEST', 'asset proposal path must not traverse symlink/junction')
    target = run_dir / 'proposals' / (proposal_id + '.json')
    target.resolve().relative_to(run_dir.resolve())
    return target

def memory_capture_after_run(summary, memory_root=None, repo_root=None, now_dt=None, diag=None):
    """Internal kernel sidecar capture function (E113-2: NEVER hook on read-only queries).

    Accepts a compliant summary dict sourced outside <platform>/runtime/runs/.
    Accepts status=='failed' (signalKind='run_failed') or status=='stopped' with non-empty
    error dict (signalKind='stopped'). Softens invalid_meta-only index mismatch (#151 §1.3).
    Swallows sidecar failures, populates optional diag dict, and returns exact 4-key counts:
    {created, merged, skippedQueueFull, skippedRejectedByPolicy}.
    """
    global _CAPTURE_ACTIVE
    counts = {'created': 0, 'merged': 0, 'skippedQueueFull': 0, 'skippedRejectedByPolicy': 0}
    if _CAPTURE_ACTIVE:
        return counts
    _CAPTURE_ACTIVE = True
    try:
        if not isinstance(summary, dict):
            counts['skippedRejectedByPolicy'] += 1
            return counts
        top_status = summary.get('status')
        top_err = summary.get('error')
        top_is_stopped_err = top_status == 'stopped' and isinstance(top_err, dict) and bool(top_err)
        if top_status != 'failed' and (not top_is_stopped_err):
            return counts
        mroot = Path(memory_root) if memory_root is not None else Path(MEMORY_ROOT)
        rroot = Path(repo_root) if repo_root is not None else BASE
        cur_dt = now_dt or datetime.now(timezone.utc)
        if cur_dt.tzinfo is not None:
            cur_dt = cur_dt.astimezone(timezone.utc)
        ts = _mem_utc_now(cur_dt)
        with _memory_lock(mroot, tries=20, delay=0.02):
            idx_res = _check_memory_index(mroot)
            if _is_non_meta_mismatch(idx_res):
                counts['skippedRejectedByPolicy'] += 1
                if isinstance(diag, dict):
                    diag['errorType'] = 'IndexPreflightFailed'
                    diag['summary'] = _mem_sanitize_diag(idx_res.get('status', 'INDEX_MISMATCH'))
                return counts
            index_doc = idx_res['data']
            forbidden_words = _mem_forbidden_union(index_doc)
            _mem_lazy_expire_in_lock(mroot, now_dt=cur_dt, repo_root=rroot)
            entries = _mem_list_candidates(mroot, repo_root=rroot)
            all_docs = [d for (d, _) in entries]
            proposed_by_sig = {}
            proposed_count = 0
            for (doc, path) in entries:
                if doc['status'] == 'proposed':
                    proposed_count += 1
                    proposed_by_sig[_mem_sig_tuple(doc), doc['proposalCategory']] = (doc, path)
            source_end = summary.get('sourceEnd')
            run_id = summary.get('runId')
            if not isinstance(source_end, str) or not isinstance(run_id, str):
                counts['skippedRejectedByPolicy'] += 1
                return counts
            raw_items = summary.get('items')
            if raw_items is None:
                raw_items = [summary]
            if not isinstance(raw_items, list):
                counts['skippedRejectedByPolicy'] += 1
                return counts
            run_created = 0
            existing_for_run = sum((1 for d in all_docs if d['sourceEnd'] == source_end and d['runId'] == run_id))
            for item in raw_items:
                if not isinstance(item, dict):
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                item_status = item.get('status', top_status)
                item_err = item.get('error', top_err if item_status == 'stopped' else None)
                if item_status == 'failed':
                    sig_kind = 'run_failed'
                    raw_err_code = item.get('errorCode')
                    if raw_err_code is None and isinstance(item_err, dict):
                        raw_err_code = item_err.get('code')
                elif item_status == 'stopped' and isinstance(item_err, dict) and bool(item_err):
                    sig_kind = 'stopped'
                    raw_err_code = item.get('errorCode') or item_err.get('code')
                else:
                    continue
                had_repair = bool(item.get('hadRepair', False))
                max_attempt = item.get('maxAttempt')
                if max_attempt is None:
                    max_attempt = 2 if had_repair else 1
                if not _mem_is_int(max_attempt):
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                if max_attempt >= 2:
                    had_repair = True
                elif max_attempt == 1 and had_repair:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                ev_file = item.get('evidenceFile')
                ev_err = _mem_validate_evidence_file(ev_file, repo_root=rroot)
                if ev_err:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                eval_tags = item.get('evalTags')
                if eval_tags is None:
                    eval_tags = []
                if not isinstance(eval_tags, list):
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                prop_cat = item.get('proposalCategory', 'trap')
                if prop_cat not in PROPOSAL_CATEGORIES:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                sig_obj = {'signalKind': sig_kind, 'errorCode': _mem_normalize_code(raw_err_code), 'workflowId': _mem_normalize_ident(item.get('workflowId')), 'stageId': _mem_normalize_ident(item.get('stageId')), 'hadRepair': had_repair}
                cand = {'schema': CANDIDATE_SCHEMA, 'candidateId': _mem_new_candidate_id(cur_dt), 'signalKind': sig_kind, 'sourceEnd': source_end, 'runId': run_id, 'hadRepair': had_repair, 'maxAttempt': max_attempt, 'evidenceFile': ev_file, 'summarySha256': '', 'signature': sig_obj, 'occurrences': 1, 'firstSeen': ts, 'lastSeen': ts, 'status': 'proposed', 'approver': None, 'decidedAt': None, 'promotion': None, 'reason': None, 'evalTags': eval_tags, 'proposalCategory': prop_cat}
                cand['summarySha256'] = _mem_compute_summary_sha256(cand)
                val_err = _mem_validate_candidate(cand, repo_root=rroot)
                if val_err:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                if any((_mem_contains_forbidden(s, forbidden_words) is not None for s in _mem_candidate_strings(cand))):
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                sig_key = (_mem_sig_tuple(cand), cand['proposalCategory'])
                if sig_key in proposed_by_sig:
                    (old_doc, old_path) = proposed_by_sig[sig_key]
                    old_last = _mem_parse_utc(old_doc['lastSeen'])
                    new_last = ts if old_last is None or cur_dt >= old_last else old_doc['lastSeen']
                    merged_doc = dict(old_doc, occurrences=min(old_doc['occurrences'] + 1, MEM_MAX_OCCURRENCES), lastSeen=new_last)
                    _mem_write_bytes_atomic(mroot, old_path, _mem_serialize_json_lf(_mem_ordered_candidate(merged_doc)))
                    proposed_by_sig[sig_key] = (merged_doc, old_path)
                    counts['merged'] += 1
                    continue
                if proposed_count >= MEM_QUEUE_CAP:
                    counts['skippedQueueFull'] += 1
                    continue
                if existing_for_run + run_created >= MEM_RUN_CAP:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                cpath = _mem_candidates_dir(mroot) / (cand['candidateId'] + '.json')
                while cpath.exists():
                    cand['candidateId'] = _mem_new_candidate_id(cur_dt)
                    cpath = _mem_candidates_dir(mroot) / (cand['candidateId'] + '.json')
                _mem_write_bytes_atomic(mroot, cpath, _mem_serialize_json_lf(_mem_ordered_candidate(cand)))
                proposed_by_sig[sig_key] = (cand, cpath)
                proposed_count += 1
                run_created += 1
                counts['created'] += 1
        return counts
    except Exception as exc:
        counts['skippedRejectedByPolicy'] += 1
        if isinstance(diag, dict):
            diag['errorType'] = type(exc).__name__
            diag['summary'] = _mem_sanitize_diag(str(exc))
        return counts
    finally:
        _CAPTURE_ACTIVE = False

import stat

_TITLE_FORBIDDEN_CHARS = frozenset(('`', '[', ']', '<', '>'))

_CONTROL_OTHER_RE = re.compile('[\\x00-\\x08\\x0b-\\x0c\\x0e-\\x1f\\x7f]')

_FM_KEY_ORDER = ('kind', 'status', 'evidence_ref', 'updated_at', 'candidate_id', 'source_run_id', 'source_end')

def _mem_is_reparse_or_symlink(path_obj):
    if path_obj.is_symlink():
        return True
    try:
        st = os.lstat(str(path_obj))
    except OSError:
        return False
    return bool(stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 1024)

def _mem_assert_safe_existing_file(memory_root, target, label='file'):
    ps = _prepare_state()
    mroot = Path(memory_root).resolve()
    tpath = Path(target)
    if _mem_is_reparse_or_symlink(tpath):
        raise ps.Reject('INTEGRITY_MISMATCH', '%s must not be a symlink: %s' % (label, target))
    for anc in [tpath] + list(tpath.parents):
        if (anc.exists() or anc.is_symlink()) and _mem_is_reparse_or_symlink(anc):
            raise ps.Reject('INTEGRITY_MISMATCH', '%s traverses symlink/junction: %s' % (label, target))
        if anc == mroot:
            break
    try:
        resolved = tpath.resolve()
        resolved.relative_to(mroot)
    except ValueError as exc:
        raise ps.Reject('INTEGRITY_MISMATCH', '%s escapes memory root: %s' % (label, target)) from exc
    if not tpath.is_file():
        return None
    return resolved

def _mem_validate_title_phase0(raw_title):
    ps = _prepare_state()
    if not isinstance(raw_title, str):
        raise ps.Reject('INVALID_REQUEST', '--title must be a string')
    if any((ord(ch) < 32 or ord(ch) == 127 for ch in raw_title)):
        raise ps.Reject('INVALID_REQUEST', '--title must be single-line without control characters')
    title = raw_title.strip()
    if not 1 <= len(title) <= 120:
        raise ps.Reject('INVALID_REQUEST', '--title length after strip must be 1..120')
    if any((ch in _TITLE_FORBIDDEN_CHARS for ch in title)):
        raise ps.Reject('INVALID_REQUEST', '--title must not contain [, ], <, >, or backtick')
    return title

def _mem_validate_reason_phase0(reason, required):
    ps = _prepare_state()
    if reason is None:
        if required:
            raise ps.Reject('INVALID_REQUEST', '--reason is required (1..200 chars)')
        return None
    if not isinstance(reason, str) or not 1 <= len(reason) <= 200:
        raise ps.Reject('INVALID_REQUEST', '--reason length must be 1..200')
    if not R15_REASON.fullmatch(reason):
        raise ps.Reject('INVALID_REQUEST', '--reason must be single-line without control characters')
    return reason

def _mem_check_body_file_attrs_phase0(body_file):
    """Phase 0 checks ONLY path existence, regular file, non-symlink, and size <= 16384 (never reads content)."""
    ps = _prepare_state()
    if not isinstance(body_file, str) or not body_file:
        raise ps.Reject('INVALID_REQUEST', '--body-file is required')
    bpath = Path(body_file)
    try:
        st = os.lstat(str(bpath))
    except OSError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file does not exist or cannot be stat: ' + str(exc)) from exc
    if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 1024:
        raise ps.Reject('INVALID_REQUEST', '--body-file must not be a symlink')
    if not stat.S_ISREG(st.st_mode):
        raise ps.Reject('INVALID_REQUEST', '--body-file must be a regular file')
    if st.st_size > MEM_MAX_BODY_BYTES:
        raise ps.Reject('INVALID_REQUEST', '--body-file exceeds 16384 bytes limit')
    return bpath

def _mem_read_body_file_phase_b(body_path):
    ps = _prepare_state()
    try:
        st = os.lstat(str(body_path))
    except OSError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file unreadable: ' + str(exc)) from exc
    if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 1024 or (not stat.S_ISREG(st.st_mode)):
        raise ps.Reject('INVALID_REQUEST', '--body-file must be a regular non-symlink file')
    if st.st_size > MEM_MAX_BODY_BYTES:
        raise ps.Reject('INVALID_REQUEST', '--body-file exceeds 16384 bytes limit')
    try:
        raw = body_path.read_bytes()
    except OSError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file read failed: ' + str(exc)) from exc
    if len(raw) > MEM_MAX_BODY_BYTES:
        raise ps.Reject('INVALID_REQUEST', '--body-file exceeds 16384 bytes limit')
    if raw.startswith(b'\xef\xbb\xbf'):
        raw = raw[3:]
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file is not valid UTF-8: ' + str(exc)) from exc
    text = text.replace('\r\n', '\n')
    if _CONTROL_OTHER_RE.search(text):
        raise ps.Reject('INVALID_REQUEST', '--body-file contains forbidden control characters')
    if not text.strip():
        raise ps.Reject('INVALID_REQUEST', '--body-file must not be empty')
    return text.rstrip('\n') + '\n'

def _mem_verify_evidence_live(ev, repo_root):
    if ev is None:
        return True
    err = _mem_validate_evidence_file(ev, repo_root=repo_root)
    if err:
        return False
    base = Path(repo_root).resolve()
    cand = base / ev['path']
    if _mem_is_reparse_or_symlink(cand) or not cand.is_file():
        return False
    try:
        resolved = cand.resolve()
        resolved.relative_to(base)
        actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return False
    return actual == ev['sha256']

def _mem_split_front_matter(raw_text):
    norm = raw_text.replace('\r\n', '\n')
    if not norm.startswith('---\n'):
        return (None, None, None)
    end_idx = norm.find('\n---\n', 4)
    sep_len = 5
    if end_idx == -1:
        end_idx = norm.find('\n---', 4)
        if end_idx == -1 or end_idx + 4 != len(norm):
            return (None, None, None)
        sep_len = 4
    fm_block = norm[4:end_idx]
    body_part = norm[end_idx + sep_len:]
    parsed = {}
    lines = fm_block.split('\n') if fm_block else []
    for line in lines:
        if ': ' not in line:
            continue
        (k, v) = line.split(': ', 1)
        parsed[k.strip()] = v
    return (parsed, lines, body_part)

def _mem_update_fm_lines(lines, updates):
    seen = set()
    out = []
    for line in lines:
        if ': ' in line:
            (k, _) = line.split(': ', 1)
            key = k.strip()
            if key in updates:
                out.append(key + ': ' + updates[key])
                seen.add(key)
                continue
        out.append(line)
    for (k, v) in updates.items():
        if k not in seen:
            out.append(k + ': ' + v)
    return out

def _mem_assert_fm_safe(val, label):
    ps = _prepare_state()
    if not isinstance(val, str) or ': ' in val or '#' in val or ('"' in val) or ("'" in val) or ('\n' in val) or ('\r' in val):
        raise ps.Reject('INVALID_REQUEST', 'front-matter value unsafe for %s' % label)

def _mem_render_card_bytes(kind, status, cid, run_id, source_end, ts, title, body_lf):
    ev_ref = 'share/memory/dreaming/candidates/%s.json' % cid
    values = {'kind': kind, 'status': status, 'evidence_ref': ev_ref, 'updated_at': ts, 'candidate_id': cid, 'source_run_id': run_id, 'source_end': source_end}
    for k in _FM_KEY_ORDER:
        _mem_assert_fm_safe(values[k], k)
    fm_lines = ['---'] + ['%s: %s' % (k, values[k]) for k in _FM_KEY_ORDER] + ['---']
    text = '\n'.join(fm_lines) + '\n# ' + title + '\n\n' + body_lf
    return text.encode('utf-8')

def _mem_update_wiki_bytes(orig_bytes, ts, link_title, rel_link):
    """Update only wiki front-matter updated_at and append '- [<title>](<rel_link>)\\n'."""
    ps = _prepare_state()
    if orig_bytes.startswith(b'\xef\xbb\xbf'):
        raise ps.Reject('INTEGRITY_MISMATCH', 'wiki page unexpectedly has UTF-8 BOM')
    text = orig_bytes.decode('utf-8')
    newline = '\r\n' if '\r\n' in text else '\n'
    (fm, lines, body_part) = _mem_split_front_matter(text)
    if fm is None:
        raise ps.Reject('INTEGRITY_MISMATCH', 'wiki page missing valid front-matter')
    new_lines = _mem_update_fm_lines(lines, {'updated_at': ts})
    updated = '---' + newline + newline.join(new_lines) + newline + '---' + newline + body_part.replace('\n', newline)
    if not updated.endswith(('\n', '\r\n')):
        updated += '\n'
    updated = updated.replace('\r\n', '\n')
    updated += '- [%s](%s)\n' % (link_title, rel_link)
    return updated.encode('utf-8')

def _mem_update_card_for_withdraw(orig_bytes, ts, reason):
    ps = _prepare_state()
    if orig_bytes.startswith(b'\xef\xbb\xbf'):
        raise ps.Reject('INTEGRITY_MISMATCH', 'target card unexpectedly has UTF-8 BOM')
    text = orig_bytes.decode('utf-8')
    (fm, lines, body_part) = _mem_split_front_matter(text)
    if fm is None:
        raise ps.Reject('INTEGRITY_MISMATCH', 'target card missing front-matter')
    new_lines = _mem_update_fm_lines(lines, {'status': 'unconfirmed', 'updated_at': ts})
    body_clean = body_part.replace('\r\n', '\n')
    if not body_clean.endswith('\n'):
        body_clean += '\n'
    updated = '---\n' + '\n'.join(new_lines) + '\n---\n' + body_clean + '\n## 撤回原因\n\n' + reason + '\n'
    return updated.encode('utf-8')

def _mem_clone_index_doc(index_doc):
    ordered = {}
    for k in ('schema', 'updatedAt', 'root', 'rules', 'pages'):
        if k in index_doc:
            ordered[k] = index_doc[k]
    for (k, v) in index_doc.items():
        if k not in ordered:
            ordered[k] = v
    ordered['pages'] = [dict(pg, links=list(pg.get('links') or [])) if isinstance(pg, dict) else pg for pg in index_doc.get('pages') or []]
    return ordered

def _mem_confirm_tty(action, cid):
    ps = _prepare_state()
    suffix = cid[-8:]
    prompt = 'Confirm %s %s (type full candidateId or last 8 chars "%s"): ' % (action, cid, suffix)
    try:
        answer = input(prompt)
    except (EOFError, KeyboardInterrupt) as exc:
        raise ps.Reject('REQUIRED_GATE_MISSING', 'confirmation aborted or EOF') from exc
    if answer not in (cid, suffix):
        raise ps.Reject('REQUIRED_GATE_MISSING', 'confirmation string mismatch')

def _mem_phase_b_commit(memory_root, writes, decision_row, expect_index_ok=True):
    """Atomic Phase B multi-file commit via shared _mem_apply (surfaces rollbackErrors)."""
    return _mem_apply(memory_root, writes, decision_row, expect_index_ok=expect_index_ok)

def _mem_run_manual_action(action, args, now_dt=None, repo_root=None):
    global _CAPTURE_ACTIVE
    ps = _prepare_state()
    prev_active = _CAPTURE_ACTIVE
    _CAPTURE_ACTIVE = True
    try:
        if sys.stdin.isatty() is not True:
            raise ps.Reject('REQUIRED_GATE_MISSING', 'interactive TTY is required for ' + ('memory-' + action))
        cid = getattr(args, 'candidate_id', None)
        if not isinstance(cid, str) or len(cid) != 26 or (not R1_CANDIDATE_ID.fullmatch(cid)):
            raise ps.Reject('INVALID_REQUEST', 'invalid --candidate-id format (expected R1 26 chars)')
        kind = topic = slug = title = body_path = reason = None
        if action == 'approve':
            kind = getattr(args, 'kind', None)
            if kind not in PROMOTE_KINDS:
                raise ps.Reject('INVALID_REQUEST', '--kind must be rule or trap')
            topic = getattr(args, 'topic', None)
            if not isinstance(topic, str) or not R11_TOPIC.fullmatch(topic):
                raise ps.Reject('INVALID_REQUEST', 'invalid --topic format (expected R11)')
            raw_slug = getattr(args, 'slug', None)
            slug = cid if raw_slug is None else raw_slug
            if not isinstance(slug, str) or not R12_SLUG.fullmatch(slug):
                raise ps.Reject('INVALID_REQUEST', 'invalid --slug format (expected R12)')
            title = _mem_validate_title_phase0(getattr(args, 'title', None))
            body_path = _mem_check_body_file_attrs_phase0(getattr(args, 'body_file', None))
        elif action == 'reject':
            reason = _mem_validate_reason_phase0(getattr(args, 'reason', None), required=False)
        elif action == 'withdraw':
            reason = _mem_validate_reason_phase0(getattr(args, 'reason', None), required=True)
        else:
            raise ps.Reject('INVALID_REQUEST', 'unknown memory action: ' + str(action))
        mroot = Path(getattr(args, 'memory_root', None) or MEMORY_ROOT)
        rroot = Path(repo_root) if repo_root is not None else BASE
        cur_dt = now_dt or datetime.now(timezone.utc)
        if cur_dt.tzinfo is not None:
            cur_dt = cur_dt.astimezone(timezone.utc)
        ts = _mem_utc_now(cur_dt)
        with _memory_lock(mroot):
            idx_res = _check_memory_index(mroot)
            if _is_non_meta_mismatch(idx_res) or idx_res['data'] is None:
                raise ps.Reject('INTEGRITY_MISMATCH', 'memory index preflight failed: ' + idx_res.get('status', 'unknown'))
            index_doc = idx_res['data']
            forbidden_words = _mem_forbidden_union(index_doc)
            _mem_lazy_expire_in_lock(mroot, now_dt=cur_dt, repo_root=rroot)
            (doc, cpath) = _mem_load_candidate(mroot, cid, repo_root=rroot)
            old_status = doc['status']
            if action == 'approve':
                if old_status != 'proposed':
                    raise ps.Reject('REVISION_CONFLICT', 'memory-approve requires status=proposed, got ' + old_status)
                if doc.get('proposalCategory') not in PROMOTE_KINDS:
                    raise ps.Reject('INVALID_REQUEST', 'proposalCategory cannot be promoted via memory-approve: ' + str(doc.get('proposalCategory')))
                if doc['evidenceFile'] is not None and (not _mem_verify_evidence_live(doc['evidenceFile'], rroot)):
                    stale_doc = dict(doc, status='stale', approver=None, decidedAt=ts, reason='evidence-missing-or-hash-mismatch')
                    stale_dec = {'schema': DECISION_SCHEMA, 'action': 'mark_stale', 'candidateId': cid, 'fromStatus': 'proposed', 'toStatus': 'stale', 'decidedAt': ts, 'approver': None, 'reason': 'evidence-missing-or-hash-mismatch', 'priorPromotion': None}
                    _mem_write_bytes_atomic(mroot, cpath, _mem_serialize_json_lf(_mem_ordered_candidate(stale_doc)))
                    _mem_append_decisions(mroot, [stale_dec])
                    raise ps.Reject('INTEGRITY_MISMATCH', 'evidenceFile missing or hash mismatch; candidate marked stale')
            elif action == 'reject':
                if old_status not in ('proposed', 'stale'):
                    raise ps.Reject('REVISION_CONFLICT', 'memory-reject requires status in {proposed, stale}, got ' + old_status)
            elif action == 'withdraw':
                if old_status not in ('proposed', 'stale', 'promoted'):
                    raise ps.Reject('REVISION_CONFLICT', 'memory-withdraw requires status in {proposed, stale, promoted}, got ' + old_status)
            writes = []
            resp = {'command': 'memory-' + action, 'ok': True, 'candidateId': cid}
            if action == 'approve':
                wiki_rel = 'wiki/%s.md' % topic
                card_rel = 'notes/%s/%s.md' % (topic, slug)
                wiki_path = mroot / wiki_rel
                card_path = mroot / card_rel
                if _mem_assert_safe_existing_file(mroot, wiki_path, 'wiki page') is None:
                    raise ps.Reject('INVALID_REQUEST', 'wiki topic page does not exist: ' + wiki_rel)
                if card_path.exists() or card_path.is_symlink():
                    raise ps.Reject('INVALID_REQUEST', 'target card already exists: ' + card_rel)
                body_lf = _mem_read_body_file_phase_b(body_path)
                pol_err = _mem_check_text_policy(title, forbidden_words, label='title')
                if pol_err:
                    raise ps.Reject('INPUT_MISMATCH', pol_err)
                pol_err = _mem_check_text_policy(body_lf, forbidden_words, label='body')
                if pol_err:
                    raise ps.Reject('INPUT_MISMATCH', pol_err)
                new_idx = _mem_clone_index_doc(index_doc)
                wiki_entry = None
                for pg in new_idx['pages']:
                    if isinstance(pg, dict) and pg.get('path') == wiki_rel:
                        wiki_entry = pg
                    if isinstance(pg, dict) and pg.get('path') == card_rel:
                        raise ps.Reject('INVALID_REQUEST', 'target card already registered in index.json: ' + card_rel)
                if wiki_entry is None:
                    raise ps.Reject('INTEGRITY_MISMATCH', 'wiki page missing from index.json: ' + wiki_rel)
                card_bytes = _mem_render_card_bytes(kind=kind, status='confirmed', cid=cid, run_id=doc['runId'], source_end=doc['sourceEnd'], ts=ts, title=title, body_lf=body_lf)
                card_sha = hashlib.sha256(card_bytes).hexdigest()
                wiki_bytes = _mem_update_wiki_bytes(wiki_path.read_bytes(), ts, title, '../notes/%s/%s.md' % (topic, slug))
                wiki_sha = hashlib.sha256(wiki_bytes).hexdigest()
                wiki_entry['sha256'] = wiki_sha
                wiki_entry['updatedAt'] = ts
                rel_link = '../notes/%s/%s.md' % (topic, slug)
                if rel_link not in wiki_entry['links']:
                    wiki_entry['links'].append(rel_link)
                new_idx['pages'].append({'path': card_rel, 'sha256': card_sha, 'updatedAt': ts, 'links': []})
                new_idx['updatedAt'] = ts
                idx_bytes = _mem_serialize_json_lf(new_idx)
                prom_obj = {'kind': kind, 'topic': topic, 'cardPath': card_rel, 'wikiPath': wiki_rel}
                new_cand = dict(doc, status='promoted', approver=MEM_APPROVER_HUMAN, decidedAt=ts, promotion=prom_obj, reason=None)
                dec_row = {'schema': DECISION_SCHEMA, 'action': 'approve', 'candidateId': cid, 'fromStatus': 'proposed', 'toStatus': 'promoted', 'decidedAt': ts, 'approver': MEM_APPROVER_HUMAN, 'reason': None, 'priorPromotion': None}
                writes = [(card_path, card_bytes), (wiki_path, wiki_bytes), (mroot / 'index.json', idx_bytes), (cpath, _mem_serialize_json_lf(_mem_ordered_candidate(new_cand)))]
                resp.update({'status': 'promoted', 'cardPath': card_rel, 'wikiPath': wiki_rel})
            elif action == 'reject':
                if reason is not None:
                    pol_err = _mem_check_text_policy(reason, forbidden_words, label='reason')
                    if pol_err:
                        raise ps.Reject('INPUT_MISMATCH', pol_err)
                new_cand = dict(doc, status='rejected', approver=MEM_APPROVER_HUMAN, decidedAt=ts, reason=reason)
                dec_row = {'schema': DECISION_SCHEMA, 'action': 'reject', 'candidateId': cid, 'fromStatus': old_status, 'toStatus': 'rejected', 'decidedAt': ts, 'approver': MEM_APPROVER_HUMAN, 'reason': reason, 'priorPromotion': None}
                writes = [(cpath, _mem_serialize_json_lf(_mem_ordered_candidate(new_cand)))]
                resp.update({'status': 'rejected'})
            elif action == 'withdraw':
                pol_err = _mem_check_text_policy(reason, forbidden_words, label='reason')
                if pol_err:
                    raise ps.Reject('INPUT_MISMATCH', pol_err)
                if old_status == 'promoted':
                    prom = doc['promotion']
                    card_rel = prom['cardPath']
                    card_path = mroot / card_rel
                    if _mem_assert_safe_existing_file(mroot, card_path, 'promoted card') is None:
                        raise ps.Reject('INTEGRITY_MISMATCH', 'promoted target card missing: ' + card_rel)
                    orig_card_bytes = card_path.read_bytes()
                    (fm, _, _) = _mem_split_front_matter(orig_card_bytes.decode('utf-8'))
                    if not isinstance(fm, dict) or fm.get('candidate_id') != cid:
                        raise ps.Reject('INTEGRITY_MISMATCH', 'promoted target card candidate_id mismatch: ' + card_rel)
                    new_card_bytes = _mem_update_card_for_withdraw(orig_card_bytes, ts, reason)
                    new_card_sha = hashlib.sha256(new_card_bytes).hexdigest()
                    new_idx = _mem_clone_index_doc(index_doc)
                    card_entry = None
                    for pg in new_idx['pages']:
                        if isinstance(pg, dict) and pg.get('path') == card_rel:
                            card_entry = pg
                            break
                    if card_entry is None:
                        raise ps.Reject('INTEGRITY_MISMATCH', 'promoted target card missing from index.json: ' + card_rel)
                    card_entry['sha256'] = new_card_sha
                    card_entry['updatedAt'] = ts
                    new_idx['updatedAt'] = ts
                    idx_bytes = _mem_serialize_json_lf(new_idx)
                    new_cand = dict(doc, status='withdrawn', approver=MEM_APPROVER_HUMAN, decidedAt=ts, reason=reason, promotion=dict(prom))
                    dec_row = {'schema': DECISION_SCHEMA, 'action': 'withdraw', 'candidateId': cid, 'fromStatus': 'promoted', 'toStatus': 'withdrawn', 'decidedAt': ts, 'approver': MEM_APPROVER_HUMAN, 'reason': reason, 'priorPromotion': dict(prom)}
                    writes = [(card_path, new_card_bytes), (mroot / 'index.json', idx_bytes), (cpath, _mem_serialize_json_lf(_mem_ordered_candidate(new_cand)))]
                    resp.update({'status': 'withdrawn', 'cardPath': card_rel})
                else:
                    new_cand = dict(doc, status='withdrawn', approver=MEM_APPROVER_HUMAN, decidedAt=ts, reason=reason)
                    dec_row = {'schema': DECISION_SCHEMA, 'action': 'withdraw', 'candidateId': cid, 'fromStatus': old_status, 'toStatus': 'withdrawn', 'decidedAt': ts, 'approver': MEM_APPROVER_HUMAN, 'reason': reason, 'priorPromotion': None}
                    writes = [(cpath, _mem_serialize_json_lf(_mem_ordered_candidate(new_cand)))]
                    resp.update({'status': 'withdrawn'})
            c_err = _mem_validate_candidate(new_cand, repo_root=rroot)
            if c_err:
                raise ps.Reject('INVALID_REQUEST', 'constructed candidate invalid: ' + c_err)
            d_err = _mem_validate_decision(dec_row)
            if d_err:
                raise ps.Reject('INVALID_REQUEST', 'constructed decision invalid: ' + d_err)
            _mem_confirm_tty(action, cid)
            _mem_phase_b_commit(mroot, writes, dec_row, expect_index_ok=True)
            print(json.dumps(resp, ensure_ascii=False))
            return 0
    finally:
        _CAPTURE_ACTIVE = prev_active

def cmd_memory_approve(args):
    return _mem_run_manual_action('approve', args)

def cmd_memory_reject(args):
    return _mem_run_manual_action('reject', args)

def cmd_memory_withdraw(args):
    return _mem_run_manual_action('withdraw', args)

def recall_for_objective(objective, end):
    """Read-only memoryRecall lookup via memory_fts.recall_memory_block (never raises, never writes)."""
    if not isinstance(objective, str) or not objective.strip():
        return ''
    try:
        (blk, _) = recall_memory_block(objective, end=end, allow_rebuild=False)
        return blk if isinstance(blk, str) else ''
    except Exception:
        return ''

def _invoke_audit_view(view, args):
    end = args.end
    if _config_name_for(end) is None:
        out = {'schemaVersion': 'ai-run-trace-view/v1' if view == 'trace' else 'ai-run-metrics-view/v1', 'ok': False, 'error': {'code': 'UNAUTHORIZED', 'message': 'unknown owner end', 'retryable': False}}
        print(json.dumps(out, ensure_ascii=False))
        return 1
    cli_path = Path(ENDS[end]['runner']) / 'audit_view_cli.py'
    argv = [sys.executable, '-B', str(cli_path), '--view', view, '--end', end, '--projection', args.projection]
    if args.runs_root:
        argv += ['--runs-root', str(args.runs_root)]
    if view == 'trace':
        if not args.run_id:
            out = {'schemaVersion': 'ai-run-trace-view/v1', 'ok': False, 'error': {'code': 'INVALID_REQUEST', 'message': 'run-trace requires --run-id', 'retryable': False}}
            print(json.dumps(out, ensure_ascii=False))
            return 1
        argv += ['--run-id', str(args.run_id), '--max-nodes', str(args.max_nodes)]
    else:
        if args.window_start_ms is not None:
            argv += ['--window-start-ms', str(args.window_start_ms)]
        if args.window_end_ms is not None:
            argv += ['--window-end-ms', str(args.window_end_ms)]
        if args.as_of_ms is not None:
            argv += ['--as-of-ms', str(args.as_of_ms)]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', timeout=30, env=_py_env())
    except subprocess.TimeoutExpired:
        out = {'schemaVersion': 'ai-run-trace-view/v1' if view == 'trace' else 'ai-run-metrics-view/v1', 'ok': False, 'error': {'code': 'EXECUTION_TIMEOUT', 'message': 'audit_view_cli timed out after 30s', 'retryable': True}}
        print(json.dumps(out, ensure_ascii=False))
        return 1
    lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip().startswith('{')]
    if lines:
        print(lines[-1])
        try:
            return 0 if json.loads(lines[-1]).get('ok') else 1
        except ValueError:
            return 1
    out = {'schemaVersion': 'ai-run-trace-view/v1' if view == 'trace' else 'ai-run-metrics-view/v1', 'ok': False, 'error': {'code': 'PERSISTENCE_ERROR', 'message': 'audit_view_cli produced no JSON response', 'retryable': True}}
    print(json.dumps(out, ensure_ascii=False))
    return 1

def cmd_run_trace(args):
    return _invoke_audit_view('trace', args)

def cmd_run_metrics(args):
    return _invoke_audit_view('metrics', args)

import argparse

KERNEL_EPILOG = 'grouped commands\n  Core / Lifecycle:\n    run, verify, status, select, guard, menu, profile, handoff-summary\n    env, env-upgrade, env-rollback, upgrade-check, upgrade-apply\n  Run / Dispatch:\n    dispatch, run-next, execute, run-submit, run-status, run-stop, run-delegate\n    advance, submitprobe, pipeline\n  State / Memory:\n    state-export, state-repair, state-reconcile, state-migrate-project, state-migrate-run\n    memory-check, memory-approve, memory-reject, memory-withdraw\n  Audit / Inspection:\n    run-trace, run-metrics, inflight-query, store-gc\n\nquickstart\n  1. python -B tool/wf-kernel/kernel.py select --ident <workflow|agent|team> --mode workflow --end <platform>\n  2. python -B tool/wf-kernel/kernel.py dispatch --project <id> --ident <id> --mode workflow --end <platform> --client <client> --objective "<text>"\n  3. python -B tool/wf-kernel/kernel.py run-status --run-id <run-id> --end <platform> --client <client>'

def main():
    parser = argparse.ArgumentParser(prog='kernel.py', description='wf-kernel CLI (JSON output on stdout)', formatter_class=argparse.RawDescriptionHelpFormatter, epilog=KERNEL_EPILOG)
    sub = parser.add_subparsers(dest='cmd', required=True)
    run_p = sub.add_parser('run', help='Core: run a workflow/agent/team ident for a project')
    run_p.add_argument('--project', required=True)
    run_p.add_argument('--ident', required=True)
    run_p.add_argument('--end', default=None)
    run_p.set_defaults(func=cmd_run)
    ver_p = sub.add_parser('verify', help='Core: verify a handoff package')
    ver_p.add_argument('--project', required=True)
    ver_p.add_argument('--end', default=None, help='交接包所在的端（暂存根 <端>/runtime/tmp/4.0.0-kernel）')
    ver_p.set_defaults(func=cmd_verify)
    dis_p = sub.add_parser('dispatch', help='Run: dispatch workflow/agent/team run')
    dis_p.add_argument('--project', required=True)
    dis_p.add_argument('--ident', required=True)
    dis_p.add_argument('--mode', required=True, choices=['workflow', 'agent', 'team'])
    dis_p.add_argument('--client', default=None)
    dis_p.add_argument('--end', default=None)
    dis_p.add_argument('--objective', required=True)
    dis_p.add_argument('--rigor', default='balanced', choices=['fast', 'balanced', 'full'])
    dis_p.add_argument('--runs-root', default=None)
    dis_p.add_argument('--target-version', default=None, help='已废弃（扁平模型忽略），仅为兼容保留')
    dis_p.set_defaults(func=cmd_dispatch)
    nx_p = sub.add_parser('run-next', help='Run: advance a run to its next stage')
    nx_p.add_argument('--run-id', required=True)
    nx_p.add_argument('--end', default=None)
    nx_p.add_argument('--client', default=None)
    nx_p.add_argument('--project', default=None)
    nx_p.add_argument('--runs-root', default=None)
    nx_p.set_defaults(func=cmd_run_next)
    ex_p = sub.add_parser('execute', help='Run: execute a prepared run action')
    ex_p.add_argument('--run-id', required=True)
    ex_p.add_argument('--end', default=None)
    ex_p.add_argument('--client', default=None)
    ex_p.add_argument('--runs-root', default=None)
    ex_p.add_argument('--project', default=None)
    ex_p.add_argument('--tool', default=None)
    ex_p.add_argument('--review', default=None)
    ex_p.set_defaults(func=cmd_execute)
    su_p = sub.add_parser('run-submit', help='Run: submit a run result')
    su_p.add_argument('--run-id', required=True)
    su_p.add_argument('--end', default=None)
    su_p.add_argument('--client', default=None)
    su_p.add_argument('--project', default=None)
    su_p.add_argument('--runs-root', default=None)
    su_p.add_argument('--payload', required=True)
    su_p.set_defaults(func=cmd_run_submit)
    rs_p = sub.add_parser('run-status', help='Run: show run status and handoff state')
    rs_p.add_argument('--run-id', required=True)
    rs_p.add_argument('--end', default=None)
    rs_p.add_argument('--client', default=None)
    rs_p.add_argument('--project', default=None)
    rs_p.add_argument('--runs-root', default=None)
    rs_p.add_argument('--verify-handoff', action='store_true', help='verify the closed handoff and accepted evidence')
    rs_p.set_defaults(func=cmd_run_status)
    sp_p = sub.add_parser('run-stop', help='Run: stop a run')
    sp_p.add_argument('--run-id', required=True)
    sp_p.add_argument('--end', default=None)
    sp_p.add_argument('--client', default=None)
    sp_p.add_argument('--project', default=None)
    sp_p.add_argument('--runs-root', default=None)
    sp_p.add_argument('--reason', default='stop requested')
    sp_p.set_defaults(func=cmd_run_stop)
    dg_p = sub.add_parser('run-delegate', help='Run: record delegated handoff for a run')
    dg_p.add_argument('--run-id', required=True)
    dg_p.add_argument('--end', default=None)
    dg_p.add_argument('--client', default=None)
    dg_p.add_argument('--project', default=None)
    dg_p.add_argument('--runs-root', default=None)
    dg_p.add_argument('--payload', required=True)
    dg_p.set_defaults(func=cmd_run_delegate)
    adv_p = sub.add_parser('advance', help='Run: advance a project ident')
    adv_p.add_argument('--project', required=True)
    adv_p.add_argument('--ident', required=True)
    adv_p.add_argument('--end', default=None)
    adv_p.add_argument('--objective', default='kernel advance probe')
    adv_p.add_argument('--rigor', default='balanced')
    adv_p.add_argument('--runs-root', default=DEFAULT_RUNS)
    adv_p.set_defaults(func=cmd_advance)
    sub_p = sub.add_parser('submitprobe', help='Run: submit a probe run')
    sub_p.add_argument('--project', default=None)
    sub_p.add_argument('--ident', required=True)
    sub_p.add_argument('--end', default=None)
    sub_p.add_argument('--objective', default='kernel submit probe run')
    sub_p.add_argument('--rigor', default='balanced')
    sub_p.add_argument('--runs-root', default=DEFAULT_RUNS)
    sub_p.set_defaults(func=cmd_submitprobe)
    st_p = sub.add_parser('status', help='Core: show project status')
    st_p.add_argument('--project', required=True)
    st_p.add_argument('--end', default=None)
    st_p.add_argument('--runs-root', default=DEFAULT_RUNS)
    st_p.set_defaults(func=cmd_status)
    sel_p = sub.add_parser('select', help='Core: select a workflow/agent/team ident')
    sel_p.add_argument('--ident', default='se-pipeline')
    sel_p.add_argument('--mode', default='workflow', choices=['workflow', 'agent', 'team'])
    sel_p.add_argument('--end', default=None)
    sel_p.add_argument('--bridge', default=None, help='覆盖 bridge/配置路径，用于候选件验证')
    sel_p.set_defaults(func=cmd_select)
    gd_p = sub.add_parser('guard', help='Core: check a write path against policy')
    gd_p.add_argument('--path', required=True)
    gd_p.add_argument('--policy', default=None, help='写策略文件路径（必填；拒绝默认单端策略）')
    gd_p.set_defaults(func=cmd_guard)
    mem_p = sub.add_parser('memory-check', help='Memory: check shared memory integrity')
    mem_p.add_argument('--memory-root', default=MEMORY_ROOT, help='共享记忆库根；默认 <仓根>/share/memory')
    mem_p.set_defaults(func=cmd_memcheck)
    ma_p = sub.add_parser('memory-approve', help='Memory: approve a memory candidate')
    ma_p.add_argument('--candidate-id', required=True)
    ma_p.add_argument('--kind', required=True)
    ma_p.add_argument('--topic', required=True)
    ma_p.add_argument('--title', required=True)
    ma_p.add_argument('--body-file', required=True)
    ma_p.add_argument('--slug', default=None)
    ma_p.add_argument('--memory-root', default=MEMORY_ROOT)
    ma_p.set_defaults(func=cmd_memory_approve)
    mr_p = sub.add_parser('memory-reject', help='Memory: reject a memory candidate')
    mr_p.add_argument('--candidate-id', required=True)
    mr_p.add_argument('--reason', default=None)
    mr_p.add_argument('--memory-root', default=MEMORY_ROOT)
    mr_p.set_defaults(func=cmd_memory_reject)
    mw_p = sub.add_parser('memory-withdraw', help='Memory: withdraw a memory candidate')
    mw_p.add_argument('--candidate-id', required=True)
    mw_p.add_argument('--reason', required=True)
    mw_p.add_argument('--memory-root', default=MEMORY_ROOT)
    mw_p.set_defaults(func=cmd_memory_withdraw)
    pipe_p = sub.add_parser('pipeline', help='Run: run a staged pipeline')
    pipe_p.add_argument('--project', required=True)
    pipe_p.add_argument('--ident', default='se-pipeline')
    pipe_p.add_argument('--end', default=None)
    pipe_p.add_argument('--objective', default='kernel advance probe')
    pipe_p.add_argument('--rigor', default='balanced')
    pipe_p.add_argument('--stages', type=int, default=2)
    pipe_p.add_argument('--outputs-dir', default=None, help='目录，内含 <阶段ID>.json 作为该阶段输出')
    pipe_p.add_argument('--runs-root', default=DEFAULT_RUNS)
    pipe_p.set_defaults(func=cmd_pipeline)
    env_p = sub.add_parser('env', help='Core: show project environment plan')
    env_p.add_argument('--project', required=True)
    env_p.add_argument('--ident', default=None)
    env_p.add_argument('--end', default=None)
    env_p.add_argument('--follow-current', action='store_true')
    env_p.set_defaults(func=cmd_env)
    env_up = sub.add_parser('env-upgrade', help='Core: upgrade project environment')
    env_up.add_argument('--project', required=True)
    env_up.add_argument('--ident', default=None)
    env_up.add_argument('--end', default=None)
    env_up.set_defaults(func=cmd_env_upgrade)
    env_rb = sub.add_parser('env-rollback', help='Core: roll back project environment')
    env_rb.add_argument('--project', required=True)
    env_rb.add_argument('--end', default=None)
    env_rb.set_defaults(func=cmd_env_rollback)
    uc_p = sub.add_parser('upgrade-check', help='Core: preview an environment upgrade')
    uc_p.add_argument('--project', required=True)
    uc_p.add_argument('--ident', default=None)
    uc_p.add_argument('--end', default=None)
    uc_p.add_argument('--session', required=True)
    uc_p.set_defaults(func=cmd_upgrade_check)
    ua_p = sub.add_parser('upgrade-apply', help='Core: apply an environment upgrade')
    ua_p.add_argument('--project', required=True)
    ua_p.add_argument('--ident', default=None)
    ua_p.add_argument('--end', default=None)
    ua_p.set_defaults(func=cmd_upgrade_apply)
    hs_p = sub.add_parser('handoff-summary', help='Core: render a handoff summary')
    hs_p.add_argument('--project', required=True)
    hs_p.add_argument('--task', default=None)
    hs_p.add_argument('--verify', action='store_true')
    hs_p.set_defaults(func=cmd_handoff_summary)
    menu_p = sub.add_parser('menu', help='Core: show available entries menu')
    menu_p.set_defaults(func=cmd_menu)
    iq_p = sub.add_parser('inflight-query', help='Audit: query inflight resource usage')
    iq_p.add_argument('--end', default=None)
    iq_p.add_argument('--kind', required=True, choices=['workflow', 'agent', 'skill', 'pack'])
    iq_p.add_argument('--id', required=True)
    iq_p.add_argument('--scope', choices=['global', 'embedded', 'any'], default='any')
    iq_p.add_argument('--embedded-parent', default=None)
    iq_p.add_argument('--runs-root', default=None)
    iq_p.set_defaults(func=cmd_inflight_query)
    sg_p = sub.add_parser('store-gc', help='Audit: garbage-collect runtime store')
    sg_p.add_argument('--end', default=None)
    sg_p.add_argument('--runs-root', default=None)
    sg_p.add_argument('--apply', action='store_true')
    sg_p.add_argument('--prune-terminal', action='store_true')
    sg_p.add_argument('--tmp-max-age-seconds', type=int, default=3600)
    sg_p.set_defaults(func=cmd_store_gc)
    prof_p = sub.add_parser('profile', help='Core: apply an environment profile')
    prof_p.add_argument('--project', required=True)
    prof_p.add_argument('--file', required=True)
    prof_p.add_argument('--ident', default=None)
    prof_p.add_argument('--end', default=None)
    prof_p.set_defaults(func=cmd_profile)
    se_p = sub.add_parser('state-export', help='State: export project/run state')
    se_p.add_argument('--scope', choices=['project', 'run'], default='project')
    se_p.add_argument('--project', default=None)
    se_p.add_argument('--run-id', default=None)
    se_p.add_argument('--end', default=None)
    se_p.add_argument('--runs-root', default=None)
    se_p.add_argument('--all', action='store_true')
    se_p.add_argument('--seal', action='store_true')
    se_p.set_defaults(func=cmd_state_export)
    sr_p = sub.add_parser('state-repair', help='State: repair project/run state')
    sr_p.add_argument('--scope', choices=['project', 'run'], default='project')
    sr_p.add_argument('--project', default=None)
    sr_p.add_argument('--run-id', default=None)
    sr_p.add_argument('--end', default=None)
    sr_p.add_argument('--runs-root', default=None)
    sr_p.set_defaults(func=cmd_state_repair)
    sc_p = sub.add_parser('state-reconcile', help='State: reconcile project/run state')
    sc_p.add_argument('--scope', choices=['project', 'run'], default='project')
    sc_p.add_argument('--project', default=None)
    sc_p.add_argument('--run-id', default=None)
    sc_p.add_argument('--end', default=None)
    sc_p.add_argument('--runs-root', default=None)
    sc_p.set_defaults(func=cmd_state_reconcile)
    smp_p = sub.add_parser('state-migrate-project', help='State: migrate project state')
    smp_p.add_argument('--project', default=None)
    smp_p.add_argument('--all', action='store_true')
    smp_p.add_argument('--end', default=None)
    smp_p.set_defaults(func=cmd_state_migrate_project)
    smr_p = sub.add_parser('state-migrate-run', help='State: migrate run state')
    smr_p.add_argument('--end', default=None)
    smr_p.add_argument('--run-id', default=None)
    smr_p.add_argument('--runs-root', default=None)
    smr_p.add_argument('--all', action='store_true')
    smr_p.set_defaults(func=cmd_state_migrate_run)
    rt_p = sub.add_parser('run-trace', help='Audit: inspect a run trace')
    rt_p.add_argument('--end', default=None)
    rt_p.add_argument('--runs-root', default=None)
    rt_p.add_argument('--run-id', required=True)
    rt_p.add_argument('--projection', choices=['full', 'narrow'], default='full')
    rt_p.add_argument('--max-nodes', type=int, default=2000)
    rt_p.set_defaults(func=cmd_run_trace)
    rm_p = sub.add_parser('run-metrics', help='Audit: inspect run metrics')
    rm_p.add_argument('--end', default=None)
    rm_p.add_argument('--runs-root', default=None)
    rm_p.add_argument('--projection', choices=['full', 'narrow'], default='full')
    rm_p.add_argument('--window-start-ms', type=int, default=None)
    rm_p.add_argument('--window-end-ms', type=int, default=None)
    rm_p.add_argument('--as-of-ms', type=int, default=None)
    rm_p.set_defaults(func=cmd_run_metrics)
    for p in (run_p, ver_p, dis_p, adv_p, sub_p, st_p, pipe_p, env_p, env_up, env_rb, menu_p, prof_p, uc_p, ua_p, hs_p, nx_p, ex_p, su_p, rs_p, sp_p, dg_p, se_p, sr_p, sc_p, smp_p, smr_p):
        p.add_argument('--state-root', default=str(BASE / 'share' / 'projects'), help='项目状态根；默认 <仓根>/share/projects（BP-4 用户指定共享路径）')
    args = parser.parse_args()
    _prepare_state()
    ps.set_root(getattr(args, 'state_root', None) or ps.ROOT)
    try:
        if hasattr(args, 'end'):
            if args.end is None and args.cmd not in ('state-export', 'state-repair', 'state-reconcile', 'state-migrate-project'):
                args.end = _default_end()
            if args.end is not None:
                _validate_platform(args.end)
        if hasattr(args, 'client'):
            _validate_client(args.end, getattr(args, 'client', None))
        if args.cmd in ('advance', 'submitprobe') and args.runs_root is None:
            args.runs_root = _runs_root(args.end)
        return args.func(args)
    except ps.Reject as exc:
        result = {'command': args.cmd, 'ok': False, 'code': exc.code, 'error': {'code': exc.code, 'message': exc.message}}
        rollback_errors = getattr(exc, 'rollbackErrors', None)
        if rollback_errors is not None:
            result['rollbackErrors'] = rollback_errors
            result['error']['rollbackErrors'] = rollback_errors
        if getattr(args, 'client', None) is not None:
            result['client'] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 2
    except ConfigPathError as exc:
        out = exc.as_dict()
        if getattr(args, 'client', None) is not None:
            out['client'] = args.client
        print(json.dumps(out, ensure_ascii=False))
        return 2
    except Exception as exc:
        if Rejected is None or not isinstance(exc, Rejected):
            raise
        result = {'command': args.cmd, 'ok': False, 'error': {'code': exc.code, 'message': str(exc)}}
        if getattr(args, 'client', None) is not None:
            result['client'] = args.client
        print(json.dumps(result, ensure_ascii=False))
        return 3

if __name__ == '__main__':
    sys.exit(main())
