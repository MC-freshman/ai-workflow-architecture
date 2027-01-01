// 架构全景可视化：拓扑图 / 四表依赖图 / T3 编排图解析与路径边界。
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {
  readArchitectureTopology,
  readResourceDependencyGraph,
  parseT3OrchestrationGraph,
  readT3OrchestrationGraph,
  listT3GraphSources
} from '../src/domains/resources/architecture-topology.mjs';

const fixtureRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-arch-topo-'));
const outsideDir = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-arch-outside-'));
after(() => {
  fs.rmSync(fixtureRoot, { recursive: true, force: true });
  fs.rmSync(outsideDir, { recursive: true, force: true });
});

function write(root, relative, content) {
  const target = path.join(root, relative);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, typeof content === 'string' ? content : `${JSON.stringify(content, null, 2)}\n`);
  return target;
}

const clientMap = {
  schema: 'ai-client-map/v1',
  platforms: ['codebuddy', 'codex'],
  clients: [
    { client: 'codebuddy', platform: 'codebuddy', dispatch: 'runnable', status: 'active' },
    { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active' }
  ]
};
write(fixtureRoot, 'config/client-map.json', clientMap);

for (const id of ['environment-bridge', 'wf-kernel', 'wf-runner', 'wf-hub-mcp', 'harness-adapters']) {
  write(fixtureRoot, `tool/${id}/manifest.json`, { schema: 'ai-tool/v1', id, version: '1.0.0', entry: `${id}.py` });
}
write(fixtureRoot, 'tool/registry.json', {
  schema: 'ai-tool-registry/v2',
  version: 1,
  workflows: [
    { id: 'wf-alpha', path: 'wf-alpha', sha256: 'a'.repeat(64), state: 'active' },
    { id: 'wf-beta', path: 'wf-beta', sha256: 'b'.repeat(64), state: 'active' }
  ]
});
write(fixtureRoot, 'tool/team-group/registry.json', {
  schema: 'ai-team-registry/v1',
  version: 1,
  teams: [{ id: 'team-alpha', path: 'team-alpha', sha256: 'c'.repeat(64), state: 'active', enabled: true }]
});
write(fixtureRoot, 'agent/registry.json', {
  schema: 'ai-agent-registry/v1',
  version: 1,
  agents: [{ id: 'agent-x', path: 'agent-x', sha256: 'd'.repeat(64), state: 'active' }]
});
write(fixtureRoot, 'software/registry.json', {
  schema: 'ai-software-registry/v1',
  version: 1,
  software: [{ id: 'software-one', path: 'software-one', sha256: 'e'.repeat(64), state: 'active' }]
});
fs.mkdirSync(path.join(fixtureRoot, 'share', 'projects', 'demo'), { recursive: true });
fs.mkdirSync(path.join(fixtureRoot, 'share', 'memory'), { recursive: true });

/* ── 全景拓扑 ─────────────────────────────────────────────────── */

test('readArchitectureTopology builds the five-layer graph without an overlay and stays honest', () => {
  const graph = readArchitectureTopology({ workspaceRoot: fixtureRoot });
  assert.equal(graph.schema, 'ai-arch-topology/v1');
  assert.equal(graph.doctorOverlay, false);
  assert.deepEqual(graph.warnings, []);
  assert.equal(graph.counts.layers, 5);
  assert.equal(graph.counts.platforms, 2);
  assert.equal(graph.counts.clients, 2);
  assert.equal(graph.counts.registries, 4);
  // 1 orchestrator + 2 platforms + 2 clients + 5 tools + 4 registries + 2 share areas
  assert.equal(graph.counts.nodes, 16);
  assert.deepEqual(graph.layers.map((layer) => layer.id), ['L1', 'L2', 'L3', 'L4', 'L5']);
  const nodeIds = new Set(graph.nodes.map((node) => node.id));
  assert.equal(nodeIds.size, graph.nodes.length);
  for (const edge of graph.edges) {
    assert.ok(nodeIds.has(edge.from), `missing from ${edge.from}`);
    assert.ok(nodeIds.has(edge.to), `missing to ${edge.to}`);
  }
  // 未叠加体检：除缺失工具外一律 unverified，绝不标绿
  for (const node of graph.nodes) {
    assert.notEqual(node.state, 'ok', `${node.id} must not be ok without a doctor overlay`);
    assert.ok(!/[A-Za-z]:[\\/]/.test(node.id), `absolute path leaked into id ${node.id}`);
  }
  assert.equal(graph.nodes.find((node) => node.id === 'client:codebuddy').state, 'unverified');
  assert.equal(graph.nodes.find((node) => node.id === 'platform:codex').state, 'unverified');
  assert.equal(graph.nodes.find((node) => node.id === 'registry:tool').metrics.workflows, 2);
  assert.ok(graph.caveats.some((line) => line.includes('未叠加体检')));
});

test('readArchitectureTopology overlay maps doctor cells to worst-state per client and platform', () => {
  const okCell = { state: 'ok', label: 'ok' };
  const warnCell = { state: 'warn', label: 'warn' };
  const doctorReport = {
    clients: [
      {
        client: 'codebuddy',
        shellState: 'in-sync',
        cells: {
          clientPresent: okCell,
          shellInSync: okCell,
          noShadow: okCell,
          envHealthy: okCell,
          policyReady: okCell,
          mcpReachable: okCell,
          activationVerified: okCell
        },
        shadows: [],
        activationCard: { verified: true }
      },
      {
        client: 'codex',
        shellState: 'stale',
        cells: {
          clientPresent: { state: 'ok', label: 'ok' },
          shellInSync: warnCell,
          noShadow: { state: 'ok', label: 'ok' },
          envHealthy: { state: 'ok', label: 'ok' },
          policyReady: { state: 'ok', label: 'ok' },
          mcpReachable: { state: 'ok', label: 'ok' },
          activationVerified: { state: 'unverified', label: 'unverified' }
        },
        shadows: [{ root: '', path: 'x' }],
        activationCard: { verified: false }
      }
    ]
  };
  const graph = readArchitectureTopology({ workspaceRoot: fixtureRoot, doctorReport });
  assert.equal(graph.doctorOverlay, true);
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  assert.equal(byId.get('client:codebuddy').state, 'ok');
  assert.equal(byId.get('client:codebuddy').metrics.doctor.shadows, 0);
  // warn 优先于 unverified：平台取客户端最差状态
  assert.equal(byId.get('client:codex').state, 'warn');
  assert.equal(byId.get('platform:codex').state, 'warn');
  assert.equal(byId.get('platform:codebuddy').state, 'ok');
  assert.ok(byId.get('client:codebuddy').detail.includes('叠加'));
});

test('readArchitectureTopology rejects missing workspaceRoot and tolerates missing manifests', () => {
  assert.throws(() => readArchitectureTopology({}), /MISSING_INPUT/);
  const emptyRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-arch-empty-'));
  try {
    const graph = readArchitectureTopology({ workspaceRoot: emptyRoot });
    assert.ok(graph.warnings.some((line) => line.startsWith('manifest-missing:tool/wf-kernel')));
    assert.ok(graph.warnings.some((line) => line.startsWith('registry-missing:tool/registry.json')));
    assert.equal(graph.nodes.find((node) => node.id === 'tool:wf-kernel').state, 'fail');
    assert.equal(graph.counts.platforms, 0);
  } finally {
    fs.rmSync(emptyRoot, { recursive: true, force: true });
  }
});

/* ── 四表依赖图 ────────────────────────────────────────────────── */

test('readResourceDependencyGraph connects teams, embedded experts, agents, software and temporary refs', () => {
  write(fixtureRoot, 'tool/team-alpha/agents/embedded-one/manifest.json', {
    schema: 'ai-agent/v2',
    id: 'embedded-one',
    version: '1.0.0',
    workflows: ['wf-alpha', 'wf-ghost'],
    software: ['software-one']
  });
  write(fixtureRoot, 'tool/team-alpha/team-graph.json', {
    schema: 'ai-team-graph/v2',
    roles: [{ name: 'lead', agent: 'agent-x' }],
    software: ['software-one']
  });
  write(fixtureRoot, 'tool/team-alpha/peer-lock.json', { schema: 'ai-peer-lock/v1', peers: ['agent-x'] });
  write(fixtureRoot, 'agent/agent-x/manifest.json', {
    schema: 'ai-agent/v2',
    id: 'agent-x',
    version: '2.0.0',
    workflows: ['wf-beta']
  });
  write(fixtureRoot, 'agent/agent-x/tool-lock.json', { workflows: ['external-wf'], profiles: { fast: 'profile-a' } });
  write(fixtureRoot, 'software/software-one/manifest.json', {
    schema: 'ai-software/v1',
    id: 'software-one',
    version: '3.0.0',
    agents: ['agent-x'],
    teams: ['team-alpha']
  });

  const graph = readResourceDependencyGraph({ workspaceRoot: fixtureRoot });
  assert.equal(graph.schema, 'ai-resource-dep-graph/v1');
  assert.deepEqual(graph.warnings, []);
  assert.equal(graph.counts.teams, 1);
  assert.equal(graph.counts.embeddedAgents, 1);
  assert.equal(graph.counts.agents, 1);
  assert.equal(graph.counts.workflows, 2);
  assert.equal(graph.counts.software, 1);
  assert.equal(graph.counts.temporaryRefs, 2);
  assert.equal(graph.counts.temporaryCrossRepoEdges, 2);
  assert.equal(graph.counts.unregisteredWorkflowRefs, 1);
  assert.equal(graph.counts.nodes, 8);
  assert.equal(graph.counts.edges, 11);

  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  assert.equal(byId.get('embedded:team-alpha:embedded-one').state, 'ok');
  assert.equal(byId.get('temp:workflows:external-wf').state, 'warn');
  assert.equal(byId.get('temp:workflows:external-wf').kind, 'temporary-ref');
  assert.ok(!byId.get('embedded:team-alpha:embedded-one').path.startsWith(fixtureRoot));

  const edgeFor = (from, to, edgeKind) => graph.edges.find((edge) => edge.from === from && edge.to === to && edge.edgeKind === edgeKind);
  assert.ok(edgeFor('team:team-alpha', 'embedded:team-alpha:embedded-one', 'embeds'));
  assert.ok(edgeFor('embedded:team-alpha:embedded-one', 'workflow:wf-alpha', 'workflow'));
  assert.ok(edgeFor('embedded:team-alpha:embedded-one', 'software:software-one', 'uses-software'));
  assert.ok(edgeFor('team:team-alpha', 'agent:agent-x', 'role-binding'));
  assert.ok(edgeFor('team:team-alpha', 'agent:agent-x', 'peer-lock'));
  assert.ok(edgeFor('team:team-alpha', 'software:software-one', 'uses-software'));
  assert.ok(edgeFor('agent:agent-x', 'workflow:wf-beta', 'workflow'));
  assert.ok(edgeFor('agent:agent-x', 'temp:workflows:external-wf', 'temporary-cross-repo'));
  assert.ok(edgeFor('agent:agent-x', 'temp:profile:fast', 'temporary-cross-repo'));
  assert.ok(edgeFor('software:software-one', 'agent:agent-x', 'uses-agent'));
  assert.ok(edgeFor('software:software-one', 'team:team-alpha', 'uses-team'));
  // 未登记工作流仅计数不建边
  assert.equal(graph.edges.some((edge) => edge.to === 'workflow:wf-ghost'), false);
});

/* ── T3 编排图解析 ─────────────────────────────────────────────── */

const JSON_GRAPH = {
  schema: 'ai-t3-orchestration-graph/v1',
  graphId: 'p-json',
  title: 'JSON 编排示例',
  nodes: [
    { id: 'A', goal: 'A goal', writeScope: ['src/a'], bind: { end: 'codebuddy', client: 'codebuddy' } },
    { id: 'B', dependsOn: ['A'], goal: 'B goal', writeScope: ['src/b'], bind: { end: 'codebuddy', client: 'codex' } },
    { id: 'X', dependsOn: ['A'], goal: 'X goal', writeScope: ['src/shared'], bind: { end: 'codebuddy', client: 'ghost' } },
    { id: 'Y', dependsOn: ['A'], goal: 'Y goal', writeScope: ['src/shared/y'] },
    { id: 'C', dependsOn: ['A', 'missing'], goal: 'C goal', writeScope: ['src/c'], bind: { end: 'nope', client: 'codebuddy' } },
    { id: 'E', dependsOn: ['F'], goal: 'E goal', writeScope: ['src/e'] },
    { id: 'F', dependsOn: ['E'], goal: 'F goal', writeScope: ['src/f'] }
  ]
};

const MD_GRAPH = `# P42 实施 P 表

| 阶段 | 目标 | 前置 | 写域 | 退出门 | 端 |
| --- | --- | --- | --- | --- | --- |
| P0 | 盘点 | — | \`docs/\` | 读数齐全 | \`codebuddy / codebuddy\` |
| P1 | 施工 | P0 | \`src/app/\` | 测试全绿 | \`--end codebuddy --client codebuddy\` |
| P2 | 复核 | P0 | tool/x | 无回归 | codex |
`;

write(fixtureRoot, 'docs/graph-p7.json', JSON_GRAPH);
write(fixtureRoot, 'docs/table-p42.md', MD_GRAPH);
write(outsideDir, 'secret.md', MD_GRAPH);

test('parseT3OrchestrationGraph JSON: topology order, cycles, conflicts, invalid bindings and dangling deps', () => {
  const graph = parseT3OrchestrationGraph({ content: JSON.stringify(JSON_GRAPH), sourceName: 'inline.json', clientMap });
  assert.equal(graph.schema, 'ai-t3-orchestration-graph/v1');
  assert.equal(graph.format, 'json');
  assert.equal(graph.graphId, 'p-json');
  assert.equal(graph.title, 'JSON 编排示例');
  assert.equal(graph.counts.nodes, 7);
  // 4 条 A 出发的依赖边 + E/F 环上 2 条边 + 1 条写域冲突边
  assert.equal(graph.counts.edges, 7);
  assert.deepEqual(graph.topologicalOrder, ['A', 'B', 'X', 'Y', 'C']);
  assert.deepEqual(graph.readyNodes, ['A']);
  assert.deepEqual(graph.cycleNodes, ['E', 'F']);
  assert.equal(graph.levels.A, 0);
  assert.equal(graph.levels.B, 1);
  assert.equal(graph.levels.C, 1);

  assert.equal(graph.writeConflicts.length, 1);
  assert.equal(graph.writeConflicts[0].from, 'X');
  assert.equal(graph.writeConflicts[0].to, 'Y');
  assert.deepEqual(graph.writeConflicts[0].scope, ['src/shared', 'src/shared/y']);
  const conflictEdge = graph.edges.find((edge) => edge.edgeKind === 'write-conflict');
  assert.equal(conflictEdge.id, 'write-conflict:X->Y');

  assert.equal(graph.invalidBindings.length, 3);
  const reasons = new Map(graph.invalidBindings.map((item) => [item.nodeId, item.reason]));
  assert.equal(reasons.get('B'), 'platform-mismatch:codex@codex!=codebuddy');
  assert.equal(reasons.get('X'), 'unknown-client:ghost');
  assert.equal(reasons.get('C'), 'unknown-platform:nope');

  assert.deepEqual(graph.unresolvedDependencies, [{ nodeId: 'C', dependsOn: 'missing' }]);
  assert.deepEqual(graph.warnings, ['dangling-dependency:C->missing']);

  const nodeA = graph.nodes.find((node) => node.id === 'A');
  assert.equal(nodeA.ready, true);
  assert.equal(nodeA.level, 0);
  assert.equal(nodeA.status, 'pending');
  const nodeE = graph.nodes.find((node) => node.id === 'E');
  assert.equal(nodeE.cycle, true);
  assert.equal(graph.nodes.find((node) => node.id === 'X').conflicts.length, 1);
  // 可比较节点（A 是 X 的祖先）即使写域前缀重叠也不报冲突
  assert.deepEqual(graph.nodes.find((node) => node.id === 'A').conflicts, []);
});

test('parseT3OrchestrationGraph markdown: P table columns, bind cells and derived graphId', () => {
  const graph = parseT3OrchestrationGraph({ content: MD_GRAPH, sourceName: 'table-p42.md', format: 'auto', clientMap });
  assert.equal(graph.schema, 'ai-t3-orchestration-graph/v1');
  assert.equal(graph.format, 'markdown');
  assert.equal(graph.graphId, 'P42');
  assert.equal(graph.title, 'P42 实施 P 表');
  assert.deepEqual(graph.topologicalOrder, ['P0', 'P1', 'P2']);
  assert.deepEqual(graph.readyNodes, ['P0']);
  assert.equal(graph.edges.length, 2);
  assert.equal(graph.invalidBindings.length, 0);
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  assert.deepEqual(byId.get('P0').writeScope, ['docs']);
  assert.deepEqual(byId.get('P1').writeScope, ['src/app']);
  assert.deepEqual(byId.get('P0').bind, { end: 'codebuddy', client: 'codebuddy' });
  assert.deepEqual(byId.get('P1').bind, { end: 'codebuddy', client: 'codebuddy' });
  assert.deepEqual(byId.get('P2').bind, { end: 'codex', client: 'codex' });
  assert.equal(byId.get('P0').gate, '读数齐全');
  assert.equal(byId.get('P0').goal, '盘点');
});

test('parseT3OrchestrationGraph without clientMap warns instead of guessing bindings and flags incomplete binds', () => {
  const graph = parseT3OrchestrationGraph({ content: MD_GRAPH, sourceName: 'table-p42.md' });
  assert.ok(graph.warnings.includes('client-map-unavailable:bindings-not-validated'));
  assert.equal(graph.bindingsValidated, false);
  assert.equal(graph.invalidBindings.length, 1);
  assert.equal(graph.invalidBindings[0].nodeId, 'P2');
  assert.equal(graph.invalidBindings[0].reason, 'incomplete-bind');
});

test('parseT3OrchestrationGraph rejects non-string content and malformed JSON graphs', () => {
  assert.throws(() => parseT3OrchestrationGraph({ content: null }), /MISSING_INPUT/);
  assert.throws(() => parseT3OrchestrationGraph({ content: '{not json', format: 'json' }), (error) => error.code === 'T3_GRAPH_JSON_INVALID');
  assert.throws(() => parseT3OrchestrationGraph({ content: '{"nodes":{}}', format: 'json' }), (error) => error.code === 'T3_GRAPH_JSON_INVALID');
});

test('listT3GraphSources finds docs json and markdown graph candidates', () => {
  const result = listT3GraphSources({ workspaceRoot: fixtureRoot });
  assert.equal(result.schema, 'ai-t3-graph-sources/v1');
  const paths = result.sources.map((source) => source.path);
  assert.ok(paths.includes('docs/graph-p7.json'));
  assert.ok(paths.includes('docs/table-p42.md'));
  assert.equal(result.sources.find((source) => source.path === 'docs/graph-p7.json').format, 'json');
  assert.equal(result.sources.find((source) => source.path === 'docs/graph-p7.json').nodeCount, 7);
  assert.equal(result.sources.find((source) => source.path === 'docs/table-p42.md').format, 'markdown');
  assert.equal(result.sources.find((source) => source.path === 'docs/table-p42.md').nodeCount, 3);
});

test('readT3OrchestrationGraph reads workspace-relative files and normalizes Windows separators', () => {
  const graph = readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: 'docs/graph-p7.json' });
  assert.equal(graph.schema, 'ai-t3-orchestration-graph/v1');
  assert.equal(graph.relativePath, 'docs/graph-p7.json');
  assert.equal(graph.format, 'json');
  assert.equal(graph.counts.nodes, 7);
  assert.ok(Array.isArray(graph.candidateSources));
  assert.ok(graph.candidateSources.some((source) => source.path === 'docs/table-p42.md'));
  // clientMap 自动从 workspaceRoot 加载，无效绑定被识别
  assert.equal(graph.invalidBindings.length, 3);

  const markdown = readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: 'docs\\table-p42.md' });
  assert.equal(markdown.relativePath, 'docs/table-p42.md');
  assert.equal(markdown.format, 'markdown');
  assert.deepEqual(markdown.readyNodes, ['P0']);
});

