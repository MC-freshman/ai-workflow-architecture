// 方案 P2: pure layout + pure view model for the run graph panel.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { layoutGraph } from '../src/renderer/panels/run-graph-layout.mjs';
import { buildGraphView } from '../src/renderer/panels/run-graph-view.mjs';

const chain = {
  nodes: [{ id: 'INTAKE' }, { id: 'RESEARCH' }, { id: 'SYNTHESIS' }, { id: 'CLOSURE' }],
  edges: [
    { from: 'INTAKE', to: 'RESEARCH' },
    { from: 'INTAKE', to: 'SYNTHESIS' },
    { from: 'RESEARCH', to: 'SYNTHESIS' },
    { from: 'SYNTHESIS', to: 'CLOSURE' }
  ]
};

test('layout gives every node a finite position and a positive bounding box', () => {
  const laid = layoutGraph(chain);
  assert.equal(laid.ranked, 4);
  for (const id of ['INTAKE', 'RESEARCH', 'SYNTHESIS', 'CLOSURE']) {
    const position = laid.positions[id];
    assert.ok(position, id);
    assert.ok(Number.isFinite(position.x) && Number.isFinite(position.y), id);
  }
  assert.ok(laid.bounds.width > 0 && laid.bounds.height > 0);
});

test('layout keeps dependency order along the rank axis (LR default)', () => {
  const laid = layoutGraph(chain);
  assert.ok(laid.positions.INTAKE.x < laid.positions.RESEARCH.x);
  assert.ok(laid.positions.RESEARCH.x < laid.positions.SYNTHESIS.x);
  assert.ok(laid.positions.SYNTHESIS.x < laid.positions.CLOSURE.x);
});

test('layout ignores edges with unknown endpoints and tolerates empty input', () => {
  const laid = layoutGraph({ nodes: [{ id: 'A' }], edges: [{ from: 'A', to: 'GHOST' }] });
  assert.equal(laid.ranked, 1);
  const empty = layoutGraph({});
  assert.equal(empty.ranked, 0);
  assert.deepEqual(empty.positions, {});
});

test('view model: five states, inferred marker, gate split, hash passthrough', () => {
  const view = buildGraphView({
    lockStatus: 'ok',
    graphSha256: 'a'.repeat(64),
    runStatus: 'failed',
    error: 'REVIEW_BLOCKED: 1 defect present',
    diagnostics: { stageStatusInferred: 1, danglingDependsOn: 0 },
    nodes: [
      { id: 'INTAKE', action: 'prompt', status: 'completed', statusSource: 'completed-record', attempts: 1, requiredGates: [], gateRecords: [], artifacts: [{ path: 'evidence/INTAKE/1/output.json' }] },
      { id: 'SYNTHESIS', action: 'prompt', status: 'completed', statusSource: 'completed-record', attempts: 1, requiredGates: ['gate-synthesis'], gateRecords: [{ gateId: 'gate-synthesis', status: 'pass' }], artifacts: [] },
      { id: 'CLOSURE', action: 'prompt', status: 'failed', statusSource: 'inferred', attempts: 0, requiredGates: ['gate-closure'], gateRecords: [], artifacts: [] }
    ],
    edges: [{ from: 'INTAKE', to: 'SYNTHESIS' }, { from: 'SYNTHESIS', to: 'CLOSURE' }]
  });
  assert.equal(view.empty, false);
  assert.equal(view.graphSha256, 'a'.repeat(64));
  assert.equal(view.nodes.length, 3);
  assert.equal(view.nodes[2].statusLabel, '失败');
  assert.equal(view.nodes[2].inferred, true);
  assert.ok(view.nodes[2].className.includes('failed') && view.nodes[2].className.includes('inferred'));
  assert.equal(view.nodes[1].gates[0].declaredOnly, false);
  assert.equal(view.nodes[1].gates[0].status, 'pass');
  assert.equal(view.nodes[2].gates[0].declaredOnly, true);
  assert.equal(view.nodes[2].gates[0].status, null);
  assert.ok(view.banners.some((banner) => banner.kind === 'bad' && banner.text.includes('REVIEW_BLOCKED')));
  assert.ok(view.banners.some((banner) => banner.kind === 'warn' && banner.text.includes('推断')));
  assert.deepEqual(view.edges.map((edge) => edge.id), ['INTAKE->SYNTHESIS', 'SYNTHESIS->CLOSURE']);
});

test('view model: empty graph and unusable lock produce info/bad banners, not a crash', () => {
  const empty = buildGraphView({ lockStatus: 'ok', nodes: [], edges: [] });
  assert.equal(empty.empty, true);
  assert.ok(empty.banners.some((banner) => banner.kind === 'info'));
  const missing = buildGraphView({ lockStatus: 'missing' });
  assert.equal(missing.empty, true);
  assert.ok(missing.banners.some((banner) => banner.kind === 'bad' && banner.text.includes('missing')));
  const nothing = buildGraphView(null);
  assert.equal(nothing.empty, true);
  assert.deepEqual(nothing.nodes, []);
});
