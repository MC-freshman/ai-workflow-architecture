import React, { useEffect, useRef, useState } from 'react';
import { Icon } from '../shared/Icon.jsx';
import { EmptyState } from '../shared/EmptyState.jsx';

const READONLY_ID = 'architecture-manager';
const STATE_META = {
  'in-sync': { tone: 'good', label: 'in-sync · 一致' },
  'stale-upstream': { tone: 'warn', label: 'stale-upstream · 待更新' },
  'local-tamper': { tone: 'bad', label: 'local-tamper · 本地篡改' },
  'present:false': { tone: 'neutral', label: 'present:false' }
};
const DISPATCH_TEXT = {
  runnable: 'runnable',
  delegated: 'delegated · 委托',
  cli: 'cli · 只读命令行',
  'control-only': 'control-only · 只读'
};
const RISK_META = {
  'overwrite-tamper': {
    key: 'overwriteTamper',
    label: '覆盖本地篡改 --overwrite-tamper',
    blocker: '先勾选 --overwrite-tamper'
  },
  'retire-shadows': {
    key: 'retireShadows',
    label: '同时退役影子副本 --retire-shadows',
    blocker: '先勾选 --retire-shadows'
  }
};

function shortHash(value) {
  return value ? `${String(value).slice(0, 12)}…` : '—';
}

function displayTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function targetOf(item) {
  if (!item) return { root: '', path: '' };
  if (typeof item === 'string') {
    const index = item.indexOf(':');
    return index >= 0 ? { root: item.slice(0, index), path: item.slice(index + 1) } : { root: '', path: item };
  }
  return { root: String(item.root || ''), path: String(item.path || '') };
}

function stateMeta(state) {
  return STATE_META[state] || { tone: 'neutral', label: String(state || '—') };
}

function dispatchText(descriptor) {
  const dispatch = descriptor?.dispatch || '';
  return DISPATCH_TEXT[dispatch] || dispatch;
}

function activationMeta(descriptor) {
  const status = descriptor?.activation?.status;
  if (!status) return { tone: 'neutral', label: '不做激活验收' };
  return status === 'verified'
    ? { tone: 'good', label: '真激活 verified' }
    : { tone: 'neutral', label: '真激活 unverified' };
}

function requiredFlags(plan) {
  const risk = plan?.riskFlags;
  if (Array.isArray(risk)) return risk.filter((flag) => RISK_META[flag]);
  if (!risk || typeof risk !== 'object') return [];
  const flags = [];
  if (risk.overwriteTamper === true || risk['overwrite-tamper'] === true) flags.push('overwrite-tamper');
  if (risk.retireShadows === true || risk['retire-shadows'] === true) flags.push('retire-shadows');
  return flags;
}

function parseError(error) {
  const raw = error && typeof error === 'object' && error.message
    ? String(error.message)
    : String(error ?? '');
  const text = raw
    .replace(/^Error invoking remote method '[^']+':\s*/, '')
    .replace(/^(?:Error:\s*)+/, '')
    .trim();
  const colon = text.indexOf(':');
  if (colon > 0) {
    const code = text.slice(0, colon).trim();
    const message = text.slice(colon + 1).trim();
    return { code: code || 'UNKNOWN_ERROR', message };
  }
  return { code: text || 'UNKNOWN_ERROR', message: '' };
}

function responseError(response) {
  const error = response?.machine?.error || response?.error || {};
  const code = (typeof error === 'object' ? error.code : null) || 'HARNESS_RESPONSE_INVALID';
  const message = (typeof error === 'object' ? error.message : String(error || '')) || response?.humanSummary || '';
  return { code, message: message && message !== code ? message : '' };
}

function shellState(snapshot, shellId, rows, plan, readOnly) {
  if (readOnly) {
    if (!rows.some((row) => row.present === true)) return 'present:false';
    return rows.find((row) => row.status)?.status || 'in-sync';
  }
  if (plan) {
    const status = plan.from?.status;
    return !status || status === 'absent' ? 'present:false' : status;
  }
  return rows.some((row) => row.present === true) ? 'in-sync' : 'present:false';
}

function clientMapOf(snapshot) {
  const map = snapshot?.clientMap;
  if (!map || !Array.isArray(map.platforms) || !Array.isArray(map.clients)) {
    return { platforms: [], clients: [] };
  }
  return map;
}

function operableClient(client) {
  return client.status === 'active' && (client.dispatch === 'runnable' || client.dispatch === 'delegated');
}

