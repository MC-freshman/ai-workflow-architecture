# -*- coding: utf-8 -*-
"""Pure-Python validators and CAS writer for the 5 new runtime evidence/receipt envelopes (#145/#146).

Runtime engine validates envelopes strictly via closed keysets/types/regexes without reading
tool/repo-lint/schemas/ at commit time. Tests verify 100% parity against Draft202012Validator.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z')
HEX64_RE = re.compile(r'^[0-9a-f]{64}\Z')
PLAT_RE = re.compile(r'^[a-z][a-z0-9-]{1,30}\Z')
REL_PATH_RE = re.compile(
    r'^(?!/)(?!.*\\)(?!.*:)(?!.*(?:^|/)\.\.?(?:/|$))(?!.*//)(?!.*[. ](?:/|$))[^\x00-\x1f]+(?<!/)\Z'
)
MAX_SAFE_INT = 9007199254740991


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_id(v: Any) -> bool:
    return isinstance(v, str) and bool(ID_RE.fullmatch(v))


def _is_hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _is_rel_path(v: Any) -> bool:
    return isinstance(v, str) and bool(REL_PATH_RE.fullmatch(v))


def _is_file_ref(v: Any) -> bool:
    if not isinstance(v, dict) or set(v.keys()) != {'path', 'sha256', 'size'}:
        return False
    return _is_rel_path(v.get('path')) and _is_hex64(v.get('sha256')) and _is_int(v.get('size')) and 0 <= v['size'] <= MAX_SAFE_INT


def validate_interrupt_raised(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {'schema', 'runId', 'interruptId', 'nodeId', 'superstep'}:
        return 'interrupt-raised keys mismatch'
    if doc.get('schema') != 'ai-run-interrupt-raised/v1':
        return 'interrupt-raised schema mismatch'
    if not _is_id(doc.get('runId')) or not _is_id(doc.get('interruptId')):
        return 'interrupt-raised id invalid'
    if not isinstance(doc.get('nodeId'), str) or not doc['nodeId']:
        return 'interrupt-raised nodeId invalid'
    if not _is_int(doc.get('superstep')) or doc['superstep'] < 0:
        return 'interrupt-raised superstep invalid'
    return None


def validate_interrupt_decision(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {'schema', 'runId', 'interruptId', 'actor', 'decision'}:
        return 'interrupt-decision keys mismatch'
    if doc.get('schema') != 'ai-run-interrupt-decision/v1':
        return 'interrupt-decision schema mismatch'
    if not _is_id(doc.get('runId')) or not _is_id(doc.get('interruptId')) or not _is_id(doc.get('actor')):
        return 'interrupt-decision id/actor invalid'
    if not isinstance(doc.get('decision'), dict):
        return 'interrupt-decision decision must be object'
    return None


def validate_children_scheduled(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {'schema', 'runId', 'nodeId', 'superstep', 'branches'}:
        return 'children-scheduled keys mismatch'
    if doc.get('schema') != 'ai-run-children-scheduled/v1':
        return 'children-scheduled schema mismatch'
    if not _is_id(doc.get('runId')):
        return 'children-scheduled runId invalid'
    if not isinstance(doc.get('nodeId'), str) or not doc['nodeId']:
        return 'children-scheduled nodeId invalid'
    if not _is_int(doc.get('superstep')) or doc['superstep'] < 1:
        return 'children-scheduled superstep invalid'
    branches = doc.get('branches')
    if not isinstance(branches, list) or not branches:
        return 'children-scheduled branches must be non-empty list'
    prev_idx = -1
    for b in branches:
        if not isinstance(b, dict) or set(b.keys()) != {'branchIndex', 'childRunId', 'childPlatform', 'childLockSha256'}:
            return 'children-scheduled branch keys mismatch'
        bi = b.get('branchIndex')
        if not _is_int(bi) or bi < 0:
            return 'children-scheduled branchIndex invalid'
        if bi <= prev_idx:
            return 'children-scheduled branchIndex must strictly increase'
        prev_idx = bi
        if not _is_id(b.get('childRunId')):
            return 'children-scheduled childRunId invalid'
        if not isinstance(b.get('childPlatform'), str) or not PLAT_RE.fullmatch(b['childPlatform']):
            return 'children-scheduled childPlatform invalid'
        if not _is_hex64(b.get('childLockSha256')):
            return 'children-scheduled childLockSha256 invalid'
    return None


def validate_channel_snapshot(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {'schema', 'runId', 'superstep', 'channels'}:
        return 'channel-snapshot keys mismatch'
    if doc.get('schema') != 'ai-run-channel-snapshot/v1':
        return 'channel-snapshot schema mismatch'
    if not _is_id(doc.get('runId')):
        return 'channel-snapshot runId invalid'
    if not _is_int(doc.get('superstep')) or doc['superstep'] < 1:
        return 'channel-snapshot superstep invalid'
    channels = doc.get('channels')
    if not isinstance(channels, list):
        return 'channel-snapshot channels must be list'
    seen_names: List[str] = []
    for ch in channels:
        if not isinstance(ch, dict) or set(ch.keys()) != {'channel', 'path', 'sha256', 'size'}:
            return 'channel-snapshot item keys mismatch'
        name = ch.get('channel')
        if not isinstance(name, str) or not name:
            return 'channel-snapshot channel name invalid'
        if not _is_rel_path(ch.get('path')) or not _is_hex64(ch.get('sha256')) or not _is_int(ch.get('size')) or not (0 <= ch['size'] <= MAX_SAFE_INT):
            return 'channel-snapshot item ref invalid'
        seen_names.append(name)
    if seen_names != sorted(set(seen_names)):
        return 'channel-snapshot channels must be strictly sorted and unique'
    return None


def validate_remote_receipt(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict):
        return 'remote-receipt must be object'
    required = {
        'schema', 'parentRunId', 'childRunId', 'childLockSha256', 'childRunLockFileRef',
        'platform', 'status', 'finalOutput', 'artifacts', 'stages',
        'manifestSha256', 'objectiveSha256', 'embeddedParent', 'versions',
    }
    optional = {'error', 'exportReceiptRef', 'importReceiptRef'}
    keys = set(doc.keys())
    if not required.issubset(keys):
        return 'remote-receipt missing required keys'
    for k in keys - required - optional:
        if not (isinstance(k, str) and k.startswith('x-')):
            return 'remote-receipt unexpected key: ' + str(k)
    if doc.get('schema') != 'ai-node-remote-receipt/v1':
        return 'remote-receipt schema mismatch'
    if not _is_id(doc.get('parentRunId')) or not _is_id(doc.get('childRunId')):
        return 'remote-receipt runId invalid'
    if not _is_hex64(doc.get('childLockSha256')) or not _is_hex64(doc.get('manifestSha256')) or not _is_hex64(doc.get('objectiveSha256')):
        return 'remote-receipt hash invalid'
    lref = doc.get('childRunLockFileRef')
    if not isinstance(lref, dict) or set(lref.keys()) != {'childRunId', 'base', 'path', 'sha256', 'size'}:
        return 'remote-receipt childRunLockFileRef keys mismatch'
    if not _is_id(lref.get('childRunId')) or lref.get('base') != 'child-run' or lref.get('path') != 'run-lock.json':
        return 'remote-receipt childRunLockFileRef value invalid'
    if not _is_hex64(lref.get('sha256')) or not _is_int(lref.get('size')) or not (1 <= lref['size'] <= MAX_SAFE_INT):
        return 'remote-receipt childRunLockFileRef digest/size invalid'
    if not isinstance(doc.get('platform'), str) or not PLAT_RE.fullmatch(doc['platform']):
        return 'remote-receipt platform invalid'
    if doc.get('status') not in ('succeeded', 'failed', 'stopped'):
        return 'remote-receipt status invalid'
    if not isinstance(doc.get('finalOutput'), list) or not all(_is_file_ref(x) for x in doc['finalOutput']):
        return 'remote-receipt finalOutput invalid'
    if not isinstance(doc.get('artifacts'), list) or not all(_is_file_ref(x) for x in doc['artifacts']):
        return 'remote-receipt artifacts invalid'
    stages = doc.get('stages')
    if not isinstance(stages, list):
        return 'remote-receipt stages invalid'
    for st in stages:
        if not isinstance(st, dict) or set(st.keys()) != {'stageId', 'outputs'}:
            return 'remote-receipt stage entry invalid'
        if not isinstance(st.get('stageId'), str) or not st['stageId']:
            return 'remote-receipt stageId invalid'
        if not isinstance(st.get('outputs'), list) or not all(isinstance(x, str) for x in st['outputs']):
            return 'remote-receipt stage outputs invalid'
    ep = doc.get('embeddedParent')
    if ep is not None:
        if not isinstance(ep, dict) or set(ep.keys()) != {'kind', 'id', 'sha256'}:
            return 'remote-receipt embeddedParent invalid'
        if ep.get('kind') != 'workflow' or not _is_id(ep.get('id')) or not _is_hex64(ep.get('sha256')):
            return 'remote-receipt embeddedParent field invalid'
    if not isinstance(doc.get('versions'), dict):
        return 'remote-receipt versions must be object'
    if 'error' in doc and doc['error'] is not None and not isinstance(doc['error'], dict):
        return 'remote-receipt error invalid'
    for rk in ('exportReceiptRef', 'importReceiptRef'):
        if rk in doc and not isinstance(doc[rk], str):
            return 'remote-receipt ' + rk + ' invalid'
    return None


VALIDATORS = {
    'ai-run-interrupt-raised/v1': validate_interrupt_raised,
    'ai-run-interrupt-decision/v1': validate_interrupt_decision,
    'ai-run-children-scheduled/v1': validate_children_scheduled,
    'ai-run-channel-snapshot/v1': validate_channel_snapshot,
    'ai-node-remote-receipt/v1': validate_remote_receipt,
}


def write_cas_json(run_root: Path, subdir: str, raw_canonical_bytes: bytes) -> Dict[str, Any]:
    """Write immutable CAS JSON file <run_root>/evidence/<subdir>/<sha256>.json (no trailing LF)."""
    digest = hashlib.sha256(raw_canonical_bytes).hexdigest()
    rel = 'evidence/' + subdir.strip('/') + '/' + digest + '.json'
    target = (Path(run_root) / rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.read_bytes() != raw_canonical_bytes:
            raise ValueError('HASH_MISMATCH: existing CAS file bytes differ for ' + rel)
    else:
        with target.open('xb') as fh:
            fh.write(raw_canonical_bytes)
            fh.flush()
            os.fsync(fh.fileno())
    return {'path': rel, 'sha256': digest, 'size': len(raw_canonical_bytes)}
