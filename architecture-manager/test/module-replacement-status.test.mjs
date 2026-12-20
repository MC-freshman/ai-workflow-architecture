// V3 status ledger: declared, contract-tested and real-replacement are distinct states.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const CONTRACTS = JSON.parse(fs.readFileSync('src/app/module-contracts.json', 'utf8'));
const STATUS = JSON.parse(fs.readFileSync('src/app/module-replacement-status.json', 'utf8'));
const ALLOWED = new Set(['contract-declared', 'contract-tested', 'real-replacement', 'protected']);

test('V3 ledger covers exactly 85 modules with 4 protected cores', () => {
  assert.equal(STATUS.schema, 'ai-manager-module-replacement-status/v1');
  assert.equal(STATUS.modules.length, 85);
  assert.deepEqual(STATUS.modules.map((row) => row.id).sort(), CONTRACTS.modules.map((row) => row.id).sort());
  assert.deepEqual(STATUS.modules.filter((row) => row.status === 'protected').map((row) => row.id).sort(),
    ['entry-preload', 'mech-infrastructure', 'mech-transactions', 'packaging-config']);
  assert.equal(STATUS.summary.protected, 4);
});

test('V3 ledger never promotes a declaration into real replacement without evidence', () => {
  for (const row of STATUS.modules) {
    assert.ok(ALLOWED.has(row.status), row.id + ': ' + row.status);
    assert.ok(Array.isArray(row.evidence) && row.evidence.length > 0, row.id);
    const contract = CONTRACTS.modules.find((item) => item.id === row.id);
    assert.equal(row.replaceable, contract.replaceable, row.id);
    if (!row.replaceable) assert.equal(row.status, 'protected', row.id);
    if (row.status === 'real-replacement') {
      assert.ok(STATUS.summary.realReplacementIds.includes(row.id), row.id);
      assert.ok(row.evidence.some((item) => /replacement|adapter|override/i.test(item)), row.id);
    }
    if (row.status === 'contract-declared') {
      assert.ok(!STATUS.summary.realReplacementIds.includes(row.id), row.id);
    }
  }
});

test('V3 summary counts are derived and exhaustive', () => {
  const counts = Object.fromEntries(['contract-declared', 'contract-tested', 'real-replacement', 'protected']
    .map((status) => [status, STATUS.modules.filter((row) => row.status === status).length]));
  assert.equal(STATUS.summary.contractDeclared, counts['contract-declared']);
  assert.equal(STATUS.summary.contractTested, counts['contract-tested']);
  assert.equal(STATUS.summary.realReplacement, counts['real-replacement']);
  assert.equal(STATUS.summary.protected, counts.protected);
  assert.equal(Object.values(counts).reduce((sum, count) => sum + count, 0), 85);
});

test('V3 pilot count and ids match the explicit pilot evidence', () => {
  const pilots = STATUS.modules.filter((row) => row.pilot === 'explicit-adapter-pilot');
  assert.equal(STATUS.summary.pilotReplacement, pilots.length);
  assert.deepEqual(pilots.map((row) => row.id).sort(), [...STATUS.summary.pilotReplacementIds].sort());
  assert.equal(pilots.every((row) => typeof row.pilotEvidence === 'string' && row.pilotEvidence.length > 0), true);
  assert.equal(STATUS.summary.realReplacement, 0);
});
