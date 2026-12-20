// 方案 P2: read-only run graph panel. Renders ai-run-graph/v1 with dagre layout and
// five-state colouring; node details (gates, artifacts) are read-only. No execution entry.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ReactFlow, Background, Controls, MarkerType } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { createRefreshController } from '../shared/refresh-controller.mjs';
import { layoutGraph } from './run-graph-layout.mjs';
import { buildGraphView } from './run-graph-view.mjs';

// 五态着色走主题感知语义 token（取值集中在 styles/tokens.css；浅色与原硬编码值逐字相同）。
const STATUS_STYLE = {
  completed: { background: 'var(--graph-status-completed-bg)', border: '1px solid var(--graph-status-completed-border)', color: 'var(--graph-status-completed-ink)' },
  active: { background: 'var(--graph-status-active-bg)', border: '1px solid var(--graph-status-active-border)', color: 'var(--graph-status-active-ink)' },
  pending: { background: 'var(--graph-status-pending-bg)', border: '1px solid var(--graph-status-pending-border)', color: 'var(--graph-status-pending-ink)' },
  failed: { background: 'var(--graph-status-failed-bg)', border: '1px solid var(--graph-status-failed-border)', color: 'var(--graph-status-failed-ink)' },
  skipped: { background: 'var(--graph-status-skipped-bg)', border: '1px dashed var(--graph-status-skipped-border)', color: 'var(--graph-status-skipped-ink)' }
};