test('readT3OrchestrationGraph enforces path boundaries and input errors', () => {
  const escape = (error) => error.code === 'T3_GRAPH_PATH_ESCAPE';
  assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: '../secret.md' }), escape);
  assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: 'docs/../../secret.md' }), escape);
  assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: path.join(outsideDir, 'secret.md') }), escape);
  assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: '/etc/passwd' }), escape);
  assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: '' }), /MISSING_INPUT/);
  assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: 'docs/missing.md' }), (error) => error.code === 'T3_GRAPH_NOT_FOUND');

  const link = path.join(fixtureRoot, 'docs', 'link-escape.md');
  let linked = false;
  try {
    fs.symlinkSync(path.join(outsideDir, 'secret.md'), link, 'file');
    linked = true;
  } catch {
    linked = false;
  }
  if (linked) {
    assert.throws(() => readT3OrchestrationGraph({ workspaceRoot: fixtureRoot, relativePath: 'docs/link-escape.md' }), escape);
  }
});

/* ── 盲审缺陷回归（D-01..D-12） ───────────────────────────────── */

const MAP54_MD = `# Map54 实施 P 表

| 端 | 生产主配置（相对本端 bridge 目录） | 顶层 executionBackend（相对 backends 目录） | 本端差异 |
| --- | --- | --- | --- |
| workbuddy | runner-config.json | native | 基线 |
| qoder | qoder-config.json | wsl | 差异 |
`;

