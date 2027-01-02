// V3 composition root: lifecycle, dependency closure, replacement routing and protected cores.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createCompositionRoot, classifyComposeModes, loadRuntimeComposition } from '../src/app/composition-root.mjs';
import { generateManifests } from '../scripts/module-tools/generate-module-manifests.mjs';

function manifest(id, overrides = {}) {
  return {
    id,
    kind: 'mechanism',
    entry: `src/${id}.mjs`,
    composeMode: 'startup',
    dependsOn: [],
    runtimeCoupling: [],
    replacement: { replaceable: true, contract: `${id}/v1`, options: { selfWritten: 'ok', softwareIntegration: 'none' } },
    ...overrides
  };
}

function fixture() {
  const manifests = [
    manifest('a'),
    manifest('b', { kind: 'domain', dependsOn: ['a'] }),
    manifest('c', { kind: 'panel', dependsOn: ['b'], composeMode: 'ui-lazy' }),
    manifest('d', { kind: 'mechanism', replacement: { replaceable: false, contract: null, options: {} } }),
    manifest('e', { kind: 'external', composeMode: 'external-adapter' })
  ];
  const modules = manifests.map((m) => ({ id: m.id, kind: m.kind, enabled: true, replacement: null }));
  return { manifests, modules };
}

test('default composition activates all registry modules in dependency order', async () => {
  const { readFileSync } = await import('node:fs');
  const registry = JSON.parse(readFileSync('src/app/module-registry.json', 'utf8'));
  const manifests = generateManifests();
  const expectedIds = registry.modules.map((module) => module.id);
  assert.ok(expectedIds.length > 0, 'registry must declare modules');
  assert.equal(manifests.length, expectedIds.length, 'manifests must cover the registry');
  const root = createCompositionRoot({ modules: registry.modules, manifests });
  const plan = root.plan();
  assert.equal(plan.ok, true, JSON.stringify(plan.errors));
  assert.equal(plan.statuses.length, registry.modules.length);
  assert.equal(plan.order.length, registry.modules.length);
  assert.deepEqual([...plan.order].sort(), [...expectedIds].sort());
  const order = new Map(plan.order.map((id, index) => [id, index]));
  assert.ok(order.get('mech-core') < order.get('domain-audit'));
  assert.ok(order.get('domain-audit') < order.get('mech-app'));
  await root.activate();
  assert.equal(root.snapshot().filter((item) => item.status === 'active').length, registry.modules.length);
  const health = await root.health();
  assert.equal(health.ok, true, JSON.stringify(health));
  await root.dispose();
  assert.equal(root.snapshot().filter((item) => item.status === 'disposed').length, registry.modules.length);
});

test('custom adapters run activate, health and reverse-order dispose exactly once', async () => {
  const { manifests, modules } = fixture();
  const events = [];
  const adapters = Object.fromEntries(['a', 'b', 'c', 'd', 'e'].map((id) => [id, {
    activate: (context) => events.push(`activate:${context.id}`),
    deactivate: (context) => events.push(`deactivate:${context.id}`),
    health: (context) => { events.push(`health:${context.id}`); return { ok: id !== 'd', code: id === 'd' ? 'NO_CONFIG' : 'ok' }; },
    dispose: (context) => events.push(`dispose:${context.id}`)
  }]));
  const root = createCompositionRoot({ modules, manifests, adapters });
  assert.equal(root.plan().ok, true);
  await root.activate();
  const activated = events.filter((event) => event.startsWith('activate:'));
  assert.equal(activated.length, 5);
  assert.ok(activated.indexOf('activate:a') < activated.indexOf('activate:b'));
  assert.ok(activated.indexOf('activate:b') < activated.indexOf('activate:c'));
  assert.ok(activated.includes('activate:d') && activated.includes('activate:e'));
  const health = await root.health();
  assert.equal(health.ok, false);
  assert.equal(health.results.find((item) => item.id === 'd').code, 'NO_CONFIG');
  await root.dispose();
  const disposed = events.filter((event) => event.startsWith('dispose:'));
  assert.deepEqual(disposed, [...activated].reverse().map((event) => event.replace('activate:', 'dispose:')));
});

