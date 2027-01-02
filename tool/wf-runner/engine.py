# -*- coding: utf-8 -*-

'Phase 1 serial prepare/next/submit/status/stop implementation; 3.0 adds the software-call action.'

# GENERATED from tool/wf-runner/src/ DO NOT EDIT

import copy

import json

from pathlib import Path

import re

from jsonschema import Draft202012Validator, FormatChecker

from jsonschema.exceptions import ValidationError

from referencing import Registry, Resource

import gate_exec

import resource_store

from resolution import Resolver, _resolve_embedded_agent_root, source

from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

TERMINAL = {'succeeded', 'failed', 'stopped'}

def local_schema(c, root, reference, value):
    path = relative_path(root, reference)
    schema = c.lint.read_json(path)
    resources = []
    (todo, seen) = ([path], set())
    while todo:
        item = todo.pop()
        if item in seen:
            continue
        seen.add(item)
        document = c.lint.read_json(item)
        Draft202012Validator.check_schema(document)
        resources.append((item.as_uri(), Resource.from_contents(document, default_specification=__import__('referencing.jsonschema', fromlist=['DRAFT202012']).DRAFT202012)))

        def refs(node):
            if isinstance(node, dict):
                if '$ref' in node and (not node['$ref'].startswith('#')):
                    target = node['$ref'].partition('#')[0]
                    todo.append(relative_path(item.parent, target))
                for child in node.values():
                    refs(child)
            elif isinstance(node, list):
                for child in node:
                    refs(child)
        refs(document)
    registry = Registry().with_resources(resources)
    Draft202012Validator(schema, registry=registry, _resolver=registry.resolver(path.as_uri()), format_checker=FormatChecker()).validate(value)

def render_stage_arguments(root, stage, mapping, parameters, lint):
    """⑤ Render a declarative argument mapping (name -> CLI flag) into a literal argv list.

    The mapping keys name properties of the stage's own input schema; a key is emitted only
    when the parameter is present. The form is limited to the entry stage, whose input is the
    prepared parameter set -- a later stage's input is an upstream artifact and therefore not
    knowable at compile time, so those stages keep the literal argv form.
    """
    if stage.get('dependsOn'):
        raise Rejected('INVALID_REQUEST', 'Declarative arguments are only supported on the entry stage')
    inputs = stage.get('inputs')
    if not inputs:
        raise Rejected('INVALID_REQUEST', 'Declarative arguments require a stage input schema')
    schema = lint.read_json(relative_path(root, inputs))
    properties = schema.get('properties') or {}
    for (name, flag) in sorted(mapping.items()):
        if name not in properties:
            raise Rejected('INVALID_REQUEST', 'Unknown argument mapping key: ' + str(name))
        if not isinstance(flag, str) or not flag.startswith('-') or ' ' in flag:
            raise Rejected('INVALID_REQUEST', 'Argument mapping value must be a CLI flag: ' + str(name))
    argv = []
    for (name, flag) in sorted(mapping.items()):
        if name not in parameters:
            continue
        value = parameters[name]
        if isinstance(value, bool):
            if value:
                argv.append(flag)
        elif value is None:
            continue
        elif isinstance(value, list):
            argv.append(flag)
            argv += [str(item) for item in value]
        else:
            argv += [flag, str(value)]
    return argv

def render_software_arguments(root, stage, mapping, parameters, lint):
    """3.0 §6.1: render a declarative mapping (run parameter -> capability argument name).

    Same discipline as the script form: the keys must be properties of this stage's own input
    schema, and a parameter that is absent is simply not sent. Unlike a CLI argv, the value
    here is a name, so the capability's input schema (gate 6) is what judges the types.
    """
    if stage.get('dependsOn'):
        raise Rejected('INVALID_REQUEST', 'Declarative software arguments are only supported on the entry stage')
    inputs = stage.get('inputs')
    if not inputs:
        raise Rejected('INVALID_REQUEST', 'Declarative software arguments require a stage input schema')
    properties = lint.read_json(relative_path(root, inputs)).get('properties') or {}
    for (name, argument) in sorted(mapping.items()):
        if name not in properties:
            raise Rejected('INVALID_REQUEST', 'Unknown software argument mapping key: ' + str(name))
        if not isinstance(argument, str) or not re.match('^[A-Za-z0-9_.-]+$', argument):
            raise Rejected('INVALID_REQUEST', 'Software argument mapping value must be a name: ' + str(name))
    arguments = {}
    for (name, argument) in sorted(mapping.items()):
        if name not in parameters or parameters[name] is None:
            continue
        arguments[argument] = parameters[name]
    return arguments

SCENARIO_STAGE_FIELDS = ('id', 'action', 'worker', 'dependsOn', 'onFail', 'promptRef', 'repairPromptRef', 'script', 'repairScript', 'outputs', 'gates', 'software', 'capability', 'externalBoundary', 'arguments', 'maxIterations')

def expand_scenario(definition, scenario, declared_skills=None):
    """Apply one scenario to the base stage graph (F-2).

    A v2 document has no scenarios: it passes through untouched and answers scenario=None, so the
    expansion step cannot change what today's 113 releases compile to. `declared_skills` is the
    manifest's dependency set -- the same source the version pipes resolve from, so a scenario can
    only pick a skill this run already pins a version for.
    """
    base = copy.deepcopy(definition['stages'])
    required = list(definition.get('requiredStages') or [])
    if definition.get('schema') != 'ai-workflow-definition/v3':
        if scenario:
            raise Rejected('INVALID_REQUEST', 'This workflow declares no scenarios, so it accepts no scenario parameter: ' + str(scenario) + ' (definition schema: ' + str(definition.get('schema')) + ')')
        return (base, {'scenario': None, 'requiredStages': required, 'skills': [], 'defaults': {}})
    scenarios = definition.get('scenarios') or {}
    name = scenario or definition.get('defaultScenario')
    if name is None:
        raise Rejected('INVALID_REQUEST', 'A v3 workflow must declare defaultScenario; refusing to invent one')
    if name not in scenarios:
        raise Rejected('INVALID_REQUEST', 'Unknown scenario "' + str(name) + '" for this workflow; declared scenarios: ' + (', '.join(sorted(scenarios)) or '(none)'))
    body = scenarios[name] or {}
    stages = base
    by_id = {stage['id']: stage for stage in stages}
    for ident in body.get('remove') or []:
        if ident in required:
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" removes a mandatory stage: ' + str(ident))
        if ident not in by_id:
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" removes an unknown stage: ' + str(ident))
        stages = [stage for stage in stages if stage['id'] != ident]
        by_id.pop(ident)
    for patch in body.get('replace') or []:
        ident = patch.get('id')
        if ident not in by_id:
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" replaces an unknown stage: ' + str(ident))
        if patch.get('dependsOn'):
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" cannot rewire dependsOn through replace; add the stage and remove the old one so the DAG stays reviewable')
        merged = copy.deepcopy(by_id[ident])
        merged.update({key: value for (key, value) in copy.deepcopy(patch).items() if key != 'id'})
        by_id[ident] = merged
        stages = [merged if stage['id'] == ident else stage for stage in stages]
    for stage in body.get('add') or []:
        ident = stage.get('id')
        if ident in by_id:
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" adds a stage the workflow already has: ' + str(ident))
        by_id[ident] = stage
        stages.append(copy.deepcopy(stage))
    for (ident, gate_names) in (body.get('gates') or {}).items():
        if ident not in by_id:
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" sets gates on an unknown stage: ' + str(ident))
        by_id[ident]['gates'] = list(gate_names or [])
    order = body.get('order')
    if order:
        if sorted(order) != sorted(by_id) or len(order) != len(set(order)):
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" order is not a permutation of the expanded stages: ' + ', '.join(sorted(set(by_id) ^ set(order))))
        slots = {stage['id']: stage for stage in stages}
        stages = [slots[ident] for ident in order]
    declared_skills = declared_skills or {}
    skills = []
    for reference in body.get('skills') or []:
        ident = str(reference).split('@')[0]
        if ident not in declared_skills:
            raise Rejected('INVALID_REQUEST', 'Scenario "' + str(name) + '" selects a skill the workflow does not declare: ' + str(reference) + ' (declared: ' + (', '.join(sorted(declared_skills)) or 'none') + ')')
        skills.append(ident)
    return (stages, {'scenario': name, 'requiredStages': required, 'skills': sorted(set(skills)), 'defaults': copy.deepcopy(body.get('defaults') or {})})

def expanded_graph_hash(c, manifest, definition, meta):
    """A digest of the graph this run will actually execute, scenario included.

    It names promptRef targets and gate names, not just stage ids: the T-P1 structural diff over the
    12 game workflows showed stage sets that are near-identical while their prompt bodies and gate
    declarations differ, so an id-only digest would let two different scenarios collide on one hash
    -- which is exactly the silent version swap 红线 2 forbids.
    """
    rows = []
    for stage in definition['stages']:
        rows.append({key: copy.deepcopy(stage[key]) for key in SCENARIO_STAGE_FIELDS if key in stage})
    used = {gate for stage in definition['stages'] for gate in stage.get('gates') or []}
    gates = {name: {'type': (decl or {}).get('type'), 'schema': (decl or {}).get('schema')} for (name, decl) in (definition.get('gateDefinitions') or {}).items() if name in used}
    return c.hash({'kind': 'ai-expanded-graph/v1', 'workflow': str(manifest.get('id')), 'scenario': meta['scenario'], 'requiredStages': sorted(meta['requiredStages']), 'skills': meta['skills'], 'roles': sorted(definition.get('roles') or []), 'stages': rows, 'gateDefinitions': gates})

def _bundled_skills_map(wf_root):
    """Map 78 #94: discover self-contained skills bundled in <agent-root>/skills/<id>/."""
    wf_path = Path(wf_root)
    if wf_path.name != 'workflow':
        return {}
    skills_dir = wf_path.parent / 'skills'
    if not skills_dir.is_dir():
        return {}
    out = {}
    for sd in sorted(skills_dir.iterdir()):
        mf_path = sd / 'manifest.json'
        if sd.is_dir() and mf_path.is_file() and (sd / 'SHA256SUMS').is_file():
            try:
                sm = json.loads(mf_path.read_text(encoding='utf-8-sig'))
                out[sd.name] = str(sm.get('version') or '')
            except (OSError, ValueError):
                pass
    return out

def _runs_root_for(engine, store=None):
    if store is not None:
        return Path(store.root).resolve().parent
    return Path(engine.runs).resolve()

def _isolation_meta(lock):
    try:
        return resource_store.validate_isolation_meta(lock)
    except ValueError as exc:
        raise Rejected('INTEGRITY_MISMATCH', str(exc)) from exc

def _isolated_root_if_active(engine, lock, kind, ident, store=None):
    meta = _isolation_meta(lock)
    if meta is None:
        return None
    if kind not in resource_store.ISOLATED_KINDS or (kind == 'workflow' and ident == 'repo-lint'):
        return None
    try:
        plat = unlinked(engine.config['platformRoot']) if engine.config.get('platformRoot') else None
        return resource_store.resolve_isolated_root(_runs_root_for(engine, store), plat, lock, kind, ident)
    except ValueError as exc:
        raise Rejected('HASH_MISMATCH', str(exc)) from exc

def _embedded_parent_for_lock(lock):
    sel = (lock or {}).get('selection') or {}
    if (lock or {}).get('schemaVersion') == 'ai-run-lock/v1.5':
        return sel.get('embeddedParent')
    return sel.get('x-embeddedParent')

def _agent_root_for_lock(engine, lock, agent_ident, store=None):
    """Map 78 #94 + #142 P0-7a + #146 v1.5: resolve from platform store when isolated; no live fallback."""
    iso_root = _isolated_root_if_active(engine, lock, 'agent', agent_ident, store=store)
    if iso_root is not None:
        return iso_root
    ep = _embedded_parent_for_lock(lock)
    if isinstance(ep, dict) and ep.get('kind') == 'workflow' and ep.get('id'):
        iso_parent = _isolated_root_if_active(engine, lock, ep['kind'], ep['id'], store=store)
        (peer_root, _, _) = _resolve_embedded_agent_root(engine.config['toolRoot'], engine.config['agentRoot'], agent_ident, ep, isolated_parent_root=iso_parent)
        return peer_root
    return engine.resource_root('agent', agent_ident)

def _lock_resource_root(engine, lock, kind, ident, store=None):
    """Map 78 #94 + #142 P0-7a: resolve strictly from platform store when isolated; no live fallback."""
    iso_root = _isolated_root_if_active(engine, lock, kind, ident, store=store)
    if iso_root is not None:
        return iso_root
    agent_ref = (lock.get('selection') or {}).get('agent')
    if agent_ref and kind in ('workflow', 'skill'):
        (agent_kind, agent_ident) = selection_ref(agent_ref)
        if agent_kind == 'agent':
            aroot = _agent_root_for_lock(engine, lock, agent_ident, store=store)
            if kind == 'workflow':
                bundled_wf = aroot / 'workflow'
                if (bundled_wf / 'manifest.json').is_file():
                    try:
                        wm = json.loads((bundled_wf / 'manifest.json').read_text(encoding='utf-8-sig'))
                        if wm.get('id') == ident:
                            return unlinked(bundled_wf)
                    except (OSError, ValueError):
                        pass
            else:
                bundled_sk = aroot / 'skills' / ident
                if (bundled_sk / 'manifest.json').is_file() and (bundled_sk / 'SHA256SUMS').is_file():
                    return unlinked(bundled_sk)
    if kind == 'agent':
        return _agent_root_for_lock(engine, lock, ident, store=store)
    return engine.resource_root(kind, ident)

def compile_plan(c, root, parameters, scenario=None):
    manifest = c.lint.read_json(root / 'manifest.json')
    local_schema(c, root, manifest['inputSchema'], parameters)
    definition = c.lint.yaml.load((root / manifest['entry']).read_text(encoding='utf-8-sig'), Loader=c.lint.UniqueLoader)
    schema = c.lint.read_json(c.definition_schema_for(definition.get('schema')))
    Draft202012Validator(schema).validate(definition)
    declared_skills = dict(_bundled_skills_map(root))
    dep_skills = (manifest.get('dependencies') or {}).get('skills') or {}
    if isinstance(dep_skills, dict):
        declared_skills.update(dep_skills)
    (expanded, meta) = expand_scenario(definition, scenario, declared_skills)
    definition = dict(definition, stages=expanded)
    parameters = dict(meta['defaults'], **parameters)
    graph_sha256 = expanded_graph_hash(c, manifest, definition, meta)
    ids = [s['id'] for s in definition['stages']]
    if len(set(ids)) != len(ids):
        raise Rejected('INVALID_REQUEST', 'Duplicate stage id')
    (visiting, visited) = (set(), set())
    by_id = {s['id']: s for s in definition['stages']}

    def visit(ident):
        if ident in visiting or ident not in by_id:
            raise Rejected('INVALID_REQUEST', 'Invalid stage DAG')
        if ident in visited:
            return
        visiting.add(ident)
        for dependency in by_id[ident].get('dependsOn', []):
            visit(dependency)
        visiting.remove(ident)
        visited.add(ident)
    stages = []
    for stage in definition['stages']:
        visit(stage['id'])
        if stage['worker'] not in ['none'] + definition.get('roles', []):
            raise Rejected('UNAUTHORIZED', 'Worker must be a declared role, never an implicit Agent')
        if stage['action'] not in {'prompt', 'script', 'software-call'}:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Action is outside the serial runner profile')
        if 'outputs' not in stage:
            raise Rejected('REQUIRED_GATE_MISSING', 'Every stage requires a real output schema')
        on_fail = stage.get('onFail', 'stop')
        repair_keys = set(stage) & {'maxIterations', 'repairPromptRef', 'repairScript'}
        if on_fail == 'repair':
            if stage['action'] == 'software-call':
                raise Rejected('INVALID_REQUEST', 'A software-call stage cannot declare onFail repair')
            iterations = stage.get('maxIterations')
            if not isinstance(iterations, int) or not 0 <= iterations <= 10:
                raise Rejected('INVALID_REQUEST', 'Repair requires an integer maxIterations within 0..10')
            expected_key = 'repairPromptRef' if stage['action'] == 'prompt' else 'repairScript'
            if not stage.get(expected_key):
                raise Rejected('INVALID_REQUEST', 'Repair requires an explicit ' + expected_key)
            if repair_keys - {expected_key, 'maxIterations'}:
                raise Rejected('INVALID_REQUEST', 'Repair entries do not match the stage action')
        elif on_fail == 'stop':
            if repair_keys:
                raise Rejected('INVALID_REQUEST', 'Repair entries require onFail repair')
        else:
            raise Rejected('INVALID_REQUEST', 'onFail must be stop or repair')
        gates = stage.get('gates', [])
        gate_contract = json.loads((Path(__file__).resolve().parent / 'schemas/gate.schema.json').read_text(encoding='utf-8-sig'))
        for gate in gates:
            declaration = definition.get('gateDefinitions', {}).get(gate)
            if not declaration or declaration.get('type') not in {'output-schema', *gate_exec.GENERIC_TYPES}:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'Required gate adapter is unavailable')
            if declaration['type'] in gate_exec.GENERIC_TYPES:
                try:
                    Draft202012Validator({'$ref': '#/$defs/declaration', '$defs': gate_contract['$defs']}).validate(declaration)
                except ValidationError as exc:
                    raise Rejected('INVALID_REQUEST', 'Gate declaration violates the gate contract: ' + str(exc.message)) from exc
                if declaration['type'] == 'json-schema':
                    relative_path(root, declaration['schema'])

        def anchor_text(reference):
            (filename, anchor) = reference.split('#stage:', 1)
            text = relative_path(root, filename).read_text(encoding='utf-8-sig')
            matches = re.findall('<!--\\s*stage:' + re.escape(anchor) + '\\s*-->(.*?)<!--\\s*/stage:' + re.escape(anchor) + '\\s*-->', text, re.S)
            if len(matches) != 1 or not matches[0].strip():
                raise Rejected('INVALID_REQUEST', 'Prompt anchor is missing or ambiguous')
            return matches[0].strip()
        bound = copy.deepcopy(stage)
        if stage['action'] == 'prompt':
            bound['prompt'] = anchor_text(stage['promptRef'])
            if on_fail == 'repair':
                bound['repairPrompt'] = anchor_text(stage['repairPromptRef'])
        elif stage['action'] == 'script':
            relative_path(root, stage['script'])
            if on_fail == 'repair':
                relative_path(root, stage['repairScript'])
            args = stage.get('arguments', {})
            timeout = args.get('timeoutSeconds', 30)
            if not isinstance(timeout, int) or not 1 <= timeout <= 3600:
                raise Rejected('INVALID_REQUEST', 'Invalid timeout')
            if 'argv' in args:
                if set(args) - {'argv', 'timeoutSeconds'}:
                    raise Rejected('INVALID_REQUEST', 'Script argv and a declarative mapping cannot be combined')
                if not isinstance(args['argv'], list) or not all((isinstance(a, str) for a in args['argv'])):
                    raise Rejected('INVALID_REQUEST', 'Script requires structured argv')
                bound['arguments'] = {'argv': list(args['argv']), 'timeoutSeconds': timeout}
            elif set(args) - {'timeoutSeconds'}:
                mapping = {name: value for (name, value) in args.items() if name != 'timeoutSeconds'}
                bound['arguments'] = {'argv': render_stage_arguments(root, stage, mapping, parameters, c.lint), 'timeoutSeconds': timeout}
            else:
                bound['arguments'] = {'argv': [], 'timeoutSeconds': timeout}
        else:
            for key in ('software', 'capability'):
                if not isinstance(stage.get(key), str) or not stage[key]:
                    raise Rejected('INVALID_REQUEST', 'A software-call stage must name ' + key)
            if stage.get('script') or stage.get('promptRef'):
                raise Rejected('INVALID_REQUEST', 'A software-call stage carries neither a script nor a prompt')
            args = stage.get('arguments', {})
            timeout = args.get('timeoutSeconds', 60)
            if not isinstance(timeout, int) or not 1 <= timeout <= 3600:
                raise Rejected('INVALID_REQUEST', 'Invalid timeout')
            if 'argv' in args:
                raise Rejected('INVALID_REQUEST', 'Software arguments are mapped by name, never as argv')
            mapping = {name: value for (name, value) in args.items() if name != 'timeoutSeconds'}
            bound['softwareCall'] = {'softwareId': stage['software'], 'capability': stage['capability'], 'arguments': render_software_arguments(root, stage, mapping, parameters, c.lint), 'timeoutSeconds': timeout, 'externalBoundary': copy.deepcopy(stage.get('externalBoundary'))}
            bound.pop('arguments', None)
        stages.append(bound)
    return {'workflowRoot': str(root), 'manifest': manifest, 'stages': stages, 'gateDefinitions': definition.get('gateDefinitions', {}), 'scenario': meta['scenario'], 'scenarioSkills': meta['skills'], 'requiredStages': meta['requiredStages'], 'expandedGraphSha256': graph_sha256}

