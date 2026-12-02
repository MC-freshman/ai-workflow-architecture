// P7 minimal production route: one read-only operation uses a real adapter when
// an override names it; the default remains the baseline API. Protected cores are
// still refused by the real composition root.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import registry from '../src/app/module-registry.json' with { type: 'json' };
import { productionAdapters } from '../src/app/production-adapters.mjs';
import { createModuleDispatcher } from '../src/app/module-dispatcher.mjs';
import { readRegistryBaseline } from '../src/domains/intake/releases.mjs';
import { createCompositionRoot } from '../src/app/composition-root.mjs';
import { generateManifests } from '../scripts/module-tools/generate-module-manifests.mjs';

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-module-dispatch-'));
after(() => fs.rmSync(root, { recursive: true, force: true }));
for (const repo of ['tool', 'agent']) fs.mkdirSync(path.join(root, repo), { recursive: true });
fs.writeFileSync(path.join(root, 'tool', 'registry.json'), JSON.stringify({ schema: 'ai-tool-registry/v2', version: 1, workflows: [] }), 'utf8');
fs.writeFileSync(path.join(root, 'agent', 'registry.json'), JSON.stringify({ schema: 'ai-agent-registry/v2', version: 1, agents: [] }), 'utf8');

function modulesWith(resourcesReplacement) {
  return registry.modules.map((module) => module.id === 'domain-resources'
    ? { ...module, replacement: resourcesReplacement }
    : { ...module, replacement: null });
}

test('one read-only domain routes through a real adapter and matches baseline', async () => {
  const dispatcher = createModuleDispatcher({ modules: modulesWith('domain-resources-alt'), adapters: productionAdapters });
  const route = dispatcher.resolve('readRegistryBaseline');
  assert.equal(typeof route, 'function');
  const baseline = readRegistryBaseline(root, 'workflow');
  const routed = await route(root, 'workflow');
  assert.deepEqual(routed, baseline);
});

test('default override keeps the baseline path', () => {
  const dispatcher = createModuleDispatcher({ modules: modulesWith(null), adapters: productionAdapters });
  assert.equal(dispatcher.resolve('readRegistryBaseline'), null);
  assert.equal(dispatcher.resolve('scanWorkspace'), null);
});

test('detached modules and missing adapters fail closed', () => {
  const detached = createModuleDispatcher({ modules: modulesWith('domain-resources-alt').map((m) => m.id === 'domain-resources' ? { ...m, enabled: false } : m), adapters: productionAdapters });
  assert.throws(() => detached.resolve('readRegistryBaseline'), (error) => error.code === 'MODULE_DETACHED');
  const missing = createModuleDispatcher({ modules: modulesWith('not-registered'), adapters: productionAdapters });
  assert.throws(() => missing.resolve('readRegistryBaseline'), (error) => error.code === 'ADAPTER_MISSING');
});

test('real protected cores refuse replacement and detachment through composition', () => {
  const manifests = generateManifests();
  for (const id of ['entry-preload', 'mech-infrastructure', 'mech-transactions', 'packaging-config']) {
    const replacedModules = registry.modules.map((module) => module.id === id ? { ...module, replacement: 'protected-alt' } : { ...module, replacement: null });
    const replaced = createCompositionRoot({ modules: replacedModules, manifests, adapters: { 'protected-alt': { activate: () => {}, health: () => ({ ok: true }), dispose: () => {} } } });
    assert.deepEqual(replaced.plan().errors.map((error) => error.code), ['PROTECTED_CORE_REPLACED'], id);
    const detachedModules = registry.modules.map((module) => module.id === id ? { ...module, enabled: false } : module);
    const detached = createCompositionRoot({ modules: detachedModules, manifests });
    assert.deepEqual(detached.plan().errors.map((error) => error.code), ['PROTECTED_CORE_DETACHED'], id);
  }
});
