// N1 governance cockpit panel (approved U-table 20261113): read-only aggregation of recorded
// gate evidence. Every block shows its recordedAt; missing evidence renders as 未记录, never green.
// V5-P4: MCP plan/audit is a read-only view over manager runtime, selected by platform namespace.
import React, { useEffect, useState } from 'react';
import { filterTraceSpans } from '../../domains/audit/trace-view.mjs';
import moduleRegistry from '../../app/module-registry.json';
import moduleContracts from '../../app/module-contracts.json';
import {buildModuleImpact,MODULE_IMPACT_MODES} from '../shared/module-impact.mjs';
import { Icon } from '../shared/Icon.jsx';

const okPill = (ok) => (ok === true ? 'pill good' : ok === false ? 'pill bad' : 'pill warn');
const short = (value, length = 16) => (value ? `${String(value).slice(0, length)}…` : '未记录');

function platformOptions(platforms, summary) {
  const rows = (platforms || []).map((platform) => ({
    value: platform.mcpStateNamespace || platform.id,
    label: `${platform.name || platform.label || platform.id} · ${platform.mcpStateNamespace || platform.id}`
  }));
  const seen = new Set(rows.map((row) => row.value));
  for (const row of (summary?.namespaces || [])) {
    if (!seen.has(row.namespace)) rows.push({value: row.namespace, label: `命名空间 · ${row.namespace}`});
  }
  return [{ value: 'default', label: '共享命名空间 · default' }, ...rows.filter((row) => row.value !== 'default')];
}

function downloadJson(filename, value) {
  const blob = new window.Blob([JSON.stringify(value, null, 2)], { type: 'application/json' });
  const url = window.URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.URL.revokeObjectURL(url);
}