test('disabling a dependency blocks the full reverse closure and never activates it', async () => {
  const { manifests, modules } = fixture();
  modules.find((m) => m.id === 'b').enabled = false;
  let activated = [];
  const adapters = Object.fromEntries(modules.map((m) => [m.id, { activate: () => activated.push(m.id), health: () => ({ ok: true }), dispose: () => {} }]));
  const root = createCompositionRoot({ modules, manifests, adapters });
  const plan = root.plan();
  assert.equal(plan.ok, true, JSON.stringify(plan.errors));
  const status = Object.fromEntries(plan.statuses.map((item) => [item.id, item]));
  assert.equal(status.b.status, 'disabled');
  assert.equal(status.c.status, 'blocked');
  assert.equal(status.c.reason, 'dependency-disabled:b');
  await root.activate();
  assert.deepEqual(activated.sort(), ['a', 'd', 'e']);
});

test('protected core detach and replacement fail closed', () => {
  const { manifests, modules } = fixture();
  modules.find((m) => m.id === 'd').enabled = false;
  const detached = createCompositionRoot({ modules, manifests });
  assert.equal(detached.plan().ok, false);
  assert.deepEqual(detached.plan().errors.map((item) => item.code), ['PROTECTED_CORE_DETACHED']);

  const { manifests: m2, modules: mods2 } = fixture();
  mods2.find((m) => m.id === 'd').replacement = 'core-alt';
  const replaced = createCompositionRoot({ modules: mods2, manifests: m2 });
  assert.equal(replaced.plan().ok, false);
  assert.deepEqual(replaced.plan().errors.map((item) => item.code), ['PROTECTED_CORE_REPLACED']);
});

test('replacement routes to the replacement adapter and unknown adapters fail closed', async () => {
  const { manifests, modules } = fixture();
  modules.find((m) => m.id === 'c').replacement = 'c-alt';
  const root = createCompositionRoot({ modules, manifests, adapters: { 'c-alt': { activate: () => {}, health: () => ({ ok: true }), dispose: () => {} } } });
  assert.equal(root.plan().ok, true);
  const status = root.plan().statuses.find((item) => item.id === 'c');
  assert.equal(status.target, 'c-alt');
  await root.activate();
  assert.equal(root.snapshot().find((item) => item.id === 'c').target, 'c-alt');

  const { manifests: m2, modules: mods2 } = fixture();
  mods2.find((m) => m.id === 'c').replacement = 'missing-alt';
  const bad = createCompositionRoot({ modules: mods2, manifests: m2 });
  assert.equal(bad.plan().ok, false);
  assert.deepEqual(bad.plan().errors.map((item) => [item.code, item.id]), [['REPLACEMENT_ADAPTER_MISSING', 'c']]);
});

test('runtime composition loads committed registry and manifests from the app source tree', async () => {
  const { readFileSync } = await import('node:fs');
  const registry = JSON.parse(readFileSync('src/app/module-registry.json', 'utf8'));
  assert.ok(registry.modules.length > 0, 'registry must declare modules');
  const root = await loadRuntimeComposition({sourceRoot: 'src'});
  assert.equal(root.plan().ok, true, JSON.stringify(root.plan().errors));
  await root.activate();
  assert.equal(root.snapshot().filter((item) => item.status === 'active').length, registry.modules.length);
  const health = await root.health();
  assert.equal(health.ok, true);
  await root.dispose();
});

test('compose modes are derived from manifests and cover startup, ui-lazy and external', () => {
  const { manifests } = fixture();
  const modes = classifyComposeModes(manifests);
  assert.equal(modes.startup.length, 3);
  assert.deepEqual(modes['ui-lazy'], ['c']);
  assert.deepEqual(modes['external-adapter'], ['e']);
});
