# -*- coding: utf-8 -*-
"""SQLite platform ledger store for wf-runner (Map 103 PB.2a, Python 3.9.13 / SQLite 3.37.2).

Stores platform.db at <effective runs_root parent>/state/platform.db (never inside runs_root).
Strictly avoids SQLite JSON path operators for 3.37.2 compat. Enforces WAL fail-closed,
isolation_level=None + explicit BEGIN IMMEDIATE, connection-level PRAGMA resets, owner_end
containment checks, exact 13-field event JSON (commit_id column only), controlled receipt
UPSERT, PID+holder_start_time executor leases with epoch fencing, and synchronous snapshot
materialization (no pending-commit.json or commits/*.json written on new commits).
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid
from urllib.parse import quote

from runtime_core import Rejected, Store, relative_path, unlinked, write_bytes

PLATFORM_DB_FILENAME = 'platform.db'
PLATFORM_DB_SCHEMA = 'ai-platform-db/v2'
PLATFORM_DB_LEGACY_SCHEMA = 'ai-platform-db/v1'
RUN_AUTHORITY_SCHEMA = 'ai-state-authority/v1'
RUN_AUTHORITY_FILE = '.state-authority.json'
DEFAULT_LEASE_TTL_SECONDS = 60
NEW_V13_EVENT_TYPES = frozenset({
    'interrupt-raised', 'interrupt-resumed',
    'superstep-started', 'superstep-completed',
    'children-scheduled', 'children-settled',
})


def derive_platform_db_path(runs_root):
    rroot = Path(runs_root).resolve()
    return rroot.parent / 'state' / PLATFORM_DB_FILENAME


def _map_db_error(exc, ctx='platform.db'):
    msg = str(exc).lower()
    if 'locked' in msg or 'busy' in msg:
        return Rejected('REVISION_CONFLICT', '%s busy: %s' % (ctx, exc))
    return Rejected('PERSISTENCE_ERROR', '%s error: %s' % (ctx, exc))


def _ro_uri(path):
    posix = path.resolve().as_posix()
    enc = quote(posix, safe='/:')
    if not enc.startswith('/'):
        enc = '/' + enc
    return 'file:' + enc + '?mode=ro'


def _iso_utc(dt=None):
    return (dt or datetime.now(timezone.utc)).isoformat()


def probe_pid_alive(pid):
    """Read-only host PID probe; returns True, False, or None (unknown -> fail-closed)."""
    if pid is None:
        return None
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return False
    if os.name == 'nt':
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(4096, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259
        except Exception:
            return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None


def get_process_start_time(pid):
    """Return stable OS process creation-time string, or None if unavailable."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if os.name == 'nt':
        try:
            import ctypes
            from ctypes import wintypes

            class FILETIME(ctypes.Structure):
                _fields_ = [('dwLowDateTime', wintypes.DWORD), ('dwHighDateTime', wintypes.DWORD)]

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(4096, False, pid)
            if not handle:
                return None
            try:
                ct, et, kt, ut = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                ok = kernel32.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut))
                if not ok:
                    return None
                val = (int(ct.dwHighDateTime) << 32) | int(ct.dwLowDateTime)
                return str(val)
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    stat_path = Path('/proc') / str(pid) / 'stat'
    try:
        raw = stat_path.read_text(encoding='ascii')
        after = raw.rsplit(')', 1)[1].split()
        return after[19]
    except Exception:
        return None


def _check_containment(db_file, runs_root, platform_root):
    rroot = Path(runs_root).resolve()
    dbf = db_file.resolve()
    inside_runs = False
    try:
        dbf.relative_to(rroot)
        inside_runs = True
    except ValueError:
        inside_runs = False
    if inside_runs:
        raise Rejected('UNAUTHORIZED', 'PLATFORM_BOUNDARY: platform.db must not reside inside runs_root')
    if platform_root is not None:
        proot = Path(platform_root).resolve()
        try:
            dbf.relative_to(proot)
        except ValueError as exc:
            raise Rejected('UNAUTHORIZED', 'PLATFORM_BOUNDARY: platform.db escapes platformRoot') from exc


