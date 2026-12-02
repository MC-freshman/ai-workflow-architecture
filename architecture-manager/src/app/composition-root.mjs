// V3 composition root. It never imports module implementations directly: every target is
// resolved through a local adapter map, so detached/replaced modules fail closed and the
// default registry remains byte-for-byte authoritative for enable/replacement state.
import fs from 'node:fs';
import path from 'node:path';
const RANK = {
  'mech-core': 0,
  'mech-infrastructure': 1,
  'mech-transactions': 2,
  domain: 3,
  'mech-app': 4,
  panel: 5,
  view: 6,
  entry: 7,
  gate: 8,
  runtime: 1,
  external: 9
};

function rankOf(manifest) {
  if (manifest.kind === 'mechanism') return RANK[manifest.id] ?? 0;
  return RANK[manifest.kind] ?? 9;
}

function baselineAdapter() {
  return {
    activate: () => {},
    deactivate: () => {},
    health: () => ({ ok: true, code: 'baseline' }),
    dispose: () => {}
  };
}

export function classifyComposeModes(manifests) {
  const modes = { startup: [], 'ui-lazy': [], 'external-adapter': [] };
  for (const manifest of manifests) {
    if (!modes[manifest.composeMode]) throw Error('COMPOSE_MODE_UNKNOWN:' + manifest.id + ':' + manifest.composeMode);
    modes[manifest.composeMode].push(manifest.id);
  }
  for (const key of Object.keys(modes)) modes[key].sort();
  return modes;
}

function closureOf(manifests, seeds) {
  const reverse = new Map(manifests.map((manifest) => [manifest.id, []]));
  for (const manifest of manifests) {
    for (const target of new Set([...manifest.dependsOn, ...manifest.runtimeCoupling])) {
      if (reverse.has(target)) reverse.get(target).push(manifest.id);
    }
  }
  const closure = new Set(seeds);
  const queue = [...seeds];
  while (queue.length) {
    const id = queue.shift();
    for (const dependent of reverse.get(id) || []) {
      if (closure.has(dependent)) continue;
      closure.add(dependent);
      queue.push(dependent);
    }
  }
  return closure;
}

function topologicalOrder(manifests) {
  const byId = new Map(manifests.map((manifest) => [manifest.id, manifest]));
  const indegree = new Map(manifests.map((manifest) => [manifest.id, 0]));
  const dependents = new Map(manifests.map((manifest) => [manifest.id, []]));
  for (const manifest of manifests) {
    for (const target of manifest.dependsOn) {
      if (!byId.has(target)) continue;
      indegree.set(manifest.id, indegree.get(manifest.id) + 1);
      dependents.get(target).push(manifest.id);
    }
  }
  const ready = manifests.filter((manifest) => indegree.get(manifest.id) === 0).map((manifest) => manifest.id);
  const order = [];
  while (ready.length) {
    ready.sort((a, b) => rankOf(byId.get(a)) - rankOf(byId.get(b)) || a.localeCompare(b));
    const id = ready.shift();
    order.push(id);
    for (const dependent of dependents.get(id) || []) {
      indegree.set(dependent, indegree.get(dependent) - 1);
      if (indegree.get(dependent) === 0) ready.push(dependent);
    }
  }
  if (order.length !== manifests.length) throw Error('COMPOSITION_DAG_CYCLE');
  return order;
}

export function loadRuntimeComposition({sourceRoot, adapters = {}}) {
  const appRoot = path.resolve(sourceRoot, 'app');
  const registry = JSON.parse(fs.readFileSync(path.join(appRoot, 'module-registry.json'), 'utf8'));
  const manifestRoot = path.join(appRoot, 'module-manifests');
  const manifests = fs.readdirSync(manifestRoot)
    .filter((name) => name.endsWith('.json'))
    .sort()
    .map((name) => JSON.parse(fs.readFileSync(path.join(manifestRoot, name), 'utf8')));
  return createCompositionRoot({modules: registry.modules, manifests, adapters});
}

