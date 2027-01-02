// V3 runtime pilot test: real adapter activation, health, read equivalence and a real
// temporary git commit/revert. It never activates production overrides.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createCompositionRoot } from '../src/app/composition-root.mjs';
import { createPilotAdapters } from '../src/app/pilot-adapters.mjs';
import { summarizeRunLock } from '../src/domains/runs/runs.mjs';
import { replacementLoaders } from '../src/renderer/features/workspace/panel-loaders.mjs';

const REGISTRY = JSON.parse(fs.readFileSync('src/app/module-registry.json', 'utf8'));
const MANIFESTS = fs.readdirSync('src/app/module-manifests')
  .filter((name) => name.endsWith('.json')).sort()
  .map((name) => JSON.parse(fs.readFileSync(path.join('src/app/module-manifests', name), 'utf8')));
const REPLACEMENT = { 'domain-runs': 'runs-alt-read', 'panel-runs': 'panel-runs-alt', 'domain-git': 'git-alt-write' };

function tempRoot() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-v3-pilot-test-'));
  const lock = {
    schemaVersion: 'ai-run-lock/v1.3',
    platform: 'test',
    runId: 'pilot-run',
    createdAt: '2026-11-15T00:00:00Z',
    selection: { agent: null, workflow: 'workflow:repo-lint@0.7.0', runner: 'runner:0.13.1' },
    execution: { rigor: 'balanced', gated: true, frozen: false, stages: [{ id: 'inspect', action: 'script' }] },
    resources: [{ key: 'workflow:repo-lint', kind: 'workflow', id: 'repo-lint', version: '0.7.0', resolvedFrom: { kind: 'current' } }]
  };
  fs.writeFileSync(path.join(root, 'run-lock.json'), JSON.stringify(lock), 'utf8');
  return { root, lock };
}

test('pilot adapters activate one domain, one UI loader and one write domain', async () => {
  const { root, lock } = tempRoot();
  const writeRoot = path.join(root, 'git');
  const pilot = createPilotAdapters({ runLockPath: path.join(root, 'run-lock.json'), writeRoot, summarizeRunLock, panelLoaders: replacementLoaders });
  const modules = REGISTRY.modules.map((module) => ({ ...module, replacement: REPLACEMENT[module.id] ?? null }));
  const composition = createCompositionRoot({ modules, manifests: MANIFESTS, adapters: pilot.adapters });
  const plan = composition.plan();
  assert.equal(plan.ok, true, JSON.stringify(plan.errors));
  const active = await composition.activate();
  for (const id of Object.keys(REPLACEMENT)) {
    assert.equal(active.find((row) => row.id === id)?.status, 'active', id);
  }
  const health = await composition.health();
  assert.equal(health.ok, true, JSON.stringify(health.results.filter((row) => !row.ok)));
  assert.deepEqual(pilot.adapters['runs-alt-read'].read(), summarizeRunLock(lock));
  const write = pilot.adapters['git-alt-write'].probe();
  assert.equal(write.ok, true, JSON.stringify(write));
  const disposed = await composition.dispose();
  assert.equal(disposed.ok, true, JSON.stringify(disposed.errors));
});

test('pilot fails closed when a replacement adapter is absent', () => {
  const { root } = tempRoot();
  const pilot = createPilotAdapters({ runLockPath: path.join(root, 'run-lock.json'), writeRoot: path.join(root, 'git'), summarizeRunLock, panelLoaders: replacementLoaders });
  const modules = REGISTRY.modules.map((module) => ({ ...module, replacement: module.id === 'domain-runs' ? 'missing-adapter' : null }));
  const plan = createCompositionRoot({ modules, manifests: MANIFESTS, adapters: pilot.adapters }).plan();
  assert.equal(plan.ok, false);
  assert.ok(plan.errors.some((error) => error.code === 'REPLACEMENT_ADAPTER_MISSING' && error.id === 'domain-runs'));
});
