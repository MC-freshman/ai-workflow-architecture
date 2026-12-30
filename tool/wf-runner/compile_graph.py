# -*- coding: utf-8 -*-
"""Independent parallel compiler for ai-team-graph/v2 (#144 + #151 §1.4 + #148 Q9).

Located in tool/wf-runner/ per user ruling 2026-12-27. Strictly NEVER imports runtime_core
and NEVER modifies tool/team-group/update_team.py._compile_team_def or team.yaml.
Raises GraphCompileError (ACL denials carry 'ACL_DENY[<reason>]: ' prefix + errorReason).
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from jsonschema import Draft202012Validator

import acl_guard

MEMORY_RECALL_SOURCE = 'memoryRecall'
SPECIAL_TARGETS = frozenset({'$end', '$fail'})
SIDE_EFFECT_RANK = {'none': 0, 'workspace-write': 1, 'external': 2}
NONE_ALLOWED_TOOLS = frozenset({'repo-read', 'doc-search', 'pdf-extract'})
WORKSPACE_WRITE_TOOLS = frozenset({'draw', 'fs-write'})
EXTERNAL_TOOLS = frozenset({'test-run', 'dep-query', 'web-search'})
REDUCER_NAMES = frozenset({'last_value', 'append_unique', 'merge_dict', 'sum_int', 'keep_first'})


class GraphCompileError(ValueError):
    def __init__(self, code: str, message: str, error_reason: Optional[str] = None):
        self.code = code
        self.error_reason = error_reason
        if error_reason is not None and not message.startswith('ACL_DENY['):
            formatted = f'ACL_DENY[{error_reason}]: {message}'
        else:
            formatted = message
        self.message = formatted
        super().__init__(formatted)


def _canonical_bytes_safe(value: Any) -> bytes:
    """Self-contained sha256-cjson-safe-v1 serializer (no float/NaN/unsafe int/surrogates)."""
    def check(node: Any) -> Any:
        if node is None or isinstance(node, bool):
            return node
        if isinstance(node, int):
            if node < -(2 ** 53 - 1) or node > (2 ** 53 - 1):
                raise GraphCompileError('INVALID_REQUEST', f'unsafe integer in graph: {node}')
            return 0 if node == 0 else node
        if isinstance(node, float):
            raise GraphCompileError('INVALID_REQUEST', f'float forbidden in canonical graph JSON: {node}')
        if isinstance(node, str):
            node.encode('utf-8')
            return node
        if isinstance(node, list):
            return [check(x) for x in node]
        if isinstance(node, dict):
            for k in node:
                if not isinstance(k, str):
                    raise GraphCompileError('INVALID_REQUEST', 'non-string key in graph JSON')
                k.encode('utf-8')
            return {k: check(v) for k, v in node.items()}
        raise GraphCompileError('INVALID_REQUEST', f'unsupported type in graph JSON: {type(node).__name__}')

    checked = check(value)
    return json.dumps(checked, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def default_schema_path() -> Path:
    return Path(__file__).resolve().parent.parent / 'repo-lint' / 'schemas' / 'team-graph-v2.schema.json'


def _derive_side_effect_floor(node: Dict[str, Any], role: Optional[Dict[str, Any]], gates_map: Dict[str, Any]) -> str:
    kind = node['kind']
    rank = 0
    if kind in ('script', 'software-call'):
        rank = 2
    for gid in (node.get('gates') or []):
        g = gates_map.get(gid) or {}
        if g.get('type') == 'process':
            rank = 2
    if role is not None:
        if role.get('canWrite') is True:
            rank = max(rank, 1)
        for t in (role.get('tools') or []):
            if t in EXTERNAL_TOOLS or t not in acl_guard.BUSINESS_TOOLS:
                rank = 2
            elif t in WORKSPACE_WRITE_TOOLS:
                rank = max(rank, 1)
            elif t not in NONE_ALLOWED_TOOLS:
                rank = 2
    for inv, r in SIDE_EFFECT_RANK.items():
        if r == rank:
            return inv
    return 'external'


def _check_when_depth(expr: Dict[str, Any], depth: int = 1) -> List[str]:
    """Return all channel names referenced inside a conditionalEdge.when expression."""
    if depth > 3:
        raise GraphCompileError('INVALID_REQUEST', 'conditionalEdges.when nesting exceeds max depth 3')
    if 'all' in expr:
        chs: List[str] = []
        for sub in expr['all']:
            chs.extend(_check_when_depth(sub, depth + 1))
        return chs
    if 'any' in expr:
        chs = []
        for sub in expr['any']:
            chs.extend(_check_when_depth(sub, depth + 1))
        return chs
    if 'not' in expr:
        return _check_when_depth(expr['not'], depth + 1)
    return [expr['channel']]


def _normalize_for_hash(graph: Dict[str, Any], referenced_files: Optional[Sequence[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Build sha256-cjson-safe-v1 envelope for ai-expanded-graph/v2 (#144 Q5 + #148 Q9)."""
    roles_norm = []
    for r in sorted(graph['roles'], key=lambda x: x['name']):
        nr = {k: copy.deepcopy(v) for k, v in r.items() if k not in ('displayName', 'description')}
        nr['tools'] = sorted(set(nr.get('tools') or []))
        if 'allowedCapabilities' in nr:
            nr['allowedCapabilities'] = sorted(set(nr['allowedCapabilities'] or []))
        roles_norm.append(nr)

    nodes_norm = []
    for n in sorted(graph['nodes'], key=lambda x: x['id']):
        nn = {k: copy.deepcopy(v) for k, v in n.items() if k != 'notes'}
        nn['reads'] = sorted(set(nn.get('reads') or []))
        nn['writes'] = sorted(set(nn.get('writes') or []))
        if 'writeRoots' in nn:
            nn['writeRoots'] = sorted(set(nn['writeRoots'] or []))
        if 'gates' in nn:
            nn['gates'] = sorted(set(nn['gates'] or []))
        if 'auditGates' in nn:
            nn['auditGates'] = sorted(set(nn['auditGates'] or []))
        if 'routerSpec' in nn and isinstance(nn['routerSpec'], dict) and 'countBlocking' in nn['routerSpec']:
            cb_norm = []
            for rule in nn['routerSpec'].get('countBlocking') or []:
                rn = copy.deepcopy(rule)
                rn['buckets'] = sorted(
                    [dict(b, stages=sorted(set(b.get('stages') or []))) for b in (rn.get('buckets') or [])],
                    key=lambda b: b['field'],
                )
                cb_norm.append(rn)
            nn['routerSpec']['countBlocking'] = sorted(
                cb_norm, key=lambda r: (r['outputChannel'], r['sourceChannel'], r['pointer'])
            )
        if 'skillDelivery' in nn and isinstance(nn['skillDelivery'], dict):
            sd = nn['skillDelivery']
            nn['skillDelivery'] = {
                'mode': sd.get('mode'),
                'required': sorted(set(sd.get('required') or [])),
                'optional': sorted(set(sd.get('optional') or [])),
            }
        nodes_norm.append(nn)

    edges_norm = sorted(
        [copy.deepcopy(e) for e in graph['edges']],
        key=lambda e: (e['from'], e['to'], e.get('edgeKind', 'forward')),
    )
    # CRITICAL (#144 Q5): sort conditionalEdges entries by canonical key, NEVER reorder cases[]!
    cond_norm = sorted(
        [copy.deepcopy(ce) for ce in graph['conditionalEdges']],
        key=lambda ce: (ce['from'], ce['default']['to']),
    )
    refs_norm = sorted(
        [{'path': r['path'], 'sha256': r['sha256']} for r in (referenced_files or [])],
        key=lambda r: (r['path'], r['sha256']),
    )
    return {
        'kind': 'ai-expanded-graph/v2',
        'irSchema': 'ai-team-graph/v2',
        'entry': graph['entry'],
        'workflowId': graph['workflowId'],
        'workflowVersion': graph['workflowVersion'],
        'scenario': graph.get('scenario'),
        'skills': sorted(set(graph.get('skills') or [])),
        'roles': roles_norm,
        'channels': copy.deepcopy(graph['channels']),
        'limits': copy.deepcopy(graph['limits']),
        'interruptTargets': copy.deepcopy(graph['interruptTargets']),
        'nodes': nodes_norm,
        'edges': edges_norm,
        'conditionalEdges': cond_norm,
        'gates': copy.deepcopy(graph.get('gates') or {}),
        'referencedFiles': refs_norm,
    }


