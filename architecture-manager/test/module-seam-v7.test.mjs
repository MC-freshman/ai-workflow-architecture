// P10 seam criteria: every replaceable module has a declared adapter slot/seam.
// "Seam-ready" is not "behaviorally replaced": default overrides stay empty and
// a replacement id without an adapter must fail closed for every replaceable module.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import registry from '../src/app/module-registry.json' with { type: 'json' };
import contracts from '../src/app/module-contracts.json' with { type: 'json' };
import operations from '../src/core/operations.json' with { type: 'json' };
import { buildRoutes, createModuleDispatcher } from '../src/app/module-dispatcher.mjs';
import { createCompositionRoot } from '../src/app/composition-root.mjs';
import { generateManifests } from '../scripts/module-tools/generate-module-manifests.mjs';

const manifests = generateManifests();
const replaceable = contracts.modules.filter((module) => module.replaceable);
const registryReplaceable = registry.modules.filter((module) => module.replaceable === true);
const protectedIds = ['entry-preload', 'mech-infrastructure', 'mech-transactions', 'packaging-config'];

test('all replaceable modules declare an adapter slot and a concrete runtime seam', () => {
  assert.ok(registryReplaceable.length > 0, 'registry must declare replaceable modules');
  assert.equal(replaceable.length, registryReplaceable.length);
  for (const module of replaceable) {
    assert.equal(module.adapterSlot, true, module.id);
    assert.ok(['composition', 'ui-loader', 'gate-script', 'external', 'runtime'].includes(module.runtimeSeam), module.id + ': ' + module.runtimeSeam);
  }
  assert.deepEqual(protectedIds.slice().sort(), contracts.modules.filter((module) => !module.replaceable).map((module) => module.id).sort());
  assert.deepEqual(protectedIds.slice().sort(), registry.modules.filter((module) => module.replaceable !== true).map((module) => module.id).sort());
  for (const id of protectedIds) {
    const row = contracts.modules.find((module) => module.id === id);
    assert.equal(row.adapterSlot, false, id);
    assert.equal(row.runtimeSeam, 'protected', id);
  }
});

test('every declared operation channel has a module route and remains baseline when no override exists', () => {
  const routes = buildRoutes({ operations: operations.operations, modules: registry.modules });
  assert.ok(Object.keys(routes).length > 0);
  assert.equal(Object.keys(routes).length, Object.keys(operations.operations).length);
  for (const [method, moduleId] of Object.entries(routes)) {
    assert.ok(method in operations.operations, 'unknown operation route ' + method);
    assert.ok(registry.modules.some((module) => module.id === moduleId), method);
    const dispatcher = createModuleDispatcher({ modules: registry.modules, adapters: {}, routes });
    assert.equal(dispatcher.resolve(method), null, method);
  }
});

test('all missing replacement adapters fail closed', () => {
  assert.equal(registryReplaceable.length, replaceable.length);
  const modules = registry.modules.map((module) => replaceable.some((row) => row.id === module.id)
    ? { ...module, replacement: 'missing-alt' }
    : { ...module, replacement: null });
  const plan = createCompositionRoot({ modules, manifests }).plan();
  assert.equal(plan.ok, false);
  const missing = plan.errors.filter((error) => error.code === 'REPLACEMENT_ADAPTER_MISSING');
  assert.equal(missing.length, replaceable.length);
  assert.equal(new Set(missing.map((error) => error.id)).size, replaceable.length);
  assert.deepEqual(missing.map((error) => error.id).sort(), replaceable.map((row) => row.id).sort());
});
