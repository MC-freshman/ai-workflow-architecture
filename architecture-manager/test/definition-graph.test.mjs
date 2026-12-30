// 方案 段D P-D1: definition projection — team yaml, workflow yaml, guards and defaults.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { listDefinitions, inspectDefinition } from '../src/domains/resources/definition-graph.mjs';

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-definition-'));
after(() => { fs.rmSync(root, { recursive: true, force: true }); });

function write(relative, content) {
  const target = path.join(root, relative);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, content);
  return target;
}

write('tool/team-group/registry.json', JSON.stringify({
  schema: 'ai-team-registry/v1',
  version: 1,
  teams: [
    { id: 'team-broken', path: 'team-broken', sha256: '000000000000', state: 'active', enabled: true },
    { id: 'team-minimal', path: 'team-minimal', sha256: '000000000000', state: 'active', enabled: true },
    { id: 'team-sw-dev', path: 'team-sw-dev', sha256: '000000000000', state: 'active', enabled: true }
  ]
}));
write('tool/registry.json', JSON.stringify({
  schema: 'ai-tool-registry/v2',
  version: 1,
  workflows: [
    { id: 'expert-task', path: 'expert-task', sha256: '000000000000', state: 'active', enabled: true },
    { id: 'team-sw-dev', path: 'team-sw-dev', sha256: '000000000000', state: 'active', enabled: true }
  ]
}));
write('agent/research-analyst/manifest.json', JSON.stringify({ schema: 'ai-agent/v2', id: 'research-analyst', version: '1.2.0' }));
write('agent/software-engineer/manifest.json', JSON.stringify({ schema: 'ai-agent/v2', id: 'software-engineer', version: '1.4.0' }));

const swDev = `schema: ai-team/v1
id: sw-dev
version: 1.0.0
displayName: 写软件团（5 人）
roles:
  - name: research
    agent: research-analyst
    tools: [repo-read, dep-query]
    canWrite: false
    description: 调研
  - name: implement
    agent: software-engineer
    tools: [repo-read, fs-write]
    canWrite: true
    description: 实现
graph:
  - stage: INTAKE
  - group: [RESEARCH, SPEC]
  - stage: SYNTHESIS
  - stage: REVIEW
stages:
  INTAKE: { worker: product }
  RESEARCH: { worker: research, dependsOn: [INTAKE] }
  SPEC: { worker: product, dependsOn: [INTAKE] }
  SYNTHESIS: { worker: product, dependsOn: [RESEARCH, SPEC] }
  REVIEW: { worker: audit, dependsOn: [SYNTHESIS], onFail: repair, maxIterations: 10 }
gates:
  - stage: SYNTHESIS
    type: output-schema
    schema: schemas/synthesis.schema.json
budget:
  perStage: 8000
  total: 120000
  maxRepair: 10
  warnAtPercent: 80
`;
write('tool/team-sw-dev/team.yaml', swDev);

write('tool/team-minimal/team.yaml', `schema: ai-team/v1
id: minimal
version: 0.1.0
roles: []
graph:
  - stage: ONLY
stages:
  ONLY: { worker: nobody }
`);

write('tool/team-broken/team.yaml', 'schema: ai-team/v1\nroles:\n  - name: x\n   agent: y\n');

write('tool/team-sw-dev/workflow.yaml', JSON.stringify({
  schema: 'ai-workflow-definition/v3',
  id: 'team-sw-dev',
  version: '1.0.0',
  stages: [{ id: 'INTAKE', action: 'prompt', worker: 'product', dependsOn: [] }],
  gateDefinitions: { 'gate-review': { type: 'output-schema' } }
}));

write('tool/expert-task/workflow.yaml', JSON.stringify({
  schema: 'ai-workflow-definition/v2',
  id: 'expert-task',
  version: '1.2.0',
  stages: [
    { id: 'WORK', action: 'prompt', worker: 'expert', dependsOn: [], gates: ['report-complete'] },
    { id: 'REPORT', action: 'prompt', worker: 'expert', dependsOn: ['WORK'] }
  ],
  gateDefinitions: { 'report-complete': { type: 'output-schema' }, 'work-integrity': { type: 'process' } }
}));

test('list counts teams and workflows from flat shared-repo registries', () => {
  const list = listDefinitions({ workspaceRoot: root });
  assert.equal(list.schema, 'ai-definition-list/v1');
  assert.equal(list.teamGroupVersion, null);
  assert.deepEqual(list.teams.map((team) => team.id), ['broken', 'minimal', 'sw-dev']);
  assert.equal(list.teams.find((team) => team.id === 'sw-dev').displayName, '写软件团（5 人）');
  assert.deepEqual(list.workflows.map((workflow) => workflow.id), ['expert-task', 'team-sw-dev']);
  assert.equal(list.workflows.find((w) => w.id === 'expert-task').version, '1.2.0');
  assert.deepEqual(list.counts, { teams: 3, workflows: 2 });
});

