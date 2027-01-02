"""K1：统一内核最小入口——选版 → 状态 → 交接，一条命令完成。

用法：
  kernel.py run    --project <pid> --ident <workflow> [--end <platform>]
  kernel.py verify --project <pid>
"""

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
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or not engine.get('version'):
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise WorkspaceContractError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', ENGINE_MANIFEST)
    if (not isinstance(manifest_name, str) or not manifest_name
            or Path(manifest_name).is_absolute() or '..' in Path(manifest_name).parts):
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
        Exception.__init__(self, (
            f'AI_ROOT ({env_root}) does not match script workspace root ({script_root}); '
            'refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) '
            'or run the script inside AI_ROOT.'
        ))
        self.env_root = str(env_root)
        self.script_root = str(script_root)

    def as_dict(self):
        return {
            'ok': False,
            'code': self.code,
            'message': str(self),
            'envRoot': self.env_root,
            'scriptRoot': self.script_root,
        }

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

AGENT_ROOT = str((BASE / 'agent') if (BASE / 'agent').is_dir() else (_ENGINE_BASE / 'agent'))

DEFAULT_RUNS = None

WORK_TAG = '4.0.0-kernel'

STATE_MOD = str(Path(__file__).resolve().parent)
