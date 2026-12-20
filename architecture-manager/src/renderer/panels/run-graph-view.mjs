// Pure view model for the run graph panel (方案 P2/P4). Maps ai-run-graph/v1 onto what the
// panel renders: five-state labels, inferred markers, gate split and banners. No DOM.
const STATUS_LABEL = {
  completed: '已完成',
  active: '进行中',
  pending: '待执行',
  failed: '失败',
  skipped: '已跳过'
};
const STATUS_CLASS = {
  completed: 'graph-node completed',
  active: 'graph-node active',
  pending: 'graph-node pending',
  failed: 'graph-node failed',
  skipped: 'graph-node skipped'
};

export function buildGraphView(graph) {
  const source = graph && typeof graph === 'object' ? graph : {};
  const nodes = Array.isArray(source.nodes) ? source.nodes : [];
  const edges = Array.isArray(source.edges) ? source.edges : [];
  const diagnostics = source.diagnostics && typeof source.diagnostics === 'object' ? source.diagnostics : {};
  const banners = [];
  if (source.lockStatus && source.lockStatus !== 'ok') {
    banners.push({ kind: 'bad', text: `run-lock 不可用：${source.lockStatus}` });
  }
  if (typeof source.error === 'string' && source.error) {
    banners.push({ kind: 'bad', text: `run 级错误：${source.error}` });
  }
  if (typeof diagnostics.stageStatusInferred === 'number' && diagnostics.stageStatusInferred > 0) {
    banners.push({ kind: 'warn', text: `${diagnostics.stageStatusInferred} 个节点状态为推断（run 级状态推导，非逐阶段记录）` });
  }
  if (typeof diagnostics.danglingDependsOn === 'number' && diagnostics.danglingDependsOn > 0) {
    banners.push({ kind: 'warn', text: `${diagnostics.danglingDependsOn} 条 dependsOn 指向不存在的阶段，未画边` });
  }
  const empty = nodes.length === 0;
  if (empty) {
    banners.push({ kind: 'info', text: source.lockStatus === 'ok' ? '锁内无阶段定义。' : '没有可画的阶段。' });
  }
  return {
    empty,
    banners,
    graphSha256: typeof source.graphSha256 === 'string' ? source.graphSha256 : null,
    runStatus: typeof source.runStatus === 'string' ? source.runStatus : null,
    nodes: nodes.map((node) => {
      const status = typeof node.status === 'string' ? node.status : 'pending';
      const inferred = node.statusSource === 'inferred';
      const requiredGates = Array.isArray(node.requiredGates) ? node.requiredGates : [];
      const gateRecords = Array.isArray(node.gateRecords) ? node.gateRecords : [];
      const recordedIds = new Set(gateRecords.map((record) => record.gateId));
      return {
        id: node.id,
        label: `${node.id}${node.action ? ` · ${node.action}` : ''}`,
        status,
        statusLabel: STATUS_LABEL[status] || status,
        inferred,
        className: `${STATUS_CLASS[status] || 'graph-node'}${inferred ? ' inferred' : ''}`,
        attempts: typeof node.attempts === 'number' ? node.attempts : 0,
        gates: requiredGates.map((gateId) => ({
          gateId,
          declaredOnly: !recordedIds.has(gateId),
          status: recordedIds.has(gateId) ? (gateRecords.find((record) => record.gateId === gateId)?.status ?? null) : null
        })),
        gateRecords,
        artifacts: Array.isArray(node.artifacts) ? node.artifacts : []
      };
    }),
    edges: edges.map((edge) => ({ id: `${edge.from}->${edge.to}`, from: edge.from, to: edge.to }))
  };
}