const MAP103_MD = `# Map103 实施 P 表

| 阶段/切片 | 对应票 | 结构面 | 档位 | 手改预算 | 需当次授权 | 核心退出门（全绿才进下一片） |
| --- | --- | --- | --- | --- | --- | --- |
| **P0** | #104 | 只读 | — | 0 | 只读核验 | 基线核实 |
| **P-TAIL** | #115 | 另立 | 各异 | — | 单独授权 | 收敛完成 |
`;

const MAP78_MD = `# Map78 实施 P 表

| 阶段 | 核心内容 | 前置 | 需当次授权 | 风险 | 退出门（全绿才进下一步） | 状态 |
| --- | --- | --- | --- | --- | --- | --- |
| **P0** | 基线 | 无 | 只读+写 inbox/ | 低 | 清单完整 | 已完成 |
| **P1** | 契约 | P0 | 共享仓写入授权 | 中 | 单测通过 | 已完成 |
`;

const MAP67_MD = `# Map 67 实施 P 表

| 阶段 | 决策来源 | 工作内容 | 前置 | 需当次授权 | 验收门 | 当前状态 |
| --- | --- | --- | --- | --- | --- | --- |
| P0 | #67 | 勘误 | 无 | 票据授权 | 可回读 | 已完成 |
| P1 | #70 | 映射 | P0 | 配置授权 | 通过 | 已完成 |
| P2 | #71 | 统一 | P1 | 实现授权 | 通过 | 已完成 |
| P3a | #68 | 探针 | P2，只读测试工作区 | 工作区授权 | 通过 | 已完成 |
| P3 | #72 | 投射 | P2、P3a 通过 | 壳写入授权 | 通过 | 已完成 |
`;

