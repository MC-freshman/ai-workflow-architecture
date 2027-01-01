// Panoramic architecture topology + resource dependency graph + T3 orchestration graph.
// Pure Node and read-only: no Electron imports, no absolute user paths in output IDs/labels.
import { existsSync, readFileSync, readdirSync, realpathSync, statSync } from 'node:fs';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';

const ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/i;
const MAX_GRAPH_BYTES = 2 * 1024 * 1024;
const MAX_GRAPH_NODES = 1000;
const ID_SHAPE_RE = /^[A-Za-z][A-Za-z0-9._-]*$/;

function fail(code, message = code) {
  const error = Error(message.startsWith(code) ? message : `${code}: ${message}`);
  error.code = code;
  return error;
}

function resolveRoot(workspaceRoot) {
  if (typeof workspaceRoot !== 'string' || !workspaceRoot) throw fail('MISSING_INPUT', 'workspaceRoot 必填');
  return resolve(workspaceRoot);
}

function readJson(root, rel) {
  const file = join(root, rel);
  if (!existsSync(file)) return { present: false, ok: false, value: null, error: 'missing' };
  try {
    return { present: true, ok: true, value: JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, '')), error: null };
  } catch (error) {
    return { present: true, ok: false, value: null, error: String(error?.message || error) };
  }
}

function listDirs(dir) {
  if (!existsSync(dir)) return [];
  try {
    return readdirSync(dir, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => entry.name).sort();
  } catch {
    return [];
  }
}

function tolerantClientMap(root) {
  const read = readJson(root, 'config/client-map.json');
  if (!read.ok || !read.value || typeof read.value !== 'object') return { map: null, error: read.error || 'invalid' };
  const { schema, platforms, clients } = read.value;
  if (schema !== 'ai-client-map/v1' || !Array.isArray(platforms) || !Array.isArray(clients)) {
    return { map: null, error: 'schema-invalid' };
  }
  const cleanPlatforms = platforms.filter((id) => typeof id === 'string');
  const cleanClients = clients.filter((row) => row && typeof row.client === 'string' && typeof row.platform === 'string');
  return { map: { schema, platforms: cleanPlatforms, clients: cleanClients }, error: null };
}

function readManifest(root, toolId) {
  const read = readJson(root, `tool/${toolId}/manifest.json`);
  if (!read.ok || !read.value || typeof read.value !== 'object') return null;
  return {
    id: read.value.id || toolId,
    version: typeof read.value.version === 'string' ? read.value.version : null,
    entry: typeof read.value.entry === 'string' ? read.value.entry : null,
    schema: typeof read.value.schema === 'string' ? read.value.schema : null
  };
}

function worstState(states) {
  const priority = { fail: 4, warn: 3, unverified: 2, ok: 1, 'n/a': 0 };
  let best = 'unverified';
  let bestScore = -1;
  for (const state of states) {
    const score = priority[state] ?? 0;
    if (score > bestScore) { best = state; bestScore = score; }
  }
  return best;
}

/* ── Panoramic topology ────────────────────────────────────────── */

