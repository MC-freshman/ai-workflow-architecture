// 方案 段D P-D2: composition view model — five elements, group boxes, layout reuse.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildDefinitionView, layoutDefinitionView } from '../src/renderer/panels/definition-view.mjs';

const teamGraph = {
  schema: 'ai-definition-graph/v1',
  kind: 'team',
  id: 'sw-dev',
  displayName: '写软件团（5 人）',
  version: '1.0.0',
  agentVersionScope: 'current-pointer',
  source: 'tool/team-group/versions/1.2.0/teams/sw-dev.yaml',
  roles: [
    { name: 'research', agent: 'research-analyst', agentVersion: '1.2.0', tools: ['repo-read'], canWrite: false, description: '调研', derived: false },
    { name: 'implement', agent: 'software-engineer', agentVersion: '1.4.0', tools: ['fs-write'], canWrite: true, description: '实现', derived: false },
    { name: 'orchestrator', agent: null, agentVersion: null, tools: ['fanout'], canWrite: false, description: '编排', derived: true }
  ],
  stages: [
    { id: 'INTAKE', worker: 'implement', dependsOn: [], topLevel: true, group: null },
    { id: 'RESEARCH', worker: 'research', dependsOn: ['INTAKE'], topLevel: false, group: 'G1' },
    { id: 'SPEC', worker: 'research', dependsOn: ['INTAKE'], topLevel: false, group: 'G1' },
    { id: 'REVIEW', worker: 'implement', dependsOn: ['RESEARCH', 'SPEC'], topLevel: true, group: null, onFail: 'repair', maxIterations: 10 }
  ],
  groups: [{ id: 'G1', members: ['RESEARCH', 'SPEC'], executor: 'orchestrator' }],
  gates: [{ stage: 'REVIEW', type: 'output-schema', schema: 'schemas/critique.schema.json' }],
  budget: { perStage: 8000, total: 120000, maxRepair: 10, warnAtPercent: 80 },
  diagnostics: { missingSections: [], danglingGraphEntries: [], missingAgentPointers: [] }
};

test('team view: five elements, role colours, gate and repair on the right stage', () => {
  const view = buildDefinitionView(teamGraph);
  assert.equal(view.title, '写软件团（5 人）');
  assert.equal(view.hideRoleBar, false);
  assert.equal(view.hideGroups, false);
  assert.equal(view.counts.roles, 3);
  assert.equal(view.counts.topLevel, 2);
  assert.equal(view.counts.groups, 1);
  const review = view.nodes.find((node) => node.id === 'REVIEW');
  assert.equal(review.gate.type, 'output-schema');
  assert.deepEqual(review.repair, { maxIterations: 10 });
  assert.equal(review.agent, 'software-engineer');
  assert.equal(view.nodes.find((node) => node.id === 'RESEARCH').group, 'G1');
  assert.equal(view.roles[2].derived, true);
  assert.equal(view.roles[1].canWrite, true);
  assert.deepEqual(view.edges.map((edge) => edge.id).sort(), ['INTAKE->RESEARCH', 'INTAKE->SPEC', 'RESEARCH->REVIEW', 'SPEC->REVIEW']);
});

test('layout reuses dagre and derives one box per parallel group', () => {
  const view = buildDefinitionView(teamGraph);
  const laid = layoutDefinitionView(view);
  assert.equal(Object.keys(laid.positions).length, 4);
  assert.equal(laid.boxes.length, 1);
  assert.equal(laid.boxes[0].id, 'G1');
  assert.ok(laid.boxes[0].width > 0 && laid.boxes[0].height > 0);
  assert.ok(laid.boxes[0].x <= laid.positions.RESEARCH.x);
});

test('workflow view hides role bar and group boxes, keeps workers and gates', () => {
  const view = buildDefinitionView({
    kind: 'workflow', id: 'expert-task', version: '1.2.0',
    roles: [], workers: ['expert'],
    stages: [{ id: 'WORK', worker: 'expert', dependsOn: [], topLevel: true, gates: ['report-complete'] }, { id: 'REPORT', worker: 'expert', dependsOn: ['WORK'], topLevel: true }],
    groups: [], gates: [{ gateId: 'report-complete', stage: null, type: 'output-schema', schema: null }],
    budget: null,
    diagnostics: { missingSections: ['roles'], danglingGraphEntries: ['GHOST'], missingAgentPointers: ['ghost-agent'] }
  });
  assert.equal(view.hideRoleBar, true);
  assert.equal(view.hideGroups, true);
  assert.equal(view.workers.length, 1);
  assert.equal(view.gates[0].gateId, 'report-complete');
  assert.ok(view.banners.some((banner) => banner.text.includes('roles')));
  assert.ok(view.banners.some((banner) => banner.text.includes('GHOST')));
  assert.ok(view.banners.some((banner) => banner.text.includes('ghost-agent')));
  const laid = layoutDefinitionView(view);
  assert.equal(laid.boxes.length, 0);
});

test('empty or malformed input degrades to an empty view instead of throwing', () => {
  const view = buildDefinitionView(null);
  assert.equal(view.nodes.length, 0);
  assert.equal(view.hideRoleBar, true);
  assert.equal(view.budget, null);
  const laid = layoutDefinitionView(view);
  assert.deepEqual(laid.boxes, []);
});
