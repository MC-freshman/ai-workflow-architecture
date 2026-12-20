// Pure view model for the composition panel (方案 段D P-D2). It touches no DOM: node:test can
// verify the five elements (role bindings, parallel-group boxes, gates, repair loops, budget).
// NOTE on colours: ROLE_COLORS below does NOT hold literal colour values — it holds CSS custom
// property references (`var(--graph-role-N)`), which only resolve inside a real CSS context
// (browser / Electron renderer). The values live in styles/tokens.css and differ per theme, so
// callers must hand them to style/fill and must not compare or parse them as RGB/hex.
import { layoutGraph } from './run-graph-layout.mjs';

// 角色标识色（主题感知）：浅色与原硬编码值逐字相同，深色为无彩灰阶，
// 角色区分度改由亮度梯度承担，颜色取值集中在 styles/tokens.css。
const ROLE_COLORS = [
  'var(--graph-role-1)',
  'var(--graph-role-2)',
  'var(--graph-role-3)',
  'var(--graph-role-4)',
  'var(--graph-role-5)',
  'var(--graph-role-6)',
  'var(--graph-role-7)',
  'var(--graph-role-8)'
];

function colorFor(index) {
  return ROLE_COLORS[index % ROLE_COLORS.length];
}

export function buildDefinitionView(graph) {
  const source = graph && typeof graph === 'object' ? graph : {};
  const roles = Array.isArray(source.roles) ? source.roles : [];
  const stages = Array.isArray(source.stages) ? source.stages : [];
  const groups = Array.isArray(source.groups) ? source.groups : [];
  const gates = Array.isArray(source.gates) ? source.gates : [];
  const diagnostics = source.diagnostics && typeof source.diagnostics === 'object' ? source.diagnostics : {};
  const banners = [];
  for (const section of diagnostics.missingSections || []) {
    banners.push({ kind: 'warn', text: `定义缺少 ${section} 段，对应栏按空处理` });
  }
  for (const entry of diagnostics.danglingGraphEntries || []) {
    banners.push({ kind: 'warn', text: `graph 引用了未定义的阶段 ${entry}` });
  }
  for (const agent of diagnostics.missingAgentPointers || []) {
    banners.push({ kind: 'warn', text: `agent 指针缺失：${agent}（显示为未解析版本）` });
  }
  const roleIndex = new Map();
  roles.forEach((role, index) => { roleIndex.set(role.name, index); });
  const workers = Array.isArray(source.workers) ? source.workers : [];
  workers.forEach((worker, index) => { if (!roleIndex.has(worker)) roleIndex.set(worker, roles.length + index); });
  const gateByStage = new Map();
  for (const gate of gates) if (gate && typeof gate.stage === 'string') gateByStage.set(gate.stage, gate);
  const groupOf = new Map();
  for (const group of groups) for (const member of group.members || []) groupOf.set(member, group.id);

  const nodes = stages.map((stage) => {
    const worker = typeof stage.worker === 'string' ? stage.worker : null;
    const colorIndex = worker && roleIndex.has(worker) ? roleIndex.get(worker) : 0;
    const role = roles.find((entry) => entry.name === worker) || null;
    const gate = gateByStage.get(stage.id) || null;
    return {
      id: stage.id,
      worker,
      agent: role ? role.agent : null,
      agentVersion: role ? role.agentVersion : null,
      color: colorFor(colorIndex),
      group: groupOf.get(stage.id) || null,
      topLevel: stage.topLevel === true,
      dependsOn: Array.isArray(stage.dependsOn) ? stage.dependsOn : [],
      gate: gate ? { type: gate.type, schema: gate.schema } : null,
      repair: stage.onFail === 'repair' ? { maxIterations: stage.maxIterations ?? null } : null,
      outputs: stage.outputs || null
    };
  });
  const nodeIds = new Set(nodes.map((node) => node.id));
  const edges = [];
  for (const node of nodes) {
    for (const dep of node.dependsOn) {
      if (nodeIds.has(dep)) edges.push({ id: `${dep}->${node.id}`, from: dep, to: node.id });
    }
  }
  return {
    title: source.displayName || source.id || '未命名定义',
    subtitle: `${source.kind === 'team' ? '团队' : '工作流'} · ${source.id || '?'} · v${source.version || '?'}`,
    source: source.source || null,
    agentVersionScope: source.agentVersionScope || null,
    hideRoleBar: roles.length === 0,
    hideGroups: groups.length === 0,
    roles: roles.map((role, index) => ({
      name: role.name,
      agent: role.agent || null,
      agentVersion: role.agentVersion || null,
      tools: Array.isArray(role.tools) ? role.tools : [],
      canWrite: role.canWrite === true,
      derived: role.derived === true,
      description: role.description || null,
      color: colorFor(index)
    })),
    workers: workers.map((worker, index) => ({ name: worker, color: colorFor(roles.length + index) })),
    nodes,
    edges,
    groups: groups.map((group) => ({ id: group.id, members: group.members || [], executor: group.executor || null })),
    gates: gates.map((gate) => ({ stage: gate.stage || null, gateId: gate.gateId || null, type: gate.type || null, schema: gate.schema || null })),
    budget: source.budget && typeof source.budget === 'object' ? source.budget : null,
    banners,
    counts: { roles: roles.length, stages: nodes.length, topLevel: nodes.filter((node) => node.topLevel).length, groups: groups.length, gates: gates.length }
  };
}

export function layoutDefinitionView(view, options = {}) {
  const laid = layoutGraph({ nodes: view.nodes, edges: view.edges, ...options });
  const boxes = [];
  for (const group of view.groups) {
    const members = view.nodes.filter((node) => node.group === group.id && laid.positions[node.id]);
    if (members.length === 0) continue;
    const xs = members.map((node) => laid.positions[node.id].x);
    const ys = members.map((node) => laid.positions[node.id].y);
    const size = laid.nodeSize;
    boxes.push({
      id: group.id,
      label: `并行组 ${group.id}（${group.executor || 'orchestrator'} 执行）`,
      x: Math.min(...xs) - 16,
      y: Math.min(...ys) - 34,
      width: Math.max(...xs) + size.width - Math.min(...xs) + 32,
      height: Math.max(...ys) + size.height - Math.min(...ys) + 50
    });
  }
  return { positions: laid.positions, bounds: laid.bounds, nodeSize: laid.nodeSize, boxes };
}
