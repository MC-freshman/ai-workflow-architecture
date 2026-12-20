// 方案 P3: artifact reader guards — path escape, attempt validation, 2 MB text ceiling.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { readRunArtifact } from '../src/domains/runs/run-artifact.mjs';

const fixtureRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-run-artifact-'));
after(() => { fs.rmSync(fixtureRoot, { recursive: true, force: true }); });

const runRoot = path.join(fixtureRoot, 'workbuddy', 'runtime', 'runs', 'run-a1');
const stageDir = path.join(runRoot, 'evidence', 'INTAKE', '1');
fs.mkdirSync(stageDir, { recursive: true });
const small = JSON.stringify({ stage: 'INTAKE', status: 'pass', summary: 'ok' });
fs.writeFileSync(path.join(stageDir, 'output.json'), small);

const bigDir = path.join(runRoot, 'evidence', 'WORK', '1');
fs.mkdirSync(bigDir, { recursive: true });
fs.writeFileSync(path.join(bigDir, 'output.json'), 'x'.repeat(3 * 1024 * 1024));

const base = { workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: 'run-a1' };

test('reads a sealed stage output with sha256, size, text and parsed json', () => {
  const artifact = readRunArtifact({ ...base, stageId: 'INTAKE', attempt: 1 });
  assert.equal(artifact.path, 'evidence/INTAKE/1/output.json');
  assert.equal(artifact.size, Buffer.byteLength(small));
  assert.equal(artifact.text, small);
  assert.equal(artifact.truncated, false);
  assert.equal(artifact.parsed.stage, 'INTAKE');
  assert.match(artifact.sha256, /^[a-f0-9]{64}$/);
});

test('over 2 MB returns metadata only, text is null', () => {
  const artifact = readRunArtifact({ ...base, stageId: 'WORK', attempt: 1 });
  assert.equal(artifact.text, null);
  assert.equal(artifact.truncated, true);
  assert.equal(artifact.size, 3 * 1024 * 1024);
  assert.match(artifact.sha256, /^[a-f0-9]{64}$/);
});

test('missing artifact and missing run report NOT_FOUND instead of throwing on IO', () => {
  assert.throws(() => readRunArtifact({ ...base, stageId: 'INTAKE', attempt: 2 }), (error) => error.code === 'RUN_ARTIFACT_NOT_FOUND');
  assert.throws(() => readRunArtifact({ ...base, runId: 'run-absent', stageId: 'INTAKE', attempt: 1 }), (error) => error.code === 'RUN_ARTIFACT_NOT_FOUND');
});

test('path escape attempts are rejected before any read', () => {
  const escapes = [
    { ...base, stageId: '../INTAKE', attempt: 1 },
    { ...base, stageId: 'intake', attempt: 1 },
    { ...base, stageId: 'INTAKE/../WORK', attempt: 1 },
    { ...base, stageId: 'C:\\Windows', attempt: 1 },
    { ...base, runId: '..', stageId: 'INTAKE', attempt: 1 },
    { ...base, runId: 'run-a1/../run-a1', stageId: 'INTAKE', attempt: 1 },
    { ...base, stageId: 'INTAKE', attempt: 0 },
    { ...base, stageId: 'INTAKE', attempt: -1 },
    { ...base, stageId: 'INTAKE', attempt: '1' }
  ];
  for (const input of escapes) {
    assert.throws(() => readRunArtifact(input), (error) => error.code === 'RUN_ARTIFACT_PATH_ESCAPE', JSON.stringify(input));
  }
});

test('missing input fields are rejected with INPUT_REQUIRED', () => {
  assert.throws(() => readRunArtifact({}), (error) => error.code === 'RUN_ARTIFACT_INPUT_REQUIRED');
  assert.throws(() => readRunArtifact({ ...base, stageId: 'INTAKE' }), (error) => error.code === 'RUN_ARTIFACT_INPUT_REQUIRED');
});