write(fixtureRoot, 'docs/map54-实施P表-20261216.md', MAP54_MD);
write(fixtureRoot, 'docs/map103-实施P表-20261224.md', MAP103_MD);
write(fixtureRoot, 'docs/map78-实施P表-20261222.md', MAP78_MD);
write(fixtureRoot, 'docs/map67-实施P表-20261218.md', MAP67_MD);

test('D-01 findColumn ignores short ASCII aliases inside longer words (map54 bridge table is not a P-table)', () => {
  const graph = parseT3OrchestrationGraph({ content: MAP54_MD, sourceName: 'docs/map54-实施P表-20261216.md', clientMap });
  assert.equal(graph.counts.nodes, 0);
  assert.equal(graph.nodes.length, 0);
  const sources = listT3GraphSources({ workspaceRoot: fixtureRoot }).sources.map((source) => source.path);
  assert.ok(!sources.includes('docs/map54-实施P表-20261216.md'));
});

test('D-02 tables without a dependency column are not marked ready', () => {
  const graph = parseT3OrchestrationGraph({ content: MAP103_MD, sourceName: 'docs/map103-实施P表-20261224.md', clientMap });
  assert.equal(graph.counts.nodes, 2);
  assert.equal(graph.counts.ready, 0);
  assert.deepEqual(graph.readyNodes, []);
  assert.equal(graph.dependencyColumnPresent, false);
  assert.equal(graph.readinessEvaluated, false);
  assert.ok(graph.warnings.includes('no-dependency-column'));
  for (const node of graph.nodes) {
    assert.equal(node.ready, false);
    assert.equal(node.readinessEvaluated, false);
  }
});