def graph_sha256(graph: Dict[str, Any], referenced_files: Optional[Sequence[Dict[str, str]]] = None) -> str:
    env = _normalize_for_hash(graph, referenced_files=referenced_files)
    return hashlib.sha256(_canonical_bytes_safe(env)).hexdigest()


def _detect_forward_cycle(node_ids: Set[str], fwd_adj: Dict[str, List[str]]) -> bool:
    color: Dict[str, int] = {nid: 0 for nid in node_ids}

    def dfs(u: str) -> bool:
        color[u] = 1
        for v in fwd_adj.get(u, []):
            if v in SPECIAL_TARGETS or v not in color:
                continue
            if color[v] == 1:
                return True
            if color[v] == 0 and dfs(v):
                return True
        color[u] = 2
        return False

    for nid in sorted(node_ids):
        if color[nid] == 0 and dfs(nid):
            return True
    return False


def _reachable(start: str, adj: Dict[str, List[str]]) -> Set[str]:
    seen = {start}
    stack = [start]
    while stack:
        u = stack.pop()
        for v in adj.get(u, []):
            if v not in SPECIAL_TARGETS and v not in seen:
                seen.add(v)
                stack.append(v)
    return seen


def compile_graph(
    graph: Dict[str, Any],
    schema_path: Optional[Path] = None,
    referenced_files: Optional[Sequence[Dict[str, str]]] = None,
    project_write_roots: Optional[Sequence[str]] = None,
    repo_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate and compile an ai-team-graph/v2 dict into a deterministic compiled artifact dict."""
    if not isinstance(graph, dict):
        raise GraphCompileError('INVALID_REQUEST', 'team-graph must be a JSON object')
    sp = Path(schema_path) if schema_path is not None else default_schema_path()
    if not sp.is_file():
        raise GraphCompileError('INVALID_REQUEST', f'team-graph-v2 schema missing: {sp}')
    schema = json.loads(sp.read_text(encoding='utf-8-sig'))
    errs = list(Draft202012Validator(schema).iter_errors(graph))
    if errs:
        raise GraphCompileError('INVALID_REQUEST', f'schema validation failed: {errs[0].message}')

    # Ensure canonical JSON safety (no float / NaN / unsafe int)
    _canonical_bytes_safe(graph)

    roles_by_name: Dict[str, Dict[str, Any]] = {}
    for r in graph['roles']:
        rn = r['name']
        if rn in roles_by_name:
            raise GraphCompileError('INVALID_REQUEST', f'duplicate role name: {rn}')
        roles_by_name[rn] = r

    channels = graph['channels']
    if MEMORY_RECALL_SOURCE in channels:
        raise GraphCompileError('INVALID_REQUEST', 'memoryRecall is reserved and forbidden in channels')

    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    for n in graph['nodes']:
        nid = n['id']
        if nid in nodes_by_id:
            raise GraphCompileError('INVALID_REQUEST', f'duplicate node id: {nid}')
        nodes_by_id[nid] = n

    # D10 Option A (#156/#155): forbid graphs with zero executable stages
    if not any(n['kind'] in ('prompt', 'script', 'software-call') for n in nodes_by_id.values()):
        raise GraphCompileError(
            'INVALID_REQUEST',
            'team-graph must contain at least one executable stage (prompt/script/software-call)',
        )

    if graph['entry'] not in nodes_by_id:
        raise GraphCompileError('INVALID_REQUEST', f'entry node not found: {graph["entry"]}')

    gates_map = graph.get('gates') or {}
    for key, target_nid in graph['interruptTargets'].items():
        tn = nodes_by_id.get(target_nid)
        if tn is None or tn['kind'] != 'interrupt':
            raise GraphCompileError('INVALID_REQUEST', f'interruptTargets[{key}] must reference an interrupt node')

    # Check conditionalEdges[].from global uniqueness (#147 §1.4)
    seen_cond_froms: Set[str] = set()
    for ce in graph['conditionalEdges']:
        cf = ce['from']
        if cf in seen_cond_froms:
            raise GraphCompileError('INVALID_REQUEST', f'duplicate conditionalEdges.from: {cf}')
        seen_cond_froms.add(cf)

    # Check outgoing mutual exclusion (edges vs conditionalEdges)
    edge_froms = {e['from'] for e in graph['edges']}
    cond_froms = {ce['from'] for ce in graph['conditionalEdges']}
    overlap_froms = sorted(edge_froms & cond_froms)
    if overlap_froms:
        raise GraphCompileError('INVALID_REQUEST', f'node cannot appear in both edges and conditionalEdges: {overlap_froms[0]}')

    # Validate edge endpoints and build forward adjacency (excluding back edges)
    fwd_adj: Dict[str, List[str]] = {nid: [] for nid in nodes_by_id}
    all_adj: Dict[str, List[str]] = {nid: [] for nid in nodes_by_id}
    cond_mutex_groups: List[Set[str]] = []
    for e in graph['edges']:
        u, v = e['from'], e['to']
        if u not in nodes_by_id or (v not in nodes_by_id and v not in SPECIAL_TARGETS):
            raise GraphCompileError('INVALID_REQUEST', f'invalid edge {u} -> {v}')
        fwd_adj[u].append(v)
        all_adj[u].append(v)
    for ce in graph['conditionalEdges']:
        u = ce['from']
        if u not in nodes_by_id:
            raise GraphCompileError('INVALID_REQUEST', f'invalid conditionalEdge source: {u}')
        un = nodes_by_id[u]
        allowed_when_ch = set(un['reads']) | set(un['writes'])
        targets: Set[str] = set()
        for c in ce['cases']:
            wchs = _check_when_depth(c['when'])
            for ch in wchs:
                if ch == MEMORY_RECALL_SOURCE or ch not in channels:
                    raise GraphCompileError('INVALID_REQUEST', f'invalid channel {ch!r} in conditionalEdge from {u}')
                if ch not in allowed_when_ch:
                    raise GraphCompileError('INVALID_REQUEST', f'conditionalEdge from {u} reads undeclared channel {ch}')
            v = c['to']
            if v not in nodes_by_id and v not in SPECIAL_TARGETS:
                raise GraphCompileError('INVALID_REQUEST', f'invalid conditionalEdge target: {u} -> {v}')
            targets.add(v)
            all_adj[u].append(v)
            if c['edgeKind'] == 'forward':
                fwd_adj[u].append(v)
        dv = ce['default']['to']
        if dv not in nodes_by_id and dv not in SPECIAL_TARGETS:
            raise GraphCompileError('INVALID_REQUEST', f'invalid conditionalEdge default target: {u} -> {dv}')
        targets.add(dv)
        all_adj[u].append(dv)
        fwd_adj[u].append(dv)
        cond_mutex_groups.append(targets)

    # All cycles must pass through >=1 back edge (forward graph must be acyclic)
    if _detect_forward_cycle(set(nodes_by_id.keys()), fwd_adj):
        raise GraphCompileError('INVALID_REQUEST', 'forward graph contains a cycle without edgeKind=back')

    # Reachability check (no orphan nodes)
    reach = _reachable(graph['entry'], all_adj)
    orphans = sorted(set(nodes_by_id.keys()) - reach)
    if orphans:
        raise GraphCompileError('INVALID_REQUEST', f'unreachable orphan node(s): {orphans}')

    # Per-node channel, memoryRecall (#151), gates (#144 Q8), sideEffect/forkPolicy, and ACL (#148 Q1-Q4, Q9)
    compiled_nodes: Dict[str, Dict[str, Any]] = {}
    writers_single: Dict[str, List[str]] = {}
    concurrent_wr_pairs: List[Tuple[str, Sequence[str]]] = []

    for nid in sorted(nodes_by_id.keys()):
        n = nodes_by_id[nid]
        kind = n['kind']
        for ch in n['reads']:
            if ch == MEMORY_RECALL_SOURCE:
                if kind != 'prompt':
                    raise GraphCompileError('INVALID_REQUEST', f'memoryRecall only allowed in prompt reads: {nid}')
            elif ch not in channels:
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} reads unknown channel: {ch}')
        for ch in n['writes']:
            if ch == MEMORY_RECALL_SOURCE or ch not in channels:
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} writes invalid channel: {ch}')
            if channels[ch]['reducer'] in ('last_value', 'keep_first'):
                writers_single.setdefault(ch, []).append(nid)

        if kind == 'subgraph':
            reads_set = set(n['reads'])
            writes_set = set(n['writes'])
            for k, src_ch in n['inputMap'].items():
                if src_ch == MEMORY_RECALL_SOURCE or src_ch not in reads_set:
                    raise GraphCompileError('INVALID_REQUEST', f'subgraph {nid} inputMap.{k} references {src_ch!r} not in reads')
            for k, dst_ch in n['outputMap'].items():
                if dst_ch == MEMORY_RECALL_SOURCE or dst_ch not in writes_set:
                    raise GraphCompileError('INVALID_REQUEST', f'subgraph {nid} outputMap.{k} references {dst_ch!r} not in writes')

        if 'fanoutFrom' in n:
            fc = n['fanoutFrom']['channel']
            if fc == MEMORY_RECALL_SOURCE or fc not in n['reads']:
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} fanoutFrom.channel {fc!r} not in reads')
            if channels[fc]['type'] != 'array':
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} fanoutFrom.channel {fc!r} must have type=array, got {channels[fc]["type"]}')
            if n['fanoutFrom']['itemChannel'] in channels:
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} fanoutFrom.itemChannel shadows parent channel')

        has_proc_gate = False
        for gid in (n.get('gates') or []):
            if gid not in gates_map:
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} references unknown gate: {gid}')
            g = gates_map[gid]
            if g['type'] == 'process':
                has_proc_gate = True
            if g['type'] == 'output-schema' and (not n.get('outputs') or g.get('schema') != n['outputs']):
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} output-schema gate {gid} requires matching node.outputs')

        role_obj = None
        if kind in ('prompt', 'script', 'software-call'):
            wname = n.get('worker')
            if not wname or wname not in roles_by_name:
                raise GraphCompileError('UNAUTHORIZED', f'node {nid} worker {wname!r} not in roles[]', error_reason='acl-role-missing')
            role_obj = roles_by_name[wname]
            try:
                acl_snap = acl_guard.check_role_action_acl(
                    action=kind,
                    role=role_obj,
                    has_process_gate=has_proc_gate,
                    has_stage_script=bool(n.get('script')),
                    software_id=n.get('software'),
                    capability=n.get('capability'),
                    write_roots=n.get('writeRoots') or [],
                    project_write_roots=project_write_roots,
                    repo_root=repo_root,
                    require_explicit_role=True,
                )
            except acl_guard.AclDenyError as exc:
                raise GraphCompileError('UNAUTHORIZED', str(exc), error_reason=exc.reason) from exc
            if acl_snap['writeRoots']:
                concurrent_wr_pairs.append((nid, acl_snap['writeRoots']))
        else:
            acl_snap = None

        # sideEffect lower-bound anti-downgrade check (#144 Q7 / #148 Q2)
        if kind in ('prompt', 'script', 'software-call'):
            floor = _derive_side_effect_floor(n, role_obj, gates_map)
            if SIDE_EFFECT_RANK[n['sideEffect']] < SIDE_EFFECT_RANK[floor]:
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} sideEffect={n["sideEffect"]} below derived floor {floor}')
        if n['sideEffect'] != 'none' and n['forkPolicy'] == 'allow':
            raise GraphCompileError('INVALID_REQUEST', f'node {nid} sideEffect={n["sideEffect"]} forbids forkPolicy=allow')

        # #150 skillDelivery validation (no overlap)
        if 'skillDelivery' in n:
            sd = n['skillDelivery']
            if set(sd.get('required') or []) & set(sd.get('optional') or []):
                raise GraphCompileError('INVALID_REQUEST', f'node {nid} skillDelivery required/optional overlap')

        cn: Dict[str, Any] = {
            'id': nid,
            'kind': kind,
            'reads': sorted(set(n['reads'])),
            'writes': sorted(set(n['writes'])),
            'sideEffect': n['sideEffect'],
            'forkPolicy': n['forkPolicy'],
            'acl': acl_snap,
        }
        for fk in ('worker', 'outputs', 'gates', 'auditGates', 'activation', 'target', 'inputMap', 'outputMap', 'fanoutFrom', 'routerSpec', 'g10LedgerChannel', 'skillDelivery'):
            if fk in n:
                if fk == 'skillDelivery':
                    cn[fk] = {
                        'mode': n[fk]['mode'],
                        'required': sorted(set(n[fk].get('required') or [])),
                        'optional': sorted(set(n[fk].get('optional') or [])),
                    }
                else:
                    cn[fk] = copy.deepcopy(n[fk])
        compiled_nodes[nid] = cn

    # Conservative partial-order write-conflict check for non-reducer channels (last_value/keep_first)
    def _ordered(a: str, b: str) -> bool:
        return (b in _reachable(a, fwd_adj)) or (a in _reachable(b, fwd_adj))

    def _mutex(a: str, b: str) -> bool:
        return any(a in grp and b in grp for grp in cond_mutex_groups)

    for ch, ws in sorted(writers_single.items()):
        for i in range(len(ws)):
            for j in range(i + 1, len(ws)):
                a, b = ws[i], ws[j]
                if not _ordered(a, b) and not _mutex(a, b):
                    raise GraphCompileError('INVALID_REQUEST', f'concurrent single-writer conflict on channel {ch}: {a} vs {b}')

    # Concurrent writeRoots overlap check (among unordered non-mutex nodes)
    for i in range(len(concurrent_wr_pairs)):
        for j in range(i + 1, len(concurrent_wr_pairs)):
            a, ra = concurrent_wr_pairs[i]
            b, rb = concurrent_wr_pairs[j]
            if not _ordered(a, b) and not _mutex(a, b):
                try:
                    acl_guard.check_concurrent_write_overlaps([(a, ra), (b, rb)])
                except acl_guard.AclDenyError as exc:
                    raise GraphCompileError('UNAUTHORIZED', str(exc), error_reason=exc.reason) from exc

    digest = graph_sha256(graph, referenced_files=referenced_files)
    return {
        'schema': 'ai-compiled-team-graph/v2',
        'graphHashKind': 'ai-expanded-graph/v2',
        'graphSha256': digest,
        'workflowId': graph['workflowId'],
        'workflowVersion': graph['workflowVersion'],
        'entry': graph['entry'],
        'limits': copy.deepcopy(graph['limits']),
        'interruptTargets': copy.deepcopy(graph['interruptTargets']),
        'gates': copy.deepcopy(gates_map),
        'channels': copy.deepcopy(channels),
        'nodes': compiled_nodes,
        'edges': copy.deepcopy(graph['edges']),
        'conditionalEdges': copy.deepcopy(graph['conditionalEdges']),
    }


def collect_refs(graph: Dict[str, Any], base_dir: Path) -> List[Dict[str, str]]:
    """Collect relative referenced schema/script files declared in a team-graph for graphSha256."""
    refs: Dict[str, str] = {}
    root = Path(base_dir).resolve()

    def _add(rel: Any) -> None:
        if not isinstance(rel, str) or not rel or rel.startswith('/') or '\\' in rel or ':' in rel:
            return
        fp = (root / rel).resolve()
        try:
            fp.relative_to(root)
        except ValueError:
            return
        if fp.is_file():
            refs[rel] = hashlib.sha256(fp.read_bytes()).hexdigest()

    for n in graph.get('nodes') or []:
        if isinstance(n, dict):
            _add(n.get('outputs'))
            _add(n.get('script'))
    for g in (graph.get('gates') or {}).values():
        if isinstance(g, dict):
            _add(g.get('schema'))
    return [{'path': p, 'sha256': refs[p]} for p in sorted(refs)]
