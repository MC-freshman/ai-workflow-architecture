// 架构全景图面板（只读）：5 层全景拓扑 + 四表资源依赖图。
// 布局：全景拓扑按层手工分带（5 条泳道），四表依赖用 dagre 分层；
// 颜色全部走 styles/tokens.css 的语义 token（含既有 graph-* token），本文件不出现裸颜色字面量。
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ReactFlow, Background, Controls, MiniMap, MarkerType, Handle, Position } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import { EmptyState } from '../shared/EmptyState.jsx';

const STATE_LABEL = { ok: '通过', warn: '告警', fail: '失败', unverified: '未验证', 'n/a': '不适用' };
const STATE_TONE = { ok: 'good', warn: 'warn', fail: 'bad', unverified: 'neutral', 'n/a': 'neutral' };

const DEP_KIND_LABEL = {
  team: '团队',
  'embedded-agent': '内嵌专家',
  agent: '独立专家',
  workflow: '工作流',
  software: '软件配方',
  'temporary-ref': '临时跨仓引用'
};

const EDGE_KIND_LABEL = {
  orchestrates: '编排',
  delegates: '委托（虚线）',
  dispatches: '派发',
  reads: '读取',
  persists: '持久化',
  embeds: '内嵌',
  'binds-independent': '绑定独立专家',
  'role-binding': '角色绑定',
  'peer-lock': '同伴锁',
  workflow: '引用工作流',
  'uses-software': '使用软件',
  'uses-agent': '使用专家',
  'uses-team': '使用团队',
  'temporary-cross-repo': '临时跨仓引用'
};

const TOPO_NODE_W = 190;
const TOPO_NODE_H = 60;
const TOPO_GAP_X = 18;
const TOPO_GAP_Y = 14;
const TOPO_BAND_PAD_X = 20;
const TOPO_BAND_HEAD = 40;
const TOPO_BAND_PAD_BOTTOM = 20;
const TOPO_BAND_GAP = 22;
const TOPO_MAX_COLS = 5;

function toneOf(state) {
  return STATE_TONE[state] || 'neutral';
}

function TopoNode({ data }) {
  const tone = toneOf(data.state);
  return (
    <div className={`topo-node tone-${tone}`} title={`${data.label} · ${data.detail || ''}`}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0, pointerEvents: 'none' }} />
      <div className="topo-node-head">
        <span className="topo-node-label">{data.label}</span>
        <span className={`topo-state ${tone}`}>{STATE_LABEL[data.state] || STATE_LABEL.unverified}</span>
      </div>
      <div className="topo-node-sub">{data.subtitle || data.kind}</div>
      <Handle type="source" position={Position.Right} style={{ opacity: 0, pointerEvents: 'none' }} />
    </div>
  );
}

function DepNode({ data }) {
  const kind = data.kind || 'agent';
  return (
    <div className={`dep-node dep-kind-${kind}`} title={`${data.label} · ${data.subtitle || ''}`}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0, pointerEvents: 'none' }} />
      <div className="dep-node-head">
        <span className="dep-node-label">{data.label}</span>
        <span className="dep-kind">{DEP_KIND_LABEL[kind] || kind}</span>
      </div>
      <div className="dep-node-sub">{data.subtitle || data.path || '—'}</div>
      <Handle type="source" position={Position.Right} style={{ opacity: 0, pointerEvents: 'none' }} />
    </div>
  );
}

function BandNode({ data }) {
  return (
    <div className="topo-band" style={{ width: data.width, height: data.height }}>
      <div className="topo-band-head">
        <strong>{data.label}</strong>
        <span className="topo-band-desc">{data.description}</span>
      </div>
    </div>
  );
}

const NODE_TYPES = { topo: TopoNode, dep: DepNode, band: BandNode };