export function readArchitectureTopology({ workspaceRoot, doctorReport } = {}) {
  const root = resolveRoot(workspaceRoot);
  const warnings = [];
  if (!existsSync(root) || !statSync(root).isDirectory()) {
    warnings.push('workspace-root-missing');
  }

  const clientRead = tolerantClientMap(root);
  if (!clientRead.map) warnings.push(`client-map-unavailable:${clientRead.error}`);
  const clientMap = clientRead.map || { platforms: [], clients: [] };

  const tools = {};
  for (const id of ['environment-bridge', 'wf-kernel', 'wf-runner', 'wf-hub-mcp', 'harness-adapters']) {
    tools[id] = readManifest(root, id);
    if (!tools[id]) warnings.push(`manifest-missing:tool/${id}/manifest.json`);
  }

  const registrySpecs = [
    { id: 'registry:tool', file: 'tool/registry.json', label: 'tool/registry.json', keys: ['skills', 'workflows', 'packs', 'tools', 'contracts', 'governance'], description: '工作流 / 技能 / 包 / 工具登记' },
    { id: 'registry:team-group', file: 'tool/team-group/registry.json', label: 'tool/team-group/registry.json', keys: ['teams'], description: '专家团管理表（第四张表）' },
    { id: 'registry:agent', file: 'agent/registry.json', label: 'agent/registry.json', keys: ['agents'], description: '独立专家登记表' },
    { id: 'registry:software', file: 'software/registry.json', label: 'software/registry.json', keys: ['software'], description: '软件配方登记表' }
  ];
  const registries = registrySpecs.map((spec) => {
    const read = readJson(root, spec.file);
    if (!read.ok) {
      warnings.push(`registry-${read.present ? 'invalid' : 'missing'}:${spec.file}`);
      return { id: spec.id, kind: 'registry', layer: 'L4', label: spec.label, subtitle: read.present ? '不可解析' : '缺失', state: read.present ? 'fail' : 'warn', metrics: {}, detail: spec.description };
    }
    const doc = read.value && typeof read.value === 'object' ? read.value : {};
    const metrics = {};
    for (const key of spec.keys) metrics[key] = Array.isArray(doc[key]) ? doc[key].length : 0;
    const bits = Object.entries(metrics).map(([key, count]) => `${key} ${count}`);
    return {
      id: spec.id,
      kind: 'registry',
      layer: 'L4',
      label: spec.label,
      subtitle: bits.join(' · ') || '已读取',
      state: 'unverified',
      metrics: { ...metrics, version: doc.version ?? null, schema: doc.schema ?? null },
      detail: spec.description
    };
  });

  const shareProjectsDirs = listDirs(join(root, 'share', 'projects')).filter((name) => !name.includes('.'));
  const shareMemoryDir = join(root, 'share', 'memory');
  const shareMemoryPresent = existsSync(shareMemoryDir) && statSync(shareMemoryDir).isDirectory();
  let shareMemoryFiles = 0;
  if (shareMemoryPresent) {
    try { shareMemoryFiles = readdirSync(shareMemoryDir).length; } catch { shareMemoryFiles = 0; }
  }
  const shareNodes = [
    {
      id: 'share:projects',
      kind: 'share-area',
      layer: 'L5',
      label: 'share/projects',
      subtitle: `${shareProjectsDirs.length} 个项目`,
      state: 'unverified',
      metrics: { projects: shareProjectsDirs.length },
      detail: '跨端项目状态 share/projects/<id>/state.json（仅元数据计数）'
    },
    {
      id: 'share:memory',
      kind: 'share-area',
      layer: 'L5',
      label: 'share/memory',
      subtitle: shareMemoryPresent ? `${shareMemoryFiles} 个条目` : '不存在',
      state: shareMemoryPresent ? 'unverified' : 'warn',
      metrics: { present: shareMemoryPresent, entries: shareMemoryFiles },
      detail: '共享记忆目录（仅计数，不读内容）'
    }
  ];

  const doctorClients = new Map();
  if (doctorReport && Array.isArray(doctorReport.clients)) {
    for (const row of doctorReport.clients) if (row && row.client) doctorClients.set(row.client, row);
  }
  const overlay = doctorClients.size > 0;

  const platformNodes = [];
  const clientNodes = [];
  const edges = [];
  const addEdge = (from, to, kind, extra = {}) => {
    edges.push({ id: `${kind}:${from}->${to}`, from, to, kind, edgeKind: kind, ...extra });
  };

  for (const platform of clientMap.platforms) {
    const platformClients = clientMap.clients.filter((row) => row.platform === platform);
    const states = [];
    for (const row of platformClients) {
      const doctorRow = doctorClients.get(row.client);
      let state = 'unverified';
      if (doctorRow?.cells) {
        const cellStates = Object.values(doctorRow.cells).map((item) => item?.state).filter(Boolean);
        state = worstState(cellStates);
      }
      states.push(state);
      const activationOk = doctorRow?.cells?.activationVerified?.state === 'ok';
      clientNodes.push({
        id: `client:${row.client}`,
        layer: 'L2',
        kind: 'client',
        label: row.client,
        subtitle: `${platform} · ${row.dispatch}${row.displayName ? ` · ${row.displayName}` : ''}`,
        state,
        metrics: {
          platform,
          dispatch: row.dispatch,
          status: row.status,
          doctor: doctorRow ? {
            shellState: doctorRow.shellState,
            inSync: doctorRow.cells?.shellInSync?.label || null,
            shadows: doctorRow.shadows?.length || 0,
            activation: doctorRow.cells?.activationVerified?.label || null
          } : null
        },
        detail: overlay
          ? (activationOk ? '体检读数已叠加；激活已验证。' : '体检读数已叠加；未验证项见多端矩阵。')
          : '未叠加实时体检：健康状态为 unverified。'
      });
      addEdge(`platform:${platform}`, `client:${row.client}`, row.dispatch === 'delegated' ? 'delegates' : row.dispatch === 'cli' ? 'dispatches' : 'orchestrates', {
        dashed: row.dispatch === 'delegated',
        label: row.dispatch
      });
    }
    const platformState = overlay && states.length ? worstState(states) : 'unverified';
    platformNodes.push({
      id: `platform:${platform}`,
      layer: 'L2',
      kind: 'platform',
      label: platform,
      subtitle: `${platformClients.length} 个客户端`,
      state: platformState,
      metrics: { clients: platformClients.map((row) => row.client) },
      detail: `平台目录 ${platform}/（仅元数据；不读取 runtime/ 内容）`
    });
    addEdge('orchestrator:t3', `platform:${platform}`, 'orchestrates', { label: '编排平台' });
  }

  const toolNodes = Object.values(tools).map((manifest, index) => {
    const id = ['environment-bridge', 'wf-kernel', 'wf-runner', 'wf-hub-mcp', 'harness-adapters'][index];
    const present = Boolean(manifest);
    return {
      id: `tool:${id}`,
      layer: 'L3',
      kind: 'tool',
      label: id,
      subtitle: present ? `v${manifest.version || '?'}${manifest.entry ? ` · ${manifest.entry}` : ''}` : 'manifest 缺失',
      state: present ? 'unverified' : 'fail',
      metrics: present ? { version: manifest.version, entry: manifest.entry, schema: manifest.schema } : {},
      detail: present ? '工具清单可读；运行健康需由宿主会话实测。' : '缺少 tool/<id>/manifest.json。'
    };
  });

  for (const platform of clientMap.platforms) addEdge(`platform:${platform}`, 'tool:environment-bridge', 'dispatches');
  addEdge('tool:environment-bridge', 'tool:wf-kernel', 'dispatches');
  addEdge('tool:wf-kernel', 'tool:wf-runner', 'dispatches');
  addEdge('tool:wf-hub-mcp', 'tool:environment-bridge', 'reads');
  for (const platform of clientMap.platforms) addEdge('tool:harness-adapters', `platform:${platform}`, 'dispatches');
  for (const registryId of ['registry:tool', 'registry:team-group', 'registry:agent']) addEdge('tool:wf-kernel', registryId, 'reads');
  addEdge('tool:wf-runner', 'registry:tool', 'reads');
  addEdge('tool:harness-adapters', 'registry:tool', 'reads');
  addEdge('tool:wf-hub-mcp', 'registry:agent', 'reads');
  addEdge('tool:wf-kernel', 'share:projects', 'persists');
  addEdge('tool:environment-bridge', 'share:projects', 'persists');
  addEdge('orchestrator:t3', 'share:projects', 'reads');

  const orchestratorNode = {
    id: 'orchestrator:t3',
    layer: 'L1',
    kind: 'orchestrator',
    label: 'T3 Code 跨端编排',
    subtitle: '调度 / 图执行（调度器未实现）',
    state: 'unverified',
    metrics: { schedulerImplemented: false, documented: existsSync(join(root, 'docs', 'T3Code-跨端编排说明-20261229.md')) },
    detail: '说明文档声明目标形态：T3 读 P 表图、判 ready、选端开会话；当前仓库未实现调度器。'
  };

  const allNodes = [orchestratorNode, ...platformNodes, ...clientNodes, ...toolNodes, ...registries, ...shareNodes];
  const nodeIds = new Set(allNodes.map((node) => node.id));
  const cleanEdges = edges.filter((edge) => nodeIds.has(edge.from) && nodeIds.has(edge.to));
  const layers = [
    { id: 'L1', label: 'L1 编排层', description: 'T3 Code 跨端编排（声明态）', nodeIds: [orchestratorNode.id] },
    { id: 'L2', label: 'L2 平台与客户端', description: `${platformNodes.length} 平台 / ${clientNodes.length} 客户端（client-map 单一源）`, nodeIds: [...platformNodes, ...clientNodes].map((node) => node.id) },
    { id: 'L3', label: 'L3 桥与内核', description: '环境桥 / 内核 / 执行器 / MCP / Harness 适配', nodeIds: toolNodes.map((node) => node.id) },
    { id: 'L4', label: 'L4 四张管理表', description: '工具 / 专家团 / 专家 / 软件登记表', nodeIds: registries.map((node) => node.id) },
    { id: 'L5', label: 'L5 共享交接区', description: '跨端项目状态与共享记忆（只计元数据）', nodeIds: shareNodes.map((node) => node.id) }
  ];

  return {
    schema: 'ai-arch-topology/v1',
    generatedAt: new Date().toISOString(),
    doctorOverlay: overlay,
    counts: {
      layers: layers.length,
      nodes: allNodes.length,
      edges: cleanEdges.length,
      platforms: platformNodes.length,
      clients: clientNodes.length,
      registries: registries.length
    },
    layers,
    nodes: allNodes,
    edges: cleanEdges,
    warnings,
    caveats: [
      overlay ? '健康状态来自本次叠加的 multi-end doctor 读数。' : '未叠加体检：所有节点的健康状态均为 unverified。',
      '只读元数据；未读取任何平台 runtime/ 内容。'
    ]
  };
}

/* ── Flat four-table dependency graph ──────────────────────────── */

function arrayOf(value) {
  return Array.isArray(value) ? value.filter((item) => typeof item === 'string' && item) : [];
}

function tempRefsFromLock(root, relDir) {
  const read = readJson(root, `${relDir}/tool-lock.json`);
  if (!read.ok || !read.value || typeof read.value !== 'object') return { present: read.present, refs: [], profiles: [] };
  const refs = [];
  for (const section of ['workflows', 'skills', 'packs', 'agents']) {
    for (const ref of arrayOf(read.value[section])) refs.push({ section, ref });
  }
  const profiles = [];
  if (read.value.profiles && typeof read.value.profiles === 'object' && !Array.isArray(read.value.profiles)) {
    for (const [key, value] of Object.entries(read.value.profiles)) profiles.push({ key, value: String(value || '') });
  }
  return { present: true, refs, profiles };
}

