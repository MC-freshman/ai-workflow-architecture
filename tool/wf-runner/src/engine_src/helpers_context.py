# -*- coding: utf-8 -*-

import json
import os
from pathlib import Path
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

from . import helpers_plan

def environment_summary(lock, plan, capabilities, capabilities_sha256, config):
    """P2 (Map 2): the environment summary an agent reads.

    Every identity value is copied from the run-lock's own rows and the capability answers
    reuse plan_capability_gap's output -- nothing here recomputes a digest. A flat lock row
    keeps no version, so an identity is the bare id (Map 3 §2). The reference carries the
    platform table's path relative to the platform root (never an absolute path, T6 privacy
    four) plus the digest prepare already computed for the diagnostics report.
    """
    selection = lock.get('selection') or {}
    rows = lock.get('resources') or []

    def rows_of_kind(kind):
        return sorted((row for row in rows if row.get('kind') == kind), key=lambda row: str(row.get('id')))

    def identity(row):
        if not row:
            return None
        return '%s@%s' % (row.get('id'), row.get('version')) if row.get('version') else row.get('id')

    def selected(kind_key):
        key = selection.get(kind_key)
        if not key:
            return None
        (kind, ident) = helpers_plan.selection_ref(key)
        return identity(next((row for row in rows if row.get('kind') == kind and row.get('id') == ident), None))
    stages = plan.get('stages') or []
    manifest = plan.get('manifest') or {}
    required = ['action:' + action for action in sorted({stage.get('action') for stage in stages if stage.get('action')})]
    required += ['profile:' + profile for profile in sorted(set(manifest.get('requiredProfiles') or []))]
    gaps = helpers_plan.plan_capability_gap(stages, manifest, (capabilities or {}).get('descriptor'))
    reference = {'id': 'platform-capabilities', 'sha256': capabilities_sha256}
    capabilities_path = config.get('capabilities')
    if capabilities_path:
        name = Path(str(capabilities_path)).name
        relative = name
        platform_root = config.get('platformRoot')
        if platform_root:
            try:
                candidate = Path(os.path.relpath(str(capabilities_path), str(platform_root)))
                if candidate.parts and candidate.parts[0] != '..':
                    relative = candidate.as_posix()
            except (OSError, ValueError):
                relative = name
        reference['path'] = relative
    (runners, contracts) = (rows_of_kind('runner'), rows_of_kind('contracts'))
    versions = {'agent': selected('agent'), 'workflow': selected('workflow'), 'skills': [identity(row) for row in rows_of_kind('skill')], 'packs': [identity(row) for row in rows_of_kind('pack')], 'runner': identity(runners[0]) if runners else None, 'contracts': identity(contracts[0]) if contracts else None}
    scanner = next((row for row in rows if row.get('kind') == 'workflow' and row.get('id') == 'repo-lint'), None)
    if scanner:
        versions['scanner'] = identity(scanner)
    return {'versions': versions, 'capabilities': {'required': required, 'unavailable': [{'id': gap, 'reason': 'CAPABILITY_UNAVAILABLE'} for gap in gaps]}, 'references': [reference]}

def context_resources(lock):
    """(kind, id) -> locked release row for every skill/pack this run pinned."""
    rows = {}
    for resource in lock.get('resources', []):
        if resource.get('kind') in ('skill', 'pack'):
            rows[resource['kind'], resource['id']] = resource
    return rows

def _lock_root(engine, lock, kind, ident, store=None):
    if store is None or helpers_plan._isolation_meta(lock) is None:
        return helpers_plan._lock_resource_root(engine, lock, kind, ident)
    return helpers_plan._lock_resource_root(engine, lock, kind, ident, store=store)


def _ag_root(engine, lock, ident, store=None):
    if store is None or helpers_plan._isolation_meta(lock) is None:
        return helpers_plan._agent_root_for_lock(engine, lock, ident)
    return helpers_plan._agent_root_for_lock(engine, lock, ident, store=store)