function layoutTopology(graph) {
  const nodeById = new Map((graph.nodes || []).map((node) => [node.id, node]));
  const layers = Array.isArray(graph.layers) ? graph.layers : [];
  const plans = layers.map((layer) => {
    const nodes = (layer.nodeIds || []).map((id) => nodeById.get(id)).filter(Boolean);
    const cols = Math.max(1, Math.min(nodes.length || 1, TOPO_MAX_COLS));
    const rows = Math.max(1, Math.ceil(nodes.length / cols));
    const width = TOPO_BAND_PAD_X * 2 + cols * TOPO_NODE_W + (cols - 1) * TOPO_GAP_X;
    const height = TOPO_BAND_HEAD + rows * TOPO_NODE_H + (rows - 1) * TOPO_GAP_Y + TOPO_BAND_PAD_BOTTOM;
    return { layer, nodes, cols, rows, width, height };
  });
  const maxWidth = Math.max(0, ...plans.map((plan) => plan.width));
  const bands = [];
  const nodes = [];
  let cursorY = 0;
  for (const plan of plans) {
    bands.push({
      id: `band:${plan.layer.id}`,
      type: 'band',
      position: { x: 0, y: cursorY },
      data: { label: plan.layer.label, description: plan.layer.description || '', width: maxWidth, height: plan.height },
      draggable: false,
      selectable: false,
      connectable: false,
      focusable: false,
      zIndex: -1,
      style: { width: maxWidth, height: plan.height, pointerEvents: 'none' }
    });
    plan.nodes.forEach((node, index) => {
      const col = index % plan.cols;
      const row = Math.floor(index / plan.cols);
      const x = TOPO_BAND_PAD_X + col * (TOPO_NODE_W + TOPO_GAP_X);
      const y = cursorY + TOPO_BAND_HEAD + row * (TOPO_NODE_H + TOPO_GAP_Y);
      nodes.push({
        id: node.id,
        type: 'topo',
        position: { x, y },
        data: node,
        style: { width: TOPO_NODE_W, height: TOPO_NODE_H }
      });
    });
    cursorY += plan.height + TOPO_BAND_GAP;
  }
  return { bands, nodes, height: Math.max(0, cursorY - TOPO_BAND_GAP) };
}

function layoutDependencies(graph) {
  const lib = new dagre.graphlib.Graph();
  lib.setGraph({ rankdir: 'LR', nodesep: 18, ranksep: 96, marginx: 20, marginy: 20 });
  lib.setDefaultEdgeLabel(() => ({}));
  const sizes = new Map();
  for (const node of graph.nodes || []) {
    const width = node.kind === 'team' ? 204 : (node.kind === 'embedded-agent' ? 186 : 178);
    const height = 56;
    sizes.set(node.id, { width, height });
    lib.setNode(node.id, { width, height });
  }
  for (const edge of graph.edges || []) {
    if (!lib.hasNode(edge.from) || !lib.hasNode(edge.to)) continue;
    if (edge.from === edge.to) continue;
    lib.setEdge(edge.from, edge.to);
  }
  dagre.layout(lib);
  const nodes = [];
  for (const node of graph.nodes || []) {
    const laid = lib.node(node.id);
    const size = sizes.get(node.id) || { width: 178, height: 56 };
    const x = laid && Number.isFinite(laid.x) ? laid.x - size.width / 2 : 0;
    const y = laid && Number.isFinite(laid.y) ? laid.y - size.height / 2 : 0;
    nodes.push({
      id: node.id,
      type: 'dep',
      position: { x, y },
      data: node,
      style: { width: size.width, height: size.height }
    });
  }
  return { nodes };
}

function neighborList(graph, nodeId) {
  const byId = new Map((graph.nodes || []).map((node) => [node.id, node]));
  const incoming = [];
  const outgoing = [];
  for (const edge of graph.edges || []) {
    const edgeKind = edge.kind || edge.edgeKind || null;
    if (edge.to === nodeId) {
      const other = byId.get(edge.from);
      if (other) incoming.push({ id: other.id, label: other.label, kind: other.kind, layer: other.layer || null, edgeKind });
    }
    if (edge.from === nodeId) {
      const other = byId.get(edge.to);
      if (other) outgoing.push({ id: other.id, label: other.label, kind: other.kind, layer: other.layer || null, edgeKind });
    }
  }
  return { incoming, outgoing };
}

