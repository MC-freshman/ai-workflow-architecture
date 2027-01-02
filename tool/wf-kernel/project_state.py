'P6 候选：项目状态与检查点（单进程提交事务 + 拒绝路径）。\n\n用法：\n  init <pid> <actor>\n  checkpoint <pid> <runId> <runLockPath> <actor>\n  read <pid> [expectedLockSha]\n  commit <pid> <expectedRev> <actor> [unknownSideEffect]\n'

# GENERATED from tool/wf-kernel/src/ DO NOT EDIT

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
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or (not engine.get('version')):
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise Reject('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', 'sunmao.engine.json')
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or ('..' in Path(manifest_name).parts):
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

import hashlib

def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def atomic_write(path, body):
    import uuid
    path = Path(path)
    tmp = path.with_name('%s.%d.%s.tmp' % (path.name, os.getpid(), uuid.uuid4().hex[:8]))
    try:
        data = body.encode('utf-8') if isinstance(body, str) else body
        with open(tmp, 'wb') as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(8):
            try:
                os.replace(tmp, path)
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

def state_path(pid):
    _validate_pid(pid)
    return ROOT / pid / 'state.json'

def _pid_alive(pid):
    if pid <= 0:
        return False
    if os.name == 'nt':
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 4096
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def _acquire(lock, tries=80, delay=0.02, stale_seconds=120):
    """通用独占文件锁原语（保留供 #113 .memory.lock 复用；项目状态写入已切至 projects.db）。"""
    for _ in range(tries):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode('ascii'))
            os.close(fd)
            return True
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(str(lock))
                raw = Path(lock).read_text(encoding='ascii').strip()
                holder = int(raw) if raw.isdigit() else 0
                if age >= stale_seconds and (not _pid_alive(holder)):
                    os.unlink(str(lock))
                    continue
            except OSError:
                pass
            time.sleep(delay)
    return False

def _release(lock):
    try:
        os.unlink(str(lock))
    except FileNotFoundError:
        pass

import sqlite3

import uuid

from urllib.parse import quote

DB_FILENAME = 'projects.db'

DB_SCHEMA_VERSION = 'ai-projects-db/v1'

AUTHORITY_SCHEMA = 'ai-state-authority/v1'

AUTHORITY_FILENAME = '.state-authority.json'

AUTHORITY_OWNER = 'shared-project'

def format_project_state(state):
    """Exact legacy canonical format: indent=1, sort_keys=True, UTF-8, NO trailing newline."""
    return json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True)

