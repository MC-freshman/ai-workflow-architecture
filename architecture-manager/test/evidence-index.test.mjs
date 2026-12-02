import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, existsSync} from 'node:fs';
import {join, relative} from 'node:path';
import {tmpdir} from 'node:os';
import {sha256} from '../src/core/hash.mjs';
import {
  EVIDENCE_BINDING_FIELDS,
  classifyEvidenceReuse,
  readEvidenceIndex,
  recordEvidence,
  summarizeEvidenceIndex
} from '../src/domains/certification/evidence-index.mjs';

const hex = (value) => sha256(String(value));
function binding(seed = 'same') {
  return Object.fromEntries(EVIDENCE_BINDING_FIELDS.map((field) => [field, hex(`${seed}:${field}`)]));
}
function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'manager-evidence-index-'));
  t.after(() => { assert.ok(relative(tmpdir(), root).startsWith('manager-evidence-index-')); rmSync(root, {recursive: true, force: true}); });
  const evidenceDir = join(root, 'codex', 'runtime', 'manager-check');
  mkdirSync(evidenceDir, {recursive: true});
  const path = join(evidenceDir, 'proof.json');
  writeFileSync(path, 'proof bytes');
  return {root, platformId: 'codex', path, sha256: sha256(readFileSync(path))};
}

test('fresh, reused, invalidated, missing and tampered evidence are classified without false green', (t) => {
  const f = fixture(t);
  assert.equal(classifyEvidenceReuse({root: f.root, platformId: f.platformId, previous: null, current: binding()}).state, 'fresh');
  const previous = {platformId: f.platformId, binding: binding(), evidencePath: f.path, evidenceSha256: f.sha256, source: 'matrix'};
  assert.deepEqual(classifyEvidenceReuse({root: f.root, platformId: f.platformId, previous, current: binding()}), {
    state: 'reused', platformId: f.platformId, changed: [], source: 'matrix'
  });
  for (const field of EVIDENCE_BINDING_FIELDS) {
    const changed = classifyEvidenceReuse({root: f.root, platformId: f.platformId, previous, current: {...binding(), [field]: hex('changed')}});
    assert.equal(changed.state, 'invalidated');
    assert.deepEqual(changed.changed, [field]);
  }
  const crossPlatform = classifyEvidenceReuse({root: f.root, platformId: 'other', previous, current: binding()});
  assert.equal(crossPlatform.state, 'invalidated');
  assert.equal(crossPlatform.reason, 'EVIDENCE_PLATFORM_MISMATCH');
  const missing = classifyEvidenceReuse({root: f.root, platformId: f.platformId, previous: {...previous, evidencePath: join(f.root, 'missing.json')}, current: binding()});
  assert.equal(missing.state, 'missing');
  writeFileSync(f.path, 'tampered');
  assert.equal(classifyEvidenceReuse({root: f.root, platformId: f.platformId, previous, current: binding()}).state, 'invalid');
});

test('the cross-round index records only complete six-field bindings and summarizes source states', (t) => {
  const f = fixture(t);
  const base = {platformId: f.platformId, binding: binding(), evidencePath: f.path, evidenceSha256: f.sha256, source: 'matrix', checkedAt: '2026-11-14T00:00:00.000Z'};
  recordEvidence(f.root, {...base, state: 'reused'});
  recordEvidence(f.root, {platformId: 'qoder', binding: binding('qoder'), evidencePath: null, evidenceSha256: null, source: 'conform', state: 'fresh', checkedAt: '2026-11-14T01:00:00.000Z'});
  const index = readEvidenceIndex(f.root);
  assert.equal(index.schema, 'ai-manager-evidence-index/v1');
  assert.deepEqual(Object.keys(index.entries).sort(), ['codex', 'qoder']);
  const summary = summarizeEvidenceIndex(f.root);
  assert.deepEqual(summary.counts, {fresh: 1, reused: 1, invalidated: 0, missing: 0, invalid: 0});
  assert.equal(summary.entries.find((row) => row.platformId === 'codex').source, 'matrix');
  const path = join(f.root, 'architecture-manager', 'runtime', 'evidence-index.json');
  assert.ok(existsSync(path));
  assert.ok(!existsSync(`${path}.tmp`));
});

test('incomplete binding or borrowed evidence is rejected before it can be recorded', (t) => {
  const f = fixture(t);
  const base = {platformId: f.platformId, binding: binding(), evidencePath: f.path, evidenceSha256: f.sha256, source: 'matrix', state: 'reused'};
  assert.throws(() => recordEvidence(f.root, {...base, binding: {...binding(), probeSha256: undefined}}), /EVIDENCE_BINDING_INCOMPLETE/);
  assert.throws(() => recordEvidence(f.root, {...base, platformId: 'qoder', binding: binding()}), /EVIDENCE_PLATFORM_MISMATCH|EVIDENCE_BINDING_PLATFORM_MISMATCH|EVIDENCE_PLATFORM_PATH_MISMATCH/);
});
