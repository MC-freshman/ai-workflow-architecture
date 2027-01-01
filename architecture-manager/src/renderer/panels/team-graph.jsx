// 方案 段D P-D2（升级）：构成图面板（只读）。
// 定义态：角色→agent 绑定、并行组容器、门禁徽标、修复回边、编排预算（ai-team-graph/v2）。
// 编排态：T3 跨端编排图（docs/ 候选 P 表或粘贴 Markdown/JSON），ready 高亮、写域冲突边、环警告、无效绑定徽标。
// 只读：不执行任何阶段；颜色全部走 styles/tokens.css 的 token。
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ReactFlow, Background, Controls, MiniMap, MarkerType, Handle, Position } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import { buildDefinitionView, layoutDefinitionView } from './definition-view.mjs';
import { EmptyState } from '../shared/EmptyState.jsx';

const T3_NODE_W = 218;
const T3_NODE_H = 86;

function DefNode({ data }) {
  return (
    <div className="def-node" title={`${data.id}${data.worker ? ` · ${data.worker}` : ''}`}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0, pointerEvents: 'none' }} />
      <span className="def-node-bar" style={{ background: data.color }} aria-hidden="true" />
      <div className="def-node-body">
        <div className="def-node-head">
          <span className="def-node-id">{data.id}</span>
          {data.gate ? <span className="def-node-gate">门禁 {data.gate.type}</span> : null}
        </div>
        <div className="def-node-sub">
          {data.agent ? `${data.agent}${data.agentVersion ? ` @${data.agentVersion}` : ''}` : (data.worker || '—')}
        </div>
        <div className="def-node-foot">
          {data.group ? `并行组 ${data.group}` : '顶层阶段'}
          {data.repair ? ` · 修复${data.repair.maxIterations ? ` ≤${data.repair.maxIterations} 轮` : ''}` : ''}
        </div>
      </div>
      <Handle type="source" position={Position.Right} style={{ opacity: 0, pointerEvents: 'none' }} />
    </div>
  );
}

function DefGroup({ data }) {
  return (
    <div className="def-group" style={{ width: data.width, height: data.height }}>
      <span className="def-group-label">{data.label}</span>
    </div>
  );
}

function T3Node({ data }) {
  const tone = data.cycle ? 'bad' : (data.blockedByCycle ? 'warn' : (data.ready ? 'good' : 'neutral'));
  return (
    <div className={`t3-node tone-${tone}`} title={data.goal || data.id}>
      <Handle type="target" position={Position.Top} style={{ opacity: 0, pointerEvents: 'none' }} />
      <div className="t3-node-head">
        <span className="t3-node-id">{data.id}</span>
        <span className="t3-node-badges">
          {data.ready ? <span className="t3-badge good">ready</span> : null}
          {data.readinessEvaluated === false ? <span className="t3-badge neutral">未评估前置</span> : null}
          {data.cycle ? <span className="t3-badge bad">环内节点</span> : null}
          {data.blockedByCycle ? <span className="t3-badge warn">受环阻塞</span> : null}
          {data.invalidBinding ? <span className="t3-badge warn">无效绑定</span> : null}
          {data.conflicts?.length ? <span className="t3-badge warn">写域冲突</span> : null}
        </span>
      </div>
      <div className="t3-node-goal">{data.goal || '（未声明目标）'}</div>
      <div className="t3-node-foot">
        <span>绑定 {data.bind?.end || '—'}/{data.bind?.client || '—'}</span>
        <span>写域 {(data.writeScope || []).join(', ') || '—'}</span>
      </div>
      <Handle type="source" position={Position.Bottom} style={{ opacity: 0, pointerEvents: 'none' }} />
    </div>
  );
}

const NODE_TYPES = { def: DefNode, defGroup: DefGroup, t3: T3Node };

