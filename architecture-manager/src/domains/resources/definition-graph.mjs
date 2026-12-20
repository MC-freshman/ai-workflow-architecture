// Read-only definition projection for the composition view (方案 段D P-D1).
// Parses shared-repo definitions directly from YAML: ai-team/v1 team files and
// ai-workflow-definition/v2|v3 workflow files. Never writes; compiled artifacts
// are not used as a data source because they only exist for a few teams.
import { existsSync, readFileSync, readdirSync, realpathSync } from 'node:fs';
import { join, sep } from 'node:path';
import { parse as parseYaml } from 'yaml';

const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const ORCHESTRATOR = 'orchestrator';

function fail(code) {
  throw Object.assign(new Error(code), { code });
}

function readPointer(workspaceRoot, repo, id) {
  const pointerPath = join(workspaceRoot, repo, id, 'current.json');
  if (!existsSync(pointerPath)) return null;
  try {
    const pointer = JSON.parse(readFileSync(pointerPath, 'utf8'));
    return typeof pointer.version === 'string' ? pointer.version : null;
  } catch {
    return null;
  }
}

function agentVersion(workspaceRoot, agentId) {
  if (typeof agentId !== 'string' || !SAFE_ID.test(agentId)) return null;
  return readPointer(workspaceRoot, 'agent', agentId);
}

function toolDirectories(workspaceRoot) {
  const toolRoot = join(workspaceRoot, 'tool');
  if (!existsSync(toolRoot)) return [];
  return readdirSync(toolRoot, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => entry.name).sort();
}

export function listDefinitions({ workspaceRoot } = {}) {
  if (!workspaceRoot) fail('DEFINITION_INPUT_REQUIRED');
  const teams = [];
  const teamGroupVersion = readPointer(workspaceRoot, 'tool', 'team-group');
  if (teamGroupVersion) {
    const teamsDir = join(workspaceRoot, 'tool', 'team-group', 'versions', teamGroupVersion, 'teams');
    if (existsSync(teamsDir)) {
      for (const name of readdirSync(teamsDir).filter((file) => file.endsWith('.yaml')).sort()) {
        const id = name.slice(0, -5);
        if (!SAFE_ID.test(id)) continue;
        let displayName = null;
        let version = null;
        try {
          const doc = parseYaml(readFileSync(join(teamsDir, name), 'utf8'));
          if (doc && typeof doc === 'object') {
            displayName = typeof doc.displayName === 'string' ? doc.displayName : null;
            version = typeof doc.version === 'string' ? doc.version : null;
          }
        } catch {
          displayName = null;
        }
        teams.push({ id, version: version || teamGroupVersion, displayName, source: `tool/team-group/versions/${teamGroupVersion}/teams/${name}` });
      }
    }
  }
  const workflows = [];
  for (const name of toolDirectories(workspaceRoot)) {
    const version = readPointer(workspaceRoot, 'tool', name);
    if (!version) continue;
    const relative = `tool/${name}/versions/${version}/workflow.yaml`;
    if (!existsSync(join(workspaceRoot, relative))) continue;
    workflows.push({ id: name, version, source: relative });
  }
  return {
    schema: 'ai-definition-list/v1',
    teamGroupVersion,
    teams,
    workflows,
    counts: { teams: teams.length, workflows: workflows.length }
  };
}