test('D-03 self-dependency is a genuine cycle blocker', () => {
  const content = JSON.stringify({ schema: 'ai-t3-orchestration-graph/v1', nodes: [{ id: 'D', dependsOn: ['D'] }] });
  const graph = parseT3OrchestrationGraph({ content, format: 'json', clientMap });
  const nodeD = graph.nodes.find((node) => node.id === 'D');
  assert.equal(nodeD.cycle, true);
  assert.equal(nodeD.ready, false);
  assert.ok(!graph.topologicalOrder.includes('D'));
  assert.ok(graph.cycleNodes.includes('D'));
  assert.ok(graph.counts.cycles >= 1);
  assert.ok(graph.warnings.includes('self-dependency:D'));
});

test('D-04 cycle membership uses SCC and separates downstream blocked nodes', () => {
  const content = JSON.stringify({
    schema: 'ai-t3-orchestration-graph/v1',
    nodes: [
      { id: 'A', dependsOn: ['B'] },
      { id: 'B', dependsOn: ['A'] },
      { id: 'C', dependsOn: ['B'] }
    ]
  });
  const graph = parseT3OrchestrationGraph({ content, format: 'json', clientMap });
  assert.deepEqual(graph.cycleNodes, ['A', 'B']);
  assert.deepEqual(graph.blockedByCycleNodes, ['C']);
  const nodeC = graph.nodes.find((node) => node.id === 'C');
  assert.equal(nodeC.cycle, false);
  assert.equal(nodeC.blockedByCycle, true);
  assert.equal(nodeC.ready, false);
  assert.equal(graph.counts.cycles, 2);
});

