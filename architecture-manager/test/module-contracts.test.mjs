// V3 contract matrix: registry-derived modules, replaceable declarations and protected cores.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { generateModuleContracts, serializeContracts } from '../scripts/module-tools/generate-module-contracts.mjs';

const REGISTRY = JSON.parse(fs.readFileSync('src/app/module-registry.json', 'utf8'));
const MANIFESTS = fs.readdirSync('src/app/module-manifests')
  .filter((name) => name.endsWith('.json'))
  .sort()
  .map((name) => JSON.parse(fs.readFileSync('src/app/module-manifests/' + name, 'utf8')));
const CONTRACTS = JSON.parse(fs.readFileSync('src/app/module-contracts.json', 'utf8'));

test('contract matrix is fresh and covers exactly the registry modules', () => {
  const expected = generateModuleContracts({ registry: REGISTRY, manifests: MANIFESTS, now: CONTRACTS.generatedAt });
  assert.deepEqual(CONTRACTS, expected);
  assert.equal(serializeContracts(expected), JSON.stringify(CONTRACTS, null, 2) + '\n');
  assert.ok(REGISTRY.modules.length > 0, 'registry must declare modules');
  assert.equal(CONTRACTS.modules.length, REGISTRY.modules.length);
  assert.deepEqual(CONTRACTS.modules.map((row) => row.id).sort(), REGISTRY.modules.map((module) => module.id).sort());
});

test('contract summary matches replaceable and protected declarations derived from the registry', () => {
  const expectedReplaceable = REGISTRY.modules.filter((module) => module.replaceable).length;
  const expectedProtected = REGISTRY.modules.filter((module) => !module.replaceable).length;
  assert.ok(expectedReplaceable > 0, 'registry must declare replaceable modules');
  assert.ok(expectedProtected > 0, 'registry must declare protected modules');
  assert.equal(CONTRACTS.summary.moduleCount, REGISTRY.modules.length);
  assert.equal(CONTRACTS.summary.replaceableCount, expectedReplaceable);
  assert.equal(CONTRACTS.summary.protectedCount, expectedProtected);
  assert.equal(CONTRACTS.modules.filter((row) => row.replaceable).length, expectedReplaceable);
  assert.equal(CONTRACTS.modules.filter((row) => !row.replaceable).length, expectedProtected);
  assert.equal(CONTRACTS.summary.replaceableCount + CONTRACTS.summary.protectedCount, CONTRACTS.summary.moduleCount);
  assert.equal(CONTRACTS.modules.length, CONTRACTS.summary.moduleCount);
  assert.equal(Object.values(CONTRACTS.summary.composeModes).reduce((sum, count) => sum + count, 0), CONTRACTS.modules.length);
});

test('each contract row carries dependency closure, health check, permissions and local-only boundary', () => {
  const ids = new Set(CONTRACTS.modules.map((row) => row.id));
  for (const row of CONTRACTS.modules) {
    assert.ok(row.closure.includes(row.id), row.id);
    for (const id of row.closure) assert.ok(ids.has(id), row.id + ' closure target ' + id);
    assert.ok(row.healthCheck);
    assert.ok(row.matrixRef);
    assert.equal(row.remoteLoad, false);
    assert.ok(Array.isArray(row.channels));
    assert.ok(Array.isArray(row.dependsOn));
    assert.ok(Array.isArray(row.runtimeCoupling));
    assert.ok(row.replacementOptions.selfWritten.length > 0 || !row.replaceable);
  }
});