def pack_member_skills(lock, engine, store=None):
    """Skills contributed by the packs this run pinned: a pack is a set, not a document.

    Reading a pack as prose used to fail closed with CONTEXT_UNRESOLVED because no pack release has
    a body file. What a pack actually carries is skillVersions, so referencing one has to mean the
    member skills join the injected set -- otherwise declaring it is bookkeeping with no effect.
    The root comes from the platform config or isolated store, never from a stored path.
    """
    members = {}
    for resource in lock.get('resources', []):
        if resource.get('kind') != 'pack':
            continue
        root = _lock_root(engine, lock, 'pack', resource['id'], store)
        try:
            manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            raise Rejected('CONTEXT_UNRESOLVED', 'Pack release manifest cannot be read: ' + str(resource.get('id')))
        versions = manifest.get('skillVersions') or {}
        for ident in manifest.get('skillIds') or []:
            members.setdefault(ident, versions.get(ident))
    return members

def declared_context(lock, engine, store=None):
    """What this run must read into every prompt: the locked selection, not a re-parse of files.

    Skills come from ``execution.contextSkills`` (prepare already resolved workflow-vs-scenario). An
    older lock without that key falls back to the workflow manifest, which is the same set.
    Packs are not scenario-selectable in this generation."""
    (kind, ident) = helpers_plan.selection_ref(lock['selection']['workflow'])
    workflow = next((r for r in lock.get('resources', []) if r.get('kind') == kind and r.get('id') == ident), None)
    if workflow is None or kind != 'workflow':
        raise Rejected('CONTEXT_UNRESOLVED', 'Run lock does not carry the selected workflow release: ' + str(lock['selection']['workflow']))
    root = _lock_root(engine, lock, 'workflow', ident, store)
    try:
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise Rejected('CONTEXT_UNRESOLVED', 'Selected workflow manifest cannot be read: ' + str(lock['selection']['workflow']))
    dependencies = manifest.get('dependencies') or {}
    declared = dict(helpers_plan._bundled_skills_map(root))
    dep_skills = dependencies.get('skills') or {}
    if isinstance(dep_skills, dict):
        declared.update(dep_skills)
    pinned = (lock.get('execution') or {}).get('contextSkills')
    if pinned is None:
        skills = dict(declared)
    else:
        skills = {ident: declared.get(ident) for ident in pinned}
    if (lock.get('execution') or {}).get('x-skillDeliveryTrace') is None:
        locked_rows = {row.get('id') for row in lock.get('resources', []) if row.get('kind') == 'skill'}
        for (ident, version) in pack_member_skills(lock, engine, store=store).items():
            if ident in locked_rows:
                skills.setdefault(ident, version)
    return {'packs': dependencies.get('packs') or {}, 'skills': skills}

def verify_context(lock, engine, store=None):
    """Called before the lock is committed: a declared dependency the pipes could not resolve
    must stop the run here, not silently deliver a prompt without its context.
    Upgraded (#142 Q6) to strict bidirectional SHA256SUMS verification.
    """
    import resource_store
    rows = context_resources(lock)
    declared = declared_context(lock, engine, store=store)
    for kind in ('pack', 'skill'):
        for ident in sorted(declared.get(kind + 's') or {}):
            row = rows.get((kind, ident))
            if row is None:
                raise Rejected('CONTEXT_UNRESOLVED', 'Declared ' + kind + ' dependency is not resolved in this run lock: ' + ident + '@' + str((declared.get(kind + 's') or {}).get(ident)))
            root = _lock_root(engine, lock, kind, ident, store)
            try:
                resource_store.verify_tree_strict(root, expected_sums_sha256=row.get('sha256'), verify_subroots=True)
            except (OSError, ValueError) as exc:
                raise Rejected('INTEGRITY_MISMATCH', 'Locked ' + kind + ' digest changed: ' + ident + ' (' + str(exc) + ')')

def _xml_esc(value):
    return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def _xml_attr_esc(value):
    return _xml_esc(value).replace('"', '&quot;')

def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        return None
    for idx in range(1, len(lines)):
        if lines[idx] == '---':
            import yaml
            try:
                data = yaml.safe_load('\n'.join(lines[1:idx]))
            except Exception:
                return None
            return data if isinstance(data, dict) else None
    return None

