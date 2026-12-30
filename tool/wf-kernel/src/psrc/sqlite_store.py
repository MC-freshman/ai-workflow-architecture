# -*- coding: utf-8 -*-
"""SQLite project-state store (Map 103 PB.1, Python 3.9.13 / SQLite 3.37.2 compatible).

Strictly avoids ->/->> JSON operators. Uses single connection factory with isolation_level=None,
explicit BEGIN IMMEDIATE, connection-level PRAGMA reset/assertions, fail-closed WAL verification,
synchronous state.json materialization (indent=1, sort_keys=True, no trailing newline),
metadata-only project_rev_audit, and activation_id/authority_state columns on projects.
"""

import hashlib
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from . import core
from . import io_lock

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
    base = Path(state_root) if state_root is not None else core.ROOT
    return base / DB_FILENAME


def authority_path(pid, state_root=None):
    core._validate_pid(pid)
    base = Path(state_root) if state_root is not None else core.ROOT
    return base / pid / AUTHORITY_FILENAME


def _map_sqlite_error(exc, context='projects.db'):
    msg = str(exc).lower()
    if 'locked' in msg or 'busy' in msg:
        return core.Reject('LOCK_BUSY', '%s is busy: %s' % (context, exc))
    return core.Reject('PERSISTENCE_ERROR', '%s error: %s' % (context, exc))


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
            raise core.Reject('PERSISTENCE_ERROR', 'projects.db not found: ' + str(path))
        try:
            conn = sqlite3.connect(_sqlite_ro_uri(path), timeout=5.0, isolation_level=None, uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA busy_timeout = 5000')
            conn.execute('PRAGMA foreign_keys = ON')
            return conn
        except sqlite3.Error as exc:
            raise _map_sqlite_error(exc, 'projects.db(ro)') from exc

    if not create and not path.is_file():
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
            raise core.Reject('PERSISTENCE_ERROR', 'failed to enable foreign_keys on projects.db')
        conn.execute('PRAGMA synchronous = FULL')
        sync = conn.execute('PRAGMA synchronous').fetchone()[0]
        if int(sync) != 2:
            raise core.Reject('PERSISTENCE_ERROR', 'failed to assert synchronous=FULL(2) on projects.db')
        jm = str(conn.execute('PRAGMA journal_mode = WAL').fetchone()[0]).lower()
        if jm != 'wal':
            raise core.Reject('PERSISTENCE_ERROR', 'WAL journal_mode required on projects.db, got: ' + jm)
        _ensure_schema(conn)
        return conn
    except core.Reject:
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
        conn.execute(
            'CREATE TABLE IF NOT EXISTS meta ('
            ' key TEXT PRIMARY KEY,'
            ' value TEXT NOT NULL'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS projects ('
            ' project_id TEXT PRIMARY KEY,'
            ' state_json TEXT NOT NULL,'
            ' state_sha256 TEXT NOT NULL,'
            ' rev INTEGER NOT NULL,'
            ' activation_id TEXT NOT NULL,'
            ' authority_state TEXT NOT NULL,'
            ' materialized_rev INTEGER NOT NULL DEFAULT -1,'
            ' updated_at TEXT NOT NULL'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS project_rev_audit ('
            ' id INTEGER PRIMARY KEY AUTOINCREMENT,'
            ' project_id TEXT NOT NULL,'
            ' rev INTEGER NOT NULL,'
            ' prev_rev INTEGER,'
            ' op TEXT NOT NULL,'
            ' actor TEXT NOT NULL,'
            ' prev_sha256 TEXT,'
            ' new_sha256 TEXT NOT NULL,'
            ' changed_keys_json TEXT NOT NULL,'
            ' created_at TEXT NOT NULL,'
            ' FOREIGN KEY(project_id) REFERENCES projects(project_id)'
            ')'
        )
        defaults = {
            'schema_version': DB_SCHEMA_VERSION,
            'role': AUTHORITY_OWNER,
            'owner_end': 'shared',
            'db_state': 'active',
            'created_at': core._now(),
        }
        for key, value in defaults.items():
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
    conn.execute(
        'INSERT INTO meta(key, value) VALUES (?, ?) '
        'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
        (key, str(value)),
    )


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
                raise core.Reject('STATE_AUTHORITY_MISMATCH', 'authority marker busy/unreadable for ' + pid)
            time.sleep(0.01 * (attempt + 1))
        except OSError as exc:
            raise core.Reject('STATE_AUTHORITY_MISMATCH', 'corrupt authority marker for %s: %s' % (pid, exc))
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise core.Reject('STATE_AUTHORITY_MISMATCH', 'corrupt authority marker for %s: %s' % (pid, exc))
    if not isinstance(doc, dict):
        raise core.Reject('STATE_AUTHORITY_MISMATCH', 'authority marker must be a JSON object for ' + pid)
    return doc


def _write_marker(pid, activation_id, authority_state, state_root=None):
    path = authority_path(pid, state_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        'schema': AUTHORITY_SCHEMA,
        'authority': 'sqlite',
        'owner': AUTHORITY_OWNER,
        'db': DB_FILENAME,
        'activationId': activation_id,
        'state': authority_state,
    }
    body = json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    encoded = body.encode('utf-8')
    if path.is_file():
        try:
            if path.read_bytes() == encoded:
                return
        except OSError:
            pass
    io_lock.atomic_write(path, encoded)


def _check_authority(conn, pid, row, state_root=None, require_active=True, allow_missing_marker_on_create=False):
    """Enforce the 4-combination authority matrix between DB meta/row and .state-authority.json."""
    db_state = _get_meta(conn, 'db_state', 'active')
    marker = _read_marker(pid, state_root)
    if require_active and db_state == 'sealed':
        raise core.Reject('STATE_REACTIVATION_REQUIRED', 'projects.db is sealed; run state-reconcile before writing')
    if row is None:
        if marker is not None:
            raise core.Reject('STATE_AUTHORITY_MISMATCH', 'authority marker exists without DB row for ' + pid)
        return
    if marker is None:
        if not allow_missing_marker_on_create:
            raise core.Reject('STATE_AUTHORITY_MISMATCH', 'DB row exists without authority marker for ' + pid)
    else:
        if (marker.get('schema') != AUTHORITY_SCHEMA
                or marker.get('authority') != 'sqlite'
                or marker.get('owner') != AUTHORITY_OWNER
                or marker.get('db') != DB_FILENAME
                or marker.get('activationId') != row['activation_id']):
            raise core.Reject('STATE_AUTHORITY_MISMATCH', 'authority marker mismatch for project ' + pid)
    if require_active:
        if row['authority_state'] == 'sealed' or (marker is not None and marker.get('state') == 'sealed'):
            raise core.Reject('STATE_REACTIVATION_REQUIRED', 'project %s is sealed; run state-reconcile first' % pid)
        if row['authority_state'] != 'active' or (marker is not None and marker.get('state') != 'active'):
            raise core.Reject('STATE_AUTHORITY_MISMATCH', 'unexpected authority_state for project ' + pid)


def _changed_keys(before, after):
    if before is None:
        return sorted(after.keys())
    return sorted(k for k in (set(before.keys()) | set(after.keys())) if before.get(k) != after.get(k))


def _insert_audit(conn, pid, rev, prev_rev, op, actor, prev_sha, new_sha, changed_keys):
    conn.execute(
        'INSERT INTO project_rev_audit('
        ' project_id, rev, prev_rev, op, actor, prev_sha256, new_sha256, changed_keys_json, created_at'
        ') VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (pid, rev, prev_rev, op, actor, prev_sha, new_sha, json.dumps(changed_keys, ensure_ascii=False), core._now()),
    )


def _materialize_and_mark(conn, state_root, pid, state, rev, activation_id, authority_state):
    """Synchronously materialize state.json + marker monotonically, then advance materialized_rev."""
    base = Path(state_root) if state_root is not None else core.ROOT
    pdir = base / pid
    pdir.mkdir(parents=True, exist_ok=True)
    conn.execute('BEGIN IMMEDIATE')
    try:
        cur = conn.execute(
            'SELECT state_json, rev, activation_id, authority_state FROM projects WHERE project_id = ?',
            (pid,),
        ).fetchone()
        if cur is None:
            conn.execute('COMMIT')
            return
        cur_rev = int(cur['rev'])
        if cur_rev < rev:
            # Should not happen; skip advancing watermark for mismatched revision.
            conn.execute('COMMIT')
            return
        # Always materialize the latest authoritative DB row so slower threads never regress state.json.
        latest_state = json.loads(cur['state_json']) if cur_rev > rev else state
        latest_body = cur['state_json'] if cur_rev > rev else format_project_state(state)
        latest_aid = cur['activation_id']
        latest_auth = authority_state if (cur_rev == rev and authority_state == 'sealed') else cur['authority_state']
        io_lock.atomic_write(pdir / 'state.json', latest_body)
        _write_marker(pid, latest_aid, latest_auth, base)
        conn.execute(
            'UPDATE projects SET materialized_rev = ? WHERE project_id = ? AND rev = ?',
            (cur_rev, pid, cur_rev),
        )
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
        raise core.Reject('UNKNOWN_PROJECT', 'no legacy state at ' + str(p))
    try:
        raw = p.read_text(encoding='utf-8')
        state = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise core.Reject('INVALID_STATE', 'legacy project state is not valid JSON: ' + str(exc))
    if not isinstance(state, dict):
        raise core.Reject('INVALID_STATE', 'legacy project state is not a JSON object')
    return state


def db_read_project(pid, state_root=None):
    """Read authoritative project state from projects.db; falls back read-only to unmigrated legacy JSON."""
    core._validate_pid(pid)
    base = Path(state_root) if state_root is not None else core.ROOT
    path = db_path(base)
    if path.is_file():
        conn = open_projects_db(base, create=False, readonly=True)
        try:
            row = conn.execute(
                'SELECT state_json, rev, activation_id, authority_state FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchone()
            if row is not None:
                try:
                    state = json.loads(row['state_json'])
                except ValueError as exc:
                    raise core.Reject('INVALID_STATE', 'DB state JSON corrupt for %s: %s' % (pid, exc))
                if not isinstance(state, dict):
                    raise core.Reject('INVALID_STATE', 'DB state is not a JSON object for ' + pid)
                return state
        except sqlite3.Error as exc:
            raise _map_sqlite_error(exc, 'projects.db(read)') from exc
        finally:
            conn.close()
    legacy = base / pid / 'state.json'
    if legacy.is_file():
        return read_legacy_project_json(legacy)
    raise core.Reject('UNKNOWN_PROJECT', 'no state for project ' + pid)


def db_init_project(pid, actor, state_root=None):
    """Initialize a new project inside projects.db and materialize state.json + authority marker."""
    core._validate_pid(pid)
    if actor not in core._legal_ends():
        raise core.Reject('ROSTER_INVALID', 'actor ' + str(actor) + ' is not a registered end')
    base = Path(state_root) if state_root is not None else core.ROOT
    legacy_file = base / pid / 'state.json'
    conn = open_projects_db(base, create=True, readonly=False)
    try:
        activation_id = uuid.uuid4().hex
        state = {
            'schema': 'project-state/v0.1',
            'projectId': pid,
            'rev': 0,
            'owner': actor,
            'owners': [actor],
            'roster': [],
            'status': 'active',
            'checkpoints': [],
        }
        body = format_project_state(state)
        new_sha = _sha256_text(body)
        conn.execute('BEGIN IMMEDIATE')
        try:
            existing = conn.execute(
                'SELECT project_id, activation_id, authority_state FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchone()
            _check_authority(conn, pid, existing, base, require_active=True, allow_missing_marker_on_create=True)
            if existing is not None or legacy_file.is_file():
                raise core.Reject('PROJECT_EXISTS', 'project ' + pid + ' already initialised')
            conn.execute(
                'INSERT INTO projects('
                ' project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev, updated_at'
                ') VALUES (?, ?, ?, ?, ?, ?, -1, ?)',
                (pid, body, new_sha, 0, activation_id, 'active', core._now()),
            )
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
    except core.Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(init)') from exc
    finally:
        conn.close()


def db_mutate_project(pid, actor, fn, op='mutate', expected_rev=None, state_root=None):
    """Run read-modify-write inside BEGIN IMMEDIATE; materialize state.json synchronously before returning."""
    core._validate_pid(pid)
    base = Path(state_root) if state_root is not None else core.ROOT
    conn = open_projects_db(base, create=True, readonly=False)
    pending_exc = None
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            row = conn.execute(
                'SELECT state_json, state_sha256, rev, activation_id, authority_state FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchone()
            _check_authority(conn, pid, row, base, require_active=True)
            if row is None:
                legacy = base / pid / 'state.json'
                if legacy.is_file():
                    raise core.Reject('STATE_AUTHORITY_MISMATCH', 'project %s is unmigrated legacy JSON; run state-migrate-project' % pid)
                raise core.Reject('UNKNOWN_PROJECT', 'no state for project ' + pid)
            before = json.loads(row['state_json'])
            state = json.loads(row['state_json'])
            core._check_actor(state, actor)
            if expected_rev is not None and state['rev'] != expected_rev:
                raise core.Reject('STALE_REVISION', 'state rev %d, caller expected %d' % (state['rev'], expected_rev))
            try:
                result = fn(state)
            except core.Reject as r_exc:
                # commit.unknown persists status='unknown-side-effect' BEFORE raising UNKNOWN_SIDE_EFFECT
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
            conn.execute(
                'UPDATE projects SET state_json = ?, state_sha256 = ?, rev = ?, updated_at = ? WHERE project_id = ?',
                (body, new_sha, new_rev, core._now(), pid),
            )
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
    except core.Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(' + op + ')') from exc
    finally:
        conn.close()


def db_migrate_project(pid, actor='shared', state_root=None):
    """Migrate a legacy <pid>/state.json into projects.db (refuses live commit.lock, lossless round-trip)."""
    core._validate_pid(pid)
    base = Path(state_root) if state_root is not None else core.ROOT
    legacy_path = base / pid / 'state.json'
    lock_file = base / pid / 'commit.lock'
    if lock_file.is_file():
        try:
            raw_pid = lock_file.read_text(encoding='ascii').strip()
            holder = int(raw_pid) if raw_pid.isdigit() else 0
        except OSError:
            holder = 0
        if holder > 0 and io_lock._pid_alive(holder):
            raise core.Reject('LOCK_BUSY', 'live commit.lock held by PID %d for %s' % (holder, pid))
    state = read_legacy_project_json(legacy_path)
    legacy_raw = legacy_path.read_bytes()
    body = format_project_state(state)
    new_sha = _sha256_text(body)
    rev = int(state.get('rev', 0))
    conn = open_projects_db(base, create=True, readonly=False)
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            existing = conn.execute(
                'SELECT project_id, state_sha256, activation_id, authority_state FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchone()
            if existing is not None:
                if existing['state_sha256'] == new_sha:
                    conn.execute('COMMIT')
                    _write_marker(pid, existing['activation_id'], existing['authority_state'], base)
                    return {'projectId': pid, 'migrated': False, 'reason': 'already-migrated', 'rev': rev, 'sha256': new_sha}
                raise core.Reject('PROJECT_EXISTS', 'project %s already exists in DB with different state' % pid)
            activation_id = uuid.uuid4().hex
            conn.execute(
                'INSERT INTO projects('
                ' project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev, updated_at'
                ') VALUES (?, ?, ?, ?, ?, ?, -1, ?)',
                (pid, body, new_sha, rev, activation_id, 'active', core._now()),
            )
            _insert_audit(conn, pid, rev, None, 'migrate', actor, None, new_sha, _changed_keys(None, state))
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        # Preserve original state.json bytes if already canonical; otherwise materialize exact canonical bytes
        if legacy_raw != body.encode('utf-8'):
            io_lock.atomic_write(legacy_path, body)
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
        return {
            'projectId': pid,
            'migrated': True,
            'rev': rev,
            'sha256': new_sha,
            'activationId': activation_id,
            'legacyBytesCanonical': legacy_raw == body.encode('utf-8'),
        }
    except core.Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(migrate)') from exc
    finally:
        conn.close()


def db_export_projects(state_root=None, pid=None, export_all=False, seal=False):
    """Export authoritative JSON snapshots from projects.db; optionally seal DB/rows."""
    base = Path(state_root) if state_root is not None else core.ROOT
    conn = open_projects_db(base, create=False, readonly=False)
    if conn is None:
        raise core.Reject('PERSISTENCE_ERROR', 'projects.db not found at ' + str(db_path(base)))
    try:
        if pid is not None:
            core._validate_pid(pid)
            rows = conn.execute(
                'SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchall()
        elif export_all:
            rows = conn.execute(
                'SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state FROM projects ORDER BY project_id'
            ).fetchall()
        else:
            raise core.Reject('INVALID_REQUEST', 'state-export requires --project or --all')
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
    except core.Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(export)') from exc
    finally:
        conn.close()


def db_repair_projects(state_root=None, pid=None):
    """Re-materialize any projects whose materialized_rev < rev or whose state.json/marker drifted."""
    base = Path(state_root) if state_root is not None else core.ROOT
    conn = open_projects_db(base, create=False, readonly=False)
    if conn is None:
        raise core.Reject('PERSISTENCE_ERROR', 'projects.db not found at ' + str(db_path(base)))
    try:
        if pid is not None:
            core._validate_pid(pid)
            rows = conn.execute(
                'SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev '
                'FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state, materialized_rev '
                'FROM projects ORDER BY project_id'
            ).fetchall()
        repaired = []
        for row in rows:
            proj = row['project_id']
            sfile = base / proj / 'state.json'
            mfile = authority_path(proj, base)
            disk_ok = False
            if sfile.is_file() and mfile.is_file():
                disk_sha = io_lock.sha256_file(sfile)
                disk_ok = (disk_sha == row['state_sha256']) and (int(row['materialized_rev']) == int(row['rev']))
            if not disk_ok:
                state = json.loads(row['state_json'])
                _materialize_and_mark(conn, base, proj, state, int(row['rev']), row['activation_id'], row['authority_state'])
                repaired.append({'projectId': proj, 'rev': int(row['rev']), 'sha256': row['state_sha256']})
        return {'repaired': repaired, 'count': len(repaired)}
    except core.Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(repair)') from exc
    finally:
        conn.close()


def db_reconcile_projects(state_root=None, pid=None, actor='shared'):
    """Sole lawful reactivation entry from sealed -> active. Mints fresh activation_id."""
    base = Path(state_root) if state_root is not None else core.ROOT
    conn = open_projects_db(base, create=False, readonly=False)
    if conn is None:
        raise core.Reject('PERSISTENCE_ERROR', 'projects.db not found at ' + str(db_path(base)))
    try:
        if pid is not None:
            core._validate_pid(pid)
            rows = conn.execute(
                'SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state '
                'FROM projects WHERE project_id = ?',
                (pid,),
            ).fetchall()
            if not rows:
                raise core.Reject('UNKNOWN_PROJECT', 'no DB row for project ' + pid)
        else:
            rows = conn.execute(
                'SELECT project_id, state_json, state_sha256, rev, activation_id, authority_state '
                'FROM projects ORDER BY project_id'
            ).fetchall()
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
                        raise core.Reject(
                            'STATE_AUTHORITY_MISMATCH',
                            'disk state.json diverged from DB for %s; export or migrate explicitly before reconcile' % proj,
                        )
                new_aid = uuid.uuid4().hex
                conn.execute(
                    "UPDATE projects SET activation_id = ?, authority_state = 'active', updated_at = ? WHERE project_id = ?",
                    (new_aid, core._now(), proj),
                )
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
        for proj, state, rev, new_aid in updates:
            _materialize_and_mark(conn, base, proj, state, rev, new_aid, 'active')
            reactivated.append({'projectId': proj, 'rev': rev, 'activationId': new_aid})
        return {'reactivated': reactivated, 'count': len(reactivated), 'dbState': _get_meta(conn, 'db_state', 'active')}
    except core.Reject:
        raise
    except sqlite3.Error as exc:
        raise _map_sqlite_error(exc, 'projects.db(reconcile)') from exc
    finally:
        conn.close()