export function CockpitPanel({ api, workspace, platforms }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [mcpNamespace, setMcpNamespace] = useState('default');
  const [traceStatus, setTraceStatus] = useState('all');
  const [traceQuery, setTraceQuery] = useState('');
  const [traceFrom, setTraceFrom] = useState('');
  const [traceTo, setTraceTo] = useState('');
  const [impactModuleId,setImpactModuleId]=useState('domain-audit');
  const [impactMode,setImpactMode]=useState('self-written');
  const load = (namespace = mcpNamespace) => {
    setData(null);
    setError(null);
    api.getGateCockpit({ workspaceRoot: workspace || undefined, mcpNamespace: namespace })
      .then(setData)
      .catch((err) => setError(String(err?.message || err)));
  };
  useEffect(() => {
    let alive = true;
    setData(null);
    setError(null);
    api.getGateCockpit({ workspaceRoot: workspace || undefined, mcpNamespace })
      .then((value) => { if (alive) setData(value); })
      .catch((err) => { if (alive) setError(String(err?.message || err)); });
    return () => { alive = false; };
  }, [api, workspace, mcpNamespace]);

  if (error) return <section className="panel"><div className="panel-title">治理驾驶舱（只读）</div><p className="pill bad">{error}</p></section>;
  if (!data) return <section className="panel"><div className="panel-title">治理驾驶舱（只读）</div><p>读取中…</p></section>;
  const c = data.conform;
  const mcp = data.mcpPlanAudit;
  const summary = data.mcpSummary;
  const reuse = data.evidenceReuse;
  const trace = data.trace;
  const traceSpans = filterTraceSpans(trace?.spans || [], { status: traceStatus, query: traceQuery, from: traceFrom, to: traceTo });
  const traceTotal = Math.max(1, ...(trace?.spans || []).map((span) => span.startMs + (span.durationMs || 0)));
  const impact=buildModuleImpact(moduleRegistry,moduleContracts,{moduleId:impactModuleId,mode:impactMode});
  const impactModeLabels={'self-written':'自写实现','software-adapter':'软件接入适配器',detach:'拆卸（仅预览）',recompose:'重组（仅预览）'};
  const options = platformOptions(platforms, summary);
  return (
    <section className="panel">
      <div className="panel-title">
        <span>治理驾驶舱（只读 · 证据非实时）</span>
        <button className="small-button" onClick={() => load()}>刷新证据</button>
      </div>
      <div className="panel-grid">
        <div className="panel">
          <div className="panel-subtitle">conform 门禁</div>
          {c ? <>
            <p><span className={okPill(c.ok)}>{c.ok === true ? '五段全绿' : c.ok === false ? '存在红段' : '未记录'}</span> <span className={c.sourcesDrifted === true ? 'pill bad' : c.sourcesDrifted === false ? 'pill good' : 'pill warn'}>{c.sourcesDrifted === true ? '源快照漂移' : c.sourcesDrifted === false ? '源快照一致' : '快照不可比'}</span></p>
            <p className="path-line">digest <code>{short(c.digest)}</code></p>
            <p className="path-line">记录于 {c.recordedAt || '未记录'} · sourceStable {String(c.sourceStable)}</p>
            {c.tests ? <p className="path-line">tests {c.tests.tests} / pass {c.tests.pass} / fail {c.tests.fail} / skip {c.tests.skipped}</p> : null}
            <p className="path-line">{(c.steps || []).map((s, index) => <span key={s.name || index}>{index > 0 ? ' · ' : ''}{s.name}:<Icon name={s.ok ? 'check' : 'cross'} size={12} className="status-glyph" /><span className="visually-hidden">{s.ok ? '通过' : '未通过'}</span></span>)}</p>
          </> : <p className="pill warn">未记录（须用户终端跑 npm run conform）</p>}
        </div>
        <div className="panel">
          <div className="panel-subtitle">MCP 绑定</div>
          <p><span className="pill good">manager {data.mcpBinding.manager.count} 导出</span> {data.mcpBinding.novelSkipped ? <span className="pill warn">novel 半 skip（无 NOVEL_APP_ROOT）</span> : <span className="pill good">novel {data.mcpBinding.novel?.count} 文件</span>}</p>
          <p className="path-line">基线 sha <code>{short(data.mcpBinding.manager.sha256)}</code>（漂移由 test 段机检）</p>
        </div>
        <div className="panel">
          <div className="panel-subtitle">供应链（最近证据）</div>
          {data.supplyChain.sbom ? <p><span className="pill good">SBOM {data.supplyChain.sbom.components} 组件</span> <span className="path-line">{data.supplyChain.sbom.bomFormat} {data.supplyChain.sbom.specVersion}</span></p> : <p className="pill warn">SBOM 未记录</p>}
          {data.supplyChain.audit ? <p><span className={(data.supplyChain.audit.counts?.high || 0) + (data.supplyChain.audit.counts?.critical || 0) > 0 ? 'pill bad' : (data.supplyChain.audit.counts?.moderate || 0) > 0 ? 'pill warn' : 'pill good'}>audit {JSON.stringify(data.supplyChain.audit.counts)}</span> <span className="path-line">{data.supplyChain.audit.names.join(', ') || '无'}</span></p> : <p className="pill warn">audit 未记录（或离线 skip）</p>}
        </div>
        <div className="panel">
          <div className="panel-subtitle">缺陷与模块</div>
          <p><span className={data.defects.redRows?.length ? 'pill warn' : 'pill good'}>红行 {data.defects.redRows?.length ?? 0}</span> <span className="path-line">共 {data.defects.total ?? '未记录'} 条</span></p>
          <p className="path-line">{(data.defects.redRows || []).map((r) => r.id).join(', ') || '无红行'}</p>
          {data.registry ? <p className="path-line">注册表 {data.registry.summary.moduleCount} 模块 / {data.registry.summary.channelCount} 通道 · overrides {Object.keys(data.registry.overrides || {}).length} 项</p> : <p className="pill warn">注册表未记录</p>}
        </div>
      </div>
      <div className="panel">
        <div className="panel-subtitle">认证证据复用（跨轮只读 · 六绑定）</div>
        {reuse?.present ? <>
          <p>
            <span className={reuse.counts?.invalid > 0 ? 'pill bad' : 'pill good'}>reused {reuse.counts?.reused ?? 0}</span>
            <span className="path-line">fresh {reuse.counts?.fresh ?? 0} · invalidated {reuse.counts?.invalidated ?? 0} · missing {reuse.counts?.missing ?? 0} · invalid {reuse.counts?.invalid ?? 0}</span>
          </p>
          <p className="path-line">索引更新 {reuse.updatedAt || '未记录'} · 只读摘要，不触发重验；缺失/损坏证据不标绿</p>
          {(reuse.entries || []).length > 0 ? <div className="rows">{reuse.entries.map((row) => <div className="row" key={row.platformId}><div><span className="row-name">{row.platformId}</span><span className={row.state === 'reused' ? 'pill good' : row.state === 'fresh' ? 'pill warn' : 'pill bad'}>{row.state}</span><div className="path-line">来源 {row.source || '未记录'} · 检查 {row.checkedAt || '未记录'} · {row.reason || '无异常'}</div></div><code>{short(row.evidenceSha256, 12)}</code></div>)}</div> : <p className="pill warn">索引存在但没有可显示条目。</p>}
        </> : <p className="pill warn">索引缺失或损坏；不允许把“没有证据”当成复用通过。</p>}
        <p className="path-line">config / versions / adapter / environment / probe / resource 任一变化即 invalidated；跨平台不借用。</p>
      </div>
      <div className="panel">
        <div className="panel-subtitle">本地 Trace 瀑布（只读 · 默认离线）</div>
        {trace?.present ? <>
          <p><span className="pill good">spans {trace.spans.length}</span><span className="path-line">traces {trace.traceIds.length} · 缺父 {trace.orphanSpans} · 坏行 {trace.invalidLines} · {trace.truncated ? '已截断显示' : '未截断'}</span></p>
          <div className="wizard-grid">
            <label>状态<select value={traceStatus} onChange={(event) => setTraceStatus(event.target.value)}><option value="all">全部</option>{Object.keys(trace.counts || {}).sort().map((status) => <option key={status} value={status}>{status} ({trace.counts[status]})</option>)}</select></label>
            <label>名称 / ID<input value={traceQuery} onChange={(event) => setTraceQuery(event.target.value)} placeholder="plan / run / operation / traceId" /></label>
            <label>开始于<input type="datetime-local" value={traceFrom} onChange={(event) => setTraceFrom(event.target.value)} /></label>
            <label>结束于<input type="datetime-local" value={traceTo} onChange={(event) => setTraceTo(event.target.value)} /></label>
          </div>
          <p className="path-line">显示 {traceSpans.length} / {trace.spans.length}；时间筛选作用于 startedAt；只读，不触发重新执行。</p>
          <div className="trace-waterfall" tabIndex={0} role="group" aria-label="trace 瀑布（可滚动）">{traceSpans.map((span) => <div className="trace-line" key={`${span.traceId}:${span.spanId}`}>
            <div className="trace-label" style={{ paddingLeft: `${span.depth * 12}px` }}><span className={span.status === 'error' ? 'pill bad' : span.status === 'cancelled' ? 'pill warn' : 'pill'}>{span.status}</span> {span.name}<span className="path-line"> · {span.durationMs === null ? '未结束' : `${span.durationMs}ms`}{span.orphan ? ' · 缺父' : ''}</span></div>
            <div className="trace-track"><div className={`trace-bar ${span.status === 'error' ? 'error' : span.status === 'cancelled' ? 'cancelled' : ''}`} style={{ left: `${Math.min(100, span.startMs / traceTotal * 100)}%`, width: `${Math.max(0.6, (span.durationMs || 0) / traceTotal * 100)}%` }} /></div>
          </div>)}</div>
        </> : <p className="pill warn">未记录 trace；只读 architecture-manager/runtime/traces，缺失不标绿。</p>}
      </div>
      <div className="panel">
        <div className="panel-subtitle">模块组合／替换影响预览（只读）</div>
        <p className="path-line">数据源：当前 module-registry.json + module-contracts.json；不切换 adapter、不写 registry、不执行拆卸或重组。</p>
        <div className="wizard-grid">
          <label>模块<select value={impactModuleId} onChange={(event)=>setImpactModuleId(event.target.value)}>{moduleRegistry.modules.slice().sort((a,b)=>a.id.localeCompare(b.id)).map((module)=><option key={module.id} value={module.id}>{module.id} · {module.kind}{module.replaceable?'':' · protected'}</option>)}</select></label>
          <label>动作<select value={impactMode} onChange={(event)=>setImpactMode(event.target.value)}>{MODULE_IMPACT_MODES.map((mode)=><option key={mode} value={mode}>{impactModeLabels[mode]}</option>)}</select></label>
          <label>预览摘要<button className="small-button" onClick={()=>downloadJson(`module-impact-${impact.moduleId}-${impact.mode}.json`,impact)}>下载 JSON</button></label>
        </div>
        <p><span className={impact.allowed?'pill good':'pill warn'}>{impact.allowed?'可进入计划设计':'预览阻断'}</span><span className="path-line">{impact.kind} / {impact.composeMode} · mutationPerformed={String(impact.mutationPerformed)}</span></p>
        <p>选项：{impact.optionText}</p><p className="path-line">契约：{impact.replacementContract} · 健康检查：{impact.healthCheck} · 原影响面：{impact.impactScope}</p>
        {impact.blockingReasons.length>0 && <p className="scan-result warning">{impact.blockingReasons.join('；')}</p>}
        {impact.warnings.length>0 && <p className="scan-result warning">{impact.warnings.join('；')}</p>}
        <details open><summary>依赖、通道与实施要求</summary>
          <p>直接依赖：{impact.directDependencies.join('、') || '无'}；反向依赖闭包：{impact.reverseDependencies.join('、') || '无'}。</p>
          <p>受影响模块：{impact.affectedModules.join('、')}。</p>
          <p>本模块通道：{impact.channels.join('、') || '无'}；含下游影响通道（{impact.affectedChannels.length}）：{impact.affectedChannels.join('、') || '无'}。</p>
          <p>读权限：{impact.permissions.read.join('、') || '无'}；写权限：{impact.permissions.write.join('、') || '无'}。</p>
          <p>Trace：{impact.traceRequirements.join('；')}。</p><p>回退：{impact.rollbackRequirements.join('；')}。</p>
          <ul className="finding-list">{impact.requiredActions.map((action)=><li key={action}>{action}</li>)}</ul>
        </details>
      </div>
      <div className="panel">
        <div className="panel-subtitle">MCP 计划与审计（只读 · 按平台命名空间）</div>
        <div className="wizard-grid">
          <label>平台 / 命名空间
            <select value={mcpNamespace} onChange={(event) => setMcpNamespace(event.target.value)}>
              {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </label>
          <label>摘要包
            <button className="small-button" disabled={!summary} onClick={() => summary && downloadJson(`mcp-audit-summary-${new Date().toISOString().slice(0, 10)}.json`, summary)}>下载跨台 sha256 摘要</button>
          </label>
        </div>
        {mcp ? <>
          <p>
            <span className={okPill(mcp.ok)}>{mcp.status === 'ok' ? '审计链通过' : mcp.status === 'expired' ? '有expired计划' : mcp.status === 'missing' ? '审计缺失/未知' : mcp.status === 'invalid' ? '命名空间非法' : '审计失败'}</span>
            <span className={mcp.audit?.ok ? 'pill good' : 'pill warn'}>audit {mcp.audit?.entries ?? 0} 条</span>
            <span className="path-line">pending {mcp.planCounts.pending} · consumed {mcp.planCounts.consumed} · expired {mcp.planCounts.expired} · invalid {mcp.planCounts.invalid}</span>
          </p>
          <p className="path-line">audit sha <code>{short(mcp.audit?.auditSha256)}</code> · last hash <code>{short(mcp.audit?.lastHash)}</code> · reason {mcp.reason || '无'}</p>
          {(mcp.plans || []).length > 0 && <div className="rows">{mcp.plans.map((plan) => <div className="row" key={plan.planId}><div><span className="row-name">{plan.tool}</span><span className={plan.expired ? 'pill warn' : 'pill good'}>{plan.expired ? 'expired' : 'pending'}</span><div className="path-line">plan {short(plan.planId, 24)} · client {plan.clientId || '未记录'} · expires {new Date(plan.expiresAt).toISOString()}</div></div></div>)}</div>}
          {(mcp.audit?.latest || []).length > 0 && <details><summary>最近审计事件（脱敏）</summary><div className="rows">{mcp.audit.latest.map((entry) => <div className="row" key={`${entry.seq}:${entry.hash}`}><div><span className="row-name">#{entry.seq} {entry.decision || '未记录'}</span><div className="path-line">{entry.at || '时间未记录'} · {entry.tool || '工具未记录'} · plan {short(entry.planId, 20)} · client {entry.clientId || '未记录'}</div></div><span className="path-line"><code>{short(entry.hash, 12)}</code></span></div>)}</div></details>}
        </> : <p className="pill warn">未读取到 MCP 计划/审计状态。</p>}
        {summary ? <p className="path-line">跨台摘要包 {summary.namespaces.length} 个命名空间 · bundle sha <code>{short(summary.bundleSha256)}</code>（只读管理台 runtime，不含平台私有目录）</p> : null}
        <p className="path-line">缺失审计或断链显示未知/失败；过期计划只提示，不自动清理；本面板不写 plan、不消费 token、不运行 MCP。</p>
      </div>
      <p className="path-line">{data.notes.join(' ')}</p>
    </section>
  );
}
