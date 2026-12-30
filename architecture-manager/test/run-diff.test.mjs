import { test } from 'node:test';
import assert from 'node:assert/strict';
import { diffRuns } from '../src/domains/runs/run-diff.mjs';

function run(id, overrides = {}) {
  return {
    runRoot: `<workspace-root>/codex/runtime/runs/${id}`,
    run: {
      runId: id,
      schemaVersion: 'ai-run-lock/v1.3',
      createdAt: '2026-11-15T00:00:00.000Z',
      resources: [
        { key: 'tool:repo-lint', kind: 'tool', id: 'repo-lint', version: '0.7.0', resolvedFrom: 'current' },
        { key: 'agent:security', kind: 'agent', id: 'security', version: '1.0.0', resolvedFrom: 'current' }
      ]
    },
    stages: [
      { id: 'prepare', status: 'completed', attempts: 1 },
      { id: 'verify', status: 'completed', attempts: 1 }
    ],
    events: [
      { sequence: 1, type: 'stage', status: 'succeeded' },
      { sequence: 2, type: 'check', status: 'succeeded' }
    ],
    eventChain: 'ok',
    corruptLines: 0,
    ...overrides
  };
}

test('identical runs produce an empty diff', () => {
  const diff = diffRuns({ left: run('left'), right: run('right') });
  assert.equal(diff.summary.changedStages, 0);
  assert.equal(diff.summary.addedResources, 0);
  assert.equal(diff.summary.removedResources, 0);
  assert.equal(diff.summary.changedResources, 0);
  assert.equal(diff.summary.leftEvents, 2);
  assert.equal(diff.summary.rightEvents, 2);
});

test('stage, event and resource differences are reported without inferring business success', () => {
  const left = run('left');
  const right = run('right', {
    stages: [
      { id: 'prepare', status: 'completed', attempts: 1 },
      { id: 'verify', status: 'active', attempts: 0 },
      { id: 'publish', status: 'pending', attempts: 0 }
    ],
    events: [
      { sequence: 1, type: 'stage', status: 'succeeded' },
      { sequence: 2, type: 'check', status: 'failed' },
      { sequence: 3, type: 'cancel', status: 'cancelled' }
    ],
    eventChain: 'broken',
    corruptLines: 1,
    run: {
      ...run('right').run,
      resources: [
        { key: 'tool:repo-lint', kind: 'tool', id: 'repo-lint', version: '0.8.0', resolvedFrom: 'current' },
        { key: 'tool:new-tool', kind: 'tool', id: 'new-tool', version: '1.0.0', resolvedFrom: 'explicit' }
      ]
    }
  });
  const diff = diffRuns({ left, right });
  assert.equal(diff.summary.changedStages, 2);
  assert.equal(diff.stages.find((row) => row.id === 'verify').right.status, 'active');
  assert.equal(diff.stages.find((row) => row.id === 'publish').left, null);
  assert.equal(diff.summary.changedResources, 1);
  assert.equal(diff.summary.addedResources, 1);
  assert.equal(diff.summary.removedResources, 1);
  assert.equal(diff.events.right.byStatus.failed, 1);
  assert.equal(diff.events.right.byStatus.cancelled, 1);
  assert.equal(diff.events.right.eventChain, 'broken');
  assert.equal(diff.events.right.corruptLines, 1);
  assert.equal(diff.businessSuccess, null);
});

test('run diff refuses the same run root', () => {
  const same = run('same');
  assert.throws(() => diffRuns({ left: same, right: same }), /RUN_DIFF_SAME_RUN/);
});