function resolveSource(workspaceRoot, kind, id, version) {
  if (!workspaceRoot || !kind || !id) fail('DEFINITION_INPUT_REQUIRED');
  if (typeof id !== 'string' || !SAFE_ID.test(id)) fail('DEFINITION_PATH_ESCAPE');
  if (kind !== 'team' && kind !== 'workflow') fail('DEFINITION_INPUT_REQUIRED');
  const toolRoot = realpathSync(join(workspaceRoot, 'tool'));
  let relative;
  if (kind === 'team') {
    const resolved = version || readPointer(workspaceRoot, 'tool', 'team-group');
    if (!resolved) fail('DEFINITION_NOT_FOUND');
    relative = `tool/team-group/versions/${resolved}/teams/${id}.yaml`;
  } else {
    const resolved = version || readPointer(workspaceRoot, 'tool', id);
    if (!resolved) fail('DEFINITION_NOT_FOUND');
    relative = `tool/${id}/versions/${resolved}/workflow.yaml`;
  }
  const target = join(workspaceRoot, relative);
  if (!existsSync(target)) fail('DEFINITION_NOT_FOUND');
  const real = realpathSync(target);
  if (!real.startsWith(toolRoot + sep)) fail('DEFINITION_PATH_ESCAPE');
  return { relative, real };
}

function normalizeTeam(doc, workspaceRoot, diagnostics) {
  const graph = Array.isArray(doc.graph) ? doc.graph : [];
  const stageMap = doc.stages && typeof doc.stages === 'object' && !Array.isArray(doc.stages) ? doc.stages : {};
  const groups = [];
  const order = [];
  let groupIndex = 0;
  for (const item of graph) {
    if (!item || typeof item !== 'object') continue;
    if (typeof item.stage === 'string') {
      order.push({ id: item.stage, group: null });
      continue;
    }
    if (Array.isArray(item.group)) {
      groupIndex += 1;
      const groupId = `G${groupIndex}`;
      const members = item.group.filter((member) => typeof member === 'string');
      groups.push({ id: groupId, members, executor: ORCHESTRATOR });
      for (const member of members) order.push({ id: member, group: groupId });
    }
  }
  const known = new Set(Object.keys(stageMap));
  for (const entry of order) {
    if (!known.has(entry.id)) diagnostics.danglingGraphEntries.push(entry.id);
  }
  const stages = order.filter((entry) => known.has(entry.id)).map((entry) => {
    const raw = stageMap[entry.id] || {};
    return {
      id: entry.id,
      worker: typeof raw.worker === 'string' ? raw.worker : null,
      dependsOn: Array.isArray(raw.dependsOn) ? raw.dependsOn.filter((dep) => typeof dep === 'string') : [],
      outputs: typeof raw.outputs === 'string' ? raw.outputs : null,
      onFail: typeof raw.onFail === 'string' ? raw.onFail : null,
      maxIterations: typeof raw.maxIterations === 'number' ? raw.maxIterations : null,
      group: entry.group,
      topLevel: entry.group === null
    };
  });
  const roles = [];
  if (Array.isArray(doc.roles)) {
    for (const role of doc.roles) {
      if (!role || typeof role !== 'object' || typeof role.name !== 'string') continue;
      const agent = typeof role.agent === 'string' ? role.agent : null;
      const version = agent ? agentVersion(workspaceRoot, agent) : null;
      if (agent && !version) diagnostics.missingAgentPointers.push(agent);
      roles.push({
        name: role.name,
        agent,
        agentVersion: version,
        tools: Array.isArray(role.tools) ? role.tools.filter((tool) => typeof tool === 'string') : [],
        canWrite: role.canWrite === true,
        description: typeof role.description === 'string' ? role.description : null,
        derived: false
      });
    }
  } else {
    diagnostics.missingSections.push('roles');
  }
  if (groups.length > 0 && !roles.some((role) => role.name === ORCHESTRATOR)) {
    roles.push({
      name: ORCHESTRATOR,
      agent: null,
      agentVersion: null,
      tools: ['fanout', 'peer'],
      canWrite: false,
      description: '并行组执行者（编排适配器）：起子 run、收齐结果，不代写内容。',
      derived: true
    });
  }
  const gates = Array.isArray(doc.gates)
    ? doc.gates.filter((gate) => gate && typeof gate === 'object').map((gate) => ({
      stage: typeof gate.stage === 'string' ? gate.stage : null,
      type: typeof gate.type === 'string' ? gate.type : null,
      schema: typeof gate.schema === 'string' ? gate.schema : null
    }))
    : [];
  if (!Array.isArray(doc.gates)) diagnostics.missingSections.push('gates');
  const budget = doc.budget && typeof doc.budget === 'object' && !Array.isArray(doc.budget) ? doc.budget : null;
  if (!budget) diagnostics.missingSections.push('budget');
  return {
    roles,
    stages,
    groups,
    gates,
    budget,
    critique: doc.critique && typeof doc.critique === 'object' ? doc.critique : null,
    synthesis: doc.synthesis && typeof doc.synthesis === 'object' ? doc.synthesis : null,
    topLevelStages: stages.filter((stage) => stage.topLevel).map((stage) => stage.id)
  };
}

