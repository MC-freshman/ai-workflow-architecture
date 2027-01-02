// V2-P1 criteria: module manifest contract and conservative schema compatibility.
// Fixtures are declarations only; an undecidable change is always warning, never compatible.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import Ajv from 'ajv';
import { compareSchema } from '../scripts/module-tools/module-compatibility.mjs';
import { checkDependencyGraph, checkManifestFreshness, classifyImportEdges, collectImportEdges, deriveCounts, detachmentClosure, generateManifests } from '../scripts/module-tools/generate-module-manifests.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const schemaPath = path.join(ROOT, 'src/app/module-manifest.schema.json');
const fixturesPath = path.join(ROOT, 'src/app/module-compatibility.fixtures.json');
const manifestsDir = path.join(ROOT, 'src/app/module-manifests');
const registry = JSON.parse(fs.readFileSync(path.join(ROOT, 'src/app/module-registry.json'), 'utf8'));

const sampleManifest = {
  schema: 'ai-manager-module-manifest/v1',
  id: 'domain-audit',
  kind: 'domain',
  entry: 'src/domains/audit/',
  files: ['src/domains/audit/events.mjs'],
  exports: ['appendEvent'],
  engines: { node: '>=24' },
  contributes: {
    queries: ['defects:list'],
    commands: ['audit:append'],
    ui: { panels: [], views: [] },
    gates: [],
    external: []
  },
  activation: { mode: 'startup', autoEnable: true },
  composeMode: 'startup',
  permissions: { read: ['defects:list'], write: [], channels: ['defects:list', 'audit:append'] },
  dependsOn: ['mech-core'],
  runtimeCoupling: [],
  replacement: {
    replaceable: true,
    contract: 'events.jsonl integrity semantics unchanged',
    options: { selfWritten: 'keep', softwareIntegration: 'sqlite candidate' }
  },
  healthCheck: 'test/module-registry.test.mjs',
  matrixRef: 'M10',
  impactScope: 'audit read surface'
};

test('module manifest schema accepts the canonical sample and rejects missing contract fields', () => {
  const schema = JSON.parse(fs.readFileSync(schemaPath, 'utf8'));
  const validate = new Ajv({ strict: false }).compile(schema);
  assert.equal(validate(sampleManifest), true, JSON.stringify(validate.errors));
  for (const field of ['engines', 'contributes', 'activation', 'composeMode', 'permissions', 'dependsOn', 'runtimeCoupling']) {
    const missing = structuredClone(sampleManifest);
    delete missing[field];
    assert.equal(validate(missing), false, `manifest without ${field} must be rejected`);
  }
  const badMode = structuredClone(sampleManifest);
  badMode.composeMode = 'remote-import';
  assert.equal(validate(badMode), false, 'unknown composeMode must be rejected');
});

test('schema compatibility fixtures produce exactly the declared three-state result', () => {
  const fixtures = JSON.parse(fs.readFileSync(fixturesPath, 'utf8'));
  assert.equal(fixtures.schema, 'ai-manager-schema-compatibility-fixtures/v1');
  assert.ok(fixtures.cases.length >= 8);
  for (const entry of fixtures.cases) {
    const result = compareSchema(entry.previous, entry.next, { direction: entry.direction });
    assert.equal(result.status, entry.expectedStatus, `${entry.name}: ${result.reasons.join('; ')}`);
    if (entry.expectedStatus !== 'compatible') assert.ok(result.reasons.length > 0, `${entry.name}: non-compatible needs a reason`);
    assert.ok(['compatible', 'warning', 'breaking'].includes(result.status));
  }
});

test('undecidable schema composition is warning, never silently compatible', () => {
  const base = { type: 'object', properties: { value: { type: 'string' } } };
  const composed = { ...base, oneOf: [{ required: ['value'] }, { required: ['other'] }] };
  const result = compareSchema(base, composed, { direction: 'output' });
  assert.equal(result.status, 'warning');
  assert.ok(result.manualReview, 'warning must require manual review');
});