function errorText(error) {
  return String(error?.message ?? error ?? '').replace(/^Error invoking remote method '[^']+':\s*/, '').replace(/^(?:Error:\s*)+/, '').trim();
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

function layoutT3(t3Graph) {
  const lib = new dagre.graphlib.Graph();
  lib.setGraph({ rankdir: 'TB', nodesep: 36, ranksep: 62, marginx: 20, marginy: 20 });
  lib.setDefaultEdgeLabel(() => ({}));
  for (const node of t3Graph.nodes || []) {
    if (!node || typeof node.id !== 'string') continue;
    lib.setNode(node.id, { width: T3_NODE_W, height: T3_NODE_H });
  }
  for (const edge of t3Graph.edges || []) {
    if (!edge || edge.kind === 'write-conflict') continue;
    if (edge.from === edge.to) continue;
    if (!lib.hasNode(edge.from) || !lib.hasNode(edge.to)) continue;
    if (lib.edge(edge.from, edge.to)) continue;
    lib.setEdge(edge.from, edge.to);
  }
  dagre.layout(lib);
  const result = [];
  for (const node of t3Graph.nodes || []) {
    const laid = lib.node(node.id);
    const x = laid && Number.isFinite(laid.x) ? laid.x - T3_NODE_W / 2 : 0;
    const y = laid && Number.isFinite(laid.y) ? laid.y - T3_NODE_H / 2 : 0;
    result.push({ id: node.id, type: 't3', position: { x, y }, data: node, style: { width: T3_NODE_W, height: T3_NODE_H } });
  }
  return result;
}

export function TeamGraphPanel({ api, workspace, documentSummaries, reportInspectorSelection, setMessage, setView }) {
  const [mode, setMode] = useState('definition');
  const [kind, setKind] = useState('team');
  const [id, setId] = useState('sw-dev');
  const [list, setList] = useState(null);
  const [graph, setGraph] = useState(null);
  const [error, setError] = useState(null);
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [fitNonce, setFitNonce] = useState(0);
  const request = useRef(0);
  const defTabRef = useRef(null);
  const t3TabRef = useRef(null);

  // T3 编排态状态
  const [t3Sources, setT3Sources] = useState(null);
  const [t3SourcesError, setT3SourcesError] = useState(null);
  const [t3Path, setT3Path] = useState('');
  const [t3Graph, setT3Graph] = useState(null);
  const [t3Error, setT3Error] = useState(null);
  const [t3Loading, setT3Loading] = useState(false);
  const [t3PasteOpen, setT3PasteOpen] = useState(false);
  const [t3Paste, setT3Paste] = useState('');
  const [t3PasteError, setT3PasteError] = useState(null);
  const [t3SelectedId, setT3SelectedId] = useState(null);
  const t3Seq = useRef(0);

  useEffect(() => {
    let alive = true;
    setList(null);
    if (!workspace) return undefined;
    api.listDefinitions({ workspaceRoot: workspace })
      .then((value) => {
        if (!alive) return;
        setList(value);
        const options = kind === 'team' ? value.teams : value.workflows;
        if (options.length > 0 && !options.some((option) => option.id === id)) setId(options[0].id);
      })
      .catch((err) => { if (alive) setError(String(err?.message || err)); });
    return () => { alive = false; };
  }, [api, workspace, kind]);

  useEffect(() => {
    const version = ++request.current;
    setError(null);
    if (!workspace || !id) { setGraph(null); return undefined; }
    api.inspectDefinition({ workspaceRoot: workspace, kind, id })
      .then((value) => { if (version === request.current) { setGraph(value); setSelectedNodeId(null); } })
      .catch((err) => { if (version === request.current) { setGraph(null); setError(String(err?.message || err)); } });
    return () => { request.current++; };
  }, [api, workspace, kind, id]);

  const view = useMemo(() => (graph ? buildDefinitionView(graph) : null), [graph]);
  const laid = useMemo(() => (view ? layoutDefinitionView(view) : null), [view]);
  const options = list ? (kind === 'team' ? list.teams : list.workflows) : [];

  const defFlowNodes = useMemo(() => {
    if (!view || !laid) return [];
    const groups = laid.boxes.map((box) => ({
      id: `group:${box.id}`,
      type: 'defGroup',
      position: { x: box.x, y: box.y },
      data: { label: box.label, width: box.width, height: box.height },
      draggable: false,
      selectable: false,
      connectable: false,
      focusable: false,
      zIndex: -1,
      style: { width: box.width, height: box.height, pointerEvents: 'none' }
    }));
    const nodes = view.nodes.map((node) => {
      const position = laid.positions[node.id] || { x: 0, y: 0 };
      return {
        id: node.id,
        type: 'def',
        position: { x: position.x, y: position.y },
        data: node,
        style: { width: laid.nodeSize.width, height: laid.nodeSize.height },
        selected: node.id === selectedNodeId
      };
    });
    return [...groups, ...nodes];
  }, [view, laid, selectedNodeId]);

  const defFlowEdges = useMemo(() => {
    if (!view) return [];
    const base = view.edges.map((edge) => ({
      id: `def:${edge.id}`,
      source: edge.from,
      target: edge.to,
      style: { stroke: 'var(--graph-edge)', strokeWidth: 1.6 },
      markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--graph-edge-marker)', width: 15, height: 15 }
    }));
    const repairs = view.nodes.filter((node) => node.repair).map((node) => {
      const target = (node.dependsOn || []).find((dep) => view.nodes.some((other) => other.id === dep)) || node.id;
      return {
        id: `repair:${node.id}`,
        source: node.id,
        target,
        className: 'def-repair-edge',
        style: { stroke: 'var(--graph-repair-stroke)', strokeWidth: 1.5, strokeDasharray: '5 3' },
        markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--graph-repair-ink)', width: 14, height: 14 },
        label: `不通过 → 修复${node.repair.maxIterations ? ` ≤${node.repair.maxIterations} 轮` : ''}`,
        labelStyle: { fill: 'var(--graph-repair-ink)', fontSize: 10 },
        labelBgStyle: { fill: 'var(--panel)' }
      };
    });
    return [...base, ...repairs];
  }, [view]);

  const t3Layout = useMemo(() => (t3Graph ? layoutT3(t3Graph) : null), [t3Graph]);

  const t3FlowNodes = useMemo(() => {
    if (!t3Graph || !t3Layout) return [];
    const invalidByNode = new Map((t3Graph.invalidBindings || []).map((item) => [item.nodeId, item.reason]));
    return t3Layout.map((flowNode) => ({
      ...flowNode,
      selected: flowNode.id === t3SelectedId,
      data: {
        ...flowNode.data,
        invalidBinding: invalidByNode.get(flowNode.id) || null,
        conflicts: (t3Graph.writeConflicts || []).filter((conflict) => conflict.from === flowNode.id || conflict.to === flowNode.id)
      }
    }));
  }, [t3Graph, t3Layout, t3SelectedId]);

  const t3FlowEdges = useMemo(() => {
    if (!t3Graph) return [];
    return (t3Graph.edges || []).map((edge) => {
      const conflict = edge.kind === 'write-conflict';
      const color = conflict ? 'var(--bad)' : 'var(--graph-edge)';
      const touchesFocus = !t3SelectedId || edge.from === t3SelectedId || edge.to === t3SelectedId;
      return {
        id: `t3:${edge.id}`,
        source: edge.from,
        target: edge.to,
        style: {
          stroke: color,
          strokeWidth: conflict ? 2 : 1.6,
          strokeDasharray: conflict ? '5 3' : undefined,
          opacity: touchesFocus ? 1 : 0.3
        },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        label: conflict ? `写域冲突：${(edge.scope || []).join(', ')}` : undefined,
        labelStyle: { fill: conflict ? 'var(--bad)' : 'var(--muted)', fontSize: 10 },
        labelBgStyle: { fill: 'var(--panel)' }
      };
    });
  }, [t3Graph, t3SelectedId]);

  // T3 候选源（docs/ 下 P 表 / JSON 图）
  useEffect(() => {
    if (mode !== 't3' || !workspace) return undefined;
    if (!api?.listT3GraphSources) {
      setT3Sources(null);
      setT3SourcesError('当前 preload 尚未暴露 listT3GraphSources（请运行 npm run generate:preload）。');
      return undefined;
    }
    let alive = true;
    setT3SourcesError(null);
    api.listT3GraphSources({ workspaceRoot: workspace })
      .then((value) => {
        if (!alive) return;
        const sources = value?.sources || [];
        setT3Sources(sources);
        if (sources.length > 0) {
          setT3Path((current) => (sources.some((item) => item.path === current) ? current : sources[0].path));
        } else {
          setT3Path('');
          setT3Graph(null);
        }
      })
      .catch((err) => {
        if (!alive) return;
        setT3Sources([]);
        setT3SourcesError(errorText(err));
      });
    return () => { alive = false; };
  }, [mode, workspace, api]);

  // 读取选中的 docs/ 候选图
  useEffect(() => {
    if (mode !== 't3' || !workspace || !t3Path) return undefined;
    const seq = ++t3Seq.current;
    setT3Loading(true);
    setT3Error(null);
    api.readT3OrchestrationGraph({ workspaceRoot: workspace, relativePath: t3Path })
      .then((value) => {
        if (seq !== t3Seq.current) return;
        setT3Graph(value);
        setT3SelectedId(null);
        setT3Loading(false);
      })
      .catch((err) => {
        if (seq !== t3Seq.current) return;
        setT3Graph(null);
        setT3Error(errorText(err));
        setT3Loading(false);
      });
    return () => { t3Seq.current += 1; };
  }, [mode, workspace, api, t3Path]);

  // 文档列表备选（当 listT3GraphSources 不可用时，只能靠粘贴）
  const documentHint = useMemo(() => {
    if (t3Sources && t3Sources.length > 0) return null;
    const rows = Array.isArray(documentSummaries) ? documentSummaries : [];
    if (rows.length === 0) return null;
    return rows.filter((row) => /p表|t3|编排/i.test(`${row.path || ''} ${row.title || ''}`)).map((row) => row.path).slice(0, 8);
  }, [t3Sources, documentSummaries]);

  // S1 P3：把当前定义上报给外壳层，供右栏检查器复用（只加上报，不改既有渲染与对外行为）。
  const reportRef = useRef(reportInspectorSelection);
  useEffect(() => { reportRef.current = reportInspectorSelection; }, [reportInspectorSelection]);
  const reported = useRef(false);
  useEffect(() => {
    const report = reportRef.current;
    if (typeof report !== 'function') return undefined;
    if (mode === 'definition') {
      if (!graph || !view) {
        if (reported.current) { reported.current = false; report(null); }
        return undefined;
      }
      reported.current = true;
      report({ kind: 'definition', definitionKind: kind, definitionId: id, nodeId: selectedNodeId || null, graph, view });
      return undefined;
    }
    if (mode === 't3' && !t3Graph) {
      if (reported.current) { reported.current = false; report(null); }
    }
    return undefined;
  }, [mode, graph, view, kind, id, selectedNodeId, t3Graph]);

  const selectDefinitionNode = (nodeId) => {
    setSelectedNodeId(nodeId);
    if (!graph || !view) return;
    reportInspectorSelection?.({ kind: 'definition', definitionKind: kind, definitionId: id, nodeId, graph, view });
  };

  const selectT3Node = (nodeId) => {
    if (!t3Graph) return;
    const node = (t3Graph.nodes || []).find((item) => item.id === nodeId);
    if (!node) return;
    setT3SelectedId(nodeId);
    const incoming = [];
    const outgoing = [];
    for (const edge of t3Graph.edges || []) {
      if (edge.kind === 'write-conflict') continue;
      if (edge.to === nodeId && !incoming.includes(edge.from)) incoming.push(edge.from);
      if (edge.from === nodeId && !outgoing.includes(edge.to)) outgoing.push(edge.to);
    }
    const conflicts = (t3Graph.writeConflicts || []).filter((conflict) => conflict.from === nodeId || conflict.to === nodeId);
    const invalid = (t3Graph.invalidBindings || []).find((item) => item.nodeId === nodeId) || null;
    reportInspectorSelection?.({
      kind: 't3-node',
      node: { ...node, invalidBinding: invalid ? invalid.reason : null, conflicts },
      neighbors: { incoming, outgoing },
      graphMeta: {
        schema: t3Graph.schema,
        graphId: t3Graph.graphId,
        title: t3Graph.title,
        sourceName: t3Graph.sourceName,
        relativePath: t3Graph.relativePath || null,
        format: t3Graph.format,
        counts: t3Graph.counts,
        cycleNodes: t3Graph.cycleNodes || [],
        blockedByCycleNodes: t3Graph.blockedByCycleNodes || [],
        readinessEvaluated: t3Graph.readinessEvaluated !== false,
        dependencyColumnPresent: t3Graph.dependencyColumnPresent !== false,
        bindingsValidated: t3Graph.bindingsValidated === true,
        writeConflicts: t3Graph.writeConflicts || [],
        invalidBindings: t3Graph.invalidBindings || [],
        warnings: t3Graph.warnings || [],
        generatedAt: t3Graph.generatedAt
      }
    });
  };

  const switchMode = (next) => {
    if (next === mode) return;
    setMode(next);
    setSelectedNodeId(null);
    setT3SelectedId(null);
    setFitNonce((value) => value + 1);
  };

  const handleTabKeyDown = (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const order = ['definition', 't3'];
    const index = order.indexOf(mode);
    const next = order[(index + (event.key === 'ArrowRight' ? 1 : order.length - 1)) % order.length];
    switchMode(next);
    (next === 'definition' ? defTabRef : t3TabRef).current?.focus?.();
  };

  const refreshT3 = () => {
    setT3SelectedId(null);
    if (!t3Path) return;
    const seq = ++t3Seq.current;
    setT3Loading(true);
    setT3Error(null);
    api.readT3OrchestrationGraph({ workspaceRoot: workspace, relativePath: t3Path })
      .then((value) => { if (seq === t3Seq.current) { setT3Graph(value); setT3Loading(false); } })
      .catch((err) => { if (seq === t3Seq.current) { setT3Graph(null); setT3Error(errorText(err)); setT3Loading(false); } });
  };

  const parsePaste = async () => {
    setT3PasteError(null);
    if (!t3Paste.trim()) { setT3PasteError('请先粘贴 Markdown P 表或 JSON 图。'); return; }
    if (!api?.parseT3OrchestrationGraph) {
      setT3PasteError('当前 preload 尚未暴露 parseT3OrchestrationGraph（请运行 npm run generate:preload）。');
      return;
    }
    try {
      const result = await api.parseT3OrchestrationGraph({ workspaceRoot: workspace, content: t3Paste, sourceName: 'inline', format: 'auto' });
      setT3Path('');
      t3Seq.current += 1;
      setT3Graph(result);
      setT3SelectedId(null);
      setT3Error(null);
      setMessage?.('已解析粘贴的 T3 编排图（只读，不写入任何文件）。');
    } catch (err) {
      setT3PasteError(errorText(err));
    }
  };

  const exportT3 = () => {
    if (!t3Graph) return;
    const filename = `${t3Graph.graphId || 't3-graph'}.json`;
    try {
      downloadJson(filename, t3Graph);
      setMessage?.(`已导出 ${filename}（只读快照）。`);
    } catch (err) {
      setMessage?.(`导出失败：${errorText(err)}`);
    }
  };

  if (!workspace) return <div className="panel"><div className="panel-title">构成图（只读）</div><p>先选择工作区。</p></div>;
  const size = laid?.nodeSize || { width: 180, height: 56 };
  const defKey = `def:${kind}:${id}:${fitNonce}`;
  const t3Key = `t3:${t3Graph?.graphId || 'none'}:${t3Graph?.generatedAt || 'none'}:${fitNonce}`;

  return (
    <div className="panel graph-panel">
      <div className="panel-title">
        <span>构成图（只读 · {mode === 'definition' ? '定义态' : '编排态'}）</span>
        <div className="panel-tools graph-title-tools">
          <div className="arch-tabs" role="tablist" aria-label="构成图模式" onKeyDown={handleTabKeyDown}>
            <button
              ref={defTabRef}
              id="team-graph-tab-definition"
              type="button"
              role="tab"
              aria-selected={mode === 'definition'}
              aria-controls="team-graph-panel-definition"
              tabIndex={mode === 'definition' ? 0 : -1}
              className={mode === 'definition' ? 'arch-tab active' : 'arch-tab'}
              onClick={() => switchMode('definition')}
            >
              定义态（团队/工作流）
            </button>
            <button
              ref={t3TabRef}
              id="team-graph-tab-t3"
              type="button"
              role="tab"
              aria-selected={mode === 't3'}
              aria-controls="team-graph-panel-t3"
              tabIndex={mode === 't3' ? 0 : -1}
              className={mode === 't3' ? 'arch-tab active' : 'arch-tab'}
              onClick={() => switchMode('t3')}
            >
              编排态（T3 跨端图）
            </button>
          </div>
        </div>
      </div>

      {mode === 'definition' ? (
        <div id="team-graph-panel-definition" role="tabpanel" aria-labelledby="team-graph-tab-definition">
          <div className="panel-tools" style={{ flexWrap: 'wrap', gap: 8 }}>
            <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="定义类型">
              <option value="team">团队</option>
              <option value="workflow">工作流</option>
            </select>
            <select value={id} onChange={(e) => setId(e.target.value)} aria-label="定义">
              <option value="">选择定义</option>
              {options.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.displayName ? `${option.displayName} · ${option.id}` : option.id} · v{option.version}
                </option>
              ))}
            </select>
            <button type="button" className="small-button" onClick={() => setFitNonce((value) => value + 1)}>Fit View</button>
            {typeof setView === 'function' ? (
              <button type="button" className="small-button" onClick={() => { setView('runs'); setMessage?.('已切换到运行视图：可查看真实 run 的阶段 DAG。'); }}>
                查看运行态 DAG →
              </button>
            ) : null}
            {list ? <span className="muted">团队 {list.counts.teams} · 工作流 {list.counts.workflows}</span> : null}
            {view?.source ? <span className="muted">{view.source}</span> : null}
          </div>
          {view ? <span className="pill">图模型 ai-team-graph/v2</span> : null}
          {error ? <p className="pill bad">{error}</p> : null}
          {view ? view.banners.map((banner, index) => (
            <p key={index} className={banner.kind === 'bad' ? 'pill bad' : (banner.kind === 'warn' ? 'pill warn' : 'pill')}>{banner.text}</p>
          )) : null}
          {view && view.nodes.length > 0 ? (
            <div className="arch-flow" role="group" aria-label="定义态团队与工作流构成图（只读画布）" style={{ height: 420 }}>
              <ReactFlow
                key={defKey}
                nodes={defFlowNodes}
                edges={defFlowEdges}
                nodeTypes={NODE_TYPES}
                fitView
                fitViewOptions={{ padding: 0.14 }}
                minZoom={0.2}
                maxZoom={1.6}
                proOptions={{ hideAttribution: true }}
                nodesDraggable={false}
                nodesConnectable={false}
                elementsSelectable
                onNodeClick={(_event, node) => { if (node.type === 'def') selectDefinitionNode(node.id); }}
                onPaneClick={() => { setSelectedNodeId(null); reportInspectorSelection?.(null); }}
              >
                <Background />
                <Controls showInteractive={false} />
                <MiniMap nodeColor={(node) => (node.type === 'def' ? 'var(--graph-role-1)' : 'var(--graph-group-fill)')} pannable zoomable />
              </ReactFlow>
            </div>
          ) : null}
          {view ? (
            <div className="panel-subtitle">
              ai-team-graph/v2 · 阶段 {view.counts.stages}（顶层 {view.counts.topLevel}）· 并行组 {view.counts.groups} · 门禁 {view.counts.gates} · 角色 {view.counts.roles}
            </div>
          ) : null}
          {view && selectedNodeId ? (
            <div className="muted" role="status">
              已选阶段 <code>{selectedNodeId}</code> · 详情见右侧检查器（定义态）。
            </div>
          ) : null}
          {view && !view.hideRoleBar ? (
            <>
              <div className="panel-subtitle">角色 → agent 绑定</div>
              {view.roles.map((role) => (
                <div className="timeline-stage" key={role.name} style={{ alignItems: 'flex-start', flexDirection: 'column', gap: 4 }}>
                  <div>
                    <span style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 3, background: role.color, marginRight: 6 }} />
                    <code>{role.name}</code> → {role.agent || '（编排适配器）'}{role.agentVersion ? ` @${role.agentVersion}` : ''}
                    {role.derived ? <span className="pill">推导</span> : null}
                    {role.canWrite ? <span className="pill good">可写 workspace</span> : <span className="pill">只读</span>}
                  </div>
                  {role.description ? <div className="muted">{role.description}</div> : null}
                  <div className="muted">{role.tools.join(' · ')}</div>
                </div>
              ))}
            </>
          ) : null}
          {view && view.hideRoleBar && view.workers.length ? (
            <>
              <div className="panel-subtitle">worker</div>
              <div className="muted">{view.workers.map((worker) => worker.name).join(' · ')}</div>
            </>
          ) : null}
          {view && view.budget ? (
            <>
              <div className="panel-subtitle">编排预算</div>
              <div className="muted">
                单阶段 {view.budget.perStage ?? '—'} · 整轮 {view.budget.total ?? '—'} · 修复 ≤{view.budget.maxRepair ?? '—'} 轮 · 预警 {view.budget.warnAtPercent ?? '—'}%
              </div>
            </>
          ) : null}
          {view && view.gates.length ? (
            <>
              <div className="panel-subtitle">门禁</div>
              <div className="muted">{view.gates.map((gate) => `${gate.stage || gate.gateId} · ${gate.type}${gate.schema ? ` · ${gate.schema}` : ''}`).join('；')}</div>
            </>
          ) : null}
          {view ? <div className="muted arch-meta">布局：dagre（{size.width}×{size.height} 节点）；橙色虚线 = 不通过 → 修复回边；并行组外框为容器。</div> : null}
        </div>
      ) : (
        <div id="team-graph-panel-t3" role="tabpanel" aria-labelledby="team-graph-tab-t3">
          <div className="panel-tools" style={{ flexWrap: 'wrap', gap: 8 }}>
            <label className="muted" htmlFor="t3-source">docs/ 候选图</label>
            <select
              id="t3-source"
              className="version-select"
              value={t3Path}
              onChange={(event) => { setT3Path(event.target.value); setT3PasteOpen(false); }}
              aria-label="T3 编排图候选源"
            >
              <option value="">{t3Sources && t3Sources.length === 0 ? 'docs/ 下没有候选图' : '选择候选图'}</option>
              {(t3Sources || []).map((item) => (
                <option key={item.path} value={item.path}>
                  {item.path} · {item.nodeCount} 节点
                </option>
              ))}
            </select>
            <button type="button" className="small-button" disabled={!t3Path || t3Loading} onClick={refreshT3}>重新读取</button>
            <button type="button" className="small-button" onClick={() => setT3PasteOpen((old) => !old)}>
              {t3PasteOpen ? '收起粘贴' : '粘贴 Markdown / JSON'}
            </button>
            <button type="button" className="small-button" onClick={() => setFitNonce((value) => value + 1)}>Fit View</button>
            <button type="button" className="small-button" disabled={!t3Graph} onClick={exportT3}>导出 T3 JSON 图</button>
            {typeof setView === 'function' ? (
              <button type="button" className="small-button" onClick={() => { setView('runs'); setMessage?.('已切换到运行视图：可查看真实 run 的阶段 DAG。'); }}>
                查看运行态 DAG →
              </button>
            ) : null}
          </div>
          <div className="muted arch-meta">
            {t3Sources
              ? `候选源 ${t3Sources.length} 个（docs/ 下可解析的 P 表或 JSON 图）`
              : '正在读取 docs/ 候选图…'}
            {documentHint && documentHint.length > 0 ? ` · 文档索引候选：${documentHint.join('、')}` : ''}
          </div>
          {t3SourcesError ? <p className="pill warn" role="alert">{t3SourcesError}</p> : null}
          {t3PasteOpen ? (
            <div className="panel-section">
              <label className="muted" htmlFor="t3-paste">粘贴 Markdown P 表或 JSON 图（只解析，不写文件）</label>
              <textarea
                id="t3-paste"
                className="integration-editor"
                value={t3Paste}
                onChange={(event) => setT3Paste(event.target.value)}
                placeholder={'例：| 节点 | 目标 | 前置 | 写域 | 退出门 | 端 |\n| --- | --- | --- | --- | --- | --- |\n| P0 | ... | — | docs/ | ... | --end codex --client codex |'}
                aria-label="粘贴 T3 编排图内容"
              />
              <button type="button" className="small-button primary-small" onClick={() => void parsePaste()}>解析粘贴内容</button>
              {t3PasteError ? <p className="pill bad" role="alert">{t3PasteError}</p> : null}
            </div>
          ) : null}
          {t3Error ? (
            <div className="block-card bad" role="alert">
              <strong>读取 T3 编排图失败</strong>
              <div className="consent-note">{t3Error}</div>
            </div>
          ) : null}
          {t3Loading && !t3Graph ? <div className="panel-loading" role="status">正在解析 T3 编排图…</div> : null}
          {t3Graph && (t3Graph.nodes || []).length === 0 ? (
            <EmptyState compact title="没有解析到节点" text="所选文档里没有可识别的 P 表（需要节点列 + 前置/写域/退出门/端 中至少一列），或 JSON 缺少 nodes[]。" />
          ) : null}
          {t3Graph && (t3Graph.nodes || []).length > 0 ? (
            <>
              {(t3Graph.cycleNodes || []).length > 0 ? (
                <p className="pill bad" role="alert">检测到环：{t3Graph.cycleNodes.join('、')}（SCC 环内节点）{(t3Graph.blockedByCycleNodes || []).length > 0 ? `；受环阻塞：${t3Graph.blockedByCycleNodes.join('、')}` : ''}</p>
              ) : null}
              {(t3Graph.readinessEvaluated === false || t3Graph.dependencyColumnPresent === false) ? (
                <p className="pill warn" role="status">未评估前置（缺少前置列）：本表没有依赖列，所有节点 ready 均未评估。</p>
              ) : null}
              {(t3Graph.writeConflicts || []).length > 0 ? (
                <p className="pill warn" role="status">
                  写域冲突 {(t3Graph.writeConflicts || []).length} 对：{(t3Graph.writeConflicts || []).map((conflict) => `${conflict.from}↔${conflict.to}（${(conflict.scope || []).join(', ')}）`).join('；')}
                </p>
              ) : null}
              {(t3Graph.invalidBindings || []).length > 0 ? (
                <p className="pill warn" role="status">
                  无效绑定 {(t3Graph.invalidBindings || []).length} 条：{(t3Graph.invalidBindings || []).map((item) => `${item.nodeId}${item.bind ? `（${item.bind.end || '—'}/${item.bind.client || '—'}）` : ''}：${item.reason}`).join('；')}
                </p>
              ) : null}
              <div className="arch-flow" role="group" aria-label="T3 跨端编排图（只读画布）" style={{ height: 480 }}>
                <ReactFlow
                  key={t3Key}
                  nodes={t3FlowNodes}
                  edges={t3FlowEdges}
                  nodeTypes={NODE_TYPES}
                  fitView
                  fitViewOptions={{ padding: 0.12 }}
                  minZoom={0.15}
                  maxZoom={1.6}
                  proOptions={{ hideAttribution: true }}
                  nodesDraggable={false}
                  nodesConnectable={false}
                  elementsSelectable
                  onNodeClick={(_event, node) => selectT3Node(node.id)}
                  onPaneClick={() => { setT3SelectedId(null); reportInspectorSelection?.(null); }}
                >
                  <Background />
                  <Controls showInteractive={false} />
                  <MiniMap nodeColor={(node) => (node.data?.cycle ? 'var(--bad)' : node.data?.ready ? 'var(--good)' : 'var(--muted)')} pannable zoomable />
                </ReactFlow>
              </div>
              <div className="arch-legend">
                <span className="arch-legend-item"><span className="t3-badge good">ready</span>前置全部满足</span>
                <span className="arch-legend-item"><span className="arch-line conflict" aria-hidden="true" />写域冲突（不可比且写域重叠）</span>
                <span className="arch-legend-item"><span className="arch-line solid" aria-hidden="true" />depends-on 前置依赖</span>
                <span className="arch-legend-item"><span className="t3-badge warn">无效绑定</span>--end/--client 不在 client-map</span>
                <span className="arch-legend-item"><span className="t3-badge bad">环内节点</span>强连通分量（SCC）环内节点</span>
                <span className="arch-legend-item"><span className="t3-badge warn">受环阻塞</span>下游被环阻塞节点</span>
                <span className="arch-legend-item"><span className="t3-badge neutral">未评估前置</span>缺少前置列，ready 未评估</span>
              </div>
              <div className="muted arch-meta">
                图 {t3Graph.graphId || '—'} · {t3Graph.title || '未命名'} · 来源 {t3Graph.relativePath || t3Graph.sourceName || '—'}（{t3Graph.format || 'auto'}）
                · 节点 {t3Graph.counts?.nodes ?? 0} · 边 {t3Graph.counts?.edges ?? 0} · ready {t3Graph.counts?.ready ?? 0} · 冲突 {t3Graph.counts?.conflicts ?? 0} · 无效绑定 {t3Graph.counts?.invalidBindings ?? 0}
                {t3SelectedId ? ` · 已选 ${t3SelectedId}` : ''}
              </div>
              {(t3Graph.warnings || []).length ? (
                <details className="arch-details">
                  <summary>解析告警（{t3Graph.warnings.length}）</summary>
                  <ul className="arch-warn-list">
                    {t3Graph.warnings.map((warning, index) => <li key={`${warning}:${index}`}>{warning}</li>)}
                  </ul>
                </details>
              ) : null}
            </>
          ) : null}
          {!t3Graph && !t3Loading && !t3Error ? (
            <EmptyState compact title="尚未选择编排图" text="从 docs/ 候选图选择一份 P 表 / JSON 图，或粘贴 Markdown / JSON 内容进行解析。" />
          ) : null}
        </div>
      )}
    </div>
  );
}