test('D-08 markdown P-table authorization column is captured', () => {
  const graph = parseT3OrchestrationGraph({ content: MAP78_MD, sourceName: 'docs/map78-实施P表-20261222.md', clientMap });
  assert.equal(graph.counts.nodes, 2);
  for (const node of graph.nodes) {
    assert.equal(typeof node.authorization, 'string');
    assert.ok(node.authorization.length > 0, `${node.id} authorization should be populated`);
  }
  assert.equal(graph.nodes[0].authorization, '只读+写 inbox/');
});

test('D-09 prose inside dependency cells is filtered while unknown ID-shaped tokens still dangle', () => {
  const graph = parseT3OrchestrationGraph({ content: MAP67_MD, sourceName: 'docs/map67-实施P表-20261218.md', clientMap });
  assert.ok(!graph.warnings.some((warning) => /dangling-dependency/.test(warning)));
  assert.equal(graph.unresolvedDependencies.length, 0);
  const edgeKeys = new Set(graph.edges.filter((edge) => edge.kind === 'depends-on').map((edge) => `${edge.from}->${edge.to}`));
  assert.ok(edgeKeys.has('P2->P3a'));
  assert.ok(edgeKeys.has('P2->P3'));
  assert.ok(edgeKeys.has('P3a->P3'));

  const ghostMd = `# GHOST 表\n\n| 阶段 | 前置 |\n| --- | --- |\n| P0 | — |\n| P1 | GHOST 通过 |\n`;
  const withGhost = parseT3OrchestrationGraph({ content: ghostMd, sourceName: 'ghost.md', clientMap });
  assert.ok(withGhost.warnings.includes('dangling-dependency:P1->GHOST'));
});