test('team projection: 5 top-level + group members, derived orchestrator, gates, budget, agent manifest label', () => {
  const graph = inspectDefinition({ workspaceRoot: root, kind: 'team', id: 'sw-dev' });
  assert.equal(graph.schema, 'ai-definition-graph/v1');
  assert.equal(graph.kind, 'team');
  assert.equal(graph.agentVersionScope, 'manifest-label');
  assert.deepEqual(graph.topLevelStages, ['INTAKE', 'SYNTHESIS', 'REVIEW']);
  assert.equal(graph.stages.length, 5);
  assert.deepEqual(graph.groups, [{ id: 'G1', members: ['RESEARCH', 'SPEC'], executor: 'orchestrator' }]);
  assert.equal(graph.roles.length, 3);
  assert.equal(graph.roles[2].name, 'orchestrator');
  assert.equal(graph.roles[2].derived, true);
  assert.equal(graph.roles.find((role) => role.name === 'research').agentVersion, '1.2.0');
  assert.equal(graph.roles.find((role) => role.name === 'implement').canWrite, true);
  assert.deepEqual(graph.gates, [{ stage: 'SYNTHESIS', type: 'output-schema', schema: 'schemas/synthesis.schema.json' }]);
  assert.equal(graph.budget.total, 120000);
  const review = graph.stages.find((stage) => stage.id === 'REVIEW');
  assert.equal(review.onFail, 'repair');
  assert.equal(review.maxIterations, 10);
  assert.deepEqual(graph.diagnostics.missingSections, []);
});

test('team without gates/budget records missing sections instead of guessing', () => {
  const graph = inspectDefinition({ workspaceRoot: root, kind: 'team', id: 'minimal' });
  assert.deepEqual(graph.gates, []);
  assert.equal(graph.budget, null);
  assert.ok(graph.diagnostics.missingSections.includes('gates'));
  assert.ok(graph.diagnostics.missingSections.includes('budget'));
  assert.equal(graph.groups.length, 0);
  assert.equal(graph.roles.length, 0);
});

test('workflow projection: no roles/groups, workers and gateDefinitions surfaced', () => {
  const graph = inspectDefinition({ workspaceRoot: root, kind: 'workflow', id: 'expert-task' });
  assert.equal(graph.kind, 'workflow');
  assert.deepEqual(graph.roles, []);
  assert.deepEqual(graph.groups, []);
  assert.deepEqual(graph.workers, ['expert']);
  assert.equal(graph.stages.length, 2);
  assert.deepEqual(graph.stages[0].gates, ['report-complete']);
  assert.deepEqual(graph.gates.map((gate) => gate.gateId).sort(), ['report-complete', 'work-integrity']);
});

test('guards: bad yaml, unknown schema, path escape, missing definition, missing input', () => {
  assert.throws(() => inspectDefinition({ workspaceRoot: root, kind: 'team', id: 'broken' }), (error) => error.code === 'DEFINITION_PARSE_FAILED');
  write('tool/team-alien/team.yaml', 'schema: something-else/v9\nid: alien\n');
  write('tool/team-group/registry.json', JSON.stringify({
    schema: 'ai-team-registry/v1',
    version: 1,
    teams: [
      { id: 'team-alien', path: 'team-alien', sha256: '000000000000', state: 'active', enabled: true },
      { id: 'team-broken', path: 'team-broken', sha256: '000000000000', state: 'active', enabled: true },
      { id: 'team-minimal', path: 'team-minimal', sha256: '000000000000', state: 'active', enabled: true },
      { id: 'team-sw-dev', path: 'team-sw-dev', sha256: '000000000000', state: 'active', enabled: true }
    ]
  }));
  assert.throws(() => inspectDefinition({ workspaceRoot: root, kind: 'team', id: 'alien' }), (error) => error.code === 'DEFINITION_UNKNOWN_SCHEMA');
  assert.throws(() => inspectDefinition({ workspaceRoot: root, kind: 'team', id: '../sw-dev' }), (error) => error.code === 'DEFINITION_PATH_ESCAPE');
  assert.throws(() => inspectDefinition({ workspaceRoot: root, kind: 'team', id: 'absent' }), (error) => error.code === 'DEFINITION_NOT_FOUND');
  assert.throws(() => inspectDefinition({ workspaceRoot: root, kind: 'team' }), (error) => error.code === 'DEFINITION_INPUT_REQUIRED');
  assert.throws(() => inspectDefinition({ workspaceRoot: root, kind: 'nope', id: 'sw-dev' }), (error) => error.code === 'DEFINITION_INPUT_REQUIRED');
  assert.throws(() => listDefinitions({}), (error) => error.code === 'DEFINITION_INPUT_REQUIRED');
});
