// V3 contract matrix: every replaceable module can be routed to a replacement adapter,
// every protected core refuses replacement, and no declaration is promoted to a real replacement.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createCompositionRoot } from '../src/app/composition-root.mjs';
import { generateManifests } from '../scripts/module-tools/generate-module-manifests.mjs';

const CONTRACTS = JSON.parse(fs.readFileSync('src/app/module-contracts.json', 'utf8'));
const STATUS = JSON.parse(fs.readFileSync('src/app/module-replacement-status.json', 'utf8'));
const replaceable = CONTRACTS.modules.filter((row) => row.replaceable);
const protectedRows = CONTRACTS.modules.filter((row) => !row.replaceable);

function rootFor(id, target, replacement) {
  const registry = JSON.parse(fs.readFileSync('src/app/module-registry.json', 'utf8'));
  const manifests = generateManifests();
  const modules = registry.modules.map((module) => ({ ...module, replacement: module.id === id ? replacement : null }));
  const adapters = target ? { [target]: { activate: () => {}, health: () => ({ ok: true }), dispose: () => {} } } : {};
  return createCompositionRoot({ modules, manifests, adapters });
}

test('all 81 replaceable contracts route to a replacement adapter without error', () => {
  assert.equal(replaceable.length, 81);
  for (const row of replaceable) {
    const target = 'virtual:' + row.id;
    const root = rootFor(row.id, target, target);
    const plan = root.plan();
    assert.equal(plan.ok, true, row.id + ': ' + JSON.stringify(plan.errors));
    const status = plan.statuses.find((item) => item.id === row.id);
    assert.equal(status.target, target, row.id);
    assert.equal(status.status, 'planned', row.id);
  }
});

test('all 4 protected cores refuse replacement', () => {
  assert.equal(protectedRows.length, 4);
  for (const row of protectedRows) {
    assert.equal(row.id, statusRow(row.id).id);
    const root = rootFor(row.id, null, 'virtual:' + row.id);
    const plan = root.plan();
    assert.equal(plan.ok, false, row.id);
    assert.ok(plan.errors.some((error) => error.code === 'PROTECTED_CORE_REPLACED'), row.id);
  }
});

test('V3 ledger records contract-tested without claiming real replacement', () => {
  assert.equal(STATUS.summary.contractTested, 81);
  assert.equal(STATUS.summary.realReplacement, 0);
  assert.deepEqual(STATUS.summary.realReplacementIds, []);
  for (const row of STATUS.modules.filter((item) => item.replaceable)) {
    assert.equal(row.status, 'contract-tested', row.id);
    assert.ok(row.evidence.includes('test/module-replacement-matrix.test.mjs'), row.id);
  }
});

function statusRow(id) {
  return STATUS.modules.find((item) => item.id === id);
}
