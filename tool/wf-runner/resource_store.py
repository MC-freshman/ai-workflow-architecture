# -*- coding: utf-8 -*-
"""Per-platform immutable release-tree store and strict bidirectional SHA256SUMS verifier (#142 P0-7a).

Pure stdlib module shared by wf-runner engine, reference_reader.py, and wf-kernel inflight/GC.
Never imports external packages, never creates symlinks/junctions, never falls back to live trees.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ISOLATION_SCHEMA = 'ai-resource-isolation/v1'
ISOLATION_MODE = 'platform-store-tree'
HASH_ALGO = 'sha256'
ISOLATED_KINDS = frozenset({'workflow', 'agent', 'skill', 'pack'})
HEX64_RE = re.compile(r'^[0-9a-f]{64}\Z')
SAFE_SEG_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z')
WIN_RESERVED = frozenset(
    {'CON', 'PRN', 'AUX', 'NUL'}
    | {'COM%d' % i for i in range(1, 10)}
    | {'LPT%d' % i for i in range(1, 10)}
)
_REPARSE_ATTR = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x0400)


def is_reparse(path: Path) -> bool:
    """Return True if path is a symlink or Windows reparse point/junction."""
    try:
        st = os.lstat(str(path))
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, 'st_file_attributes', 0)
    return bool(attrs & _REPARSE_ATTR)


def validate_segment(name: Any, label: str = 'id') -> str:
    if not isinstance(name, str) or not name or name != name.strip():
        raise ValueError('Invalid %s segment: %r' % (label, name))
    if name.endswith('.') or name.endswith(' ') or '/' in name or '\\' in name or ':' in name:
        raise ValueError('Unsafe %s segment: %r' % (label, name))
    if not SAFE_SEG_RE.fullmatch(name) or name in ('.', '..'):
        raise ValueError('Unsafe %s segment: %r' % (label, name))
    if name.split('.', 1)[0].upper() in WIN_RESERVED:
        raise ValueError('Reserved Windows %s segment: %r' % (label, name))
    return name


def validate_rel_manifest_path(rel: str) -> str:
    if not isinstance(rel, str) or not rel or rel.startswith('/') or '\\' in rel or ':' in rel:
        raise ValueError('Unsafe manifest path: %r' % (rel,))
    if rel == 'SHA256SUMS' or '\x00' in rel or '\r' in rel or '\n' in rel:
        raise ValueError('Disallowed manifest path: %r' % (rel,))
    parts = rel.split('/')
    for part in parts:
        if part in ('', '.', '..') or part.endswith('.') or part.endswith(' '):
            raise ValueError('Unsafe manifest path segment in: %r' % (rel,))
        if part.split('.', 1)[0].upper() in WIN_RESERVED:
            raise ValueError('Reserved Windows segment in manifest path: %r' % (rel,))
    return rel


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def assert_no_reparse_tree(root: Path) -> None:
    if not root.is_dir() or is_reparse(root):
        raise ValueError('HASH_MISMATCH: missing or reparse root: %s' % root)
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        for d in dirnames:
            if is_reparse(dp / d):
                raise ValueError('HASH_MISMATCH: reparse directory forbidden: %s' % (dp / d))
        for fn in filenames:
            if is_reparse(dp / fn):
                raise ValueError('HASH_MISMATCH: reparse file forbidden: %s' % (dp / fn))


def verify_tree_strict(
    root: Path,
    expected_sums_sha256: Optional[str] = None,
    verify_subroots: bool = True,
) -> str:
    """Single strict bidirectional SHA256SUMS verifier (#142 Q6).

    Rejects reparse/symlink/junction, malformed lines, duplicates, casefold collisions,
    missing files, unlisted extra files (zero exemption), and per-file SHA-256 mismatch.
    Returns sha256(SHA256SUMS raw bytes).
    """
    root = Path(root)
    assert_no_reparse_tree(root)
    sums_path = root / 'SHA256SUMS'
    if not sums_path.is_file() or is_reparse(sums_path):
        raise ValueError('HASH_MISMATCH: SHA256SUMS missing or reparse: %s' % root)
    raw = sums_path.read_bytes()
    sums_sha = hashlib.sha256(raw).hexdigest()
    if expected_sums_sha256 is not None and sums_sha != expected_sums_sha256:
        raise ValueError('HASH_MISMATCH: SHA256SUMS digest mismatch for %s' % root)
    text = raw.decode('utf-8')
    listed: Dict[str, str] = {}
    case_seen = set()
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        if '  ' not in line:
            raise ValueError('HASH_MISMATCH: malformed SHA256SUMS line %d in %s' % (lineno, root))
        digest, rel = line.split('  ', 1)
        if not HEX64_RE.fullmatch(digest):
            raise ValueError('HASH_MISMATCH: bad hex digest line %d in %s' % (lineno, root))
        validate_rel_manifest_path(rel)
        if rel in listed:
            raise ValueError('HASH_MISMATCH: duplicate entry %s in %s' % (rel, root))
        cf = rel.casefold()
        if cf in case_seen:
            raise ValueError('HASH_MISMATCH: casefold collision %s in %s' % (rel, root))
        case_seen.add(cf)
        listed[rel] = digest

    actual = set()
    sub_sums: List[Path] = []
    for dirpath, _, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        for fn in filenames:
            fp = dp / fn
            rel = fp.relative_to(root).as_posix()
            if rel == 'SHA256SUMS':
                continue
            actual.add(rel)
            if verify_subroots and fn == 'SHA256SUMS':
                sub_sums.append(fp.parent)

    missing = sorted(set(listed) - actual)
    unlisted = sorted(actual - set(listed))
    if missing or unlisted:
        raise ValueError(
            'HASH_MISMATCH: bidirectional manifest mismatch in %s (missing=%s unlisted=%s)'
            % (root, missing[:3], unlisted[:3])
        )
    for rel, expected in listed.items():
        got = sha256_file(root / rel)
        if got != expected:
            raise ValueError('HASH_MISMATCH: file digest mismatch %s in %s' % (rel, root))

    if verify_subroots:
        for sub in sorted(sub_sums, key=lambda p: p.as_posix()):
            verify_tree_strict(sub, expected_sums_sha256=None, verify_subroots=False)

    return sums_sha


def store_root_for_runs_root(runs_root: Path, platform_root: Optional[Path] = None) -> Path:
    """Derive <runs_root.parent>/store and assert containment inside <platform_root>/runtime."""
    rr = Path(runs_root).resolve()
    sr = (rr.parent / 'store').resolve()
    if platform_root is not None:
        runtime_root = (Path(platform_root).resolve() / 'runtime').resolve()
        try:
            sr.relative_to(runtime_root)
        except ValueError as exc:
            raise ValueError('Store root escapes platform runtime boundary: %s' % sr) from exc
    return sr


def store_item_dir(store_root: Path, kind: str, ident: str, sha256_hex: str) -> Path:
    if kind not in ISOLATED_KINDS:
        raise ValueError('Non-isolated resource kind: %r' % (kind,))
    validate_segment(ident, 'resource id')
    if not isinstance(sha256_hex, str) or not HEX64_RE.fullmatch(sha256_hex):
        raise ValueError('Invalid 64-hex sha256: %r' % (sha256_hex,))
    sr = Path(store_root).resolve()
    dest = (sr / 'items' / kind / ident / sha256_hex).resolve()
    dest.relative_to(sr)
    return dest


def set_readonly_tree(root: Path) -> None:
    for dirpath, _, filenames in os.walk(str(root), followlinks=False):
        dp = Path(dirpath)
        for fn in filenames:
            try:
                os.chmod(str(dp / fn), stat.S_IREAD)
            except OSError:
                pass


def rmtree_readonly(path: Path) -> None:
    def _on_error(func, p, _exc_info):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            func(p)
        except OSError:
            pass

    if path.exists():
        shutil.rmtree(str(path), onerror=_on_error)


def materialize_tree(
    store_root: Path,
    kind: str,
    ident: str,
    src_root: Path,
    expected_sha256: Optional[str] = None,
) -> Tuple[Path, str]:
    """Atomically materialize a verified read-only copy into store/items/<kind>/<id>/<64-hex>/."""
    src_root = Path(src_root)
    sums_sha = verify_tree_strict(src_root, expected_sums_sha256=expected_sha256, verify_subroots=True)
    dest = store_item_dir(store_root, kind, ident, sums_sha)
    if dest.exists():
        verify_tree_strict(dest, expected_sums_sha256=sums_sha, verify_subroots=True)
        return dest, sums_sha

    tmp_parent = Path(store_root).resolve() / '.tmp'
    tmp_parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = tmp_parent / ('%d-%s' % (os.getpid(), uuid.uuid4().hex))
    tmp_dir.mkdir(parents=True, exist_ok=False)
    try:
        for dirpath, dirnames, filenames in os.walk(str(src_root), followlinks=False):
            dp = Path(dirpath)
            rel_dir = dp.relative_to(src_root)
            out_dir = tmp_dir / rel_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            for d in dirnames:
                if is_reparse(dp / d):
                    raise ValueError('HASH_MISMATCH: reparse dir during copy: %s' % (dp / d))
            for fn in filenames:
                src_fp = dp / fn
                if is_reparse(src_fp):
                    raise ValueError('HASH_MISMATCH: reparse file during copy: %s' % src_fp)
                shutil.copyfile(str(src_fp), str(out_dir / fn))
        set_readonly_tree(tmp_dir)
        verify_tree_strict(tmp_dir, expected_sums_sha256=sums_sha, verify_subroots=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(str(tmp_dir), str(dest))
        except (FileExistsError, OSError):
            if dest.exists():
                try:
                    rmtree_readonly(tmp_dir)
                except OSError:
                    pass
                verify_tree_strict(dest, expected_sums_sha256=sums_sha, verify_subroots=True)
                return dest, sums_sha
            raise
        return dest, sums_sha
    except BaseException:
        try:
            rmtree_readonly(tmp_dir)
        except OSError:
            pass
        raise


def validate_isolation_meta(lock: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return validated isolation dict strictly dispatched by lock schemaVersion (#146 §2.5).

    v1.5 reads ONLY execution.resourceIsolation; v1.1-v1.4 reads ONLY execution.x-resourceIsolation.
    No cross-version fallback is allowed.
    """
    lock_ver = (lock or {}).get('schemaVersion')
    execution = (lock or {}).get('execution') or {}
    if lock_ver == 'ai-run-lock/v1.5':
        if 'x-resourceIsolation' in execution:
            raise ValueError('INTEGRITY_MISMATCH: v1.5 lock forbids execution.x-resourceIsolation')
        key = 'resourceIsolation'
    else:
        key = 'x-resourceIsolation'
    if key not in execution:
        return None
    meta = execution[key]
    if not isinstance(meta, dict):
        raise ValueError('INTEGRITY_MISMATCH: execution.%s must be an object' % key)
    allowed = {'schema', 'mode', 'hashAlgo', 'rootResources'}
    if set(meta.keys()) != allowed:
        raise ValueError('INTEGRITY_MISMATCH: execution.%s has invalid keys: %s' % (key, sorted(meta.keys())))
    if meta.get('schema') != ISOLATION_SCHEMA:
        raise ValueError('INTEGRITY_MISMATCH: unsupported x-resourceIsolation schema: %r' % (meta.get('schema'),))
    if meta.get('mode') != ISOLATION_MODE:
        raise ValueError('INTEGRITY_MISMATCH: unsupported x-resourceIsolation mode: %r' % (meta.get('mode'),))
    if meta.get('hashAlgo') != HASH_ALGO:
        raise ValueError('INTEGRITY_MISMATCH: unsupported x-resourceIsolation hashAlgo: %r' % (meta.get('hashAlgo'),))
    rows = meta.get('rootResources')
    if not isinstance(rows, list) or not rows:
        raise ValueError('INTEGRITY_MISMATCH: rootResources must be a non-empty list')
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row.keys()) != {'kind', 'id', 'sha256'}:
            raise ValueError('INTEGRITY_MISMATCH: malformed rootResources entry: %r' % (row,))
        if row['kind'] not in ISOLATED_KINDS:
            raise ValueError('INTEGRITY_MISMATCH: invalid rootResources kind: %r' % (row['kind'],))
        validate_segment(row['id'], 'rootResources.id')
        if not isinstance(row['sha256'], str) or not HEX64_RE.fullmatch(row['sha256']):
            raise ValueError('INTEGRITY_MISMATCH: invalid rootResources sha256: %r' % (row['sha256'],))
        key = (row['kind'], row['id'])
        if key in seen:
            raise ValueError('INTEGRITY_MISMATCH: duplicate rootResources entry: %s:%s' % key)
        seen.add(key)
    return meta


