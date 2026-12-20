// V2 closure: runtime coupling is accepted only through an explicit, owned allowlist.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { validateRuntimeCouplingPolicy, findDependencyCycles } from '../src/app/module-runtime-coupling-policy.mjs';

const REGISTRY = JSON.parse(fs.readFileSync('src/app/module-registry.json', 'utf8'));
const CONTRACTS = JSON.parse(fs.readFileSync('src/app/module-contracts.json', 'utf8'));
const MANIFESTS = fs.readdirSync('src/app/module-manifests')
  .filter((name) => name.endsWith('.json'))
  .sort()
  .map((name) => JSON.parse(fs.readFileSync('src/app/module-manifests/' + name, 'utf8')));
const POLICY = JSON.parse(fs.readFileSync('src/app/module-runtime-coupling-allowlist.json', 'utf8'));

test('V2: dependency DAG has exactly 87 edges and no cycle', () => {
  const edges = MANIFESTS.flatMap((manifest) => manifest.dependsOn.map((target) => ({from: manifest.id, to: target})));
  assert.equal(edges.length, 87);
  assert.deepEqual(findDependencyCycles({modules: MANIFESTS}), []);
  for (const edge of edges) {
    assert.ok(edge.from !== edge.to, 'self dependency ' + edge.from);
    assert.ok(REGISTRY.modules.some((module) => module.id === edge.to), 'unknown dependency ' + edge.to);
  }
});

test('V2: all 43 runtime couplings are explicit, owned and justified', () => {
  const result = validateRuntimeCouplingPolicy({contracts: CONTRACTS, allowlist: POLICY});
  assert.deepEqual(result.issues, []);
  assert.equal(result.edgeCount, 43);
  assert.equal(result.allowedCount, 43);
  assert.equal(POLICY.schema, 'ai-manager-runtime-coupling-allowlist/v1');
  assert.equal(POLICY.summary.cyclePolicy, 'runtime-coupling-allowlist');
  assert.equal(POLICY.summary.expectedEdgeCount, 43);
  assert.match(POLICY.summary.acceptance, /DAG.*0.*cycle.*allowlist/i);
});

test('V2: an unregistered coupling fails closed and a stale entry is reported', () => {
  const synthetic = structuredClone(CONTRACTS);
  synthetic.modules.find((row) => row.id === 'domain-runs').runtimeCoupling.push('domain-docs');
  let result = validateRuntimeCouplingPolicy({contracts: synthetic, allowlist: POLICY});
  assert.ok(result.issues.some((issue) => issue.code === 'RUNTIME_COUPLING_UNREGISTERED'));
  assert.ok(result.issues.some((issue) => issue.code === 'RUNTIME_COUPLING_COUNT_DRIFT'));

  const stalePolicy = structuredClone(POLICY);
  stalePolicy.edges.push({from: 'domain-runs', to: 'domain-docs', owner: 'synthetic', reason: 'synthetic stale test entry'});
  result = validateRuntimeCouplingPolicy({contracts: CONTRACTS, allowlist: stalePolicy});
  assert.ok(result.issues.some((issue) => issue.code === 'RUNTIME_COUPLING_STALE'));
});

test('V2: duplicate and unjustified allowlist entries fail closed', () => {
  const duplicate = structuredClone(POLICY);
  duplicate.edges.push({...duplicate.edges[0], reason: 'duplicate entry with a second justification'});
  let result = validateRuntimeCouplingPolicy({contracts: CONTRACTS, allowlist: duplicate});
  assert.deepEqual(result.issues.map((issue) => issue.code), ['RUNTIME_COUPLING_DUPLICATE']);

  const unjustified = structuredClone(POLICY);
  unjustified.edges[0].reason = 'short';
  result = validateRuntimeCouplingPolicy({contracts: CONTRACTS, allowlist: unjustified});
  assert.deepEqual(result.issues.map((issue) => issue.code), ['RUNTIME_COUPLING_UNJUSTIFIED']);
});