def _sha256_text(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def db_path(state_root=None):
    base = Path(state_root) if state_root is not None else ROOT
    return base / DB_FILENAME

def authority_path(pid, state_root=None):
    _validate_pid(pid)
    base = Path(state_root) if state_root is not None else ROOT
    return base / pid / AUTHORITY_FILENAME

def _map_sqlite_error(exc, context='projects.db'):
    msg = str(exc).lower()
    if 'locked' in msg or 'busy' in msg:
        return Reject('LOCK_BUSY', '%s is busy: %s' % (context, exc))
    return Reject('PERSISTENCE_ERROR', '%s error: %s' % (context, exc))

def _sqlite_ro_uri(path):
    posix = path.resolve().as_posix()
    encoded = quote(posix, safe='/:')
    if not encoded.startswith('/'):
        encoded = '/' + encoded
    return 'file:' + encoded + '?mode=ro'

def open_projects_db(state_root=None, create=True, readonly=False):
    """Single connection factory for projects.db. Resets and asserts PRAGMAs on every connection."""
    path = db_path(state_root)
    if readonly:
        if not path.is_file():
            raise Reject('PERSISTENCE_ERROR', 'projects.db not found: ' + str(path))
        try:
            conn = sqlite3.connect(_sqlite_ro_uri(path), timeout=5.0, isolation_level=None, uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA busy_timeout = 5000')
            conn.execute('PRAGMA foreign_keys = ON')
            return conn
        except sqlite3.Error as exc:
            raise _map_sqlite_error(exc, 'projects.db(ro)') from exc
    if not create and (not path.is_file()):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = None
    try:
        conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA busy_timeout = 5000')
        conn.execute('PRAGMA foreign_keys = ON')
        fk = conn.execute('PRAGMA foreign_keys').fetchone()[0]
        if int(fk) != 1:
            raise Reject('PERSISTENCE_ERROR', 'failed to enable foreign_keys on projects.db')
        conn.execute('PRAGMA synchronous = FULL')
        sync = conn.execute('PRAGMA synchronous').fetchone()[0]
        if int(sync) != 2:
            raise Reject('PERSISTENCE_ERROR', 'failed to assert synchronous=FULL(2) on projects.db')
        jm = str(conn.execute('PRAGMA journal_mode = WAL').fetchone()[0]).lower()
        if jm != 'wal':
            raise Reject('PERSISTENCE_ERROR', 'WAL journal_mode required on projects.db, got: ' + jm)
        _ensure_schema(conn)
        return conn
    except Reject:
        if conn is not None:
            conn.close()
        raise
    except sqlite3.Error as exc:
        if conn is not None:
            conn.close()
        raise _map_sqlite_error(exc, 'projects.db') from exc

def _ensure_schema(conn):
    conn.execute('BEGIN IMMEDIATE')
    try:
        conn.execute('CREATE TABLE IF NOT EXISTS meta ( key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS projects ( project_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, state_sha256 TEXT NOT NULL, rev INTEGER NOT NULL, activation_id TEXT NOT NULL, authority_state TEXT NOT NULL, materialized_rev INTEGER NOT NULL DEFAULT -1, updated_at TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS project_rev_audit ( id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, rev INTEGER NOT NULL, prev_rev INTEGER, op TEXT NOT NULL, actor TEXT NOT NULL, prev_sha256 TEXT, new_sha256 TEXT NOT NULL, changed_keys_json TEXT NOT NULL, created_at TEXT NOT NULL, FOREIGN KEY(project_id) REFERENCES projects(project_id))')
        defaults = {'schema_version': DB_SCHEMA_VERSION, 'role': AUTHORITY_OWNER, 'owner_end': 'shared', 'db_state': 'active', 'created_at': _now()}
        for (key, value) in defaults.items():
            conn.execute('INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)', (key, value))
        conn.execute('COMMIT')
    except BaseException:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise

def _get_meta(conn, key, default=None):
    row = conn.execute('SELECT value FROM meta WHERE key = ?', (key,)).fetchone()
    return row['value'] if row is not None else default

def _set_meta(conn, key, value):
    conn.execute('INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, str(value)))

def _read_marker(pid, state_root=None):
    path = authority_path(pid, state_root)
    if not path.is_file():
        return None
    raw = None
    for attempt in range(8):
        try:
            raw = path.read_text(encoding='utf-8')
            break
        except PermissionError:
            if attempt == 7:
                raise Reject('STATE_AUTHORITY_MISMATCH', 'authority marker busy/unreadable for ' + pid)
            time.sleep(0.01 * (attempt + 1))
        except OSError as exc:
            raise Reject('STATE_AUTHORITY_MISMATCH', 'corrupt authority marker for %s: %s' % (pid, exc))
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise Reject('STATE_AUTHORITY_MISMATCH', 'corrupt authority marker for %s: %s' % (pid, exc))
    if not isinstance(doc, dict):
        raise Reject('STATE_AUTHORITY_MISMATCH', 'authority marker must be a JSON object for ' + pid)
    return doc

def _write_marker(pid, activation_id, authority_state, state_root=None):
    path = authority_path(pid, state_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {'schema': AUTHORITY_SCHEMA, 'authority': 'sqlite', 'owner': AUTHORITY_OWNER, 'db': DB_FILENAME, 'activationId': activation_id, 'state': authority_state}
    body = json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    encoded = body.encode('utf-8')
    if path.is_file():
        try:
            if path.read_bytes() == encoded:
                return
        except OSError:
            pass
    atomic_write(path, encoded)

def _check_authority(conn, pid, row, state_root=None, require_active=True, allow_missing_marker_on_create=False):
    """Enforce the 4-combination authority matrix between DB meta/row and .state-authority.json."""
    db_state = _get_meta(conn, 'db_state', 'active')
    marker = _read_marker(pid, state_root)
    if require_active and db_state == 'sealed':
        raise Reject('STATE_REACTIVATION_REQUIRED', 'projects.db is sealed; run state-reconcile before writing')
    if row is None:
        if marker is not None:
            raise Reject('STATE_AUTHORITY_MISMATCH', 'authority marker exists without DB row for ' + pid)
        return
    if marker is None:
        if not allow_missing_marker_on_create:
            raise Reject('STATE_AUTHORITY_MISMATCH', 'DB row exists without authority marker for ' + pid)
    elif marker.get('schema') != AUTHORITY_SCHEMA or marker.get('authority') != 'sqlite' or marker.get('owner') != AUTHORITY_OWNER or (marker.get('db') != DB_FILENAME) or (marker.get('activationId') != row['activation_id']):
        raise Reject('STATE_AUTHORITY_MISMATCH', 'authority marker mismatch for project ' + pid)
    if require_active:
        if row['authority_state'] == 'sealed' or (marker is not None and marker.get('state') == 'sealed'):
            raise Reject('STATE_REACTIVATION_REQUIRED', 'project %s is sealed; run state-reconcile first' % pid)
        if row['authority_state'] != 'active' or (marker is not None and marker.get('state') != 'active'):
            raise Reject('STATE_AUTHORITY_MISMATCH', 'unexpected authority_state for project ' + pid)

def _changed_keys(before, after):
    if before is None:
        return sorted(after.keys())
    return sorted((k for k in set(before.keys()) | set(after.keys()) if before.get(k) != after.get(k)))

def _insert_audit(conn, pid, rev, prev_rev, op, actor, prev_sha, new_sha, changed_keys):
    conn.execute('INSERT INTO project_rev_audit( project_id, rev, prev_rev, op, actor, prev_sha256, new_sha256, changed_keys_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', (pid, rev, prev_rev, op, actor, prev_sha, new_sha, json.dumps(changed_keys, ensure_ascii=False), _now()))

def _materialize_and_mark(conn, state_root, pid, state, rev, activation_id, authority_state):
    """Synchronously materialize state.json + marker monotonically, then advance materialized_rev."""
    base = Path(state_root) if state_root is not None else ROOT
    pdir = base / pid
    pdir.mkdir(parents=True, exist_ok=True)
    conn.execute('BEGIN IMMEDIATE')
    try:
        cur = conn.execute('SELECT state_json, rev, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchone()
        if cur is None:
            conn.execute('COMMIT')
            return
        cur_rev = int(cur['rev'])
        if cur_rev < rev:
            conn.execute('COMMIT')
            return
        latest_state = json.loads(cur['state_json']) if cur_rev > rev else state
        latest_body = cur['state_json'] if cur_rev > rev else format_project_state(state)
        latest_aid = cur['activation_id']
        latest_auth = authority_state if cur_rev == rev and authority_state == 'sealed' else cur['authority_state']
        atomic_write(pdir / 'state.json', latest_body)
        _write_marker(pid, latest_aid, latest_auth, base)
        conn.execute('UPDATE projects SET materialized_rev = ? WHERE project_id = ? AND rev = ?', (cur_rev, pid, cur_rev))
        conn.execute('COMMIT')
    except BaseException:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise

def read_legacy_project_json(path):
    """Standalone minimal read-only parser for unmigrated legacy state.json (zero writes, no lock)."""
    p = Path(path)
    if not p.is_file():
        raise Reject('UNKNOWN_PROJECT', 'no legacy state at ' + str(p))
    try:
        raw = p.read_text(encoding='utf-8')
        state = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise Reject('INVALID_STATE', 'legacy project state is not valid JSON: ' + str(exc))
    if not isinstance(state, dict):
        raise Reject('INVALID_STATE', 'legacy project state is not a JSON object')
    return state

def db_read_project(pid, state_root=None):
    """Read authoritative project state from projects.db; falls back read-only to unmigrated legacy JSON."""
    _validate_pid(pid)
    base = Path(state_root) if state_root is not None else ROOT
    path = db_path(base)
    if path.is_file():
        conn = open_projects_db(base, create=False, readonly=True)
        try:
            row = conn.execute('SELECT state_json, rev, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchone()
            if row is not None:
                try:
                    state = json.loads(row['state_json'])
                except ValueError as exc:
                    raise Reject('INVALID_STATE', 'DB state JSON corrupt for %s: %s' % (pid, exc))
                if not isinstance(state, dict):
                    raise Reject('INVALID_STATE', 'DB state is not a JSON object for ' + pid)
                return state
        except sqlite3.Error as exc:
            raise _map_sqlite_error(exc, 'projects.db(read)') from exc
        finally:
            conn.close()
    legacy = base / pid / 'state.json'
    if legacy.is_file():
        return read_legacy_project_json(legacy)
    raise Reject('UNKNOWN_PROJECT', 'no state for project ' + pid)

def db_init_project(pid, actor, state_root=None):
    """Initialize a new project inside projects.db and materialize state.json + authority marker."""
    _validate_pid(pid)
    if actor not in _legal_ends():
        raise Reject('ROSTER_INVALID', 'actor ' + str(actor) + ' is not a registered end')
    base = Path(state_root) if state_root is not None else ROOT
    legacy_file = base / pid / 'state.json'
    conn = open_projects_db(base, create=True, readonly=False)
    try:
        activation_id = uuid.uuid4().hex
        state = {'schema': 'project-state/v0.1', 'projectId': pid, 'rev': 0, 'owner': actor, 'owners': [actor], 'roster': [], 'status': 'active', 'checkpoints': []}
        body = format_project_state(state)
        new_sha = _sha256_text(body)
        conn.execute('BEGIN IMMEDIATE')
        try:
            existing = conn.execute('SELECT project_id, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchone()
            _check_authority(conn, pid, existing, base, require_active=True, allow_missing_marker_on_create=True)
            if existing is not None or legacy_file.is_file():
                raise Reject('PROJECT_EXISTS', 'project ' + pid + ' already initialised')
            conn.execute('INSERT INTO projects( project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev, updated_at) VALUES (?, ?, ?, ?, ?, ?, -1, ?)', (pid, body, new_sha, 0, activation_id, 'active', _now()))
            _insert_audit(conn, pid, 0, None, 'init', actor, None, new_sha, _changed_keys(None, state))
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        _materialize_and_mark(conn, base, pid, state, 0, activation_id, 'active')
        return state
    except Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(init)') from exc
    finally:
        conn.close()

def db_mutate_project(pid, actor, fn, op='mutate', expected_rev=None, state_root=None):
    """Run read-modify-write inside BEGIN IMMEDIATE; materialize state.json synchronously before returning."""
    _validate_pid(pid)
    base = Path(state_root) if state_root is not None else ROOT
    conn = open_projects_db(base, create=True, readonly=False)
    pending_exc = None
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            row = conn.execute('SELECT state_json, state_sha256, rev, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchone()
            _check_authority(conn, pid, row, base, require_active=True)
            if row is None:
                legacy = base / pid / 'state.json'
                if legacy.is_file():
                    raise Reject('STATE_AUTHORITY_MISMATCH', 'project %s is unmigrated legacy JSON; run state-migrate-project' % pid)
                raise Reject('UNKNOWN_PROJECT', 'no state for project ' + pid)
            before = json.loads(row['state_json'])
            state = json.loads(row['state_json'])
            _check_actor(state, actor)
            if expected_rev is not None and state['rev'] != expected_rev:
                raise Reject('STALE_REVISION', 'state rev %d, caller expected %d' % (state['rev'], expected_rev))
            try:
                result = fn(state)
            except Reject as r_exc:
                if r_exc.code == 'UNKNOWN_SIDE_EFFECT':
                    pending_exc = r_exc
                    result = None
                else:
                    raise
            body = format_project_state(state)
            new_sha = _sha256_text(body)
            new_rev = int(state.get('rev', 0))
            activation_id = row['activation_id']
            authority_state = row['authority_state']
            conn.execute('UPDATE projects SET state_json = ?, state_sha256 = ?, rev = ?, updated_at = ? WHERE project_id = ?', (body, new_sha, new_rev, _now(), pid))
            _insert_audit(conn, pid, new_rev, int(row['rev']), op, actor, row['state_sha256'], new_sha, _changed_keys(before, state))
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        _materialize_and_mark(conn, base, pid, state, new_rev, activation_id, authority_state)
        if pending_exc is not None:
            raise pending_exc
        return result
    except Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(' + op + ')') from exc
    finally:
        conn.close()

def db_migrate_project(pid, actor='shared', state_root=None):
    """Migrate a legacy <pid>/state.json into projects.db (refuses live commit.lock, lossless round-trip)."""
    _validate_pid(pid)
    base = Path(state_root) if state_root is not None else ROOT
    legacy_path = base / pid / 'state.json'
    lock_file = base / pid / 'commit.lock'
    if lock_file.is_file():
        try:
            raw_pid = lock_file.read_text(encoding='ascii').strip()
            holder = int(raw_pid) if raw_pid.isdigit() else 0
        except OSError:
            holder = 0
        if holder > 0 and _pid_alive(holder):
            raise Reject('LOCK_BUSY', 'live commit.lock held by PID %d for %s' % (holder, pid))
    state = read_legacy_project_json(legacy_path)
    legacy_raw = legacy_path.read_bytes()
    body = format_project_state(state)
    new_sha = _sha256_text(body)
    rev = int(state.get('rev', 0))
    conn = open_projects_db(base, create=True, readonly=False)
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            existing = conn.execute('SELECT project_id, state_sha256, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchone()
            if existing is not None:
                if existing['state_sha256'] == new_sha:
                    conn.execute('COMMIT')
                    _write_marker(pid, existing['activation_id'], existing['authority_state'], base)
                    return {'projectId': pid, 'migrated': False, 'reason': 'already-migrated', 'rev': rev, 'sha256': new_sha}
                raise Reject('PROJECT_EXISTS', 'project %s already exists in DB with different state' % pid)
            activation_id = uuid.uuid4().hex
            conn.execute('INSERT INTO projects( project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev, updated_at) VALUES (?, ?, ?, ?, ?, ?, -1, ?)', (pid, body, new_sha, rev, activation_id, 'active', _now()))
            _insert_audit(conn, pid, rev, None, 'migrate', actor, None, new_sha, _changed_keys(None, state))
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        if legacy_raw != body.encode('utf-8'):
            atomic_write(legacy_path, body)
        _write_marker(pid, activation_id, 'active', base)
        conn.execute('BEGIN IMMEDIATE')
        try:
            conn.execute('UPDATE projects SET materialized_rev = ? WHERE project_id = ? AND rev = ?', (rev, pid, rev))
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        return {'projectId': pid, 'migrated': True, 'rev': rev, 'sha256': new_sha, 'activationId': activation_id, 'legacyBytesCanonical': legacy_raw == body.encode('utf-8')}
    except Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(migrate)') from exc
    finally:
        conn.close()

def db_export_projects(state_root=None, pid=None, export_all=False, seal=False):
    """Export authoritative JSON snapshots from projects.db; optionally seal DB/rows."""
    base = Path(state_root) if state_root is not None else ROOT
    conn = open_projects_db(base, create=False, readonly=False)
    if conn is None:
        raise Reject('PERSISTENCE_ERROR', 'projects.db not found at ' + str(db_path(base)))
    try:
        if pid is not None:
            _validate_pid(pid)
            rows = conn.execute('SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchall()
        elif export_all:
            rows = conn.execute('SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state FROM projects ORDER BY project_id').fetchall()
        else:
            raise Reject('INVALID_REQUEST', 'state-export requires --project or --all')
        exported = []
        for row in rows:
            proj = row['project_id']
            state = json.loads(row['state_json'])
            new_auth_state = 'sealed' if seal else row['authority_state']
            _materialize_and_mark(conn, base, proj, state, int(row['rev']), row['activation_id'], new_auth_state)
            exported.append({'projectId': proj, 'rev': int(row['rev']), 'sha256': row['state_sha256'], 'authorityState': new_auth_state})
        if seal:
            conn.execute('BEGIN IMMEDIATE')
            try:
                if export_all:
                    conn.execute("UPDATE projects SET authority_state = 'sealed'")
                    _set_meta(conn, 'db_state', 'sealed')
                elif pid is not None:
                    conn.execute("UPDATE projects SET authority_state = 'sealed' WHERE project_id = ?", (pid,))
                conn.execute('COMMIT')
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        return {'exported': exported, 'count': len(exported), 'sealed': bool(seal), 'dbState': _get_meta(conn, 'db_state', 'active')}
    except Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(export)') from exc
    finally:
        conn.close()

def db_repair_projects(state_root=None, pid=None):
    """Re-materialize any projects whose materialized_rev < rev or whose state.json/marker drifted."""
    base = Path(state_root) if state_root is not None else ROOT
    conn = open_projects_db(base, create=False, readonly=False)
    if conn is None:
        raise Reject('PERSISTENCE_ERROR', 'projects.db not found at ' + str(db_path(base)))
    try:
        if pid is not None:
            _validate_pid(pid)
            rows = conn.execute('SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev FROM projects WHERE project_id = ?', (pid,)).fetchall()
        else:
            rows = conn.execute('SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev FROM projects ORDER BY project_id').fetchall()
        repaired = []
        for row in rows:
            proj = row['project_id']
            sfile = base / proj / 'state.json'
            mfile = authority_path(proj, base)
            disk_ok = False
            if sfile.is_file() and mfile.is_file():
                disk_sha = sha256_file(sfile)
                disk_ok = disk_sha == row['state_sha256'] and int(row['materialized_rev']) == int(row['rev'])
            if not disk_ok:
                state = json.loads(row['state_json'])
                _materialize_and_mark(conn, base, proj, state, int(row['rev']), row['activation_id'], row['authority_state'])
                repaired.append({'projectId': proj, 'rev': int(row['rev']), 'sha256': row['state_sha256']})
        return {'repaired': repaired, 'count': len(repaired)}
    except Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(repair)') from exc
    finally:
        conn.close()

def db_reconcile_projects(state_root=None, pid=None, actor='shared'):
    """Sole lawful reactivation entry from sealed -> active. Mints fresh activation_id."""
    base = Path(state_root) if state_root is not None else ROOT
    conn = open_projects_db(base, create=False, readonly=False)
    if conn is None:
        raise Reject('PERSISTENCE_ERROR', 'projects.db not found at ' + str(db_path(base)))
    try:
        if pid is not None:
            _validate_pid(pid)
            rows = conn.execute('SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state FROM projects WHERE project_id = ?', (pid,)).fetchall()
            if not rows:
                raise Reject('UNKNOWN_PROJECT', 'no DB row for project ' + pid)
        else:
            rows = conn.execute('SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state FROM projects ORDER BY project_id').fetchall()
        reactivated = []
        conn.execute('BEGIN IMMEDIATE')
        try:
            updates = []
            for row in rows:
                proj = row['project_id']
                sfile = base / proj / 'state.json'
                if sfile.is_file():
                    disk_state = read_legacy_project_json(sfile)
                    disk_sha = _sha256_text(format_project_state(disk_state))
                    if disk_sha != row['state_sha256']:
                        raise Reject('STATE_AUTHORITY_MISMATCH', 'disk state.json diverged from DB for %s; export or migrate explicitly before reconcile' % proj)
                new_aid = uuid.uuid4().hex
                conn.execute("UPDATE projects SET activation_id = ?, authority_state = 'active', updated_at = ? WHERE project_id = ?", (new_aid, _now(), proj))
                _insert_audit(conn, proj, int(row['rev']), int(row['rev']), 'reconcile', actor, row['state_sha256'], row['state_sha256'], [])
                updates.append((proj, json.loads(row['state_json']), int(row['rev']), new_aid))
            if pid is None:
                _set_meta(conn, 'db_state', 'active')
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        for (proj, state, rev, new_aid) in updates:
            _materialize_and_mark(conn, base, proj, state, rev, new_aid, 'active')
            reactivated.append({'projectId': proj, 'rev': rev, 'activationId': new_aid})
        return {'reactivated': reactivated, 'count': len(reactivated), 'dbState': _get_meta(conn, 'db_state', 'active')}
    except Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(reconcile)') from exc
    finally:
        conn.close()

def load(pid):
    return db_read_project(pid, ROOT)

def _checkpoint_source(lock):
    """新 checkpoint 只写仓根相对路径；历史绝对路径在读取侧归一。"""
    try:
        return Path(lock).resolve().relative_to(_REPO_ROOT.resolve()).as_posix()
    except (OSError, ValueError) as exc:
        raise Reject('MISSING_INPUT', 'checkpoint lock must be inside the workspace') from exc

def _resolve_source(source, actor=None):
    """把 checkpoint.source 归一到当前仓根：相对路径按当前根解析；旧绝对路径存在则按原位置；
    失效且带合法运行目录锚点时映射当前根，目标存在才采用，否则保留原值交由 handoff 报错。"""
    if not isinstance(source, str) or not source:
        raise Reject('MISSING_EXECUTOR', 'checkpoint source missing')
    path = Path(source)
    parts = source.replace('\\', '/').split('/')
    ends = _legal_ends()
    if '..' in parts or (actor and any((p in ends and p != actor and (parts[i + 1] == 'runtime') for (i, p) in enumerate(parts[:-1])))):
        raise Reject('MISSING_EXECUTOR', 'checkpoint outside the selected platform')
    if not path.is_absolute():
        candidate = (_REPO_ROOT / source).resolve()
        try:
            candidate.relative_to(_REPO_ROOT.resolve())
        except ValueError as exc:
            raise Reject('MISSING_EXECUTOR', 'checkpoint outside the workspace') from exc
        if candidate != _REPO_ROOT / path:
            raise Reject('MISSING_EXECUTOR', 'checkpoint source must not redirect')
        return candidate
    if path.is_file():
        return path
    match = _run_anchor_pattern().search(source.replace('\\', '/'))
    if match:
        candidate = (_REPO_ROOT / match.group(1)).resolve()
        try:
            candidate.relative_to(_REPO_ROOT.resolve())
        except ValueError:
            return path
        if candidate.is_file():
            return candidate
    return path

def init(pid, actor):
    return db_init_project(pid, actor, ROOT)

def collect_artifacts(lock_path, limit=40):
    """从 run 目录收集产物摘要：evidence 下的输出与门禁证据。"""
    run_dir = Path(lock_path).parent
    evidence = run_dir / 'evidence'
    items = []
    if evidence.is_dir():
        for path in sorted(evidence.rglob('*.json')):
            rel = path.relative_to(run_dir).as_posix()
            items.append({'path': rel, 'sha256': sha256_file(path), 'size': path.stat().st_size})
            if len(items) >= limit:
                break
    return items

def _split_ref(ref):
    """run-lock 的 selection / 资源行身份统一为 `kind:id`（#44）。"""
    (kind, _, ident) = str(ref or '').partition(':')
    return (kind, ident)

def _run_lock_summary(body, lock_sha):
    """#44 最小锁行：`{kind, id, sha256}`；摘要只留 `ref=kind:id` 与 `sha256`。"""
    resources = []
    for item in body.get('resources') or []:
        (kind, ident) = (item.get('kind'), item.get('id'))
        ref = '%s:%s' % (kind, ident) if kind and ident else item.get('key')
        resources.append({'ref': ref, 'sha256': item.get('sha256') or item.get('contentManifestSha256')})
    return {'lockSha': lock_sha, 'resources': resources}

def _resource_root(kind, ident, base):
    """按 kind/id 在 base（仓根）下重建资源根；环境类行无法重建时返回 None。

    #44 扁平模型：skill=tool/skills/<id>、pack=tool/packs/<id>、
    workflow/tool/runner/contracts=tool/<id>、agent=agent/<id>、software=software/<id>。
    library / interpreter / environment 等环境类行没有 base 相对根，只能记 unverified。
    """
    if not kind or not ident:
        return None
    base = Path(base)
    tool = base / 'tool'
    if kind == 'skill':
        return tool / 'skills' / ident
    if kind == 'pack':
        return tool / 'packs' / ident
    if kind in ('workflow', 'tool', 'runner', 'contracts'):
        return tool / ident
    if kind == 'agent':
        return base / 'agent' / ident
    if kind == 'software':
        return base / 'software' / ident
    return None

def _pending_handoff(state, run_id):
    for item in state.get('handoffs') or []:
        if not isinstance(item, dict) or not item.get('remaining'):
            continue
        if item.get('from') == run_id or item.get('to') == run_id:
            return True
    return False

def checkpoint(pid, run_id, run_lock, actor, base=None):
    lock = Path(run_lock)
    source = _checkpoint_source(lock)
    _resolve_source(source, actor)
    if not lock.is_file():
        raise Reject('MISSING_INPUT', 'run lock not found: ' + str(lock))
    lock_sha = sha256_file(lock)
    body = json.loads(lock.read_text(encoding='utf-8'))
    (stages, run_status, state_sha) = ([], None, None)
    state_file = lock.parent / 'state.json'
    if state_file.is_file():
        run_state = json.loads(state_file.read_text(encoding='utf-8'))
        stages = [c.get('stageId') for c in run_state.get('completed', []) if isinstance(c, dict)]
        run_status = run_state.get('status')
        state_sha = sha256_file(state_file)
    artifacts = collect_artifacts(lock)
    summary = _run_lock_summary(body, lock_sha)

    def apply(state):
        keep = [c for c in state.get('checkpoints') or [] if c.get('taskId') != run_id]
        if run_status in {'succeeded', 'failed', 'stopped'} and (not _pending_handoff(state, run_id)):
            state['checkpoints'] = keep
            state['rev'] = int(state.get('rev', 0)) + 1
            return {'taskId': run_id, 'dropped': True, 'reason': 'terminal-no-pending-handoff'}
        cp = {'rev': int(state.get('rev', 0)) + 1, 'taskId': run_id, 'lockSha256': lock_sha, 'source': source, 'stages': stages, 'runStatus': run_status, 'stateSha256': state_sha, 'artifacts': artifacts, 'runLockSummary': summary}
        if keep and keep[-1].get('lockSha256') == lock_sha and (keep[-1].get('stateSha256') == state_sha):
            state['checkpoints'] = keep
            return keep[-1]
        state['rev'] = cp['rev']
        state['checkpoints'] = keep + [cp]
        return cp
    return db_mutate_project(pid, actor, apply, op='checkpoint', state_root=ROOT)

def handoff_summary(pid, task=None):
    state = load(pid)
    items = []
    for cp in state.get('checkpoints') or []:
        if task is not None and cp.get('taskId') != task:
            continue
        items.append({'taskId': cp.get('taskId'), 'runStatus': cp.get('runStatus'), 'runLockSummary': cp.get('runLockSummary')})
    return {'project': pid, 'rev': state.get('rev'), 'items': items}

def verify_summary(pid, base=None, task=None):
    """按 kind/id 在 base（仓根）下重建资源根，比较其 SHA256SUMS 哈希。

    环境类行（library / interpreter / environment 等）无法在 base 下重建资源根，
    只记 unverified；不允许把它们当成通过。
    """
    data = handoff_summary(pid, task)
    base = Path(base) if base else _REPO_ROOT
    for item in data['items']:
        summary = item.get('runLockSummary') or {}
        results = []
        for res in summary.get('resources') or []:
            ref = res.get('ref') or res.get('key')
            (kind, ident) = _split_ref(ref)
            expected = res.get('sha256') or res.get('contentManifestSha256')
            root = _resource_root(kind, ident, base)
            (actual, status) = (None, 'unverified')
            if root is not None:
                sums = root / 'SHA256SUMS'
                actual = sha256_file(sums) if sums.is_file() else None
                status = 'match' if actual is not None and actual == expected else 'mismatch'
            results.append({'ref': ref, 'kind': kind, 'id': ident, 'expected': expected, 'actual': actual, 'match': status == 'match', 'status': status})
        has_unverified = any((r['status'] == 'unverified' for r in results))
        has_mismatched = any((r['status'] == 'mismatch' for r in results))
        item['verify'] = {'allMatch': bool(results) and all((r['match'] for r in results)), 'allVerifiedMatch': bool(results) and (not has_mismatched), 'noMismatch': not has_mismatched, 'empty': not results, 'unverified': has_unverified, 'mismatched': has_mismatched, 'resources': results}
    return data

def read(pid, expected=None):
    state = load(pid)
    if expected:
        last = (state['checkpoints'] or [{}])[-1]
        if last.get('lockSha256') != expected:
            raise Reject('INTEGRITY_MISMATCH', 'checkpoint hash differs from expected')
    return state

def commit(pid, expected_rev, actor, unknown=False):

    def apply(state):
        if unknown:
            state['status'] = 'unknown-side-effect'
            raise Reject('UNKNOWN_SIDE_EFFECT', 'business action not replayed; manual confirmation required')
        state['rev'] += 1
        return {'rev': state['rev']}
    return db_mutate_project(pid, actor, apply, op='commit', expected_rev=expected_rev, state_root=ROOT)

def record(pid, actor, payload, expected_rev=None, keep=20):
    """把任意事实（如选版结果）原子写入项目状态，并推进修订。"""

    def apply(state):
        state['rev'] += 1
        entry = {'rev': state['rev'], 'payload': payload}
        state.setdefault('records', []).append(entry)
        if len(state['records']) > keep:
            overflow = state['records'][:-keep]
            arch = state.setdefault('recordsArchive', [])
            arch.extend(overflow)
            state['recordsArchiveCount'] = len(arch)
            state['records'] = state['records'][-keep:]
        return entry
    return db_mutate_project(pid, actor, apply, op='record', expected_rev=expected_rev, state_root=ROOT)

def latest(pid):
    state = load(pid)
    entries = state.get('records') or []
    return (state, entries[-1] if entries else None)

def handoff(pid, from_run, new_run, actor, expected_lock_sha=None):
    """从既有检查点建一条血缘交接记录，算出剩余阶段。"""

    def apply(state):
        cps = [c for c in state['checkpoints'] if c.get('taskId') == from_run]
        if not cps:
            raise Reject('NO_CHECKPOINT', 'no checkpoint for task ' + from_run)
        cp = cps[-1]
        if expected_lock_sha and cp['lockSha256'] != expected_lock_sha:
            raise Reject('VERSION_MISMATCH', 'checkpoint lock differs from the version the second end expects')
        lock = _resolve_source(cp.get('source'), actor)
        if not lock.is_file():
            raise Reject('MISSING_EXECUTOR', 'checkpoint lock missing; executor unavailable')
        if sha256_file(lock) != cp['lockSha256']:
            raise Reject('VERSION_MISMATCH', 'checkpoint lock differs from the recorded bytes')
        run_dir = lock.parent
        plan_path = run_dir / 'plan.json'
        if not plan_path.is_file():
            raise Reject('MISSING_EXECUTOR', 'run plan not found; executor unavailable')
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        planned = [s.get('id') for s in plan.get('stages', []) if isinstance(s, dict)]
        done = cp.get('stages') or []
        remaining = [sid for sid in planned if sid not in done]
        rec = {'from': from_run, 'to': new_run, 'lockSha256': cp['lockSha256'], 'fromRev': cp.get('rev'), 'done': done, 'remaining': remaining, 'executorPresent': True}
        state['rev'] = state['rev'] + 1
        state.setdefault('handoffs', []).append(rec)
        return {'rev': state['rev'], 'handoff': rec}
    return db_mutate_project(pid, actor, apply, op='handoff', state_root=ROOT)

ENVIRONMENT_SCHEMA = 'environmentSnapshot/v1'

def environment(pid):
    """T2: the project environment section (environmentSnapshot/v1) or None."""
    return db_read_project(pid, ROOT).get('environment')

def ensure_environment(pid, pins, contract, actor, mode='pinned', model=None):
    """T2: auto-pin the environment on first open; no-op when already present."""

    def apply(state):
        current = state.get('environment')
        if isinstance(current, dict) and current.get('schema') == ENVIRONMENT_SCHEMA:
            return (current, False)
        env = {'schema': ENVIRONMENT_SCHEMA, 'mode': mode if mode in ('pinned', 'follow-current') else 'pinned', 'pins': [{'id': item['id'], 'version': item['version']} for item in pins], 'profileRef': None, 'contract': contract, 'model': model, 'previous': None, 'domainProfile': None, 'updatedAt': _now(), 'rev': 1}
        state['environment'] = env
        state['rev'] = int(state.get('rev', 0)) + 1
        return (env, True)
    return db_mutate_project(pid, actor, apply, op='ensure_environment', state_root=ROOT)

def upgrade_environment(pid, pins, contract, actor, model=None):
    """T2: replace the environment; the prior snapshot becomes `previous` (at most 2)."""

    def apply(state):
        old = state.get('environment') if isinstance(state.get('environment'), dict) else None
        env = {'schema': ENVIRONMENT_SCHEMA, 'mode': 'pinned', 'pins': [{'id': item['id'], 'version': item['version']} for item in pins], 'profileRef': old.get('profileRef') if old else None, 'contract': contract, 'model': model if model is not None else old.get('model') if old else None, 'previous': old, 'domainProfile': old.get('domainProfile') if old else None, 'updatedAt': _now(), 'rev': (int(old.get('rev', 0)) if old else 0) + 1}
        if isinstance(old, dict):
            old.pop('previous', None)
        state['environment'] = env
        state['rev'] = int(state.get('rev', 0)) + 1
        return env
    return db_mutate_project(pid, actor, apply, op='upgrade_environment', state_root=ROOT)

def rollback_environment(pid, actor):
    """T2: swap current and previous (at most 2 total)."""

    def apply(state):
        env = state.get('environment')
        if not isinstance(env, dict) or not isinstance(env.get('previous'), dict):
            raise Reject('NO_ROLLBACK', 'no previous environment snapshot')
        prev = env['previous']
        current = {key: value for (key, value) in env.items() if key != 'previous'}
        prev['previous'] = current
        prev['rev'] = int(env.get('rev', 0)) + 1
        prev['updatedAt'] = _now()
        state['environment'] = prev
        state['rev'] = int(state.get('rev', 0)) + 1
        return prev
    return db_mutate_project(pid, actor, apply, op='rollback_environment', state_root=ROOT)

def set_profile(pid, profile, allowed, actor, allowed_teams=None):
    """T4/P16: write the thin domainProfile inline; pool membership is enforced."""

    def apply(state):
        if not isinstance(profile, dict):
            raise Reject('PROFILE_INVALID', 'profile must be an object')
        domain = profile.get('domain')
        if not isinstance(domain, dict) or not domain.get('id'):
            raise Reject('PROFILE_INVALID', 'profile.domain.id is required')
        pools = {'teams': allowed if allowed_teams is None else allowed_teams, 'experts': allowed}
        for field in ('teams', 'experts'):
            for item in profile.get(field) or []:
                if item not in pools[field]:
                    raise Reject('SELECTION_OUT_OF_POOL', field + ' contains id outside the menu: ' + str(item))
        env = state.get('environment')
        if not isinstance(env, dict):
            raise Reject('NO_ENVIRONMENT', 'environment snapshot is not initialised')
        env['domainProfile'] = profile
        env['profileRef'] = 'inline'
        env['rev'] = int(env.get('rev', 0)) + 1
        env['updatedAt'] = _now()
        state['rev'] = int(state.get('rev', 0)) + 1
        return env
    return db_mutate_project(pid, actor, apply, op='set_profile', state_root=ROOT)

import sys

def main(argv):
    cmd = argv[1]
    try:
        if cmd == 'init':
            out = init(argv[2], argv[3])
        elif cmd == 'checkpoint':
            out = checkpoint(argv[2], argv[3], argv[4], argv[5])
        elif cmd == 'read':
            out = read(argv[2], argv[3] if len(argv) > 3 else None)
        elif cmd == 'commit':
            out = commit(argv[2], int(argv[3]), argv[4], len(argv) > 5 and argv[5] == 'unknown')
        elif cmd == 'handoff':
            out = handoff(argv[2], argv[3], argv[4], argv[5], argv[6] if len(argv) > 6 else None)
        else:
            raise Reject('INVALID_REQUEST', 'unknown command ' + cmd)
        print(json.dumps({'ok': True, 'cmd': cmd, 'result': out}, ensure_ascii=False, sort_keys=True))
        return 0
    except Reject as exc:
        print(json.dumps({'ok': False, 'cmd': cmd, 'code': exc.code, 'message': exc.message}, ensure_ascii=False, sort_keys=True))
        return 2

if __name__ == '__main__':
    sys.exit(main(sys.argv))
