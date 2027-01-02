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
    防止跨工作区静默劫持；找不到抛结构化错误。"""
    anchor = Path(start) if start is not None else Path(__file__).resolve().parent
    (script_root, searched) = _find_workspace_root(anchor)
    env_root = os.environ.get('AI_ROOT')
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all(((resolved / marker).is_dir() for marker in ROOT_MARKERS)):
            raise RootUnresolved(candidate, [candidate])
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise RootConflict(resolved, script_root)
        return resolved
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

TOOL_ROOT = str(BASE / 'tool')

AGENT_ROOT = str(BASE / 'agent')

DEFAULT_RUNS = None

WORK_TAG = '4.0.0-kernel'

STATE_MOD = str(Path(__file__).resolve().parent)