function buildShells(snapshot) {
  if (!snapshot) return [];
  const map = clientMapOf(snapshot);
  const shells = map.clients.filter(operableClient).map((client) => {
    const shellId = client.client;
    const descriptor = snapshot.descriptors?.[shellId] || null;
    const rows = (snapshot.validation?.rows || []).filter((row) => row.shellId === shellId);
    const plan = snapshot.plans?.[shellId] ?? null;
    const receipt = snapshot.receipts?.[shellId] ?? null;
    const shadows = (snapshot.validation?.shadows || []).filter(
      (shadow) => shadow.shellId === shellId && shadow.present === true && shadow.retired !== true
    );
    return {
      shellId,
      readOnly: false,
      mapping: client,
      descriptor,
      rows,
      plan,
      receipt,
      shadows,
      state: shellState(snapshot, shellId, rows, plan, false)
    };
  });
  const rows = (snapshot.validation?.rows || []).filter((row) => row.shellId === READONLY_ID);
  const shadows = (snapshot.validation?.shadows || []).filter(
    (shadow) => shadow.shellId === READONLY_ID && shadow.present === true && shadow.retired !== true
  );
  shells.push({
    shellId: READONLY_ID,
    readOnly: true,
    mapping: null,
    descriptor: snapshot.descriptors?.[READONLY_ID] || null,
    rows,
    plan: null,
    receipt: null,
    shadows,
    state: shellState(snapshot, READONLY_ID, rows, null, true)
  });
  return shells;
}

function defaultSelection(shells) {
  const operable = shells.filter((shell) => !shell.readOnly);
  const pending = operable.find((shell) => shell.state !== 'in-sync');
  return pending?.shellId || operable[0]?.shellId || READONLY_ID;
}

function diffKind(row) {
  return row.kind || row.action || '—';
}

function diffArtifact(row) {
  return row.artifact || row.path || '—';
}

function diffNote(row) {
  return row.note || [row.role, row.status].filter(Boolean).join(' · ') || '—';
}

function preflightStatus(item) {
  if (item.status) return item.status;
  if (item.ok === true) return 'pass';
  return item.blocking === true ? 'block' : 'warn';
}

function preflightText(item) {
  if (item.text) return item.text;
  const hits = Array.isArray(item.hits) && item.hits.length ? ` · ${item.hits.join(' ')}` : '';
  return `${item.id || item.rule || '检查项'}${hits}`;
}

