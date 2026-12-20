// S1 P3：右栏检查器的纯视图模型（无 DOM、无数据获取）。
// 输入全部来自既有面板 / 视图模型已经算出的对象：
//   · panels/run-graph-view.mjs 的 buildGraphView 输出（节点上的 gates[].declaredOnly / gateRecords / artifacts）
//   · panels/definition-view.mjs 的 buildDefinitionView 输出（roles / gates / groups / budget）
//   · 外壳层 model 的 inventory.platforms 与 resources（三仓 current.json 指针摘要）
// 本文件只做筛选与排版，不重复实现任何读取逻辑，也不引入新的 IPC 通道。
// 注意：本文件不得出现裸颜色字面量（src/renderer 下除 styles/tokens.css 外禁止十六进制 / rgba / hsl）。

// 四个卡片（2×2 网格即页签切换器，不做传统 tab 栏）。
// S1 P4：glyph 由 Unicode 字形换成 icons.mjs 的图标名；图标节点 aria-hidden，
// 卡片标题与说明仍是真实文本，读屏不受影响。
export const INSPECTOR_TABS = [
  { id: 'details', icon: 'details', title: 'Details 详情', description: '锁、状态、钉版与能力' },
  { id: 'gates', icon: 'gates', title: 'Gates 门禁', description: '声明门禁与实际门禁分栏' },
  { id: 'artifacts', icon: 'artifacts', title: 'Artifacts 产物', description: '阶段输出与哈希回读' },
  { id: 'audit', icon: 'audit', title: 'Audit 审计', description: '事件流、漂移与缺口登记' }
];

// 与 panels/runs.jsx:5 的 LOCK_TEXT 同文案（那边未导出，这里只复制展示用词，不复制任何读取逻辑）。
export const LOCK_TEXT = { ok: '锁可读', missing: '无锁文件', corrupt: '锁损坏', 'unknown-schema': '未知锁形态' };

export function matchesQuery(query, ...fields) {
  const needle = String(query || '').trim().toLowerCase();
  if (!needle) return true;
  return fields.some((field) => String(field ?? '').toLowerCase().includes(needle));
}

export function shortHash(value, length = 12) {
  return typeof value === 'string' && value ? value.slice(0, length) : '—';
}

// 门禁分栏：左栏 = 声明门禁（run-lock 里的 requiredGates），右栏 = 实际门禁记录（state.completed[].gates）。
// 拆分口径与 declaredOnly 标注完全取自 panels/run-graph-view.mjs:59-63（buildGraphView 已在节点上算好），
// 本函数不重新判定「声明但无记录」，只把同一份结果摊平成两列。
export function buildGateSplit(nodes) {
  const declared = [];
  const actual = [];
  for (const node of nodes || []) {
    for (const gate of node.gates || []) {
      declared.push({ stageId: node.id, gateId: gate.gateId, declaredOnly: gate.declaredOnly === true, status: gate.status ?? null });
    }
    for (const record of node.gateRecords || []) {
      actual.push({
        stageId: node.id,
        gateId: record.gateId,
        status: record.status ?? null,
        attempt: record.attempt ?? null,
        evidencePath: record.evidence?.path || null
      });
    }
  }
  return { declared, actual };
}

// 产物行：artifacts 来自 run-graph.mjs 的 artifactsOf（path / sha256 / size / attempt / mediaType）。
// attempt 为空时按 1 兜底，与 panels/run-graph.jsx:90 的 `entry.attempt || 1` 保持一致。
export function buildArtifactRows(nodes) {
  const rows = [];
  for (const node of nodes || []) {
    for (const entry of node.artifacts || []) {
      rows.push({
        stageId: node.id,
        path: entry.path,
        sha256: entry.sha256 ?? null,
        size: entry.size ?? null,
        attempt: entry.attempt || 1,
        mediaType: entry.mediaType ?? null
      });
    }
  }
  return rows;
}

// run 级摘要：锁字段取自 runs:ledger 已经算好的 lock 摘要（ledgerEntry），
// 状态 / 图哈希 / 事件取自 runs:graph 已经返回的 graph。不额外发起任何查询。
export function buildRunSummary({ graph, ledgerEntry }) {
  const lock = ledgerEntry || null;
  const execution = lock?.execution || {};
  const selection = lock?.selection || {};
  const diagnostics = graph?.diagnostics || {};
  const events = Array.isArray(graph?.events) ? graph.events : [];
  return {
    title: `${graph?.platform || lock?.platform || '—'} / ${graph?.runId || lock?.runId || '—'}`,
    badges: [
      { text: graph?.runStatus || 'run 状态未记录', tone: graph?.runStatus === 'failed' ? 'bad' : graph?.runStatus === 'succeeded' ? 'good' : 'neutral' },
      { text: LOCK_TEXT[graph?.lockStatus] || graph?.lockStatus || '锁未读取', tone: graph?.lockStatus === 'ok' ? 'good' : 'warn' },
      { text: `图哈希 ${shortHash(graph?.graphSha256)}`, tone: 'neutral' }
    ],
    rows: [
      { label: '锁形态', value: lock?.schemaVersion || '—' },
      { label: '选择', value: [selection.workflow, selection.agent, selection.runner].filter(Boolean).join(' · ') || '—' },
      {
        label: '档位',
        value: [
          execution.rigor,
          execution.gated === null || execution.gated === undefined ? null : `gated=${execution.gated}`,
          execution.frozen === null || execution.frozen === undefined ? null : `frozen=${execution.frozen}`
        ].filter(Boolean).join(' · ') || '未记'
      },
      { label: '规模', value: `${execution.stageCount ?? '—'} 阶段 · ${lock?.resourceCount ?? '—'} 项资源` },
      { label: '创建时间', value: lock?.createdAt || '未记录' },
      { label: '事件', value: `${events.length} 条 · 事件链 ${diagnostics.eventChain || '未读取'} · 坏行 ${diagnostics.corruptLines ?? 0}` }
    ],
    resources: Array.isArray(lock?.resources) ? lock.resources : [],
    events: events.slice(-8).reverse()
  };
}