function normalizeWorkflow(doc, diagnostics) {
  const stages = [];
  if (Array.isArray(doc.stages)) {
    for (const stage of doc.stages) {
      if (!stage || typeof stage !== 'object' || typeof stage.id !== 'string') continue;
      stages.push({
        id: stage.id,
        worker: typeof stage.worker === 'string' ? stage.worker : null,
        action: typeof stage.action === 'string' ? stage.action : null,
        dependsOn: Array.isArray(stage.dependsOn) ? stage.dependsOn.filter((dep) => typeof dep === 'string') : [],
        outputs: typeof stage.outputs === 'string' ? stage.outputs : null,
        onFail: typeof stage.onFail === 'string' ? stage.onFail : null,
        maxIterations: typeof stage.maxIterations === 'number' ? stage.maxIterations : null,
        gates: Array.isArray(stage.gates) ? stage.gates.filter((gate) => typeof gate === 'string') : [],
        group: null,
        topLevel: true
      });
    }
  } else {
    diagnostics.missingSections.push('stages');
  }
  const gateDefinitions = doc.gateDefinitions && typeof doc.gateDefinitions === 'object' && !Array.isArray(doc.gateDefinitions) ? doc.gateDefinitions : {};
  const gates = Object.entries(gateDefinitions).map(([gateId, definition]) => ({
    stage: null,
    gateId,
    type: definition && typeof definition === 'object' && typeof definition.type === 'string' ? definition.type : null,
    schema: definition && typeof definition === 'object' && typeof definition.schema === 'string' ? definition.schema : null
  }));
  const workers = [...new Set(stages.map((stage) => stage.worker).filter(Boolean))];
  return {
    roles: [],
    workers,
    stages,
    groups: [],
    gates,
    budget: null,
    critique: null,
    synthesis: null,
    topLevelStages: stages.map((stage) => stage.id)
  };
}

export function inspectDefinition({ workspaceRoot, kind, id, version } = {}) {
  const source = resolveSource(workspaceRoot, kind, id, version);
  let doc;
  try {
    doc = parseYaml(readFileSync(source.real, 'utf8'));
  } catch (error) {
    fail('DEFINITION_PARSE_FAILED');
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) fail('DEFINITION_PARSE_FAILED');
  const schema = typeof doc.schema === 'string' ? doc.schema : null;
  const isTeam = schema === 'ai-team/v1';
  const isWorkflow = typeof schema === 'string' && schema.startsWith('ai-workflow');
  if (!isTeam && !isWorkflow) fail('DEFINITION_UNKNOWN_SCHEMA');
  const diagnostics = { missingSections: [], danglingGraphEntries: [], missingAgentPointers: [], schema };
  const body = isTeam ? normalizeTeam(doc, workspaceRoot, diagnostics) : normalizeWorkflow(doc, diagnostics);
  return {
    schema: 'ai-definition-graph/v1',
    kind: isTeam ? 'team' : 'workflow',
    id: typeof doc.id === 'string' ? doc.id : id,
    displayName: typeof doc.displayName === 'string' ? doc.displayName : null,
    version: typeof doc.version === 'string' ? doc.version : null,
    description: typeof doc.description === 'string' ? doc.description : null,
    agentVersionScope: 'current-pointer',
    source: source.relative,
    ...body,
    diagnostics
  };
}
