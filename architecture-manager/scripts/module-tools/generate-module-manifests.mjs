// Generates 78 independent module manifests for V2-P2/P3.
// Manifests are derived from src/app/module-registry.json plus explicit local
// import scanning; they are never hand-edited. No remote import is accepted.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { generateRegistry } from '../generate-module-registry.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');const OUTPUT_DIR = path.join(ROOT, 'src/app/module-manifests');
const SOURCE_EXTENSIONS = ['.mjs', '.js', '.jsx', '.cjs'];
const RESOLVE_EXTENSIONS = ['', '.mjs', '.js', '.jsx', '.cjs', '.json'];
const PROTECTED_REASON = {
  'entry-preload': 'generated preload is the IPC whitelist and context-isolation boundary',
  'mech-infrastructure': 'process, task and recovery ownership is a security core',
  'mech-transactions': 'transaction, audit and rollback semantics are a security core',
  'packaging-config': 'packaging, signing and seed boundaries are a release core'
};

const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');
const normalize = (file) => path.relative(ROOT, file).replaceAll('\\', '/');

function ownerIndex(registry) {
  const exact = new Map();
  const directories = [];
  for (const module of registry.modules) {
    for (const file of module.files || []) exact.set(file, module.id);
    const entry = module.entry;
    if (entry.endsWith('/') && fs.existsSync(path.join(ROOT, entry))) {
      directories.push({prefix: entry, id: module.id});
    } else if (fs.existsSync(path.join(ROOT, entry)) && fs.statSync(path.join(ROOT, entry)).isFile()) {
      exact.set(entry, module.id);
    }
  }
  directories.sort((a, b) => b.prefix.length - a.prefix.length);
  return {exact, directories};
}

function ownerOf(rel, index) {
  if (index.exact.has(rel)) return index.exact.get(rel);
  const dir = index.directories.find((entry) => rel.startsWith(entry.prefix));
  return dir?.id || null;
}