test('identical schemas are compatible even when they use advanced keywords', () => {
  const schema = { anyOf: [{ type: 'string' }, { type: 'number' }] };
  assert.deepEqual(compareSchema(schema, structuredClone(schema), { direction: 'input' }), {
    status: 'compatible',
    reasons: [],
    manualReview: false
  });
});

function loadCommittedManifests() {
  const files = fs.readdirSync(manifestsDir).filter((name) => name.endsWith('.json')).sort();
  return files.map((name) => ({ name, manifest: JSON.parse(fs.readFileSync(path.join(manifestsDir, name), 'utf8')) }));
}

test('independent manifests exist for every registry module and each satisfies the manifest schema', () => {
  const schema = JSON.parse(fs.readFileSync(schemaPath, 'utf8'));
  const validate = new Ajv({ strict: false }).compile(schema);
  const entries = loadCommittedManifests();
  assert.ok(registry.modules.length > 0, 'registry must declare modules');
  assert.equal(entries.length, registry.modules.length);
  assert.equal(new Set(entries.map((e) => e.name)).size, entries.length, 'duplicate manifest filename');
  const registryIds = new Set(registry.modules.map((m) => m.id));
  assert.deepEqual([...new Set(entries.map((e) => e.manifest.id))].sort(), [...registryIds].sort());
  for (const { name, manifest } of entries) {
    assert.equal(validate(manifest), true, `${name}: ${JSON.stringify(validate.errors)}`);
    assert.equal(name, manifest.id + '.json');
    const source = registry.modules.find((m) => m.id === manifest.id);
    assert.equal(manifest.kind, source.kind);
    assert.equal(manifest.entry, source.entry);
    assert.deepEqual(manifest.files || [], source.files || []);
    assert.deepEqual(manifest.exports || [], source.exports || []);
    const base = manifest.kind === 'external' ? path.dirname(ROOT) : ROOT;
    const entryAbs = path.join(base, manifest.entry);
    assert.ok(fs.existsSync(entryAbs), `missing entry: ${manifest.id}`);
    for (const file of manifest.files || []) {
      assert.ok(fs.existsSync(path.join(base, file)), `missing manifest file: ${manifest.id}: ${file}`);
    }
    if (manifest.kind !== 'view' && fs.statSync(entryAbs).isFile()) {
      assert.ok((manifest.files || []).includes(manifest.entry), `entry file not declared in files: ${manifest.id}`);
    }
    assert.deepEqual(manifest.permissions.channels, source.channels || []);
    assert.equal(manifest.replacement.replaceable, source.replaceable);
    assert.equal(manifest.matrixRef, source.matrixRef);
  }
});

test('manifest query/command split exactly covers every registered channel', () => {
  const entries = loadCommittedManifests().map((e) => e.manifest);
  const ops = JSON.parse(fs.readFileSync(path.join(ROOT, 'src/core/operations.json'), 'utf8'));
  const phaseByChannel = new Map(Object.values(ops.operations).map((op) => [op.channel, op.phase]));
  const registered = entries.flatMap((m) => m.permissions.channels).sort();
  const declared = [...phaseByChannel.keys()].sort();
  assert.deepEqual(registered, declared);
  for (const manifest of entries) {
    const queries = manifest.contributes.queries;
    const commands = manifest.contributes.commands;
    assert.deepEqual([...queries, ...commands].sort(), [...manifest.permissions.channels].sort(), manifest.id);
    assert.equal(new Set([...queries, ...commands]).size, queries.length + commands.length, `duplicate contribution: ${manifest.id}`);
    for (const channel of queries) assert.equal(phaseByChannel.get(channel), 'query', `${manifest.id}: query phase mismatch ${channel}`);
    for (const channel of commands) assert.notEqual(phaseByChannel.get(channel), 'query', `${manifest.id}: query misclassified ${channel}`);
    assert.deepEqual(manifest.permissions.read.sort(), queries.slice().sort());
    for (const channel of manifest.permissions.write) assert.notEqual(phaseByChannel.get(channel), 'query', `${manifest.id}: query in write permissions`);
  }
});

