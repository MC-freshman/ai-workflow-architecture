// V3 real pilot: 1 domain + 1 UI + 1 write adapter through the composition root.
// This does not flip production overrides; it proves the adapters, activation, health,
// read equivalence, write/rollback and missing-adapter fail-closed path on real paths.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
import { loadRuntimeComposition, createCompositionRoot } from '../src/app/composition-root.mjs';
import { createPilotAdapters } from '../src/app/pilot-adapters.mjs';
import { summarizeRunLock } from '../src/domains/runs/runs.mjs';

const replacement = {
  'domain-runs': 'runs-alt-read',
  'panel-runs': 'panel-runs-alt',
  'domain-git': 'git-alt-write'
};
const workspaceRoot = 'E:/ai';
const lockPath = path.join(workspaceRoot, 'doubao', 'runtime', 'runs', 'v7-manual-20261115-2', 'run-lock.json');
const evidencePath = path.join(workspaceRoot, 'qoder-cn', 'runtime', 'maintenance', '20261113-v-round', 'execution-v2', 'CLOSURE', 'PHASE5', 'v3-pilot.json');
const writeRoot = path.join(os.tmpdir(), 'architecture-manager-v3-pilot-' + Date.now());

function modulesWith(replacements) {
  const loaded = loadRuntimeComposition({ sourceRoot: path.resolve('src') });
  const scope = loaded;
  // loadRuntimeComposition closes over the registry; rebuild from the same files for an explicit scope.
  const registry = JSON.parse(fs.readFileSync('src/app/module-registry.json', 'utf8'));
  const manifests = fs.readdirSync('src/app/module-manifests')
    .filter((name) => name.endsWith('.json')).sort()
    .map((name) => JSON.parse(fs.readFileSync(path.join('src/app/module-manifests', name), 'utf8')));
  return { modules: registry.modules.map((module) => ({ ...module, replacement: replacements[module.id] ?? null })), manifests, base: scope };
}

const { modules, manifests } = modulesWith(replacement);
const pilot = createPilotAdapters({ runLockPath: lockPath, writeRoot });
const root = createCompositionRoot({ modules, manifests, adapters: pilot.adapters });
const plan = root.plan();
assert.equal(plan.ok, true, JSON.stringify(plan.errors));
const activated = await root.activate();
const health = await root.health();
const readEquivalent = assert.deepEqual(
  pilot.adapters['runs-alt-read'].read(),
  summarizeRunLock(JSON.parse(fs.readFileSync(lockPath, 'utf8')))
);
void readEquivalent;
const writeProbe = pilot.adapters['git-alt-write'].probe();
assert.equal(writeProbe.ok, true, JSON.stringify(writeProbe));
const disposed = await root.dispose();

const missingModules = modulesWith({ ...replacement, 'domain-runs': 'v3-missing-adapter' }).modules;
const missingRoot = createCompositionRoot({ modules: missingModules, manifests, adapters: pilot.adapters });
const missingPlan = missingRoot.plan();
const missingAdapterFault = {
  ok: missingPlan.ok === false && missingPlan.errors.some((error) => error.code === 'REPLACEMENT_ADAPTER_MISSING' && error.id === 'domain-runs'),
  errors: missingPlan.errors
};

const evidence = {
  schema: 'architecture-manager-v3-pilot/v1',
  ok: plan.ok && health.ok && writeProbe.ok && disposed.ok && missingAdapterFault.ok,
  generatedAt: new Date().toISOString(),
  workspaceRoot,
  lockPath,
  writeRoot,
  pilotModules: Object.keys(replacement),
  adapters: replacement,
  plan: { ok: plan.ok, errors: plan.errors, activeCount: activated.filter((row) => row.status === 'active').length },
  health,
  readEquivalence: true,
  writeProbe,
  missingAdapterFault,
  disposed,
  productionOverrides: JSON.parse(fs.readFileSync('src/app/module-overrides.json', 'utf8')),
  realReplacementCount: 0,
  note: 'Pilot adapters are explicit composition inputs; production application.mjs does not activate them and module-overrides.json remains empty.'
};
fs.mkdirSync(path.dirname(evidencePath), { recursive: true });
fs.writeFileSync(evidencePath, JSON.stringify(evidence, null, 2) + '\n', 'utf8');
console.log(JSON.stringify({ ok: evidence.ok, evidencePath, health: health.ok, writeProbe, missingAdapterFault, activeCount: evidence.plan.activeCount }, null, 2));
if (!evidence.ok) process.exitCode = 2;