function resolveImport(fromFile, specifier) {
  if (!specifier.startsWith('.')) return null;
  const base = path.resolve(path.dirname(path.join(ROOT, fromFile)), specifier.split(/[?#]/)[0]);
  for (const suffix of RESOLVE_EXTENSIONS) {
    const candidate = base + suffix;
    if (!fs.existsSync(candidate)) continue;
    if (fs.statSync(candidate).isFile()) return normalize(candidate);
  }
  for (const suffix of ['.mjs', '.js', '.jsx', '.cjs', '.json']) {
    const candidate = path.join(base, 'index' + suffix);
    if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return normalize(candidate);
  }
  return null;
}

function importsIn(source) {
  const specs = [];
  // Only load-time imports form the activation DAG. Dynamic import() is a
  // runtime/lazy edge and must not be mistaken for a startup dependency.
  const pattern = /(?:import\s+(?:[^'"]+?from\s+)?|export\s+[^'"]+?from\s+|require\s*\(\s*)(['"])([^'"]+)\1/g;
  for (const match of source.matchAll(pattern)) specs.push(match[2]);
  return specs;
}

function filesForModule(module, index) {
  if (module.files?.length) return module.files;
  if (module.entry.endsWith('/')) {
    const prefix = module.entry;
    const out = [];
    const walk = (abs) => {
      if (!fs.existsSync(abs)) return;
      for (const entry of fs.readdirSync(abs, {withFileTypes: true}).sort((a, b) => a.name.localeCompare(b.name))) {
        const child = path.join(abs, entry.name);
        if (entry.isDirectory()) walk(child);
        else if (SOURCE_EXTENSIONS.includes(path.extname(entry.name))) out.push(normalize(child));
      }
    };
    walk(path.join(ROOT, prefix));
    return out;
  }
  return [];
}

export function collectImportEdges(registry) {
  const index = ownerIndex(registry);
  const edges = new Map(registry.modules.map((module) => [module.id, new Set()]));
  for (const module of registry.modules) {
    for (const file of filesForModule(module, index)) {
      if (!SOURCE_EXTENSIONS.includes(path.extname(file))) continue;
      const source = read(file);
      for (const specifier of importsIn(source)) {
        const target = resolveImport(file, specifier);
        if (!target) continue;
        const targetOwner = ownerOf(target, index);
        if (targetOwner && targetOwner !== module.id) edges.get(module.id).add(targetOwner);
      }
    }
  }
  // Views compose panels through view-definitions.json rather than direct imports.
  for (const view of registry.views) {
    const id = 'view-' + view.id;
    if (!edges.has(id)) continue;
    for (const panel of view.panels) if (edges.has(panel)) edges.get(id).add(panel);
  }
  return new Map([...edges].map(([id, set]) => [id, [...set].sort()]));
}

function contribution(model, phases) {
  const channels = model.channels || [];
  const queries = channels.filter((channel) => phases.get(channel) === 'query');
  const commands = channels.filter((channel) => phases.get(channel) !== 'query');
  if (queries.length + commands.length !== channels.length) throw Error('MANIFEST_CHANNEL_PHASE_MISSING:' + model.id);
  return {queries: queries.sort(), commands: commands.sort()};
}

function compositionRank(model) {
  if (model.kind === 'mechanism') {
    return { 'mech-core': 0, 'mech-infrastructure': 1, 'mech-transactions': 2, 'mech-app': 4 }[model.id] ?? 0;
  }
  return { domain: 3, panel: 5, view: 6, entry: 7, gate: 8, runtime: 0, external: 9 }[model.kind] ?? 9;
}

// A load-time DAG edge points from a higher composition rank to a lower one.
// Same-layer imports are runtime coupling, except explicit panel/gate composition
// within the same rank. This keeps the activation DAG acyclic without hiding the
// real cross-domain coupling.
export function classifyImportEdges(edges, registry) {
  const byId = new Map(registry.modules.map((model) => [model.id, model]));
  return new Map(registry.modules.map((model) => {
    const dependsOn = [];
    const runtimeCoupling = [];
    for (const targetId of edges.get(model.id) || []) {
      const target = byId.get(targetId);
      if (!target) {
        runtimeCoupling.push(targetId);
        continue;
      }
      const sameRankUi = ['panel', 'gate'].includes(model.kind) && model.kind === target.kind;
      if (compositionRank(target) < compositionRank(model) || sameRankUi) dependsOn.push(targetId);
      else runtimeCoupling.push(targetId);
    }
    return [model.id, {dependsOn: dependsOn.sort(), runtimeCoupling: runtimeCoupling.sort()}];
  }));
}

export function manifestForModule(model, edges, phases, nodeEngine) {
  const mode = model.kind === 'panel' || model.kind === 'view'
    ? 'lazy'
    : model.kind === 'external' ? 'external-adapter' : 'startup';
  const composeMode = mode === 'lazy' ? 'ui-lazy' : mode === 'external-adapter' ? 'external-adapter' : 'startup';
  const channels = [...(model.channels || [])].sort();
  const split = contribution(model, phases);
  return {
    schema: 'ai-manager-module-manifest/v1',
    id: model.id,
    kind: model.kind,
    entry: model.entry,
    files: [...(model.files || [])].sort(),
    exports: [...(model.exports || [])].sort(),
    engines: {node: nodeEngine},
    contributes: {
      queries: split.queries,
      commands: split.commands,
      ui: {
        panels: model.kind === 'panel' ? [model.id] : [],
        views: model.kind === 'view' ? [model.id.slice('view-'.length)] : []
      },
      gates: model.kind === 'gate' ? [model.id] : [],
      external: model.kind === 'external' ? [model.entry] : []
    },
    activation: {mode, autoEnable: true},
    composeMode,
    permissions: {read: split.queries, write: split.commands, channels},
    dependsOn: [...(edges.get(model.id)?.dependsOn || [])].sort(),
    runtimeCoupling: [...(edges.get(model.id)?.runtimeCoupling || [])].sort(),
    replacement: {
      replaceable: model.replaceable,
      contract: model.replacementContract,
      options: {
        selfWritten: model.replacementOptions.selfWritten,
        softwareIntegration: model.replacementOptions.softwareIntegration
      }
    },
    contractVersion: 'ai-manager-module-contract/v2',
    lifecycle: {activate: true, deactivate: true, health: Boolean(model.healthCheck), dispose: true},
    dataOwnership: model.kind === 'external' ? 'external' : model.kind === 'panel' || model.kind === 'view' ? 'none' : 'workspace',
    failureMode: model.replaceable ? 'fallback' : 'refuse',
    adapterSlot: model.replaceable,
    runtimeSeam: !model.replaceable ? 'protected' : model.kind === 'panel' || model.kind === 'view' ? 'ui-loader' : model.kind === 'gate' ? 'gate-script' : model.kind === 'external' ? 'external' : model.kind === 'runtime' ? 'runtime' : 'composition',
    protectedReason: PROTECTED_REASON[model.id] || null,
    contractTest: model.healthCheck ?? null,
    healthCheck: model.healthCheck ?? null,
    matrixRef: model.matrixRef,
    impactScope: model.impactScope
  };
}

export function generateManifests(registry = generateRegistry()) {
  const nodeEngine = JSON.parse(read('package.json')).engines.node;
  const phases = new Map(Object.values(JSON.parse(read('src/core/operations.json')).operations).map((op) => [op.channel, op.phase]));
  const edges = classifyImportEdges(collectImportEdges(registry), registry);
  return registry.modules
    .map((model) => manifestForModule(model, edges, phases, nodeEngine))
    .sort((a, b) => a.id.localeCompare(b.id));
}

export function serializeManifest(manifest) {
  return JSON.stringify(manifest, null, 2) + '\n';
}

export function deriveCounts(manifests) {
  return {
    moduleCount: manifests.length,
    domainCount: manifests.filter((manifest) => manifest.kind === 'domain').length,
    panelCount: manifests.filter((manifest) => manifest.kind === 'panel').length,
    viewCount: manifests.filter((manifest) => manifest.kind === 'view').length,
    channelCount: new Set(manifests.flatMap((manifest) => manifest.permissions.channels)).size
  };
}

export function checkDependencyGraph(manifests) {
  const byId = new Map(manifests.map((manifest) => [manifest.id, manifest]));
  const missing = [];
  const boundaryViolations = [];
  let edges = 0;
  let runtimeEdges = 0;
  const checkTarget = (manifest, dependency, field) => {
    const target = byId.get(dependency);
    if (!target) {
      missing.push({from: manifest.id, to: dependency, field});
      return;
    }
    if (target.kind === 'external' && manifest.kind !== 'external') {
      boundaryViolations.push({from: manifest.id, to: dependency, field, reason: 'internal module depends on external surface'});
    }
  };
  for (const manifest of manifests) {
    for (const dependency of manifest.dependsOn) {
      edges += 1;
      checkTarget(manifest, dependency, 'dependsOn');
    }
    for (const dependency of manifest.runtimeCoupling) {
      runtimeEdges += 1;
      checkTarget(manifest, dependency, 'runtimeCoupling');
    }
  }
  const cycles = [];
  const state = new Map();
  const stack = [];
  const visit = (id) => {
    state.set(id, 1);
    stack.push(id);
    for (const dependency of byId.get(id)?.dependsOn || []) {
      if (!byId.has(dependency)) continue;
      const status = state.get(dependency) || 0;
      if (status === 1) cycles.push([...stack.slice(stack.indexOf(dependency)), dependency]);
      else if (status === 0) visit(dependency);
    }
    stack.pop();
    state.set(id, 2);
  };
  for (const manifest of manifests) if (!state.get(manifest.id)) visit(manifest.id);
  // Strongly connected components of the combined code-coupling graph are
  // reported as known coupling units; they never masquerade as a load-time DAG.
  const combined = new Map(manifests.map((manifest) => [manifest.id, [...new Set([...manifest.dependsOn, ...manifest.runtimeCoupling])]]));
  let index = 0;
  const indexes = new Map();
  const low = new Map();
  const onStack = new Set();
  const sccStack = [];
  const components = [];
  const strongConnect = (id) => {
    indexes.set(id, index);
    low.set(id, index);
    index += 1;
    sccStack.push(id);
    onStack.add(id);
    for (const dependency of combined.get(id) || []) {
      if (!combined.has(dependency)) continue;
      if (!indexes.has(dependency)) {
        strongConnect(dependency);
        low.set(id, Math.min(low.get(id), low.get(dependency)));
      } else if (onStack.has(dependency)) {
        low.set(id, Math.min(low.get(id), indexes.get(dependency)));
      }
    }
    if (low.get(id) !== indexes.get(id)) return;
    const component = [];
    while (sccStack.length) {
      const member = sccStack.pop();
      onStack.delete(member);
      component.push(member);
      if (member === id) break;
    }
    if (component.length > 1) components.push(component.sort());
  };
  for (const manifest of manifests) if (!indexes.has(manifest.id)) strongConnect(manifest.id);
  return {
    ok: missing.length === 0 && cycles.length === 0 && boundaryViolations.length === 0,
    edges,
    runtimeEdges,
    missing,
    cycles,
    boundaryViolations,
    runtimeCouplingScc: components.sort((a, b) => a[0].localeCompare(b[0]))
  };
}

export function checkManifestFreshness(manifests) {
  const files = fs.readdirSync(OUTPUT_DIR).filter((name) => name.endsWith('.json')).sort();
  const expected = manifests.map((manifest) => manifest.id + '.json').sort();
  const problems = [];
  if (JSON.stringify(files) !== JSON.stringify(expected)) problems.push({type: 'set-drift', files, expected});
  for (const manifest of manifests) {
    const file = path.join(OUTPUT_DIR, manifest.id + '.json');
    if (!fs.existsSync(file)) {
      problems.push({type: 'missing', id: manifest.id});
      continue;
    }
    const actual = fs.readFileSync(file, 'utf8');
    if (actual !== serializeManifest(manifest)) problems.push({type: 'content-drift', id: manifest.id});
  }
  const digest = createHash('sha256')
    .update(manifests.slice().sort((a, b) => a.id.localeCompare(b.id)).map(serializeManifest).join(''))
    .digest('hex');
  return {ok: problems.length === 0, files: files.length, expected: expected.length, digest, problems};
}

export function detachmentClosure(manifests, disabledIds) {
  const byId = new Map(manifests.map((manifest) => [manifest.id, manifest]));
  const requested = [...new Set(disabledIds)];
  const protectedViolations = requested.filter((id) => !byId.get(id)?.replacement?.replaceable);
  const reverse = new Map(manifests.map((manifest) => [manifest.id, []]));
  for (const manifest of manifests) {
    for (const target of new Set([...manifest.dependsOn, ...manifest.runtimeCoupling])) {
      if (!reverse.has(target)) continue;
      reverse.get(target).push(manifest.id);
    }
  }
  const required = new Set(requested);
  const queue = [...requested];
  while (queue.length) {
    const id = queue.shift();
    for (const dependent of reverse.get(id) || []) {
      if (required.has(dependent)) continue;
      required.add(dependent);
      queue.push(dependent);
    }
  }
  return {
    requested,
    required: [...required].sort(),
    protectedViolations,
    allowed: protectedViolations.length === 0
  };
}

function main() {
  const manifests = generateManifests();
  const graph = checkDependencyGraph(manifests);
  if (!graph.ok) throw Error('MODULE_DEPENDENCY_GRAPH_INVALID:' + JSON.stringify(graph));
  const reports = {
    counts: deriveCounts(manifests),
    graph
  };
  if (process.argv.includes('--check')) {
    const freshness = checkManifestFreshness(manifests);
    if (!freshness.ok) throw Error('MODULE_MANIFEST_DRIFT:' + JSON.stringify(freshness.problems));
    console.log('module manifests fresh:', manifests.length, 'modules /', graph.edges, 'edges /', graph.runtimeEdges, 'runtime couplings /', reports.counts.channelCount, 'channels /', graph.runtimeCouplingScc.length, 'coupling SCCs / digest', freshness.digest);
    return;
  }
  fs.mkdirSync(OUTPUT_DIR, {recursive: true});
  for (const manifest of manifests) fs.writeFileSync(path.join(OUTPUT_DIR, manifest.id + '.json'), serializeManifest(manifest));
  console.log('module manifests written:', manifests.length, 'modules /', graph.edges, 'edges /', graph.runtimeEdges, 'runtime couplings /', reports.counts.channelCount, 'channels /', graph.runtimeCouplingScc.length, 'coupling SCCs');}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) main();