test('D-10 enforces byte and node limits inside parse and keeps write-scope conflicts bucketed', () => {
  const tooLarge = 'x'.repeat(2 * 1024 * 1024 + 16);
  assert.throws(() => parseT3OrchestrationGraph({ content: tooLarge, format: 'markdown', clientMap }), (error) => error.code === 'T3_GRAPH_TOO_LARGE');
  const nodes = Array.from({ length: 1001 }, (_, index) => ({ id: `N${index}` }));
  assert.throws(() => parseT3OrchestrationGraph({ content: JSON.stringify({ nodes }), format: 'json', clientMap }), (error) => error.code === 'T3_GRAPH_TOO_MANY_NODES');
  const rows = ['# 大表', '', '| 阶段 | 前置 |', '| --- | --- |', ...Array.from({ length: 1001 }, (_, index) => `| P${index} | — |`)].join('\n');
  assert.throws(() => parseT3OrchestrationGraph({ content: rows, format: 'markdown', clientMap }), (error) => error.code === 'T3_GRAPH_TOO_MANY_NODES');

  const content = JSON.stringify({
    schema: 'ai-t3-orchestration-graph/v1',
    nodes: [
      { id: 'A', writeScope: ['src/a'] },
      { id: 'B', writeScope: ['src/a/sub'] },
      { id: 'C', writeScope: ['docs/x'] }
    ]
  });
  const graph = parseT3OrchestrationGraph({ content, format: 'json', clientMap });
  assert.equal(graph.writeConflicts.length, 1);
  assert.equal(graph.writeConflicts[0].from, 'A');
  assert.equal(graph.writeConflicts[0].to, 'B');
});

