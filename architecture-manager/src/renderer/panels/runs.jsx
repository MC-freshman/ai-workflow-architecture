import React, { useEffect, useMemo, useRef, useState } from 'react';
import { diffRuns } from '../../domains/runs/run-diff.mjs';

const LOCK_BADGE = { ok: 'pill good', missing: 'pill warn', corrupt: 'pill warn', 'unknown-schema': 'pill warn' };
const LOCK_TEXT = { ok: '锁可读', missing: '无锁文件', corrupt: '锁损坏', 'unknown-schema': '未知锁形态' };

function isMaintenanceRun(run) {
  return run.lockStatus === 'ok' && run.selection && run.selection.workflow === null && run.selection.agent === null;
}

function runName(run) {
  return run.runRoot.split(/[\\/]/).filter(Boolean).pop();
}

function resultText(result) {
  if (!result) return '';
  if (result.ok && result.stopped) return `已执行并停止 ${result.platformId}/${result.runId} · 阶段 ${result.stageId} · exit ${result.exitCode}`;
  const code = result.error?.code || 'RUN_ERROR';
  const message = result.error?.message || '未知错误';
  if (result.stageExecuted && !result.stopped) return `阶段已执行，但停止/清理未完成：${code} · ${result.cleanupError || message}`;
  if (result.stageDispatched) return `阶段已派发但未成功：${code} · ${message}`;
  if (result.writePerformed) return `已写入 run，但未执行脚本：${code} · ${message}`;
  return `未写入、未执行：${code} · ${message}`;
}

