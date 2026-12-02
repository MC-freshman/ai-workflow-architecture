// P10 seam criteria: every replaceable module has a declared adapter slot/seam.
// "Seam-ready" is not "behaviorally replaced": default overrides stay empty and
// a replacement id without an adapter must fail closed for all 74 modules.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import registry from '../src/app/module-registry.json' with { type: 'json' };
import contracts from '../src/app/module-contracts.json' with { type: 'json' };
import operations from '../src/app/operations.json' with { type: 'json' };
import { buildRoutes, createModuleDispatcher } from '../src/app/module-dispatcher.mjs';
import { createCompositionRoot } from '../src/app/composition-root.mjs';
import { generateManifests } from '../scripts/module-tools/generate-module-manifests.mjs';

const manifests = generateManifests();
const replaceable = contracts.modules.filter((module) => module.replaceable);
const protectedIds = ['entry-preload', 'mech-infrastructure', 'mech-transactions', 'packaging-config'];

test('all 74 replaceable modules declare an adapter slot and a concrete runtime seam', () => {
  assert.equal(replaceable.length, 74);
  for (const module of replaceable) {
    assert.equal(module.adapterSlot, true, module.id);
    assert.ok(['composition', 'ui-loader', 'gate-script', 'external', 'runtime'].includes(module.runtimeSeam), module.id + ': ' + module.runtimeSeam);
  }
  for (const id of protectedIds) {
    const row = contracts.modules.find((module) => module.id === id);
    assert.equal(row.adapterSlot, false, id);
    assert.equal(row.runtimeSeam, 'protected', id);
  }
});

test('every declared operation channel has a module route and remains baseline when no override exists', () => {
  const routes = buildRoutes({ operations: operations.operations, modules: registry.modules });
  assert.ok(Object.keys(routes).length > 0);
  for (const [method, moduleId] of Object.entries(routes)) {
    assert.ok(registry.modules.some((module) => module.id === moduleId), method);
    const dispatcher = createModuleDispatcher({ modules: registry.modules, adapters: {}, routes });
    assert.equal(dispatcher.resolve(method), null, method);
  }
});

test('all 74 missing replacement adapters fail closed', () => {
  const modules = registry.modules.map((module) => replaceable.some((row) => row.id === module.id)
    ? { ...module, replacement: 'missing-alt' }
    : { ...module, replacement: null });
  const plan = createCompositionRoot({ modules, manifests }).plan();
  assert.equal(plan.ok, false);
  const missing = plan.errors.filter((error) => error.code === 'REPLACEMENT_ADAPTER_MISSING');
  assert.equal(missing.length, 74);
  assert.deepEqual(new Set(missing.map((error) => error.id)).size, 74);
});