export function readResourceDependencyGraph({ workspaceRoot } = {}) {
  const root = resolveRoot(workspaceRoot);
  const warnings = [];
  const nodes = [];
  const edges = [];
  const nodeIndex = new Map();
  const edgeKeys = new Set();

  const addNode = (node) => {
    if (nodeIndex.has(node.id)) return nodeIndex.get(node.id);
    nodeIndex.set(node.id, node);
    nodes.push(node);
    return node;
  };
  const addEdge = (from, to, edgeKind, extra = {}) => {
    if (!nodeIndex.has(from) || !nodeIndex.has(to)) return;
    const key = `${edgeKind}:${from}->${to}`;
    if (edgeKeys.has(key)) return;
    edgeKeys.add(key);
    edges.push({ id: key, from, to, edgeKind, ...extra });
  };

  const teamReg = readJson(root, 'tool/team-group/registry.json');
  const agentReg = readJson(root, 'agent/registry.json');
  const toolReg = readJson(root, 'tool/registry.json');
  const softwareReg = readJson(root, 'software/registry.json');
  if (!teamReg.ok) warnings.push(`team-registry-${teamReg.present ? 'invalid' : 'missing'}`);
  if (!agentReg.ok) warnings.push(`agent-registry-${agentReg.present ? 'invalid' : 'missing'}`);
  if (!toolReg.ok) warnings.push(`tool-registry-${toolReg.present ? 'invalid' : 'missing'}`);
  if (!softwareReg.ok) warnings.push(`software-registry-${softwareReg.present ? 'invalid' : 'missing'}`);

  const teams = teamReg.ok && Array.isArray(teamReg.value?.teams) ? teamReg.value.teams.filter((row) => row && ID_RE.test(row.id || '')) : [];
  const agents = agentReg.ok && Array.isArray(agentReg.value?.agents) ? agentReg.value.agents.filter((row) => row && ID_RE.test(row.id || '')) : [];
  const workflows = toolReg.ok && Array.isArray(toolReg.value?.workflows) ? toolReg.value.workflows.filter((row) => row && ID_RE.test(row.id || '')) : [];
  const software = softwareReg.ok && Array.isArray(softwareReg.value?.software) ? softwareReg.value.software.filter((row) => row && ID_RE.test(row.id || '')) : [];

  const agentIdSet = new Set(agents.map((row) => row.id));
  const workflowIdSet = new Set(workflows.map((row) => row.id));
  const softwareIdSet = new Set(software.map((row) => row.id));

  // Independent agents
  for (const row of agents) {
    const manifest = readJson(root, `agent/${row.path || row.id}/manifest.json`);
    const version = manifest.ok && typeof manifest.value?.version === 'string' ? manifest.value.version : null;
    addNode({
      id: `agent:${row.id}`,
      kind: 'agent',
      label: row.id,
      subtitle: `独立专家${version ? ` · v${version}` : ''}`,
      group: 'agent',
      sha: typeof row.sha256 === 'string' ? row.sha256 : null,
      path: `agent/${row.path || row.id}`,
      state: row.state === 'active' ? 'ok' : 'warn',
      metrics: { version, enabled: row.enabled !== false, state: row.state ?? null }
    });
  }

  // Workflows (registered only; bounded to tool registry entries)
  for (const row of workflows) {
    const manifest = readJson(root, `tool/${row.path || row.id}/manifest.json`);
    const version = manifest.ok && typeof manifest.value?.version === 'string' ? manifest.value.version : null;
    addNode({
      id: `workflow:${row.id}`,
      kind: 'workflow',
      label: row.id,
      subtitle: `工作流${version ? ` · v${version}` : ''}`,
      group: 'workflow',
      sha: typeof row.sha256 === 'string' ? row.sha256 : null,
      path: `tool/${row.path || row.id}`,
      state: row.state === 'active' ? 'ok' : 'warn',
      metrics: { version, kind: row.kind ?? 'workflow', invocable: row.invocable === true }
    });
  }

  // Software recipes
  for (const row of software) {
    const manifest = readJson(root, `software/${row.path || row.id}/manifest.json`);
    const version = manifest.ok && typeof manifest.value?.version === 'string' ? manifest.value.version : null;
    addNode({
      id: `software:${row.id}`,
      kind: 'software',
      label: row.id,
      subtitle: `软件配方${version ? ` · v${version}` : ''}`,
      group: 'software',
      sha: typeof row.sha256 === 'string' ? row.sha256 : null,
      path: `software/${row.path || row.id}`,
      state: row.state === 'active' ? 'ok' : 'warn',
      metrics: { version, kind: row.kind ?? null, invocable: row.invocable === true }
    });
  }

  const unregisteredRefs = new Set();
  const addWorkflowRefs = (sourceNodeId, manifestPath, relDir) => {
    const read = readJson(root, manifestPath);
    if (!read.ok || !read.value || typeof read.value !== 'object') return;
    const refs = new Set();
    for (const wf of arrayOf(read.value.workflows)) refs.add(wf);
    if (typeof read.value.runnerWorkflow === 'string' && read.value.runnerWorkflow) refs.add(read.value.runnerWorkflow);
    for (const wf of refs) {
      if (!workflowIdSet.has(wf)) {
        unregisteredRefs.add(wf);
        continue;
      }
      addEdge(sourceNodeId, `workflow:${wf}`, 'workflow');
    }
    for (const key of ['software', 'usesSoftware', 'requiresSoftware']) {
      for (const sid of arrayOf(read.value[key])) {
        if (!softwareIdSet.has(sid)) {
          warnings.push(`unregistered-software:${sid}@${manifestPath}`);
          continue;
        }
        addEdge(sourceNodeId, `software:${sid}`, 'uses-software');
      }
    }
    void relDir;
  };

  const addTempRefs = (sourceNodeId, relDir) => {
    const lock = tempRefsFromLock(root, relDir);
    for (const { section, ref } of lock.refs) {
      const id = `temp:${section}:${ref}`;
      addNode({
        id,
        kind: 'temporary-ref',
        label: ref,
        subtitle: `临时跨仓授权 · ${section}`,
        group: 'temporary',
        sha: null,
        path: null,
        state: 'warn',
        metrics: { section, ref }
      });
      addEdge(sourceNodeId, id, 'temporary-cross-repo', { section, ref });
    }
    for (const { key, value } of lock.profiles) {
      const id = `temp:profile:${key}`;
      addNode({
        id,
        kind: 'temporary-ref',
        label: key,
        subtitle: `临时跨仓 profile · ${value || '—'}`,
        group: 'temporary',
        sha: null,
        path: null,
        state: 'warn',
        metrics: { section: 'profiles', ref: key, target: value }
      });
      addEdge(sourceNodeId, id, 'temporary-cross-repo', { section: 'profiles', ref: key });
    }
  };

  // Teams + embedded experts
  for (const row of teams) {
    const teamId = row.id;
    const teamRel = `tool/${row.path || teamId}`;
    addNode({
      id: `team:${teamId}`,
      kind: 'team',
      label: teamId,
      subtitle: `专家团${row.enabled === false ? ' · 已停用' : ''}`,
      group: 'team',
      sha: typeof row.sha256 === 'string' ? row.sha256 : null,
      path: teamRel,
      state: row.state === 'active' && row.enabled !== false ? 'ok' : 'warn',
      metrics: { embedded: 0, peers: 0, agents: 0 }
    });

    const embeddedRoot = join(root, teamRel, 'agents');
    for (const name of listDirs(embeddedRoot)) {
      if (!ID_RE.test(name)) continue;
      const manifestRel = `${teamRel}/agents/${name}/manifest.json`;
      const manifest = readJson(root, manifestRel);
      if (!manifest.ok) {
        warnings.push(`embedded-manifest-invalid:${manifestRel}`);
        continue;
      }
      const agentId = typeof manifest.value?.id === 'string' ? manifest.value.id : name;
      const version = typeof manifest.value?.version === 'string' ? manifest.value.version : null;
      const embeddedId = `embedded:${teamId}:${name}`;
      addNode({
        id: embeddedId,
        kind: 'embedded-agent',
        label: name,
        subtitle: `内嵌专家${version ? ` · v${version}` : ''}`,
        group: 'embedded',
        sha: typeof manifest.value?.integrity?.sha256 === 'string' ? manifest.value.integrity.sha256 : null,
        path: `${teamRel}/agents/${name}`,
        state: 'ok',
        metrics: { teamId, agentId, version, local: !agentIdSet.has(agentId) }
      });
      addEdge(`team:${teamId}`, embeddedId, 'embeds');
      if (agentIdSet.has(agentId)) addEdge(embeddedId, `agent:${agentId}`, 'binds-independent');
      addWorkflowRefs(embeddedId, manifestRel, `${teamRel}/agents/${name}`);
      addTempRefs(embeddedId, `${teamRel}/agents/${name}`);
    }

    const teamGraph = readJson(root, `${teamRel}/team-graph.json`);
    if (teamGraph.ok && Array.isArray(teamGraph.value?.roles)) {
      for (const role of teamGraph.value.roles) {
        const agentId = typeof role?.agent === 'string' ? role.agent : null;
        if (agentId && agentIdSet.has(agentId)) addEdge(`team:${teamId}`, `agent:${agentId}`, 'role-binding', { role: role.name || null });
      }
    }
    const peerLock = readJson(root, `${teamRel}/peer-lock.json`);
    if (peerLock.ok && Array.isArray(peerLock.value?.peers)) {
      for (const peer of peerLock.value.peers) {
        if (typeof peer !== 'string' || !agentIdSet.has(peer)) continue;
        addEdge(`team:${teamId}`, `agent:${peer}`, 'peer-lock');
      }
    }
    for (const key of ['software', 'usesSoftware', 'requiresSoftware']) {
      for (const sid of arrayOf(teamGraph.ok ? teamGraph.value?.[key] : null)) {
        if (softwareIdSet.has(sid)) addEdge(`team:${teamId}`, `software:${sid}`, 'uses-software');
      }
    }
  }

  // Independent agents: workflows + temporary cross-repo locks
  for (const row of agents) {
    const relDir = `agent/${row.path || row.id}`;
    addWorkflowRefs(`agent:${row.id}`, `${relDir}/manifest.json`, relDir);
    addTempRefs(`agent:${row.id}`, relDir);
  }
  // Software recipes may also declare agent/team links (optional, fixture friendly)
  for (const row of software) {
    const relManifest = `software/${row.path || row.id}/manifest.json`;
    const read = readJson(root, relManifest);
    if (!read.ok || !read.value) continue;
    for (const key of ['agents', 'requiresAgents']) {
      for (const aid of arrayOf(read.value[key])) {
        if (agentIdSet.has(aid)) addEdge(`software:${row.id}`, `agent:${aid}`, 'uses-agent');
      }
    }
    for (const key of ['teams', 'requiresTeams']) {
      for (const tid of arrayOf(read.value[key])) {
        if (teams.some((team) => team.id === tid)) addEdge(`software:${row.id}`, `team:${tid}`, 'uses-team');
      }
    }
  }

  edges.sort((a, b) => a.id.localeCompare(b.id));
  nodes.sort((a, b) => a.id.localeCompare(b.id));
  const temporaryCrossRepoEdges = edges.filter((edge) => edge.edgeKind === 'temporary-cross-repo').length;
  return {
    schema: 'ai-resource-dep-graph/v1',
    generatedAt: new Date().toISOString(),
    counts: {
      teams: teams.length,
      embeddedAgents: nodes.filter((node) => node.kind === 'embedded-agent').length,
      agents: agents.length,
      workflows: nodes.filter((node) => node.kind === 'workflow').length,
      software: nodes.filter((node) => node.kind === 'software').length,
      temporaryRefs: nodes.filter((node) => node.kind === 'temporary-ref').length,
      temporaryCrossRepoEdges,
      unregisteredWorkflowRefs: unregisteredRefs.size,
      nodes: nodes.length,
      edges: edges.length
    },
    nodes,
    edges,
    warnings: warnings.length > 30 ? [...warnings.slice(0, 30), `…还有 ${warnings.length - 30} 条告警未展示`] : warnings
  };
}