export function createCompositionRoot({ modules, manifests, adapters = {} }) {  const moduleById = new Map(modules.map((module) => [module.id, module]));
  const manifestById = new Map(manifests.map((manifest) => [manifest.id, manifest]));
  const errors = [];
  const state = new Map();
  const activeOrder = [];

  for (const module of modules) {
    if (!manifestById.has(module.id)) errors.push({code: 'MANIFEST_MISSING', id: module.id});
  }
  for (const manifest of manifests) {
    if (!moduleById.has(manifest.id)) errors.push({code: 'REGISTRY_MODULE_MISSING', id: manifest.id});
    for (const target of [...manifest.dependsOn, ...manifest.runtimeCoupling]) {
      if (!manifestById.has(target)) errors.push({code: 'DEPENDENCY_MISSING', id: manifest.id, target});
    }
    if (!manifest.replacement.replaceable) {
      const module = moduleById.get(manifest.id);
      if (module?.enabled === false) errors.push({code: 'PROTECTED_CORE_DETACHED', id: manifest.id});
      if (module?.replacement) errors.push({code: 'PROTECTED_CORE_REPLACED', id: manifest.id, target: module.replacement});
    }
  }

  const explicitDisabled = modules.filter((module) => module.enabled === false).map((module) => module.id);
  const blockedClosure = closureOf(manifests, explicitDisabled);
  const blocked = new Set([...blockedClosure].filter((id) => !explicitDisabled.includes(id)));

  let order;
  try {
    order = topologicalOrder(manifests.filter((manifest) => !blockedClosure.has(manifest.id)));
  } catch (error) {
    errors.push({code: 'DAG_CYCLE', detail: String(error.message || error)});
    order = [];
  }

  for (const module of modules) {
    if (!module.replacement || !adapters[module.replacement]) {
      if (!module.replacement) continue;
      const manifest = manifestById.get(module.id);
      if (manifest && !manifest.replacement.replaceable) continue;
      errors.push({code: 'REPLACEMENT_ADAPTER_MISSING', id: module.id, target: module.replacement});
    }
  }

  const statuses = new Map();
  for (const module of modules) {
    const manifest = manifestById.get(module.id);
    const target = module.replacement || module.id;
    const base = {id: module.id, kind: manifest?.kind || 'unknown', mode: manifest?.composeMode || 'startup', target};
    if (module.enabled === false) statuses.set(module.id, {...base, status: 'disabled', reason: 'registry-disabled'});
    else if (blocked.has(module.id)) {
      const blockedBy = [...explicitDisabled].sort().find((id) => closureOf(manifests, [id]).has(module.id)) || explicitDisabled[0];
      statuses.set(module.id, {...base, status: 'blocked', reason: 'dependency-disabled:' + blockedBy});
    } else statuses.set(module.id, {...base, status: 'planned'});
  }

  const plan = () => ({ok: errors.length === 0, errors, order: [...order], statuses: [...statuses.values()]});
  const snapshot = () => [...statuses.values()];
  const adapterFor = (id) => {
    const module = moduleById.get(id);
    const target = module.replacement || module.id;
    const adapter = adapters[target] || (module.replacement ? null : baselineAdapter());
    if (!adapter) throw Error('ADAPTER_MISSING:' + target);
    return {...baselineAdapter(), ...adapter};
  };

  async function activate() {
    const current = plan();
    if (!current.ok) throw Error('COMPOSITION_INVALID:' + JSON.stringify(errors));
    for (const id of order) {
      const module = moduleById.get(id);
      const target = module.replacement || module.id;
      try {
        await adapterFor(id).activate({id, target, module, manifest: manifestById.get(id)});
        statuses.set(id, {...statuses.get(id), status: 'active'});
        activeOrder.push(id);
      } catch (error) {
        statuses.set(id, {...statuses.get(id), status: 'failed', code: 'ACTIVATE_FAILED', detail: String(error.message || error)});
        throw error;
      }
    }
    return snapshot();
  }

  async function deactivate(id) {
    const entry = statuses.get(id);
    if (!entry || entry.status !== 'active') return false;
    await adapterFor(id).deactivate({id, target: entry.target});
    statuses.set(id, {...entry, status: 'deactivated'});
    return true;
  }

  async function health() {
    const results = [];
    for (const id of activeOrder) {
      const entry = statuses.get(id);
      if (!entry || entry.status !== 'active') continue;
      try {
        const result = await adapterFor(id).health({id, target: entry.target});
        results.push({id, target: entry.target, ...result});
      } catch (error) {
        results.push({id, target: entry.target, ok: false, code: 'HEALTH_THREW', detail: String(error.message || error)});
      }
    }
    return {ok: results.every((item) => item.ok === true), results};
    }

  async function dispose() {
    const errorsDuringDispose = [];
    for (const id of [...activeOrder].reverse()) {
      const entry = statuses.get(id);
      if (!entry) continue;
      try {
        await adapterFor(id).dispose({id, target: entry.target});
        statuses.set(id, {...entry, status: 'disposed'});
      } catch (error) {
        errorsDuringDispose.push({id, code: 'DISPOSE_FAILED', detail: String(error.message || error)});
        statuses.set(id, {...entry, status: 'dispose-failed'});
      }
    }
    activeOrder.length = 0;
    return {ok: errorsDuringDispose.length === 0, errors: errorsDuringDispose};
  }

  return {plan, activate, deactivate, health, dispose, snapshot, classify: () => classifyComposeModes(manifests)};
}
