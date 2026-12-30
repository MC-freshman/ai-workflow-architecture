# -*- coding: utf-8 -*-
"""Shared memory experience flywheel: D2 human TTY approval/reject/withdraw (Map 103 PD.2, #113 + E113-1..4).

Implements strictly 3 manual TTY commands under kernel.py (memory-approve / memory-reject /
memory-withdraw) with split 3-phase execution:
  - Phase 0 (no lock, 0 writes): sys.stdin.isatty() FIRST, then command-scoped static checks.
  - Phase A (in .memory.lock, independent commit): _check_memory_index + lazy expire.
  - Phase B (same lock, per-command branch): status/stale/policy/target checks, TTY confirm,
    atomic multi-file commit with byte-offset decisions.jsonl rollback on failure.

Never calls update_* scripts, never writes outside memory_root, never modifies bridge.py,
and introduces zero new schema error codes (all codes inside common.schema.json 22 unique codes).
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

from . import bootstrap
from . import memory_flywheel
from . import platform_paths
from . import readonly

_TITLE_FORBIDDEN_CHARS = frozenset(('`', '[', ']', '<', '>'))
_CONTROL_OTHER_RE = re.compile(r'[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]')
_FM_KEY_ORDER = (
    'kind',
    'status',
    'evidence_ref',
    'updated_at',
    'candidate_id',
    'source_run_id',
    'source_end',
)


def _mem_is_reparse_or_symlink(path_obj):
    if path_obj.is_symlink():
        return True
    try:
        st = os.lstat(str(path_obj))
    except OSError:
        return False
    return bool(stat.S_ISLNK(st.st_mode) or (getattr(st, 'st_file_attributes', 0) & 0x400))


def _mem_assert_safe_existing_file(memory_root, target, label='file'):
    ps = platform_paths._prepare_state()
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
    ps = platform_paths._prepare_state()
    if not isinstance(raw_title, str):
        raise ps.Reject('INVALID_REQUEST', '--title must be a string')
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_title):
        raise ps.Reject('INVALID_REQUEST', '--title must be single-line without control characters')
    title = raw_title.strip()
    if not (1 <= len(title) <= 120):
        raise ps.Reject('INVALID_REQUEST', '--title length after strip must be 1..120')
    if any(ch in _TITLE_FORBIDDEN_CHARS for ch in title):
        raise ps.Reject('INVALID_REQUEST', '--title must not contain [, ], <, >, or backtick')
    return title


def _mem_validate_reason_phase0(reason, required):
    ps = platform_paths._prepare_state()
    if reason is None:
        if required:
            raise ps.Reject('INVALID_REQUEST', '--reason is required (1..200 chars)')
        return None
    if not isinstance(reason, str) or not (1 <= len(reason) <= 200):
        raise ps.Reject('INVALID_REQUEST', '--reason length must be 1..200')
    if not memory_flywheel.R15_REASON.fullmatch(reason):
        raise ps.Reject('INVALID_REQUEST', '--reason must be single-line without control characters')
    return reason


def _mem_check_body_file_attrs_phase0(body_file):
    """Phase 0 checks ONLY path existence, regular file, non-symlink, and size <= 16384 (never reads content)."""
    ps = platform_paths._prepare_state()
    if not isinstance(body_file, str) or not body_file:
        raise ps.Reject('INVALID_REQUEST', '--body-file is required')
    bpath = Path(body_file)
    try:
        st = os.lstat(str(bpath))
    except OSError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file does not exist or cannot be stat: ' + str(exc)) from exc
    if stat.S_ISLNK(st.st_mode) or (getattr(st, 'st_file_attributes', 0) & 0x400):
        raise ps.Reject('INVALID_REQUEST', '--body-file must not be a symlink')
    if not stat.S_ISREG(st.st_mode):
        raise ps.Reject('INVALID_REQUEST', '--body-file must be a regular file')
    if st.st_size > memory_flywheel.MEM_MAX_BODY_BYTES:
        raise ps.Reject('INVALID_REQUEST', '--body-file exceeds 16384 bytes limit')
    return bpath


def _mem_read_body_file_phase_b(body_path):
    ps = platform_paths._prepare_state()
    try:
        st = os.lstat(str(body_path))
    except OSError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file unreadable: ' + str(exc)) from exc
    if stat.S_ISLNK(st.st_mode) or (getattr(st, 'st_file_attributes', 0) & 0x400) or (not stat.S_ISREG(st.st_mode)):
        raise ps.Reject('INVALID_REQUEST', '--body-file must be a regular non-symlink file')
    if st.st_size > memory_flywheel.MEM_MAX_BODY_BYTES:
        raise ps.Reject('INVALID_REQUEST', '--body-file exceeds 16384 bytes limit')
    try:
        raw = body_path.read_bytes()
    except OSError as exc:
        raise ps.Reject('INVALID_REQUEST', '--body-file read failed: ' + str(exc)) from exc
    if len(raw) > memory_flywheel.MEM_MAX_BODY_BYTES:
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
    err = memory_flywheel._mem_validate_evidence_file(ev, repo_root=repo_root)
    if err:
        return False
    base = Path(repo_root).resolve()
    cand = base / ev['path']
    if _mem_is_reparse_or_symlink(cand) or (not cand.is_file()):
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
        return None, None, None
    end_idx = norm.find('\n---\n', 4)
    sep_len = 5
    if end_idx == -1:
        end_idx = norm.find('\n---', 4)
        if end_idx == -1 or end_idx + 4 != len(norm):
            return None, None, None
        sep_len = 4
    fm_block = norm[4:end_idx]
    body_part = norm[end_idx + sep_len:]
    parsed = {}
    lines = fm_block.split('\n') if fm_block else []
    for line in lines:
        if ': ' not in line:
            continue
        k, v = line.split(': ', 1)
        parsed[k.strip()] = v
    return parsed, lines, body_part


def _mem_update_fm_lines(lines, updates):
    seen = set()
    out = []
    for line in lines:
        if ': ' in line:
            k, _ = line.split(': ', 1)
            key = k.strip()
            if key in updates:
                out.append(key + ': ' + updates[key])
                seen.add(key)
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen:
            out.append(k + ': ' + v)
    return out


def _mem_assert_fm_safe(val, label):
    ps = platform_paths._prepare_state()
    if (not isinstance(val, str)) or (': ' in val) or ('#' in val) or ('"' in val) or ("'" in val) or ('\n' in val) or ('\r' in val):
        raise ps.Reject('INVALID_REQUEST', 'front-matter value unsafe for %s' % label)


def _mem_render_card_bytes(kind, status, cid, run_id, source_end, ts, title, body_lf):
    ev_ref = 'share/memory/dreaming/candidates/%s.json' % cid
    values = {
        'kind': kind,
        'status': status,
        'evidence_ref': ev_ref,
        'updated_at': ts,
        'candidate_id': cid,
        'source_run_id': run_id,
        'source_end': source_end,
    }
    for k in _FM_KEY_ORDER:
        _mem_assert_fm_safe(values[k], k)
    fm_lines = ['---'] + ['%s: %s' % (k, values[k]) for k in _FM_KEY_ORDER] + ['---']
    text = '\n'.join(fm_lines) + '\n# ' + title + '\n\n' + body_lf
    return text.encode('utf-8')


def _mem_update_wiki_bytes(orig_bytes, ts, link_title, rel_link):
    """Update only wiki front-matter updated_at and append '- [<title>](<rel_link>)\\n'."""
    ps = platform_paths._prepare_state()
    if orig_bytes.startswith(b'\xef\xbb\xbf'):
        raise ps.Reject('INTEGRITY_MISMATCH', 'wiki page unexpectedly has UTF-8 BOM')
    text = orig_bytes.decode('utf-8')
    newline = '\r\n' if '\r\n' in text else '\n'
    fm, lines, body_part = _mem_split_front_matter(text)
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
    ps = platform_paths._prepare_state()
    if orig_bytes.startswith(b'\xef\xbb\xbf'):
        raise ps.Reject('INTEGRITY_MISMATCH', 'target card unexpectedly has UTF-8 BOM')
    text = orig_bytes.decode('utf-8')
    fm, lines, body_part = _mem_split_front_matter(text)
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
    for k, v in index_doc.items():
        if k not in ordered:
            ordered[k] = v
    ordered['pages'] = [
        dict(pg, links=list(pg.get('links') or [])) if isinstance(pg, dict) else pg
        for pg in (index_doc.get('pages') or [])
    ]
    return ordered


def _mem_confirm_tty(action, cid):
    ps = platform_paths._prepare_state()
    suffix = cid[-8:]
    prompt = 'Confirm %s %s (type full candidateId or last 8 chars "%s"): ' % (action, cid, suffix)
    try:
        answer = input(prompt)
    except (EOFError, KeyboardInterrupt) as exc:
        raise ps.Reject('REQUIRED_GATE_MISSING', 'confirmation aborted or EOF') from exc
    if answer not in (cid, suffix):
        raise ps.Reject('REQUIRED_GATE_MISSING', 'confirmation string mismatch')


def _mem_phase_b_commit(memory_root, writes, decision_row, expect_index_ok=True):
    """Atomic Phase B multi-file commit with rollback & decisions.jsonl byte-offset truncate."""
    ps = platform_paths._prepare_state()
    originals = []
    for path_obj, _ in writes:
        p = Path(path_obj)
        originals.append((p, p.read_bytes() if p.is_file() else None))
    dpath = memory_flywheel._mem_decisions_path(memory_root)
    dec_offset = dpath.stat().st_size if dpath.is_file() else 0
    applied = []
    dec_touched = False
    try:
        for (path_obj, new_bytes), (_, orig_bytes) in zip(writes, originals):
            memory_flywheel._mem_write_bytes_atomic(memory_root, path_obj, new_bytes)
            applied.append((Path(path_obj), orig_bytes))
        dec_touched = True
        memory_flywheel._mem_append_decisions(memory_root, [decision_row])
        for path_obj, new_bytes in writes:
            actual = Path(path_obj).read_bytes()
            if hashlib.sha256(actual).hexdigest() != hashlib.sha256(new_bytes).hexdigest():
                raise ps.Reject('INTEGRITY_MISMATCH', 'post-write sha256 verification failed: ' + str(path_obj))
        if expect_index_ok:
            post = readonly._check_memory_index(memory_root)
            if readonly._is_non_meta_mismatch(post):
                raise ps.Reject('INTEGRITY_MISMATCH', 'post-write index consistency check failed')
    except BaseException:
        if dec_touched:
            try:
                memory_flywheel._mem_truncate_decisions(memory_root, dec_offset)
            except OSError:
                pass
        for p, orig_bytes in reversed(applied):
            try:
                if orig_bytes is None:
                    if p.exists():
                        p.unlink()
                else:
                    memory_flywheel._mem_write_bytes_atomic(memory_root, p, orig_bytes)
            except OSError:
                pass
        raise


def _mem_run_manual_action(action, args, now_dt=None, repo_root=None):
    ps = platform_paths._prepare_state()
    prev_active = memory_flywheel._CAPTURE_ACTIVE
    memory_flywheel._CAPTURE_ACTIVE = True
    try:
        # Phase 0: FIRST check interactive TTY before any arg check, lock, or lazy expire.
        if sys.stdin.isatty() is not True:
            raise ps.Reject('REQUIRED_GATE_MISSING', 'interactive TTY is required for ' + ('memory-' + action))

        cid = getattr(args, 'candidate_id', None)
        if not isinstance(cid, str) or len(cid) != 26 or (not memory_flywheel.R1_CANDIDATE_ID.fullmatch(cid)):
            raise ps.Reject('INVALID_REQUEST', 'invalid --candidate-id format (expected R1 26 chars)')

        # Command-scoped Phase 0 static checks (E113-1).
        kind = topic = slug = title = body_path = reason = None
        if action == 'approve':
            kind = getattr(args, 'kind', None)
            if kind not in memory_flywheel.PROMOTE_KINDS:
                raise ps.Reject('INVALID_REQUEST', '--kind must be rule or trap')
            topic = getattr(args, 'topic', None)
            if not isinstance(topic, str) or (not memory_flywheel.R11_TOPIC.fullmatch(topic)):
                raise ps.Reject('INVALID_REQUEST', 'invalid --topic format (expected R11)')
            raw_slug = getattr(args, 'slug', None)
            slug = cid if raw_slug is None else raw_slug
            if not isinstance(slug, str) or (not memory_flywheel.R12_SLUG.fullmatch(slug)):
                raise ps.Reject('INVALID_REQUEST', 'invalid --slug format (expected R12)')
            title = _mem_validate_title_phase0(getattr(args, 'title', None))
            body_path = _mem_check_body_file_attrs_phase0(getattr(args, 'body_file', None))
        elif action == 'reject':
            reason = _mem_validate_reason_phase0(getattr(args, 'reason', None), required=False)
        elif action == 'withdraw':
            reason = _mem_validate_reason_phase0(getattr(args, 'reason', None), required=True)
        else:
            raise ps.Reject('INVALID_REQUEST', 'unknown memory action: ' + str(action))

        mroot = Path(getattr(args, 'memory_root', None) or readonly.MEMORY_ROOT)
        rroot = Path(repo_root) if repo_root is not None else bootstrap.BASE
        cur_dt = now_dt or datetime.now(timezone.utc)
        if cur_dt.tzinfo is not None:
            cur_dt = cur_dt.astimezone(timezone.utc)
        ts = memory_flywheel._mem_utc_now(cur_dt)

        # Phase A: under .memory.lock, independent commit (never rolled back by Phase B).
        with memory_flywheel._memory_lock(mroot):
            idx_res = readonly._check_memory_index(mroot)
            if readonly._is_non_meta_mismatch(idx_res) or (idx_res['data'] is None):
                raise ps.Reject('INTEGRITY_MISMATCH', 'memory index preflight failed: ' + idx_res.get('status', 'unknown'))
            index_doc = idx_res['data']
            forbidden_words = memory_flywheel._mem_forbidden_union(index_doc)

            # Independent Phase A lazy expiry commit.
            memory_flywheel._mem_lazy_expire_in_lock(mroot, now_dt=cur_dt, repo_root=rroot)

            # Phase B step 1: load candidate, status check, approve-only evidence re-check + mark_stale.
            doc, cpath = memory_flywheel._mem_load_candidate(mroot, cid, repo_root=rroot)
            old_status = doc['status']

            if action == 'approve':
                if old_status != 'proposed':
                    raise ps.Reject('REVISION_CONFLICT', 'memory-approve requires status=proposed, got ' + old_status)
                if doc.get('proposalCategory') not in memory_flywheel.PROMOTE_KINDS:
                    raise ps.Reject('INVALID_REQUEST', 'proposalCategory cannot be promoted via memory-approve: ' + str(doc.get('proposalCategory')))
                if doc['evidenceFile'] is not None and (not _mem_verify_evidence_live(doc['evidenceFile'], rroot)):
                    stale_doc = dict(
                        doc,
                        status='stale',
                        approver=None,
                        decidedAt=ts,
                        reason='evidence-missing-or-hash-mismatch',
                    )
                    stale_dec = {
                        'schema': memory_flywheel.DECISION_SCHEMA,
                        'action': 'mark_stale',
                        'candidateId': cid,
                        'fromStatus': 'proposed',
                        'toStatus': 'stale',
                        'decidedAt': ts,
                        'approver': None,
                        'reason': 'evidence-missing-or-hash-mismatch',
                        'priorPromotion': None,
                    }
                    # Independent commit; NEVER rolled back.
                    memory_flywheel._mem_write_bytes_atomic(
                        mroot,
                        cpath,
                        memory_flywheel._mem_serialize_json_lf(memory_flywheel._mem_ordered_candidate(stale_doc)),
                    )
                    memory_flywheel._mem_append_decisions(mroot, [stale_dec])
                    raise ps.Reject('INTEGRITY_MISMATCH', 'evidenceFile missing or hash mismatch; candidate marked stale')
            elif action == 'reject':
                if old_status not in ('proposed', 'stale'):
                    raise ps.Reject('REVISION_CONFLICT', 'memory-reject requires status in {proposed, stale}, got ' + old_status)
            elif action == 'withdraw':
                if old_status not in ('proposed', 'stale', 'promoted'):
                    raise ps.Reject('REVISION_CONFLICT', 'memory-withdraw requires status in {proposed, stale, promoted}, got ' + old_status)

            # Phase B step 2 & 3: per-command content/target checks & in-memory construction.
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
                pol_err = memory_flywheel._mem_check_text_policy(title, forbidden_words, label='title')
                if pol_err:
                    raise ps.Reject('INPUT_MISMATCH', pol_err)
                pol_err = memory_flywheel._mem_check_text_policy(body_lf, forbidden_words, label='body')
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

                card_bytes = _mem_render_card_bytes(
                    kind=kind,
                    status='confirmed',
                    cid=cid,
                    run_id=doc['runId'],
                    source_end=doc['sourceEnd'],
                    ts=ts,
                    title=title,
                    body_lf=body_lf,
                )
                card_sha = hashlib.sha256(card_bytes).hexdigest()
                wiki_bytes = _mem_update_wiki_bytes(wiki_path.read_bytes(), ts, title, '../notes/%s/%s.md' % (topic, slug))
                wiki_sha = hashlib.sha256(wiki_bytes).hexdigest()

                wiki_entry['sha256'] = wiki_sha
                wiki_entry['updatedAt'] = ts
                rel_link = '../notes/%s/%s.md' % (topic, slug)
                if rel_link not in wiki_entry['links']:
                    wiki_entry['links'].append(rel_link)
                new_idx['pages'].append({
                    'path': card_rel,
                    'sha256': card_sha,
                    'updatedAt': ts,
                    'links': [],
                })
                new_idx['updatedAt'] = ts
                idx_bytes = memory_flywheel._mem_serialize_json_lf(new_idx)

                prom_obj = {'kind': kind, 'topic': topic, 'cardPath': card_rel, 'wikiPath': wiki_rel}
                new_cand = dict(
                    doc,
                    status='promoted',
                    approver=memory_flywheel.MEM_APPROVER_HUMAN,
                    decidedAt=ts,
                    promotion=prom_obj,
                    reason=None,
                )
                dec_row = {
                    'schema': memory_flywheel.DECISION_SCHEMA,
                    'action': 'approve',
                    'candidateId': cid,
                    'fromStatus': 'proposed',
                    'toStatus': 'promoted',
                    'decidedAt': ts,
                    'approver': memory_flywheel.MEM_APPROVER_HUMAN,
                    'reason': None,
                    'priorPromotion': None,
                }
                writes = [
                    (card_path, card_bytes),
                    (wiki_path, wiki_bytes),
                    (mroot / 'index.json', idx_bytes),
                    (cpath, memory_flywheel._mem_serialize_json_lf(memory_flywheel._mem_ordered_candidate(new_cand))),
                ]
                resp.update({'status': 'promoted', 'cardPath': card_rel, 'wikiPath': wiki_rel})

            elif action == 'reject':
                if reason is not None:
                    pol_err = memory_flywheel._mem_check_text_policy(reason, forbidden_words, label='reason')
                    if pol_err:
                        raise ps.Reject('INPUT_MISMATCH', pol_err)
                new_cand = dict(
                    doc,
                    status='rejected',
                    approver=memory_flywheel.MEM_APPROVER_HUMAN,
                    decidedAt=ts,
                    reason=reason,
                )
                dec_row = {
                    'schema': memory_flywheel.DECISION_SCHEMA,
                    'action': 'reject',
                    'candidateId': cid,
                    'fromStatus': old_status,
                    'toStatus': 'rejected',
                    'decidedAt': ts,
                    'approver': memory_flywheel.MEM_APPROVER_HUMAN,
                    'reason': reason,
                    'priorPromotion': None,
                }
                writes = [
                    (cpath, memory_flywheel._mem_serialize_json_lf(memory_flywheel._mem_ordered_candidate(new_cand))),
                ]
                resp.update({'status': 'rejected'})

            elif action == 'withdraw':
                pol_err = memory_flywheel._mem_check_text_policy(reason, forbidden_words, label='reason')
                if pol_err:
                    raise ps.Reject('INPUT_MISMATCH', pol_err)
                if old_status == 'promoted':
                    prom = doc['promotion']
                    card_rel = prom['cardPath']
                    card_path = mroot / card_rel
                    if _mem_assert_safe_existing_file(mroot, card_path, 'promoted card') is None:
                        raise ps.Reject('INTEGRITY_MISMATCH', 'promoted target card missing: ' + card_rel)
                    orig_card_bytes = card_path.read_bytes()
                    fm, _, _ = _mem_split_front_matter(orig_card_bytes.decode('utf-8'))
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
                    idx_bytes = memory_flywheel._mem_serialize_json_lf(new_idx)

                    new_cand = dict(
                        doc,
                        status='withdrawn',
                        approver=memory_flywheel.MEM_APPROVER_HUMAN,
                        decidedAt=ts,
                        reason=reason,
                        # Preserve candidate.promotion per #113 §2.4 #8.
                        promotion=dict(prom),
                    )
                    dec_row = {
                        'schema': memory_flywheel.DECISION_SCHEMA,
                        'action': 'withdraw',
                        'candidateId': cid,
                        'fromStatus': 'promoted',
                        'toStatus': 'withdrawn',
                        'decidedAt': ts,
                        'approver': memory_flywheel.MEM_APPROVER_HUMAN,
                        'reason': reason,
                        'priorPromotion': dict(prom),
                    }
                    writes = [
                        (card_path, new_card_bytes),
                        (mroot / 'index.json', idx_bytes),
                        (cpath, memory_flywheel._mem_serialize_json_lf(memory_flywheel._mem_ordered_candidate(new_cand))),
                    ]
                    resp.update({'status': 'withdrawn', 'cardPath': card_rel})
                else:
                    new_cand = dict(
                        doc,
                        status='withdrawn',
                        approver=memory_flywheel.MEM_APPROVER_HUMAN,
                        decidedAt=ts,
                        reason=reason,
                    )
                    dec_row = {
                        'schema': memory_flywheel.DECISION_SCHEMA,
                        'action': 'withdraw',
                        'candidateId': cid,
                        'fromStatus': old_status,
                        'toStatus': 'withdrawn',
                        'decidedAt': ts,
                        'approver': memory_flywheel.MEM_APPROVER_HUMAN,
                        'reason': reason,
                        'priorPromotion': None,
                    }
                    writes = [
                        (cpath, memory_flywheel._mem_serialize_json_lf(memory_flywheel._mem_ordered_candidate(new_cand))),
                    ]
                    resp.update({'status': 'withdrawn'})

            # Validate constructed candidate and decision before prompting human.
            c_err = memory_flywheel._mem_validate_candidate(new_cand, repo_root=rroot)
            if c_err:
                raise ps.Reject('INVALID_REQUEST', 'constructed candidate invalid: ' + c_err)
            d_err = memory_flywheel._mem_validate_decision(dec_row)
            if d_err:
                raise ps.Reject('INVALID_REQUEST', 'constructed decision invalid: ' + d_err)

            # Phase B step 4: explicit TTY confirmation matching full candidateId or last 8 chars.
            _mem_confirm_tty(action, cid)

            # Phase B step 5: atomic commit + post-write sha256 + _check_memory_index.
            _mem_phase_b_commit(mroot, writes, dec_row, expect_index_ok=True)
            print(json.dumps(resp, ensure_ascii=False))
            return 0
    finally:
        memory_flywheel._CAPTURE_ACTIVE = prev_active


def cmd_memory_approve(args):
    return _mem_run_manual_action('approve', args)


def cmd_memory_reject(args):
    return _mem_run_manual_action('reject', args)


def cmd_memory_withdraw(args):
    return _mem_run_manual_action('withdraw', args)