def build_menu_snapshot(engine, lock, store=None):
    """Scan owner agent_root/skills only (never global tool/skills) with full release_hash verification.
    Returns {'snapshot': {...}, 'skipped': [...]} or None when run has no locked agent root.
    """
    agent = (lock.get('selection') or {}).get('agent')
    if not agent:
        return None
    (agent_kind, agent_ident) = helpers_plan.selection_ref(agent)
    agent_root = _ag_root(engine, lock, agent_ident, store) if agent_kind == 'agent' else _lock_root(engine, lock, agent_kind, agent_ident, store)
    skills_dir = agent_root / 'skills'
    if not skills_dir.is_dir():
        return None
    from context_budget import release_hash, safe
    items = []
    skipped = []
    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name == '__pycache__':
            continue
        sid = entry.name
        if not (entry / 'SHA256SUMS').is_file():
            skipped.append({'id': sid, 'reason': 'missing-sha256sums'})
            continue
        try:
            pkg_hash = release_hash(entry)
        except (OSError, ValueError) as exc:
            raise Rejected('INTEGRITY_MISMATCH', 'Skill package integrity failed during menu scan: ' + sid + ' (' + str(exc) + ')')
        try:
            manifest = json.loads((entry / 'manifest.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            skipped.append({'id': sid, 'reason': 'unreadable-manifest'})
            continue
        entry_rel = manifest.get('entry') or 'SKILL.md'
        try:
            entry_path = safe(entry, entry_rel)
            entry_text = entry_path.read_text(encoding='utf-8-sig')
            entry_sha = file_hash(entry_path)
        except (OSError, ValueError, UnicodeError):
            skipped.append({'id': sid, 'reason': 'unreadable-entry'})
            continue
        fm = _parse_frontmatter(entry_text)
        name = fm.get('name') if isinstance(fm, dict) else None
        desc = fm.get('description') if isinstance(fm, dict) else None
        if not (isinstance(name, str) and name.strip() and isinstance(desc, str) and desc.strip()):
            skipped.append({'id': sid, 'reason': 'non-entry-missing-name-or-description'})
            continue
        dmi = bool(fm.get('disable-model-invocation') is True)
        items.append({
            'id': sid,
            'name': name.strip(),
            'description': ' '.join(desc.strip().splitlines()).strip(),
            'entryRel': entry_rel,
            'sha256': entry_sha,
            'contentManifestSha256': pkg_hash,
            'disableModelInvocation': dmi,
        })
    return {'snapshot': {'schema': 'ai-skill-menu-snapshot/v1', 'skills': items}, 'skipped': skipped}

def render_available_skills_xml(snapshot, engine, lock, store=None):
    """Project locked menu snapshot into <available_skills> XML with runtime-resolved paths."""
    skills = (snapshot or {}).get('skills') or []
    if not skills:
        return ''
    agent = (lock.get('selection') or {}).get('agent')
    if not agent:
        return ''
    (agent_kind, agent_ident) = helpers_plan.selection_ref(agent)
    agent_root = _ag_root(engine, lock, agent_ident, store) if agent_kind == 'agent' else _lock_root(engine, lock, agent_kind, agent_ident, store)
    skills_root = (agent_root / 'skills').resolve()
    from context_budget import release_hash, safe
    lines = ['<available_skills base="' + _xml_attr_esc(skills_root.as_posix()) + '" paths="relative-to-base">']
    for row in skills:
        sid = row['id']
        sroot = agent_root / 'skills' / sid
        try:
            pkg_hash = release_hash(sroot)
        except (OSError, ValueError) as exc:
            raise Rejected('INTEGRITY_MISMATCH', 'Skill package integrity failed during menu render: ' + sid + ' (' + str(exc) + ')')
        if pkg_hash != row.get('contentManifestSha256'):
            raise Rejected('INTEGRITY_MISMATCH', 'Menu skill digest changed since prepare: ' + sid)
        entry_rel = row.get('entryRel') or 'SKILL.md'
        entry_path = safe(sroot, entry_rel)
        if file_hash(entry_path) != row.get('sha256'):
            raise Rejected('INTEGRITY_MISMATCH', 'Menu skill entry sha256 changed since prepare: ' + sid)
        try:
            rel_dir = sroot.resolve().relative_to(skills_root).as_posix()
            rel_path = entry_path.resolve().relative_to(skills_root).as_posix()
        except ValueError as exc:
            raise Rejected('INTEGRITY_MISMATCH', 'Menu skill path escapes skills root: ' + sid + ' (' + str(exc) + ')')
        attr = ' model-invocable="false"' if row.get('disableModelInvocation') else ''
        lines.append(
            '<skill' + attr + '>'
            + '<id>' + _xml_esc(sid) + '</id>'
            + '<name>' + _xml_esc(row.get('name', '')) + '</name>'
            + '<description>' + _xml_esc(row.get('description', '')) + '</description>'
            + '<path>' + _xml_esc(rel_path) + '</path>'
            + '<dir>' + _xml_esc(rel_dir) + '</dir>'
            + '<sha256>' + _xml_esc(row.get('sha256', '')) + '</sha256>'
            + '</skill>'
        )
    lines.append('</available_skills>')
    return '\n'.join(lines)

def menu_document_for_lock(store, lock, engine):
    expected_sha = (lock.get('execution') or {}).get('catalogSha256')
    if not expected_sha:
        return ''
    snap_path = store.root / 'catalog' / 'menu-snapshot.json'
    if not snap_path.is_file() or file_hash(snap_path) != expected_sha:
        raise Rejected('INTEGRITY_MISMATCH', 'Locked catalog menu snapshot missing or changed')
    try:
        snapshot = json.loads(snap_path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise Rejected('INTEGRITY_MISMATCH', 'Locked catalog menu snapshot unreadable')
    return render_available_skills_xml(snapshot, engine, lock, store=store)

def context_documents(lock, engine, store=None):
    """F-1: read the skill/pack documents this run's workflow declared, in lock order.

    Nothing here resolves versions -- the lock already froze them; this is the reader that was
    missing. Digests are re-checked on the way in with full bidirectional verification so a
    tampered SKILL.md or unlisted file is caught immediately. Comment header format is kept
    unchanged (directory paths are provided via the <available_skills> menu <dir> element).
    """
    from context_budget import release_hash
    import resource_store
    use_strict = helpers_plan._isolation_meta(lock) is not None
    rows = context_resources(lock)
    declared = declared_context(lock, engine, store=store)
    documents = []
    for kind in ('skill',):
        for ident in sorted(declared.get(kind + 's') or {}):
            row = rows.get((kind, ident))
            if row is None:
                raise Rejected('CONTEXT_UNRESOLVED', 'Declared ' + kind + ' dependency is not resolved in this run lock: ' + ident)
            root = _lock_root(engine, lock, kind, ident, store)
            try:
                manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                raise Rejected('CONTEXT_UNRESOLVED', kind.capitalize() + ' release manifest cannot be read: ' + ident)
            try:
                pkg_hash = resource_store.verify_tree_strict(root, row.get('sha256'), verify_subroots=True) if use_strict else release_hash(root)
            except (OSError, ValueError) as exc:
                raise Rejected('INTEGRITY_MISMATCH', 'Locked ' + kind + ' integrity failed: ' + ident + ' (' + str(exc) + ')')
            if pkg_hash != row.get('sha256'):
                raise Rejected('INTEGRITY_MISMATCH', 'Locked ' + kind + ' digest changed: ' + ident)
            manifest_sha256 = file_hash(root / 'manifest.json')
            entry = manifest.get('entry') or kind.upper() + '.md'
            try:
                body = (root / entry).read_text(encoding='utf-8-sig')
            except (OSError, UnicodeError):
                raise Rejected('CONTEXT_UNRESOLVED', kind.capitalize() + ' entry document cannot be read: ' + ident)
            documents.append('<!-- ' + kind + ' ' + ident + '@' + str(manifest.get('version')) + ' manifestSha256=' + manifest_sha256[:16] + ' -->\n\n' + body)
    return documents

def locked_budget(lock, stages, window_tokens=None, engine=None, menu_xml='', store=None):
    from context_budget import evaluate, skill_body, estimate, window
    head = []
    policy = None
    declared_window = 256000
    agent = lock['selection'].get('agent')
    if agent:
        (kind, ident) = helpers_plan.selection_ref(agent)
        root = _ag_root(engine, lock, ident, store) if kind == 'agent' else _lock_root(engine, lock, kind, ident, store)
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
        head = [relative_path(root, manifest['prompt']).read_text(encoding='utf-8-sig')] + policy_documents(root, manifest)
        policy = manifest.get('x-contextBudget')
        declared_window = manifest.get('windowProfile', 256000)
    effective = min(window(declared_window), window(window_tokens)) if window_tokens else window(declared_window)
    rows = context_resources(lock)
    head_text = '\n\n'.join(head)
    input_tokens = estimate(json.dumps(lock['input']['parameters'], ensure_ascii=False))

    def _run_eval(skill_ids):
        bodies = {}
        for ident in skill_ids:
            root = _lock_root(engine, lock, 'skill', ident, store)
            label = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig')).get('version')
            bodies[ident] = skill_body(root, ident, label)
        rep = evaluate(head_text, bodies, stages, policy, effective, menu=menu_xml)
        rep['inputParameterTokens'] = input_tokens
        if input_tokens > effective - rep['runCap']:
            rep['failures'].append('input-parameters-exceed-reserved-window')
            rep['pass'] = False
        return rep

    r0_ids = sorted(declared_context(lock, engine, store=store)['skills'])
    report = _run_eval(r0_ids)
    trace = (lock.get('execution') or {}).get('x-skillDeliveryTrace')
    if (
        not report['pass']
        and isinstance(trace, dict)
        and trace.get('mode') == 'strict'
        and report['failures'] == ['auxiliary-cap']
        and trace.get('requestedOptional')
    ):
        r1_ids = sorted(set(trace.get('requestedRequired') or []))
        r1_report = _run_eval(r1_ids)
        if r1_report['pass']:
            lock['execution']['contextSkills'] = r1_ids
            trace['appliedPlan'] = 'R1'
            trace['demotedOptionalSkills'] = sorted(set(trace.get('requestedOptional') or []))
            return r1_report
        report = r1_report
    if not report['pass']:
        raise Rejected('CONTEXT_BUDGET_EXCEEDED', json.dumps(report, ensure_ascii=False) + '; choose a declared narrower scenario, split work with artifacts, or split stable responsibilities; no truncation performed')
    return report

def guard_delivery(store, lock, task):
    from context_budget import estimate
    budget = (lock.get('execution') or {}).get('contextBudget')
    if not budget:
        return
    current = estimate(task['prompt'])
    readings = budget['stageReadings']
    cap = min([r['cap'] for r in readings] or [budget['runCap']])
    previous = 0
    path = store.root / 'events.jsonl'
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            event = json.loads(line)
            if event.get('type') == 'prompt-delivered':
                previous += budget['maxFixedTokens']
    if current > cap or previous + current > budget['runCap']:
        raise Rejected('CONTEXT_BUDGET_EXCEEDED', 'Prompt delivery would exceed the pinned budget; no prompt delivered and no truncation performed')
    task['contextBudget'] = {'schema': 'ai-context-budget-delivery/v1', 'estimator': budget['estimator'], 'measure': 'estimate-not-tokenizer', 'fixedTokens': current, 'windowTokens': budget['windowTokens'], 'perDeliveryCap': cap, 'cumulativeUpperBound': previous + current, 'runCap': budget['runCap'], 'outerHistoryControlled': False}

def policy_documents(agent_root, manifest):
    """Read only real policy file references for the agent prompt context (F4).

    The contracts state that policies may be symbolic labels (for example
    'project-scoped') or explicit file references, and that only file
    references must exist; a profile/label string is never a path.  Entries
    with a path separator are treated as file references (and must exist);
    single-segment entries are read when a matching file exists and otherwise
    skipped as labels.
    """
    documents = []
    for name in manifest.get('policies', []):
        if not isinstance(name, str) or not name.strip():
            continue
        if '/' in name.replace('\\', '/') or (agent_root / name).is_file():
            documents.append(relative_path(agent_root, name).read_text(encoding='utf-8-sig'))
    return documents