test('dependency graph explicitly covers static local imports and UI declarations with no missing, cycle or boundary violation', () => {
  const entries = loadCommittedManifests().map((e) => e.manifest);
  const allEdges = collectImportEdges(registry);
  const classified = classifyImportEdges(allEdges, registry);
  for (const manifest of entries) {
    const expected = classified.get(manifest.id) || {dependsOn: [], runtimeCoupling: []};
    assert.deepEqual(manifest.dependsOn, expected.dependsOn, `dependency drift: ${manifest.id}`);
    assert.deepEqual(manifest.runtimeCoupling, expected.runtimeCoupling, `runtime coupling drift: ${manifest.id}`);
    assert.equal(new Set([...manifest.dependsOn, ...manifest.runtimeCoupling]).size, manifest.dependsOn.length + manifest.runtimeCoupling.length);
    const union = [...manifest.dependsOn, ...manifest.runtimeCoupling].sort();
    assert.deepEqual(union, [...(allEdges.get(manifest.id) || [])].sort(), `unclassified edge: ${manifest.id}`);
  }
  const result = checkDependencyGraph(entries);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(result.missing, []);
  assert.deepEqual(result.cycles, []);
  assert.deepEqual(result.boundaryViolations, []);
  assert.ok(result.edges > 0);
  assert.ok(entries.some((manifest) => manifest.runtimeCoupling.length > 0), 'known same-layer coupling must be explicitly declared');
});

test('detachment closure covers load and runtime dependents and refuses protected cores', () => {
  const manifests = loadCommittedManifests().map((e) => e.manifest);
  const closure = detachmentClosure(manifests, ['domain-audit']);
  assert.ok(closure.required.includes('domain-audit'));
  assert.ok(closure.required.includes('mech-app'));
  assert.deepEqual(closure.protectedViolations, []);
  const protectedClosure = detachmentClosure(manifests, ['mech-transactions']);
  assert.ok(protectedClosure.protectedViolations.includes('mech-transactions'));
  for (const manifest of manifests) {
    const result = detachmentClosure(manifests, [manifest.id]);
    assert.ok(result.required.includes(manifest.id), manifest.id);
    for (const dependent of result.required) assert.ok(manifests.some((item) => item.id === dependent));
  }
});

test('panel, view and channel counts derive from manifests rather than hardcoded prose', () => {
  const entries = loadCommittedManifests().map((e) => e.manifest);
  const counts = deriveCounts(entries);
  const independent = {
    moduleCount: entries.length,
    domainCount: entries.filter((manifest) => manifest.kind === 'domain').length,
    panelCount: entries.filter((manifest) => manifest.kind === 'panel').length,
    viewCount: entries.filter((manifest) => manifest.kind === 'view').length,
    channelCount: new Set(entries.flatMap((manifest) => manifest.permissions.channels)).size
  };
  const operations = JSON.parse(fs.readFileSync(path.join(ROOT, 'src/core/operations.json'), 'utf8'));
  assert.ok(independent.moduleCount > 0, 'manifests must declare modules');
  assert.deepEqual(counts, independent);
  assert.equal(independent.channelCount, Object.keys(operations.operations).length);
  assert.deepEqual(counts, {
    moduleCount: registry.summary.moduleCount,
    domainCount: registry.summary.domainCount,
    panelCount: registry.summary.panelCount,
    viewCount: registry.summary.viewCount,
    channelCount: registry.summary.channelCount
  });
});

test('all committed manifests are fresh against generator output', () => {
  const expected = generateManifests();
  const committed = loadCommittedManifests();
  assert.equal(expected.length, committed.length);
  for (const manifest of expected) {
    const actual = committed.find((e) => e.manifest.id === manifest.id);
    assert.ok(actual, 'missing generated manifest ' + manifest.id);
    assert.deepEqual(actual.manifest, manifest, 'manifest drift: ' + manifest.id);
  }
  const freshness = checkManifestFreshness(expected);
  assert.equal(freshness.ok, true, JSON.stringify(freshness));
  assert.deepEqual(freshness.problems, []);
  assert.match(freshness.digest, /^[0-9a-f]{64}$/);
});
