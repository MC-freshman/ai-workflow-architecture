# -*- coding: utf-8 -*-
"""Pre-dispatch dual-layer ACL guard (#148 Q1-Q5, Q8-Q9; NO G4 failure disposition yet).

Enforces closed 8-value role business tools, effectiveWrite = (canWrite is True) AND ('fs-write'
in roleTools), 9-value closed x-errorReason vocabulary formatted as 'ACL_DENY[<reason>]: ...',
writeRoots intersection with platform projectWriteRoots, protected-tree exclusion, casefold
prefix overlap detection, and software-call allowedCapabilities + externalBoundary narrowing.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

BUSINESS_TOOLS = frozenset({
    'repo-read', 'fs-write', 'test-run', 'doc-search',
    'dep-query', 'draw', 'pdf-extract', 'web-search',
})

ACL_ERROR_REASONS = frozenset({
    'acl-role-missing',
    'acl-tool-denied',
    'acl-unknown-tool',
    'acl-write-conflict',
    'acl-write-denied',
    'acl-writeroot-outside',
    'acl-writeroot-overlap',
    'acl-capability-denied',
    'acl-boundary-denied',
})

ACL_PREFIX_RE = re.compile(r'^ACL_DENY\[(acl-[a-z0-9-]+)\]: ')
REL_POSIX_RE = re.compile(r'^(?!/)(?!.*\\)(?!.*:)(?!.*(?:^|/)\.\.?(?:/|$))(?!.*//)(?!.*\*)[^\x00-\x1f]+(?<!/)\Z')
CAP_KEY_RE = re.compile(r'^[a-z0-9][a-z0-9._-]*:[A-Za-z0-9][A-Za-z0-9._-]*\Z')
PROTECTED_TOPS = frozenset({'tool', 'agent', 'software', 'share'})
LOOPBACK_HOSTS = frozenset({'127.0.0.1', '::1', 'localhost'})
UNBOUNDED = frozenset({'*', '0.0.0.0', '::', 'ALL', 'ANY', 'UNBOUNDED'})


class AclDenyError(ValueError):
    def __init__(self, reason: str, message: str):
        if reason not in ACL_ERROR_REASONS:
            raise ValueError('Unknown ACL error reason: ' + str(reason))
        self.reason = reason
        self.code = 'UNAUTHORIZED'
        self.formatted = f'ACL_DENY[{reason}]: {message}'
        super().__init__(self.formatted)


def extract_error_reason(message: Any) -> Optional[str]:
    if not isinstance(message, str):
        return None
    m = ACL_PREFIX_RE.match(message)
    if not m:
        return None
    reason = m.group(1)
    return reason if reason in ACL_ERROR_REASONS else None


def norm_rel_posix(raw: str) -> str:
    if not isinstance(raw, str) or not raw or not REL_POSIX_RE.fullmatch(raw):
        raise AclDenyError('acl-writeroot-outside', f'invalid relative writeRoot: {raw!r}')
    return raw.rstrip('/')


def _prefixes_overlap(a: str, b: str) -> bool:
    af = a.casefold().rstrip('/')
    bf = b.casefold().rstrip('/')
    return af == bf or af.startswith(bf + '/') or bf.startswith(af + '/')


def check_concurrent_write_overlaps(node_write_roots: Sequence[Tuple[str, Sequence[str]]]) -> None:
    """Reject casefold prefix overlaps between any two concurrent nodes carrying writeRoots."""
    flat: List[Tuple[str, str]] = []
    for nid, roots in node_write_roots:
        for r in roots:
            nr = norm_rel_posix(r)
            for other_nid, other_r in flat:
                if other_nid != nid and _prefixes_overlap(nr, other_r):
                    raise AclDenyError(
                        'acl-writeroot-overlap',
                        f'concurrent writeRoots overlap: {nid}:{nr} vs {other_nid}:{other_r}',
                    )
            flat.append((nid, nr))


def _is_under_rel(child_abs: Path, parent_abs: Path) -> bool:
    try:
        child_abs.resolve().relative_to(parent_abs.resolve())
        return True
    except (OSError, ValueError):
        return False


def check_write_roots_against_platform(
    write_roots: Sequence[str],
    effective_write: bool,
    project_write_roots: Sequence[str],
    repo_root: Path,
    run_root: Optional[Path] = None,
) -> List[str]:
    if not write_roots:
        return []
    if not effective_write:
        raise AclDenyError('acl-write-denied', 'non-empty writeRoots requires effectiveWrite=true')
    repo_abs = Path(repo_root).resolve()
    ceilings = [Path(p).resolve() if Path(p).is_absolute() else (repo_abs / p).resolve() for p in (project_write_roots or [])]
    if not ceilings:
        raise AclDenyError('acl-writeroot-outside', 'platform projectWriteRoots is empty (read-only ceiling)')
    normalized: List[str] = []
    for raw in write_roots:
        rel = norm_rel_posix(raw)
        top = rel.split('/', 1)[0].casefold()
        if top in PROTECTED_TOPS:
            raise AclDenyError('acl-writeroot-outside', f'writeRoot targets protected area: {rel}')
        abs_target = (repo_abs / rel).resolve()
        try:
            rel_check = abs_target.relative_to(repo_abs).as_posix()
        except ValueError as exc:
            raise AclDenyError('acl-writeroot-outside', f'writeRoot escapes repo root via symlink: {rel}') from exc
        if rel_check.split('/', 1)[0].casefold() in PROTECTED_TOPS:
            raise AclDenyError('acl-writeroot-outside', f'resolved writeRoot targets protected area: {rel}')
        segs = rel_check.split('/')
        if len(segs) >= 2 and segs[1].casefold() == 'runtime':
            if run_root is None or not _is_under_rel(abs_target, Path(run_root)):
                raise AclDenyError('acl-writeroot-outside', f'writeRoot enters external runtime/: {rel}')
        if not any(_is_under_rel(abs_target, c) for c in ceilings):
            raise AclDenyError('acl-writeroot-outside', f'writeRoot outside platform projectWriteRoots: {rel}')
        normalized.append(rel)
    return sorted(set(normalized))


def check_role_action_acl(
    action: str,
    role: Optional[Dict[str, Any]],
    has_process_gate: bool = False,
    has_stage_script: bool = False,
    software_id: Optional[str] = None,
    capability: Optional[str] = None,
    write_roots: Sequence[str] = (),
    project_write_roots: Optional[Sequence[str]] = None,
    repo_root: Optional[Path] = None,
    run_root: Optional[Path] = None,
    require_explicit_role: bool = True,
) -> Dict[str, Any]:
    """Validate one node/stage against role ACL and return canonical acl snapshot dict."""
    if role is None:
        if require_explicit_role or action in ('script', 'software-call'):
            raise AclDenyError('acl-role-missing', f'missing declared role for action={action}')
        return {
            'role': 'none',
            'roleTools': [],
            'canWrite': False,
            'effectiveWrite': False,
            'writeRoots': [],
            'allowedCapabilities': [],
        }

    rname = str(role.get('name') or '')
    if not rname:
        raise AclDenyError('acl-role-missing', 'role entry missing name')
    raw_tools = role.get('tools') or []
    for t in raw_tools:
        if t not in BUSINESS_TOOLS:
            raise AclDenyError('acl-unknown-tool', f'unknown tool in role {rname}: {t}')
    role_tools = sorted(set(raw_tools))
    cw = role.get('canWrite') is True
    fw = 'fs-write' in role_tools
    if cw != fw:
        raise AclDenyError('acl-write-conflict', f'role {rname} has canWrite={cw} with fs-write={fw}')
    effective_write = cw and fw

    allowed_caps_raw = role.get('allowedCapabilities') or []
    allowed_caps = sorted(set(allowed_caps_raw))
    for ck in allowed_caps:
        if not isinstance(ck, str) or not CAP_KEY_RE.fullmatch(ck):
            raise AclDenyError('acl-capability-denied', f'malformed allowedCapabilities entry: {ck!r}')

    if action == 'script':
        if 'test-run' not in role_tools:
            raise AclDenyError('acl-tool-denied', f'role {rname} lacks test-run for script action')
    elif action == 'prompt':
        if (has_process_gate or has_stage_script) and 'test-run' not in role_tools:
            raise AclDenyError('acl-tool-denied', f'role {rname} lacks test-run for process gate or stage script')
    elif action == 'software-call':
        if not software_id or not capability:
            raise AclDenyError('acl-capability-denied', 'software-call missing softwareId or capability')
        want = f'{software_id}:{capability}'
        if want not in allowed_caps:
            raise AclDenyError('acl-capability-denied', f'role {rname} lacks allowedCapability {want}')

    norm_wr: List[str] = []
    if write_roots:
        if action != 'prompt':
            raise AclDenyError('acl-write-denied', f'non-prompt action={action} cannot declare non-empty writeRoots')
        if repo_root is not None and project_write_roots is not None:
            norm_wr = check_write_roots_against_platform(write_roots, effective_write, project_write_roots, repo_root, run_root)
        else:
            if not effective_write:
                raise AclDenyError('acl-write-denied', 'non-empty writeRoots requires effectiveWrite=true')
            norm_wr = sorted({norm_rel_posix(r) for r in write_roots})

    return {
        'role': rname,
        'roleTools': role_tools,
        'canWrite': cw,
        'effectiveWrite': effective_write,
        'writeRoots': norm_wr,
        'allowedCapabilities': allowed_caps,
    }


def check_node_external_boundary(
    boundary: Optional[Dict[str, Any]],
    network_axis: str,
    filesystem_axis: str,
    needs_boundary: bool,
    effective_write_roots: Sequence[str] = (),
) -> Optional[Dict[str, Any]]:
    """Enforce #148 Q5 node-level externalBoundary rules (ports remain int 1..65535)."""
    if not boundary:
        if needs_boundary:
            raise AclDenyError('acl-boundary-denied', 'needs_boundary=true requires non-empty externalBoundary')
        return None
    if not needs_boundary and network_axis == 'none' and filesystem_axis == 'none':
        raise AclDenyError('acl-boundary-denied', 'none-axis capability must not declare externalBoundary')

    hosts = boundary.get('hosts')
    ports = boundary.get('ports')
    path_roots = boundary.get('pathRoots')

    if hosts or ports:
        if network_axis == 'none':
            raise AclDenyError('acl-boundary-denied', 'hosts/ports forbidden when network axis is none')
    if path_roots:
        if filesystem_axis == 'none':
            raise AclDenyError('acl-boundary-denied', 'pathRoots forbidden when filesystem axis is none')

    if network_axis == 'loopback' and hosts:
        for h in hosts:
            if not isinstance(h, str) or h in UNBOUNDED or h not in LOOPBACK_HOSTS:
                raise AclDenyError('acl-boundary-denied', f'loopback network forbids non-loopback host: {h!r}')
    if network_axis.startswith('scoped') or network_axis == 'public':
        if not hosts or not ports:
            raise AclDenyError('acl-boundary-denied', f'{network_axis} network requires explicit hosts and ports')
        if any((not isinstance(h, str) or not h or h in UNBOUNDED) for h in hosts):
            raise AclDenyError('acl-boundary-denied', 'unbounded/invalid host in externalBoundary')
        if any((not isinstance(p, int) or isinstance(p, bool) or not (1 <= p <= 65535)) for p in ports):
            raise AclDenyError('acl-boundary-denied', 'invalid integer port in externalBoundary')

    if path_roots:
        if filesystem_axis != 'read':
            allowed_wr = [r.casefold().rstrip('/') for r in effective_write_roots]
            for pr in path_roots:
                rel = norm_rel_posix(pr)
                rl = rel.casefold()
                if not any(rl == aw or rl.startswith(aw + '/') for aw in allowed_wr):
                    raise AclDenyError('acl-boundary-denied', f'write pathRoot outside node writeRoots: {pr}')
    return dict(boundary)


def validate_lock_acl_record(acl_obj: Dict[str, Any]) -> None:
    """Verify run-lock acl / x-acl invariant: effectiveWrite == (canWrite and 'fs-write' in roleTools)."""
    if not isinstance(acl_obj, dict):
        raise AclDenyError('acl-role-missing', 'lock acl entry must be object')
    cw = acl_obj.get('canWrite') is True
    tools = acl_obj.get('roleTools') or []
    ew = acl_obj.get('effectiveWrite') is True
    if ew != (cw and ('fs-write' in tools)):
        raise AclDenyError('acl-write-conflict', 'lock acl effectiveWrite invariant violated')