def plan_capability_gap(stages, manifest, descriptor):
    """ADR-1 / gate 2 / CAP-01: expand required plan capabilities and intersect with a
    platform's v2 descriptor facets. Pure and platform-literal-free. Returns a sorted
    gap list; empty means every required capability is declared supported. Only invoked
    when a platform declares an ai-platform-descriptor/v2; legacy `checks` platforms keep
    the prior all(checks) gate (this must not change their behavior)."""
    if not isinstance(descriptor, dict) or descriptor.get('schema') != 'ai-platform-descriptor/v2':
        return []
    gaps = []
    facets = descriptor.get('actions', {}) if isinstance(descriptor.get('actions'), dict) else {}
    required_actions = sorted({s.get('action') for s in stages if s.get('action')})
    for action in required_actions:
        facet = facets.get(action)
        if not (isinstance(facet, dict) and facet.get('supported') is True):
            gaps.append('action:' + str(action))
    required_profiles = sorted(set(manifest.get('requiredProfiles') or []))
    profiles = descriptor.get('profiles', {}) if isinstance(descriptor.get('profiles'), dict) else {}
    for prof in required_profiles:
        entry = profiles.get(prof)
        if not (isinstance(entry, dict) and entry.get('declared') is True):
            gaps.append('profile:' + str(prof))
    operations = set(descriptor.get('operations') or [])
    for op in ('prepare', 'next', 'submit', 'stop'):
        if op not in operations:
            gaps.append('operation:' + op)
    return sorted(set(gaps))

def selection_ref(value):
    """``kind:id`` -- the one string form the run lock keeps for a selection (Map 3 §2)."""
    if not isinstance(value, str) or ':' not in value:
        raise Rejected('CONTEXT_UNRESOLVED', 'Run lock selection is not a kind:id reference: ' + repr(value))
    (kind, _, ident) = value.partition(':')
    if not kind or not ident:
        raise Rejected('CONTEXT_UNRESOLVED', 'Run lock selection is not a kind:id reference: ' + repr(value))
    return (kind, ident)

def resource_id(ident):
    """A locked id is one path segment; anything else cannot name a resource root."""
    if not isinstance(ident, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', ident) or ident in ('.', '..'):
        raise Rejected('UNAUTHORIZED', 'Unsafe resource id in a run lock: ' + repr(ident))
    return ident

def flat_root(config, contracts, kind, ident):
    """Map a locked (kind, id) to its resource root (Map 3 §1: no versions/, no current.json).

    Every source is a platform config value or the contracts release the engine already holds;
    nothing here resolves a version or reads a registry.
    """
    resource_id(ident)
    tool = Path(config['toolRoot'])
    if kind == 'agent':
        return unlinked(Path(config['agentRoot']) / ident)
    if kind == 'skill':
        return unlinked(tool / 'skills' / ident)
    if kind == 'pack':
        return unlinked(tool / 'packs' / ident)
    if kind == 'workflow':
        if ident == 'repo-lint':
            return unlinked(contracts.scanner)
        return unlinked(tool / ident)
    if kind == 'tool':
        return unlinked(tool / ident)
    if kind == 'runner':
        if ident != 'wf-runner':
            raise Rejected('VERSION_CONFLICT', 'The platform declares one runner root; a run lock naming runner:' + ident + ' cannot be verified here')
        return unlinked(config['runner'])
    if kind == 'contracts':
        if ident != 'runtime-contracts':
            raise Rejected('VERSION_CONFLICT', 'The platform declares one contracts root; a run lock naming contracts:' + ident + ' cannot be verified here')
        return unlinked(contracts.release)
    if kind in ('interpreter', 'library', 'renderer'):
        key = 'hostEnvironmentManifest' if ident == 'runner-python' else 'environmentManifest'
        path = config.get(key)
        if not path:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'This platform declares no config.' + key + ', so the locked environment row ' + kind + ':' + ident + ' has no file whose digest could be verified')
        return unlinked(path)
    raise Rejected('INVALID_REQUEST', 'Unknown resource kind in a run lock: ' + str(kind))

def lock_resources(rows):
    """Project resolved rows onto the run lock's one shape: {kind, id, sha256} (Map 3 §2).

    ``sha256`` is sha256(SHA256SUMS bytes) for a resource root and the file digest for an
    environment row -- the same definition the registry uses. No version, path, provenance or
    edge is written.
    """
    (projected, seen) = ([], set())
    for row in rows:
        key = (row['kind'], row['id'])
        if key in seen:
            raise Rejected('INVALID_REQUEST', 'Run lock carries two rows for one resource: ' + row['kind'] + ':' + row['id'])
        seen.add(key)
        projected.append({'kind': row['kind'], 'id': row['id'], 'sha256': row['contentManifestSha256']})
    return projected

import os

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
        (kind, ident) = selection_ref(key)
        return identity(next((row for row in rows if row.get('kind') == kind and row.get('id') == ident), None))
    stages = plan.get('stages') or []
    manifest = plan.get('manifest') or {}
    required = ['action:' + action for action in sorted({stage.get('action') for stage in stages if stage.get('action')})]
    required += ['profile:' + profile for profile in sorted(set(manifest.get('requiredProfiles') or []))]
    gaps = plan_capability_gap(stages, manifest, (capabilities or {}).get('descriptor'))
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
    if store is None or _isolation_meta(lock) is None:
        return _lock_resource_root(engine, lock, kind, ident)
    return _lock_resource_root(engine, lock, kind, ident, store=store)

def _ag_root(engine, lock, ident, store=None):
    if store is None or _isolation_meta(lock) is None:
        return _agent_root_for_lock(engine, lock, ident)
    return _agent_root_for_lock(engine, lock, ident, store=store)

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
    (kind, ident) = selection_ref(lock['selection']['workflow'])
    workflow = next((r for r in lock.get('resources', []) if r.get('kind') == kind and r.get('id') == ident), None)
    if workflow is None or kind != 'workflow':
        raise Rejected('CONTEXT_UNRESOLVED', 'Run lock does not carry the selected workflow release: ' + str(lock['selection']['workflow']))
    root = _lock_root(engine, lock, 'workflow', ident, store)
    try:
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise Rejected('CONTEXT_UNRESOLVED', 'Selected workflow manifest cannot be read: ' + str(lock['selection']['workflow']))
    dependencies = manifest.get('dependencies') or {}
    declared = dict(_bundled_skills_map(root))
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
    (agent_kind, agent_ident) = selection_ref(agent)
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
        items.append({'id': sid, 'name': name.strip(), 'description': ' '.join(desc.strip().splitlines()).strip(), 'entryRel': entry_rel, 'sha256': entry_sha, 'contentManifestSha256': pkg_hash, 'disableModelInvocation': dmi})
    return {'snapshot': {'schema': 'ai-skill-menu-snapshot/v1', 'skills': items}, 'skipped': skipped}

def render_available_skills_xml(snapshot, engine, lock, store=None):
    """Project locked menu snapshot into <available_skills> XML with runtime-resolved paths."""
    skills = (snapshot or {}).get('skills') or []
    if not skills:
        return ''
    agent = (lock.get('selection') or {}).get('agent')
    if not agent:
        return ''
    (agent_kind, agent_ident) = selection_ref(agent)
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
        lines.append('<skill' + attr + '>' + '<id>' + _xml_esc(sid) + '</id>' + '<name>' + _xml_esc(row.get('name', '')) + '</name>' + '<description>' + _xml_esc(row.get('description', '')) + '</description>' + '<path>' + _xml_esc(rel_path) + '</path>' + '<dir>' + _xml_esc(rel_dir) + '</dir>' + '<sha256>' + _xml_esc(row.get('sha256', '')) + '</sha256>' + '</skill>')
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
    use_strict = _isolation_meta(lock) is not None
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
        (kind, ident) = selection_ref(agent)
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
    if not report['pass'] and isinstance(trace, dict) and (trace.get('mode') == 'strict') and (report['failures'] == ['auxiliary-cap']) and trace.get('requestedOptional'):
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

from contextlib import contextmanager

from datetime import datetime, timedelta, timezone

import hashlib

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

