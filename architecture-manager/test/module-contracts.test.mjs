// V3 contract matrix: 85 modules, 81 replaceable declarations, 4 protected cores.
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

test('contract matrix is fresh and covers exactly the 85 registry modules', () => {
  const expected = generateModuleContracts({ registry: REGISTRY, manifests: MANIFESTS, now: CONTRACTS.generatedAt });
  assert.deepEqual(CONTRACTS, expected);
  assert.equal(serializeContracts(expected), JSON.stringify(CONTRACTS, null, 2) + '\n');
  assert.equal(CONTRACTS.modules.length, 85);
  assert.deepEqual(CONTRACTS.modules.map((row) => row.id).sort(), REGISTRY.modules.map((module) => module.id).sort());
});

test('contract summary keeps 81 replaceable and 4 protected modules', () => {
  assert.equal(CONTRACTS.summary.moduleCount, 85);
  assert.equal(CONTRACTS.summary.replaceableCount, 81);
  assert.equal(CONTRACTS.summary.protectedCount, 4);
  assert.equal(CONTRACTS.modules.filter((row) => row.replaceable).length, 81);
  assert.equal(CONTRACTS.modules.filter((row) => !row.replaceable).length, 4);
  assert.equal(Object.values(CONTRACTS.summary.composeModes).reduce((sum, count) => sum + count, 0), 85);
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