/* ── T3 orchestration graph ────────────────────────────────────── */

function stripMarkdown(value) {
  return String(value ?? '')
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/\*\*/g, '')
    .replace(/`/g, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .trim();
}

function splitCellList(value) {
  const text = stripMarkdown(value);
  if (!text || /^(—|-|–|无|none|n\/a|空)$/i.test(text)) return [];
  const tokens = text
    .replace(/[（(][^）)]*[）)]/g, ' ')
    .split(/[,，、;；\s]+/)
    .map((token) => stripMarkdown(token).replace(/^[-*•]+/, '').trim())
    .filter((token) => token && !/^(—|-|–|无|none|n\/a|空)$/i.test(token));
  return [...new Set(tokens)];
}

const ROOT_SCOPE = '.';

function normalizeScopeEntry(entry) {
  const raw = String(entry ?? '').replace(/`/g, '').replace(/\\/g, '/').trim();
  // Check repo-root markers (., ./, /, *, **, ./*, ./**, /*, /**) BEFORE stripMarkdown removes '**'.
  if (/^(\.(\/(\*\*?)?)?|\/+(\*\*?)?|\*\*?)$/.test(raw)) return ROOT_SCOPE;
  let value = stripMarkdown(entry).replace(/\\/g, '/').trim();
  if (!value) return '';
  if (/^(\.(\/(\*\*?)?)?|\/+(\*\*?)?|\*\*?)$/.test(value)) return ROOT_SCOPE;
  value = value.replace(/^\.\//, '').replace(/^\/+/, '').replace(/\/+$/, '');
  value = value.replace(/\/\*(?:\*)?$/, '').replace(/\/+$/, '');
  if (!value || value === '.' || value === '*' || value === '**') return ROOT_SCOPE;
  return value;
}

function normalizeScopes(entries) {
  return [...new Set(entries.map(normalizeScopeEntry).filter(Boolean))];
}

function splitTableRow(line) {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  const cells = [];
  let current = '';
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (ch === '\\' && trimmed[i + 1] === '|') { current += '|'; i += 1; continue; }
    if (ch === '|') { cells.push(current.trim()); current = ''; continue; }
    current += ch;
  }
  cells.push(current.trim());
  return cells;
}

const HEADER_ALIASES = {
  id: ['节点', '节点id', 'nodeid', 'node_id', 'node-id', 'id', '编号', '阶段', '阶段id', 'stageid', 'stage_id', 'stage-id', 'node', 'step'],
  goal: ['目标', '任务', 'goal', 'task', '核心内容', '内容', '目的', 'description'],
  dependsOn: ['前置', '依赖', 'dependson', 'depends_on', 'depends-on', '前置节点', '前置依赖', 'depends', '依赖项'],
  writeScope: ['写域', 'writescope', 'write_scope', 'write-scope', '写入范围', '改动范围', '写范围', 'scope', 'writes'],
  gate: ['退出门', '验收', 'gate', '退出门全绿才进下一步', '验收门', '退出门验收', 'gn'],
  bind: ['端', 'bind', '绑定', '绑定平台', '平台', 'platform', '--end'],
  client: ['client', '客户端', '--client'],
  authorization: ['需当次授权', '当次授权', '授权', 'authorization']
};

function normalizeHeader(text) {
  return stripMarkdown(text).toLowerCase().replace(/\s+/g, '').replace(/[（）()]/g, '');
}

