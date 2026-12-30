# -*- coding: utf-8 -*-

"""Phase 1 serial prepare/next/submit/status/stop implementation; 3.0 adds the software-call action."""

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
