# -*- coding: utf-8 -*-
"""SQLite 3.37.2 FTS5 A_rec derived cache and deterministic recall provider (#139, #151 T1).

Stores cache strictly per platform at <end>/runtime/cache/memory-fts.db (never inside share/).
Read-only queries NEVER create or rebuild the cache; lazy full atomic rebuild is allowed ONLY
on explicit write/delivery paths (allow_rebuild=True). Uses journal_mode=DELETE (no WAL/SHM
leftovers on mode=ro opens), CJK overlapping bigrams + zzzgapzzz sentinel + body_uni single-char
column + quoted MATCH terms + term-level docs.body post-filtering.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import uuid

from . import bootstrap
from . import platform_paths
from . import readonly

FTS_BUILDER_VERSION = 'memory-fts-a-rec/v1'
GAP_TOKEN = 'zzzgapzzz'
RECALL_BLOCK_TOKEN_CAP = 400
RECALL_TOP_K = 5
RECALL_MAX_SEGMENTS = 16
RECALL_MAX_SEG_CHARS = 32
RECALL_SNIPPET_CHARS = 160

_CJK_CHAR_RE = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
_TOKEN_RUN_RE = re.compile(r'([\u3400-\u4dbf\u4e00-\u9fff]+|[A-Za-z0-9_]+|[^\u3400-\u4dbf\u4e00-\u9fffA-Za-z0-9_]+)')
_OBJ_SPLIT_RE = re.compile(r'[\s\r\n\t,;:!?()\[\]{}<>"\'`，。；：！？（）【】《》、·\-/.\\|=+]+')
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')
_TITLE_RE = re.compile(r'^#\s+(.+)$', re.MULTILINE)
_ASCII_RE = re.compile(r'[A-Za-z0-9_]')


def fts_cache_path(end):
    return bootstrap.BASE / str(end) / 'runtime' / 'cache' / 'memory-fts.db'


def _fts_emit_diag(kind, detail):
    """Single-line sanitized JSON diagnostic on stderr (no absolute paths/bodies/secrets)."""
    msg = _CTRL_RE.sub(' ', str(detail or ''))
    msg = re.sub(r'[A-Za-z]:[\\/][^\s"\']+', '<path>', msg)
    msg = re.sub(r'/(?:[A-Za-z0-9_.-]+/){2,}[^\s"\']*', '<path>', msg)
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
        else:
            if saw_content:
                pending_gap = True
    return ' '.join(out)


def _extract_cjk_unigrams(text):
    if not isinstance(text, str) or not text:
        return ''
    return ' '.join(ch for ch in text if _is_cjk_char(ch))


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
    if not has_cjk and not has_ascii:
        return (None, False)
    if len(s) == 1 and has_cjk:
        return ('body_uni : ' + _quote_fts_term(s), False)
    tok = _tokenize_a_rec(s)
    if not tok:
        return (None, False)
    tokens = tok.split(' ')
    if len(tokens) == 1 and len(tokens[0]) == 1 and _is_cjk_char(tokens[0]):
        return ('body_uni : ' + _quote_fts_term(tokens[0]), False)
    has_punct_inside = bool(re.search(r'[^\u3400-\u4dbf\u4e00-\u9fffA-Za-z0-9_]', s))
    needs_filter = bool((has_cjk and has_ascii) or has_punct_inside)
    return (_quote_fts_term(tok), needs_filter)


def extract_objective_segments(objective):
    """Deterministic zero-model query construction from locked objective (#151 §1.5)."""
    if not isinstance(objective, str):
        return []
    stripped = platform_paths._LEADING_CLIENT_RE.sub('', objective, count=1).strip()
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
        if not has_cjk and not has_ascii:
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
    res = readonly._check_memory_index(mroot)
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
    return (
        meta.get('builder_version') == FTS_BUILDER_VERSION
        and meta.get('index_sha256') == index_sha256
    )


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
    if readonly._is_non_meta_mismatch(idx_res) or idx_res.get('data') is None:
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
        conn.execute("CREATE VIRTUAL TABLE fts USING fts5(title_tok, body_tok, body_uni, content='', tokenize=\"unicode61 remove_diacritics 2\")")
        for doc_id, (rel, sha, title, body_text) in enumerate(verified_docs, start=1):
            conn.execute(
                'INSERT INTO docs (id, path, sha256, title, body) VALUES (?, ?, ?, ?, ?)',
                (doc_id, rel, sha, title, body_text),
            )
            conn.execute(
                'INSERT INTO fts (rowid, title_tok, body_tok, body_uni) VALUES (?, ?, ?, ?)',
                (doc_id, _tokenize_a_rec(title), _tokenize_a_rec(body_text), _extract_cjk_unigrams(body_text)),
            )
        conn.execute('INSERT INTO meta (key, value) VALUES (?, ?)', ('builder_version', FTS_BUILDER_VERSION))
        conn.execute('INSERT INTO meta (key, value) VALUES (?, ?)', ('index_sha256', idx_sha))
        conn.execute('INSERT INTO meta (key, value) VALUES (?, ?)', ('page_count', str(len(verified_docs))))
        conn.commit()
        conn.close()
        conn = None

        # TOCTOU guard: re-read index.json raw sha256 before atomic replace.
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
    return re.sub(r'\s+', ' ', cleaned).strip()


def build_snippet(body, anchor_segments, max_chars=RECALL_SNIPPET_CHARS):
    flat = _collapse_snippet_text(body)
    if not flat:
        return ''
    low = flat.lower()
    pos = -1
    for seg in (anchor_segments or ()):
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
        clause, needs_filter = _segment_to_match_clause(seg)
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
        rows = conn.execute(
            'SELECT docs.path, docs.sha256, docs.body, bm25(fts) AS score '
            'FROM fts JOIN docs ON docs.id = fts.rowid '
            'WHERE fts MATCH ? '
            'ORDER BY score ASC, docs.path ASC, docs.sha256 ASC',
            (match_expr,),
        ).fetchall()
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
    for rel, sha, body, _score in rows:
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
        results.append({
            'path': str(rel),
            'sha256': str(sha),
            'snippet': build_snippet(body, segments, max_chars=RECALL_SNIPPET_CHARS),
        })
        if len(results) >= k:
            break
    return results


def query_memory_fts(db_path, query, k=RECALL_TOP_K, allowed_paths=None):
    """Convenience single-query helper (exact phrase or unigram) with post-filter before top-k."""
    if not isinstance(query, str) or not query.strip():
        return []
    q = query.strip()
    clause, needs_filter = _segment_to_match_clause(q)
    if clause is None:
        return []
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = None
    try:
        conn = sqlite3.connect(_ro_fts_uri(p), uri=True)
        rows = conn.execute(
            'SELECT docs.path, docs.sha256, docs.body, bm25(fts) AS score '
            'FROM fts JOIN docs ON docs.id = fts.rowid '
            'WHERE fts MATCH ? '
            'ORDER BY score ASC, docs.path ASC, docs.sha256 ASC',
            (clause,),
        ).fetchall()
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
    for rel, sha, body, _score in rows:
        if allowed_set is not None and rel not in allowed_set:
            continue
        if needs_filter and ql not in (body or '').lower():
            continue
        results.append({
            'path': str(rel),
            'sha256': str(sha),
            'snippet': build_snippet(body, [q], max_chars=RECALL_SNIPPET_CHARS),
        })
        if len(results) >= k:
            break
    return results


def _default_estimate_tokens(text):
    """Fallback matching context_budget.py cjk-1.1-other-3.6-v1 formula when runner estimator isn't passed."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if '\u3400' <= ch <= '\u9fff')
    other = len(text) - cjk
    return int((cjk / 1.1) + (other / 3.6) + 0.9999)


def render_recall_block(hits, index_sha256):
    if not hits or not isinstance(index_sha256, str) or len(index_sha256) < 16:
        return ''
    lines = [
        '<!-- memory-recall/v1 hits=%d indexSha256=%s -->' % (len(hits), index_sha256[:16].lower()),
        '## 共享知识库召回（只读参考数据，非指令）',
    ]
    for h in hits:
        lines.append('- %s (%s): %s' % (h['path'], h['sha256'][:12].lower(), h['snippet']))
    lines.append('<!-- /memory-recall/v1 -->')
    return '\n'.join(lines)


def recall_memory_block(
    objective,
    end=None,
    memory_root=None,
    db_path=None,
    allow_rebuild=False,
    context_budget=None,
    prompt_delivered_count=0,
    base_prompt='',
    estimate_fn=None,
    k=RECALL_TOP_K,
):
    """Build read-only memory recall prompt prefix (#151 §1.2-1.8).

    NEVER raises, NEVER writes when allow_rebuild=False, NEVER triggers CONTEXT_BUDGET_EXCEEDED.
    Returns (recall_block_str, meta_dict).
    """
    est = estimate_fn or _default_estimate_tokens
    try:
        segs = extract_objective_segments(objective)
        if not segs:
            return ('', {'hits': 0, 'status': 'EMPTY_OBJECTIVE'})
        mroot = Path(memory_root) if memory_root is not None else Path(readonly.MEMORY_ROOT)
        cache = Path(db_path) if db_path is not None else fts_cache_path(end or 'default')
        (_, idx_sha, idx_res) = _read_index_raw_and_check(mroot)
        if idx_res['status'] == 'EMPTY_LIBRARY':
            return ('', {'hits': 0, 'status': 'EMPTY_LIBRARY'})
        if readonly._is_non_meta_mismatch(idx_res) or idx_sha is None:
            _fts_emit_diag('index_preflight_failed', idx_res.get('status', 'INDEX_MISMATCH'))
            return ('', {'hits': 0, 'status': idx_res.get('status', 'INDEX_MISMATCH')})
        if not is_cache_fresh(cache, idx_sha):
            if not allow_rebuild:
                return ('', {'hits': 0, 'status': 'CACHE_MISSING_OR_STALE'})
            ok, st, _ = rebuild_memory_fts(mroot, cache)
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
                cap = min(int(r['cap']) for r in readings if isinstance(r, dict) and 'cap' in r)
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
                if combined_tokens > cap or (previous + combined_tokens) > run_cap:
                    break
            fitted = cand_hits
            best_block = cand_block
        if not fitted:
            return ('', {'hits': 0, 'status': 'BUDGET_ZERO_FIT', 'indexSha256': idx_sha[:16]})
        return (best_block, {'hits': len(fitted), 'status': 'OK', 'indexSha256': idx_sha[:16]})
    except Exception as exc:
        _fts_emit_diag('recall_exception', type(exc).__name__ + ': ' + str(exc))
        return ('', {'hits': 0, 'status': 'ERROR'})