function isAsciiAlias(alias) {
  return /^[\x00-\x7f]+$/.test(alias);
}

function escapeRegex(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function findColumn(headers, aliases) {
  const normalized = headers.map(normalizeHeader);
  for (let index = 0; index < normalized.length; index += 1) {
    if (aliases.includes(normalized[index])) return index;
  }
  for (let index = 0; index < normalized.length; index += 1) {
    const header = normalized[index];
    if (!header) continue;
    for (const alias of aliases) {
      if (alias.length < 2) continue;
      if (isAsciiAlias(alias)) {
        // ASCII 别名使用非字母数字边界匹配（兼容 node_id / stage-id，同时禁止 'id' 命中 'bridge'）。
        if (new RegExp(`(?:^|[^a-z0-9])${escapeRegex(alias)}(?:[^a-z0-9]|$)`).test(header)) return index;
      } else if (header.includes(alias)) {
        // 中文别名允许包含匹配（仅长度 >= 2）。
        return index;
      }
    }
  }
  return -1;
}

function parseBindCell(text, clientMap) {
  const value = stripMarkdown(text);
  if (!value || /^(—|-|–|无|none|n\/a)$/i.test(value)) return { bind: null, invalid: false };
  const endMatch = value.match(/--end\s+([a-z0-9-]+)/i);
  const clientMatch = value.match(/--client\s+([a-z0-9-]+)/i);
  let end = endMatch ? endMatch[1].toLowerCase() : null;
  let client = clientMatch ? clientMatch[1].toLowerCase() : null;
  if (!end || !client) {
    const slash = value.match(/([a-z0-9-]+)\s*[/／]\s*([a-z0-9-]+)/i);
    if (slash) {
      end = end || slash[1].toLowerCase();
      client = client || slash[2].toLowerCase();
    }
  }
  if ((!end || !client) && !endMatch && !clientMatch && !value.includes('/') && !value.includes('／')) {
    const tokens = value.split(/[\s,，、;；]+/).map((token) => token.replace(/[^a-z0-9-]/gi, '').toLowerCase()).filter(Boolean);
    if (tokens.length >= 2) {
      end = end || tokens[0];
      client = client || tokens[1];
    } else if (tokens.length === 1) {
      const only = tokens[0];
      const map = clientMap?.clients?.find((row) => row.client === only);
      if (map) { client = client || map.client; end = end || map.platform; }
      else if (clientMap?.platforms?.includes(only)) { end = end || only; }
      else { client = client || only; }
    }
  }
  if (client && !end && clientMap) {
    const row = clientMap.clients.find((entry) => entry.client === client);
    if (row) end = row.platform;
  }
  if (!end && !client) return { bind: null, invalid: false };
  return { bind: { end: end || null, client: client || null }, invalid: false };
}

function extractDependencyTokens(value, knownIds) {
  return splitCellList(value).filter((token) => knownIds.has(token) || ID_SHAPE_RE.test(token));
}

function normalizeNodeBind(node, clientMap) {
  const rawBind = node?.bind;
  if (rawBind && typeof rawBind === 'object' && !Array.isArray(rawBind)) {
    let end = typeof rawBind.end === 'string' ? rawBind.end : (typeof rawBind.platform === 'string' ? rawBind.platform : null);
    let client = typeof rawBind.client === 'string' ? rawBind.client : null;
    if (client && !end && clientMap) {
      const row = clientMap.clients.find((entry) => entry.client === client);
      if (row) end = row.platform;
    }
    if (!end && !client) return null;
    return { end: end || null, client: client || null };
  }
  if (typeof rawBind === 'string' && rawBind.trim()) return parseBindCell(rawBind, clientMap).bind;
  const end = typeof node?.end === 'string' ? node.end : (typeof node?.platform === 'string' ? node.platform : null);
  const client = typeof node?.client === 'string' ? node.client : null;
  if (!end && !client) return null;
  let resolvedEnd = end;
  let resolvedClient = client;
  if (resolvedClient && !resolvedEnd && clientMap) {
    const row = clientMap.clients.find((entry) => entry.client === resolvedClient);
    if (row) resolvedEnd = row.platform;
  }
  return { end: resolvedEnd || null, client: resolvedClient || null };
}

function buildT3Graph({ rawNodes, sourceName, format, graphId, title, clientMap, warnings, dependencyColumnPresent = true }) {
  if (Array.isArray(rawNodes) && rawNodes.length > MAX_GRAPH_NODES) {
    throw fail('T3_GRAPH_TOO_MANY_NODES', `图节点数 ${rawNodes.length} 超过上限 ${MAX_GRAPH_NODES}`);
  }
  const nodes = [];
  const seen = new Set();
  for (const raw of rawNodes) {
    const id = stripMarkdown(raw.nodeId ?? raw.id ?? raw.node ?? raw.stage ?? '').trim();
    if (!id) { warnings.push('row-without-node-id'); continue; }
    if (seen.has(id)) { warnings.push(`duplicate-node:${id}`); continue; }
    seen.add(id);
    const dependsOnRaw = Array.isArray(raw.dependsOn) ? raw.dependsOn : splitCellList(raw.dependsOn ?? raw.depends ?? raw.pre ?? '');
    const scopeRaw = Array.isArray(raw.writeScope) ? raw.writeScope : splitCellList(raw.writeScope ?? raw.writes ?? raw.scope ?? '');
    const goal = stripMarkdown(raw.goal ?? raw.task ?? raw.content ?? raw.title ?? raw.description ?? '');
    const gateRaw = raw.gate ?? raw.gateLabel ?? '';
    const gate = typeof gateRaw === 'string' ? stripMarkdown(gateRaw) : (gateRaw && typeof gateRaw === 'object' ? JSON.stringify(gateRaw) : '');
    nodes.push({
      id,
      goal,
      dependsOn: [...new Set(dependsOnRaw.map((dep) => stripMarkdown(dep)).filter(Boolean))],
      writeScope: normalizeScopes(scopeRaw.map((scope) => String(scope))),
      gate,
      bind: normalizeNodeBind(raw, clientMap),
      status: typeof raw.status === 'string' ? stripMarkdown(raw.status) : 'pending',
      authorization: typeof raw.authorization === 'string' ? stripMarkdown(raw.authorization) : (raw.authorization ?? null)
    });
  }

  const nodeIds = new Set(nodes.map((node) => node.id));
  const edges = [];
  const warningsOut = [...warnings];
  const unresolvedDependencies = [];
  const selfLoops = new Set();
  for (const node of nodes) {
    for (const dep of node.dependsOn) {
      if (!nodeIds.has(dep)) {
        unresolvedDependencies.push({ nodeId: node.id, dependsOn: dep });
        warningsOut.push(`dangling-dependency:${node.id}->${dep}`);
        continue;
      }
      if (dep === node.id) {
        warningsOut.push(`self-dependency:${node.id}`);
        selfLoops.add(node.id);
        edges.push({ id: `depends-on:${dep}->${node.id}`, from: dep, to: node.id, kind: 'depends-on', edgeKind: 'depends-on' });
        continue;
      }
      edges.push({ id: `depends-on:${dep}->${node.id}`, from: dep, to: node.id, kind: 'depends-on', edgeKind: 'depends-on' });
    }
  }

  const order = new Map(nodes.map((node, index) => [node.id, index]));
  const adjacency = new Map(nodes.map((node) => [node.id, []]));
  const inDegree = new Map(nodes.map((node) => [node.id, 0]));
  for (const edge of edges) {
    adjacency.get(edge.from).push(edge.to);
    inDegree.set(edge.to, inDegree.get(edge.to) + 1);
  }
  const levels = new Map(nodes.map((node) => [node.id, 0]));
  const readyQueue = nodes.filter((node) => inDegree.get(node.id) === 0).map((node) => node.id);
  const trackedReady = new Set(readyQueue);
  const topologicalOrder = [];
  const workDegree = new Map(inDegree);
  const queue = readyQueue.slice().sort((a, b) => order.get(a) - order.get(b));
  while (queue.length > 0) {
    const current = queue.shift();
    topologicalOrder.push(current);
    for (const next of adjacency.get(current) || []) {
      levels.set(next, Math.max(levels.get(next), levels.get(current) + 1));
      const remaining = workDegree.get(next) - 1;
      workDegree.set(next, remaining);
      if (remaining === 0) {
        queue.push(next);
        queue.sort((a, b) => order.get(a) - order.get(b));
      }
    }
  }
  const processed = new Set(topologicalOrder);
  // True cycle membership via SCC (Tarjan): SCC size >= 2 or self-loop.
  const sccNodes = new Set();
  const tarjanIndex = new Map();
  const lowlink = new Map();
  const onStack = new Set();
  const tarjanStack = [];
  let tarjanCounter = 0;
  const strongConnect = (start) => {
    tarjanIndex.set(start, tarjanCounter);
    lowlink.set(start, tarjanCounter);
    tarjanCounter += 1;
    tarjanStack.push(start);
    onStack.add(start);
    for (const next of adjacency.get(start) || []) {
      if (!tarjanIndex.has(next)) {
        strongConnect(next);
        lowlink.set(start, Math.min(lowlink.get(start), lowlink.get(next)));
      } else if (onStack.has(next)) {
        lowlink.set(start, Math.min(lowlink.get(start), tarjanIndex.get(next)));
      }
    }
    if (lowlink.get(start) === tarjanIndex.get(start)) {
      const component = [];
      let member;
      do {
        member = tarjanStack.pop();
        onStack.delete(member);
        component.push(member);
      } while (member !== start);
      if (component.length >= 2 || (component.length === 1 && selfLoops.has(component[0]))) {
        for (const id of component) sccNodes.add(id);
      }
    }
  };
  for (const node of nodes) {
    if (!tarjanIndex.has(node.id)) strongConnect(node.id);
  }
  const cycleNodes = nodes.filter((node) => sccNodes.has(node.id)).map((node) => node.id);
  const blockedByCycleNodes = nodes.filter((node) => !processed.has(node.id) && !sccNodes.has(node.id)).map((node) => node.id);
  void trackedReady;
  const unresolvedByNode = new Map();
  for (const item of unresolvedDependencies) {
    if (!unresolvedByNode.has(item.nodeId)) unresolvedByNode.set(item.nodeId, []);
    unresolvedByNode.get(item.nodeId).push(item.dependsOn);
  }
  const readinessEvaluated = dependencyColumnPresent !== false;
  if (!readinessEvaluated && nodes.length > 0) warningsOut.push('no-dependency-column');
  const readyNodes = readinessEvaluated
    ? nodes
      .filter((node) => inDegree.get(node.id) === 0 && !unresolvedByNode.has(node.id) && processed.has(node.id) && !sccNodes.has(node.id))
      .map((node) => node.id)
    : [];

  // Reachability for ancestor checks: edge dep -> node; ancestor(a,b) if a can reach b.
  const reachCache = new Map();
  const reaches = (from, target) => {
    if (reachCache.has(from)) return reachCache.get(from).has(target);
    const visited = new Set();
    const stack = [from];
    while (stack.length) {
      const current = stack.pop();
      for (const next of adjacency.get(current) || []) {
        if (visited.has(next)) continue;
        visited.add(next);
        stack.push(next);
      }
    }
    reachCache.set(from, visited);
    return visited.has(target);
  };

  function overlapScopes(aScopes, bScopes) {
    const hits = [];
    for (const a of aScopes) {
      const al = a.toLowerCase();
      for (const b of bScopes) {
        const bl = b.toLowerCase();
        if (al === ROOT_SCOPE || bl === ROOT_SCOPE || al === bl || al.startsWith(bl + '/') || bl.startsWith(al + '/')) hits.push([a, b]);
      }
    }
    return hits;
  }

  // Bucket by normalized first path segment (plus explicit repo-root list) so large valid inputs avoid naive O(n^2) scans
  // while root scopes (., /, *, **) still conflict with every other non-empty scope.
  const scopeBuckets = new Map();
  const rootScopeNodes = [];
  const allScopedNodes = [];
  for (let index = 0; index < nodes.length; index += 1) {
    if (nodes[index].writeScope.length === 0) continue;
    allScopedNodes.push(index);
    let hasRoot = false;
    for (const scope of nodes[index].writeScope) {
      if (scope === ROOT_SCOPE) { hasRoot = true; continue; }
      const segment = scope.split('/')[0].toLowerCase();
      if (!scopeBuckets.has(segment)) scopeBuckets.set(segment, []);
      scopeBuckets.get(segment).push(index);
    }
    if (hasRoot) rootScopeNodes.push(index);
  }
  const writeConflicts = [];
  const conflictEdges = [];
  for (let i = 0; i < nodes.length; i += 1) {
    const a = nodes[i];
    if (a.writeScope.length === 0) continue;
    const candidates = new Set();
    if (a.writeScope.includes(ROOT_SCOPE)) {
      for (const j of allScopedNodes) {
        if (j > i) candidates.add(j);
      }
    } else {
      for (const scope of a.writeScope) {
        const segment = scope.split('/')[0].toLowerCase();
        for (const j of scopeBuckets.get(segment) || []) {
          if (j > i) candidates.add(j);
        }
      }
      for (const j of rootScopeNodes) {
        if (j > i) candidates.add(j);
      }
    }
    for (const j of [...candidates].sort((left, right) => left - right)) {
      const b = nodes[j];
      if (b.writeScope.length === 0) continue;
      if (reaches(a.id, b.id) || reaches(b.id, a.id)) continue;
      const hits = overlapScopes(a.writeScope, b.writeScope);
      if (hits.length === 0) continue;
      const scope = [...new Set(hits.flat())];
      const conflict = { from: a.id, to: b.id, scope };
      writeConflicts.push(conflict);
      conflictEdges.push({ id: `write-conflict:${a.id}->${b.id}`, from: a.id, to: b.id, kind: 'write-conflict', edgeKind: 'write-conflict', scope });
    }
  }
  edges.push(...conflictEdges);

  const invalidBindings = [];
  const platformSet = clientMap ? new Set(clientMap.platforms || []) : null;
  const clientMapById = clientMap ? new Map((clientMap.clients || []).map((row) => [row.client, row])) : null;
  for (const node of nodes) {
    if (!node.bind) continue;
    const { end, client } = node.bind;
    if (!end || !client) {
      invalidBindings.push({ nodeId: node.id, bind: node.bind, reason: 'incomplete-bind' });
      continue;
    }
    if (!clientMap) continue;
    if (!platformSet.has(end)) {
      invalidBindings.push({ nodeId: node.id, bind: node.bind, reason: `unknown-platform:${end}` });
      continue;
    }
    if (!clientMapById.has(client)) {
      invalidBindings.push({ nodeId: node.id, bind: node.bind, reason: `unknown-client:${client}` });
      continue;
    }
    const row = clientMapById.get(client);
    if (row.platform !== end) {
      invalidBindings.push({ nodeId: node.id, bind: node.bind, reason: `platform-mismatch:${client}@${row.platform}!=${end}` });
    }
  }
  if (!clientMap) {
    warningsOut.push('client-map-unavailable:bindings-not-validated');
  }

  for (const node of nodes) {
    const deps = node.dependsOn;
    node.level = levels.get(node.id) || 0;
    node.ready = readyNodes.includes(node.id);
    node.cycle = sccNodes.has(node.id);
    node.blockedByCycle = blockedByCycleNodes.includes(node.id);
    node.readinessEvaluated = readinessEvaluated;
    node.conflicts = writeConflicts.filter((conflict) => conflict.from === node.id || conflict.to === node.id).map((conflict) => ({ from: conflict.from, to: conflict.to, scope: conflict.scope }));
    node.unresolvedDependencies = deps.filter((dep) => !nodeIds.has(dep));
  }

  return {
    schema: 'ai-t3-orchestration-graph/v1',
    generatedAt: new Date().toISOString(),
    sourceName,
    format,
    graphId,
    title,
    nodes,
    edges,
    levels: Object.fromEntries([...levels.entries()]),
    topologicalOrder,
    readyNodes,
    cycleNodes,
    blockedByCycleNodes,
    dependencyColumnPresent: readinessEvaluated,
    readinessEvaluated,
    bindingsValidated: Boolean(clientMap),
    unresolvedDependencies,
    writeConflicts,
    invalidBindings,
    warnings: [...new Set(warningsOut)],
    counts: {
      nodes: nodes.length,
      edges: edges.length,
      ready: readyNodes.length,
      cycles: cycleNodes.length,
      blockedByCycle: blockedByCycleNodes.length,
      conflicts: writeConflicts.length,
      invalidBindings: invalidBindings.length
    }
  };
}

function parseMarkdownGraph(content, sourceName, clientMap) {
  const warnings = [];
  const lines = String(content || '').split(/\r?\n/);
  const rawNodes = [];
  let anyDependsColumn = false;
  let title = '';
  for (const line of lines) {
    const heading = line.match(/^#{1,3}\s+(.+)/);
    if (heading) { title = stripMarkdown(heading[1]); break; }
  }
  for (let i = 0; i < lines.length - 1; i += 1) {
    if (!lines[i].trim().startsWith('|')) continue;
    if (!/^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) continue;
    const headers = splitTableRow(lines[i]);
    const idCol = findColumn(headers, HEADER_ALIASES.id);
    if (idCol < 0) continue;
    const goalCol = findColumn(headers, HEADER_ALIASES.goal);
    const dependsCol = findColumn(headers, HEADER_ALIASES.dependsOn);
    const scopeCol = findColumn(headers, HEADER_ALIASES.writeScope);
    const gateCol = findColumn(headers, HEADER_ALIASES.gate);
    const bindCol = findColumn(headers, HEADER_ALIASES.bind);
    const clientCol = findColumn(headers, HEADER_ALIASES.client);
    const authCol = findColumn(headers, HEADER_ALIASES.authorization);
    const statusCol = findColumn(headers, ['状态', 'status']);
    const looksLikePTable = dependsCol >= 0 || scopeCol >= 0 || gateCol >= 0 || bindCol >= 0 || clientCol >= 0;
    if (!looksLikePTable) continue;
    if (dependsCol >= 0) anyDependsColumn = true;
    let j = i + 2;
    let rowCount = 0;
    while (j < lines.length && lines[j].trim().startsWith('|')) {
      const cells = splitTableRow(lines[j]);
      if (!/^\s*\|?\s*:?-{2,}/.test(lines[j])) {
        const idRaw = cells[idCol] ?? '';
        const id = stripMarkdown(idRaw);
        if (id && !/^(节点|node|id|阶段|编号)$/i.test(id)) {
          if (rawNodes.length >= MAX_GRAPH_NODES) {
            throw fail('T3_GRAPH_TOO_MANY_NODES', `图节点数超过上限 ${MAX_GRAPH_NODES}`);
          }
          const bindRaw = bindCol >= 0 ? cells[bindCol] : '';
          const clientRaw = clientCol >= 0 ? cells[clientCol] : '';
          let bind = null;
          if (bindCol >= 0 || clientCol >= 0) {
            let parsedEnd = null;
            let parsedClient = null;
            if (bindCol >= 0) {
              const parsed = parseBindCell(bindRaw, clientMap);
              if (parsed.bind) { parsedEnd = parsed.bind.end; parsedClient = parsed.bind.client; }
              if (parsedEnd) parsedEnd = parsedEnd.toLowerCase();
              if (parsedClient) parsedClient = parsedClient.toLowerCase();
            }
            if (clientCol >= 0) {
              const clientCell = stripMarkdown(clientRaw).toLowerCase();
              if (clientCell && !/^(—|-|–|无|none|n\/a)$/i.test(clientCell)) parsedClient = parsedClient || clientCell;
            }
            if (parsedClient && !parsedEnd && clientMap) {
              const row = clientMap.clients.find((entry) => entry.client === parsedClient);
              if (row) parsedEnd = row.platform;
            }
            if (parsedEnd || parsedClient) bind = { end: parsedEnd || null, client: parsedClient || null };
          }
          rawNodes.push({
            nodeId: id,
            goal: goalCol >= 0 ? cells[goalCol] : '',
            dependsOn: dependsCol >= 0 ? cells[dependsCol] : '',
            writeScope: scopeCol >= 0 ? cells[scopeCol] : '',
            gate: gateCol >= 0 ? cells[gateCol] : '',
            bind,
            status: statusCol >= 0 ? cells[statusCol] : undefined,
            authorization: authCol >= 0 ? cells[authCol] : undefined
          });
          rowCount += 1;
        }
      }
      j += 1;
    }
    if (rowCount > 0) {
      i = j - 1;
    }
  }
  const knownIds = new Set(rawNodes.map((node) => node.nodeId));
  for (const raw of rawNodes) {
    if (typeof raw.dependsOn === 'string') raw.dependsOn = extractDependencyTokens(raw.dependsOn, knownIds);
  }
  const base = String(sourceName || '').replace(/\.[a-z0-9]+$/i, '').split(/[\\/]/).pop() || 'graph';
  const pMatch = `${title} ${base}`.match(/\b(P\d+[a-z]?)\b/);
  const graphId = pMatch ? pMatch[1] : base;
  return buildT3Graph({
    rawNodes,
    sourceName,
    format: 'markdown',
    graphId,
    title: title || base,
    clientMap,
    warnings,
    dependencyColumnPresent: anyDependsColumn
  });
}

function parseJsonGraph(content, sourceName, clientMap) {
  let doc;
  try {
    doc = JSON.parse(String(content || '').replace(/^\uFEFF/, ''));
  } catch {
    throw fail('T3_GRAPH_JSON_INVALID', 'JSON 图不可解析');
  }
  if (!doc || typeof doc !== 'object' || !Array.isArray(doc.nodes)) {
    throw fail('T3_GRAPH_JSON_INVALID', 'JSON 图缺少 nodes[]');
  }
  if (doc.nodes.length > MAX_GRAPH_NODES) {
    throw fail('T3_GRAPH_TOO_MANY_NODES', `图节点数 ${doc.nodes.length} 超过上限 ${MAX_GRAPH_NODES}`);
  }
  const warnings = [];
  if (doc.schema && doc.schema !== 'ai-t3-orchestration-graph/v1') warnings.push(`unexpected-schema:${doc.schema}`);
  const dependencyColumnPresent = doc.nodes.some((node) => node && typeof node === 'object' && ('dependsOn' in node || 'depends' in node));
  const base = String(sourceName || 'inline').replace(/\.[a-z0-9]+$/i, '').split(/[\\/]/).pop() || 'graph';
  const rawNodes = doc.nodes.map((node) => ({
    nodeId: node?.nodeId ?? node?.id ?? node?.node ?? node?.stage,
    goal: node?.goal ?? node?.task ?? node?.title ?? node?.description ?? '',
    dependsOn: node?.dependsOn ?? node?.depends ?? '',
    writeScope: node?.writeScope ?? node?.writes ?? node?.scope ?? '',
    gate: node?.gate ?? node?.gateLabel ?? '',
    bind: node?.bind ?? (node?.end || node?.platform || node?.client ? { end: node.end ?? node.platform ?? null, client: node.client ?? null } : null),
    status: node?.status,
    authorization: node?.authorization
  }));
  return buildT3Graph({
    rawNodes,
    sourceName,
    format: 'json',
    graphId: typeof doc.graphId === 'string' ? doc.graphId : base,
    title: typeof doc.title === 'string' ? doc.title : base,
    clientMap,
    warnings,
    dependencyColumnPresent
  });
}

export function parseT3OrchestrationGraph({ content, sourceName = 'inline', format = 'auto', clientMap = null, workspaceRoot = null } = {}) {
  if (typeof content !== 'string') throw fail('MISSING_INPUT', 'content 必须是字符串');
  if (Buffer.byteLength(content, 'utf8') > MAX_GRAPH_BYTES) {
    throw fail('T3_GRAPH_TOO_LARGE', '图内容超过 2MB');
  }
  let map = clientMap && Array.isArray(clientMap.platforms) && Array.isArray(clientMap.clients) ? clientMap : null;
  if (!map && typeof workspaceRoot === 'string' && workspaceRoot) {
    const read = tolerantClientMap(resolve(workspaceRoot));
    map = read.map || null;
  }
  let mode = format;
  if (!['json', 'markdown'].includes(mode)) {
    const trimmed = content.trim();
    mode = trimmed.startsWith('{') || trimmed.startsWith('[') ? 'json' : 'markdown';
  }
  if (mode === 'json') return parseJsonGraph(content, sourceName, map);
  if (mode === 'markdown') return parseMarkdownGraph(content, sourceName, map);
  throw fail('MISSING_INPUT', 'format 只支持 auto/json/markdown');
}

export function listT3GraphSources({ workspaceRoot } = {}) {
  const root = resolveRoot(workspaceRoot);
  const docsRoot = join(root, 'docs');
  const sources = [];
  if (!existsSync(docsRoot)) return { schema: 'ai-t3-graph-sources/v1', sources };
  const visit = (dir, depth) => {
    if (depth > 2) return;
    let entries;
    try { entries = readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name))) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) { visit(full, depth + 1); continue; }
      if (!entry.isFile()) continue;
      const ext = entry.name.toLowerCase().split('.').pop();
      if (!['md', 'json'].includes(ext)) continue;
      let size = 0;
      try { size = statSync(full).size; } catch { continue; }
      if (size > 512 * 1024) continue;
      const rel = relative(root, full).replaceAll('\\', '/');
      try {
        const text = readFileSync(full, 'utf8');
        if (ext === 'json') {
          let doc;
          try { doc = JSON.parse(text.replace(/^\uFEFF/, '')); } catch { continue; }
          if (doc && (doc.schema === 'ai-t3-orchestration-graph/v1' || (Array.isArray(doc.nodes) && doc.nodes.some((node) => node && (node.nodeId || node.dependsOn))))) {
            sources.push({ path: rel, format: 'json', title: doc.title || doc.graphId || entry.name, nodeCount: Array.isArray(doc.nodes) ? doc.nodes.length : 0 });
          }
        } else {
          const lines = text.split(/\r?\n/);
          for (let i = 0; i < lines.length - 1; i += 1) {
            if (!lines[i].trim().startsWith('|') || !/^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) continue;
            const headers = splitTableRow(lines[i]);
            const idCol = findColumn(headers, HEADER_ALIASES.id);
            const dependsCol = findColumn(headers, HEADER_ALIASES.dependsOn);
            const scopeCol = findColumn(headers, HEADER_ALIASES.writeScope);
            const gateCol = findColumn(headers, HEADER_ALIASES.gate);
            const bindCol = findColumn(headers, HEADER_ALIASES.bind);
            if (idCol >= 0 && (dependsCol >= 0 || scopeCol >= 0 || gateCol >= 0 || bindCol >= 0)) {
              const titleLine = lines.slice(0, i).reverse().find((line) => /^#{1,3}\s+/.test(line));
              let rows = 0;
              for (let j = i + 2; j < lines.length && lines[j].trim().startsWith('|'); j += 1) rows += 1;
              sources.push({ path: rel, format: 'markdown', title: titleLine ? stripMarkdown(titleLine.replace(/^#{1,3}\s+/, '')) : entry.name, nodeCount: rows });
              break;
            }
          }
        }
      } catch {
        // skip unreadable candidates
      }
    }
  };
  visit(docsRoot, 0);
  sources.sort((a, b) => a.path.localeCompare(b.path));
  return { schema: 'ai-t3-graph-sources/v1', sources };
}

export function readT3OrchestrationGraph({ workspaceRoot, relativePath } = {}) {
  const root = resolveRoot(workspaceRoot);
  if (typeof relativePath !== 'string' || !relativePath) throw fail('MISSING_INPUT', 'relativePath 必填');
  const normalizedInput = relativePath.replace(/\\/g, '/');
  if (isAbsolute(relativePath) || /^[A-Za-z]:/.test(normalizedInput) || normalizedInput.startsWith('/') || normalizedInput.startsWith('\\')) {
    throw fail('T3_GRAPH_PATH_ESCAPE', '只接受工作区内相对路径');
  }
  const segments = normalizedInput.split('/');
  if (segments.some((segment) => segment === '..')) throw fail('T3_GRAPH_PATH_ESCAPE', '路径不能包含 ..');
  const rootResolved = resolve(root);
  const target = resolve(rootResolved, normalizedInput);
  const lowerRoot = process.platform === 'win32' ? rootResolved.toLowerCase() : rootResolved;
  const lowerTarget = process.platform === 'win32' ? target.toLowerCase() : target;
  if (lowerTarget !== lowerRoot && !lowerTarget.startsWith(lowerRoot + sep)) {
    throw fail('T3_GRAPH_PATH_ESCAPE', '目标越出工作区');
  }
  if (!existsSync(target)) throw fail('T3_GRAPH_NOT_FOUND', `文件不存在：${normalizedInput}`);
  if (!statSync(target).isFile()) throw fail('T3_GRAPH_NOT_FOUND', `不是文件：${normalizedInput}`);
  const realRoot = realpathSync(rootResolved);
  const realTarget = realpathSync(target);
  const realRootCmp = process.platform === 'win32' ? realRoot.toLowerCase() : realRoot;
  const realTargetCmp = process.platform === 'win32' ? realTarget.toLowerCase() : realTarget;
  if (realTargetCmp !== realRootCmp && !realTargetCmp.startsWith(realRootCmp + sep)) {
    throw fail('T3_GRAPH_PATH_ESCAPE', '符号链接越出工作区');
  }
  if (statSync(realTarget).size > MAX_GRAPH_BYTES) throw fail('T3_GRAPH_TOO_LARGE', '图文件超过 2MB');
  const content = readFileSync(realTarget, 'utf8');
  const clientRead = tolerantClientMap(root);
  const clientMap = clientRead.map;
  const format = normalizedInput.toLowerCase().endsWith('.json') ? 'json' : 'markdown';
  const graph = parseT3OrchestrationGraph({
    content,
    sourceName: normalizedInput,
    format,
    clientMap
  });
  return {
    ...graph,
    relativePath: normalizedInput,
    candidateSources: listT3GraphSources({ workspaceRoot: root }).sources
  };
}
