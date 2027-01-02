"""P6 候选：项目状态与检查点（单进程提交事务 + 拒绝路径）。

用法：
  init <pid> <actor>
  checkpoint <pid> <runId> <runLockPath> <actor>
  read <pid> [expectedLockSha]
  commit <pid> <expectedRev> <actor> [unknownSideEffect]
"""

import json
import os
import re
import time
from pathlib import Path

ROOT_MARKERS = ('tool', 'agent', 'software')

ROOT_MAX_UP = 6

class Reject(Exception):

    def __init__(self, code, message):
        super().__init__(code + ': ' + message)
        self.code = code
        self.message = message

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
        raise Reject('ROOT_NOT_FOUND', 'SUNMAO_WORKSPACE is not a directory: ' + raw)
    manifest = resolved / 'sunmao.workspace.json'
    if not manifest.is_file():
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'SUNMAO_WORKSPACE has no sunmao.workspace.json: ' + raw)
    try:
        doc = json.loads(manifest.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'sunmao.workspace.json unreadable or invalid: ' + str(exc))
    if not isinstance(doc, dict) or doc.get('schema') != 'sunmao.workspace/v1':
        raise Reject('WORKSPACE_SCHEMA_INVALID', 'workspace schema must be sunmao.workspace/v1')
    engine = doc.get('engine')
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or not engine.get('version'):
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', 'sunmao.engine.json')
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or '..' in Path(manifest_name).parts:
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.manifest is invalid')
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        try:
            edoc = json.loads(engine_manifest.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise Reject('WORKSPACE_CONTRACT_INVALID', 'sunmao.engine.json unreadable or invalid: ' + str(exc))
        if not isinstance(edoc, dict) or edoc.get('schema') != 'sunmao.engine/v1':
            raise Reject('WORKSPACE_SCHEMA_INVALID', 'engine schema must be sunmao.engine/v1')
        if edoc.get('version') != engine['version']:
            raise Reject('ENGINE_VERSION_MISMATCH', 'workspace requires engine %s but engine manifest is %s' % (engine['version'], edoc.get('version')))
    return resolved


def _resolve_root(start=None):
    """#41 根推导：脚本所在三仓根优先校验，AI_ROOT 若设且与脚本所在仓根冲突则快速失败（ROOT_CONFLICT），
    防止跨工作区静默劫持；找不到抛结构化错误，禁止回退固定盘符根。"""
    current = Path(start) if start is not None else Path(__file__).resolve().parent
    searched = []
    script_root = None
    probe = current
    for _ in range(ROOT_MAX_UP + 1):
        searched.append(probe)
        if all(((probe / marker).is_dir() for marker in ROOT_MARKERS)):
            script_root = probe
            break
        if probe.parent == probe:
            break
        probe = probe.parent
    env_root = os.environ.get('AI_ROOT')
    workspace_root = _load_workspace_env()
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all(((resolved / marker).is_dir() for marker in ROOT_MARKERS)):
            raise Reject('ROOT_NOT_FOUND', 'AI_ROOT does not contain tool/, agent/ and software/: ' + str(candidate))
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if workspace_root is None or os.path.normcase(str(resolved)) != os.path.normcase(str(workspace_root)):
                raise Reject('ROOT_CONFLICT', 'AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT.' % (resolved, script_root))
        return resolved
    if workspace_root is not None:
        return workspace_root
    if script_root is not None:
        return script_root
    raise Reject('ROOT_NOT_FOUND', 'cannot locate repo root (need tool/, agent/ and software/ within %d levels); set AI_ROOT; searched: %s' % (ROOT_MAX_UP, ', '.join((str(path) for path in searched))))

_REPO_ROOT = _resolve_root()

ROOT = _REPO_ROOT / 'share' / 'projects'

CLIENT_MAP_REL = 'config/client-map.json'

_DISPATCH_VALUES = ('runnable', 'delegated', 'cli', 'control-only')

_STATUS_VALUES = ('active', 'unverified')

_CLIENT_ID_RE = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')

_CLIENT_MAP_CACHE = None

_CLIENT_MAP_ERROR = None

def _validate_client_map(doc):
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

def client_map():
    """读取唯一映射源 <仓根>/config/client-map.json；缺失/违规一律 CLIENT_MAP_INVALID。"""
    global _CLIENT_MAP_CACHE, _CLIENT_MAP_ERROR
    if _CLIENT_MAP_CACHE is not None:
        return _CLIENT_MAP_CACHE
    if _CLIENT_MAP_ERROR:
        raise Reject('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    path = _REPO_ROOT / CLIENT_MAP_REL
    try:
        raw = path.read_text(encoding='utf-8-sig')
    except OSError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': missing or unreadable: ' + str(exc)
        raise Reject('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': invalid JSON: ' + str(exc)
        raise Reject('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    problem = _validate_client_map(doc)
    if problem:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': ' + problem
        raise Reject('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    _CLIENT_MAP_CACHE = doc
    return doc

def _legal_ends():
    return frozenset(client_map()['platforms'])

def _init_legal_ends():
    try:
        return set(_legal_ends())
    except Reject:
        return set()

LEGAL_ENDS = _init_legal_ends()

def _run_anchor_pattern():
    escaped = '|'.join((re.escape(item) for item in sorted(_legal_ends())))
    return re.compile('(?:^|/)((?:(?:' + escaped + ')/runtime/runs|architecture-manager/runtime/runs)/.+)$')

def set_root(path):
    """P-project-state P2：状态根可配置，默认 <仓根>/share/projects（BP-4 用户指定共享路径）。"""
    global ROOT
    ROOT = Path(path)

PID_RE = re.compile('^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')

def _validate_pid(pid):
    """D-188：项目 id 必须是单一路径段，且解析后仍在状态根内。"""
    if not isinstance(pid, str) or pid in ('.', '..') or (not PID_RE.fullmatch(pid)):
        raise Reject('INVALID_PROJECT_ID', 'project id is not a safe single path segment: ' + repr(pid))
    base = ROOT.resolve()
    target = (ROOT / pid).resolve()
    if target != base and base not in target.parents:
        raise Reject('INVALID_PROJECT_ID', 'project path escapes state root: ' + repr(pid))
    return pid

def _check_actor(state, actor):
    """P-project-state P2：owner 单端 → 自助名册。

    名册外合法端首次写入自动加入并记 roster 事件；非法端名拒 ROSTER_INVALID。
    旧状态文件无 owners 字段时由 owner 单值派生，向后兼容。
    加入随本次成功写入一并落盘（拒绝路径不落名册变更）。
    """
    if actor not in _legal_ends():
        raise Reject('ROSTER_INVALID', 'actor ' + str(actor) + ' is not a registered end')
    owners = state.get('owners')
    if not isinstance(owners, list) or not owners:
        owners = [state['owner']] if 'owner' in state else []
    if actor not in owners:
        owners.append(actor)
        state.setdefault('roster', []).append({'actor': actor, 'joinedAt': time.strftime('%Y-%m-%dT%H:%M:%S'), 'rev': state['rev']})
    state['owners'] = owners

def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