export function HarnessSyncPanel({ api, workspace, workspaceSession, busy = false, setMessage }) {
  const [data, setData] = useState(null);
  const [phase, setPhase] = useState('loading');
  const [readError, setReadError] = useState(null);
  const [errors, setErrors] = useState({});
  const [selectedId, setSelectedId] = useState(null);
  const [consent, setConsent] = useState({});
  const [confirmRollbackFor, setConfirmRollbackFor] = useState(null);
  const [busyInfo, setBusyInfo] = useState(null);
  const selectedRef = useRef(null);
  const busyRef = useRef(false);
  const seqRef = useRef(0);
  const hasRenderedRef = useRef(false);
  const recoveryRef = useRef(null);
  const focusDetailOnReadyRef = useRef(false);
  const focusMap = useRef({});
  const pendingFocusRef = useRef(null);

  const focusAfter = (key) => { pendingFocusRef.current = key; };
  const bindFocus = (key) => (node) => {
    if (node) focusMap.current[key] = node;
    else delete focusMap.current[key];
  };

  useEffect(() => {
    const key = pendingFocusRef.current;
    if (!key) return;
    const node = focusMap.current[key];
    // A fast IPC rejection can arrive before React mounts the error block.
    // Keep the request until the target is available in the committed view.
    if (!node || node.disabled || typeof node.focus !== 'function') return;
    pendingFocusRef.current = null;
    node.focus();
  });

  useEffect(() => {
    if (!readError) return;
    const node = focusMap.current['panel-error-block'];
    if (node && !node.disabled && typeof node.focus === 'function') node.focus();
  }, [readError]);

  useEffect(() => {
    if (!data || !focusDetailOnReadyRef.current) return;
    focusDetailOnReadyRef.current = false;
    const node = focusMap.current['detail-title'];
    if (node && !node.disabled && typeof node.focus === 'function') node.focus();
  }, [data]);

  const clearTransientForRead = () => {
    setErrors({});
    setReadError(null);
    setConfirmRollbackFor(null);
    setConsent({});
  };

  const resetConsentFor = (shellId) => {
    setConsent((old) => ({ ...old, [shellId]: { overwriteTamper: false, retireShadows: false } }));
  };

  const commitSnapshot = (next, { chooseDefault = false } = {}) => {
    setData(next);
    setPhase('ready');
    setReadError(null);
    setErrors({});
    setConfirmRollbackFor(null);
    setConsent({});
    const shells = buildShells(next);
    const current = selectedRef.current;
    const selectable = shells.some((shell) => shell.shellId === current);
    const nextSelected = chooseDefault || !current || !selectable
      ? defaultSelection(shells)
      : current;
    selectedRef.current = nextSelected;
    setSelectedId(nextSelected);
  };

  async function readSnapshot(reason) {
    if (!workspace) return;
    const seq = ++seqRef.current;
    const hadRendered = hasRenderedRef.current;
    clearTransientForRead();
    if (!hadRendered) setPhase('loading');
    busyRef.current = true;
    setBusyInfo({ kind: 'read', shellId: null });
    setMessage('检查中…');
    if (reason !== 'initial' && hadRendered) focusAfter('detail-title');
    try {
      const next = await api.readHarnessSync({ workspaceRoot: workspace });
      if (seq !== seqRef.current) return;
      const firstSuccess = !hasRenderedRef.current;
      focusDetailOnReadyRef.current = reason !== 'initial';
      commitSnapshot(next, { chooseDefault: firstSuccess });
      hasRenderedRef.current = true;
      busyRef.current = false;
      setBusyInfo(null);
      if (firstSuccess) {
        setMessage('只读预览 · 未写入任何文件');
        pendingFocusRef.current = null;
      } else if (recoveryRef.current) {
        const recovered = recoveryRef.current;
        recoveryRef.current = null;
        setMessage(recovered);
      } else {
        setMessage('只读计划已重新生成 · 未写入任何文件');
      }
    } catch (error) {
      if (seq !== seqRef.current || error?.message === 'STALE_TASK_RESULT') return;
      const uiError = parseError(error);
      busyRef.current = false;
      setBusyInfo(null);
      setErrors({});
      setConfirmRollbackFor(null);
      setConsent({});
      setReadError(uiError);
      if (!hasRenderedRef.current) setPhase('initial-error');
      setMessage('读取失败 · 需重新生成只读计划');
      focusAfter('panel-error-block');
    }
  }

  useEffect(() => {
    seqRef.current += 1;
    busyRef.current = false;
    setBusyInfo(null);
    setData(null);
    setReadError(null);
    setErrors({});
    selectedRef.current = null;
    setSelectedId(null);
    setConsent({});
    setConfirmRollbackFor(null);
    hasRenderedRef.current = false;
    recoveryRef.current = null;
    pendingFocusRef.current = null;
    if (workspace) {
      setPhase('loading');
      void readSnapshot('initial');
    } else {
      setPhase('ready');
    }
    return () => {
      seqRef.current += 1;
      busyRef.current = false;
    };
  }, [workspace, workspaceSession]);

  const locked = !!busyInfo || !!busy;

  const refresh = () => {
    if (!workspace || busyRef.current || busy) return;
    void readSnapshot('refresh');
  };

  const selectShell = (shellId) => {
    if (busyRef.current || busy) return;
    if (selectedRef.current !== shellId) {
      selectedRef.current = shellId;
      setSelectedId(shellId);
      setConfirmRollbackFor(null);
      setConsent({});
    }
    focusAfter(`shell-${shellId}`);
  };

  const toggleConsent = (shellId, key, checked) => {
    if (busyRef.current || busy || readError) return;
    setConsent((old) => ({
      ...old,
      [shellId]: { overwriteTamper: false, retireShadows: false, ...(old[shellId] || {}), [key]: checked }
    }));
  };

  async function applyShell(shell) {
    if (!shell || shell.readOnly || shell.state === 'in-sync' || !shell.plan) return;
    if (busyRef.current || busy || readError || errors[shell.shellId]?.apply || confirmRollbackFor === shell.shellId) return;
    const flags = requiredFlags(shell.plan);
    const currentConsent = consent[shell.shellId] || {};
    if (flags.some((flag) => !currentConsent[RISK_META[flag].key])) return;
    const shellId = shell.shellId;
    const plan = shell.plan;
    const input = {
      workspaceRoot: workspace,
      shellId,
      action: 'apply',
      sourceSha256: plan.to?.sourceSha256,
      rendererSha256: plan.to?.rendererSha256
    };
    if (flags.includes('overwrite-tamper') && currentConsent.overwriteTamper === true) input.overwriteTamper = true;
    if (flags.includes('retire-shadows') && currentConsent.retireShadows === true) input.retireShadows = true;

    busyRef.current = true;
    const seq = ++seqRef.current;
    setBusyInfo({ kind: 'apply', shellId });
    setConfirmRollbackFor(null);
    focusAfter('detail-title');
    setMessage(`正在应用 ${shellId}…`);

    let response;
    try {
      response = await api.applyHarnessSync(input, plan);
    } catch (error) {
      if (seq !== seqRef.current || error?.message === 'STALE_TASK_RESULT') return;
      const uiError = parseError(error);
      busyRef.current = false;
      setBusyInfo(null);
      resetConsentFor(shellId);
      setErrors((old) => ({ ...old, [shellId]: { ...(old[shellId] || {}), apply: uiError } }));
      setMessage(`apply ${shellId} 已拒绝 · fail-closed`);
      focusAfter('apply-error-block');
      return;
    }
    if (seq !== seqRef.current) return;
    if (!response?.ok) {
      const uiError = responseError(response);
      busyRef.current = false;
      setBusyInfo(null);
      resetConsentFor(shellId);
      setErrors((old) => ({ ...old, [shellId]: { ...(old[shellId] || {}), apply: uiError } }));
      setMessage(`apply ${shellId} 已拒绝 · fail-closed`);
      focusAfter('apply-error-block');
      return;
    }

    clearTransientForRead();
    try {
      const next = await api.readHarnessSync({ workspaceRoot: workspace });
      if (seq !== seqRef.current) return;
      const successMessage = `已应用 ${shellId} · 回执已更新`;
      focusDetailOnReadyRef.current = true;
      commitSnapshot(next);
      recoveryRef.current = null;
      busyRef.current = false;
      setBusyInfo(null);
      setMessage(successMessage);
    } catch (error) {
      if (seq !== seqRef.current || error?.message === 'STALE_TASK_RESULT') return;
      const uiError = parseError(error);
      recoveryRef.current = `已应用 ${shellId} · 回执已更新`;
      setReadError(uiError);
      setErrors({});
      setConfirmRollbackFor(null);
      setConsent({});
      busyRef.current = false;
      setBusyInfo(null);
      setMessage(`已应用 ${shellId} · 刷新失败`);
      focusAfter('panel-error-block');
    }
  }

  async function rollbackShell(shell) {
    if (!shell || shell.readOnly || confirmRollbackFor !== shell.shellId) return;
    if (busyRef.current || busy || readError || !shell.receipt || shell.receipt.rollbackAvailable !== true || errors[shell.shellId]?.rollback) return;
    const shellId = shell.shellId;
    busyRef.current = true;
    const seq = ++seqRef.current;
    setConfirmRollbackFor(null);
    setConsent({});
    setBusyInfo({ kind: 'rollback', shellId });
    focusAfter('detail-title');
    setMessage(`正在回滚 ${shellId}…`);

    let response;
    try {
      response = await api.applyHarnessSync({ workspaceRoot: workspace, shellId, action: 'rollback' });
    } catch (error) {
      if (seq !== seqRef.current || error?.message === 'STALE_TASK_RESULT') return;
      const uiError = parseError(error);
      busyRef.current = false;
      setBusyInfo(null);
      resetConsentFor(shellId);
      setErrors((old) => ({ ...old, [shellId]: { ...(old[shellId] || {}), rollback: uiError } }));
      setMessage(`rollback ${shellId} 已拒绝 · fail-closed`);
      focusAfter('rollback-error-block');
      return;
    }
    if (seq !== seqRef.current) return;
    if (!response?.ok) {
      const uiError = responseError(response);
      busyRef.current = false;
      setBusyInfo(null);
      resetConsentFor(shellId);
      setErrors((old) => ({ ...old, [shellId]: { ...(old[shellId] || {}), rollback: uiError } }));
      setMessage(`rollback ${shellId} 已拒绝 · fail-closed`);
      focusAfter('rollback-error-block');
      return;
    }

    clearTransientForRead();
    try {
      const next = await api.readHarnessSync({ workspaceRoot: workspace });
      if (seq !== seqRef.current) return;
      const successMessage = `已回滚 ${shellId} · stale-upstream`;
      focusDetailOnReadyRef.current = true;
      commitSnapshot(next);
      recoveryRef.current = null;
      busyRef.current = false;
      setBusyInfo(null);
      setMessage(successMessage);
    } catch (error) {
      if (seq !== seqRef.current || error?.message === 'STALE_TASK_RESULT') return;
      const uiError = parseError(error);
      recoveryRef.current = `已回滚 ${shellId} · stale-upstream`;
      setReadError(uiError);
      setErrors({});
      setConfirmRollbackFor(null);
      setConsent({});
      busyRef.current = false;
      setBusyInfo(null);
      setMessage(`已回滚 ${shellId} · 刷新失败`);
      focusAfter('panel-error-block');
    }
  }

  const askRollback = (shell) => {
    if (!shell || busyRef.current || busy || readError) return;
    if (!shell.receipt || shell.receipt.rollbackAvailable !== true || errors[shell.shellId]?.rollback) return;
    setConfirmRollbackFor(shell.shellId);
    resetConsentFor(shell.shellId);
    focusAfter('cancel-rollback');
  };

  const cancelRollback = () => {
    if (busyRef.current || busy) return;
    setConfirmRollbackFor(null);
    focusAfter('ask-rollback');
  };

  const renderErrorBlock = (error, focusKey, id) => (
    <div className="block-card bad error-block" id={id} tabIndex={-1} ref={bindFocus(focusKey)}>
      <strong>{error.code}</strong>
      {error.message ? <div className="consent-note">{error.message}</div> : null}
      <div className="consent-actions gap-top">
        <button type="button" className="small-button" disabled={locked} onClick={refresh}>重新生成只读计划</button>
      </div>
    </div>
  );

  const renderShadows = (shell) => {
    const shadows = shell.shadows || [];
    return (
      <div className="shadow-box">
        <strong>影子副本</strong>
        {shadows.length ? (
          <div className="shadow-list">
            {shadows.map((shadow, index) => (
              <div className="shadow-row" key={`${shadow.root || ''}:${shadow.path || ''}:${index}`}>
                <span className="root-chip">{shadow.root || '—'}</span>
                <code className="diff-path">{shadow.path || '—'}</code>
                <span className="consent-note">{shadow.status || '命中'}</span>
              </div>
            ))}
          </div>
        ) : <div className="consent-note">无</div>}
      </div>
    );
  };

  const renderReceipt = (shell) => {
    const receipt = shell.receipt;
    const slot = `.{shell.shellId}/harness-adapters/receipt.json`;
    if (!receipt) {
      return (
        <div className="receipt-box">
          <strong>本机回执</strong>
          <div className="consent-note">无</div>
          <div className="consent-note">回执槽位：<code className="hash">{slot}</code></div>
        </div>
      );
    }
    const rollbackAvailable = receipt.rollbackAvailable === true;
    const appliedTargets = Array.isArray(receipt.appliedTargets) ? receipt.appliedTargets : [];
    return (
      <div className="receipt-box">
        <div className="row-between">
          <strong>本机回执</strong>
          <span className={`plain ${rollbackAvailable ? 'good' : 'muted'}`}>{rollbackAvailable ? '可回滚' : '不可回滚'}</span>
        </div>
        <div className="consent-note">回执槽位：<code className="hash">{slot}</code></div>
        <div className="receipt-grid">
          <div className="receipt-row"><span className="k">shellId</span><div className="mono">{receipt.shellId || '—'}</div></div>
          <div className="receipt-row"><span className="k">installedAt</span><div>{receipt.installedAt || '—'}</div></div>
          <div className="receipt-row"><span className="k">sourceSha256</span><div className="hash">{receipt.sourceSha256 || '—'}</div></div>
          <div className="receipt-row"><span className="k">rendererSha256</span><div className="hash">{receipt.rendererSha256 || '—'}</div></div>
          <div className="receipt-row"><span className="k">rollbackAvailable</span><div>{rollbackAvailable ? '可回滚' : '不可回滚'}</div></div>
          <div className="receipt-row">
            <span className="k">appliedTargets</span>
            <div className="consent-note">
              {appliedTargets.length ? appliedTargets.map((target, index) => {
                const item = targetOf(target);
                return (
                  <div key={index}>
                    <span className="root-chip">{item.root}</span> <code className="diff-path">{item.path}</code>
                  </div>
                );
              }) : '无'}
            </div>
          </div>
        </div>
      </div>
    );
  };

  const renderRollback = (shell) => {
    if (shell.readOnly) return null;
    const unavailable = !shell.receipt || shell.receipt.rollbackAvailable !== true;
    const rollbackError = errors[shell.shellId]?.rollback;
    const confirming = confirmRollbackFor === shell.shellId;
    const askDisabled = unavailable || locked || !!readError || !!rollbackError;
    const busyThisRollback = busyInfo?.kind === 'rollback' && busyInfo.shellId === shell.shellId;
    const rollbackLabel = busyThisRollback ? '回滚中…' : '回滚到上一份已验证壳 --rollback';
    const slot = `inbox/backup/harness-shell-vault/${shell.shellId}/{current,previous}`;
    return (
      <div className="rollback-box">
        <div className="row-between">
          <strong>壳总仓与回滚</strong>
          <span className={`plain ${unavailable ? 'muted' : 'good'}`}>{unavailable ? '回滚不可用' : '可回滚'}</span>
        </div>
        <div className="consent-note">槽位：<code className="hash">{slot}</code></div>
        {unavailable ? <div className="consent-note">previous 槽位缺失</div> : null}
        {rollbackError ? renderErrorBlock(rollbackError, 'rollback-error-block', 'rollback-error') : null}
        {confirming && !unavailable ? (
          <div className="confirm-box">
            <div>
              <strong>确认回滚 {shell.shellId}？当次显式授权</strong>
              <div className="consent-note">从 previous 恢复并重算校验；回滚后为 stale-upstream。</div>
            </div>
            <div className="consent-actions">
              <button type="button" className="small-button" ref={bindFocus('cancel-rollback')} disabled={locked} onClick={cancelRollback}>取消</button>
              <button type="button" className="small-button danger-button" disabled={locked} onClick={() => void rollbackShell(shell)}>确认回滚 · 本次授权</button>
            </div>
          </div>
        ) : (
          <div className="consent-actions">
            <button type="button" className="small-button" ref={bindFocus('ask-rollback')} disabled={askDisabled} onClick={() => askRollback(shell)}>{rollbackLabel}</button>
          </div>
        )}
      </div>
    );
  };

  const renderMeta = (shell) => {
    const descriptor = shell.descriptor;
    if (!descriptor) {
      return (
        <div className="meta-grid">
          <div className="meta-item"><span className="k">权威加载落点</span><div className="v">—</div></div>
        </div>
      );
    }
    let authority = null;
    let registry = null;
    if (shell.readOnly) {
      authority = { root: descriptor.root, path: descriptor.path };
    } else {
      const targets = Array.isArray(descriptor.targets) ? descriptor.targets : [];
      authority = targets.find((target) => target.role === 'primary') || targets[0] || null;
      registry = targets.find((target) => target.role === 'registry') || null;
    }
    return (
      <div className="meta-grid">
        <div className="meta-item">
          <span className="k">权威加载落点</span>
          <div className="v">
            {authority ? <><span className="root-chip">{authority.root}</span> <code className="diff-path">{authority.path}</code></> : '—'}
          </div>
        </div>
        {!shell.readOnly ? (
          <div className="meta-item">
            <span className="k">宿主注册表</span>
            <div className="v">
              {registry ? <><span className="root-chip">{registry.root}</span> <code className="diff-path">{registry.path}</code></> : '—'}
            </div>
          </div>
        ) : null}
      </div>
    );
  };

  const renderDetail = (shell) => {
    if (!shell) return null;
    const state = stateMeta(shell.state);
    const dispatch = dispatchText(shell.descriptor);
    const activation = activationMeta(shell.descriptor);
    const shellConsent = consent[shell.shellId] || {};
    const applyError = errors[shell.shellId]?.apply;
    const plan = shell.plan;
    const flags = requiredFlags(plan);
    const blockers = flags
      .filter((flag) => shellConsent[RISK_META[flag].key] !== true)
      .map((flag) => ({ id: `consent-blocker-${flag}`, text: RISK_META[flag].blocker }));
    const applyBusy = busyInfo?.kind === 'apply' && busyInfo.shellId === shell.shellId;
    const canApply = !shell.readOnly
      && shell.state !== 'in-sync'
      && !!plan
      && !locked
      && !readError
      && !applyError
      && confirmRollbackFor !== shell.shellId
      && blockers.length === 0;
    let body = null;

    if (shell.readOnly) {
      body = <div className="block-card"><strong>control-only 只读校验面</strong></div>;
    } else if (shell.state === 'in-sync') {
      body = (
        <>
          <div className="block-card good"><strong>已与当前适配源一致 · in-sync</strong></div>
          {renderReceipt(shell)}
          {renderShadows(shell)}
          {renderRollback(shell)}
        </>
      );
    } else if (plan) {
      const writeSet = Array.isArray(plan.writeSet) ? plan.writeSet : [];
      const diff = Array.isArray(plan.diff) ? plan.diff : [];
      const preflight = Array.isArray(plan.preflight) ? plan.preflight : [];
      const riskToggles = flags.map((flag) => {
        const meta = RISK_META[flag];
        return (
          <label className="risk-toggle" key={flag}>
            <input
              type="checkbox"
              checked={shellConsent[meta.key] === true}
              disabled={locked || !!readError}
              onChange={(event) => toggleConsent(shell.shellId, meta.key, event.target.checked)}
            />
            <span><strong>{meta.label}</strong></span>
          </label>
        );
      });
      const blockerIds = blockers.map((blocker) => blocker.id).join(' ');
      body = (
        <>
          <div className={`block-card ${state.tone}`}><strong>{state.label}</strong></div>
          <div className="plan-meta-line">
            <span>只读计划 <span className="plain muted">{plan.verb || plan.command || '—'}</span></span>
            <span className="consent-note">
              标注身份 {shortHash(plan.from?.sourceSha256)} / {shortHash(plan.from?.rendererSha256)} → 当前源 {shortHash(plan.to?.sourceSha256)} / {shortHash(plan.to?.rendererSha256)}
            </span>
          </div>
          <div className="detail-section">
            <div className="sub-heading">受管写入面 writeSet</div>
            <div className="write-set">
              {writeSet.length ? writeSet.map((entry, index) => {
                const item = targetOf(entry);
                return (
                  <div className="ws-row" key={index}>
                    <span className="root-chip">{item.root}</span>
                    <code className="diff-path">{item.path}</code>
                  </div>
                );
              }) : <div className="consent-note">无</div>}
            </div>
          </div>
          <div className="detail-section">
            <div className="sub-heading">差异</div>
            <table className="diff-table" role="table">
              <caption className="visually-hidden">差异清单</caption>
              <thead>
                <tr role="row">
                  <th scope="col" role="columnheader">kind</th>
                  <th scope="col" role="columnheader">artifact</th>
                  <th scope="col" role="columnheader">说明</th>
                </tr>
              </thead>
              <tbody>
                {diff.length ? diff.map((row, index) => (
                  <tr role="row" key={index}>
                    <td role="cell"><span className={`diff-kind ${diffKind(row)}`}>{diffKind(row)}</span></td>
                    <td role="cell"><code className="diff-path">{diffArtifact(row)}</code></td>
                    <td role="cell" className="muted">{diffNote(row)}</td>
                  </tr>
                )) : (
                  <tr role="row"><td role="cell" colSpan={3} className="muted">无</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="detail-section">
            <div className="sub-heading">preflight</div>
            <ul className="checklist">
              {preflight.length ? preflight.map((item, index) => {
                const status = preflightStatus(item);
                const marker = status === 'pass'
                  ? <Icon name="check" size={14} />
                  : status === 'block'
                    ? <Icon name="cross" size={14} />
                    : <span className="preflight-mark" aria-hidden="true">!</span>;
                const srStatus = status === 'pass' ? '通过' : status === 'warn' ? '警告' : '阻断';
                return (
                  <li className={`check-item ${status}`} key={index}>
                    {marker}
                    <span><span className="visually-hidden">{srStatus}</span>{preflightText(item)}</span>
                  </li>
                );
              }) : <li className="check-item"><span>无</span></li>}
            </ul>
          </div>
          {renderShadows(shell)}
          <div className="consent-box">
            <div className="row-between">
              <strong>当次显式授权</strong>
              <span className="consent-note">不持久化 · 不记忆 · 不跨会话</span>
            </div>
            {riskToggles.length ? <div className="risk-list">{riskToggles}</div> : null}
            {blockers.map((blocker) => (
              <div className="inline-alert" id={blocker.id} key={blocker.id}>{blocker.text}</div>
            ))}
            <div className="consent-note">apply 时重算并校验双哈希，盘面变化即拒绝。</div>
            {applyError ? renderErrorBlock(applyError, 'apply-error-block', 'apply-error') : null}
            <div className="consent-actions">
              <button
                type="button"
                className="small-button primary-small"
                disabled={!canApply}
                aria-describedby={blockerIds || undefined}
                onClick={() => void applyShell(shell)}
              >
                {applyBusy ? '应用中…' : '确认并应用同步'}
              </button>
            </div>
          </div>
          {renderReceipt(shell)}
          {renderRollback(shell)}
        </>
      );
    } else {
      body = (
        <>
          <div className={`block-card ${state.tone}`}><strong>{state.label}</strong></div>
          {renderReceipt(shell)}
          {renderShadows(shell)}
          {renderRollback(shell)}
        </>
      );
    }

    return (
      <div className="detail-pane" role="region" aria-labelledby="detail-title">
        <div className="detail-head">
          <h3 className="detail-title" id="detail-title" tabIndex={-1} ref={bindFocus('detail-title')}>{shell.shellId}</h3>
          <div className="detail-badges">
            <span className={`pill ${state.tone}`}>{state.label}</span>
            {shell.mapping ? <span className="pill outline">映射 {shell.mapping.status}</span> : null}
            <span className="pill outline">{dispatch}</span>
            <span className={`pill ${activation.tone}`}>{activation.label}</span>
          </div>
        </div>
        {renderMeta(shell)}
        {body}
      </div>
    );
  };

  const header = (
    <div className="panel-title">
      <span>适配源同步</span>
      <div className="panel-tools">
        <button
          type="button"
          className="small-button primary-small"
          disabled={locked || !workspace}
          onClick={refresh}
        >
          {busyInfo?.kind === 'read' ? '检查中…' : '生成同步计划 · upgrade-check'}
        </button>
      </div>
    </div>
  );

  if (!workspace) {
    return (
      <section className="panel sync-panel" aria-label="适配源同步">
        {header}
        <EmptyState compact title="尚未选择工作区" text="选择工作区后读取适配源同步状态。" />
      </section>
    );
  }

  const shells = buildShells(data);
  const chosenId = selectedId && shells.some((shell) => shell.shellId === selectedId)
    ? selectedId
    : defaultSelection(shells);
  const selected = shells.find((shell) => shell.shellId === chosenId) || null;
  const clientMap = clientMapOf(data);
  const groups = clientMap.platforms.map((platformId) => ({
    platformId,
    clients: clientMap.clients.filter((client) => client.platform === platformId)
  }));
  const shellById = new Map(shells.map((shell) => [shell.shellId, shell]));
  const operableShells = shells.filter((shell) => !shell.readOnly);
  const counts = {
    groups: groups.length,
    clients: clientMap.clients.length,
    operable: operableShells.length,
    controlOnly: shells.filter((shell) => shell.readOnly).length,
    descriptors: Object.keys(data?.descriptors || {}).length,
    receiptSlots: Object.keys(data?.receipts || {}).length,
    inSync: 0,
    stale: 0,
    tamper: 0,
    shadows: 0
  };
  for (const shell of shells) {
    if (!shell.readOnly) {
      if (shell.state === 'in-sync') counts.inSync += 1;
      else if (shell.state === 'stale-upstream') counts.stale += 1;
      else if (shell.state === 'local-tamper') counts.tamper += 1;
    }
    counts.shadows += shell.shadows.length;
  }
  const adapterId = data?.adapterId;
  const sourceSha256 = data?.validation?.sourceSha256;
  const rendererSha256 = data?.validation?.rendererSha256;

  const sourceStrip = (
    <div className="source-strip">
      <div><span className="k">适配源</span><div className="v mono">{adapterId || '—'}</div></div>
      <div><span className="k">sourceSha256</span><div className="v hash">{shortHash(sourceSha256)}</div></div>
      <div><span className="k">rendererSha256</span><div className="v hash">{shortHash(rendererSha256)}</div></div>
      <div><span className="k">最近检查</span><div className="v">{data?.checkedAt ? displayTime(data.checkedAt) : phase === 'loading' ? '检查中…' : '—'}</div></div>
    </div>
  );

  return (
    <section className="panel sync-panel" aria-label="适配源同步">
      {header}
      {!data && phase === 'loading' ? (
        <>
          {sourceStrip}
          <div className="panel-loading" role="status">检查中…</div>
        </>
      ) : null}
      {!data && phase === 'initial-error' ? (
        readError ? renderErrorBlock(readError, 'panel-error-block', 'panel-error') : null
      ) : null}
      {data ? (
        <>
          {readError ? renderErrorBlock(readError, 'panel-error-block', 'panel-error') : null}
          {sourceStrip}
          <details className="hash-details">
            <summary ref={bindFocus('hash-details')}>完整哈希</summary>
            <div className="consent-note hash-detail-body">
              <div><strong>sourceSha256</strong>：<code className="hash">{sourceSha256 || '—'}</code></div>
              <div><strong>rendererSha256</strong>：<code className="hash">{rendererSha256 || '—'}</code></div>
            </div>
          </details>
          <div className="summary-row" aria-label="同步状态摘要">
            <span className="summary-chip"><strong>{counts.groups}</strong> 平台组</span>
            <span className="summary-chip"><strong>{counts.clients}</strong> 映射客户端</span>
            <span className="summary-chip"><strong>{counts.operable}</strong> 可操作同步行</span>
            <span className="summary-chip"><strong>{counts.controlOnly}</strong> control-only</span>
            <span className="summary-chip"><strong>{counts.descriptors}</strong> 描述符</span>
            <span className="summary-chip"><strong>{counts.receiptSlots}</strong> 回执槽位</span>
            <span className="pill good">in-sync {counts.inSync}</span>
            <span className="pill warn">stale-upstream {counts.stale}</span>
            <span className="pill bad">local-tamper {counts.tamper}</span>
            <span className="muted">影子 {counts.shadows}</span>
          </div>
          <div className="sync-body">
            <div className="sync-grid">
              <div className="shell-list" role="group" aria-label="按运行平台分组的客户端">
                {groups.map((group) => {
                  const operableInGroup = group.clients.filter(operableClient).length;
                  return (
                    <div className="platform-group" key={group.platformId} role="group" aria-label={`平台 ${group.platformId}`}>
                      <div className="shell-list-label">
                        {group.platformId} · {group.clients.length} 客户端 · {operableInGroup} 可操作
                      </div>
                      {group.clients.map((client) => {
                        if (operableClient(client)) {
                          const shell = shellById.get(client.client);
                          if (!shell) return null;
                          const isSelected = shell.shellId === chosenId;
                          const state = stateMeta(shell.state);
                          const metaBits = [dispatchText(shell.descriptor)];
                          if (client.displayName) metaBits.push(client.displayName);
                          metaBits.push(shell.descriptor?.activation?.status === 'verified' ? '已验证' : '未验证');
                          return (
                            <button
                              type="button"
                              className={`shell-item${isSelected ? ' selected' : ''}`}
                              key={shell.shellId}
                              aria-pressed={isSelected ? 'true' : 'false'}
                              ref={bindFocus(`shell-${shell.shellId}`)}
                              disabled={locked}
                              onClick={() => selectShell(shell.shellId)}
                            >
                              <span className="shell-item-top">
                                <span className="shell-name">{shell.shellId}</span>
                                <span className={`pill ${state.tone}`}>{state.label}</span>
                              </span>
                              <span className="shell-meta">{metaBits.join(' · ')}</span>
                              {shell.shadows.length ? <span className="shell-meta">影子 {shell.shadows.length}</span> : null}
                            </button>
                          );
                        }
                        const statusTone = client.status === 'active' ? 'good' : 'neutral';
                        return (
                          <div
                            className="shell-item info"
                            key={client.client}
                            role="note"
                            aria-label={`只读客户端信息行 ${client.client}`}
                          >
                            <span className="shell-item-top">
                              <span className="shell-name">{client.client}</span>
                              <span className={`pill ${statusTone}`}>{client.status}</span>
                            </span>
                            <span className="shell-meta">
                              {dispatchText({ dispatch: client.dispatch })}
                              {client.displayName ? ` · ${client.displayName}` : ''} · 只读信息行
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  );
                })}
                <div className="shell-list-label second">只读校验面 control-only</div>
                {shells.filter((shell) => shell.readOnly).map((shell) => {
                  const isSelected = shell.shellId === chosenId;
                  const state = stateMeta(shell.state);
                  return (
                    <button
                      type="button"
                      className={`shell-item${isSelected ? ' selected' : ''}`}
                      key={shell.shellId}
                      aria-pressed={isSelected ? 'true' : 'false'}
                      ref={bindFocus(`shell-${shell.shellId}`)}
                      disabled={locked}
                      onClick={() => selectShell(shell.shellId)}
                    >
                      <span className="shell-item-top">
                        <span className="shell-name">{shell.shellId}</span>
                        <span className={`pill ${state.tone}`}>{state.label}</span>
                      </span>
                      <span className="shell-meta">{dispatchText(shell.descriptor)}</span>
                    </button>
                  );
                })}
              </div>
              {renderDetail(selected)}
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
