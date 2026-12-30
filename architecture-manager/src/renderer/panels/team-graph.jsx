// 方案 段D P-D2: read-only composition panel. Shows what an agent-team / workflow is made
// of: role→agent bindings, orchestration graph with parallel-group boxes, gate diamonds,
// repair loops and the orchestration budget. Definition state only — never execution.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { buildDefinitionView, layoutDefinitionView } from './definition-view.mjs';

const MARGIN = 40;

function edgePath(from, to, size) {
  const x1 = from.x + size.width;
  const y1 = from.y + size.height / 2;
  const x2 = to.x;
  const y2 = to.y + size.height / 2;
  const mx = (x1 + x2) / 2;
  return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
}

export function TeamGraphPanel({ api, workspace, reportInspectorSelection }) {
  const [kind, setKind] = useState('team');
  const [id, setId] = useState('sw-dev');
  const [list, setList] = useState(null);
  const [graph, setGraph] = useState(null);
  const [error, setError] = useState(null);
  const request = useRef(0);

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
      .then((value) => { if (version === request.current) setGraph(value); })
      .catch((err) => { if (version === request.current) { setGraph(null); setError(String(err?.message || err)); } });
    return () => { request.current++; };
  }, [api, workspace, kind, id]);

  const view = useMemo(() => (graph ? buildDefinitionView(graph) : null), [graph]);
  const laid = useMemo(() => (view ? layoutDefinitionView(view) : null), [view]);
  const options = list ? (kind === 'team' ? list.teams : list.workflows) : [];

  // S1 P3：把当前定义上报给外壳层，供右栏检查器复用（只加上报，不改既有渲染与对外行为）。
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
    report({ kind: 'definition', definitionKind: kind, definitionId: id, graph, view });
    return undefined;
  }, [graph, view, kind, id]);

  if (!workspace) return <div className="panel"><div className="panel-title">构成图（只读）</div><p>先选择工作区。</p></div>;
  const size = laid?.nodeSize || { width: 180, height: 56 };
  const canvasWidth = laid ? laid.bounds.width + MARGIN * 2 : 0;
  const canvasHeight = laid ? laid.bounds.height + MARGIN * 2 + 20 : 0;

  return (
    <div className="panel">
      <div className="panel-title">
        <span>构成图（只读 · 定义态）</span>
        {view ? <span className="pill">{view.subtitle}</span> : null}
        {view?.agentVersionScope ? <span className="pill" title="定义态显示 manifest 标签版本；执行态显示 run-lock 钉版">agent 版本 = {view.agentVersionScope}</span> : null}
      </div>
      <div className="panel-tools" style={{ flexWrap: 'wrap', gap: 8 }}>
        <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="定义类型">
          <option value="team">团队（ai-team/v1）</option>
          <option value="workflow">工作流（ai-workflow-definition）</option>
        </select>
        <select value={id} onChange={(e) => setId(e.target.value)} aria-label="定义">
          <option value="">选择定义</option>
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.displayName ? `${option.displayName} · ${option.id}` : option.id} · v{option.version}
            </option>
          ))}
        </select>
        {list ? <span className="muted">团队 {list.counts.teams} · 工作流 {list.counts.workflows}</span> : null}
        {view?.source ? <span className="muted">{view.source}</span> : null}
      </div>
      {error ? <p className="pill bad">{error}</p> : null}
      {view ? view.banners.map((banner, index) => (
        <p key={index} className={banner.kind === 'bad' ? 'pill bad' : (banner.kind === 'warn' ? 'pill warn' : 'pill')}>{banner.text}</p>
      )) : null}
      {view && view.nodes.length > 0 ? (
        <div tabIndex={0} role="group" aria-label={`${view.title} 构成图（可滚动）`} style={{ overflow: 'auto', border: '1px solid var(--graph-canvas-border)', borderRadius: 8, marginTop: 8 }}>
          <svg width={canvasWidth} height={canvasHeight} role="img" aria-label={`${view.title} 构成图`}>
            <defs>
              <marker id="graph-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M0,0L10,5L0,10z" style={{ fill: 'var(--graph-edge-marker)' }} />
              </marker>
            </defs>
            <g transform={`translate(${MARGIN}, ${MARGIN})`}>
              {laid.boxes.map((box) => (
                <g key={box.id}>
                  <rect x={box.x} y={box.y} width={box.width} height={box.height} strokeDasharray="6 4" rx="10" style={{ fill: 'var(--graph-group-fill)', stroke: 'var(--graph-group-stroke)' }} />
                  <text x={box.x + 10} y={box.y + 18} fontSize="12" style={{ fill: 'var(--graph-group-ink)' }}>{box.label}</text>
                </g>
              ))}
              {view.edges.map((edge) => {
                const from = laid.positions[edge.from];
                const to = laid.positions[edge.to];
                if (!from || !to) return null;
                return <path key={edge.id} d={edgePath(from, to, size)} strokeWidth="1.6" markerEnd="url(#graph-arrow)" style={{ fill: 'none', stroke: 'var(--graph-edge)' }} />;
              })}
              {view.nodes.map((node) => {
                const position = laid.positions[node.id];
                if (!position) return null;
                const gateX = position.x - 34;
                const gateY = position.y + size.height / 2;
                return (
                  <g key={node.id}>
                    {node.gate ? (
                      <g>
                        <path d={`M${gateX},${gateY - 11} L${gateX + 11},${gateY} L${gateX},${gateY + 11} L${gateX - 11},${gateY} Z`} strokeWidth="1.4" style={{ fill: 'var(--graph-gate-fill)', stroke: 'var(--graph-gate-stroke)' }} />
                        <text x={gateX} y={gateY + 24} fontSize="10.5" textAnchor="middle" style={{ fill: 'var(--graph-gate-ink)' }}>门禁 {node.gate.type}</text>
                      </g>
                    ) : null}
                    {node.repair ? (
                      <g>
                        <path d={`M${position.x + size.width / 2 - 30},${position.y} C${position.x + size.width / 2 - 70},${position.y - 46} ${position.x + size.width / 2 + 70},${position.y - 46} ${position.x + size.width / 2 + 30},${position.y}`} strokeWidth="1.4" strokeDasharray="5 3" style={{ fill: 'none', stroke: 'var(--graph-repair-stroke)' }} />
                        <text x={position.x + size.width / 2} y={position.y - 52} fontSize="10.5" textAnchor="middle" style={{ fill: 'var(--graph-repair-ink)' }}>不通过 → 修复{node.repair.maxIterations ? ` ≤${node.repair.maxIterations} 轮` : ''}</text>
                      </g>
                    ) : null}
                    <rect x={position.x} y={position.y} width={size.width} height={size.height} rx="9" strokeWidth="1.8" style={{ fill: 'var(--graph-node-fill)', stroke: node.color }} />
                    <rect x={position.x} y={position.y} width="6" height={size.height} rx="3" style={{ fill: node.color }} />
                    <text x={position.x + 16} y={position.y + 22} fontSize="13" fontWeight="bold" style={{ fill: 'var(--graph-node-ink)' }}>{node.id}</text>
                    <text x={position.x + 16} y={position.y + 39} fontSize="11" style={{ fill: 'var(--graph-node-sub-ink)' }}>{node.agent ? `${node.agent}${node.agentVersion ? ` @${node.agentVersion}` : ''}` : (node.worker || '—')}</text>
                    <text x={position.x + 16} y={position.y + 52} fontSize="10" style={{ fill: 'var(--graph-node-faint-ink)' }}>{node.group ? `并行组 ${node.group}` : '顶层阶段'}</text>
                  </g>
                );
              })}
            </g>
          </svg>
        </div>
      ) : null}
      {view ? (
        <div className="panel-subtitle">
          阶段 {view.counts.stages}（顶层 {view.counts.topLevel}）· 并行组 {view.counts.groups} · 门禁 {view.counts.gates} · 角色 {view.counts.roles}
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
    </div>
  );
}