function miniColor(node) {
  if (node.type === 'band') return 'var(--graph-group-fill)';
  if (node.type === 'topo') {
    const tone = toneOf(node.data?.state);
    if (tone === 'good') return 'var(--good)';
    if (tone === 'warn') return 'var(--warn)';
    if (tone === 'bad') return 'var(--bad)';
    return 'var(--muted)';
  }
  const map = {
    team: 'var(--accent)',
    'embedded-agent': 'var(--good)',
    agent: 'var(--accent-2)',
    workflow: 'var(--muted)',
    software: 'var(--good)',
    'temporary-ref': 'var(--warn)'
  };
  return map[node.data?.kind] || 'var(--muted)';
}

function downloadJson(filename, payload) {
  const blob = new window.Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = window.URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}

function errorText(error) {
  return String(error?.message ?? error ?? '').replace(/^Error invoking remote method '[^']+':\s*/, '').replace(/^(?:Error:\s*)+/, '').trim();
}

export function ArchitectureTopologyPanel({ api, workspace, setMessage, reportInspectorSelection }) {
  const [mode, setMode] = useState('topology');
  const [topoBase, setTopoBase] = useState(null);
  const [topoOverlay, setTopoOverlay] = useState(null);
  const [topoPhase, setTopoPhase] = useState('idle');
  const [topoError, setTopoError] = useState(null);
  const [overlayBusy, setOverlayBusy] = useState(false);
  const [overlayError, setOverlayError] = useState(null);
  const [deps, setDeps] = useState(null);
  const [depsPhase, setDepsPhase] = useState('idle');
  const [depsError, setDepsError] = useState(null);
  const [query, setQuery] = useState('');
  const [kindFilter, setKindFilter] = useState('all');
  const [selectedId, setSelectedId] = useState(null);
  const [fitNonce, setFitNonce] = useState(0);
  const topoSeq = useRef(0);
  const depsSeq = useRef(0);

  const clearSelection = useCallback(() => {
    setSelectedId(null);
    if (typeof reportInspectorSelection === 'function') reportInspectorSelection(null);
  }, [reportInspectorSelection]);

  const loadTopology = useCallback(async () => {
    const seq = ++topoSeq.current;
    setTopoPhase('loading');
    setTopoError(null);
    if (!workspace) { setTopoBase(null); setTopoPhase('idle'); return; }
    if (!api?.readArchitectureTopology) {
      setTopoPhase('error');
      setTopoError('当前 preload 尚未暴露 readArchitectureTopology（请运行 npm run generate:preload）。');
      return;
    }
    try {
      const graph = await api.readArchitectureTopology({ workspaceRoot: workspace });
      if (seq !== topoSeq.current) return;
      setTopoBase(graph);
      setTopoPhase('ready');
    } catch (err) {
      if (seq !== topoSeq.current) return;
      setTopoPhase('error');
      setTopoError(errorText(err));
    }
  }, [api, workspace]);

  const loadDependencies = useCallback(async () => {
    const seq = ++depsSeq.current;
    setDepsPhase('loading');
    setDepsError(null);
    if (!workspace) { setDeps(null); setDepsPhase('idle'); return; }
    if (!api?.readResourceDependencyGraph) {
      setDepsPhase('error');
      setDepsError('当前 preload 尚未暴露 readResourceDependencyGraph（请运行 npm run generate:preload）。');
      return;
    }
    try {
      const graph = await api.readResourceDependencyGraph({ workspaceRoot: workspace });
      if (seq !== depsSeq.current) return;
      setDeps(graph);
      setDepsPhase('ready');
    } catch (err) {
      if (seq !== depsSeq.current) return;
      setDepsPhase('error');
      setDepsError(errorText(err));
    }
  }, [api, workspace]);

  useEffect(() => {
    topoSeq.current += 1;
    depsSeq.current += 1;
    setTopoBase(null);
    setTopoOverlay(null);
    setTopoError(null);
    setOverlayError(null);
    setDeps(null);
    setDepsError(null);
    setDepsPhase('idle');
    setSelectedId(null);
    setQuery('');
    setKindFilter('all');
    if (typeof reportInspectorSelection === 'function') reportInspectorSelection(null);
    void loadTopology();
    return () => { topoSeq.current += 1; depsSeq.current += 1; };
  }, [workspace, loadTopology, reportInspectorSelection]);

  useEffect(() => {
    if (mode !== 'deps' || !workspace) return;
    if (deps || depsPhase === 'loading') return;
    void loadDependencies();
  }, [mode, workspace, deps, depsPhase, loadDependencies]);

  const activeTopo = topoOverlay?.graph || topoBase;
  const activeDoctor = topoOverlay?.report || null;
  const topoLayout = useMemo(() => (activeTopo ? layoutTopology(activeTopo) : null), [activeTopo]);
  const depsLayout = useMemo(() => (deps ? layoutDependencies(deps) : null), [deps]);

  const topoFlowNodes = useMemo(() => {
    if (!topoLayout) return [];
    return [
      ...topoLayout.bands,
      ...topoLayout.nodes.map((node) => ({ ...node, selected: node.id === selectedId }))
    ];
  }, [topoLayout, selectedId]);

  const topoFlowEdges = useMemo(() => {
    if (!activeTopo) return [];
    return (activeTopo.edges || []).map((edge) => {
      const dashed = edge.dashed === true || edge.kind === 'delegates';
      const color = dashed ? 'var(--graph-edge-marker)' : 'var(--graph-edge)';
      return {
        id: edge.id,
        source: edge.from,
        target: edge.to,
        style: { stroke: color, strokeWidth: 1.5, strokeDasharray: dashed ? '6 4' : undefined },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        data: { edgeKind: edge.kind }
      };
    });
  }, [activeTopo]);

  const depSearch = useMemo(() => {
    const empty = { active: false, noMatch: false, matched: new Set(), neighbors: new Set() };
    if (!deps) return empty;
    const q = query.trim().toLowerCase();
    const hasFilter = kindFilter !== 'all';
    const active = Boolean(q) || hasFilter || Boolean(selectedId);
    if (!active) return empty;
    const matched = new Set();
    for (const node of deps.nodes || []) {
      const kindOk = !hasFilter || node.kind === kindFilter;
      const text = `${node.label || ''} ${node.id || ''} ${node.subtitle || ''} ${node.path || ''}`.toLowerCase();
      const queryOk = !q || text.includes(q);
      if (kindOk && queryOk && (q || hasFilter)) matched.add(node.id);
    }
    if (selectedId) {
      const selectedNode = (deps.nodes || []).find((node) => node.id === selectedId);
      if (selectedNode && (!hasFilter || selectedNode.kind === kindFilter) && (!q || `${selectedNode.label || ''} ${selectedNode.id || ''} ${selectedNode.subtitle || ''} ${selectedNode.path || ''}`.toLowerCase().includes(q))) {
        matched.add(selectedId);
      }
    }
    if (matched.size === 0) return { ...empty, active: Boolean(q || hasFilter), noMatch: true };
    const neighbors = new Set();
    for (const edge of deps.edges || []) {
      if (matched.has(edge.from) && !matched.has(edge.to)) neighbors.add(edge.to);
      if (matched.has(edge.to) && !matched.has(edge.from)) neighbors.add(edge.from);
    }
    return { active: true, noMatch: false, matched, neighbors };
  }, [deps, query, kindFilter, selectedId]);

  const depFlowNodes = useMemo(() => {
    if (!depsLayout) return [];
    return depsLayout.nodes.map((node) => {
      let className = '';
      if (depSearch.active) {
        if (depSearch.matched.has(node.id)) className = 'dep-match';
        else if (depSearch.neighbors.has(node.id)) className = 'dep-neighbor';
        else className = 'dep-dim';
      }
      return { ...node, className, selected: node.id === selectedId };
    });
  }, [depsLayout, depSearch, selectedId]);

  const depFlowEdges = useMemo(() => {
    if (!deps) return [];
    const focus = depSearch.active ? new Set([...depSearch.matched, ...depSearch.neighbors]) : null;
    return (deps.edges || []).map((edge) => {
      const temporary = edge.edgeKind === 'temporary-cross-repo';
      const color = temporary ? 'var(--warn)' : 'var(--graph-edge)';
      const touched = focus ? (focus.has(edge.from) || focus.has(edge.to)) : true;
      return {
        id: edge.id,
        source: edge.from,
        target: edge.to,
        style: {
          stroke: color,
          strokeWidth: temporary ? 2.2 : 1.2,
          strokeDasharray: temporary ? '7 4' : undefined,
          opacity: touched ? 1 : 0.12
        },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 13, height: 13 },
        data: { edgeKind: edge.edgeKind }
      };
    });
  }, [deps, depSearch]);

  const selectTopoNode = (id) => {
    if (!activeTopo) return;
    const node = (activeTopo.nodes || []).find((entry) => entry.id === id);
    if (!node) return;
    setSelectedId(id);
    reportInspectorSelection?.({
      kind: 'arch-node',
      node,
      neighbors: neighborList(activeTopo, id),
      graphMeta: {
        schema: activeTopo.schema,
        mode: 'topology',
        generatedAt: activeTopo.generatedAt,
        counts: activeTopo.counts,
        doctorOverlay: activeTopo.doctorOverlay,
        layers: (activeTopo.layers || []).map((layer) => ({ id: layer.id, label: layer.label })),
        caveats: activeTopo.caveats || []
      }
    });
  };

  const selectDepNode = (id) => {
    if (!deps) return;
    const node = (deps.nodes || []).find((entry) => entry.id === id);
    if (!node) return;
    setSelectedId(id);
    reportInspectorSelection?.({
      kind: 'dep-node',
      node,
      neighbors: neighborList(deps, id),
      graphMeta: {
        schema: deps.schema,
        mode: 'dependencies',
        generatedAt: deps.generatedAt,
        counts: deps.counts,
        warnings: deps.warnings || []
      }
    });
  };

  const applyDoctorOverlay = async () => {
    if (!workspace || overlayBusy) return;
    if (!api?.diagnoseMultiEnd || !api?.readArchitectureTopology) {
      setOverlayError('当前 preload 缺少 diagnoseMultiEnd 或 readArchitectureTopology（请运行 npm run generate:preload）。');
      return;
    }
    setOverlayBusy(true);
    setOverlayError(null);
    try {
      const doctorReport = await api.diagnoseMultiEnd({ workspaceRoot: workspace });
      const graph = await api.readArchitectureTopology({ workspaceRoot: workspace, doctorReport });
      setTopoOverlay({ report: doctorReport, graph });
      setMode('topology');
      clearSelection();
      setFitNonce((value) => value + 1);
      setMessage?.('已把实时多端体检读数叠加到架构全景（只读，未写入任何文件）。');
    } catch (err) {
      setOverlayError(errorText(err));
    } finally {
      setOverlayBusy(false);
    }
  };

  const switchMode = (next) => {
    if (next === mode) return;
    setMode(next);
    clearSelection();
    setFitNonce((value) => value + 1);
  };

  const topoTabRef = useRef(null);
  const depsTabRef = useRef(null);
  const handleTabKeyDown = (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const order = ['topology', 'deps'];
    const index = order.indexOf(mode);
    const next = order[(index + (event.key === 'ArrowRight' ? 1 : order.length - 1)) % order.length];
    switchMode(next);
    (next === 'topology' ? topoTabRef : depsTabRef).current?.focus?.();
  };

  const exportCurrent = () => {
    const payload = mode === 'topology' ? activeTopo : deps;
    if (!payload) return;
    const filename = mode === 'topology' ? 'arch-topology.json' : 'resource-dep-graph.json';
    try {
      downloadJson(filename, payload);
      setMessage?.(`已导出 ${filename}（只读快照）。`);
    } catch (err) {
      setMessage?.(`导出失败：${errorText(err)}`);
    }
  };

  const selectedNode = mode === 'topology'
    ? (activeTopo?.nodes || []).find((node) => node.id === selectedId) || null
    : (deps?.nodes || []).find((node) => node.id === selectedId) || null;

  const flowKey = mode === 'topology'
    ? `topology:${activeTopo?.generatedAt || 'none'}:${fitNonce}`
    : `deps:${deps?.generatedAt || 'none'}:${fitNonce}`;

  const topoCounts = activeTopo?.counts || null;
  const depCounts = deps?.counts || null;

  return (
    <section className="panel arch-panel" aria-label="架构全景">
      <div className="panel-title">
        <span>架构全景（只读）</span>
        <div className="panel-tools arch-tools">
          <div className="arch-tabs" role="tablist" aria-label="架构图模式" onKeyDown={handleTabKeyDown}>
            <button
              ref={topoTabRef}
              id="arch-tab-topology"
              type="button"
              role="tab"
              aria-selected={mode === 'topology'}
              aria-controls="arch-panel-topology"
              tabIndex={mode === 'topology' ? 0 : -1}
              className={mode === 'topology' ? 'arch-tab active' : 'arch-tab'}
              onClick={() => switchMode('topology')}
            >
              全景拓扑
            </button>
            <button
              ref={depsTabRef}
              id="arch-tab-deps"
              type="button"
              role="tab"
              aria-selected={mode === 'deps'}
              aria-controls="arch-panel-deps"
              tabIndex={mode === 'deps' ? 0 : -1}
              className={mode === 'deps' ? 'arch-tab active' : 'arch-tab'}
              onClick={() => switchMode('deps')}
            >
              四表依赖
            </button>
          </div>
        </div>
      </div>

      <div className="panel-tools arch-toolbar">
        {mode === 'topology' ? (
          <>
            <button type="button" className="small-button primary-small" disabled={overlayBusy || topoPhase === 'loading'} onClick={() => void applyDoctorOverlay()}>
              {overlayBusy ? '叠加体检中…' : (topoOverlay ? '重新叠加多端体检' : '叠加多端体检')}
            </button>
            {topoOverlay ? (
              <>
                <button type="button" className="small-button" disabled={overlayBusy} onClick={() => { setTopoOverlay(null); clearSelection(); setFitNonce((value) => value + 1); }}>
                  移除体检叠加
                </button>
                <span className="pill good">已叠加实时体检（{activeDoctor?.summary?.needsAttentionCount ?? 0} 个客户端需关注）</span>
              </>
            ) : null}
          </>
        ) : (
          <>
            <label className="muted" htmlFor="arch-search">搜索</label>
            <input
              id="arch-search"
              className="filter-input"
              type="search"
              placeholder="按名称 / 路径 / 版本过滤"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <label className="muted" htmlFor="arch-kind">类型</label>
            <select id="arch-kind" className="version-select" value={kindFilter} onChange={(event) => setKindFilter(event.target.value)}>
              <option value="all">全部类型</option>
              <option value="team">团队</option>
              <option value="embedded-agent">内嵌专家</option>
              <option value="agent">独立专家</option>
              <option value="workflow">工作流</option>
              <option value="software">软件配方</option>
              <option value="temporary-ref">临时跨仓引用</option>
            </select>
            {(query || kindFilter !== 'all' || selectedId) ? (
              <button type="button" className="small-button" onClick={() => { setQuery(''); setKindFilter('all'); clearSelection(); }}>
                清除过滤
              </button>
            ) : null}
          </>
        )}
        <button type="button" className="small-button" onClick={() => setFitNonce((value) => value + 1)}>Fit View</button>
        <button
          type="button"
          className="small-button"
          disabled={!(mode === 'topology' ? activeTopo : deps)}
          onClick={exportCurrent}
        >
          导出 JSON
        </button>
      </div>

      <div id="arch-panel-topology" role="tabpanel" aria-labelledby="arch-tab-topology" hidden={mode !== 'topology'}>
      {mode === 'topology' && topoPhase === 'loading' && !activeTopo ? (
        <div className="panel-loading" role="status">正在读取架构全景（仅元数据，不读取平台 runtime/）…</div>
      ) : null}
      {mode === 'topology' && topoPhase === 'error' && !activeTopo ? (
        <div className="block-card bad" role="alert">
          <strong>架构全景读取失败</strong>
          <div className="consent-note">{topoError}</div>
          <button type="button" className="small-button" onClick={() => void loadTopology()}>重试</button>
        </div>
      ) : null}
      {mode === 'topology' && overlayError ? (
        <div className="block-card bad" role="alert">
          <strong>叠加多端体检失败</strong>
          <div className="consent-note">{overlayError}</div>
        </div>
      ) : null}
      {mode === 'topology' && activeTopo && (activeTopo.nodes || []).length === 0 ? (
        <EmptyState compact title="没有可显示的架构节点" text="workspace 缺少 config/client-map.json 或四张管理表。" />
      ) : null}

      {mode === 'topology' && activeTopo && (activeTopo.nodes || []).length > 0 ? (
        <>
          <div className="arch-flow" role="group" aria-label="架构全景拓扑图（只读画布）" style={{ height: 560 }}>
            <ReactFlow
              key={flowKey}
              nodes={topoFlowNodes}
              edges={topoFlowEdges}
              nodeTypes={NODE_TYPES}
              fitView
              fitViewOptions={{ padding: 0.12 }}
              minZoom={0.1}
              maxZoom={1.6}
              proOptions={{ hideAttribution: true }}
              nodesDraggable={false}
              nodesConnectable={false}
              elementsSelectable
              onNodeClick={(_event, node) => { if (node.type !== 'band') selectTopoNode(node.id); }}
              onPaneClick={clearSelection}
            >
              <Background />
              <Controls showInteractive={false} />
              <MiniMap nodeColor={miniColor} pannable zoomable />
            </ReactFlow>
          </div>
          <div className="arch-legend">
            <span className="arch-legend-item"><span className="arch-line solid" aria-hidden="true" />直接调度 / 读取 / 持久化</span>
            <span className="arch-legend-item"><span className="arch-line dashed" aria-hidden="true" />委托（delegated，虚线）</span>
            <span className="arch-legend-item"><span className="topo-state good">通过</span></span>
            <span className="arch-legend-item"><span className="topo-state warn">告警</span></span>
            <span className="arch-legend-item"><span className="topo-state bad">失败</span></span>
            <span className="arch-legend-item"><span className="topo-state neutral">未验证</span></span>
            <span className="muted">未叠加体检时所有节点状态为「未验证」；虚线用于 delegated 派发。</span>
          </div>
          <div className="muted arch-meta">
            {topoCounts
              ? `${topoCounts.layers} 层 · ${topoCounts.nodes} 节点 · ${topoCounts.edges} 边 · 平台 ${topoCounts.platforms} · 客户端 ${topoCounts.clients} · 管理表 ${topoCounts.registries}`
              : null}
            {activeTopo.doctorOverlay ? ' · 健康状态来自本次叠加的多端体检' : ' · 尚未叠加体检（unverified）'}
            {activeTopo.generatedAt ? ` · 生成于 ${activeTopo.generatedAt}` : ''}
          </div>
          {(activeTopo.warnings || []).length ? (
            <details className="arch-details">
              <summary>读取告警（{activeTopo.warnings.length}）</summary>
              <ul className="arch-warn-list">
                {activeTopo.warnings.map((warning) => <li key={warning}>{warning}</li>)}
              </ul>
            </details>
          ) : null}
        </>
      ) : null}
      </div>

      <div id="arch-panel-deps" role="tabpanel" aria-labelledby="arch-tab-deps" hidden={mode !== 'deps'}>
      {mode === 'deps' && depsPhase === 'loading' && !deps ? (
        <div className="panel-loading" role="status">正在读取四表依赖图（团队 / 内嵌专家 / 独立专家 / 软件配方）…</div>
      ) : null}
      {mode === 'deps' && depsPhase === 'error' && !deps ? (
        <div className="block-card bad" role="alert">
          <strong>四表依赖图读取失败</strong>
          <div className="consent-note">{depsError}</div>
          <button type="button" className="small-button" onClick={() => void loadDependencies()}>重试</button>
        </div>
      ) : null}
      {mode === 'deps' && deps && (deps.nodes || []).length === 0 ? (
        <EmptyState compact title="四表依赖图为空" text="management registries 中没有可显示的节点。" />
      ) : null}

      {mode === 'deps' && deps && (deps.nodes || []).length > 0 ? (
        <>
          <div className="arch-flow" role="group" aria-label="四表资源依赖图（只读画布）" style={{ height: 600 }}>
            <ReactFlow
              key={flowKey}
              nodes={depFlowNodes}
              edges={depFlowEdges}
              nodeTypes={NODE_TYPES}
              fitView
              fitViewOptions={{ padding: 0.08 }}
              minZoom={0.05}
              maxZoom={1.6}
              proOptions={{ hideAttribution: true }}
              nodesDraggable={false}
              nodesConnectable={false}
              elementsSelectable
              onNodeClick={(_event, node) => selectDepNode(node.id)}
              onPaneClick={clearSelection}
            >
              <Background />
              <Controls showInteractive={false} />
              <MiniMap nodeColor={miniColor} pannable zoomable />
            </ReactFlow>
          </div>
          <div className="arch-legend">
            <span className="arch-legend-item"><span className="dep-kind-chip dep-kind-team">团队</span></span>
            <span className="arch-legend-item"><span className="dep-kind-chip dep-kind-embedded-agent">内嵌专家</span></span>
            <span className="arch-legend-item"><span className="dep-kind-chip dep-kind-agent">独立专家</span></span>
            <span className="arch-legend-item"><span className="dep-kind-chip dep-kind-workflow">工作流</span></span>
            <span className="arch-legend-item"><span className="dep-kind-chip dep-kind-software">软件配方</span></span>
            <span className="arch-legend-item"><span className="dep-kind-chip dep-kind-temporary-ref">临时跨仓引用</span></span>
            <span className="arch-legend-item"><span className="arch-line warn-dashed" aria-hidden="true" />临时跨仓引用边（高亮虚线）</span>
          </div>
          {depSearch.noMatch ? (
            <p className="pill warn" role="status">没有匹配「{query || kindFilter}」的节点；调整搜索或类型过滤。</p>
          ) : null}
          {depSearch.active && !depSearch.noMatch ? (
            <div className="muted arch-meta" role="status">
              高亮 {depSearch.matched.size} 个匹配节点与 {depSearch.neighbors.size} 个直连上下游节点；其余节点已暗淡。
            </div>
          ) : null}
          <div className="muted arch-meta">
            {depCounts
              ? `团队 ${depCounts.teams} · 内嵌专家 ${depCounts.embeddedAgents} · 独立专家 ${depCounts.agents} · 工作流 ${depCounts.workflows} · 软件配方 ${depCounts.software} · 临时跨仓引用 ${depCounts.temporaryRefs} · 边 ${depCounts.edges}`
              : null}
            {depCounts && depCounts.unregisteredWorkflowRefs
              ? ` · 未登记工作流引用 ${depCounts.unregisteredWorkflowRefs} 个（已跳过建边，不阻塞视图）`
              : ''}
            {depCounts && depCounts.temporaryCrossRepoEdges
              ? ` · 临时跨仓边 ${depCounts.temporaryCrossRepoEdges}`
              : ''}
          </div>
          {(deps.warnings || []).length ? (
            <details className="arch-details">
              <summary>读取告警（{deps.warnings.length}）</summary>
              <ul className="arch-warn-list">
                {deps.warnings.map((warning, index) => <li key={`${warning}:${index}`}>{warning}</li>)}
              </ul>
            </details>
          ) : null}
        </>
      ) : null}
      </div>

      {selectedNode ? (
        <div className="muted arch-meta" role="status">
          已选 {selectedNode.label || selectedNode.id} · 详情见右侧检查器（{mode === 'topology' ? '架构节点' : '资源节点'}）。
        </div>
      ) : (
        <div className="muted arch-meta">点任一节点可在右侧检查器查看详情与上下游关系。</div>
      )}
    </section>
  );
}