def _ensure_platform_schema(conn, owner_end):
    conn.execute('BEGIN IMMEDIATE')
    try:
        conn.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        conn.execute(
            'CREATE TABLE IF NOT EXISTS events ('
            ' run_id TEXT NOT NULL,'
            ' sequence INTEGER NOT NULL,'
            ' commit_id TEXT NOT NULL,'
            ' event_json TEXT NOT NULL,'
            ' event_sha256 TEXT NOT NULL,'
            ' PRIMARY KEY(run_id, sequence)'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS run_state ('
            ' run_id TEXT PRIMARY KEY,'
            ' state_json TEXT NOT NULL,'
            ' state_sha256 TEXT NOT NULL,'
            ' state_rev INTEGER NOT NULL,'
            ' last_seq INTEGER NOT NULL,'
            ' activation_id TEXT NOT NULL,'
            ' authority_state TEXT NOT NULL,'
            ' materialized_rev INTEGER NOT NULL DEFAULT -1,'
            ' updated_at TEXT NOT NULL'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS receipts ('
            ' run_id TEXT NOT NULL,'
            ' idempotency_hash TEXT NOT NULL,'
            ' request_sha256 TEXT NOT NULL,'
            ' receipt_path TEXT NOT NULL,'
            ' receipt_json TEXT NOT NULL,'
            ' updated_at TEXT NOT NULL,'
            ' PRIMARY KEY(run_id, idempotency_hash)'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS commits ('
            ' commit_id TEXT PRIMARY KEY,'
            ' run_id TEXT NOT NULL,'
            ' prev_rev INTEGER,'
            ' new_rev INTEGER NOT NULL,'
            ' event_count INTEGER NOT NULL,'
            ' receipt_hash TEXT,'
            ' created_at TEXT NOT NULL'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS leases ('
            ' run_id TEXT NOT NULL,'
            ' kind TEXT NOT NULL,'
            ' holder_end TEXT NOT NULL,'
            ' holder_pid INTEGER NOT NULL,'
            ' holder_start_time TEXT,'
            ' holder_token TEXT NOT NULL,'
            ' epoch INTEGER NOT NULL,'
            ' acquired_at TEXT NOT NULL,'
            ' heartbeat_at TEXT NOT NULL,'
            ' expires_at TEXT NOT NULL,'
            ' PRIMARY KEY(run_id, kind)'
            ')'
        )
        # #146 §三: v2 incremental tables (channel_values, interrupts, run_children) + leases 2 cols
        conn.execute(
            'CREATE TABLE IF NOT EXISTS channel_values ('
            ' run_id TEXT NOT NULL,'
            ' channel TEXT NOT NULL,'
            ' superstep INTEGER NOT NULL,'
            ' value_json TEXT,'
            ' value_path TEXT,'
            ' value_sha256 TEXT NOT NULL,'
            ' value_size INTEGER NOT NULL CHECK (value_size >= 0),'
            ' updated_at TEXT NOT NULL,'
            ' PRIMARY KEY(run_id, channel),'
            ' CHECK ((value_json IS NULL) <> (value_path IS NULL))'
            ')'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS interrupts ('
            ' run_id TEXT NOT NULL,'
            ' interrupt_id TEXT NOT NULL,'
            ' node_id TEXT NOT NULL,'
            ' superstep INTEGER NOT NULL CHECK (superstep >= 0),'
            " status TEXT NOT NULL CHECK (status IN ('raised','resumed','cancelled')),"
            ' decision_path TEXT,'
            ' decision_sha256 TEXT,'
            ' decision_size INTEGER,'
            ' actor TEXT,'
            ' raised_event_seq INTEGER NOT NULL,'
            ' raised_at TEXT NOT NULL,'
            ' resumed_event_seq INTEGER,'
            ' resumed_at TEXT,'
            ' cancelled_event_seq INTEGER,'
            ' cancelled_at TEXT,'
            ' PRIMARY KEY(run_id, interrupt_id),'
            " CHECK ((status != 'raised') OR (decision_path IS NULL AND decision_sha256 IS NULL AND decision_size IS NULL AND actor IS NULL AND resumed_event_seq IS NULL AND resumed_at IS NULL AND cancelled_event_seq IS NULL AND cancelled_at IS NULL)),"
            " CHECK ((status != 'resumed') OR (decision_path IS NOT NULL AND decision_sha256 IS NOT NULL AND decision_size IS NOT NULL AND actor IS NOT NULL AND resumed_event_seq IS NOT NULL AND resumed_at IS NOT NULL AND cancelled_event_seq IS NULL AND cancelled_at IS NULL)),"
            " CHECK ((status != 'cancelled') OR (cancelled_event_seq IS NOT NULL AND cancelled_at IS NOT NULL AND decision_path IS NULL AND decision_sha256 IS NULL AND decision_size IS NULL AND actor IS NULL AND resumed_event_seq IS NULL AND resumed_at IS NULL))"
            ')'
        )
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_interrupts_one_raised ON interrupts(run_id) WHERE status='raised'")
        conn.execute(
            'CREATE TABLE IF NOT EXISTS run_children ('
            ' parent_run_id TEXT NOT NULL,'
            ' child_run_id TEXT NOT NULL,'
            ' node_id TEXT NOT NULL,'
            ' branch_index INTEGER NOT NULL CHECK (branch_index >= 0),'
            ' superstep INTEGER NOT NULL,'
            ' child_lock_sha256 TEXT NOT NULL,'
            ' created_at TEXT NOT NULL,'
            ' child_platform TEXT NOT NULL,'
            ' receipt_path TEXT,'
            ' receipt_sha256 TEXT,'
            ' receipt_size INTEGER,'
            ' PRIMARY KEY(parent_run_id, child_run_id),'
            ' UNIQUE(child_run_id),'
            ' UNIQUE(parent_run_id, node_id, superstep, branch_index),'
            ' CHECK ((receipt_path IS NULL AND receipt_sha256 IS NULL AND receipt_size IS NULL) OR (receipt_path IS NOT NULL AND receipt_sha256 IS NOT NULL AND receipt_size IS NOT NULL)),'
            ' CHECK (receipt_size IS NULL OR receipt_size >= 0)'
            ')'
        )
        conn.execute('CREATE INDEX IF NOT EXISTS idx_run_children_parent_step ON run_children(parent_run_id, superstep)')
        lease_cols = {str(r[1]) for r in conn.execute('PRAGMA table_info(leases)').fetchall()}
        if 'client' not in lease_cols:
            conn.execute('ALTER TABLE leases ADD COLUMN client TEXT')
        if 'claim_session_id' not in lease_cols:
            conn.execute('ALTER TABLE leases ADD COLUMN claim_session_id TEXT')
        if 'timeout_seconds' not in lease_cols:
            conn.execute('ALTER TABLE leases ADD COLUMN timeout_seconds INTEGER')

        sv_row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if sv_row is not None:
            cur_sv = str(sv_row[0])
            if cur_sv == PLATFORM_DB_LEGACY_SCHEMA:
                conn.execute(
                    "UPDATE meta SET value = ? WHERE key = 'schema_version' AND value = ?",
                    (PLATFORM_DB_SCHEMA, PLATFORM_DB_LEGACY_SCHEMA),
                )
            elif cur_sv != PLATFORM_DB_SCHEMA:
                raise Rejected('VERSION_CONFLICT', 'Unsupported platform.db schema_version: ' + cur_sv, retryable=False)

        defaults = {
            'schema_version': PLATFORM_DB_SCHEMA,
            'owner_end': str(owner_end),
            'db_state': 'active',
            'created_at': _iso_utc(),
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


def _verify_owner(conn, owner_end):
    row = conn.execute("SELECT value FROM meta WHERE key = 'owner_end'").fetchone()
    if row is None or str(row[0]) != str(owner_end):
        raise Rejected('UNAUTHORIZED', 'PLATFORM_BOUNDARY: platform.db owner mismatch')


def open_platform_db(runs_root, owner_end, platform_root=None, create=True, readonly=False):
    """Single connection factory for platform.db (PRAGMA reset + WAL assert + owner_end check)."""
    path = derive_platform_db_path(runs_root)
    _check_containment(path, runs_root, platform_root)
    if readonly:
        if not path.is_file():
            return None
        conn = None
        try:
            conn = sqlite3.connect(_ro_uri(path), timeout=5.0, isolation_level=None, uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA busy_timeout = 5000')
            conn.execute('PRAGMA foreign_keys = ON')
            _verify_owner(conn, owner_end)
            return conn
        except Rejected:
            if conn is not None:
                conn.close()
            raise
        except sqlite3.Error as exc:
            if conn is not None:
                conn.close()
            raise _map_db_error(exc, 'platform.db(ro)') from exc

    if not create and not path.is_file():
        return None
    # #146 §三.1: verify owner_end and schema_version BEFORE setting WAL or running any DDL
    # so foreign-owner / unsupported-version opens leave the DB file 100% byte-identical.
    if path.is_file():
        pre_conn = None
        try:
            pre_conn = sqlite3.connect(_ro_uri(path), timeout=5.0, isolation_level=None, uri=True)
            meta_row = pre_conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            has_meta = (meta_row is not None and meta_row[0] == 'meta')
            if has_meta:
                _verify_owner(pre_conn, owner_end)
                sv_row = pre_conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
                if sv_row is not None and str(sv_row[0]) not in (PLATFORM_DB_LEGACY_SCHEMA, PLATFORM_DB_SCHEMA):
                    raise Rejected('VERSION_CONFLICT', 'Unsupported platform.db schema_version: ' + str(sv_row[0]), retryable=False)
        except Rejected:
            raise
        except sqlite3.Error:
            pass
        finally:
            if pre_conn is not None:
                try:
                    pre_conn.close()
                except sqlite3.Error:
                    pass
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = None
    try:
        conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA busy_timeout = 5000')
        conn.execute('PRAGMA foreign_keys = ON')
        if int(conn.execute('PRAGMA foreign_keys').fetchone()[0]) != 1:
            raise Rejected('PERSISTENCE_ERROR', 'failed to enable foreign_keys on platform.db')
        conn.execute('PRAGMA synchronous = FULL')
        if int(conn.execute('PRAGMA synchronous').fetchone()[0]) != 2:
            raise Rejected('PERSISTENCE_ERROR', 'failed to assert synchronous=FULL(2) on platform.db')
        jm = str(conn.execute('PRAGMA journal_mode = WAL').fetchone()[0]).lower()
        if jm != 'wal':
            raise Rejected('PERSISTENCE_ERROR', 'WAL journal_mode required on platform.db, got: ' + jm)
        has_meta_rw = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone() is not None
        if has_meta_rw:
            _verify_owner(conn, owner_end)
        _ensure_platform_schema(conn, owner_end)
        _verify_owner(conn, owner_end)
        return conn
    except Rejected:
        if conn is not None:
            conn.close()
        raise
    except sqlite3.Error as exc:
        if conn is not None:
            conn.close()
        raise _map_db_error(exc, 'platform.db') from exc


def _get_meta(conn, key, default=None):
    row = conn.execute('SELECT value FROM meta WHERE key = ?', (key,)).fetchone()
    return str(row[0]) if row is not None else default


def _set_meta(conn, key, value):
    conn.execute(
        'INSERT INTO meta(key, value) VALUES (?, ?) '
        'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
        (key, str(value)),
    )


def read_legacy_run_json(path):
    """Standalone minimal read-only parser for unmigrated legacy run JSON (zero writes, no lock)."""
    p = Path(path)
    if not p.is_file():
        raise Rejected('INVALID_REQUEST', 'legacy run file missing: ' + str(p.name))
    try:
        doc = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise Rejected('INVALID_REQUEST', 'legacy run JSON unreadable: ' + str(exc)) from exc
    if not isinstance(doc, dict):
        raise Rejected('INVALID_REQUEST', 'legacy run JSON must be an object')
    return doc


def _write_run_marker_if_changed(run_dir, owner_end, activation_id, authority_state):
    marker_path = run_dir / RUN_AUTHORITY_FILE
    doc = {
        'schema': RUN_AUTHORITY_SCHEMA,
        'authority': 'sqlite',
        'owner': str(owner_end),
        'db': PLATFORM_DB_FILENAME,
        'activationId': activation_id,
        'state': authority_state,
    }
    raw = (json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    if marker_path.is_file():
        try:
            if marker_path.read_bytes() == raw:
                return
        except OSError:
            pass
    _atomic_replace_bytes(marker_path, raw)


def _atomic_replace_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('xb') as fh:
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


def _check_run_authority(conn, run_dir, owner_end, row, require_active=True):
    db_state = _get_meta(conn, 'db_state', 'active')
    if require_active and db_state == 'sealed':
        raise Rejected('VERSION_CONFLICT', 'STATE_REACTIVATION_REQUIRED: platform.db is sealed; run state-reconcile first')
    marker_path = run_dir / RUN_AUTHORITY_FILE
    marker = None
    if marker_path.is_file():
        marker = read_legacy_run_json(marker_path)
    if row is None:
        if marker is not None:
            raise Rejected('VERSION_CONFLICT', 'STATE_AUTHORITY_MISMATCH: authority marker exists without DB row')
        if (run_dir / 'state.json').is_file():
            raise Rejected('VERSION_CONFLICT', 'LEGACY_RUN_READ_ONLY: unmigrated legacy run must be migrated before writing')
        return
    if marker is not None:
        if (marker.get('schema') != RUN_AUTHORITY_SCHEMA
                or marker.get('authority') != 'sqlite'
                or marker.get('owner') != str(owner_end)
                or marker.get('db') != PLATFORM_DB_FILENAME
                or marker.get('activationId') != row['activation_id']):
            raise Rejected('VERSION_CONFLICT', 'STATE_AUTHORITY_MISMATCH: run authority marker does not match platform.db')
    if require_active:
        if row['authority_state'] == 'sealed' or (marker is not None and marker.get('state') == 'sealed'):
            raise Rejected('VERSION_CONFLICT', 'STATE_REACTIVATION_REQUIRED: run is sealed; run state-reconcile first')
        if row['authority_state'] != 'active' or (marker is not None and marker.get('state') != 'active'):
            raise Rejected('VERSION_CONFLICT', 'STATE_AUTHORITY_MISMATCH: unexpected run authority_state')


def _materialize_run_locked(conn, run_dir, run_id, owner_end, contracts, min_rev, force_seal_state=None):
    """Synchronously materialize events.jsonl, state.json, receipts, and marker before advancing materialized_rev."""
    conn.execute('BEGIN IMMEDIATE')
    try:
        row = conn.execute(
            'SELECT state_json, state_rev, last_seq, activation_id, authority_state FROM run_state WHERE run_id = ?',
            (run_id,),
        ).fetchone()
        if row is None or int(row['state_rev']) < min_rev:
            conn.execute('COMMIT')
            return
        cur_rev = int(row['state_rev'])
        ev_rows = conn.execute(
            'SELECT event_json FROM events WHERE run_id = ? ORDER BY sequence ASC',
            (run_id,),
        ).fetchall()
        ev_bytes = b''.join(r[0].encode('utf-8') + b'\n' for r in ev_rows)
        _atomic_replace_bytes(run_dir / 'events.jsonl', ev_bytes)
        _atomic_replace_bytes(run_dir / 'state.json', row['state_json'].encode('utf-8') + b'\n')
        rec_rows = conn.execute(
            'SELECT receipt_path, receipt_json FROM receipts WHERE run_id = ? ORDER BY receipt_path ASC',
            (run_id,),
        ).fetchall()
        for rr in rec_rows:
            rpath = relative_path(run_dir, rr['receipt_path'])
            raw = rr['receipt_json'].encode('utf-8') + b'\n'
            if rpath.is_file():
                try:
                    if rpath.read_bytes() == raw:
                        continue
                except OSError:
                    pass
            _atomic_replace_bytes(rpath, raw)
        auth_state = force_seal_state if force_seal_state else row['authority_state']
        _write_run_marker_if_changed(run_dir, owner_end, row['activation_id'], auth_state)
        conn.execute(
            'UPDATE run_state SET materialized_rev = ? WHERE run_id = ? AND state_rev = ?',
            (cur_rev, run_id, cur_rev),
        )
        conn.execute('COMMIT')
    except BaseException:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise


class PlatformStore:
    """SQLite-backed drop-in store for wf-runner backed by platform.db."""

    def __init__(self, root, contracts, runs_root, owner_end, platform_root=None, fault=None):
        self.root = unlinked(root)
        self.run_id = self.root.name
        self.c = contracts
        self.runs_root = unlinked(runs_root)
        self.owner_end = str(owner_end)
        self.platform_root = unlinked(platform_root) if platform_root is not None else None
        self.fault = fault or (lambda point: None)
        self.is_sqlite = True

    def _open(self, create=True, readonly=False):
        return open_platform_db(self.runs_root, self.owner_end, self.platform_root, create=create, readonly=readonly)

    def read(self, name):
        if name == 'state.json':
            return self.observe()
        if name.startswith('transactions/') and name.endswith('.json'):
            conn = self._open(create=False, readonly=True)
            if conn is not None:
                try:
                    row = conn.execute(
                        'SELECT receipt_json FROM receipts WHERE run_id = ? AND receipt_path = ?',
                        (self.run_id, name),
                    ).fetchone()
                    if row is not None:
                        return json.loads(row['receipt_json'])
                finally:
                    conn.close()
        return self.c.read(relative_path(self.root, name))

    def read_events(self):
        conn = self._open(create=False, readonly=True)
        if conn is not None:
            try:
                rows = conn.execute(
                    'SELECT event_json FROM events WHERE run_id = ? ORDER BY sequence ASC',
                    (self.run_id,),
                ).fetchall()
                if rows:
                    return [json.loads(r[0]) for r in rows]
            finally:
                conn.close()
        ev_file = self.root / 'events.jsonl'
        if not ev_file.is_file():
            return []
        return [json.loads(ln) for ln in ev_file.read_text(encoding='utf-8').splitlines() if ln.strip()]

    def get_receipt(self, idempotency_key):
        ihash = self.c.hash(idempotency_key)
        conn = self._open(create=False, readonly=True)
        if conn is not None:
            try:
                row = conn.execute(
                    'SELECT receipt_json FROM receipts WHERE run_id = ? AND idempotency_hash = ?',
                    (self.run_id, ihash),
                ).fetchone()
                if row is not None:
                    return json.loads(row['receipt_json'])
            finally:
                conn.close()
        disk_path = self.root / 'transactions' / (ihash + '.json')
        if disk_path.is_file():
            return self.c.read(disk_path)
        return None

    def write(self, name, value, exclusive=False):
        write_bytes(relative_path(self.root, name), self.c.canonical(value) + b'\n', exclusive)

    def write_receipt_upsert(self, receipt_path, receipt):
        """Controlled UPSERT for fast v1.3 -claim enrichment (same requestSha256 only)."""
        self.c.validate('transaction', receipt)
        ihash = self.c.hash(receipt['idempotencyKey'])
        rec_bytes = self.c.canonical(receipt)
        rec_text = rec_bytes.decode('utf-8')
        conn = self._open(create=True, readonly=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                existing = conn.execute(
                    'SELECT request_sha256 FROM receipts WHERE run_id = ? AND idempotency_hash = ?',
                    (self.run_id, ihash),
                ).fetchone()
                if existing is not None and existing['request_sha256'] != receipt['requestSha256']:
                    raise Rejected('IDEMPOTENCY_CONFLICT', 'Same key has a different complete request')
                if existing is None:
                    conn.execute(
                        'INSERT INTO receipts(run_id, idempotency_hash, request_sha256, receipt_path, receipt_json, updated_at) '
                        'VALUES (?, ?, ?, ?, ?, ?)',
                        (self.run_id, ihash, receipt['requestSha256'], receipt_path, rec_text, _iso_utc()),
                    )
                else:
                    conn.execute(
                        'UPDATE receipts SET receipt_json = ?, receipt_path = ?, updated_at = ? '
                        'WHERE run_id = ? AND idempotency_hash = ?',
                        (rec_text, receipt_path, _iso_utc(), self.run_id, ihash),
                    )
                conn.execute('COMMIT')
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
            _atomic_replace_bytes(relative_path(self.root, receipt_path), rec_bytes + b'\n')
        finally:
            conn.close()

    def _lease_is_live(self, row):
        if row is None:
            return False
        alive = probe_pid_alive(row['holder_pid'])
        if alive is not True:
            return False
        stored_st = row['holder_start_time']
        if stored_st:
            cur_st = get_process_start_time(row['holder_pid'])
            if cur_st is not None and cur_st != stored_st:
                return False
        return True

    def has_live_executor_lease(self):
        """Read-only check: strictly PID + holder_start_time liveness (ignores expires_at!)."""
        conn = self._open(create=False, readonly=True)
        if conn is None:
            return False
        try:
            row = conn.execute(
                "SELECT holder_pid, holder_start_time, expires_at FROM leases WHERE run_id = ? AND kind = 'executor'",
                (self.run_id,),
            ).fetchone()
            return self._lease_is_live(row)
        finally:
            conn.close()

    def acquire_executor_lease(self, ttl_seconds=DEFAULT_LEASE_TTL_SECONDS):
        """Atomically acquire or reclaim dead/PID-reused executor lease with epoch+1."""
        conn = self._open(create=True, readonly=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute(
                    "SELECT holder_pid, holder_start_time, epoch FROM leases WHERE run_id = ? AND kind = 'executor'",
                    (self.run_id,),
                ).fetchone()
                prev_epoch = 0
                if row is not None:
                    prev_epoch = int(row['epoch'])
                    alive = probe_pid_alive(row['holder_pid'])
                    if alive is None:
                        raise Rejected('REVISION_CONFLICT', 'Executor PID liveness unknown; refusing takeover (fail-closed)')
                    if alive is True:
                        stored_st = row['holder_start_time']
                        cur_st = get_process_start_time(row['holder_pid'])
                        if not stored_st or cur_st is None or cur_st == stored_st:
                            raise Rejected('REVISION_CONFLICT', 'Another executor holds this run')
                token = uuid.uuid4().hex
                epoch = prev_epoch + 1
                now_dt = datetime.now(timezone.utc)
                exp_dt = now_dt + timedelta(seconds=ttl_seconds)
                pid = os.getpid()
                start_time = get_process_start_time(pid)
                conn.execute(
                    'INSERT INTO leases(run_id, kind, holder_end, holder_pid, holder_start_time, holder_token, epoch, acquired_at, heartbeat_at, expires_at) '
                    "VALUES (?, 'executor', ?, ?, ?, ?, ?, ?, ?, ?) "
                    'ON CONFLICT(run_id, kind) DO UPDATE SET '
                    'holder_end=excluded.holder_end, holder_pid=excluded.holder_pid, '
                    'holder_start_time=excluded.holder_start_time, holder_token=excluded.holder_token, '
                    'epoch=excluded.epoch, acquired_at=excluded.acquired_at, '
                    'heartbeat_at=excluded.heartbeat_at, expires_at=excluded.expires_at',
                    (self.run_id, self.owner_end, pid, start_time, token, epoch, _iso_utc(now_dt), _iso_utc(now_dt), _iso_utc(exp_dt)),
                )
                conn.execute('COMMIT')
                return (token, epoch)
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()

    def heartbeat_executor_lease(self, fence, ttl_seconds=DEFAULT_LEASE_TTL_SECONDS):
        token, epoch = fence
        conn = self._open(create=False, readonly=False)
        if conn is None:
            return False
        try:
            now_dt = datetime.now(timezone.utc)
            exp_dt = now_dt + timedelta(seconds=ttl_seconds)
            conn.execute('BEGIN IMMEDIATE')
            try:
                cur = conn.execute(
                    "UPDATE leases SET heartbeat_at = ?, expires_at = ? "
                    "WHERE run_id = ? AND kind = 'executor' AND holder_token = ? AND epoch = ?",
                    (_iso_utc(now_dt), _iso_utc(exp_dt), self.run_id, token, int(epoch)),
                )
                conn.execute('COMMIT')
                return cur.rowcount == 1
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()

    def release_executor_lease(self, fence):
        token, epoch = fence
        conn = self._open(create=False, readonly=False)
        if conn is None:
            return
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                conn.execute(
                    "DELETE FROM leases WHERE run_id = ? AND kind = 'executor' AND holder_token = ? AND epoch = ?",
                    (self.run_id, token, int(epoch)),
                )
                conn.execute('COMMIT')
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()

    @contextmanager
    def lease(self, wait_seconds=0, name='.writer.lock', recover=True):
        """Writer lease uses short SQLite BEGIN IMMEDIATE inside commit(); executor lease uses leases table."""
        if name == '.executor.lock':
            fence = self.acquire_executor_lease()
            try:
                yield fence
            finally:
                self.release_executor_lease(fence)
            return
        yield None

    def recover(self):
        return None

    def observe(self):
        """Pure read-only direct DB read (zero DB/file writes); falls back to minimal legacy JSON parser."""
        conn = self._open(create=False, readonly=True)
        if conn is not None:
            try:
                row = conn.execute('SELECT state_json FROM run_state WHERE run_id = ?', (self.run_id,)).fetchone()
                if row is not None:
                    return json.loads(row['state_json'])
            finally:
                conn.close()
        return read_legacy_run_json(relative_path(self.root, 'state.json'))

    def get_host_claim_lease(self):
        conn = self._open(create=False, readonly=True)
        if conn is None:
            return None
        try:
            row = conn.execute(
                "SELECT run_id, kind, holder_end, holder_pid, holder_start_time, holder_token, epoch, "
                "acquired_at, heartbeat_at, expires_at, client, claim_session_id, timeout_seconds "
                "FROM leases WHERE run_id = ? AND kind = 'host-claim'",
                (self.run_id,),
            ).fetchone()
            return dict(row) if row is not None else None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def _default_host_claim_ttl(self, timeout_seconds, lease_ttl_seconds=None):
        if lease_ttl_seconds is not None:
            return max(5, int(lease_ttl_seconds))
        return max(120, min(3660, int(timeout_seconds) + 60))

    def claim_host_lease(self, client=None, session_id=None, timeout_seconds=120, lease_ttl_seconds=None, token_override=None):
        ttl = self._default_host_claim_ttl(timeout_seconds, lease_ttl_seconds)
        now_dt = datetime.now(timezone.utc)
        exp_dt = now_dt + timedelta(seconds=ttl)
        tok = str(token_override) if token_override else uuid.uuid4().hex
        conn = self._open(create=True, readonly=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute(
                    "SELECT holder_token, epoch, expires_at FROM leases WHERE run_id = ? AND kind = 'host-claim'",
                    (self.run_id,),
                ).fetchone()
                if row is not None:
                    try:
                        cur_exp = datetime.fromisoformat(str(row['expires_at']).replace('Z', '+00:00'))
                    except (ValueError, TypeError):
                        cur_exp = now_dt - timedelta(seconds=1)
                    if cur_exp > now_dt:
                        raise Rejected('REVISION_CONFLICT', 'host-claim lease is still active', retryable=True)
                    new_epoch = int(row['epoch']) + 1
                    conn.execute(
                        "UPDATE leases SET holder_end=?, holder_pid=0, holder_start_time=NULL, holder_token=?, "
                        "epoch=?, acquired_at=?, heartbeat_at=?, expires_at=?, client=?, claim_session_id=?, timeout_seconds=? "
                        "WHERE run_id=? AND kind='host-claim'",
                        (str(self.owner_end), tok, new_epoch, _iso_utc(now_dt), _iso_utc(now_dt), _iso_utc(exp_dt), client, session_id, int(timeout_seconds), self.run_id),
                    )
                else:
                    new_epoch = 1
                    conn.execute(
                        "INSERT INTO leases(run_id, kind, holder_end, holder_pid, holder_start_time, holder_token, "
                        "epoch, acquired_at, heartbeat_at, expires_at, client, claim_session_id, timeout_seconds) "
                        "VALUES (?, 'host-claim', ?, 0, NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (self.run_id, str(self.owner_end), tok, new_epoch, _iso_utc(now_dt), _iso_utc(now_dt), _iso_utc(exp_dt), client, session_id, int(timeout_seconds)),
                    )
                conn.execute('COMMIT')
                return {'holder_token': tok, 'epoch': new_epoch, 'acquired_at': _iso_utc(now_dt), 'expires_at': _iso_utc(exp_dt)}
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()

    def renew_host_lease(self, fence, timeout_seconds=120, lease_ttl_seconds=None):
        token, epoch = fence
        ttl = self._default_host_claim_ttl(timeout_seconds, lease_ttl_seconds)
        now_dt = datetime.now(timezone.utc)
        exp_dt = now_dt + timedelta(seconds=ttl)
        conn = self._open(create=False, readonly=False)
        if conn is None:
            raise Rejected('REVISION_CONFLICT', 'platform.db missing for host-claim renew', retryable=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute(
                    "SELECT holder_token, epoch, acquired_at, expires_at, timeout_seconds FROM leases WHERE run_id = ? AND kind = 'host-claim'",
                    (self.run_id,),
                ).fetchone()
                if row is None or row['holder_token'] != token or int(row['epoch']) != int(epoch):
                    raise Rejected('REVISION_CONFLICT', 'host-claim token/epoch mismatch on renew', retryable=False)
                eff_timeout = int(row['timeout_seconds']) if row['timeout_seconds'] is not None else int(timeout_seconds)
                cur_exp = datetime.fromisoformat(str(row['expires_at']).replace('Z', '+00:00'))
                acq_dt = datetime.fromisoformat(str(row['acquired_at']).replace('Z', '+00:00'))
                if cur_exp <= now_dt:
                    raise Rejected('REVISION_CONFLICT', 'host-claim lease expired on renew', retryable=False)
                if now_dt >= acq_dt + timedelta(seconds=eff_timeout):
                    # Materialize tombstone on lazy business timeout without refreshing acquired_at
                    tomb_exp = _iso_utc(now_dt - timedelta(seconds=1))
                    conn.execute(
                        "UPDATE leases SET holder_token=?, heartbeat_at=?, expires_at=?, epoch=epoch+1 "
                        "WHERE run_id=? AND kind='host-claim'",
                        ('tombstone-' + uuid.uuid4().hex, _iso_utc(now_dt), tomb_exp, self.run_id),
                    )
                    conn.execute('COMMIT')
                    raise Rejected('REVISION_CONFLICT', 'host-claim business timeout reached', retryable=False)
                conn.execute(
                    "UPDATE leases SET heartbeat_at=?, expires_at=?, timeout_seconds=? WHERE run_id=? AND kind='host-claim' AND holder_token=? AND epoch=?",
                    (_iso_utc(now_dt), _iso_utc(exp_dt), eff_timeout, self.run_id, token, int(epoch)),
                )
                conn.execute('COMMIT')
                return {'epoch': int(epoch), 'expires_at': _iso_utc(exp_dt)}
            except Rejected:
                try:
                    if conn.in_transaction:
                        conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()

    def takeover_host_lease(self, client=None, session_id=None, timeout_seconds=120, lease_ttl_seconds=None, token_override=None):
        return self.claim_host_lease(client=client, session_id=session_id, timeout_seconds=timeout_seconds, lease_ttl_seconds=lease_ttl_seconds, token_override=token_override)

    def tombstone_host_lease(self, bump_epoch=True):
        """Tombstone host-claim row in place (NEVER DELETE, preserves monotonic epoch high-water mark)."""
        now_dt = datetime.now(timezone.utc)
        tomb_exp = _iso_utc(now_dt - timedelta(seconds=1))
        conn = self._open(create=False, readonly=False)
        if conn is None:
            return
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                inc = 'epoch + 1' if bump_epoch else 'epoch'
                conn.execute(
                    f"UPDATE leases SET holder_token=?, heartbeat_at=?, expires_at=?, epoch={inc} "
                    "WHERE run_id=? AND kind='host-claim'",
                    ('tombstone-' + uuid.uuid4().hex, _iso_utc(now_dt), tomb_exp, self.run_id),
                )
                conn.execute('COMMIT')
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()

    def _assert_v2_readonly(self, conn):
        sv = _get_meta(conn, 'schema_version', '')
        if sv != PLATFORM_DB_SCHEMA:
            raise Rejected('VERSION_CONFLICT', 'platform.db schema_version is not v2: ' + str(sv), retryable=False)

    def get_raised_interrupt(self):
        conn = self._open(create=False, readonly=True)
        if conn is None:
            return None
        try:
            self._assert_v2_readonly(conn)
            row = conn.execute(
                "SELECT * FROM interrupts WHERE run_id = ? AND status = 'raised'",
                (self.run_id,),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def list_interrupts(self):
        conn = self._open(create=False, readonly=True)
        if conn is None:
            return []
        try:
            self._assert_v2_readonly(conn)
            return [dict(r) for r in conn.execute('SELECT * FROM interrupts WHERE run_id = ? ORDER BY raised_event_seq ASC', (self.run_id,)).fetchall()]
        finally:
            conn.close()

    def list_channel_values(self):
        conn = self._open(create=False, readonly=True)
        if conn is None:
            return []
        try:
            self._assert_v2_readonly(conn)
            return [dict(r) for r in conn.execute('SELECT * FROM channel_values WHERE run_id = ? ORDER BY channel ASC', (self.run_id,)).fetchall()]
        finally:
            conn.close()

    def list_run_children(self, parent_run_id=None):
        pid = parent_run_id or self.run_id
        conn = self._open(create=False, readonly=True)
        if conn is None:
            return []
        try:
            self._assert_v2_readonly(conn)
            return [dict(r) for r in conn.execute('SELECT * FROM run_children WHERE parent_run_id = ? ORDER BY superstep ASC, branch_index ASC', (pid,)).fetchall()]
        finally:
            conn.close()

    def commit(self, before, state, events, receipt=None, receipt_path=None, executor_fence=None, host_claim_fence=None, extra_writes=None, return_replay=False):
        self.c.validate('state', state)
        for event in events:
            self.c.validate('event', event)
        if receipt is not None:
            self.c.validate('transaction', receipt)
        state_bytes = self.c.canonical(state)
        state_text = state_bytes.decode('utf-8')
        state_sha = hashlib.sha256(state_bytes).hexdigest()
        new_rev = int(state['stateRevision'])
        last_seq = int(state['lastEventSequence'])
        commit_id = uuid.uuid4().hex
        rec_hash = None
        rec_text = None
        if receipt is not None:
            rec_hash = self.c.hash(receipt['idempotencyKey'])
            rec_text = self.c.canonical(receipt).decode('utf-8')

        conn = self._open(create=True, readonly=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute(
                    'SELECT state_rev, activation_id, authority_state FROM run_state WHERE run_id = ?',
                    (self.run_id,),
                ).fetchone()
                _check_run_authority(conn, self.root, self.owner_end, row, require_active=True)

                # #146 §三.6: idempotent receipt check FIRST (before lease/table mutations and fault()!)
                if receipt is not None:
                    existing_rec = conn.execute(
                        'SELECT request_sha256, receipt_json FROM receipts WHERE run_id = ? AND idempotency_hash = ?',
                        (self.run_id, rec_hash),
                    ).fetchone()
                    if existing_rec is not None:
                        if existing_rec['request_sha256'] != receipt['requestSha256']:
                            raise Rejected('IDEMPOTENCY_CONFLICT', 'Same key has a different complete request', retryable=False)
                        conn.execute('ROLLBACK')
                        if return_replay:
                            return json.loads(existing_rec['receipt_json'])['response']
                        return None

                if before is None:
                    if row is not None:
                        raise Rejected('REVISION_CONFLICT', 'Run already initialized in platform.db')
                    activation_id = uuid.uuid4().hex
                    prev_rev = None
                else:
                    if row is None:
                        raise Rejected('VERSION_CONFLICT', 'LEGACY_RUN_READ_ONLY: run absent from platform.db')
                    if int(row['state_rev']) != int(before['stateRevision']):
                        raise Rejected('REVISION_CONFLICT', 'Expected state revision is stale', retryable=True)
                    activation_id = row['activation_id']
                    prev_rev = int(row['state_rev'])

                if executor_fence is not None:
                    ftok, fepoch = executor_fence
                    lrow = conn.execute(
                        "SELECT holder_token, epoch FROM leases WHERE run_id = ? AND kind = 'executor'",
                        (self.run_id,),
                    ).fetchone()
                    if lrow is None or lrow['holder_token'] != ftok or int(lrow['epoch']) != int(fepoch):
                        raise Rejected(
                            'REVISION_CONFLICT',
                            'LEASE_LOST: executor lease token/epoch superseded; stale executor must not self-retry',
                            retryable=False,
                        )

                if host_claim_fence is not None:
                    htok, hepoch = host_claim_fence
                    hrow = conn.execute(
                        "SELECT holder_token, epoch, expires_at FROM leases WHERE run_id = ? AND kind = 'host-claim'",
                        (self.run_id,),
                    ).fetchone()
                    now_dt = datetime.now(timezone.utc)
                    valid_hc = False
                    if hrow is not None and hrow['holder_token'] == htok and int(hrow['epoch']) == int(hepoch):
                        try:
                            valid_hc = datetime.fromisoformat(str(hrow['expires_at']).replace('Z', '+00:00')) > now_dt
                        except (ValueError, TypeError):
                            valid_hc = False
                    if not valid_hc:
                        raise Rejected('REVISION_CONFLICT', 'HOST_CLAIM_LOST: host-claim token/epoch invalid or expired', retryable=False)
                elif receipt is not None and (receipt.get('request') or {}).get('operation') == 'submit' and events:
                    # D1 (#149/#155): active unexpired host-claim lease forbids bypassing host_claim_auth on submit
                    hrow = conn.execute(
                        "SELECT holder_token, expires_at FROM leases WHERE run_id = ? AND kind = 'host-claim'",
                        (self.run_id,),
                    ).fetchone()
                    if hrow is not None and not str(hrow['holder_token']).startswith('tombstone-'):
                        try:
                            still_live = datetime.fromisoformat(str(hrow['expires_at']).replace('Z', '+00:00')) > datetime.now(timezone.utc)
                        except (ValueError, TypeError):
                            still_live = False
                        if still_live:
                            raise Rejected('REVISION_CONFLICT', 'HOST_CLAIM_REQUIRED: active host-claim lease requires valid host_claim_auth on submit', retryable=False)

                if receipt is not None:
                    conn.execute(
                        'INSERT INTO receipts(run_id, idempotency_hash, request_sha256, receipt_path, receipt_json, updated_at) '
                        'VALUES (?, ?, ?, ?, ?, ?)',
                        (self.run_id, rec_hash, receipt['requestSha256'], receipt_path, rec_text, _iso_utc()),
                    )

                conn.execute(
                    'INSERT INTO commits(commit_id, run_id, prev_rev, new_rev, event_count, receipt_hash, created_at) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?)',
                    (commit_id, self.run_id, prev_rev, new_rev, len(events), rec_hash, _iso_utc()),
                )
                for ev in events:
                    ev_bytes = self.c.canonical(ev)
                    conn.execute(
                        'INSERT INTO events(run_id, sequence, commit_id, event_json, event_sha256) '
                        'VALUES (?, ?, ?, ?, ?)',
                        (self.run_id, int(ev['sequence']), commit_id, ev_bytes.decode('utf-8'), ev['eventSha256']),
                    )
                if row is None:
                    conn.execute(
                        'INSERT INTO run_state(run_id, state_json, state_sha256, state_rev, last_seq, activation_id, authority_state, materialized_rev, updated_at) '
                        'VALUES (?, ?, ?, ?, ?, ?, ?, -1, ?)',
                        (self.run_id, state_text, state_sha, new_rev, last_seq, activation_id, 'active', _iso_utc()),
                    )
                else:
                    conn.execute(
                        'UPDATE run_state SET state_json = ?, state_sha256 = ?, state_rev = ?, last_seq = ?, materialized_rev = -1, updated_at = ? '
                        'WHERE run_id = ?',
                        (state_text, state_sha, new_rev, last_seq, _iso_utc(), self.run_id),
                    )
                if extra_writes is not None:
                    extra_writes(conn, state, events)

                # #146 §二.1 cross-table invariant inside same BEGIN IMMEDIATE
                raised_n = int(conn.execute(
                    "SELECT COUNT(*) FROM interrupts WHERE run_id = ? AND status = 'raised'",
                    (self.run_id,),
                ).fetchone()[0])
                if state['status'] == 'interrupted' and raised_n != 1:
                    raise Rejected('INTEGRITY_MISMATCH', 'interrupted state requires exactly 1 raised interrupt row', retryable=False)
                if state['status'] != 'interrupted' and raised_n != 0:
                    raise Rejected('INTEGRITY_MISMATCH', 'non-interrupted state forbids raised interrupt row', retryable=False)

                conn.execute('COMMIT')
            except BaseException:
                try:
                    if conn.in_transaction:
                        conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise

            self.fault('after-commit-before-snapshot')
            _materialize_run_locked(conn, self.root, self.run_id, self.owner_end, self.c, new_rev)
            return None
        finally:
            conn.close()


def migrate_legacy_run(runs_root, owner_end, run_id, contracts, platform_root=None):
    """Migrate an unmigrated legacy run directory into platform.db (checks no live lease, no pending-commit)."""
    rroot = unlinked(runs_root)
    run_dir = relative_path(rroot, run_id)
    if not run_dir.is_dir():
        raise Rejected('INVALID_REQUEST', 'run directory not found: ' + run_id)
    if (run_dir / 'pending-commit.json').exists():
        raise Rejected('UNKNOWN_OUTCOME', 'pending-commit.json exists; recover or inspect before migrating ' + run_id)
    lock_file = run_dir / 'run-lock.json'
    state_file = run_dir / 'state.json'
    events_file = run_dir / 'events.jsonl'
    if not lock_file.is_file() or not state_file.is_file():
        raise Rejected('INVALID_REQUEST', 'legacy run missing run-lock.json or state.json: ' + run_id)
    lock = contracts.read(lock_file)
    state = contracts.read(state_file)
    contracts.validate('state', state)
    if state.get('status') in ('interrupted', 'waiting-children') or state.get('schemaVersion') == 'ai-run-state/v1.3':
        raise Rejected('INTEGRITY_MISMATCH', 'migrate_legacy_run rejects v1.3/suspended runs lacking v2 tables: ' + run_id, retryable=False)
    lock_sha = contracts.hash(lock)
    if state.get('lockSha256') != lock_sha:
        raise Rejected('HASH_MISMATCH', 'state.lockSha256 does not match run-lock.json')
    events = []
    if events_file.is_file():
        prev_sha = None
        for idx, line in enumerate(events_file.read_text(encoding='utf-8').splitlines(), start=1):
            if not line.strip():
                continue
            ev = json.loads(line)
            contracts.validate('event', ev)
            if ev.get('schemaVersion') == 'ai-run-event/v1.3' or ev.get('type') in NEW_V13_EVENT_TYPES:
                raise Rejected('INTEGRITY_MISMATCH', 'migrate_legacy_run rejects v1.3 event without v2 table rows: ' + run_id, retryable=False)
            if int(ev['sequence']) != idx or ev.get('previousEventSha256') != prev_sha:
                raise Rejected('INTEGRITY_MISMATCH', 'event chain broken at seq %d for %s' % (idx, run_id))
            prev_sha = ev['eventSha256']
            events.append(ev)
        if events and (events[-1]['sequence'] != state['lastEventSequence'] or events[-1]['eventSha256'] != state['lastEventSha256']):
            raise Rejected('INTEGRITY_MISMATCH', 'events tail does not match state.json for ' + run_id)
    receipts = []
    tx_dir = run_dir / 'transactions'
    if tx_dir.is_dir():
        for tp in sorted(tx_dir.glob('*.json')):
            rec = contracts.read(tp)
            contracts.validate('transaction', rec)
            rel_tx = tp.relative_to(run_dir).as_posix()
            receipts.append((contracts.hash(rec['idempotencyKey']), rec['requestSha256'], rel_tx, contracts.canonical(rec).decode('utf-8')))

    conn = open_platform_db(rroot, owner_end, platform_root, create=True, readonly=False)
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            lrow = conn.execute(
                "SELECT holder_pid, holder_start_time FROM leases WHERE run_id = ? AND kind = 'executor'",
                (run_id,),
            ).fetchone()
            if lrow is not None and probe_pid_alive(lrow['holder_pid']) is True:
                st = lrow['holder_start_time']
                cur_st = get_process_start_time(lrow['holder_pid'])
                if not st or cur_st is None or cur_st == st:
                    raise Rejected('REVISION_CONFLICT', 'live executor lease exists for ' + run_id)
            existing = conn.execute('SELECT state_sha256, activation_id, authority_state FROM run_state WHERE run_id = ?', (run_id,)).fetchone()
            state_bytes = contracts.canonical(state)
            state_sha = hashlib.sha256(state_bytes).hexdigest()
            if existing is not None:
                if existing['state_sha256'] == state_sha:
                    conn.execute('COMMIT')
                    _write_run_marker_if_changed(run_dir, owner_end, existing['activation_id'], existing['authority_state'])
                    return {'runId': run_id, 'migrated': False, 'reason': 'already-migrated', 'rev': int(state['stateRevision'])}
                raise Rejected('REVISION_CONFLICT', 'run %s already in platform.db with different state' % run_id)
            commit_id = 'migrate-' + uuid.uuid4().hex
            activation_id = uuid.uuid4().hex
            conn.execute(
                'INSERT INTO commits(commit_id, run_id, prev_rev, new_rev, event_count, receipt_hash, created_at) VALUES (?, ?, NULL, ?, ?, NULL, ?)',
                (commit_id, run_id, int(state['stateRevision']), len(events), _iso_utc()),
            )
            for ev in events:
                conn.execute(
                    'INSERT INTO events(run_id, sequence, commit_id, event_json, event_sha256) VALUES (?, ?, ?, ?, ?)',
                    (run_id, int(ev['sequence']), commit_id, contracts.canonical(ev).decode('utf-8'), ev['eventSha256']),
                )
            for ihash, req_sha, rel_tx, rec_text in receipts:
                conn.execute(
                    'INSERT INTO receipts(run_id, idempotency_hash, request_sha256, receipt_path, receipt_json, updated_at) '
                    'VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(run_id, idempotency_hash) DO NOTHING',
                    (run_id, ihash, req_sha, rel_tx, rec_text, _iso_utc()),
                )
            conn.execute(
                'INSERT INTO run_state(run_id, state_json, state_sha256, state_rev, last_seq, activation_id, authority_state, materialized_rev, updated_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (run_id, state_bytes.decode('utf-8'), state_sha, int(state['stateRevision']), int(state['lastEventSequence']), activation_id, 'active', int(state['stateRevision']), _iso_utc()),
            )
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        _write_run_marker_if_changed(run_dir, owner_end, activation_id, 'active')
        return {'runId': run_id, 'migrated': True, 'rev': int(state['stateRevision']), 'events': len(events), 'receipts': len(receipts), 'activationId': activation_id}
    finally:
        conn.close()


def export_platform_runs(runs_root, owner_end, contracts, run_id=None, export_all=False, seal=False, platform_root=None):
    rroot = unlinked(runs_root)
    conn = open_platform_db(rroot, owner_end, platform_root, create=False, readonly=False)
    if conn is None:
        raise Rejected('PERSISTENCE_ERROR', 'platform.db not found')
    try:
        if run_id is not None:
            rows = conn.execute('SELECT run_id, state_rev, state_sha256, authority_state FROM run_state WHERE run_id = ?', (run_id,)).fetchall()
        elif export_all:
            rows = conn.execute('SELECT run_id, state_rev, state_sha256, authority_state FROM run_state ORDER BY run_id').fetchall()
        else:
            raise Rejected('INVALID_REQUEST', 'export requires run_id or export_all')
        exported = []
        for row in rows:
            rid = row['run_id']
            _materialize_run_locked(conn, rroot / rid, rid, owner_end, contracts, int(row['state_rev']), force_seal_state='sealed' if seal else None)
            exported.append({'runId': rid, 'rev': int(row['state_rev']), 'sha256': row['state_sha256'], 'authorityState': 'sealed' if seal else row['authority_state']})
        if seal:
            conn.execute('BEGIN IMMEDIATE')
            try:
                if export_all:
                    conn.execute("UPDATE run_state SET authority_state = 'sealed'")
                    _set_meta(conn, 'db_state', 'sealed')
                elif run_id is not None:
                    conn.execute("UPDATE run_state SET authority_state = 'sealed' WHERE run_id = ?", (run_id,))
                conn.execute('COMMIT')
            except BaseException:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise
        return {'exported': exported, 'count': len(exported), 'sealed': bool(seal), 'dbState': _get_meta(conn, 'db_state', 'active')}
    finally:
        conn.close()


def repair_platform_runs(runs_root, owner_end, contracts, run_id=None, platform_root=None):
    rroot = unlinked(runs_root)
    conn = open_platform_db(rroot, owner_end, platform_root, create=False, readonly=False)
    if conn is None:
        raise Rejected('PERSISTENCE_ERROR', 'platform.db not found')
    try:
        if run_id is not None:
            rows = conn.execute('SELECT run_id, state_rev, state_sha256, materialized_rev FROM run_state WHERE run_id = ?', (run_id,)).fetchall()
        else:
            rows = conn.execute('SELECT run_id, state_rev, state_sha256, materialized_rev FROM run_state ORDER BY run_id').fetchall()
        repaired = []
        for row in rows:
            rid = row['run_id']
            rdir = rroot / rid
            sfile = rdir / 'state.json'
            disk_ok = False
            if sfile.is_file() and (rdir / RUN_AUTHORITY_FILE).is_file():
                try:
                    d_sha = hashlib.sha256(contracts.canonical(contracts.read(sfile))).hexdigest()
                    disk_ok = (d_sha == row['state_sha256']) and (int(row['materialized_rev']) == int(row['state_rev']))
                except Exception:
                    disk_ok = False
            if not disk_ok:
                _materialize_run_locked(conn, rdir, rid, owner_end, contracts, int(row['state_rev']))
                repaired.append({'runId': rid, 'rev': int(row['state_rev']), 'sha256': row['state_sha256']})
        return {'repaired': repaired, 'count': len(repaired)}
    finally:
        conn.close()


def reconcile_platform_runs(runs_root, owner_end, contracts, run_id=None, platform_root=None):
    rroot = unlinked(runs_root)
    conn = open_platform_db(rroot, owner_end, platform_root, create=False, readonly=False)
    if conn is None:
        raise Rejected('PERSISTENCE_ERROR', 'platform.db not found')
    try:
        if run_id is not None:
            rows = conn.execute('SELECT run_id, state_rev, state_sha256 FROM run_state WHERE run_id = ?', (run_id,)).fetchall()
            if not rows:
                raise Rejected('INVALID_REQUEST', 'run not found in platform.db: ' + run_id)
        else:
            rows = conn.execute('SELECT run_id, state_rev, state_sha256 FROM run_state ORDER BY run_id').fetchall()
        reactivated = []
        conn.execute('BEGIN IMMEDIATE')
        try:
            updates = []
            for row in rows:
                rid = row['run_id']
                sfile = rroot / rid / 'state.json'
                if sfile.is_file():
                    d_sha = hashlib.sha256(contracts.canonical(contracts.read(sfile))).hexdigest()
                    if d_sha != row['state_sha256']:
                        raise Rejected('VERSION_CONFLICT', 'STATE_AUTHORITY_MISMATCH: disk state.json diverged from platform.db for ' + rid)
                new_aid = uuid.uuid4().hex
                conn.execute("UPDATE run_state SET activation_id = ?, authority_state = 'active', updated_at = ? WHERE run_id = ?", (new_aid, _iso_utc(), rid))
                updates.append((rid, int(row['state_rev']), new_aid))
            if run_id is None:
                _set_meta(conn, 'db_state', 'active')
            conn.execute('COMMIT')
        except BaseException:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
        for rid, rev, new_aid in updates:
            _materialize_run_locked(conn, rroot / rid, rid, owner_end, contracts, rev)
            reactivated.append({'runId': rid, 'rev': rev, 'activationId': new_aid})
        return {'reactivated': reactivated, 'count': len(reactivated), 'dbState': _get_meta(conn, 'db_state', 'active')}
    finally:
        conn.close()