export function RunsPanel({ api, workspace }) {
  const [ledger, setLedger] = useState(null);
  const [error, setError] = useState(null);
  const [leftKey, setLeftKey] = useState('');
  const [rightKey, setRightKey] = useState('');
  const [comparison, setComparison] = useState(null);
  const [compareError, setCompareError] = useState(null);
  const [comparing, setComparing] = useState(false);
  const [startPlatform, setStartPlatform] = useState('');
  const [startWorkflow, setStartWorkflow] = useState('repo-lint');
  const [startVersion, setStartVersion] = useState('0.7.0');
  const [pendingStart, setPendingStart] = useState(false);
  const [ackWrite, setAckWrite] = useState(false);
  const [ackStage, setAckStage] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startResult, setStartResult] = useState(null);
  const generation = useRef(0);

  async function load() {
    if (!workspace) return;
    const gen = generation.current;
    const selectedWorkspace = workspace;
    setError(null);
    try {
      const data = await api.listRunLedger(selectedWorkspace);
      if (gen === generation.current && selectedWorkspace === workspace) setLedger(data);
    } catch (err) {
      if (gen === generation.current) setError(String(err?.message ?? err));
    }
  }

  useEffect(() => {
    generation.current += 1;
    setLedger(null);
    setComparison(null);
    setCompareError(null);
    setStartResult(null);
    setPendingStart(false);
    setAckWrite(false);
    setAckStage(false);
    setStartPlatform('');
    load();
  }, [workspace]);

  const allPlatforms = ledger?.platforms || [];
  const platforms = allPlatforms.filter((platform) => platform.total > 0);
  const options = useMemo(() => platforms.flatMap((platform) => platform.runs.map((run) => {
    const runId = runName(run);
    const key = `${platform.platform}/${runId}`;
    return { key, platformId: platform.platform, runId, label: `${platform.platform} · ${runId} · ${run.selection?.workflow || run.selection?.agent || run.lockStatus}` };
  })), [ledger]);

  async function compare() {
    setCompareError(null);
    setComparison(null);
    const left = options.find((option) => option.key === leftKey);
    const right = options.find((option) => option.key === rightKey);
    if (!left || !right) { setCompareError('请选择两个不同的 run。'); return; }
    if (left.key === right.key) { setCompareError('左右不能选择同一个 run。'); return; }
    const gen = generation.current;
    setComparing(true);
    try {
      const [leftDetail, rightDetail] = await Promise.all([
        api.getRunDetail({ workspaceRoot: workspace, platformId: left.platformId, runId: left.runId }),
        api.getRunDetail({ workspaceRoot: workspace, platformId: right.platformId, runId: right.runId })
      ]);
      if (leftDetail?.error || rightDetail?.error) throw new Error(leftDetail?.error || rightDetail?.error);
      if (gen === generation.current) setComparison(diffRuns({ left: leftDetail, right: rightDetail }));
    } catch (err) {
      if (gen === generation.current) setCompareError(String(err?.message || err));
    } finally {
      if (gen === generation.current) setComparing(false);
    }
  }

  function prepareStart() {
    setStartResult(null);
    if (!workspace || !startPlatform || !startWorkflow.trim() || !startVersion.trim()) {
      setStartResult({ ok: false, writePerformed: false, error: { code: 'RUN_INPUT_REQUIRED', message: '请显式选择平台，并填写 workflow 与精确版本。' } });
      return;
    }
    if (startWorkflow.trim() !== 'repo-lint') {
      setStartResult({ ok: false, writePerformed: false, error: { code: 'RUN_FORM_UNSUPPORTED', message: '当前表单只适配 repo-lint 的只读扫描参数；其他工作流请使用对应平台入口。' } });
      return;
    }
    setAckWrite(false);
    setAckStage(false);
    setPendingStart(true);
  }

  async function start() {
    if (!pendingStart || !ackWrite || !ackStage) return;
    const gen = generation.current;
    const workflowId = startWorkflow.trim();
    const version = startVersion.trim();
    setStarting(true);
    setStartResult(null);
    try {
      const result = await api.startRun({
        workspaceRoot: workspace,
        platformId: startPlatform,
        target: { mode: 'workflow', id: workflowId, version },
        parameters: {
          toolRoot: '/shared/tool',
          agentRoot: '/shared/agent',
          report: '/work/reports/manager-start.json',
          scope: 'live',
          select: `workflow:${workflowId}@${version}`
        },
        confirmation: {
          confirmed: true,
          acknowledgedWrite: true,
          acknowledgedSingleStage: true,
          platformId: startPlatform,
          workflowId,
          version
        }
      });
      if (gen === generation.current) setStartResult(result);
      if (result?.writePerformed) await load();
    } catch (err) {
      if (gen === generation.current) setStartResult({ ok: false, writePerformed: false, error: { code: 'RUN_START_THREW', message: String(err?.message || err) } });
    } finally {
      if (gen === generation.current) setStarting(false);
    }
  }

  return <section className="panel"><div className="panel-title"><span>运行台账</span><div className="panel-tools"><span className="muted">{ledger ? `共 ${ledger.totalRuns} 个 run · 台账与差异只读` : '未读取'}</span><button className="small-button" onClick={load} disabled={!workspace}>刷新</button></div></div>
    {error && <div className="empty" role="alert">读取失败：{error}</div>}
    {!ledger && !error && <div className="empty">选择工作区后显示各平台 run 目录。</div>}
    {platforms.length === 0 && ledger && <div className="empty">当前没有平台 run 目录。</div>}
    {platforms.map((platform) => <div key={platform.platform}>
      <div className="panel-subtitle">{platform.platform} · {platform.total} 个 run</div>
      <div className="rows" tabIndex={0} role="region" aria-label={`${platform.platform} run 列表`}>{platform.runs.map((run) => {
        const name = runName(run);
        const maintenance = isMaintenanceRun(run);
        return <div className="row" key={run.runRoot}>
          <div>
            <span className="row-name">{name}</span>
            {maintenance ? <span className="pill">维护登记 · 不可恢复为业务 run</span> : null}
            <div className="path-line">{run.lockStatus === 'ok' ? `${run.schemaVersion} · ${run.selection?.workflow || run.selection?.agent || '—'} · 档位 ${run.execution?.rigor || '未记'}${run.execution?.frozen ? ' · 已冻结' : ''} · ${run.resourceCount} 项资源` : LOCK_TEXT[run.lockStatus] + (run.lockStatus === 'unknown-schema' && run.schemaVersion ? `（${run.schemaVersion}）` : '')}</div>
          </div>
          <div className="resource-actions"><span className={LOCK_BADGE[run.lockStatus] || 'pill'}>{LOCK_TEXT[run.lockStatus] || run.lockStatus}</span></div>
        </div>;
      })}</div>
    </div>)}
    {options.length >= 2 && <div className="panel">
      <div className="panel-subtitle">双 run 差异（阶段 / 事件 / 资源 · 只读）</div>
      <div className="wizard-grid">
        <label>基线 run<select value={leftKey} onChange={(event) => setLeftKey(event.target.value)}><option value="">请选择</option>{options.map((option) => <option key={option.key} value={option.key}>{option.label}</option>)}</select></label>
        <label>对照 run<select value={rightKey} onChange={(event) => setRightKey(event.target.value)}><option value="">请选择</option>{options.map((option) => <option key={option.key} value={option.key}>{option.label}</option>)}</select></label>
        <label>比较<button className="small-button" onClick={compare} disabled={comparing || !leftKey || !rightKey}>{comparing ? '读取中…' : '生成差异'}</button></label>
      </div>
      {compareError && <p className="pill bad" role="alert">{compareError}</p>}
      {comparison && <>
        <p><span className={comparison.summary.changedStages + comparison.summary.changedResources + comparison.summary.addedResources + comparison.summary.removedResources > 0 ? 'pill warn' : 'pill good'}>阶段差异 {comparison.summary.changedStages}</span><span className="path-line">资源 +{comparison.summary.addedResources} / -{comparison.summary.removedResources} / 改 {comparison.summary.changedResources} · 事件 {comparison.events.leftEvents} → {comparison.events.rightEvents}</span></p>
        <p className="path-line">事件链 {comparison.events.left.eventChain || '未记录'} → {comparison.events.right.eventChain || '未记录'} · 坏行 {comparison.events.left.corruptLines} → {comparison.events.right.corruptLines}；不根据 diff 推断业务成功。</p>
        <div className="rows" tabIndex={0} role="region" aria-label="阶段差异">{comparison.stages.filter((row) => row.changed).map((row) => <div className="row" key={row.id}><div><span className="row-name">阶段 {row.id}</span><div className="path-line">{row.left ? `${row.left.status} / attempts ${row.left.attempts}` : '不存在'} → {row.right ? `${row.right.status} / attempts ${row.right.attempts}` : '不存在'}</div></div></div>)}</div>
        <div className="rows" tabIndex={0} role="region" aria-label="资源差异">{comparison.resources.filter((row) => row.state !== 'unchanged').map((row) => <div className="row" key={row.key}><div><span className="row-name">{row.key}</span><span className={row.state === 'changed' ? 'pill warn' : 'pill'}>{row.state}</span><div className="path-line">{row.left?.version || '不存在'} → {row.right?.version || '不存在'} · {row.left?.resolvedFrom || '—'} → {row.right?.resolvedFrom || '—'}</div></div></div>)}</div>
      </>}
    </div>}
    <div className="panel">
      <div className="panel-subtitle">危险写操作 · 启动真实运行</div>
      <p className="plan-explain">仅适配 `repo-lint` 的只读扫描；只执行第一个 script stage，随后停止。会写入所选平台的 `runtime/runs/`；prompt 阶段不会调用模型。</p>
      <div className="wizard-grid">
        <label>平台<select value={startPlatform} onChange={(event) => { setStartPlatform(event.target.value); setPendingStart(false); }} disabled={starting}><option value="">请显式选择</option>{allPlatforms.map((platform) => <option key={platform.platform} value={platform.platform}>{platform.platform}</option>)}</select></label>
        <label>workflow<input value={startWorkflow} onChange={(event) => { setStartWorkflow(event.target.value); setPendingStart(false); }} disabled={starting} /></label>
        <label>精确版本<input value={startVersion} onChange={(event) => { setStartVersion(event.target.value); setPendingStart(false); }} disabled={starting} /></label>
        <label>核对目标<button className="small-button" onClick={prepareStart} disabled={starting || !workspace}>核对并准备</button></label>
      </div>
      {pendingStart && <div className="notice" role="group" aria-label="执行确认">
        <strong>请确认本次真实写入</strong>
        <p>平台：<code>{startPlatform}</code> · 工作流：<code>{startWorkflow}@{startVersion}</code> · 范围：第一个 script stage，然后 stop。</p>
        <p>参数：<code>{JSON.stringify({ scope: 'live', select: `workflow:${startWorkflow}@${startVersion}`, report: '/work/reports/manager-start.json' })}</code></p>
        <label><input type="checkbox" checked={ackWrite} onChange={(event) => setAckWrite(event.target.checked)} /> 我确认会在 {startPlatform} 的 runtime/runs 中创建一个新 run。</label>
        <label><input type="checkbox" checked={ackStage} onChange={(event) => setAckStage(event.target.checked)} /> 我理解只执行一个 script stage；prompt/多阶段不属于本次操作。</label>
        <div className="plan-buttons"><button className="small-button primary-small" onClick={start} disabled={starting || !ackWrite || !ackStage}>{starting ? '执行中…' : '确认并执行'}</button><button className="small-button" onClick={() => setPendingStart(false)} disabled={starting}>取消</button></div>
      </div>}
      {startResult && <div className={startResult.ok && startResult.stopped ? 'pill good' : 'pill bad'} role="status">{resultText(startResult)}</div>}
      {startResult?.runRoot && <p className="path-line">run 目录：{startResult.runRoot} · lock {String(startResult.lockSha256 || '—').slice(0, 16)}… · stopped={String(startResult.stopped)}</p>}
    </div>
  </section>;
}
