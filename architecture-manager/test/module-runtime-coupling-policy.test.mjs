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

test('V2: dependency DAG has no cycle and every edge resolves to a registered module', () => {
  const edges = MANIFESTS.flatMap((manifest) => manifest.dependsOn.map((target) => ({from: manifest.id, to: target})));
  const contractEdges = CONTRACTS.modules.flatMap((row) => row.dependsOn.map((target) => ({from: row.id, to: target})));
  const key = (edge) => edge.from + '->' + edge.to;
  assert.ok(edges.length > 0, 'expected dependency edges');
  assert.equal(edges.length, contractEdges.length);
  assert.deepEqual(edges.map(key).sort(), contractEdges.map(key).sort());
  assert.equal(new Set(edges.map(key)).size, edges.length, 'duplicate dependency edge');
  assert.deepEqual(findDependencyCycles({modules: MANIFESTS}), []);
  for (const edge of edges) {
    assert.ok(edge.from !== edge.to, 'self dependency ' + edge.from);
    assert.ok(REGISTRY.modules.some((module) => module.id === edge.to), 'unknown dependency ' + edge.to);
  }
});

test('V2: all runtime couplings are explicit, owned and justified', () => {
  const declared = CONTRACTS.modules.flatMap((row) => row.runtimeCoupling.map((target) => ({from: row.id, to: target})));
  const manifestEdges = MANIFESTS.flatMap((manifest) => manifest.runtimeCoupling.map((target) => ({from: manifest.id, to: target})));
  const key = (edge) => edge.from + '->' + edge.to;
  assert.ok(declared.length > 0, 'expected declared runtime couplings');
  assert.equal(declared.length, manifestEdges.length);
  assert.deepEqual(declared.map(key).sort(), manifestEdges.map(key).sort());
  const result = validateRuntimeCouplingPolicy({contracts: CONTRACTS, allowlist: POLICY});
  assert.deepEqual(result.issues, []);
  assert.equal(result.edgeCount, declared.length);
  assert.equal(result.allowedCount, POLICY.edges.length);
  assert.equal(POLICY.schema, 'ai-manager-runtime-coupling-allowlist/v1');
  assert.equal(POLICY.summary.cyclePolicy, 'runtime-coupling-allowlist');
  assert.equal(POLICY.summary.expectedEdgeCount, declared.length);
  assert.deepEqual(POLICY.edges.map(key).sort(), declared.map(key).sort(), 'allowlist must equal declared couplings exactly');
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