test('D-11 missing --end/--client is not fabricated and yields incomplete-bind', () => {
  const content = `# 绑定表

| 阶段 | 目标 | 前置 | 端 |
| --- | --- | --- | --- |
| P0 | 仅 end | — | --end codex |
| P1 | 仅 client | P0 | --client codex |
| P2 | 未知 client | P1 | --client ghost |
`;
  const graph = parseT3OrchestrationGraph({ content, sourceName: 'bind.md', clientMap });
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  assert.deepEqual(byId.get('P0').bind, { end: 'codex', client: null });
  assert.deepEqual(byId.get('P1').bind, { end: 'codex', client: 'codex' });
  assert.deepEqual(byId.get('P2').bind, { end: null, client: 'ghost' });
  const reasons = new Map(graph.invalidBindings.map((item) => [item.nodeId, item.reason]));
  assert.equal(reasons.get('P0'), 'incomplete-bind');
  assert.equal(reasons.has('P1'), false);
  assert.equal(reasons.get('P2'), 'incomplete-bind');
  assert.ok(!byId.get('P0').bind.end || byId.get('P0').bind.end === 'codex');
});

test('D-12 bindingsValidated reflects clientMap availability and layer description is dynamic', () => {
  const withMap = parseT3OrchestrationGraph({ content: MD_GRAPH, sourceName: 'table-p42.md', clientMap });
  assert.equal(withMap.bindingsValidated, true);
  const withoutMap = parseT3OrchestrationGraph({ content: MD_GRAPH, sourceName: 'table-p42.md' });
  assert.equal(withoutMap.bindingsValidated, false);
  const topo = readArchitectureTopology({ workspaceRoot: fixtureRoot });
  const l2 = topo.layers.find((layer) => layer.id === 'L2');
  assert.match(l2.description, /2 平台 \/ 2 客户端/);
});

test('R2-01/R2-02/R2-03 regressions: node_id headers, root writeScope conflicts, no-map incomplete-bind', () => {
  // R2-01: snake_case and kebab-case id headers still match while 'bridge' remains excluded
  const snake = parseT3OrchestrationGraph({
    content: '# Snake\n\n| node_id | goal | depends_on |\n| --- | --- | --- |\n| N1 | first | — |\n| N2 | second | N1 |\n',
    sourceName: 'snake.md',
    clientMap
  });
  assert.equal(snake.counts.nodes, 2);
  assert.deepEqual(snake.readyNodes, ['N1']);
  assert.deepEqual(snake.topologicalOrder, ['N1', 'N2']);
  const kebab = parseT3OrchestrationGraph({
    content: '# Kebab\n\n| stage-id | goal | depends-on |\n| --- | --- | --- |\n| S1 | only | — |\n',
    sourceName: 'kebab.md',
    clientMap
  });
  assert.equal(kebab.counts.nodes, 1);
  assert.deepEqual(kebab.readyNodes, ['S1']);

  // R2-02: repo-root markers (., ./, /, *, **) conflict with every non-empty parallel scope in both orders
  for (const rootToken of ['.', './', '/', '*', '**']) {
    const forward = parseT3OrchestrationGraph({
      content: JSON.stringify({ nodes: [{ id: 'A', writeScope: [rootToken] }, { id: 'B', writeScope: ['src/a'] }] }),
      format: 'json',
      clientMap
    });
    assert.equal(forward.writeConflicts.length, 1, `root token ${rootToken} vs src/a must conflict`);
    const reverse = parseT3OrchestrationGraph({
      content: JSON.stringify({ nodes: [{ id: 'A', writeScope: ['src/a'] }, { id: 'B', writeScope: [rootToken] }] }),
      format: 'json',
      clientMap
    });
    assert.equal(reverse.writeConflicts.length, 1, `src/a vs root token ${rootToken} must conflict`);
  }
  const disjoint = parseT3OrchestrationGraph({
    content: JSON.stringify({ nodes: [{ id: 'A', writeScope: ['docs'] }, { id: 'B', writeScope: ['src/a'] }] }),
    format: 'json',
    clientMap
  });
  assert.equal(disjoint.writeConflicts.length, 0);

  // R2-03: incomplete binds are flagged structurally even without clientMap
  const noMap = parseT3OrchestrationGraph({
    content: '# Bind\n\n| 阶段 | 前置 | 端 |\n| --- | --- | --- |\n| P0 | — | --end codex |\n| P1 | P0 | --client codex |\n',
    sourceName: 'nomap.md'
  });
  assert.equal(noMap.bindingsValidated, false);
  const reasons = new Map(noMap.invalidBindings.map((item) => [item.nodeId, item.reason]));
  assert.equal(reasons.get('P0'), 'incomplete-bind');
  assert.equal(reasons.get('P1'), 'incomplete-bind');
});