NEW_V13_EVENT_TYPES = frozenset({'interrupt-raised', 'interrupt-resumed', 'superstep-started', 'superstep-completed', 'children-scheduled', 'children-settled'})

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
                (ct, et, kt, ut) = (FILETIME(), FILETIME(), FILETIME(), FILETIME())
                ok = kernel32.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut))
                if not ok:
                    return None
                val = int(ct.dwHighDateTime) << 32 | int(ct.dwLowDateTime)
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
        conn.execute('CREATE TABLE IF NOT EXISTS events ( run_id TEXT NOT NULL, sequence INTEGER NOT NULL, commit_id TEXT NOT NULL, event_json TEXT NOT NULL, event_sha256 TEXT NOT NULL, PRIMARY KEY(run_id, sequence))')
        conn.execute('CREATE TABLE IF NOT EXISTS run_state ( run_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, state_sha256 TEXT NOT NULL, state_rev INTEGER NOT NULL, last_seq INTEGER NOT NULL, activation_id TEXT NOT NULL, authority_state TEXT NOT NULL, materialized_rev INTEGER NOT NULL DEFAULT -1, updated_at TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS receipts ( run_id TEXT NOT NULL, idempotency_hash TEXT NOT NULL, request_sha256 TEXT NOT NULL, receipt_path TEXT NOT NULL, receipt_json TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(run_id, idempotency_hash))')
        conn.execute('CREATE TABLE IF NOT EXISTS commits ( commit_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, prev_rev INTEGER, new_rev INTEGER NOT NULL, event_count INTEGER NOT NULL, receipt_hash TEXT, created_at TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS leases ( run_id TEXT NOT NULL, kind TEXT NOT NULL, holder_end TEXT NOT NULL, holder_pid INTEGER NOT NULL, holder_start_time TEXT, holder_token TEXT NOT NULL, epoch INTEGER NOT NULL, acquired_at TEXT NOT NULL, heartbeat_at TEXT NOT NULL, expires_at TEXT NOT NULL, PRIMARY KEY(run_id, kind))')
        conn.execute('CREATE TABLE IF NOT EXISTS channel_values ( run_id TEXT NOT NULL, channel TEXT NOT NULL, superstep INTEGER NOT NULL, value_json TEXT, value_path TEXT, value_sha256 TEXT NOT NULL, value_size INTEGER NOT NULL CHECK (value_size >= 0), updated_at TEXT NOT NULL, PRIMARY KEY(run_id, channel), CHECK ((value_json IS NULL) <> (value_path IS NULL)))')
        conn.execute("CREATE TABLE IF NOT EXISTS interrupts ( run_id TEXT NOT NULL, interrupt_id TEXT NOT NULL, node_id TEXT NOT NULL, superstep INTEGER NOT NULL CHECK (superstep >= 0), status TEXT NOT NULL CHECK (status IN ('raised','resumed','cancelled')), decision_path TEXT, decision_sha256 TEXT, decision_size INTEGER, actor TEXT, raised_event_seq INTEGER NOT NULL, raised_at TEXT NOT NULL, resumed_event_seq INTEGER, resumed_at TEXT, cancelled_event_seq INTEGER, cancelled_at TEXT, PRIMARY KEY(run_id, interrupt_id), CHECK ((status != 'raised') OR (decision_path IS NULL AND decision_sha256 IS NULL AND decision_size IS NULL AND actor IS NULL AND resumed_event_seq IS NULL AND resumed_at IS NULL AND cancelled_event_seq IS NULL AND cancelled_at IS NULL)), CHECK ((status != 'resumed') OR (decision_path IS NOT NULL AND decision_sha256 IS NOT NULL AND decision_size IS NOT NULL AND actor IS NOT NULL AND resumed_event_seq IS NOT NULL AND resumed_at IS NOT NULL AND cancelled_event_seq IS NULL AND cancelled_at IS NULL)), CHECK ((status != 'cancelled') OR (cancelled_event_seq IS NOT NULL AND cancelled_at IS NOT NULL AND decision_path IS NULL AND decision_sha256 IS NULL AND decision_size IS NULL AND actor IS NULL AND resumed_event_seq IS NULL AND resumed_at IS NULL)))")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_interrupts_one_raised ON interrupts(run_id) WHERE status='raised'")
        conn.execute('CREATE TABLE IF NOT EXISTS run_children ( parent_run_id TEXT NOT NULL, child_run_id TEXT NOT NULL, node_id TEXT NOT NULL, branch_index INTEGER NOT NULL CHECK (branch_index >= 0), superstep INTEGER NOT NULL, child_lock_sha256 TEXT NOT NULL, created_at TEXT NOT NULL, child_platform TEXT NOT NULL, receipt_path TEXT, receipt_sha256 TEXT, receipt_size INTEGER, PRIMARY KEY(parent_run_id, child_run_id), UNIQUE(child_run_id), UNIQUE(parent_run_id, node_id, superstep, branch_index), CHECK ((receipt_path IS NULL AND receipt_sha256 IS NULL AND receipt_size IS NULL) OR (receipt_path IS NOT NULL AND receipt_sha256 IS NOT NULL AND receipt_size IS NOT NULL)), CHECK (receipt_size IS NULL OR receipt_size >= 0))')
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
                conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version' AND value = ?", (PLATFORM_DB_SCHEMA, PLATFORM_DB_LEGACY_SCHEMA))
            elif cur_sv != PLATFORM_DB_SCHEMA:
                raise Rejected('VERSION_CONFLICT', 'Unsupported platform.db schema_version: ' + cur_sv, retryable=False)
        defaults = {'schema_version': PLATFORM_DB_SCHEMA, 'owner_end': str(owner_end), 'db_state': 'active', 'created_at': _iso_utc()}
        for (key, value) in defaults.items():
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
    if not create and (not path.is_file()):
        return None
    if path.is_file():
        pre_conn = None
        try:
            pre_conn = sqlite3.connect(_ro_uri(path), timeout=5.0, isolation_level=None, uri=True)
            meta_row = pre_conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            has_meta = meta_row is not None and meta_row[0] == 'meta'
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
    conn.execute('INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, str(value)))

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
    doc = {'schema': RUN_AUTHORITY_SCHEMA, 'authority': 'sqlite', 'owner': str(owner_end), 'db': PLATFORM_DB_FILENAME, 'activationId': activation_id, 'state': authority_state}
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
        if marker.get('schema') != RUN_AUTHORITY_SCHEMA or marker.get('authority') != 'sqlite' or marker.get('owner') != str(owner_end) or (marker.get('db') != PLATFORM_DB_FILENAME) or (marker.get('activationId') != row['activation_id']):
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
        row = conn.execute('SELECT state_json, state_rev, last_seq, activation_id, authority_state FROM run_state WHERE run_id = ?', (run_id,)).fetchone()
        if row is None or int(row['state_rev']) < min_rev:
            conn.execute('COMMIT')
            return
        cur_rev = int(row['state_rev'])
        ev_rows = conn.execute('SELECT event_json FROM events WHERE run_id = ? ORDER BY sequence ASC', (run_id,)).fetchall()
        ev_bytes = b''.join((r[0].encode('utf-8') + b'\n' for r in ev_rows))
        _atomic_replace_bytes(run_dir / 'events.jsonl', ev_bytes)
        _atomic_replace_bytes(run_dir / 'state.json', row['state_json'].encode('utf-8') + b'\n')
        rec_rows = conn.execute('SELECT receipt_path, receipt_json FROM receipts WHERE run_id = ? ORDER BY receipt_path ASC', (run_id,)).fetchall()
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
        conn.execute('UPDATE run_state SET materialized_rev = ? WHERE run_id = ? AND state_rev = ?', (cur_rev, run_id, cur_rev))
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
                    row = conn.execute('SELECT receipt_json FROM receipts WHERE run_id = ? AND receipt_path = ?', (self.run_id, name)).fetchone()
                    if row is not None:
                        return json.loads(row['receipt_json'])
                finally:
                    conn.close()
        return self.c.read(relative_path(self.root, name))

    def read_events(self):
        conn = self._open(create=False, readonly=True)
        if conn is not None:
            try:
                rows = conn.execute('SELECT event_json FROM events WHERE run_id = ? ORDER BY sequence ASC', (self.run_id,)).fetchall()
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
                row = conn.execute('SELECT receipt_json FROM receipts WHERE run_id = ? AND idempotency_hash = ?', (self.run_id, ihash)).fetchone()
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
                existing = conn.execute('SELECT request_sha256 FROM receipts WHERE run_id = ? AND idempotency_hash = ?', (self.run_id, ihash)).fetchone()
                if existing is not None and existing['request_sha256'] != receipt['requestSha256']:
                    raise Rejected('IDEMPOTENCY_CONFLICT', 'Same key has a different complete request')
                if existing is None:
                    conn.execute('INSERT INTO receipts(run_id, idempotency_hash, request_sha256, receipt_path, receipt_json, updated_at) VALUES (?, ?, ?, ?, ?, ?)', (self.run_id, ihash, receipt['requestSha256'], receipt_path, rec_text, _iso_utc()))
                else:
                    conn.execute('UPDATE receipts SET receipt_json = ?, receipt_path = ?, updated_at = ? WHERE run_id = ? AND idempotency_hash = ?', (rec_text, receipt_path, _iso_utc(), self.run_id, ihash))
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
            row = conn.execute("SELECT holder_pid, holder_start_time, expires_at FROM leases WHERE run_id = ? AND kind = 'executor'", (self.run_id,)).fetchone()
            return self._lease_is_live(row)
        finally:
            conn.close()

    def acquire_executor_lease(self, ttl_seconds=DEFAULT_LEASE_TTL_SECONDS):
        """Atomically acquire or reclaim dead/PID-reused executor lease with epoch+1."""
        conn = self._open(create=True, readonly=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute("SELECT holder_pid, holder_start_time, epoch FROM leases WHERE run_id = ? AND kind = 'executor'", (self.run_id,)).fetchone()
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
                conn.execute("INSERT INTO leases(run_id, kind, holder_end, holder_pid, holder_start_time, holder_token, epoch, acquired_at, heartbeat_at, expires_at) VALUES (?, 'executor', ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(run_id, kind) DO UPDATE SET holder_end=excluded.holder_end, holder_pid=excluded.holder_pid, holder_start_time=excluded.holder_start_time, holder_token=excluded.holder_token, epoch=excluded.epoch, acquired_at=excluded.acquired_at, heartbeat_at=excluded.heartbeat_at, expires_at=excluded.expires_at", (self.run_id, self.owner_end, pid, start_time, token, epoch, _iso_utc(now_dt), _iso_utc(now_dt), _iso_utc(exp_dt)))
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
        (token, epoch) = fence
        conn = self._open(create=False, readonly=False)
        if conn is None:
            return False
        try:
            now_dt = datetime.now(timezone.utc)
            exp_dt = now_dt + timedelta(seconds=ttl_seconds)
            conn.execute('BEGIN IMMEDIATE')
            try:
                cur = conn.execute("UPDATE leases SET heartbeat_at = ?, expires_at = ? WHERE run_id = ? AND kind = 'executor' AND holder_token = ? AND epoch = ?", (_iso_utc(now_dt), _iso_utc(exp_dt), self.run_id, token, int(epoch)))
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
        (token, epoch) = fence
        conn = self._open(create=False, readonly=False)
        if conn is None:
            return
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                conn.execute("DELETE FROM leases WHERE run_id = ? AND kind = 'executor' AND holder_token = ? AND epoch = ?", (self.run_id, token, int(epoch)))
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
            row = conn.execute("SELECT run_id, kind, holder_end, holder_pid, holder_start_time, holder_token, epoch, acquired_at, heartbeat_at, expires_at, client, claim_session_id, timeout_seconds FROM leases WHERE run_id = ? AND kind = 'host-claim'", (self.run_id,)).fetchone()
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
                row = conn.execute("SELECT holder_token, epoch, expires_at FROM leases WHERE run_id = ? AND kind = 'host-claim'", (self.run_id,)).fetchone()
                if row is not None:
                    try:
                        cur_exp = datetime.fromisoformat(str(row['expires_at']).replace('Z', '+00:00'))
                    except (ValueError, TypeError):
                        cur_exp = now_dt - timedelta(seconds=1)
                    if cur_exp > now_dt:
                        raise Rejected('REVISION_CONFLICT', 'host-claim lease is still active', retryable=True)
                    new_epoch = int(row['epoch']) + 1
                    conn.execute("UPDATE leases SET holder_end=?, holder_pid=0, holder_start_time=NULL, holder_token=?, epoch=?, acquired_at=?, heartbeat_at=?, expires_at=?, client=?, claim_session_id=?, timeout_seconds=? WHERE run_id=? AND kind='host-claim'", (str(self.owner_end), tok, new_epoch, _iso_utc(now_dt), _iso_utc(now_dt), _iso_utc(exp_dt), client, session_id, int(timeout_seconds), self.run_id))
                else:
                    new_epoch = 1
                    conn.execute("INSERT INTO leases(run_id, kind, holder_end, holder_pid, holder_start_time, holder_token, epoch, acquired_at, heartbeat_at, expires_at, client, claim_session_id, timeout_seconds) VALUES (?, 'host-claim', ?, 0, NULL, ?, ?, ?, ?, ?, ?, ?, ?)", (self.run_id, str(self.owner_end), tok, new_epoch, _iso_utc(now_dt), _iso_utc(now_dt), _iso_utc(exp_dt), client, session_id, int(timeout_seconds)))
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
        (token, epoch) = fence
        ttl = self._default_host_claim_ttl(timeout_seconds, lease_ttl_seconds)
        now_dt = datetime.now(timezone.utc)
        exp_dt = now_dt + timedelta(seconds=ttl)
        conn = self._open(create=False, readonly=False)
        if conn is None:
            raise Rejected('REVISION_CONFLICT', 'platform.db missing for host-claim renew', retryable=False)
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute("SELECT holder_token, epoch, acquired_at, expires_at, timeout_seconds FROM leases WHERE run_id = ? AND kind = 'host-claim'", (self.run_id,)).fetchone()
                if row is None or row['holder_token'] != token or int(row['epoch']) != int(epoch):
                    raise Rejected('REVISION_CONFLICT', 'host-claim token/epoch mismatch on renew', retryable=False)
                eff_timeout = int(row['timeout_seconds']) if row['timeout_seconds'] is not None else int(timeout_seconds)
                cur_exp = datetime.fromisoformat(str(row['expires_at']).replace('Z', '+00:00'))
                acq_dt = datetime.fromisoformat(str(row['acquired_at']).replace('Z', '+00:00'))
                if cur_exp <= now_dt:
                    raise Rejected('REVISION_CONFLICT', 'host-claim lease expired on renew', retryable=False)
                if now_dt >= acq_dt + timedelta(seconds=eff_timeout):
                    tomb_exp = _iso_utc(now_dt - timedelta(seconds=1))
                    conn.execute("UPDATE leases SET holder_token=?, heartbeat_at=?, expires_at=?, epoch=epoch+1 WHERE run_id=? AND kind='host-claim'", ('tombstone-' + uuid.uuid4().hex, _iso_utc(now_dt), tomb_exp, self.run_id))
                    conn.execute('COMMIT')
                    raise Rejected('REVISION_CONFLICT', 'host-claim business timeout reached', retryable=False)
                conn.execute("UPDATE leases SET heartbeat_at=?, expires_at=?, timeout_seconds=? WHERE run_id=? AND kind='host-claim' AND holder_token=? AND epoch=?", (_iso_utc(now_dt), _iso_utc(exp_dt), eff_timeout, self.run_id, token, int(epoch)))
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
                conn.execute(f"UPDATE leases SET holder_token=?, heartbeat_at=?, expires_at=?, epoch={inc} WHERE run_id=? AND kind='host-claim'", ('tombstone-' + uuid.uuid4().hex, _iso_utc(now_dt), tomb_exp, self.run_id))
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
            row = conn.execute("SELECT * FROM interrupts WHERE run_id = ? AND status = 'raised'", (self.run_id,)).fetchone()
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
                row = conn.execute('SELECT state_rev, activation_id, authority_state FROM run_state WHERE run_id = ?', (self.run_id,)).fetchone()
                _check_run_authority(conn, self.root, self.owner_end, row, require_active=True)
                if receipt is not None:
                    existing_rec = conn.execute('SELECT request_sha256, receipt_json FROM receipts WHERE run_id = ? AND idempotency_hash = ?', (self.run_id, rec_hash)).fetchone()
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
                    (ftok, fepoch) = executor_fence
                    lrow = conn.execute("SELECT holder_token, epoch FROM leases WHERE run_id = ? AND kind = 'executor'", (self.run_id,)).fetchone()
                    if lrow is None or lrow['holder_token'] != ftok or int(lrow['epoch']) != int(fepoch):
                        raise Rejected('REVISION_CONFLICT', 'LEASE_LOST: executor lease token/epoch superseded; stale executor must not self-retry', retryable=False)
                if host_claim_fence is not None:
                    (htok, hepoch) = host_claim_fence
                    hrow = conn.execute("SELECT holder_token, epoch, expires_at FROM leases WHERE run_id = ? AND kind = 'host-claim'", (self.run_id,)).fetchone()
                    now_dt = datetime.now(timezone.utc)
                    valid_hc = False
                    if hrow is not None and hrow['holder_token'] == htok and (int(hrow['epoch']) == int(hepoch)):
                        try:
                            valid_hc = datetime.fromisoformat(str(hrow['expires_at']).replace('Z', '+00:00')) > now_dt
                        except (ValueError, TypeError):
                            valid_hc = False
                    if not valid_hc:
                        raise Rejected('REVISION_CONFLICT', 'HOST_CLAIM_LOST: host-claim token/epoch invalid or expired', retryable=False)
                elif receipt is not None and (receipt.get('request') or {}).get('operation') == 'submit' and events:
                    hrow = conn.execute("SELECT holder_token, expires_at FROM leases WHERE run_id = ? AND kind = 'host-claim'", (self.run_id,)).fetchone()
                    if hrow is not None and (not str(hrow['holder_token']).startswith('tombstone-')):
                        try:
                            still_live = datetime.fromisoformat(str(hrow['expires_at']).replace('Z', '+00:00')) > datetime.now(timezone.utc)
                        except (ValueError, TypeError):
                            still_live = False
                        if still_live:
                            raise Rejected('REVISION_CONFLICT', 'HOST_CLAIM_REQUIRED: active host-claim lease requires valid host_claim_auth on submit', retryable=False)
                if receipt is not None:
                    conn.execute('INSERT INTO receipts(run_id, idempotency_hash, request_sha256, receipt_path, receipt_json, updated_at) VALUES (?, ?, ?, ?, ?, ?)', (self.run_id, rec_hash, receipt['requestSha256'], receipt_path, rec_text, _iso_utc()))
                conn.execute('INSERT INTO commits(commit_id, run_id, prev_rev, new_rev, event_count, receipt_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)', (commit_id, self.run_id, prev_rev, new_rev, len(events), rec_hash, _iso_utc()))
                for ev in events:
                    ev_bytes = self.c.canonical(ev)
                    conn.execute('INSERT INTO events(run_id, sequence, commit_id, event_json, event_sha256) VALUES (?, ?, ?, ?, ?)', (self.run_id, int(ev['sequence']), commit_id, ev_bytes.decode('utf-8'), ev['eventSha256']))
                if row is None:
                    conn.execute('INSERT INTO run_state(run_id, state_json, state_sha256, state_rev, last_seq, activation_id, authority_state, materialized_rev, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, -1, ?)', (self.run_id, state_text, state_sha, new_rev, last_seq, activation_id, 'active', _iso_utc()))
                else:
                    conn.execute('UPDATE run_state SET state_json = ?, state_sha256 = ?, state_rev = ?, last_seq = ?, materialized_rev = -1, updated_at = ? WHERE run_id = ?', (state_text, state_sha, new_rev, last_seq, _iso_utc(), self.run_id))
                if extra_writes is not None:
                    extra_writes(conn, state, events)
                raised_n = int(conn.execute("SELECT COUNT(*) FROM interrupts WHERE run_id = ? AND status = 'raised'", (self.run_id,)).fetchone()[0])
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
        for (idx, line) in enumerate(events_file.read_text(encoding='utf-8').splitlines(), start=1):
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
            lrow = conn.execute("SELECT holder_pid, holder_start_time FROM leases WHERE run_id = ? AND kind = 'executor'", (run_id,)).fetchone()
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
            conn.execute('INSERT INTO commits(commit_id, run_id, prev_rev, new_rev, event_count, receipt_hash, created_at) VALUES (?, ?, NULL, ?, ?, NULL, ?)', (commit_id, run_id, int(state['stateRevision']), len(events), _iso_utc()))
            for ev in events:
                conn.execute('INSERT INTO events(run_id, sequence, commit_id, event_json, event_sha256) VALUES (?, ?, ?, ?, ?)', (run_id, int(ev['sequence']), commit_id, contracts.canonical(ev).decode('utf-8'), ev['eventSha256']))
            for (ihash, req_sha, rel_tx, rec_text) in receipts:
                conn.execute('INSERT INTO receipts(run_id, idempotency_hash, request_sha256, receipt_path, receipt_json, updated_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(run_id, idempotency_hash) DO NOTHING', (run_id, ihash, req_sha, rel_tx, rec_text, _iso_utc()))
            conn.execute('INSERT INTO run_state(run_id, state_json, state_sha256, state_rev, last_seq, activation_id, authority_state, materialized_rev, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', (run_id, state_bytes.decode('utf-8'), state_sha, int(state['stateRevision']), int(state['lastEventSequence']), activation_id, 'active', int(state['stateRevision']), _iso_utc()))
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
                    disk_ok = d_sha == row['state_sha256'] and int(row['materialized_rev']) == int(row['state_rev'])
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
        for (rid, rev, new_aid) in updates:
            _materialize_run_locked(conn, rroot / rid, rid, owner_end, contracts, rev)
            reactivated.append({'runId': rid, 'rev': rev, 'activationId': new_aid})
        return {'reactivated': reactivated, 'count': len(reactivated), 'dbState': _get_meta(conn, 'db_state', 'active')}
    finally:
        conn.close()

import datetime as _datetime_mod

import hmac

import software_gate

CONSENT_ASSERTION_SCHEME = 'hmac-sha256/v1'

def _canonical_json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')

def sign_consent_assertion(mode, key_id, secret, payload, expires_at):
    """Build HMAC-SHA256 consentAssertion aligned byte-for-byte with software/_connector/connector.py (S-15b)."""
    req_sha = hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()
    if mode == 'call':
        signing_input = '\n'.join([CONSENT_ASSERTION_SCHEME, 'call', key_id, str(payload['softwareId']), str(payload['capability']), str(payload['profile']), req_sha, expires_at]).encode('utf-8')
    else:
        signing_input = '\n'.join([CONSENT_ASSERTION_SCHEME, 'session', key_id, str(payload['operation']), str(payload['sessionKey']), str(payload['softwareId']), str(payload['profile']), req_sha, expires_at]).encode('utf-8')
    mac = hmac.new(secret.encode('utf-8'), signing_input, hashlib.sha256).hexdigest()
    return {'scheme': CONSENT_ASSERTION_SCHEME, 'keyId': key_id, 'expiresAt': expires_at, 'requestSha256': req_sha, 'mac': mac}

class _EngineSoftwareMixin:
    SOFTWARE_CALLS_ROOT = 'evidence/software-calls'

    def _software_paths(self):
        for key in ('softwareRoot', 'softwareGateway', 'softwareGatewayConfig'):
            if not self.config.get(key):
                raise Rejected('CAPABILITY_UNAVAILABLE', 'a software-call needs the platform to declare config.' + key)
        gateway = unlinked(self.config['softwareGateway'])
        if not gateway.is_file():
            raise Rejected('CAPABILITY_UNAVAILABLE', 'config.softwareGateway names no program: ' + str(gateway))
        return (unlinked(self.config['softwareRoot']), gateway)

    def _gateway_argv(self, store):
        """The gateway is a separate program, so a wrong capability claim cannot hide inside the
        engine. Its evidence root is pointed at this run; its lock root stays platform-wide,
        because that is the only way two runs of one platform can collide."""
        (root, gateway) = self._software_paths()
        interpreter = (self.config.get('interpreters') or {}).get(gateway.suffix.lower())
        if not interpreter:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'the platform config declares no interpreter for the gateway program (config.interpreters.' + gateway.suffix.lower() + '); the runner will not guess one')
        from cli import _repo_root
        repo = _repo_root()

        def _relative(value):
            try:
                return Path(value).resolve().relative_to(repo).as_posix()
            except ValueError:
                return str(value)
        config = dict(self.c.read(self.config['softwareGatewayConfig']))
        config['softwareRoot'] = _relative(root)
        config['evidenceRoot'] = _relative(store.root / self.SOFTWARE_CALLS_ROOT)
        path = store.root / 'software-gateway.json'
        write_bytes(path, json.dumps(config, ensure_ascii=False, indent=1).encode('utf-8') + b'\n')
        return [str(interpreter), '-B', str(gateway), '--config', str(path)]

    def _gateway_message(self, store, message):
        import subprocess
        process = subprocess.run(self._gateway_argv(store), input=json.dumps(message, ensure_ascii=False).encode('utf-8'), capture_output=True, timeout=180, env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'))
        lines = [line for line in process.stdout.decode('utf-8', 'replace').splitlines() if line.startswith('{')]
        if not lines:
            raise Rejected('SOFTWARE_CALL_FAILED', 'the software gateway answered without a protocol document: ' + (process.stdout + process.stderr).decode('utf-8', 'replace')[-400:])
        return json.loads(lines[-1])

    def _gateway_refusal(self, action, software_id, answer):
        error = answer.get('error') or {}
        raise Rejected(error.get('code', 'SOFTWARE_CALL_FAILED'), 'the software gateway refused to ' + action + ' ' + software_id + ': ' + str(error.get('message')) + ' ' + json.dumps(error.get('named') or {}, sort_keys=True, ensure_ascii=False))

    def _software_resolution(self, store, plan, stage, attempt=None, ledger=None):
        """Ask the gateway what this recipe is, then read what it promises, then run the chain.

        The inventory round trip is pure file resolution on the gateway side: no body is started
        here, so prepare can judge a software plan without touching any of the software at all.
        """
        (root, _) = self._software_paths()
        call = dict(stage['softwareCall'], stageId=stage['id'])
        call['attempt'] = (attempt or {}).get('attempt', 1)
        call['inputSha256'] = (attempt or {}).get('inputSha256')
        pinned = ((plan['manifest'].get('dependencies') or {}).get('software') or {}).get(call['softwareId'])
        answer = self._gateway_message(store, {'schema': 'ai-software-inventory/v1', 'softwareId': call['softwareId'], 'softwareVersion': pinned})
        if not answer.get('ok'):
            self._gateway_refusal('inventory', call['softwareId'], answer)
        version = answer['installedVersion']
        call['softwareVersion'] = version
        directory = root / call['softwareId']
        manifest = self.c.read(directory / 'manifest.json')
        capability = next((item for item in manifest['capabilities'] if item['name'] == call['capability']), None)
        grants = [grant for grant in self.config.get('softwareConsentGrants') or [] if grant.get('softwareId') == call['softwareId'] and grant.get('capability') == call['capability']]
        token = grants[-1] if grants else None
        gw_cfg = self.c.read(self.config['softwareGatewayConfig'])
        gw_profiles = gw_cfg.get('softwareProfiles') if isinstance(gw_cfg, dict) else None
        platform = {'softwareRoot': str(root), 'softwareGateway': str(self.config['softwareGateway']), 'softwareProfiles': gw_profiles, 'legacySoftwareProfilesPresent': 'softwareProfiles' in self.config, 'legacySoftwareProfiles': self.config.get('softwareProfiles')}
        facts = {'stage': call, 'dependencies': {call['softwareId']: pinned} if pinned else {}, 'platform': platform, 'inventory': {'installedVersion': version, 'frozen': bool(answer['frozen']), 'capabilities': answer['capabilities']}, 'capability': capability, 'argumentSchema': self.c.read(relative_path(directory, capability['inputSchemaRef'])) if capability and capability.get('inputSchemaRef') else {}, 'snapshotSha256': file_hash(directory / manifest['snapshot']), 'boundary': call.get('externalBoundary'), 'consent': token, 'priorCalls': ledger or [], 'now': now()}
        return {'call': call, 'facts': facts, 'version': version, 'manifest': manifest, 'capability': capability, 'directory': directory}

    def _software_gate(self, store, resolution, label):
        """Run the chain and always keep the trail, including the step that refused."""
        trail = software_gate.Trail()
        try:
            verdict = software_gate.evaluate(resolution['facts'], self.c.hash, trail)
        finally:
            store.write('evidence/gate-chain/' + label + '.json', {'schema': 'ai-software-gate-trail/v1', 'gates': list(trail), 'chain': list(software_gate.CHAIN)})
        return (verdict, trail)

    def _execute_software(self, store, before, lock, plan, stage, active):
        """Dispatch one software-call, or say why it will not be dispatched.

        Order matters and is the same order the gate chain records: claim the call site first with
        an exclusive intent, because after that point an unclear outcome must be diagnosed, never
        retried. The gateway writes the replay anchor; the ledger is what makes a second identical
        execute answer "replayed" instead of calling the software twice.
        """
        ledger = self._software_ledger(store)
        resolution = self._software_resolution(store, plan, stage, active, ledger)
        (verdict, _) = self._software_gate(store, resolution, active['stageId'] + '-' + str(active['attempt']))
        intent = 'software-intents/' + active['stageId'] + '-' + str(active['attempt']) + '.json'
        after_refusal = False
        if (store.root / intent).exists():
            prior = store.read(intent)
            if prior.get('completed') and prior.get('requestSha256') == verdict['requestSha256']:
                return {'ok': True, 'stageId': active['stageId'], 'attempt': active['attempt'], 'replayed': True, 'sequence': prior.get('sequence'), 'evidencePath': prior.get('evidencePath'), 'result': prior.get('result')}
            if prior.get('dispatchState') == 'not-dispatched' and prior.get('requestSha256') == verdict['requestSha256']:
                after_refusal = True
            else:
                raise Rejected('UNKNOWN_OUTCOME', 'A dispatched software call is never replayed: the intent for ' + active['stageId'] + ' attempt ' + str(active['attempt']) + ' exists without a completed result, so inspect it and stop before a new run')
        if verdict['replay']:
            prior = verdict['replay']
            return {'ok': True, 'stageId': active['stageId'], 'attempt': active['attempt'], 'replayed': True, 'sequence': prior.get('sequence'), 'evidencePath': prior.get('evidencePath'), 'result': prior.get('result')}
        anchor = {'schema': 'ai-software-intent/v1', 'stageId': active['stageId'], 'attempt': active['attempt'], 'idempotencyKey': verdict['idempotencyKey'], 'requestSha256': verdict['requestSha256'], 'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'completed': False, 'dispatchState': 'dispatched-uncertain', 'at': now()}
        if after_refusal:
            store.write(intent, dict(anchor, retriedAfterRefusal=prior.get('refused') or {}), exclusive=False)
        else:
            store.write(intent, anchor, exclusive=True)
        call_msg = {'schema': 'ai-software-call/v1', 'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'arguments': resolution['call']['arguments'], 'runId': lock['runId'], 'holder': lock['runId'], 'profile': verdict['profile'], 'consented': True, 'idempotencyKey': verdict['idempotencyKey'], 'timeoutSeconds': resolution['call']['timeoutSeconds']}
        if verdict.get('requiredConsent', 'auto') != 'auto':
            gw_cfg = self.c.read(self.config['softwareGatewayConfig'])
            signing = gw_cfg.get('consentAssertionSigning') if isinstance(gw_cfg, dict) else None
            if isinstance(signing, dict):
                key_id = signing.get('keyId')
                secret_env = signing.get('secretEnv')
                secret = os.environ.get(secret_env) if isinstance(secret_env, str) and secret_env else None
                if not secret and isinstance(self.config.get('consentAssertionSecrets'), dict):
                    secret = self.config['consentAssertionSecrets'].get(key_id)
                if isinstance(key_id, str) and key_id and isinstance(secret, str) and secret:
                    ttl = int(signing.get('ttlSeconds', 120))
                    exp_dt = _datetime_mod.datetime.now(_datetime_mod.timezone.utc) + _datetime_mod.timedelta(seconds=max(1, ttl))
                    expires_at = exp_dt.strftime('%Y-%m-%dT%H:%M:%SZ')
                    sig_payload = {'softwareId': call_msg['softwareId'], 'softwareVersion': call_msg['softwareVersion'], 'capability': call_msg['capability'], 'arguments': call_msg['arguments'] if call_msg['arguments'] is not None else {}, 'idempotencyKey': call_msg['idempotencyKey'], 'profile': call_msg['profile'], 'runId': call_msg['runId'], 'holder': call_msg['holder']}
                    call_msg['consentAssertion'] = sign_consent_assertion('call', key_id, secret, sig_payload, expires_at)
        answer = self._gateway_message(store, call_msg)
        if not answer.get('ok'):
            store.write(intent, dict(anchor, dispatched=False, completed=False, retriedAfterRefusal=True, dispatchState='not-dispatched', refused=answer.get('error') or {}), exclusive=False)
            self._gateway_refusal('call', resolution['call']['softwareId'], answer)
        result = answer['result']
        entry = {'idempotencyKey': verdict['idempotencyKey'], 'requestSha256': verdict['requestSha256'], 'stageId': active['stageId'], 'attempt': active['attempt'], 'sequence': int(result['evidencePath'].split('/')[2]), 'evidencePath': result['evidencePath'], 'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'result': {key: result[key] for key in ('outputSha256', 'exitCode', 'instanceMode') if key in result}, 'at': now()}
        store.write('reports/software-calls.json', ledger + [entry])
        store.write(intent, dict(anchor, dispatched=True, completed=True, dispatchState='dispatched-completed', sequence=entry['sequence'], evidencePath=entry['evidencePath'], result=entry['result']))
        state = copy.deepcopy(before)
        evidence = [record(store.root, store.root / path) for path in (entry['evidencePath'], entry['evidencePath'].replace('request.json', 'response.json')) if (store.root / path).is_file()]
        event = event_for(self.c, lock, state, before, 'software-' + active['stageId'] + '-' + str(active['attempt']), 'software-called', evidence)
        store.commit(before, state, [event])
        return {'ok': True, 'stageId': active['stageId'], 'attempt': active['attempt'], 'replayed': False, 'sequence': entry['sequence'], 'evidencePath': entry['evidencePath'], 'result': entry['result']}

    def _software_task(self, store, stage, lock, attempt):
        ledger = self._software_ledger(store)
        resolution = self._software_resolution(store, self.plan(store, lock), stage, attempt, ledger)
        (verdict, _) = self._software_gate(store, resolution, stage['id'] + '-' + str(attempt['attempt']) + '-claim')
        return {'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'arguments': resolution['call']['arguments'], 'idempotencyKey': verdict['idempotencyKey'], 'evidencePath': self.SOFTWARE_CALLS_ROOT + '/' + str(len(ledger) + 1) + '/request.json', 'timeoutSeconds': resolution['call']['timeoutSeconds'], 'inputSchemaRef': (resolution['capability'] or {}).get('inputSchemaRef'), 'outputSchemaRef': stage['outputs']}

    @staticmethod
    def _software_ledger(store):
        if not (store.root / 'reports' / 'software-calls.json').exists():
            return []
        return store.read('reports/software-calls.json')

    def _software_layer(self, store, plan):
        """Prepare-time resolution: the chain runs for every software stage before any of them can
        be claimed, and only what those answers back up may enter the lock."""
        (root, gateway) = self._software_paths()
        (declared, pins) = ({}, {})
        for stage in plan['stages']:
            if stage['action'] != 'software-call':
                continue
            resolution = self._software_resolution(store, plan, stage)
            self._software_gate(store, resolution, 'prepare-' + stage['id'])
            call = resolution['call']
            declared[call['softwareId']] = {'softwareId': call['softwareId'], 'softwareVersion': resolution['version'], 'snapshotSha256': resolution['facts']['snapshotSha256']}
            concurrency = resolution['manifest']['concurrency']
            pins[stage['id']] = {'softwareId': call['softwareId'], 'softwareVersion': resolution['version'], 'capability': call['capability'], 'instanceMode': concurrency['instanceMode'], 'exclusiveResources': list(concurrency.get('exclusiveResources') or [])}
        return {'block': {'gateway': {'path': str(gateway), 'sha256': file_hash(gateway)}, 'declared': [declared[key] for key in sorted(declared)], 'callsRoot': self.SOFTWARE_CALLS_ROOT}, 'pins': pins}

class _EngineViewsMixin:

    def response(self, request, state=None, error=None, **extra):
        response = {k: request[k] for k in ('schemaVersion', 'requestId', 'operation', 'runId')}
        response.update(kind='response', ok=error is None)
        if error:
            exp_retry = getattr(error, 'retryable', None)
            retry_val = bool(exp_retry) if exp_retry is not None else False
            err_obj = {'code': error.code, 'message': str(error), 'retryable': retry_val}
            try:
                import acl_guard
                er = acl_guard.extract_error_reason(str(error))
                if er is not None:
                    err_obj['x-errorReason'] = er
            except Exception:
                pass
            response['error'] = err_obj
        else:
            response['result'] = dict(lockSha256=state['lockSha256'], state=state, **extra)
        self.c.validate('protocol', response)
        return response

    def receipt(self, request, response, events):
        return {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': request['requestId'], 'platform': self.platform, 'runId': request['runId'], 'idempotencyKey': request['idempotencyKey'], 'requestSha256': self.c.hash({k: v for (k, v) in request.items() if k != 'requestId'}), 'request': request, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [e['sequence'] for e in events], 'response': response}

    def receipt_path(self, request):
        return 'transactions/' + self.c.hash(request['idempotencyKey']) + '.json'

    def replay(self, store, request, host_claim_auth=None):
        prior = store.get_receipt(request['idempotencyKey'])
        if prior is not None:
            if prior['requestSha256'] != self.c.hash({k: v for (k, v) in request.items() if k != 'requestId'}):
                raise Rejected('IDEMPOTENCY_CONFLICT', 'Same key has a different complete request', retryable=False)
            if hasattr(store, 'get_host_claim_lease'):
                hrow = store.get_host_claim_lease()
                if hrow is not None and request.get('operation') in ('next', 'submit'):
                    from datetime import datetime, timezone
                    if host_claim_auth is None:
                        raise Rejected('REVISION_CONFLICT', 'host-claim auth required for replay', retryable=False)
                    (tok, epoch) = host_claim_auth
                    now_dt = datetime.now(timezone.utc)
                    try:
                        exp_dt = datetime.fromisoformat(str(hrow['expires_at']).replace('Z', '+00:00'))
                    except (ValueError, TypeError) as exc:
                        raise Rejected('INVALID_REQUEST', 'malformed host-claim lease expires_at', retryable=False) from exc
                    live_match = hrow.get('holder_token') == tok and int(hrow['epoch']) == int(epoch) and (exp_dt > now_dt)
                    if request.get('operation') == 'next':
                        st_now = store.observe()
                        if not live_match or st_now.get('stopRequested') or st_now.get('status') in TERMINAL:
                            raise Rejected('REVISION_CONFLICT', 'host-claim lease invalid or run stopped for next replay', retryable=False)
                    elif request.get('operation') == 'submit':
                        same_owner = hrow.get('holder_token') == tok and int(hrow['epoch']) == int(epoch)
                        prior_ok = bool((prior.get('response') or {}).get('ok'))
                        if not (live_match or (same_owner and prior_ok)):
                            raise Rejected('REVISION_CONFLICT', 'host-claim lease superseded for submit replay', retryable=False)
            return prior['response']
        return None

    def _resolver(self):
        return Resolver(self.c, self.config['toolRoot'], self.config['agentRoot'], self.config['bridge'], self.config['runner'], self.config.get('environmentManifest'), self.config.get('capabilities'))

    def resource_root(self, kind, ident):
        """The flat root a locked (kind, id) refers to (Map 3 §2 consumer surface)."""
        return flat_root(self.config, self.c, kind, ident)

    def _entry_resolution(self, request):
        """G-A (requirement #3): a prepare request may omit target.version or pass the
        entry alias "current". The engine then resolves the entry selection once, in the
        documented order explicit > platform-default override > shared current, and
        rewrites the request with the resolved EXACT semver plus an x-resolvedFrom
        provenance record. Validation, persistence, receipts and the run lock all see
        only the normalized request: the version-freeze invariant holds because the
        resolution happens exactly once and the exact version is then pinned.
        Returns (request, (selected, origin, resolver)) or (request, None) when no entry
        resolution applies (explicit exact version / malformed / foreign platform)."""
        payload = request.get('payload') if isinstance(request, dict) else None
        if not isinstance(payload, dict) or payload.get('platform') != self.platform:
            return (request, None)
        target = payload.get('target')
        if not isinstance(target, dict) or target.get('mode') not in ('workflow', 'agent') or (not isinstance(target.get('id'), str)):
            return (request, None)
        if 'version' in target and target.get('version') != 'current':
            return (request, None)
        resolver = self._resolver()
        (selected, origin) = resolver.choose(target['mode'], target['id'], None, embedded_parent=target.get('x-embeddedParent'))
        normalized = copy.deepcopy(request)
        t = normalized['payload']['target']
        t['version'] = selected[2]
        t['x-resolvedFrom'] = origin or source('explicit', Path(self.config['bridge']))
        return (normalized, (selected, t['x-resolvedFrom'], resolver))

    def _version_view(self, lock):
        """handoff-bundle/v1 still pins one version per resource; rebuild the labels here.

        A flat lock row keeps only {kind, id, sha256} (Map 3 §2), so the bundle's version view is
        derived from the resource root's own manifest label -- after the root digest is checked
        against the row -- and never stored back into the lock. Environment rows keep the snapshot
        representation prepare already normalised (``.postN`` -> ``-postN``, two-part versions
        carry a pep440 local segment), derived from the very bytes the row pins.
        """
        view = []
        for row in lock.get('resources') or []:
            (kind, ident) = (row['kind'], row['id'])
            root = self.resource_root(kind, ident)
            if kind in ('interpreter', 'library', 'renderer'):
                if file_hash(root) != row['sha256']:
                    raise Rejected('HASH_MISMATCH', 'Environment snapshot changed: ' + kind + ':' + ident)
                document = self.c.read(root)
                if kind == 'interpreter':
                    label = document.get('pythonVersion')
                else:
                    label = next((value for (name, value) in sorted((document.get('packages') or {}).items()) if name.lower().replace('_', '-') == ident), None)
                if not isinstance(label, str) or not label:
                    raise Rejected('CAPABILITY_UNAVAILABLE', 'The pinned environment snapshot does not name ' + kind + ':' + ident)
                actual = label
                label = re.sub('\\.post(\\d+)$', '-post\\1', actual)
                if re.fullmatch('\\d+\\.\\d+', label):
                    label = label + '.0+pep440.' + actual
            else:
                label = self.c.read(root / 'manifest.json').get('version')
            if not isinstance(label, str) or not label:
                raise Rejected('HASH_MISMATCH', 'Locked resource root carries no version label: ' + kind + ':' + ident)
            view.append({'key': kind + ':' + ident, 'kind': kind, 'id': ident, 'version': label})
        return view

    def _after_commit(self, request, store, lock, state):
        """The two writes that must never race the ledger: they happen after the commit, and a
        failure here is reported by the absence of the file, never by pretending success."""
        self.close_run_handoff(store, lock, state)
        export_to = ((request['payload'] or {}).get('x-handoff') or {}).get('exportTo')
        root = self.config.get('handoffRoot')
        if not root:
            return
        from handoff import Handoff
        layer = Handoff(root)
        if request['operation'] == 'stop' and export_to and (state['status'] in TERMINAL):
            try:
                summary = layer.export(store.root, dict(lock, resources=self._version_view(lock)), state, export_to)
            except (FileNotFoundError, FileExistsError) as exc:
                store.write('reports/handoff-export-failed.json', {'schema': 'ai-handoff-export/v1', 'error': type(exc).__name__, 'detail': str(exc), 'requestedTo': str(export_to)}, exclusive=False)
                raise
            store.write('reports/handoff-export.json', dict(summary, schema='ai-handoff-export/v1', requestedTo=str(export_to)), exclusive=False)
        held = (state.get('x-arbitration') or {}).get('key')
        if held and state['status'] in TERMINAL:
            layer.release(held, request['runId'])

    def _handoff_in(self, store, request, lock, plan, version, environment=None):
        """P5: the `in` half of the run-handoff projection (ai-run-handoff/v1.0), written once
        at prepare and never rewritten by the run.

        Project-facing content travels by reference only: `projectBrief` and `promptRef` point
        at files inside this run package, `environmentSnapshot` copies the lock's own
        {ref, snapshotRev} pair (null when the lock carries none), and `continuity` carries
        revs -- lock v1.2/v1.3 records no project rev, so it stays empty rather than inventing
        one. Parameter VALUES never enter the projection: names and the lock's own digest do.
        """
        execution = lock.get('execution') or {}
        acceptance = []
        for stage in plan['stages']:
            for gate in stage.get('gates') or []:
                declaration = plan['gateDefinitions'].get(gate) or {}
                acceptance.append({'gate': gate, 'require': 'result:pass', 'criteriaRef': declaration.get('schema') or 'gate-type:' + str(declaration.get('type') or 'unknown')})
        snapshot = lock.get('environmentSnapshot')
        return {'schemaVersion': 'ai-run-handoff/v1.0', 'runId': request['runId'], 'in': {'identity': {'runId': request['runId'], 'platform': self.platform, 'parentRunId': request['payload']['parentRunId'], 'target': {'mode': request['payload']['target']['mode'], 'id': request['payload']['target']['id'], 'version': version}, 'preparedAt': lock['createdAt']}, 'task': {'workflow': lock['selection']['workflow'], 'agent': lock['selection'].get('agent'), 'scenario': execution.get('scenario'), 'parameters': sorted(request['payload']['parameters']), 'parametersSha256': lock['input']['parametersSha256'], 'expandedGraphSha256': execution.get('expandedGraphSha256'), 'rigor': execution.get('rigor'), 'rigorSource': execution.get('rigorSource')}, 'scope': {'runPackage': '.', 'stageIds': [stage['id'] for stage in plan['stages']], 'actions': sorted({stage['action'] for stage in plan['stages']}), 'inputFiles': [row['path'] for row in lock['input']['files']]}, 'projectBrief': record(store.root, store.root / 'prepare-request.json'), 'environmentSnapshot': {'ref': snapshot['ref'], 'snapshotRev': snapshot['snapshotRev']} if isinstance(snapshot, dict) else None, 'acceptance': acceptance, 'capabilities': dict({'gated': bool(execution.get('gated')), 'frozen': bool(execution.get('frozen')), 'execPath': execution.get('execPath'), 'environmentSealed': bool(execution.get('environmentSealed'))}, **{'environment': environment} if environment is not None else {}), 'promptRef': record(store.root, store.root / 'run-lock.json'), 'constraints': {'maxParallel': execution.get('maxParallel'), 'resume': execution.get('resume'), 'permissions': plan['manifest'].get('permissions')}, 'continuity': {}}, 'out': None}

    def close_run_handoff(self, store, lock, state):
        """P6: the `out` half, written exactly once after the terminal commit.

        The projection is not an authority: every digest here is copied from run-lock, state
        or evidence -- never recomputed from project content -- `stateDelta` is a proposal the
        loop may apply, and nothing about models, harness details or grading is collected. A
        closed `out` is never rewritten; a failure is reported by a diagnostic file instead of
        pretending the projection exists, and it never unmakes the commit."""
        if state.get('status') not in TERMINAL:
            return
        try:
            if not (store.root / 'run-handoff.json').is_file():
                store.write('reports/run-handoff-error.json', {'schema': 'ai-run-handoff-error/v1', 'reason': 'the prepare-time in projection is missing; out is not rebuilt from guesses'}, exclusive=False)
                return
            document = store.read('run-handoff.json')
            if document.get('out') is not None:
                return
            document['out'] = self._handoff_out(store, lock, state)
            if 'run-handoff.schema.json' in self.c.validators:
                self.c.validate('run-handoff', document)
            store.write('run-handoff.json', document, exclusive=False)
        except Exception as error:
            try:
                store.write('reports/run-handoff-error.json', {'schema': 'ai-run-handoff-error/v1', 'error': type(error).__name__, 'detail': str(error)[:300]}, exclusive=False)
            except Exception:
                pass

    def _handoff_out(self, store, lock, state):
        from datetime import datetime, timezone
        completed = state.get('completed') or []
        (acceptance, evidence, seen) = ([], [], set())
        for completion in completed:
            for gate in completion.get('gates') or []:
                acceptance.append({'gate': gate['gateId'], 'result': {'pass': 'pass', 'fail': 'fail'}.get(gate.get('status'), 'not-verified'), 'evidence': {'path': gate['evidence']['path'], 'sha256': gate['evidence']['sha256'], 'size': gate['evidence']['size']}})
            for item in completion.get('outputs') or []:
                if item['path'] in seen:
                    continue
                seen.add(item['path'])
                evidence.append({'path': item['path'], 'sha256': item['sha256'], 'size': item['size']})
        acceptance.sort(key=lambda row: (row['gate'], row['evidence']['path']))
        evidence.sort(key=lambda row: row['path'])
        final_rows = state.get('finalOutput') or []
        final = next((row for row in final_rows if row['path'].endswith('/output.json')), final_rows[0] if final_rows else None)
        outcome = {'status': state['status']}
        error = state.get('error')
        if isinstance(error, dict) and error.get('message'):
            outcome['summary'] = str(error['message'])[:280]
            if error.get('code'):
                outcome['x-errorCode'] = str(error['code'])
        snapshot = lock.get('environmentSnapshot')
        base_rev = int(snapshot['snapshotRev']) if isinstance(snapshot, dict) else 0
        total = len((lock.get('execution') or {}).get('stages') or [])
        done = len(completed)
        evidence_line = '证据引用见本运行包 evidence/ 与 run-lock.json。'
        if state['status'] == 'succeeded':
            human = {'happened': '本次运行共 ' + str(total) + ' 个阶段，完成 ' + str(done) + ' 个。', 'why': '全部阶段完成且验收通过。', 'next': '结果作为提议交给环，由环决定是否写入项目状态。', 'evidence': evidence_line}
        elif state['status'] == 'failed':
            human = {'happened': '本次运行共 ' + str(total) + ' 个阶段，完成 ' + str(done) + ' 个。', 'why': '存在未通过验收或执行失败的阶段。', 'next': '按证据引用核查后另开一次新运行。', 'evidence': evidence_line}
        else:
            human = {'happened': '本次运行在 ' + str(done) + ' 个已完成阶段后停止。', 'why': '收到停止请求，运行随即收口。', 'next': '如需继续，请重新发起一次运行。', 'evidence': evidence_line}
        try:
            started = datetime.fromisoformat(str(lock['createdAt']))
            duration_ms = max(0, int((datetime.now(timezone.utc) - started).total_seconds() * 1000))
        except (KeyError, TypeError, ValueError):
            duration_ms = 0
        resources = sorted(({'ref': row['kind'] + ':' + row['id'], 'contentManifestSha256': row['sha256']} for row in lock.get('resources') or []), key=lambda row: row['ref'])
        return {'platform': self.platform, 'runId': state['runId'], 'parentRunId': lock.get('parentRunId'), 'outcome': outcome, 'acceptance': acceptance, 'evidence': evidence, 'finalOutput': {'path': final['path'], 'sha256': final['sha256'], 'size': final['size']} if isinstance(final, dict) else None, 'resources': resources, 'lockSha': state['lockSha256'], 'stateDelta': {'from': base_rev, 'to': base_rev, 'proposal': True, 'x-basis': 'environmentSnapshot' if isinstance(snapshot, dict) else 'none'}, 'durationMs': duration_ms, 'humanSummary': human}

    def _acquire_project_locks(self, input_sources):
        """C5 / ADR-4: declared project write targets (config['projectWriteRoots']) are
        serialized with the platform writeback helper through the same normalized
        project mutex. The runner holds each touched project's lock for the exact
        window it reads project files into a run; a held target rejects with
        RESOURCE_BUSY before any business side effect. Different projects never
        contend. Without the declaration the behavior is identical to 0.7.5."""
        roots = self.config.get('projectWriteRoots') or []
        if not roots:
            return []
        from project_lock import ProjectLock, normalize_project_path
        wanted = {}
        for root in roots:
            (canonical, key) = normalize_project_path(root)
            wanted[key] = canonical
        holding = []
        try:
            claimed = set()
            for item in input_sources:
                original = unlinked(item['sourcePath'])
                (ocanon, _) = normalize_project_path(original)
                for (key, canonical) in wanted.items():
                    if key not in claimed and (ocanon == canonical or ocanon.startswith(canonical + '/')):
                        holding.append(ProjectLock(canonical).acquire())
                        claimed.add(key)
        except BaseException:
            for lock in holding:
                lock.release()
            raise
        return holding

    @staticmethod
    def tier_claim(lock):
        """The effective tier, as it must be visible on the claim (D-62)."""
        execution = lock.get('execution') or {}
        rigor = execution.get('rigor', 'balanced')
        source = execution.get('rigorSource', 'default')
        gated = execution.get('gated', rigor != 'fast')
        frozen = execution.get('frozen', False)
        origin = 'declared by the request' if source == 'declared' else 'defaulted, and no tier written means draft'
        notice = 'effective tier=' + rigor + ' (' + origin + '); gates=' + ('on' if gated else 'off') + '; frozen=' + str(bool(frozen))
        if not frozen:
            notice += '; not a submission-grade or frozen result'
        return {'rigor': rigor, 'rigorSource': source, 'gated': bool(gated), 'frozen': bool(frozen), 'tierNotice': notice}

    def plan(self, store, lock):
        recorded = next((r for r in lock['resources'] if r.get('kind') == 'contracts' and r.get('id') == 'runtime-contracts'), None)
        if recorded is not None:
            current = file_hash(self.c.release / 'SHA256SUMS')
            if recorded.get('sha256') != current:
                raise Rejected('VERSION_CONFLICT', 'This run was prepared under runtime-contracts ' + str(recorded.get('sha256'))[:12] + ' but the platform config now resolves ' + str(current)[:12] + '; stop and open a run against the new generation (D-97)')
        (kind, ident) = selection_ref(lock['selection']['workflow'])
        if kind != 'workflow':
            raise Rejected('VERSION_CONFLICT', 'Locked workflow selection is not a workflow: ' + str(lock['selection']['workflow']))
        expected = compile_plan(self.c, _lock_resource_root(self, lock, 'workflow', ident, store=store), lock['input']['parameters'], scenario=lock['execution'].get('scenario'))
        pinned = lock['execution'].get('expandedGraphSha256')
        if pinned and pinned != expected['expandedGraphSha256']:
            raise Rejected('VERSION_CONFLICT', 'This run is pinned to expanded graph ' + str(pinned)[:16] + ' but the workflow release now resolves ' + str(expected['expandedGraphSha256'])[:16] + ' for scenario ' + str(expected['scenario']) + '; stop and open a run against the new bytes')
        if store.read('plan.json') != expected:
            raise Rejected('HASH_MISMATCH', 'Derived plan differs from locked source')
        return expected

    def history(self, path):
        value = self.c.lint.read_json(unlinked(path))
        return {'classification': self.c.reference.history_classification(value), 'sourceSha256': file_hash(path), 'businessStatus': 'information-insufficient', 'changed': False}

import shutil

class _EnginePrepareVerifyMixin:

    def prepare(self, request, entry=None):
        if entry is None:
            (request, entry) = self._entry_resolution(request)
        self.c.validate('protocol', request)
        payload = request['payload']
        if payload['platform'] != self.platform or payload['parentRunId'] == request['runId']:
            raise Rejected('UNAUTHORIZED', 'Platform or parent run is invalid')
        store = self.store(request['runId'])
        if store.root.exists():
            with store.lease():
                replay = self.replay(store, request)
                if replay:
                    return replay
            raise Rejected('UNAUTHORIZED', 'Run directory already exists')
        resolver = entry[2] if entry is not None else self._resolver()
        target = payload['target']
        if entry is not None:
            (selected, origin) = entry[:2]
        else:
            (selected, origin) = resolver.choose(target['mode'], target['id'], target['version'], embedded_parent=target.get('x-embeddedParent'))
        handoff_request = payload.get('x-handoff') or {}
        arbitration_key = payload.get('x-arbitration-key') or handoff_request.get('arbitrationKey')
        handoff_layer = None
        if handoff_request or arbitration_key:
            root = self.config.get('handoffRoot')
            if not root:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'config.handoffRoot is not declared by this platform: a handoff bundle or an exclusive arbitration key has nowhere neutral to live (2.1.0 §3.6 / BP-4 §4.5 - the location itself needs its own authorisation)')
            from handoff import Handoff
            handoff_layer = Handoff(root)
        if arbitration_key and handoff_layer:

            def _terminal(other):
                if not other:
                    return True
                candidate_state = self.runs / other / 'state.json'
                if not candidate_state.is_file():
                    return True
                try:
                    return json.loads(candidate_state.read_text(encoding='utf-8')).get('status') in ('succeeded', 'stopped', 'failed')
                except ValueError:
                    return False
            if handoff_layer.claim(arbitration_key, request['runId'], _terminal) is None:
                raise Rejected('RESOURCE_BUSY', 'Another live run holds the exclusive key ' + str(arbitration_key))
        store.root.mkdir(parents=True, exist_ok=False)
        store.write('prepare-request.json', request, exclusive=True)
        resolved = resolver.resolve(selected, origin or source('explicit', store.root / 'prepare-request.json'), embedded_parent=payload['target'].get('x-embeddedParent'))
        imported = None
        if handoff_layer and handoff_request.get('bundle'):
            try:
                (bundle, bundle_dir) = handoff_layer.read(handoff_request['bundle'], self.c)
            except FileNotFoundError:
                raise Rejected('INVALID_REQUEST', 'Handoff bundle not found: ' + str(handoff_request['bundle']))
            except ValueError as exc:
                code = str(exc).split(':')[0] or 'HANDOFF_INTEGRITY'
                raise Rejected(code if code.isupper() else 'HANDOFF_MANIFEST_MISMATCH', 'Handoff bundle failed its own integrity check: ' + str(exc))
            (problems, environment_delta) = handoff_layer.check_versions(bundle, handoff_layer.version_view(resolved['selection'], resolved['resources']))
            if problems:
                raise Rejected('HANDOFF_VERSION_MISMATCH', 'This run resolves different versions than the bundle was exported from; refuse to continue rather than switch versions mid-project: ' + ' | '.join(problems[:6]))
            imported = {'bundle': bundle, 'directory': bundle_dir, 'environmentDelta': environment_delta}
        if self.config.get('hostEnvironmentManifest'):
            host_path = Path(self.config['hostEnvironmentManifest'])
            host = self.c.read(host_path)
            resolved['resources'].append({'key': 'interpreter:runner-python', 'kind': 'interpreter', 'id': 'runner-python', 'version': host['pythonVersion'], 'path': str(host_path), 'manifestSha256': file_hash(host_path), 'contentManifestSha256': file_hash(host_path), 'resolvedFrom': source('environment-snapshot', host_path), 'dependencies': []})
            resolved['selection']['environment'].append('interpreter:runner-python')
        import resource_store
        ep = payload['target'].get('x-embeddedParent')
        parent_root = None
        parent_sha = None
        if ep is not None:
            (_, parent_root, _) = _resolve_embedded_agent_root(self.config['toolRoot'], self.config['agentRoot'], selected[1], ep)
            parent_sums = parent_root / 'SHA256SUMS'
            if not parent_sums.is_file():
                raise Rejected('HASH_MISMATCH', 'Embedded parent SHA256SUMS missing')
            parent_sha = file_hash(parent_sums)
            if 'sha256' in ep:
                if not isinstance(ep['sha256'], str) or not resource_store.HEX64_RE.fullmatch(ep['sha256']):
                    raise Rejected('HASH_MISMATCH', 'x-embeddedParent.sha256 must be a 64-hex digest')
                if ep['sha256'] != parent_sha:
                    raise Rejected('HASH_MISMATCH', 'x-embeddedParent.sha256 does not match parent release')
            if payload.get('parentRunId'):
                p_lock_path = self.runs / payload['parentRunId'] / 'run-lock.json'
                if p_lock_path.is_file():
                    try:
                        p_lock = self.c.read(p_lock_path)
                        p_iso = resource_store.validate_isolation_meta(p_lock)
                    except ValueError as exc:
                        raise Rejected('HASH_MISMATCH', 'Parent run lock isolation metadata invalid: ' + str(exc)) from exc
                    p_row = None
                    if p_iso:
                        p_row = next((r for r in p_iso['rootResources'] if r['kind'] == ep['kind'] and r['id'] == ep['id']), None)
                    if p_row is None:
                        p_row = next((r for r in p_lock.get('resources') or [] if r.get('kind') == ep['kind'] and r.get('id') == ep['id']), None)
                    if p_row is not None and p_row.get('sha256') != parent_sha:
                        raise Rejected('HASH_MISMATCH', 'x-embeddedParent.sha256 differs from parent run lock')
            if isinstance(resolved['selection'].get('x-embeddedParent'), dict):
                resolved['selection']['x-embeddedParent']['sha256'] = parent_sha
        try:
            store_root = resource_store.store_root_for_runs_root(self.runs, unlinked(self.config['platformRoot']))
            root_resources = []
            mat_map = {}
            if parent_root is not None and ep is not None:
                (p_store_dir, p_sha) = resource_store.materialize_tree(store_root, ep['kind'], ep['id'], parent_root, expected_sha256=parent_sha)
                root_resources.append({'kind': ep['kind'], 'id': ep['id'], 'sha256': p_sha})
                mat_map[parent_root.resolve()] = p_store_dir
            for row in sorted(resolved['resources'], key=lambda r: (0 if r['kind'] == 'agent' else 1, r['kind'], r['id'])):
                (rkind, rident) = (row['kind'], row['id'])
                if rkind not in resource_store.ISOLATED_KINDS or (rkind == 'workflow' and rident == 'repo-lint'):
                    continue
                src_p = Path(row['path']).resolve()
                if any((src_p == base or base in src_p.parents for base in mat_map)):
                    continue
                if any((r['kind'] == rkind and r['id'] == rident for r in root_resources)):
                    continue
                (item_dir, item_sha) = resource_store.materialize_tree(store_root, rkind, rident, src_p, expected_sha256=row.get('contentManifestSha256'))
                root_resources.append({'kind': rkind, 'id': rident, 'sha256': item_sha})
                mat_map[src_p] = item_dir
        except (OSError, ValueError) as exc:
            raise Rejected('HASH_MISMATCH', str(exc)) from exc

        def _to_store_path(live_path):
            lp = Path(live_path).resolve()
            for (live_base, store_base) in mat_map.items():
                if lp == live_base:
                    return store_base
                if live_base in lp.parents:
                    return store_base / lp.relative_to(live_base)
            return live_path
        compile_target = _to_store_path(resolved['target'])
        isolation_meta = {'schema': resource_store.ISOLATION_SCHEMA, 'mode': resource_store.ISOLATION_MODE, 'hashAlgo': resource_store.HASH_ALGO, 'rootResources': sorted(root_resources, key=lambda r: (r['kind'], r['id']))} if root_resources else None
        plan = compile_plan(self.c, compile_target, payload['parameters'], scenario=payload.get('scenario'))
        permissions = plan['manifest'].get('permissions', {})
        capabilities = self.c.read(self.config['capabilities'])
        _gap = plan_capability_gap(plan['stages'], plan['manifest'], capabilities.get('descriptor'))
        if _gap:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Plan requires capabilities the platform does not declare supported: ' + ','.join(_gap))
        adapters = [{key: value for (key, value) in adapter.items() if key != 'evidence'} for adapter in capabilities.get('permissionAdapters') or [] if isinstance(adapter, dict)]
        if permissions not in adapters:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Required permission policy has no verified adapter')
        if not capabilities.get('checks') or not all(capabilities['checks'].values()):
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Isolation acceptance has not passed')
        (files, aliases) = ([], set())
        project_locks = self._acquire_project_locks(payload['inputSources'])
        try:
            for item in payload['inputSources']:
                name = item['snapshotPath']
                if not name.startswith('inputs/') or name.startswith('inputs/_runner/'):
                    raise Rejected('UNAUTHORIZED', 'Input must use an unreserved inputs/ path')
                alias = name.casefold()
                if alias in aliases:
                    raise Rejected('UNAUTHORIZED', 'Input paths alias')
                aliases.add(alias)
                original = unlinked(item['sourcePath'])
                if not any((original.is_relative_to(unlinked(root)) for root in self.config['inputRoots'])):
                    raise Rejected('UNAUTHORIZED', 'Input source was not authorized by the platform')
                data = original.read_bytes()
                dest = relative_path(store.root, name)
                write_bytes(dest, data, exclusive=True)
                if original.read_bytes() != data:
                    raise Rejected('INPUT_MISMATCH', 'Input changed while copying')
                files.append(record(store.root, dest))
        finally:
            for lock in project_locks:
                lock.release()
        store.write('plan.json', plan, exclusive=True)
        files.sort(key=lambda row: row['path'])
        inp = {'parameters': payload['parameters'], 'parametersSha256': self.c.hash(payload['parameters']), 'files': files, 'manifestSha256': self.c.hash(files)}
        inp['snapshotSha256'] = self.c.hash({k: inp[k] for k in ('parametersSha256', 'manifestSha256')})
        rigor = payload.get('rigor') or self.config.get('defaultRigor') or 'balanced'
        if rigor not in ('fast', 'balanced', 'full'):
            raise Rejected('INVALID_REQUEST', 'Unknown rigor tier: ' + str(rigor))
        consent = payload.get('consent')
        tier_execution = {'rigor': rigor, 'gated': rigor != 'fast', 'frozen': False, 'rigorSource': 'declared' if payload.get('rigor') else 'default'}
        if consent:
            tier_execution['hostConsent'] = {'agreementSha256': hashlib.sha256(consent['agreement'].encode('utf-8')).hexdigest()}
            tier_execution['execPath'] = 'host-controlled'
        rung = self._select_rung(consent)
        if rung is None or not rung.get('requiresSealedEnvironment'):
            resolved['selection']['environment'] = []
        tier_execution['environmentSealed'] = bool(resolved['selection']['environment'])
        if rung:
            tier_execution['execPath'] = rung['execPath']
        else:
            tier_execution.pop('execPath', None)
        software_layer = self._software_layer(store, plan) if any((stage['action'] == 'software-call' for stage in plan['stages'])) else None
        stage_items = []
        for stage in plan['stages']:
            item = {'id': stage['id'], 'action': stage['action'], 'dependsOn': stage.get('dependsOn', []), 'requiredGates': stage.get('gates', [])}
            if stage['action'] == 'software-call':
                item['software'] = software_layer['pins'][stage['id']]
            stage_items.append(item)
        bundled_skills = _bundled_skills_map(compile_target)
        declared_skills = sorted(set((plan['manifest'].get('dependencies') or {}).get('skills') or []) | set(bundled_skills))
        raw_sd = payload.get('x-skillDelivery')
        skill_delivery_trace = None
        if raw_sd is not None:
            if not isinstance(raw_sd, dict) or raw_sd.get('mode') != 'strict':
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery must be an object with mode="strict"', retryable=False)
            sd_node = raw_sd.get('nodeId')
            if not isinstance(sd_node, str) or not sd_node.strip():
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery.nodeId must be a non-empty string', retryable=False)
            sd_req = raw_sd.get('required')
            sd_opt = raw_sd.get('optional', [])
            if not isinstance(sd_req, list) or not all((isinstance(s, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', s) for s in sd_req)):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery.required must be an array of bare skill ids', retryable=False)
            if not isinstance(sd_opt, list) or not all((isinstance(s, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', s) for s in sd_opt)):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery.optional must be an array of bare skill ids', retryable=False)
            if len(set(sd_req)) != len(sd_req) or len(set(sd_opt)) != len(sd_opt):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery lists must not contain duplicates', retryable=False)
            if set(sd_req) & set(sd_opt):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery required and optional must be disjoint', retryable=False)
            req_sorted = sorted(sd_req)
            opt_sorted = sorted(sd_opt)
            context_skills = sorted(set(req_sorted) | set(opt_sorted))
            missing_sd = [sid for sid in context_skills if sid not in bundled_skills]
            if missing_sd:
                raise Rejected('CONTEXT_UNRESOLVED', 'Strict x-skillDelivery references non-bundled/unauthorized skill(s): ' + ','.join(missing_sd), retryable=False)
            for sid in context_skills:
                sroot = compile_target.parent / 'skills' / sid
                try:
                    sm = self.c.lint.read_json(sroot / 'manifest.json')
                    entry_txt = (sroot / (sm.get('entry') or 'SKILL.md')).read_text(encoding='utf-8-sig')
                except (OSError, ValueError, UnicodeError) as exc:
                    raise Rejected('CONTEXT_UNRESOLVED', 'Strict x-skillDelivery skill unreadable: ' + sid, retryable=False) from exc
                fm = _parse_frontmatter(entry_txt)
                if isinstance(fm, dict) and fm.get('disable-model-invocation') is True:
                    raise Rejected('INVALID_REQUEST', 'disable-model-invocation skill forbidden in strict contextSkills: ' + sid, retryable=False)
            skill_delivery_trace = {'mode': 'strict', 'nodeId': sd_node, 'requestedRequired': req_sorted, 'requestedOptional': opt_sorted, 'appliedPlan': 'R0', 'demotedOptionalSkills': []}
            if raw_sd.get('graphAnchor') is not None:
                ga = raw_sd['graphAnchor']
                if not isinstance(ga, dict) or set(ga.keys()) != {'path', 'sha256', 'graphSha256'}:
                    raise Rejected('INVALID_REQUEST', 'x-skillDelivery.graphAnchor must contain exactly path/sha256/graphSha256', retryable=False)
                skill_delivery_trace['graphAnchor'] = dict(ga)
        raw_opt_out = payload.get('x-skillOptOut')
        if raw_opt_out is not None:
            if skill_delivery_trace is None:
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut requires strict x-skillDelivery', retryable=False)
            if not isinstance(raw_opt_out, dict) or set(raw_opt_out.keys()) != {'profile', 'skills'}:
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut must be an object with exact keys profile/skills', retryable=False)
            oo_profile = raw_opt_out.get('profile')
            if not isinstance(oo_profile, str) or not re.fullmatch('[a-z][a-z0-9-]{0,31}', oo_profile):
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut.profile must match ^[a-z][a-z0-9-]{0,31}$', retryable=False)
            oo_skills = raw_opt_out.get('skills')
            if not isinstance(oo_skills, list) or len(oo_skills) == 0:
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills must be a non-empty array', retryable=False)
            oo_seen = set()
            oo_entries = []
            for entry in oo_skills:
                if not isinstance(entry, dict) or set(entry.keys()) != {'skillId', 'reason'}:
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills[] must contain exact keys skillId/reason', retryable=False)
                sid = entry.get('skillId')
                reason = entry.get('reason')
                if not isinstance(sid, str) or not re.fullmatch('[a-z0-9][a-z0-9._-]{0,127}', sid):
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills[].skillId must be a valid bare lowercase skill id', retryable=False)
                if sid in oo_seen:
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills contains duplicate skillId: ' + sid, retryable=False)
                if not isinstance(reason, str) or not reason.strip() or re.search('\\b(tbd|todo)\\b', reason, re.IGNORECASE) or ('待定' in reason) or ('占位' in reason):
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills[].reason must be a non-empty non-placeholder string', retryable=False)
                if sid in set(context_skills):
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut overlaps delivered x-skillDelivery skill: ' + sid, retryable=False)
                if sid not in bundled_skills:
                    raise Rejected('CONTEXT_UNRESOLVED', 'x-skillOptOut references non-bundled skill: ' + sid, retryable=False)
                oo_seen.add(sid)
                oo_entries.append({'skillId': sid, 'reason': reason.strip()})
            skill_delivery_trace['optOut'] = {'profile': oo_profile, 'skills': sorted(oo_entries, key=lambda r: r['skillId'])}
        elif skill_delivery_trace is None:
            context_skills = sorted(set(plan['scenarioSkills'])) if plan['scenarioSkills'] else declared_skills
        existing_skill_ids = {r['id'] for r in resolved['resources'] if r.get('kind') == 'skill'}
        for sid in context_skills:
            if sid in existing_skill_ids or sid not in bundled_skills:
                continue
            sroot = compile_target.parent / 'skills' / sid
            sm = self.c.lint.read_json(sroot / 'manifest.json')
            resolved['resources'].append({'key': 'skill:' + sid, 'kind': 'skill', 'id': sid, 'version': str(sm.get('version') or ''), 'path': str(sroot), 'manifestSha256': file_hash(sroot / 'manifest.json'), 'contentManifestSha256': file_hash(sroot / 'SHA256SUMS'), 'resolvedFrom': source('resource-root', sroot / 'SHA256SUMS'), 'dependencies': []})
            existing_skill_ids.add(sid)
        tier_execution['scenario'] = plan['scenario']
        tier_execution['expandedGraphSha256'] = plan['expandedGraphSha256']
        tier_execution['contextSkills'] = context_skills
        if skill_delivery_trace is not None:
            tier_execution['x-skillDeliveryTrace'] = skill_delivery_trace
        is_v14_req = request.get('schemaVersion') == 'ai-run-protocol/v1.4'
        if is_v14_req:
            tier_execution['graphHashKind'] = plan.get('graphHashKind') or 'ai-expanded-graph/v1'
            if isolation_meta is not None:
                tier_execution['resourceIsolation'] = isolation_meta
            sel_ep = resolved['selection'].pop('x-embeddedParent', None)
            if sel_ep is not None:
                resolved['selection']['embeddedParent'] = sel_ep
        elif isolation_meta is not None:
            tier_execution['x-resourceIsolation'] = isolation_meta
        project_ref = payload.get('x-project') or {}
        environment_snapshot = None
        if project_ref.get('statePath'):
            try:
                project_state = json.loads(Path(project_ref['statePath']).read_text(encoding='utf-8'))
                env = project_state.get('environment')
                if isinstance(env, dict) and env.get('schema'):
                    environment_snapshot = {'ref': str(project_ref['statePath']) + '#/environment', 'snapshotRev': int(env.get('rev', 0))}
            except (OSError, ValueError):
                environment_snapshot = None
        lock_version = 'ai-run-lock/v1.5' if is_v14_req else 'ai-run-lock/v1.4' if project_ref else 'ai-run-lock/v1.3' if software_layer else 'ai-run-lock/v1.2'
        lock = {'schemaVersion': lock_version, 'recordType': 'execution', 'runId': request['runId'], 'parentRunId': payload['parentRunId'], 'platform': self.platform, 'createdAt': now(), 'runRoot': str(store.root), 'canonicalization': 'sha256-cjson-safe-v1', 'selection': resolved['selection'], 'resources': lock_resources(resolved['resources']), 'input': inp, 'execution': dict({'maxParallel': 1, 'resume': False, 'stages': stage_items, **({'software': software_layer['block']} if software_layer else {})}, **tier_execution)}
        if skill_delivery_trace is None:
            lock['execution']['contextSkills'] = sorted(set(lock['execution'].get('contextSkills') or []) | set(declared_context(lock, self, store=store)['skills']))
        verify_context(lock, self, store=store)
        menu_res = build_menu_snapshot(self, lock, store=store)
        menu_xml = ''
        if menu_res is not None:
            store.write('catalog/menu-snapshot.json', menu_res['snapshot'], exclusive=True)
            lock['execution']['catalogSha256'] = file_hash(store.root / 'catalog' / 'menu-snapshot.json')
            if menu_res['skipped']:
                store.write('diagnostics/menu-skip.json', {'schema': 'ai-skill-menu-skip/v1', 'skippedNonEntry': menu_res['skipped']}, exclusive=True)
            menu_xml = render_available_skills_xml(menu_res['snapshot'], self, lock, store=store)
        lock['execution']['contextBudget'] = locked_budget(lock, plan['stages'], self.config.get('contextWindowTokens'), self, menu_xml=menu_xml, store=store)
        if stage_items:
            import acl_guard
            for s_item in stage_items:
                acl_obj = s_item.get('acl') if 'acl' in s_item else s_item.get('x-acl')
                if acl_obj is not None:
                    try:
                        acl_guard.validate_lock_acl_record(acl_obj)
                    except acl_guard.AclDenyError as exc:
                        raise Rejected('UNAUTHORIZED', str(exc), retryable=False) from exc
        if lock_version == 'ai-run-lock/v1.5' and project_ref:
            lock['environmentSnapshot'] = environment_snapshot
        elif project_ref:
            lock['environmentSnapshot'] = environment_snapshot
        if 'graphHashKind' in (lock.get('execution') or {}):
            ghk = lock['execution']['graphHashKind']
            if ghk not in ('ai-expanded-graph/v1', 'ai-expanded-graph/v2'):
                raise Rejected('VERSION_CONFLICT', 'Unsupported graphHashKind: ' + str(ghk), retryable=False)
        self.c.validate('run-lock', lock)
        store.write('run-lock.json', lock, exclusive=True)
        for item in files:
            if item['path'].startswith('inputs/project/'):
                dest = relative_path(store.root, 'work/project/' + item['path'][len('inputs/project/'):])
                write_bytes(dest, relative_path(store.root, item['path']).read_bytes(), exclusive=True)
        capabilities_sha256 = file_hash(self.config['capabilities'])
        environment = environment_summary(lock, plan, capabilities, capabilities_sha256, self.config)
        store.write('reports/prepare-diagnostics.json', {'findings': resolved['findings'], 'permissions': permissions, 'capabilitiesSha256': capabilities_sha256}, exclusive=True)
        handoff = self._handoff_in(store, request, lock, plan, selected[2], environment=environment)
        if 'run-handoff.schema.json' in self.c.validators:
            self.c.validate('run-handoff', handoff)
        store.write('run-handoff.json', handoff, exclusive=True)
        state = {'schemaVersion': 'ai-run-state/v1.3' if lock_version == 'ai-run-lock/v1.5' else 'ai-run-state/v1.1', 'runId': request['runId'], 'lockSha256': self.c.hash(lock), 'stateRevision': 0, 'lastEventSequence': 1, 'lastEventSha256': '0' * 64, 'status': 'prepared', 'outcome': 'known', 'stopRequested': False, 'activeAttempt': None, 'completed': [], 'managedProcesses': [], 'finalOutput': [], 'error': None, 'updatedAt': now()}
        if imported:
            state['completed'] = handoff_layer.seed(imported['bundle'], imported['directory'], store.root)
            state['x-handoff'] = {'fromRun': imported['bundle']['runId'], 'exportedLockSha256': imported['bundle']['lockSha256'], 'manifestSha256': imported['bundle']['integrity']['manifestSha256'], 'stages': [s['stageId'] for s in imported['bundle']['stages']], 'environmentDelta': imported['environmentDelta']}
            store.write('reports/handoff-import.json', {'schema': 'ai-handoff-import/v1', 'sourceRun': imported['bundle']['runId'], 'sourcePlatform': imported['bundle']['platform'], 'bundleManifestSha256': imported['bundle']['integrity']['manifestSha256'], 'exportedLockSha256': imported['bundle']['lockSha256'], 'versionsCheckedEqual': True, 'environmentDelta': imported['environmentDelta'], 'stages': [s['stageId'] for s in imported['bundle']['stages']]}, exclusive=True)
        if arbitration_key:
            state['x-arbitration'] = {'key': str(arbitration_key)}
        event = event_for(self.c, lock, state, None, request['requestId'], 'prepared')
        response = self.response(request, state, **{'x-environment': environment})
        with store.lease():
            store.commit(None, state, [event], self.receipt(request, response, [event]), self.receipt_path(request))
        if rigor == 'fast' and request.get('schemaVersion') == 'ai-run-protocol/v1.3':
            claim = {'schemaVersion': 'ai-run-protocol/v1.3', 'kind': 'request', 'requestId': request['requestId'] + '-claim', 'operation': 'next', 'runId': request['runId'], 'idempotencyKey': request['idempotencyKey'] + '-claim', 'expectedStateRevision': state['stateRevision'], 'payload': {}}
            try:
                claimed = self.dispatch(claim)
            except Exception:
                claimed = None
            if claimed and claimed.get('ok') and (claimed.get('result') or {}).get('task'):
                response = self.response(request, claimed['result']['state'], task=claimed['result']['task'], reason=claimed['result'].get('reason', 'claimed'), **{'x-environment': environment})
                with store.lease():
                    store.write_receipt_upsert(self.receipt_path(request), self.receipt(request, response, [event]))
        return response

    def verify(self, store, state, lock):
        if 'graphHashKind' in (lock.get('execution') or {}):
            ghk = lock['execution']['graphHashKind']
            if ghk not in ('ai-expanded-graph/v1', 'ai-expanded-graph/v2'):
                raise Rejected('VERSION_CONFLICT', 'Unsupported graphHashKind: ' + str(ghk), retryable=False)
        self.c.validate('run-lock', lock)
        self.c.validate('state', state)
        if self.c.hash(lock) != state['lockSha256']:
            raise Rejected('HASH_MISMATCH', 'Immutable execution lock changed')
        runner = next((row for row in lock['resources'] if row.get('kind') == 'runner'), None)
        scanner = next((row for row in lock['resources'] if row.get('kind') == 'workflow' and row.get('id') == 'repo-lint'), None)
        if runner is None or self.resource_root('runner', runner['id']) != Path(__file__).resolve().parent or unlinked(self.config['runner']) != self.resource_root('runner', runner['id']):
            raise Rejected('VERSION_CONFLICT', 'Resume must use the runner implementation pinned by this run')
        if scanner is None or self.resource_root('workflow', 'repo-lint') != unlinked(self.c.scanner):
            raise Rejected('VERSION_CONFLICT', 'Resume must use the scanner release pinned by this run')
        verify_files(store.root, lock['input']['files'])
        for completed in state['completed']:
            verify_files(store.root, completed['outputs'] + [g['evidence'] for g in completed['gates']])
        import resource_store
        iso_meta = _isolation_meta(lock)
        for resource in lock['resources']:
            (kind, ident) = (resource['kind'], resource['id'])
            root = _lock_resource_root(self, lock, kind, ident, store=store)
            if kind in {'workflow', 'agent', 'skill', 'pack', 'runner', 'contracts'}:
                if iso_meta is not None and kind in resource_store.ISOLATED_KINDS and (not (kind == 'workflow' and ident == 'repo-lint')):
                    try:
                        resource_store.verify_tree_strict(root, expected_sums_sha256=resource['sha256'], verify_subroots=True)
                    except (OSError, ValueError) as exc:
                        raise Rejected('HASH_MISMATCH', 'Locked release content changed: ' + kind + ':' + ident + ' (' + str(exc) + ')') from exc
                else:
                    if file_hash(root / 'SHA256SUMS') != resource['sha256']:
                        raise Rejected('HASH_MISMATCH', 'Locked release identity changed: ' + kind + ':' + ident)
                    manifest = self.c.lint.read_json(root / 'manifest.json')
                    scanner = self.c.lint.Scanner(self.config['toolRoot'], self.config['agentRoot'])
                    scanner.integrity(root, manifest, (kind, ident, str(manifest.get('version'))))
                    if scanner.findings:
                        raise Rejected('HASH_MISMATCH', 'Locked release content changed: ' + kind + ':' + ident)
            elif file_hash(root) != resource['sha256']:
                raise Rejected('HASH_MISMATCH', 'Environment snapshot changed: ' + kind + ':' + ident)
        if self.config.get('hostEnvironmentManifest'):
            runner = next((r for r in lock['resources'] if r.get('kind') == 'runner'))
            if Path(__file__).resolve().parent != self.resource_root('runner', runner['id']):
                raise Rejected('HASH_MISMATCH', 'Consumer loaded a different runner implementation')

    def discard_uncommitted_run_dir(self, request):
        """F2: a prepare that never committed must not leave its run directory behind.

        The directory is removed only when it belongs to this request (its
        prepare-request.json carries this requestId) and no run-lock was
        committed, so a concurrent prepare for the same id is never disturbed.
        """
        run_id = request.get('runId')
        if not isinstance(run_id, str):
            return
        try:
            store = self.store(run_id)
        except Rejected:
            return
        root = store.root
        if not root.exists() or (root / 'run-lock.json').exists():
            return
        record_path = root / 'prepare-request.json'
        if not record_path.is_file():
            return
        try:
            prior = self.c.read(record_path)
        except Exception:
            return
        if prior.get('requestId') != request.get('requestId'):
            return
        try:
            rejected_root = Path(self.config['runsRoot']).parent / 'logs' / 'wf-runner' / 'rejected'
            rejected_root.mkdir(parents=True, exist_ok=True)
            target = rejected_root / ('%s-%d' % (run_id, int(time.time())))
            shutil.move(str(root), str(target))
            (target / 'DISCARDED.txt').write_text('uncommitted run directory preserved by D-45; discarded at %s' % now(), encoding='utf-8')
            return
        except Exception:
            shutil.rmtree(root, ignore_errors=True)

    def seal(self, run_id, output_paths, gate_paths):
        store = self.store(run_id)
        with store.lease():
            state = store.read('state.json')
            active = state['activeAttempt']
            if not active or state['stopRequested'] or state['status'] in TERMINAL | {'blocked'}:
                raise Rejected('TERMINAL_RUN', 'No active attempt accepts evidence')
            work = relative_path(store.root, 'work/project')
            prefix = f"evidence/{active['stageId']}/{active['attempt']}/"
            outputs = []
            aliases = set()

            def snapshot(relative, target):
                src = relative_path(work, relative)
                data = src.read_bytes()
                dest = relative_path(store.root, prefix + target)
                if dest.exists():
                    if dest.read_bytes() != data:
                        raise Rejected('HASH_MISMATCH', 'Immutable attempt evidence already exists')
                else:
                    write_bytes(dest, data, exclusive=True)
                if src.read_bytes() != data:
                    raise Rejected('INPUT_MISMATCH', 'Output changed while sealing evidence')
                return record(store.root, dest)
            for path in sorted(output_paths):
                if path.casefold() in aliases:
                    raise Rejected('UNAUTHORIZED', 'Duplicate output alias')
                aliases.add(path.casefold())
                outputs.append(snapshot(path, path))
            gates = []
            for (gate_id, path) in sorted(gate_paths.items()):
                if not re.fullmatch('[A-Za-z0-9_-]+', gate_id):
                    raise Rejected('UNAUTHORIZED', 'Invalid gate identity')
                evidence = snapshot(path, '_gates/' + gate_id + '.json')
                gates.append({'gateId': gate_id, 'status': 'pass', 'inputSha256': active['inputSha256'], 'outputManifestSha256': self.c.hash(outputs), 'evidence': evidence})
            return {k: active[k] for k in ('stageId', 'attempt', 'inputSha256', 'artifacts')} | {'outputs': outputs, 'gates': gates}

from permissions import PermissionDenied, effective as effective_permissions

class _EngineDispatchMixin:

    @staticmethod
    def _project_role_tools(task, lock, stage_id, request):
        lock_stage = next((ls for ls in lock['execution']['stages'] if ls.get('id') == stage_id), None)
        if lock_stage is None:
            return
        acl_obj = lock_stage.get('acl') if 'acl' in lock_stage else lock_stage.get('x-acl')
        if acl_obj is None:
            return
        import acl_guard
        try:
            acl_guard.validate_lock_acl_record(acl_obj)
        except acl_guard.AclDenyError as exc:
            raise Rejected('UNAUTHORIZED', str(exc), retryable=False) from exc
        if request.get('schemaVersion') in ('ai-run-protocol/v1.4', 'ai-run-protocol/v1.5'):
            task['roleTools'] = list(acl_obj.get('roleTools') or [])
        else:
            task['x-roleTools'] = list(acl_obj.get('roleTools') or [])

    @staticmethod
    def _project_skill_delivery(task, lock):
        trace = (lock.get('execution') or {}).get('x-skillDeliveryTrace')
        if not isinstance(trace, dict) or trace.get('mode') != 'strict':
            return
        projected = {'mode': 'strict', 'nodeId': trace['nodeId'], 'contextSkills': list((lock.get('execution') or {}).get('contextSkills') or []), 'appliedPlan': trace['appliedPlan'], 'demotedOptionalSkills': list(trace.get('demotedOptionalSkills') or [])}
        if 'optOut' in trace:
            projected['optOut'] = trace['optOut']
        task['x-skillDelivery'] = projected

    def _safe_error_envelope(self, request, error):
        if isinstance(request, dict) and all((k in request for k in ('schemaVersion', 'requestId', 'operation', 'runId'))):
            try:
                return self.response(request, error=error)
            except Exception:
                pass
        retry_val = bool(getattr(error, 'retryable', None)) if getattr(error, 'retryable', None) is not None else False
        return {'schemaVersion': request.get('schemaVersion', 'ai-run-protocol/v1.1') if isinstance(request, dict) else 'ai-run-protocol/v1.1', 'kind': 'response', 'requestId': request.get('requestId', 'unknown') if isinstance(request, dict) else 'unknown', 'operation': request.get('operation', 'unknown') if isinstance(request, dict) else 'unknown', 'runId': request.get('runId', 'unknown') if isinstance(request, dict) else 'unknown', 'ok': False, 'error': {'code': error.code, 'message': str(error), 'retryable': retry_val}}

    def dispatch(self, request, host_claim_auth=None, memory_recall_text=None):
        entry = None
        try:
            if isinstance(request, dict) and request.get('operation') == 'prepare':
                (request, entry) = self._entry_resolution(request)
            self.c.validate('protocol', request)
        except Rejected as error:
            return self._safe_error_envelope(request, error)
        if request['operation'] == 'prepare':
            try:
                return self.prepare(request, entry)
            except Rejected as error:
                self.discard_uncommitted_run_dir(request)
                return self._safe_error_envelope(request, error)
            except BaseException:
                self.discard_uncommitted_run_dir(request)
                raise
        try:
            store = self.store(request['runId'])
        except Rejected as error:
            return self._safe_error_envelope(request, error)
        if request['operation'] == 'status':
            try:
                state = store.observe()
                self.verify(store, state, store.read('run-lock.json'))
            except Rejected as error:
                return self._safe_error_envelope(request, error)
            if state['status'] not in TERMINAL and self.unobserved_processes(store):
                if not store.has_live_executor_lease():
                    return self.response(request, error=Rejected('UNKNOWN_OUTCOME', 'Interrupted dispatch requires diagnosis by next or stop; status performed no recovery writes'))
            return self.response(request, state)
        if request['operation'] == 'delegate':
            if not self.config.get('peerDispatcherModule'):
                return self.response(request, error=Rejected('CAPABILITY_UNAVAILABLE', 'Peer dispatch is not declared/verified on this platform; no child task created'))
        with store.lease():
            try:
                replay = self.replay(store, request, host_claim_auth=host_claim_auth)
            except Rejected as error:
                return self._safe_error_envelope(request, error)
            if replay:
                return replay
            self.reconcile_processes(store)
            before = store.read('state.json')
            state = copy.deepcopy(before)
            lock = store.read('run-lock.json')
            events = []
            extra = {}
            extra_writes_fn = None
            pending_rigor_counters = None

            def change(kind, evidence=None):
                prior = copy.deepcopy(before if not events else last[0])
                events.append(event_for(self.c, lock, state, prior, request['requestId'], kind, evidence))
                last[:] = [copy.deepcopy(state)]
            last = []
            try:
                self.verify(store, state, lock)
                is_resume = request['operation'] == 'resume'
                if request['expectedStateRevision'] != state['stateRevision']:
                    raise Rejected('REVISION_CONFLICT', 'Expected state revision is stale', retryable=True)
                if state['status'] in TERMINAL:
                    raise Rejected('TERMINAL_RUN', 'Run is terminal', retryable=False)
                if request['operation'] != 'stop' and state['stopRequested']:
                    raise Rejected('STOP_REQUESTED', 'Stop was requested', retryable=False)
                if is_resume:
                    if state['status'] != 'interrupted':
                        raise Rejected('REVISION_CONFLICT', 'resume requires status=interrupted, got ' + str(state['status']), retryable=False)
                    payload = request['payload']
                    int_id = payload['interruptId']
                    raised = store.get_raised_interrupt() if hasattr(store, 'get_raised_interrupt') else None
                    if raised is None or raised.get('interrupt_id') != int_id:
                        all_ints = store.list_interrupts() if hasattr(store, 'list_interrupts') else []
                        found = next((r for r in all_ints if r.get('interrupt_id') == int_id), None)
                        if found is None:
                            raise Rejected('INVALID_REQUEST', 'interruptId not found for this run: ' + int_id, retryable=False)
                        raise Rejected('REVISION_CONFLICT', 'interruptId is no longer raised: ' + int_id, retryable=False)
                    import envelope_checks
                    dec_env = {'schema': 'ai-run-interrupt-decision/v1', 'runId': lock['runId'], 'interruptId': int_id, 'actor': payload['actor'], 'decision': payload['decision']}
                    dec_err = envelope_checks.validate_interrupt_decision(dec_env)
                    if dec_err:
                        raise Rejected('INVALID_REQUEST', 'invalid interrupt decision envelope: ' + dec_err, retryable=False)
                    dec_ref = envelope_checks.write_cas_json(store.root, 'interrupts', self.c.canonical(dec_env))
                    state.update(status='running', activeAttempt=None, stopRequested=False, error=None, outcome='known')
                    change('interrupt-resumed', [dec_ref])
                    res_seq = events[-1]['sequence']
                    res_at = events[-1]['at']

                    def _apply_resume_writes(conn, _st, _evs):
                        cur = conn.execute("UPDATE interrupts SET status='resumed', decision_path=?, decision_sha256=?, decision_size=?, actor=?, resumed_event_seq=?, resumed_at=? WHERE run_id=? AND interrupt_id=? AND status='raised'", (dec_ref['path'], dec_ref['sha256'], dec_ref['size'], payload['actor'], res_seq, res_at, lock['runId'], int_id))
                        if cur.rowcount != 1:
                            raise Rejected('REVISION_CONFLICT', 'interrupt row state changed concurrently', retryable=False)
                        ch_writes = (payload.get('decision') or {}).get('channelWrites')
                        if isinstance(ch_writes, dict) and ch_writes:
                            import v2_runtime
                            ch_defs = (lock.get('execution') or {}).get('channels') or {}
                            for (ch_name, incoming) in sorted(ch_writes.items()):
                                reducer = (ch_defs.get(ch_name) or {}).get('reducer', 'last_value')
                                row_c = conn.execute('SELECT superstep, value_json FROM channel_values WHERE run_id=? AND channel=?', (lock['runId'], ch_name)).fetchone()
                                cur_val = None
                                step_n = 1
                                if row_c is not None:
                                    step_n = int(row_c[0]) + 1
                                    if row_c[1] is not None:
                                        cur_val = json.loads(row_c[1])
                                try:
                                    merged = v2_runtime.apply_reducer(reducer, cur_val, incoming)
                                except ValueError as exc:
                                    raise Rejected('INVALID_REQUEST', 'resume channelWrite reducer failed: ' + str(exc), retryable=False) from exc
                                raw_b = v2_runtime.canonical_bytes(merged)
                                val_sha = hashlib.sha256(raw_b).hexdigest()
                                conn.execute('INSERT INTO channel_values(run_id, channel, superstep, value_json, value_path, value_sha256, value_size, updated_at) VALUES (?, ?, ?, ?, NULL, ?, ?, ?) ON CONFLICT(run_id, channel) DO UPDATE SET superstep=excluded.superstep, value_json=excluded.value_json, value_path=NULL, value_sha256=excluded.value_sha256, value_size=excluded.value_size, updated_at=excluded.updated_at', (lock['runId'], ch_name, step_n, raw_b.decode('utf-8'), val_sha, len(raw_b), res_at))
                    extra_writes_fn = _apply_resume_writes
                    plan = None
                else:
                    plan = self.plan(store, lock)
                if is_resume:
                    pass
                elif request['operation'] == 'stop':
                    state['stopRequested'] = True
                    change('stop-requested')
                    if state['managedProcesses'] or self.unobserved_processes(store):
                        active = state['activeAttempt']
                        for intent in self.unobserved_processes(store):
                            cancel = relative_path(store.root, intent['controlRoot'] + '/cancel.flag')
                            write_bytes(cancel, b'stop\n', exclusive=not cancel.exists())
                    else:
                        (state['status'], state['activeAttempt']) = ('stopped', None)
                        change('stopped')
                        if before['status'] in ('interrupted', 'waiting-children'):
                            cancel_seq = events[-1]['sequence']
                            cancel_at = events[-1]['at']

                            def _apply_stop_suspended(conn, _st, _evs):
                                import uuid as _uuid
                                from datetime import datetime as _dt, timedelta as _td, timezone as _tz
                                if before['status'] == 'interrupted':
                                    conn.execute("UPDATE interrupts SET status='cancelled', cancelled_event_seq=?, cancelled_at=? WHERE run_id=? AND status='raised'", (cancel_seq, cancel_at, lock['runId']))
                                tomb_exp = (_dt.now(_tz.utc) - _td(seconds=1)).isoformat()
                                conn.execute("UPDATE leases SET holder_token=?, heartbeat_at=?, expires_at=?, epoch=epoch+1 WHERE run_id=? AND kind='host-claim'", ('tombstone-' + _uuid.uuid4().hex, cancel_at, tomb_exp, lock['runId']))
                            extra_writes_fn = _apply_stop_suspended
                elif state['status'] == 'blocked':
                    raise Rejected('TERMINAL_RUN', 'Blocked run requires explicit stop and a new run', retryable=False)
                elif state['status'] in ('interrupted', 'waiting-children') and request['operation'] == 'next':
                    extra = {'task': None, 'reason': 'waiting'}
                elif state['status'] in ('interrupted', 'waiting-children') and request['operation'] in ('submit', 'delegate'):
                    raise Rejected('STALE_ATTEMPT', 'Run is suspended in ' + str(state['status']), retryable=False)
                elif request['operation'] == 'next':
                    if state['activeAttempt']:
                        if state['status'] == 'waiting-for-input':
                            extra = {'task': None, 'reason': 'waiting'}
                        elif state['status'] == 'running' and state['activeAttempt']['attempt'] > 1:
                            stage = next((s for s in plan['stages'] if s['id'] == state['activeAttempt']['stageId']))
                            if stage['action'] != 'prompt':
                                if self.dispatch_alive(store, state) is False:
                                    raise Rejected('UNKNOWN_OUTCOME', 'The managed dispatch for stage ' + str(state['activeAttempt']['stageId']) + ' is no longer alive, so its outcome is unknown. The engine does not reclaim or replay it: stop this run explicitly and open ' + 'a new one.')
                                raise Rejected('REVISION_CONFLICT', 'A managed attempt is already running')
                            attempt = state['activeAttempt']
                            task = dict(attempt, initialInputSha256=lock['input']['snapshotSha256'], allowedTools=['submit-evidence'], prompt=stage['prompt'] if attempt['attempt'] == 1 else stage['repairPrompt'])
                            if lock['selection']['agent']:
                                (agent_kind, agent_ident) = selection_ref(lock['selection']['agent'])
                                agent_root = _agent_root_for_lock(self, lock, agent_ident, store=store) if agent_kind == 'agent' else _lock_resource_root(self, lock, agent_kind, agent_ident, store=store)
                                manifest = self.c.read(agent_root / 'manifest.json')
                                context = [relative_path(agent_root, manifest['prompt']).read_text(encoding='utf-8-sig')]
                                context += policy_documents(agent_root, manifest)
                                task['prompt'] = '\n\n'.join(context + [task['prompt']])
                            documents = context_documents(lock, self, store=store)
                            menu_xml = menu_document_for_lock(store, lock, self)
                            prefix = ([menu_xml] if menu_xml else []) + documents
                            if prefix:
                                task['prompt'] = '\n\n'.join(prefix + [task['prompt']])
                            guard_delivery(store, lock, task)
                            task.update(self.tier_claim(lock))
                            self._project_role_tools(task, lock, attempt['stageId'], request)
                            self._project_skill_delivery(task, lock)
                            state['status'] = 'waiting-for-input'
                            change('prompt-delivered')
                            extra = {'task': task, 'reason': 'claimed'}
                        else:
                            if self.dispatch_alive(store, state) is False:
                                raise Rejected('UNKNOWN_OUTCOME', 'The managed dispatch for stage ' + str(state['activeAttempt']['stageId']) + ' is no longer alive, so its outcome is unknown. The engine does not reclaim or replay it: stop this run explicitly and open a new one.')
                            raise Rejected('REVISION_CONFLICT', 'A managed attempt is already running')
                    else:
                        done = {s['stageId'] for s in state['completed']}
                        stage = next((s for s in plan['stages'] if s['id'] not in done and set(s.get('dependsOn', [])).issubset(done)), None)
                        if stage is None:
                            raise Rejected('INVALID_REQUEST', 'No ready stage')
                        artifacts = sorted([o for s in state['completed'] for o in s['outputs']], key=lambda x: x['path'])
                        attempt = {'stageId': stage['id'], 'attempt': 1, 'action': stage['action'], 'inputSha256': self.c.hash({'initialInputSha256': lock['input']['snapshotSha256'], 'artifacts': artifacts}), 'artifacts': artifacts}
                        state.update(status='running', activeAttempt=attempt)
                        change('stage-claimed')
                        allowed = ['submit-evidence']
                        if stage.get('script'):
                            allowed.append('isolated-stage-tool')
                        task = dict(attempt, initialInputSha256=lock['input']['snapshotSha256'], allowedTools=allowed if stage['action'] == 'prompt' else ['isolated-software-call'] if stage['action'] == 'software-call' else ['isolated-python'])
                        if stage['action'] == 'prompt':
                            task['prompt'] = stage['prompt']
                            if lock['selection']['agent']:
                                (agent_kind, agent_ident) = selection_ref(lock['selection']['agent'])
                                agent_root = _agent_root_for_lock(self, lock, agent_ident, store=store) if agent_kind == 'agent' else _lock_resource_root(self, lock, agent_kind, agent_ident, store=store)
                                manifest = self.c.read(agent_root / 'manifest.json')
                                context = [relative_path(agent_root, manifest['prompt']).read_text(encoding='utf-8-sig')]
                                context += policy_documents(agent_root, manifest)
                                task['prompt'] = '\n\n'.join(context + [stage['prompt']])
                            documents = context_documents(lock, self, store=store)
                            menu_xml = menu_document_for_lock(store, lock, self)
                            prefix = ([menu_xml] if menu_xml else []) + documents
                            if prefix:
                                task['prompt'] = '\n\n'.join(prefix + [task['prompt']])
                            if memory_recall_text and 'memoryRecall' in (stage.get('reads') or []):
                                import v2_runtime
                                (mr_blk, _) = v2_runtime.format_memory_recall_block(memory_recall_text)
                                if mr_blk:
                                    task['prompt'] = mr_blk + '\n\n' + task['prompt']
                            guard_delivery(store, lock, task)
                            task.update(self.tier_claim(lock))
                            state['status'] = 'waiting-for-input'
                            change('prompt-delivered')
                        elif stage['action'] == 'script':
                            arguments = stage.get('arguments', {})
                            task['script'] = {'resourceKey': lock['selection']['workflow'], 'entry': stage['script'], 'argv': arguments.get('argv', []), 'timeoutSeconds': arguments.get('timeoutSeconds', 30)}
                        else:
                            task['software'] = self._software_task(store, stage, lock, attempt)
                        self._project_role_tools(task, lock, stage['id'], request)
                        self._project_skill_delivery(task, lock)
                        extra = {'task': task, 'reason': 'claimed'}
                elif request['operation'] == 'submit':
                    active = state['activeAttempt']
                    payload = request['payload']
                    if not active or payload['stageId'] != active['stageId'] or payload['attempt'] != active['attempt']:
                        raise Rejected('STALE_ATTEMPT', 'Submission is for another attempt')
                    if payload['inputSha256'] != active['inputSha256'] or payload['artifacts'] != active['artifacts']:
                        raise Rejected('INPUT_MISMATCH', 'Attempt inputs do not match')
                    if state['managedProcesses']:
                        raise Rejected('UNAUTHORIZED', 'Managed script has not ended')
                    stage = next((s for s in plan['stages'] if s['id'] == active['stageId']))
                    (failures, tierReport) = self.check_submission(store, plan, stage, payload, lock['execution'].get('rigor', 'balanced'))
                    prior = {}
                    if (store.root / 'reports/rigor-counters.json').is_file():
                        prior = self.c.read(store.root / 'reports/rigor-counters.json')
                    import v2_runtime
                    is_v2_g = v2_runtime.is_v2_graph(lock)
                    is_v15_proto = request.get('schemaVersion') == 'ai-run-protocol/v1.5'
                    tierReport = {'schema': 'ai-rigor-counters/v1', 'tier': lock['execution'].get('rigor', 'balanced'), 'stagesSubmitted': prior.get('stagesSubmitted', 0) + 1, 'gatesRequired': prior.get('gatesRequired', 0) + len(stage.get('gates', [])), 'gatesExecuted': prior.get('gatesExecuted', 0) + tierReport['gatesExecuted'], 'processGatesSkipped': prior.get('processGatesSkipped', 0) + tierReport['processGatesSkipped'], 'skippedGateIds': list(prior.get('skippedGateIds', [])) + tierReport['skippedGateIds'], 'evidenceItems': prior.get('evidenceItems', 0) + len(payload['outputs']), 'sealDocuments': len(list((store.root / 'reports').glob('stage-seal-*.json'))) + (1 if lock['execution'].get('rigor') == 'full' and (not failures) else 0)}
                    pending_rigor_counters = tierReport
                    if failures and stage.get('onFail') != 'repair':
                        raise Rejected('GATE_FAILED', 'Required gate failed: ' + failures[0]['gateId'])
                    exec_receipt_ref = None
                    raw_exec_receipt = payload.get('x-executorReceipt')
                    if isinstance(raw_exec_receipt, dict) and (not is_v2_g or not failures):
                        rec_stage_id = payload['stageId']
                        rec_attempt = payload['attempt']
                        rec_rel = f'evidence/{rec_stage_id}/{rec_attempt}/executor-receipt.json'
                        rec_doc = dict(raw_exec_receipt, stageId=rec_stage_id, attempt=rec_attempt, inputSha256=payload['inputSha256'])
                        rec_bytes = self.c.canonical(rec_doc)
                        rec_dest = relative_path(store.root, rec_rel)
                        if rec_dest.exists():
                            if rec_dest.read_bytes() != rec_bytes:
                                raise Rejected('HASH_MISMATCH', 'Immutable executor-receipt.json already exists with different bytes', retryable=False)
                        else:
                            write_bytes(rec_dest, rec_bytes, exclusive=True)
                        exec_receipt_ref = record(store.root, rec_dest)
                    if failures:
                        failed_records = [g['evidence'] for g in payload['gates'] if g['gateId'] in {f['gateId'] for f in failures}]
                        if exec_receipt_ref is not None:
                            failed_records = list(failed_records) + [exec_receipt_ref]
                        detail = '; '.join((f['gateId'] + ': ' + f['reason'] for f in failures))
                        if active['attempt'] >= 1 + stage['maxIterations']:
                            state.update(activeAttempt=None, status='failed', error={'code': 'GATE_FAILED', 'message': 'Repair exhausted after ' + str(active['attempt']) + ' attempt(s): ' + detail, 'retryable': False})
                            change('failed', failed_records)
                            if is_v15_proto and (not is_v2_g):
                                extra = {'accepted': False, 'reason': 'repair', 'task': None}
                            elif is_v15_proto and is_v2_g:
                                extra = {'accepted': False}
                            else:
                                extra = {'accepted': True}
                        else:
                            next_attempt_num = active['attempt'] + 1
                            if is_v2_g:
                                new_in_sha = v2_runtime.attempt_input_v2(lock['input']['snapshotSha256'], active['stageId'], next_attempt_num, active['artifacts'], active.get('inputChannels') or [], active.get('inputMemoryRecall'))
                            elif is_v15_proto:
                                new_in_sha = self.c.hash({'initialInputSha256': lock['input']['snapshotSha256'], 'artifacts': active['artifacts']})
                            else:
                                new_in_sha = self.c.hash({'initialInputSha256': lock['input']['snapshotSha256'], 'artifacts': active['artifacts'], 'previousAttempt': active['attempt'], 'failures': failures})
                            new_active = {'stageId': active['stageId'], 'attempt': next_attempt_num, 'action': active['action'], 'inputSha256': new_in_sha, 'artifacts': active['artifacts']}
                            if is_v2_g and 'inputChannels' in active:
                                new_active['inputChannels'] = active['inputChannels']
                            if is_v2_g and 'inputMemoryRecall' in active:
                                new_active['inputMemoryRecall'] = active['inputMemoryRecall']
                            state['activeAttempt'] = new_active
                            state['status'] = 'running'
                            if is_v15_proto:
                                change('attempt-failed', failed_records)
                                if is_v2_g:
                                    extra = {'accepted': False, 'reason': 'repair'}
                                else:
                                    rep_task = dict(new_active, initialInputSha256=lock['input']['snapshotSha256'], allowedTools=['submit-evidence'], prompt=stage.get('repairPrompt') or stage.get('prompt') or 'Repair the failed stage.')
                                    self._project_role_tools(rep_task, lock, active['stageId'], request)
                                    extra = {'accepted': False, 'reason': 'repair', 'task': rep_task}
                            else:
                                change('failed', failed_records)
                                extra = {'accepted': True}
                    else:
                        if lock['execution'].get('rigor') == 'full':
                            store.write('reports/stage-seal-' + active['stageId'] + '.json', {'schema': 'ai-stage-seal/v1', 'stageId': active['stageId'], 'attempt': payload['attempt'], 'tier': 'full', 'outputs': [o['path'] for o in payload['outputs']], 'gates': [g['gateId'] for g in payload['gates']], 'inputSha256': payload['inputSha256']}, exclusive=False)
                        state['completed'].append(copy.deepcopy(payload))
                        state.update(activeAttempt=None, status='running')
                        if is_v2_g:
                            is_final = len({c['stageId'] for c in state['completed']}) >= len(plan['stages'])
                        else:
                            is_final = len(state['completed']) == len(plan['stages'])
                        if is_final:
                            if not payload['outputs']:
                                raise Rejected('REQUIRED_GATE_MISSING', 'Final output is empty')
                            change('result-accepted')
                            state.update(status='succeeded', finalOutput=payload['outputs'])
                            change('succeeded', [exec_receipt_ref] if exec_receipt_ref is not None else None)
                        else:
                            change('result-accepted', [exec_receipt_ref] if exec_receipt_ref is not None else None)
                        extra = {'accepted': True}
                elif request['operation'] == 'delegate':
                    payload = request['payload']
                    active = state['activeAttempt']
                    if not active or payload['stageId'] != active['stageId']:
                        raise Rejected('STALE_ATTEMPT', 'Delegation does not target the active stage of this run')
                    inner = payload.get('request')
                    if not isinstance(inner, dict):
                        raise Rejected('INVALID_REQUEST', 'delegate payload.request must be an object')
                    brief = inner.get('brief')
                    if not isinstance(brief, str) or not brief:
                        raise Rejected('INVALID_REQUEST', 'delegate payload.request must carry a non-empty brief')
                    delegation = {'peers': [{'id': payload['peer']}], 'brief': brief, 'idempotencyKey': request['idempotencyKey'], 'timeoutSeconds': inner.get('timeoutSeconds', 120)}
                    if inner.get('requiredPermissions') is not None:
                        delegation['requiredPermissions'] = inner['requiredPermissions']
                    outcome = self.dispatch_delegation(request['runId'], delegation)
                    children = (outcome.get('results') or {}).get('children') or []
                    child_ids = [row.get('childRunId') for row in children if row.get('childRunId')]
                    response_path = relative_path(store.root, 'peer-dispatch/' + str(outcome.get('sequence')) + '/response.json')
                    delegated = {'peer': payload['peer'], 'stageId': payload['stageId'], 'sequence': outcome.get('ordinal'), 'requestSha256': (outcome.get('results') or {}).get('requestSha256'), 'verdict': 'accepted' if outcome.get('ok') else 'rejected', 'peerRunId': child_ids[0] if len(child_ids) == 1 else None}
                    if response_path.is_file():
                        delegated['response'] = {'path': 'peer-dispatch/' + str(outcome.get('sequence')) + '/response.json', 'sha256': file_hash(response_path), 'size': response_path.stat().st_size}
                    delegated['x-dispatchReport'] = outcome
                    extra = {'delegation': delegated}
                response = self.response(request, state, **extra)
            except Rejected as error:
                (state, events) = (copy.deepcopy(before), [])
                extra_writes_fn = None
                pending_rigor_counters = None
                response = self.response(request, error=error)
            hc_fence = host_claim_auth if events and request['operation'] in ('submit',) else None
            try:
                store.commit(before, state, events, self.receipt(request, response, events), self.receipt_path(request), host_claim_fence=hc_fence, extra_writes=extra_writes_fn)
            except Rejected as error:
                return self._safe_error_envelope(request, error)
            if pending_rigor_counters is not None and events:
                store.write('reports/rigor-counters.json', pending_rigor_counters, exclusive=False)
            self._after_commit(request, store, lock, state)
            return response

    def check_submission(self, store, plan, stage, payload, rigor='balanced'):
        prefix = f"evidence/{stage['id']}/{payload['attempt']}/"
        outputs = payload['outputs']
        if not outputs or outputs != sorted(outputs, key=lambda row: row['path']) or any((not o['path'].startswith(prefix) for o in outputs)):
            raise Rejected('UNAUTHORIZED', 'Output must be ordered immutable attempt evidence')
        verify_files(store.root, outputs)
        document = next((o for o in outputs if o['path'] == prefix + 'output.json'), None)
        if document is None:
            raise Rejected('REQUIRED_GATE_MISSING', 'Missing output.json evidence')
        try:
            value = self.c.lint.read_json(store.root / document['path'])
            if 'legacyOutputSchema' in plan:
                Draft202012Validator(plan['legacyOutputSchema']).validate(value)
            else:
                local_schema(self.c, Path(plan['workflowRoot']), stage['outputs'], value)
        except Exception as exc:
            raise Rejected('GATE_FAILED', 'Stage output does not satisfy its schema') from exc
        gates = {g['gateId']: g for g in payload['gates']}
        if len(gates) != len(payload['gates']) or not set(stage.get('gates', [])).issubset(gates):
            raise Rejected('REQUIRED_GATE_MISSING', 'Required gate is absent or duplicated')
        failures = []
        skipped = []
        evidence_contract = gate_exec.evidence_validator()
        for gate in gates.values():
            if gate['inputSha256'] != payload['inputSha256'] or gate['outputManifestSha256'] != self.c.hash(outputs):
                raise Rejected('GATE_FAILED', 'Gate evidence binding is stale')
            if not gate['evidence']['path'].startswith(prefix):
                raise Rejected('UNAUTHORIZED', 'Gate evidence is outside this attempt')
            verify_files(store.root, [gate['evidence']])
            declaration = plan['gateDefinitions'].get(gate['gateId'])
            if declaration is None:
                raise Rejected('REQUIRED_GATE_MISSING', 'Undeclared gate')
            if declaration['type'] == 'output-schema':
                if gate['status'] != 'pass':
                    raise Rejected('GATE_FAILED', 'Required gate failed: ' + gate['gateId'])
            elif declaration['type'] in gate_exec.GENERIC_TYPES:
                if declaration['type'] == 'process' and rigor == 'fast':
                    skipped.append(gate['gateId'])
                    continue
                submitted = self.c.read(store.root / gate['evidence']['path'])
                try:
                    evidence_contract.validate(submitted)
                except ValidationError as exc:
                    raise Rejected('INVALID_REQUEST', 'Gate evidence violates the gate contract: ' + str(exc.message)) from exc
                execution_identity = None
                if declaration['type'] == 'process':
                    execution_identity = {'runId': store.root.name, 'stageId': payload['stageId'], 'attempt': payload['attempt'], 'gateId': gate['gateId'], 'inputSha256': payload['inputSha256'], 'outputManifestSha256': self.c.hash(outputs)}
                derived = gate_exec.evaluate(self.c, store.root, Path(plan['workflowRoot']), declaration, prefix, gate['gateId'], local_schema, execution_identity=execution_identity)
                if declaration['type'] == 'process':
                    if submitted.get('targets'):
                        raise Rejected('INVALID_REQUEST', 'Process gate evidence must not declare targets')
                elif submitted.get('targets', []) != derived['targets'] or submitted.get('hits', []) != derived['hits']:
                    raise Rejected('HASH_MISMATCH', 'Stale gate evidence binding')
                if gate['status'] != 'pass' or derived['status'] != 'pass':
                    failures.append({'gateId': gate['gateId'], 'reason': derived.get('reason') or 'session-reported failure'})
            else:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'Unknown gate executor')
        return (failures, {'gatesExecuted': len(gates) - len(skipped), 'processGatesSkipped': len(skipped), 'skippedGateIds': skipped})

    def dispatch_delegation(self, parent_run_id, delegation):
        """M5-04..06: peer delegation mechanism (internal capability; workflow syntax stays rejected).

        Every rejection happens before the dispatcher is invoked: zero dispatch
        records and zero business side effects. The dispatcher is platform
        supplied (config['peerDispatcherModule']); without a verified platform
        capability the delegation is refused.
        """
        capabilities = self.c.read(self.config['capabilities'])
        checks = capabilities.get('checks', {})
        if not checks.get('peerDispatch'):
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Platform peer dispatch capability is not verified')
        if not isinstance(delegation, dict) or not isinstance(delegation.get('peers'), list) or (not delegation['peers']):
            raise Rejected('INVALID_REQUEST', 'Delegation requires a nonempty peers list')
        if set(delegation) - {'peers', 'brief', 'requiredPermissions', 'timeoutSeconds', 'idempotencyKey'}:
            raise Rejected('INVALID_REQUEST', 'Unknown delegation fields')
        idempotency = delegation.get('idempotencyKey')
        if not isinstance(idempotency, str) or not idempotency:
            raise Rejected('INVALID_REQUEST', 'Delegation idempotencyKey required')
        brief = delegation.get('brief')
        if not isinstance(brief, str) or not brief:
            raise Rejected('INVALID_REQUEST', 'Delegation brief required')
        store = self.store(parent_run_id)
        sequence_id = 'd' + self.c.hash({'key': idempotency})[:12]
        dispatch_dir = relative_path(store.root, 'peer-dispatch/' + sequence_id)
        if (dispatch_dir / 'response.json').exists():
            return self.c.read(dispatch_dir / 'response.json')
        peers_root = dispatch_dir.parent
        ordinal = 1 + sum((1 for prior in peers_root.iterdir() if prior.is_dir() and prior.name != sequence_id)) if peers_root.is_dir() else 1
        lock = store.read('run-lock.json')
        parent = lock['selection'].get('agent')
        embedded_scope = False
        if parent:
            (parent_kind, parent_ident) = selection_ref(parent)
            agent_resource = next((r for r in lock['resources'] if r.get('kind') == parent_kind and r.get('id') == parent_ident), None)
            if agent_resource is None or parent_kind != 'agent':
                raise Rejected('UNAUTHORIZED', 'Delegation requires a locked parent resource')
            parent_root = _lock_resource_root(self, lock, 'agent', parent_ident, store=store)
        else:
            selected_wf = lock['selection'].get('workflow') or ''
            (parent_kind, parent_ident) = selection_ref(selected_wf)
            agent_resource = next((r for r in lock['resources'] if r.get('kind') == parent_kind and r.get('id') == parent_ident), None)
            if agent_resource is None or parent_kind != 'workflow':
                raise Rejected('UNAUTHORIZED', 'Delegation requires a locked parent resource')
            parent_root = _lock_resource_root(self, lock, 'workflow', parent_ident, store=store)
            embedded_scope = True
        parent_manifest = self.c.read(parent_root / 'manifest.json')
        if parent_manifest.get('id') != parent_ident:
            raise Rejected('UNAUTHORIZED', 'Parent manifest does not identify ' + parent_ident)
        peer_lock_rel = parent_manifest.get('peerLock')
        if not peer_lock_rel:
            raise Rejected('UNAUTHORIZED', 'Parent resource declares no peerLock')
        peer_lock_path = relative_path(parent_root, peer_lock_rel)
        if not peer_lock_path.is_file():
            raise Rejected('HASH_MISMATCH', 'Declared peerLock file missing: ' + parent_ident)
        import resource_store
        try:
            resource_store.verify_tree_strict(parent_root, expected_sums_sha256=agent_resource.get('sha256'), verify_subroots=True)
        except (OSError, ValueError) as exc:
            raise Rejected('HASH_MISMATCH', 'Locked parent content changed: ' + parent_ident + ' (' + str(exc) + ')') from exc
        peer_lock = self.c.read(peer_lock_path)
        peers_list = peer_lock.get('peers') if isinstance(peer_lock, dict) else None
        if not isinstance(peer_lock, dict) or peer_lock.get('schema') != 'ai-peer-lock/v2' or (not isinstance(peers_list, list)) or (not all((isinstance(x, str) and x for x in peers_list))):
            raise Rejected('UNAUTHORIZED', 'Parent peer lock must be ai-peer-lock/v2 id array')
        peer_set = set(peers_list)
        requested = []
        peer_sources = []
        for peer in delegation['peers']:
            if not isinstance(peer, dict) or set(peer) - {'id', 'version'} or (not isinstance(peer.get('id'), str)):
                raise Rejected('INVALID_REQUEST', 'Malformed peer entry')
            ident = peer['id']
            if ident not in peer_set:
                raise Rejected('UNAUTHORIZED', 'Peer is not locked by the parent: ' + ident)
            peer_root = parent_root / 'agents' / ident if embedded_scope else self.resource_root('agent', ident)
            if not (peer_root / 'manifest.json').is_file() or not (peer_root / 'SHA256SUMS').is_file():
                raise Rejected('UNAUTHORIZED', 'Locked peer package is missing or incomplete: ' + ident)
            peer_manifest = self.c.read(peer_root / 'manifest.json')
            verifier = self.c.lint.Scanner(self.config['toolRoot'], self.config['agentRoot'])
            verifier.integrity(peer_root, peer_manifest, ('agent', ident, str(peer_manifest.get('version') or '')))
            if verifier.findings:
                raise Rejected('HASH_MISMATCH', 'Locked peer content changed: ' + ident)
            entry = {'id': ident, 'manifestSha256': file_hash(peer_root / 'manifest.json')}
            if peer_manifest.get('version'):
                entry['version'] = str(peer_manifest['version'])
            requested.append(entry)
            peer_sources.append((ident + '@peer-manifest', peer_manifest.get('permissions')))
        try:
            demanded = delegation.get('requiredPermissions')
            if demanded is None:
                demanded = {'network': 'deny', 'process': 'allowlisted-only', 'filesystem': 'project-scoped'}
            permission_report = effective_permissions('delegation', demanded, [('platform', capabilities.get('permissions')), (agent_resource['id'], parent_manifest.get('permissions'))] + peer_sources)
        except PermissionDenied as error:
            raise Rejected('UNAUTHORIZED', 'Delegation permission check failed (' + error.code + '): ' + str(error)) from error
        timeout_seconds = delegation.get('timeoutSeconds', 120)
        if not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= 3600:
            raise Rejected('INVALID_REQUEST', 'Delegation timeoutSeconds out of range')
        request_sha = self.c.hash({'peers': requested, 'brief': brief, 'parentRunId': parent_run_id})
        dispatch_dir = relative_path(store.root, 'peer-dispatch/' + sequence_id)
        record = {'parentRunId': parent_run_id, 'sequence': sequence_id, 'ordinal': ordinal, 'agent': agent_resource['id'], 'peers': requested, 'brief': brief, 'requestSha256': request_sha, 'rigor': (lock.get('execution') or {}).get('rigor', 'balanced'), 'permissions': permission_report['effective'], 'permissionsReport': permission_report, 'at': now(), 'timeoutSeconds': timeout_seconds}
        if embedded_scope:
            record['embeddedParent'] = {'kind': parent_kind, 'id': parent_ident}
            try:
                _repo_root = Path(self.config['toolRoot']).resolve().parent
                record['parentAgentsRoot'] = (parent_root / 'agents').resolve().relative_to(_repo_root).as_posix()
            except ValueError:
                pass
        try:
            module = load_module(self.config['peerDispatcherModule'], 'peer_dispatcher')
            options = {'callsLog': str(dispatch_dir / 'calls.log'), 'scenario': self.config.get('peerDispatcherScenario', 'success')}
            if getattr(self.config, '_source_file', None):
                options['configPath'] = self.config._source_file
            dispatcher = module.create(options)
        except Rejected:
            raise
        except Exception as error:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Declared peer dispatcher cannot be loaded: ' + repr(error))
        dispatch_dir.mkdir(parents=True, exist_ok=False)
        write_bytes(dispatch_dir / 'request.json', self.c.canonical(record) + b'\n', exclusive=True)
        outcome = dispatcher.dispatch(record)
        children = outcome.get('children', [])
        (seen_ids, seen_peers) = (set(), set())
        for child in children:
            if child.get('childRunId') in seen_ids:
                raise Rejected('UNAUTHORIZED', 'Dispatcher returned a duplicate child run id: ' + str(child.get('childRunId')))
            seen_ids.add(child.get('childRunId'))
            if (child.get('peerId'), child.get('peerVersion')) not in {(p['id'], p.get('version')) for p in requested}:
                raise Rejected('UNAUTHORIZED', 'Dispatcher returned an unrequested peer: ' + repr(child.get('peerId')))
            if child.get('requestSha256') != request_sha:
                raise Rejected('HASH_MISMATCH', 'Child request hash mismatch for ' + str(child.get('peerId')))
            if child.get('status') not in {'completed', 'failed', 'timeout', 'rejected'}:
                raise Rejected('INVALID_REQUEST', 'Unknown child status: ' + repr(child.get('status')))
            if child['status'] == 'completed' and (not isinstance(child.get('resultSha256'), str)):
                raise Rejected('INVALID_REQUEST', 'Completed child lacks a result hash')
        results = {'children': children, 'status': outcome.get('status', 'completed'), 'dispatcherVersion': outcome.get('dispatcherVersion'), 'requestSha256': request_sha}
        results_sha = self.c.hash(results)
        response = {'schema': 'ai-peer-dispatch/v1', 'sequence': sequence_id, 'ordinal': ordinal, 'peer': [row['id'] for row in requested], 'results': results, 'resultsSha256': results_sha, 'permissions': permission_report, 'ok': True}
        write_bytes(dispatch_dir / 'results.json', self.c.canonical({'results': results, 'resultsSha256': results_sha}) + b'\n', exclusive=True)
        write_bytes(dispatch_dir / 'response.json', self.c.canonical(response) + b'\n', exclusive=True)
        return response

class _EngineExecutionMixin:

    def execute_claimed(self, run_id, tool=None, review=None):
        store = self.store(run_id)
        with store.lease(name='.executor.lock', recover=False) as fence:
            return self._execute_claimed(run_id, tool, review, executor_fence=fence)

    @staticmethod
    def pid_alive(pid):
        """Is this host pid still running? Read-only probe, never a kill.

        Windows has no signal 0: `os.kill(pid, 0)` there goes through TerminateProcess, so the
        probe must not use it. Answer None when the platform offers no safe probe at all, so a
        caller can never read "unknown" as "dead".
        """
        if pid is None:
            return None
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return None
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
        except OSError:
            return False

    def dispatch_alive(self, store, state):
        """Liveness of the dispatch this run is holding, from its own records."""
        pids = [m.get('pid') for m in state.get('managedProcesses') or []]
        for intent in self.unobserved_processes(store):
            record = relative_path(store.root, str(intent.get('controlRoot', '')) + '/process.json')
            if record.is_file():
                try:
                    pids.append(self.c.read(record).get('pid'))
                except (Rejected, ValueError, OSError):
                    pass
        pids = [x for x in pids if x]
        if not pids:
            return None
        return any((self.pid_alive(pid) for pid in pids))

    def unobserved_processes(self, store):
        parsed = store.read_events()
        observed = {ev['transactionId'] for ev in parsed if ev.get('type') == 'process-exited'}
        return [store.c.read(p) for p in sorted((store.root / 'process-intents').glob('*.json')) if 'exit-' + p.stem not in observed]

    def reconcile_processes(self, store):
        pending = self.unobserved_processes(store)
        if not pending:
            return
        try:
            fence = store.acquire_executor_lease()
        except Rejected:
            return
        try:
            before = store.read('state.json')
            if before['status'] in TERMINAL:
                return
            state = copy.deepcopy(before)
            ended = True
            for intent in pending:
                root = relative_path(store.root, intent['controlRoot'])
                write_bytes(root / 'cancel.flag', b'orphaned dispatch\n')
                result = store.c.read(root / 'result.json') if (root / 'result.json').exists() else {}
                ended = ended and result.get('processTreeEnded') is True
            if ended:
                state['managedProcesses'] = []
            state.update(status='stopped' if ended and state['stopRequested'] else 'blocked', outcome='unknown-outcome', error={'code': 'UNKNOWN_OUTCOME', 'message': 'Interrupted script dispatch; cancellation requested, no replay permitted', 'retryable': False})
            if state['status'] == 'stopped':
                state['activeAttempt'] = None
            if state == before:
                return
            event = event_for(self.c, store.read('run-lock.json'), state, before, 'recover-process-' + str(before['stateRevision']), 'stopped' if state['status'] == 'stopped' else 'unknown-outcome')
            store.commit(before, state, [event], executor_fence=fence)
            self.close_run_handoff(store, store.read('run-lock.json'), state)
        finally:
            store.release_executor_lease(fence)

    def _execute_claimed(self, run_id, tool=None, review=None, executor_fence=None):
        from sandbox import start_script, wait_script
        store = self.store(run_id)
        process = None
        with store.lease():
            before = store.read('state.json')
            lock = store.read('run-lock.json')
            self.verify(store, before, lock)
            active = before['activeAttempt']
            if not active or before['status'] not in {'running', 'waiting-for-input'} or before['stopRequested']:
                raise Rejected('UNAUTHORIZED', 'No script is claimed')
            plan = self.plan(store, lock)
            stage = next((s for s in plan['stages'] if s['id'] == active['stageId']))
            lock_stage = next((ls for ls in lock['execution']['stages'] if ls.get('id') == stage['id']), None)
            if lock_stage is not None:
                acl_obj = lock_stage.get('acl') if 'acl' in lock_stage else lock_stage.get('x-acl')
                if acl_obj is not None:
                    import acl_guard
                    try:
                        acl_guard.validate_lock_acl_record(acl_obj)
                    except acl_guard.AclDenyError as exc:
                        raise Rejected('UNAUTHORIZED', str(exc), retryable=False) from exc
            if active['action'] == 'software-call':
                if tool:
                    raise Rejected('UNAUTHORIZED', 'Figure tools require a claimed math FIGURES prompt')
                return self._execute_software(store, before, lock, plan, stage, active)
            label = tool or 'stage'
            if label not in {'stage', 'render-figure', 'record-visual-review'}:
                raise Rejected('UNAUTHORIZED', 'Unknown stage tool')
            process_relative = 'processes/' + active['stageId'] + '/' + label
            process_root = relative_path(store.root, process_relative)
            intent = 'process-intents/' + active['stageId'] + '-' + label + '.json'
            if (store.root / intent).exists():
                raise Rejected('UNKNOWN_OUTCOME', 'A dispatched script is never replayed')
            release = Path(plan['workflowRoot'])
            verifier = self.c.lint.Scanner(self.config['toolRoot'], self.config['agentRoot'])
            verifier.integrity(release, plan['manifest'], ('workflow', plan['manifest']['id'], str(plan['manifest'].get('version') or '')))
            if verifier.findings:
                raise Rejected('HASH_MISMATCH', 'Script release changed since prepare')
            arguments = stage.get('arguments', {})
            entry = stage.get('script') if active['attempt'] == 1 else stage.get('repairScript')
            argv = arguments.get('argv', [])
            if tool:
                raise Rejected('UNAUTHORIZED', 'Domain-specific hardcoded figure tools were removed (declare stage scripts generically)')
            if not entry:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'No locked script entry for this prompt')
            rung = next((r for r in self.config.get('scriptEnvironmentRungs') or [] if r.get('execPath') == lock['execution'].get('execPath')), None)
            if not rung:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'This run is pinned to execPath ' + str(lock['execution'].get('execPath')) + ', which the platform ladder does not currently offer (sealed script environment declared: ' + str(bool(self.config.get('environmentManifest'))) + '; the host rung needs consent carried by this run itself)')
            backend = rung['executionBackend']
            sealed_rung = bool(rung.get('requiresSealedEnvironment'))
            script_environment = rung.get('scriptEnvironment') or self.config['scriptEnvironment']
            if not Path(str(script_environment)).is_dir():
                raise Rejected('INVALID_REQUEST', 'The pinned script environment root does not exist: ' + str(script_environment) + ' (declared by scriptEnvironmentRungs[].scriptEnvironment for execPath=' + str(rung['execPath']) + '; executionBackend=' + str(backend) + ')')
            verification = None
            if sealed_rung:
                from environment_guard import verify_script
                if Path(str(backend)).is_file() and json.loads(Path(str(backend)).read_text(encoding='utf-8-sig')).get('kind') != 'wsl2':
                    raise Rejected('CAPABILITY_UNAVAILABLE', 'A sealed rung verifies its environment through a jail backend; this rung document declares kind=' + str(backend))
                environment = self.c.read(self.config['environmentManifest'])
                if not environment.get('files'):
                    raise Rejected('CAPABILITY_UNAVAILABLE', 'Actual script environment inventory is required')
                from sandbox import linux
                if linux(script_environment, backend) != environment['environment']:
                    raise Rejected('HASH_MISMATCH', 'Script interpreter root differs from pinned snapshot')
                if self.config.get('hostEnvironmentManifest'):
                    capabilities = self.c.read(self.config['capabilities'])
                    if capabilities.get('controllerSha256') != file_hash(Path(__file__).with_name('sandbox_linux.py')):
                        raise Rejected('CAPABILITY_UNAVAILABLE', 'Isolation controller differs from accepted implementation')
                verification = verify_script(self.config['environmentManifest'], backend, store_root=None if lock['execution'].get('rigor') == 'full' else store.root)
            store.write(intent, {'stageId': active['stageId'], 'attempt': active['attempt'], 'inputSha256': active['inputSha256'], 'boundary': 'dispatch-intent', 'entry': entry, 'argv': argv, 'controlRoot': process_relative, 'at': now(), 'execPath': rung['execPath'], 'rungBackend': str(backend), 'rungBackendSha256': file_hash(Path(str(backend))), 'scriptEnvironment': str(script_environment), 'environmentSealed': sealed_rung, 'environmentVerification': verification}, exclusive=True)
            if self.fault:
                self.fault('before-script-launch')
            seal_manifest = self.config['environmentManifest'] if sealed_rung else str(backend)
            process = start_script(release, entry, argv, store.root / 'work/project', Path(script_environment), process_root, arguments.get('timeoutSeconds', 30), gated=True, backend=backend, seal_manifest=seal_manifest, seal_digest=file_hash(Path(str(seal_manifest))))
            store.write('managed-script.json', {'root': process_relative})
            state = copy.deepcopy(before)
            state['status'] = 'running'
            state['managedProcesses'] = [{'pid': process.pid, 'startedAt': now(), 'identitySha256': file_hash(process_root / 'config.json')}]
            event = event_for(self.c, lock, state, before, 'process-' + active['stageId'] + '-' + label, 'stage-claimed')
            try:
                store.commit(before, state, [event], executor_fence=executor_fence)
                if self.fault:
                    self.fault('before-authorize-flag')
                write_bytes(process_root / 'authorize.flag', b'committed\n', exclusive=True)
            except BaseException:
                write_bytes(process_root / 'cancel.flag', b'commit failure\n')
                wait_script(process, process_root)
                raise
        try:
            result = wait_script(process, process_root)
        except Rejected:
            self.block_uncertain(run_id)
            raise
        with store.lease(wait_seconds=10):
            before = store.read('state.json')
            state = copy.deepcopy(before)
            state['managedProcesses'] = []
            state['status'] = 'waiting-for-input' if active['action'] == 'prompt' else 'running'
            events = [event_for(self.c, lock, state, before, 'exit-' + active['stageId'] + '-' + label, 'process-exited')]
            prior = copy.deepcopy(state)
            if state['stopRequested']:
                state.update(status='stopped', activeAttempt=None)
                events.append(event_for(self.c, lock, state, prior, 'exit-' + active['stageId'] + '-' + label, 'stopped'))
            elif result['reason'] == 'timeout' or result['exitCode'] != 0:
                state.update(status='failed', activeAttempt=None, error={'code': 'TIMEOUT' if result['reason'] == 'timeout' else 'EXECUTION_FAILED', 'message': 'Managed script ended without success', 'retryable': False})
                events.append(event_for(self.c, lock, state, prior, 'exit-' + active['stageId'] + '-' + label, 'failed'))
            store.commit(before, state, events, executor_fence=executor_fence)
            self.close_run_handoff(store, lock, state)
        return result

    def block_uncertain(self, run_id):
        """Explicit diagnosis never dispatches or replays uncertain side effects."""
        store = self.store(run_id)
        with store.lease():
            before = store.read('state.json')
            if before['status'] in TERMINAL:
                return before
            state = copy.deepcopy(before)
            state.update(status='blocked', outcome='unknown-outcome', error={'code': 'UNKNOWN_OUTCOME', 'message': 'Process side effects cannot be reconstructed; inspect and stop before a new run', 'retryable': False})
            event = event_for(self.c, store.read('run-lock.json'), state, before, 'diagnose-unknown', 'unknown-outcome')
            store.commit(before, state, [event])
            return state

class Engine(_EngineSoftwareMixin, _EngineViewsMixin, _EnginePrepareVerifyMixin, _EngineDispatchMixin, _EngineExecutionMixin):

    def __init__(self, config, fault=None):
        if not getattr(config, '_paths_resolved', False):
            from cli import _resolve_config_paths
            config = _resolve_config_paths(config)
        self.config = config
        self.runs = unlinked(config['runsRoot'])
        platform = unlinked(config['platformRoot'])
        self.runs.relative_to(platform)
        platform_name = self.config.get('platform')
        if not isinstance(platform_name, str) or not platform_name:
            platform_name = platform.name
        self.platform = platform_name
        self.c = Contracts(config['contracts'], config.get('scannerRelease'))
        self.fault = fault
        if config.get('capabilities') and Path(str(config['capabilities'])).is_file():
            try:
                declared = self.c.read(config['capabilities'])
            except Exception:
                declared = {}
            if (declared.get('checks') or {}).get('peerDispatch') and (not config.get('peerDispatcherModule')):
                raise Rejected('CAPABILITY_UNAVAILABLE', 'capabilities.checks.peerDispatch requires config.peerDispatcherModule')
            if 'permissions' in declared:
                from permissions import normalize as normalize_permissions
                normalize_permissions('platform', declared['permissions'])
        if config.get('hostEnvironmentManifest'):
            from environment_guard import verify_host
            verify_host(config['hostEnvironmentManifest'])
        _sealed = config.get('environmentManifest')
        if _sealed and (not Path(str(_sealed)).is_file()):
            raise Rejected('CAPABILITY_UNAVAILABLE', 'config.environmentManifest names a file that does not exist: ' + str(_sealed))

    def _select_rung(self, consent):
        """§3.2: the strongest rung this run may honestly take, decided once at prepare.

        A sealed-environment rung is unavailable to a platform that declared none, and the host
        rung is unavailable without this run's own consent. A rung whose backend document cannot
        be read is skipped rather than half-trusted.
        """
        sealed = bool(self.config.get('environmentManifest'))
        for rung in self.config.get('scriptEnvironmentRungs') or []:
            if rung.get('requiresSealedEnvironment') and (not sealed):
                continue
            if rung.get('execPath') == 'host-controlled' and (not consent):
                continue
            backend = rung.get('executionBackend')
            if not backend or not Path(str(backend)).is_file():
                continue
            return rung
        return None

    def store(self, run_id):
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,100}', run_id):
            raise Rejected('UNAUTHORIZED', 'Unsafe run id')
        run_dir = relative_path(self.runs, run_id)
        return PlatformStore(run_dir, self.c, self.runs, self.platform, unlinked(self.config['platformRoot']), self.fault)