def resolve_isolated_root(
    runs_root: Path,
    platform_root: Optional[Path],
    lock: Dict[str, Any],
    kind: str,
    ident: str,
) -> Path:
    """Resolve (kind, id) strictly inside the per-platform store tree. Never falls back to live."""
    meta = validate_isolation_meta(lock)
    if meta is None:
        raise ValueError('INTEGRITY_MISMATCH: lock lacks x-resourceIsolation')
    if kind not in ISOLATED_KINDS:
        raise ValueError('Not an isolated resource kind: %s' % kind)
    validate_segment(ident, 'id')
    sr = store_root_for_runs_root(runs_root, platform_root)
    by_key = {(r['kind'], r['id']): r['sha256'] for r in meta['rootResources']}

    # Case 1: direct top-level materialized tree (strict version dispatch for embeddedParent)
    selection = (lock.get('selection') or {})
    if lock.get('schemaVersion') == 'ai-run-lock/v1.5':
        if 'x-embeddedParent' in selection:
            raise ValueError('HASH_MISMATCH: v1.5 lock forbids selection.x-embeddedParent')
        ep = selection.get('embeddedParent')
        ep_require_sha = True
    else:
        ep = selection.get('x-embeddedParent')
        ep_require_sha = False
    agent_ref = selection.get('agent') or ''
    agent_ident = agent_ref.split(':', 1)[1] if agent_ref.startswith('agent:') else None

    if isinstance(ep, dict) and ep.get('kind') == 'workflow' and ep.get('id'):
        pkey = (ep['kind'], ep['id'])
        if pkey not in by_key:
            raise ValueError('HASH_MISMATCH: embedded parent tree missing from rootResources: %s:%s' % pkey)
        psha = by_key[pkey]
        if ep_require_sha and (not isinstance(ep.get('sha256'), str) or not HEX64_RE.fullmatch(ep['sha256'])):
            raise ValueError('HASH_MISMATCH: v1.5 embeddedParent.sha256 is required 64-hex')
        if ep.get('sha256') is not None and ep.get('sha256') != psha:
            raise ValueError('HASH_MISMATCH: embeddedParent.sha256 differs from rootResources')
        pbase = store_item_dir(sr, pkey[0], pkey[1], psha)
        if not pbase.is_dir() or is_reparse(pbase):
            raise ValueError('HASH_MISMATCH: parent store tree missing: %s' % pbase)
        if kind == 'workflow' and ident == ep['id']:
            return pbase
        if agent_ident:
            emb_agent = pbase / 'agents' / validate_segment(agent_ident, 'agent id')
            if kind == 'agent' and ident == agent_ident:
                cand = emb_agent
            elif kind == 'workflow' and (emb_agent / 'workflow' / 'manifest.json').is_file():
                import json
                try:
                    wm = json.loads((emb_agent / 'workflow' / 'manifest.json').read_text(encoding='utf-8-sig'))
                except (OSError, ValueError):
                    wm = {}
                cand = (emb_agent / 'workflow') if wm.get('id') == ident else None
            elif kind == 'skill' and (emb_agent / 'skills' / ident / 'SHA256SUMS').is_file():
                cand = emb_agent / 'skills' / ident
            else:
                cand = None
            if cand is not None:
                res = cand.resolve()
                res.relative_to(pbase.resolve())
                if not res.is_dir() or is_reparse(cand):
                    raise ValueError('HASH_MISMATCH: embedded store member missing: %s' % cand)
                return res

    # Case 2: bundled inside a top-level isolated agent root
    if agent_ident and ('agent', agent_ident) in by_key and kind in ('workflow', 'skill'):
        abase = store_item_dir(sr, 'agent', agent_ident, by_key[('agent', agent_ident)])
        if abase.is_dir() and not is_reparse(abase):
            cand = None
            if kind == 'workflow' and (abase / 'workflow' / 'manifest.json').is_file():
                import json
                try:
                    wm = json.loads((abase / 'workflow' / 'manifest.json').read_text(encoding='utf-8-sig'))
                except (OSError, ValueError):
                    wm = {}
                if wm.get('id') == ident:
                    cand = abase / 'workflow'
            elif kind == 'skill' and (abase / 'skills' / ident / 'SHA256SUMS').is_file():
                cand = abase / 'skills' / ident
            if cand is not None:
                res = cand.resolve()
                res.relative_to(abase.resolve())
                if not res.is_dir() or is_reparse(cand):
                    raise ValueError('HASH_MISMATCH: bundled store member missing: %s' % cand)
                return res

    # Case 3: direct top-level rootResources entry
    if (kind, ident) in by_key:
        item = store_item_dir(sr, kind, ident, by_key[(kind, ident)])
        if not item.is_dir() or is_reparse(item):
            raise ValueError('HASH_MISMATCH: store tree missing or reparse: %s' % item)
        return item

    raise ValueError('HASH_MISMATCH: resource not materialized in platform store: %s:%s' % (kind, ident))
