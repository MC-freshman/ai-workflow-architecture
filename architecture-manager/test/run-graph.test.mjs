// Feasibility proof for 方案-工作流可视化与搭建-20261205 P1: the run graph projection.
// Fixtures are built in tmpdir following the repo convention (see run-timeline.test.mjs);
// nothing is committed under test/fixtures and nothing is written outside tmpdir.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { inspectRunGraph } from '../src/domains/runs/run-graph.mjs';

const fixtureRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-run-graph-'));
after(() => { fs.rmSync(fixtureRoot, { recursive: true, force: true }); });

function writeRun(platformId, runId, { lock, state, events }) {
  const runRoot = path.join(fixtureRoot, platformId, 'runtime', 'runs', runId);
  fs.mkdirSync(runRoot, { recursive: true });
  if (lock !== undefined) fs.writeFileSync(path.join(runRoot, 'run-lock.json'), JSON.stringify(lock));
  if (state !== undefined) fs.writeFileSync(path.join(runRoot, 'state.json'), JSON.stringify(state));
  if (events !== undefined) {
    fs.writeFileSync(path.join(runRoot, 'events.jsonl'), events.map((e) => JSON.stringify(e)).join('\n') + '\n');
  }
  return { workspaceRoot: fixtureRoot, platformId, runId };
}

const graphSha = 'a'.repeat(64);
const successLock = {
  schemaVersion: 'ai-run-lock/v1.3',
  platform: 'workbuddy',
  runId: 'run-ok',
  execution: {
    expandedGraphSha256: graphSha,
    stages: [
      { id: 'INTAKE', action: 'prompt', dependsOn: [], requiredGates: [] },
      { id: 'RESEARCH', action: 'prompt', dependsOn: ['INTAKE'], requiredGates: [] },
      { id: 'SYNTHESIS', action: 'prompt', dependsOn: ['INTAKE', 'RESEARCH'], requiredGates: ['gate-synthesis'] },
      { id: 'CLOSURE', action: 'prompt', dependsOn: ['SYNTHESIS'], requiredGates: [] }
    ]
  }
};
const successState = {
  status: 'succeeded',
  activeAttempt: null,
  completed: [
    {
      stageId: 'INTAKE', attempt: 1,
      gates: [],
      outputs: [{ path: 'evidence/INTAKE/1/output.json', sha256: 'b'.repeat(64), size: 120 }]
    },
    {
      stageId: 'RESEARCH', attempt: 1,
      gates: [],
      outputs: [{ path: 'evidence/RESEARCH/1/output.json', sha256: 'c'.repeat(64), size: 80 }]
    },
    {
      stageId: 'SYNTHESIS', attempt: 1,
      gates: [{ gateId: 'gate-synthesis', status: 'pass', evidence: { path: 'evidence/SYNTHESIS/1/gate-gate-synthesis.json', sha256: 'd'.repeat(64), size: 152 } }],
      outputs: [{ path: 'evidence/SYNTHESIS/1/output.json', sha256: 'e'.repeat(64), size: 90 }]
    },
    { stageId: 'CLOSURE', attempt: 1, gates: [], outputs: [] }
  ]
};
const successEvents = [
  { sequence: 1, type: 'prepared', status: 'prepared', at: '2026-12-05T00:00:00Z', transactionId: 'tx-1', eventSha256: 'f1', previousEventSha256: null },
  { sequence: 2, type: 'result-accepted', status: 'running', at: '2026-12-05T00:01:00Z', transactionId: 'tx-1', eventSha256: 'f2', previousEventSha256: 'f1' }
];

writeRun('workbuddy', 'run-ok', { lock: successLock, state: successState, events: successEvents });

const failedLock = JSON.parse(JSON.stringify(successLock));
failedLock.runId = 'run-failed';
const failedState = {
  status: 'failed',
  error: 'REVIEW_BLOCKED: 1 defect present',
  activeAttempt: null,
  completed: successState.completed.filter((entry) => entry.stageId !== 'CLOSURE')
};
writeRun('workbuddy', 'run-failed', { lock: failedLock, state: failedState, events: successEvents });

writeRun('workbuddy', 'run-empty', { lock: { schemaVersion: 'ai-run-lock/v1.3', platform: 'workbuddy', runId: 'run-empty', execution: { expandedGraphSha256: graphSha, stages: [{ id: 'INTAKE', action: 'prompt', dependsOn: [] }] } } });

