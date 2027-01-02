# -*- coding: utf-8 -*-
"""Shared memory experience flywheel: D1 capture/state/lock/expiry (Map 103 PD.1, #113 + E113-1..4).

Self-contained schemas (ai-memory-candidate/v1, ai-memory-decision/v1) and validators live here
so runtime-contracts/ stays untouched. Uses ps._acquire/_release(stale_seconds=30) directly
without modifying project_state.py. Never reads <platform>/runtime/runs/, never hooks read-only
queries, never calls update_* scripts, and always writes UTF-8 no-BOM LF via binary mode.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time
import uuid

from . import bootstrap
from . import platform_paths
from . import readonly

CANDIDATE_SCHEMA = 'ai-memory-candidate/v2'
DECISION_SCHEMA = 'ai-memory-decision/v1'
ASSET_PROPOSAL_SCHEMA = 'ai-asset-proposal/v1'
ASSET_PROPOSAL_TARGET_KINDS = ('skill', 'workflow', 'eval')
ASSET_PROPOSAL_KEYS = ('proposalId', 'targetKind', 'summary', 'evidenceRefs', 'status', 'createdAt', 'readOnly')
R_PROPOSAL_ID = re.compile(r'^ap-[0-9a-f]{16}$')
R_REL_POSIX_REF = re.compile(r'^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$')
MEM_QUEUE_CAP = 50
MEM_RUN_CAP = 3
MEM_TTL_SECONDS = 14 * 86400
MEM_MAX_BODY_BYTES = 16384
MEM_LOCK_STALE_SECONDS = 30
MEM_MAX_OCCURRENCES = 999999
MEM_MAX_ATTEMPT = 10000
MEM_APPROVER_HUMAN = 'tty-human'

BUILTIN_FORBIDDEN = (
    'password', 'passwd', 'secret', 'token', 'credential',
    'api_key', 'private key', '凭据', '私有会话', 'session transcript', 'cookie',
)

SIGNAL_KINDS = ('run_failed', 'stopped', 'manual_correction')
CANDIDATE_STATUSES = ('proposed', 'promoted', 'rejected', 'expired', 'stale', 'withdrawn')
DECISION_ACTIONS = ('approve', 'reject', 'withdraw', 'expire', 'mark_stale')
PROMOTE_KINDS = ('rule', 'trap')
PROPOSAL_CATEGORIES = ('rule', 'trap', 'subgraph', 'repair-pattern')

CANDIDATE_KEYS = (
    'schema', 'candidateId', 'signalKind', 'sourceEnd', 'runId',
    'hadRepair', 'maxAttempt', 'evidenceFile', 'summarySha256', 'signature',
    'occurrences', 'firstSeen', 'lastSeen', 'status', 'approver',
    'decidedAt', 'promotion', 'reason', 'evalTags', 'proposalCategory',
)
DECISION_KEYS = (
    'schema', 'action', 'candidateId', 'fromStatus', 'toStatus',
    'decidedAt', 'approver', 'reason', 'priorPromotion',
)
SIGNATURE_KEYS = ('signalKind', 'errorCode', 'workflowId', 'stageId', 'hadRepair')
PROMOTION_KEYS = ('kind', 'topic', 'cardPath', 'wikiPath')
EVIDENCE_FILE_KEYS = ('path', 'sha256')

LEGAL_ACTION_TRANSITIONS = {
    'approve': {('proposed', 'promoted')},
    'reject': {('proposed', 'rejected'), ('stale', 'rejected')},
    'withdraw': {('proposed', 'withdrawn'), ('stale', 'withdrawn'), ('promoted', 'withdrawn')},
    'expire': {('proposed', 'expired'), ('stale', 'expired')},
    'mark_stale': {('proposed', 'stale')},
}

R1_CANDIDATE_ID = re.compile(r'^mc-[0-9]{14}-[0-9a-f]{8}$')
R3_SOURCE_END = re.compile(r'^[a-z][a-z0-9-]{1,31}$')
R4_RUN_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')
R5_ERROR_CODE = re.compile(r'^[A-Z][A-Z0-9_]{1,63}$')
R6_IDENT_OR_NONE = re.compile(r'^(?:__none__|[A-Za-z0-9][A-Za-z0-9_.-]{0,63})$')
R7_SHA256 = re.compile(r'^[0-9a-f]{64}$')
R8_UTC_TS = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$')
R9_EVIDENCE_PATH = re.compile(r'^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$')
R10_EVAL_TAG = re.compile(r'^[a-z0-9][a-z0-9-]{0,31}$')
R11_TOPIC = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
R12_SLUG = re.compile(r'^[a-z0-9][a-z0-9-]{2,63}$')
R13_CARD_PATH = re.compile(r'^notes/[a-z0-9][a-z0-9-]{0,63}/[a-z0-9][a-z0-9-]{2,63}\.md$')
R14_WIKI_PATH = re.compile(r'^wiki/[a-z0-9][a-z0-9-]{0,63}\.md$')
R15_REASON = re.compile(r'^[^\x00-\x1f\x7f]+$')

_DRIVE_PATH_RE = re.compile(r'(?:^|[\s\'"`(])([A-Za-z]:[\\/])')
_ABS_POSIX_RE = re.compile(r'(?:^|[\s\'"`(])/(?:[A-Za-z0-9_.-]+/)')
_TILDE_RE = re.compile(r'(?:^|[\s\'"`(])~(?:[\\/]|$)')
_DOTDOT_RE = re.compile(r'(?:^|[\\/\s\'"`(])\.\.(?:[\\/\s\'"`)]|$)')
_RUNTIME_SEG_RE = re.compile(r'(?:^|[\\/\s\'"`(])runtime(?:[\\/\s\'"`)]|$)', re.IGNORECASE)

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
    ps = platform_paths._prepare_state()
    mroot = Path(memory_root).resolve()
    tpath = Path(target)
    if tpath.is_symlink():
        raise ps.Reject('INVALID_REQUEST', 'memory write target must not be a symlink: ' + str(target))
    for anc in [tpath] + list(tpath.parents):
        if anc.exists() or anc.is_symlink():
            st = os.lstat(str(anc))
            if anc.is_symlink() or (getattr(st, 'st_file_attributes', 0) & 0x400):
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
    if not isinstance(p, str) or not (1 <= len(p) <= 240) or (not R9_EVIDENCE_PATH.fullmatch(p)):
        return 'evidenceFile.path invalid format'
    if not isinstance(sha, str) or (not R7_SHA256.fullmatch(sha)):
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
                if anc.is_symlink() or (getattr(st, 'st_file_attributes', 0) & 0x400):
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
    if not isinstance(prom.get('topic'), str) or (not R11_TOPIC.fullmatch(prom['topic'])):
        return 'promotion.topic invalid'
    if not isinstance(prom.get('cardPath'), str) or (not R13_CARD_PATH.fullmatch(prom['cardPath'])):
        return 'promotion.cardPath invalid'
    if not isinstance(prom.get('wikiPath'), str) or (not R14_WIKI_PATH.fullmatch(prom['wikiPath'])):
        return 'promotion.wikiPath invalid'
    return None


def _mem_compute_summary_sha256(doc):
    sig = doc['signature']
    flat = {
        'signalKind': doc['signalKind'],
        'errorCode': sig['errorCode'],
        'workflowId': sig['workflowId'],
        'stageId': sig['stageId'],
        'hadRepair': doc['hadRepair'],
        'maxAttempt': doc['maxAttempt'],
        'sourceEnd': doc['sourceEnd'],
        'runId': doc['runId'],
        'evidenceFile': doc['evidenceFile'],
    }
    raw = json.dumps(flat, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _mem_legal_platforms():
    try:
        cmap = platform_paths._client_map()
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
    if not isinstance(se, str) or (not R3_SOURCE_END.fullmatch(se)) or se not in plats:
        return 'sourceEnd invalid or unregistered'
    if not isinstance(doc.get('runId'), str) or (not R4_RUN_ID.fullmatch(doc['runId'])):
        return 'runId invalid'
    hr = doc.get('hadRepair')
    if not isinstance(hr, bool):
        return 'hadRepair must be boolean'
    ma = doc.get('maxAttempt')
    if not _mem_is_int(ma) or not (1 <= ma <= MEM_MAX_ATTEMPT):
        return 'maxAttempt must be integer 1..10000'
    if (hr is False and ma != 1) or (hr is True and ma < 2):
        return 'hadRepair/maxAttempt cross-invariant violated'
    ev_err = _mem_validate_evidence_file(doc.get('evidenceFile'), repo_root=repo_root)
    if ev_err:
        return ev_err
    sig = doc.get('signature')
    if not isinstance(sig, dict) or set(sig.keys()) != set(SIGNATURE_KEYS):
        return 'signature keys mismatch'
    if sig.get('signalKind') != sk or sig.get('hadRepair') != hr:
        return 'signature top-level cross-invariant violated'
    if not isinstance(sig.get('errorCode'), str) or (not R5_ERROR_CODE.fullmatch(sig['errorCode'])):
        return 'signature.errorCode invalid'
    if not isinstance(sig.get('workflowId'), str) or (not R6_IDENT_OR_NONE.fullmatch(sig['workflowId'])):
        return 'signature.workflowId invalid'
    if not isinstance(sig.get('stageId'), str) or (not R6_IDENT_OR_NONE.fullmatch(sig['stageId'])):
        return 'signature.stageId invalid'
    if not isinstance(doc.get('summarySha256'), str) or (not R7_SHA256.fullmatch(doc['summarySha256'])):
        return 'summarySha256 invalid format'
    if verify_sha and doc['summarySha256'] != _mem_compute_summary_sha256(doc):
        return 'summarySha256 mismatch'
    occ = doc.get('occurrences')
    if not _mem_is_int(occ) or not (1 <= occ <= MEM_MAX_OCCURRENCES):
        return 'occurrences out of range'
    if not isinstance(doc.get('firstSeen'), str) or (not R8_UTC_TS.fullmatch(doc['firstSeen'])):
        return 'firstSeen invalid UTC timestamp'
    if not isinstance(doc.get('lastSeen'), str) or (not R8_UTC_TS.fullmatch(doc['lastSeen'])):
        return 'lastSeen invalid UTC timestamp'
    status = doc.get('status')
    if status not in CANDIDATE_STATUSES:
        return 'status invalid'
    approver = doc.get('approver')
    if approver is not None and approver != MEM_APPROVER_HUMAN:
        return 'approver invalid'
    decided_at = doc.get('decidedAt')
    if decided_at is not None and (not isinstance(decided_at, str) or (not R8_UTC_TS.fullmatch(decided_at))):
        return 'decidedAt invalid'
    prom_err = _mem_validate_promotion(doc.get('promotion'))
    if prom_err:
        return prom_err
    reason = doc.get('reason')
    if reason is not None:
        if not isinstance(reason, str) or not (1 <= len(reason) <= 200) or (not R15_REASON.fullmatch(reason)):
            return 'reason invalid'
    etags = doc.get('evalTags')
    if not isinstance(etags, list) or len(etags) > 8 or len(set(etags)) != len(etags):
        return 'evalTags invalid list'
    for tag in etags:
        if not isinstance(tag, str) or (not R10_EVAL_TAG.fullmatch(tag)):
            return 'evalTags item invalid'
    if doc.get('proposalCategory') not in PROPOSAL_CATEGORIES:
        return 'proposalCategory invalid'
    if status == 'proposed':
        if approver is not None or decided_at is not None or doc.get('promotion') is not None or reason is not None:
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
    frm, to = doc.get('fromStatus'), doc.get('toStatus')
    if (frm, to) not in LEGAL_ACTION_TRANSITIONS[action]:
        return 'decision transition illegal: %s %s->%s' % (action, frm, to)
    if not isinstance(doc.get('decidedAt'), str) or (not R8_UTC_TS.fullmatch(doc['decidedAt'])):
        return 'decision decidedAt invalid'
    approver = doc.get('approver')
    if action in ('approve', 'reject', 'withdraw'):
        if approver != MEM_APPROVER_HUMAN:
            return 'manual decision approver must be tty-human'
    else:
        if approver is not None:
            return 'automatic decision approver must be null'
    reason = doc.get('reason')
    if action == 'approve' and reason is not None:
        return 'approve reason must be null'
    if action == 'expire' and reason != 'ttl-expired':
        return 'expire reason must be ttl-expired'
    if action == 'mark_stale' and reason != 'evidence-missing-or-hash-mismatch':
        return 'mark_stale reason must be evidence-missing-or-hash-mismatch'
    if action == 'withdraw' and (not isinstance(reason, str) or not (1 <= len(reason) <= 200) or (not R15_REASON.fullmatch(reason))):
        return 'withdraw reason required 1..200'
    if action == 'reject' and reason is not None:
        if not isinstance(reason, str) or not (1 <= len(reason) <= 200) or (not R15_REASON.fullmatch(reason)):
            return 'reject reason invalid'
    pp = doc.get('priorPromotion')
    if action == 'withdraw' and frm == 'promoted':
        if pp is None or _mem_validate_promotion(pp):
            return 'promoted withdraw must carry priorPromotion'
    else:
        if pp is not None:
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
    ps = platform_paths._prepare_state()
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
    for idx, line in enumerate(raw.decode('utf-8').splitlines(), start=1):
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
    payload = b''.join(_mem_serialize_jsonl_line(_mem_ordered_decision(r)) for r in rows)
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
    return {
        'path': str(target),
        'error': str(exc),
        'code': getattr(exc, 'code', None) or type(exc).__name__,
    }


def _mem_apply(memory_root, writes, decision_row=None, expect_index_ok=True):
    """Atomic multi-file apply with rollback; rollback failures surface as rollbackErrors.

    Applies writes in order, optionally appends one decisions.jsonl row, verifies bytes and
    (when expect_index_ok) index consistency. On any failure, truncates decisions.jsonl and
    restores prior bytes. Rollback failures are never swallowed: they are collected as
    structured {path, error, code} records on exc.rollbackErrors and in the message so dirty
    state remains visible.
    """
    ps = platform_paths._prepare_state()
    writes = list(writes)
    originals = []
    for path_obj, _ in writes:
        p = Path(path_obj)
        originals.append((p, p.read_bytes() if p.is_file() else None))
    dpath = _mem_decisions_path(memory_root)
    dec_offset = dpath.stat().st_size if dpath.is_file() else 0
    applied = []
    dec_touched = False
    failure = None
    try:
        for (path_obj, new_bytes), (_, orig_bytes) in zip(writes, originals):
            _mem_write_bytes_atomic(memory_root, path_obj, new_bytes)
            applied.append((Path(path_obj), orig_bytes))
        if decision_row is not None:
            dec_touched = True
            _mem_append_decisions(memory_root, [decision_row])
        for path_obj, new_bytes in writes:
            actual = Path(path_obj).read_bytes()
            if hashlib.sha256(actual).hexdigest() != hashlib.sha256(new_bytes).hexdigest():
                raise ps.Reject('INTEGRITY_MISMATCH', 'post-write sha256 verification failed: ' + str(path_obj))
        if expect_index_ok:
            post = readonly._check_memory_index(memory_root)
            if readonly._is_non_meta_mismatch(post):
                raise ps.Reject('INTEGRITY_MISMATCH', 'post-write index consistency check failed')
    except BaseException as exc:
        failure = exc
    if failure is None:
        return {'ok': True, 'decisionsOffset': dec_offset, 'written': [str(Path(p)) for p, _ in writes]}
    rollback_errors = []
    if dec_touched:
        try:
            _mem_truncate_decisions(memory_root, dec_offset)
        except BaseException as exc:
            rollback_errors.append(_mem_rollback_record(dpath, exc))
    for p, orig_bytes in reversed(applied):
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
    ps = platform_paths._prepare_state()
    if not isinstance(cid, str) or (not R1_CANDIDATE_ID.fullmatch(cid)):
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
    return doc, cpath


@contextmanager
def _memory_lock(memory_root, tries=80, delay=0.02):
    """Direct reuse of ps._acquire / ps._release with stale_seconds=30 (E113-3)."""
    ps = platform_paths._prepare_state()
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
        doc, path = _mem_load_candidate(memory_root, cid, repo_root=repo_root)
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
    for doc, path in _mem_list_candidates(memory_root, repo_root=repo_root):
        if doc['status'] not in ('proposed', 'stale'):
            continue
        last_dt = _mem_parse_utc(doc['lastSeen'])
        if last_dt is not None and (cur_dt - last_dt).total_seconds() > MEM_TTL_SECONDS:
            old_status = doc['status']
            updated = dict(doc, status='expired', approver=None, decidedAt=ts, reason='ttl-expired')
            dec = {
                'schema': DECISION_SCHEMA,
                'action': 'expire',
                'candidateId': doc['candidateId'],
                'fromStatus': old_status,
                'toStatus': 'expired',
                'decidedAt': ts,
                'approver': None,
                'reason': 'ttl-expired',
                'priorPromotion': None,
            }
            to_expire.append((path, updated, dec))
    if not to_expire:
        return []
    decisions = []
    for path, updated, dec in to_expire:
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
    vals = [doc['schema'], doc['candidateId'], doc['signalKind'], doc['sourceEnd'], doc['runId'],
            doc['summarySha256'], doc['firstSeen'], doc['lastSeen'], doc['status']]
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
    text = re.sub(r'[\x00-\x1f\x7f]', ' ', str(detail or ''))
    text = re.sub(r'[A-Za-z]:[\\/][^\s"\']+', '<path>', text)
    text = re.sub(r'/(?:[A-Za-z0-9_.-]+/){2,}[^\s"\']*', '<path>', text)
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
    if not isinstance(summary, str) or not (1 <= len(summary) <= 2000) or re.search(r'[\x00-\x1f\x7f]', summary):
        return 'summary invalid'
    refs = doc.get('evidenceRefs')
    if not isinstance(refs, list) or len(refs) > 16:
        return 'evidenceRefs invalid list'
    for r in refs:
        if not isinstance(r, str) or not r or not R_REL_POSIX_REF.fullmatch(r):
            return 'evidenceRefs item invalid'
        if r.startswith('/') or '\\' in r or ':' in r or any(seg in ('', '.', '..') for seg in r.split('/')):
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
    ps = platform_paths._prepare_state()
    if run_status not in ('succeeded', 'failed', 'stopped'):
        raise ps.Reject('INVALID_REQUEST', 'asset proposal allowed only after run reaches terminal status')
    if not isinstance(run_id, str) or not R4_RUN_ID.fullmatch(run_id) or '/' in run_id or '\\' in run_id:
        raise ps.Reject('INVALID_REQUEST', 'invalid runId for asset proposal')
    if not isinstance(proposal_id, str) or not R_PROPOSAL_ID.fullmatch(proposal_id):
        raise ps.Reject('INVALID_REQUEST', 'invalid proposalId for asset proposal')
    run_dir = (Path(runs_root) / run_id)
    for anc in (Path(runs_root), run_dir, run_dir / 'proposals'):
        if anc.exists() or anc.is_symlink():
            st = os.lstat(str(anc))
            if anc.is_symlink() or (getattr(st, 'st_file_attributes', 0) & 0x400):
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
        top_is_stopped_err = (top_status == 'stopped' and isinstance(top_err, dict) and bool(top_err))
        if top_status != 'failed' and not top_is_stopped_err:
            return counts

        mroot = Path(memory_root) if memory_root is not None else Path(readonly.MEMORY_ROOT)
        rroot = Path(repo_root) if repo_root is not None else bootstrap.BASE
        cur_dt = now_dt or datetime.now(timezone.utc)
        if cur_dt.tzinfo is not None:
            cur_dt = cur_dt.astimezone(timezone.utc)
        ts = _mem_utc_now(cur_dt)

        # Acquire lock with short bounded retry; timeout counts as skippedRejectedByPolicy.
        with _memory_lock(mroot, tries=20, delay=0.02):
            idx_res = readonly._check_memory_index(mroot)
            if readonly._is_non_meta_mismatch(idx_res):
                counts['skippedRejectedByPolicy'] += 1
                if isinstance(diag, dict):
                    diag['errorType'] = 'IndexPreflightFailed'
                    diag['summary'] = _mem_sanitize_diag(idx_res.get('status', 'INDEX_MISMATCH'))
                return counts
            index_doc = idx_res['data']
            forbidden_words = _mem_forbidden_union(index_doc)

            # Phase A lazy expiry inside lock before counting active proposed queue.
            _mem_lazy_expire_in_lock(mroot, now_dt=cur_dt, repo_root=rroot)

            entries = _mem_list_candidates(mroot, repo_root=rroot)
            all_docs = [d for d, _ in entries]
            proposed_by_sig = {}
            proposed_count = 0
            for doc, path in entries:
                if doc['status'] == 'proposed':
                    proposed_count += 1
                    proposed_by_sig[(_mem_sig_tuple(doc), doc['proposalCategory'])] = (doc, path)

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
            existing_for_run = sum(1 for d in all_docs if d['sourceEnd'] == source_end and d['runId'] == run_id)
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
                sig_obj = {
                    'signalKind': sig_kind,
                    'errorCode': _mem_normalize_code(raw_err_code),
                    'workflowId': _mem_normalize_ident(item.get('workflowId')),
                    'stageId': _mem_normalize_ident(item.get('stageId')),
                    'hadRepair': had_repair,
                }
                cand = {
                    'schema': CANDIDATE_SCHEMA,
                    'candidateId': _mem_new_candidate_id(cur_dt),
                    'signalKind': sig_kind,
                    'sourceEnd': source_end,
                    'runId': run_id,
                    'hadRepair': had_repair,
                    'maxAttempt': max_attempt,
                    'evidenceFile': ev_file,
                    'summarySha256': '',
                    'signature': sig_obj,
                    'occurrences': 1,
                    'firstSeen': ts,
                    'lastSeen': ts,
                    'status': 'proposed',
                    'approver': None,
                    'decidedAt': None,
                    'promotion': None,
                    'reason': None,
                    'evalTags': eval_tags,
                    'proposalCategory': prop_cat,
                }
                cand['summarySha256'] = _mem_compute_summary_sha256(cand)
                val_err = _mem_validate_candidate(cand, repo_root=rroot)
                if val_err:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                if any(_mem_contains_forbidden(s, forbidden_words) is not None for s in _mem_candidate_strings(cand)):
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                # Check merge first (isolated by proposalCategory; allowed even when queue == 50!).
                sig_key = (_mem_sig_tuple(cand), cand['proposalCategory'])
                if sig_key in proposed_by_sig:
                    old_doc, old_path = proposed_by_sig[sig_key]
                    old_last = _mem_parse_utc(old_doc['lastSeen'])
                    new_last = ts if (old_last is None or cur_dt >= old_last) else old_doc['lastSeen']
                    merged_doc = dict(
                        old_doc,
                        occurrences=min(old_doc['occurrences'] + 1, MEM_MAX_OCCURRENCES),
                        lastSeen=new_last,
                    )
                    _mem_write_bytes_atomic(mroot, old_path, _mem_serialize_json_lf(_mem_ordered_candidate(merged_doc)))
                    proposed_by_sig[sig_key] = (merged_doc, old_path)
                    counts['merged'] += 1
                    continue
                # New candidate checks: queue cap 50, single-run cap 3.
                if proposed_count >= MEM_QUEUE_CAP:
                    counts['skippedQueueFull'] += 1
                    continue
                if existing_for_run + run_created >= MEM_RUN_CAP:
                    counts['skippedRejectedByPolicy'] += 1
                    continue
                # Ensure unique candidateId even under rapid calls in same second.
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