export function RunGraphPanel({ api, workspace, reportInspectorSelection }) {
  const [ledger, setLedger] = useState(null);
  const [platformId, setPlatformId] = useState('');
  const [runId, setRunId] = useState('');
  const [graph, setGraph] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState(null);
  const [artifact, setArtifact] = useState(null);
  const [artifactError, setArtifactError] = useState(null);
  const [auto, setAuto] = useState(false);
  const request = useRef(0);

  useEffect(() => {
    let alive = true;
    setLedger(null);
    if (!workspace) return undefined;
    api.listRunLedger(workspace)
      .then((value) => { if (alive) setLedger(value); })
      .catch((err) => { if (alive) setError(String(err?.message || err)); });
    return () => { alive = false; };
  }, [api, workspace]);

  const platforms = useMemo(() => (ledger?.platforms || []).filter((p) => p.runsRootPresent && p.total > 0), [ledger]);
  const runs = useMemo(() => platforms.find((p) => p.platform === platformId)?.runs || [], [platforms, platformId]);

  const loadGraph = () => {
    const version = ++request.current;
    setError(null);
    if (!workspace || !platformId || !runId) { setGraph(null); return; }
    api.getRunGraph({ workspaceRoot: workspace, platformId, runId })
      .then((value) => { if (version === request.current) { setGraph(value); setSelected(null); setArtifact(null); setArtifactError(null); } })
      .catch((err) => { if (version === request.current) setError(String(err?.message || err)); });
  };
  useEffect(() => {
    setGraph(null);
    loadGraph();
    return () => { request.current++; };
  }, [api, workspace, platformId, runId]);
  useEffect(() => {
    if (!auto) return undefined;
    const controller = createRefreshController({ load: loadGraph });
    controller.setEnabled(true);
    return () => controller.stop();
  }, [auto, api, workspace, platformId, runId]);

  const view = useMemo(() => (graph ? buildGraphView(graph) : null), [graph]);
  const laid = useMemo(() => (view ? layoutGraph({ nodes: view.nodes, edges: view.edges }) : null), [view]);
  const flowNodes = useMemo(() => {
    if (!view || !laid) return [];
    return view.nodes.map((node) => {
      const position = laid.positions[node.id] || { x: 0, y: 0 };
      const style = { ...(STATUS_STYLE[node.status] || STATUS_STYLE.pending), borderRadius: 8, padding: '8px 10px', fontSize: 12.5, width: 180 };
      if (node.inferred) style.borderStyle = 'dashed';
      return {
        id: node.id,
        position: { x: position.x, y: position.y },
        data: { label: `${node.id}\n${node.statusLabel}${node.attempts ? ` · ${node.attempts} 次` : ''}` },
        style
      };
    });
  }, [view, laid]);
  const flowEdges = useMemo(() => (view ? view.edges.map((edge) => ({
    id: edge.id,
    source: edge.from,
    target: edge.to,
    markerEnd: { type: MarkerType.ArrowClosed }
  })) : []), [view]);
  const selectedNode = useMemo(() => (view && selected ? view.nodes.find((node) => node.id === selected) || null : null), [view, selected]);
  // S1 P3：把当前选择上报给外壳层，供右栏检查器复用（只加上报，不改既有渲染与对外行为）。
  const ledgerEntry = useMemo(() => {
    if (!ledger || !platformId || !runId) return null;
    const platform = (ledger.platforms || []).find((row) => row.platform === platformId);
    return (platform?.runs || []).find((row) => String(row.runRoot || '').split(/[\\/]/).pop() === runId) || null;
  }, [ledger, platformId, runId]);
  const reportRef = useRef(reportInspectorSelection);
  useEffect(() => { reportRef.current = reportInspectorSelection; }, [reportInspectorSelection]);
  const reported = useRef(false);
  useEffect(() => {
    const report = reportRef.current;
    if (typeof report !== 'function') return undefined;
    if (!graph || !view) {
      if (reported.current) { reported.current = false; report(null); }
      return undefined;
    }
    reported.current = true;
    report({
      kind: selected ? 'stage' : 'run',
      platformId,
      runId,
      stageId: selected || null,
      graph,
      view,
      ledgerEntry
    });
    return undefined;
  }, [graph, view, selected, platformId, runId, ledgerEntry]);
  const openArtifact = (entry) => {
    setArtifact(null);
    setArtifactError(null);
    const attempt = entry.attempt || 1;
    api.readRunArtifact({ workspaceRoot: workspace, platformId, runId, stageId: selectedNode.id, attempt })
      .then((value) => setArtifact(value))
      .catch((err) => setArtifactError(String(err?.message || err)));
  };

  if (!workspace) return <div className="panel"><div className="panel-title">run 流程图（只读）</div><p>先选择工作区。</p></div>;
  return (
    <div className="panel">
      <div className="panel-title">
        <span>run 流程图（只读）</span>
        {view?.graphSha256 ? <span className="pill" title={view.graphSha256}>图哈希 {view.graphSha256.slice(0, 12)}</span> : null}
        {view?.runStatus ? <span className={view.runStatus === 'failed' ? 'pill bad' : 'pill'}>{view.runStatus}</span> : null}
      </div>
      <div className="panel-tools" style={{ flexWrap: 'wrap', gap: 8 }}>
        <select value={platformId} onChange={(e) => { setPlatformId(e.target.value); setRunId(''); }} aria-label="平台">
          <option value="">选择平台</option>
          {platforms.map((p) => <option key={p.platform} value={p.platform}>{p.platform} · {p.total}</option>)}
        </select>
        <select value={runId} onChange={(e) => setRunId(e.target.value)} aria-label="run">
          <option value="">选择 run</option>
          {runs.map((r) => <option key={r.runRoot} value={r.runRoot.split(/[\\/]/).pop()}>{r.runRoot.split(/[\\/]/).pop()}</option>)}
        </select>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}>
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />自动刷新（30s，默认关）
        </label>
      </div>
      {error ? <p className="pill bad">{error}</p> : null}
      {view ? view.banners.map((banner, index) => (
        <p key={index} className={banner.kind === 'bad' ? 'pill bad' : (banner.kind === 'warn' ? 'pill warn' : 'pill')}>{banner.text}</p>
      )) : null}
      {view && !view.empty ? (
        <>
          <div style={{ height: 420, border: '1px solid var(--graph-canvas-border)', borderRadius: 8, marginTop: 8 }}>
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              fitView
              proOptions={{ hideAttribution: true }}
              onNodeClick={(_event, node) => setSelected(node.id)}
              nodesDraggable={false}
              nodesConnectable={false}
              elementsSelectable
            >
              <Background />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
          <div className="panel-subtitle">节点 {view.nodes.length} · 边 {view.edges.length}（虚线边框 = 推断态）</div>
          {selectedNode ? (
            <div className="timeline-stage" style={{ flexDirection: 'column', alignItems: 'flex-start', gap: 6 }}>
              <div><code>{selectedNode.id}</code> · {selectedNode.statusLabel}{selectedNode.inferred ? '（推断）' : ''} · {selectedNode.attempts} 次</div>
              <div className="muted">门禁（声明 / 实际）：{selectedNode.gates.length === 0 ? '无' : selectedNode.gates.map((gate) => `${gate.gateId}${gate.declaredOnly ? '=声明但无记录' : `=${gate.status}`}`).join('，')}</div>
              {selectedNode.gateRecords.length ? (
                <div className="muted">门禁证据：{selectedNode.gateRecords.map((record) => `${record.gateId} → ${record.evidence?.path || '无证据路径'}`).join('，')}</div>
              ) : null}
              <div className="muted">产物：{selectedNode.artifacts.length === 0 ? '无' : null}</div>
              {selectedNode.artifacts.map((entry) => (
                <button key={entry.path} type="button" onClick={() => openArtifact(entry)}>{entry.path}</button>
              ))}
              {artifactError ? <p className="pill bad">{artifactError}</p> : null}
              {artifact ? (
                <div style={{ width: '100%' }}>
                  <div className="muted">{artifact.path} · {artifact.size} 字节 · sha256 {artifact.sha256?.slice(0, 16)}…{artifact.truncated ? ' · 超过 2MB，仅元数据' : ''}</div>
                  {artifact.text ? <pre style={{ maxHeight: 220, overflow: 'auto', whiteSpace: 'pre-wrap', fontSize: 12 }}>{artifact.text}</pre> : null}
                </div>
              ) : null}
            </div>
          ) : <p className="muted">点节点查看门禁与产物。</p>}
        </>
      ) : null}
    </div>
  );
}