const danglingLock = JSON.parse(JSON.stringify(successLock));
danglingLock.runId = 'run-dangling';
danglingLock.execution.stages = [{ id: 'INTAKE', action: 'prompt', dependsOn: ['GHOST'] }];
writeRun('workbuddy', 'run-dangling', { lock: danglingLock, state: { status: 'running', activeAttempt: { stageId: 'INTAKE', attempt: 1 }, completed: [] } });

test('success fixture: five-value statuses, data-flow edges, hash passthrough, gate records', () => {
  const graph = inspectRunGraph({ workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: 'run-ok' });
  assert.equal(graph.schema, 'ai-run-graph/v1');
  assert.equal(graph.lockStatus, 'ok');
  assert.equal(graph.graphSha256, graphSha);
  assert.equal(graph.runStatus, 'succeeded');
  assert.equal(graph.nodes.length, 4);
  assert.deepEqual(graph.edges, [
    { from: 'INTAKE', to: 'RESEARCH' },
    { from: 'INTAKE', to: 'SYNTHESIS' },
    { from: 'RESEARCH', to: 'SYNTHESIS' },
    { from: 'SYNTHESIS', to: 'CLOSURE' }
  ]);
  assert.ok(graph.nodes.every((node) => node.status === 'completed' && node.statusSource === 'completed-record'));
  const synthesis = graph.nodes.find((node) => node.id === 'SYNTHESIS');
  assert.deepEqual(synthesis.requiredGates, ['gate-synthesis']);
  assert.equal(synthesis.gateRecords.length, 1);
  assert.equal(synthesis.gateRecords[0].status, 'pass');
  assert.equal(synthesis.gateRecords[0].evidence.path, 'evidence/SYNTHESIS/1/gate-gate-synthesis.json');
  assert.equal(graph.diagnostics.stageStatusInferred, 0);
  assert.equal(graph.diagnostics.eventChain, 'ok');
  const intake = graph.nodes.find((node) => node.id === 'INTAKE');
  assert.equal(intake.artifacts.length, 1);
  assert.equal(intake.artifacts[0].mediaType, 'json');
  assert.equal(intake.attempts, 1);
});

test('failed fixture: failed node is inferred, never all-pending, run error surfaces', () => {
  const graph = inspectRunGraph({ workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: 'run-failed' });
  const closure = graph.nodes.find((node) => node.id === 'CLOSURE');
  assert.equal(closure.status, 'failed');
  assert.equal(closure.statusSource, 'inferred');
  assert.ok(graph.nodes.some((node) => node.status === 'completed'));
  assert.notEqual(graph.nodes.every((node) => node.status === 'pending'), true);
  assert.equal(graph.error, 'REVIEW_BLOCKED: 1 defect present');
  assert.equal(graph.diagnostics.stageStatusInferred, 1);
});

test('empty fixture: lock only, no state file, no crash, all pending', () => {
  const graph = inspectRunGraph({ workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: 'run-empty' });
  assert.equal(graph.lockStatus, 'ok');
  assert.equal(graph.nodes.length, 1);
  assert.equal(graph.nodes[0].status, 'pending');
  assert.equal(graph.nodes[0].statusSource, 'inferred');
  assert.deepEqual(graph.edges, []);
  assert.deepEqual(graph.events, []);
  assert.equal(graph.diagnostics.corruptLines, 0);
  assert.equal(graph.diagnostics.eventChain, 'ok');
});

test('dangling dependsOn is counted, not emitted as an edge; active beats inferred', () => {
  const graph = inspectRunGraph({ workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: 'run-dangling' });
  assert.deepEqual(graph.edges, []);
  assert.equal(graph.diagnostics.danglingDependsOn, 1);
  assert.equal(graph.nodes[0].status, 'active');
  assert.equal(graph.nodes[0].statusSource, 'active-record');
});

test('missing lock degrades to a minimal graph instead of throwing', () => {
  const graph = inspectRunGraph({ workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: 'run-absent' });
  assert.equal(graph.lockStatus, 'missing');
  assert.deepEqual(graph.nodes, []);
  assert.deepEqual(graph.edges, []);
  assert.equal(graph.graphSha256, null);
});

test('input validation: missing input and path escape are rejected with codes', () => {
  assert.throws(() => inspectRunGraph({}), (error) => error.code === 'RUN_GRAPH_INPUT_REQUIRED');
  assert.throws(
    () => inspectRunGraph({ workspaceRoot: fixtureRoot, platformId: 'workbuddy', runId: '../run-ok' }),
    (error) => error.code === 'RUN_GRAPH_PATH_ESCAPE'
  );
});
