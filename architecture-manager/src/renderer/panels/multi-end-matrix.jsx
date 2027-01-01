// 多端就绪矩阵与批量同步面板（只读体检 + 显式确认后的既有壳同步通道）。
// 颜色全部走 styles/tokens.css 的语义 token；本文件禁止裸颜色字面量。
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { EmptyState } from '../shared/EmptyState.jsx';

const CHECK_COLUMNS = [
  { key: 'clientPresent', label: '平台存在', short: '平台' },
  { key: 'shellInSync', label: '壳同步', short: '壳' },
  { key: 'noShadow', label: '无影子', short: '影子' },
  { key: 'envHealthy', label: '环境健康', short: '环境' },
  { key: 'policyReady', label: '策略就绪', short: '策略' },
  { key: 'mcpReachable', label: 'MCP 可达', short: 'MCP' },
  { key: 'activationVerified', label: '激活验收', short: '激活' }
];

const STATE_META = {
  ok: { tone: 'good', glyph: '✓', label: '通过' },
  warn: { tone: 'warn', glyph: '!', label: '告警' },
  fail: { tone: 'bad', glyph: '✕', label: '失败' },
  unverified: { tone: 'neutral', glyph: '?', label: '未验证' },
  'n/a': { tone: 'neutral', glyph: '—', label: '不适用' }
};

function stateMeta(state) {
  return STATE_META[state] || STATE_META.unverified;
}

function rawError(error) {
  return String(error?.message ?? error ?? '')
    .replace(/^Error invoking remote method '[^']+':\s*/, '')
    .replace(/^(?:Error:\s*)+/, '')
    .trim();
}

// Renderer-safe translation mirror for failures raised during sync actions.
// The domain doctor carries the full translatedIssues list for probe findings.
export function translateSyncFailure(error) {
  const raw = rawError(error);
  const table = [
    [/tmp\/4\.0\.0-kernel|(^|[^A-Za-z])DENIED([^A-Za-z]|$)/i, 'DENIED', '访问被拒绝（DENIED / tmp/4.0.0-kernel）', '子进程对临时内核目录或目标路径无权限。', '核对目录权限后重试，不要静默跳过。'],
    [/WinError\s*5|wsl\.exe/i, 'WINERROR_5', 'Windows 权限不足或被策略拒绝', '创建进程或调用 wsl.exe 被拒绝。', '核对平台后端与宿主策略，不假设 wsl.exe 可用。'],
    [/HASH_MISMATCH|Script environment content changed/i, 'HASH_MISMATCH', '脚本环境哈希不一致', '安装的脚本环境与登记哈希不同。', '先预览差异；本地改动需单独授权 overwrite-tamper。'],
    [/ENVIRONMENT_VERIFY_TIMEOUT/i, 'ENVIRONMENT_VERIFY_TIMEOUT', '环境校验超时', '环境验证未在限定时间内完成。', '确认 Python 可用后重试。'],
    [/VERSION_CONFLICT|local-tamper/i, 'VERSION_CONFLICT', '版本冲突或本地篡改', '本地壳与适配源不一致，已被 fail-closed 拒绝。', '先看差异预览；确需覆盖时显式勾选 --overwrite-tamper。'],
    [/stale-upstream/i, 'STALE_UPSTREAM', '壳落后于适配源', '入口技能字节需要更新。', '重新生成预览并应用同步。'],
    [/shadow/i, 'SHADOW', '存在同名影子副本', '其它可见目录存在同名入口技能。', '核对照子路径；退役需显式批准 --retire-shadows。'],
    [/REVISION_CONFLICT/i, 'REVISION_CONFLICT', '共享状态修订号冲突', '项目 state.json 被并发推进。', '重新读取项目状态后生成新计划。'],
    [/MISSING_INPUT|INVALID_REQUEST/i, 'MISSING_INPUT', '缺少必要输入', '请求参数缺失或格式不合法。', '确认 workspace 与客户端标识后重试。'],
    [/UNSUPPORTED_HOST/i, 'UNSUPPORTED_HOST', '宿主不受支持', '缺少宿主描述符或适配实现。', '补齐 hosts/<client>.json 并重新投影。'],
    [/HARNESS_RESPONSE_INVALID/i, 'HARNESS_RESPONSE_INVALID', 'Harness 返回格式不符合约定', 'projector validate 输出不合法或缺少字段。', '单独运行 projector validate 查看原始输出。']
  ];
  for (const [pattern, code, title, cause, action] of table) {
    if (pattern.test(raw)) return { code, title, cause, action, raw };
  }
  return { code: 'UNKNOWN', title: '未分类错误', cause: raw || '没有提供错误文本。', action: '保留完整错误文本后重试。', raw };
}

function cellTitle(cell) {
  return `${cell.label}：${cell.detail || ''}`;
}

function DoctorCell({ value, onClick, label }) {
  const meta = stateMeta(value?.state);
  return (
    <button
      type="button"
      className={`doctor-cell pill ${meta.tone}`}
      title={cellTitle(value || {})}
      aria-label={`${label}：${value?.label || meta.label}`}
      onClick={onClick}
    >
      <span aria-hidden="true">{meta.glyph}</span>
      <span className="visually-hidden">{meta.label}</span>
    </button>
  );
}

function ReadinessTable({ rows, selected, onSelect, onActivate, onSync, onJump, busy }) {
  return (
    <div className="doctor-matrix" role="region" aria-label={`${rows.length} 客户端 × ${CHECK_COLUMNS.length} 检查列 就绪矩阵`}>
      <table className="doctor-table">
        <caption className="visually-hidden">多端就绪矩阵：每个客户端 {CHECK_COLUMNS.length} 个检查列</caption>
        <thead>
          <tr>
            <th scope="col">客户端 / 端</th>
            {CHECK_COLUMNS.map((column) => <th scope="col" key={column.key} title={column.label}>{column.short}</th>)}
            <th scope="col">快捷操作</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const isSelected = selected === row.client;
            return (
              <tr key={row.client} className={isSelected ? 'doctor-row selected' : 'doctor-row'}>
                <th scope="row">
                  <button
                    type="button"
                    className="doctor-client"
                    aria-pressed={isSelected}
                    onClick={() => onSelect(row.client, null)}
                  >
                    <span className="doctor-client-name">{row.client}</span>
                    <span className="doctor-client-meta">{row.platform} · {row.dispatch} · {row.status}</span>
                  </button>
                </th>
                {CHECK_COLUMNS.map((column) => (
                  <td key={column.key}>
                    <DoctorCell
                      value={row.cells?.[column.key]}
                      label={`${row.client} ${column.label}`}
                      onClick={() => onSelect(row.client, column.key)}
                    />
                  </td>
                ))}
                <td>
                  <div className="doctor-row-actions">
                    <button
                      type="button"
                      className="small-button"
                      disabled={busy || row.dispatch === 'cli' || row.shellState === 'unverified' || row.shellState === 'probe-failed'}
                      onClick={() => onSync(row)}
                    >
                      同步壳
                    </button>
                    <button type="button" className="small-button" onClick={() => onActivate(row)}>
                      验收任务卡
                    </button>
                    <button type="button" className="small-button" onClick={() => onJump(row)}>
                      跳转适配同步
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ActivationCardModal({ card, onClose }) {
  const [copied, setCopied] = useState(false);
  if (!card) return null;
  const copy = async () => {
    const text = card.command || card.guidance || card.prompt || '';
    try {
      if (window.navigator?.clipboard?.writeText) {
        await window.navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand?.('copy');
        ta.remove();
      }
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="doctor-drawer" role="dialog" aria-modal="false" aria-label="验收任务卡">
      <div className="row-between">
        <strong>验收任务卡 · {card.client}</strong>
        <div className="panel-tools">
          <button type="button" className="small-button" onClick={copy}>{copied ? '已复制' : '复制命令'}</button>
          <button type="button" className="small-button" onClick={onClose}>关闭</button>
        </div>
      </div>
      <div className="muted">平台 {card.platform} · 派发 {card.dispatch} · 状态 {card.status} · 入口类型 {card.kind}</div>
      <div className="panel-subtitle">入口命令</div>
      {card.command ? (
        <pre className="doctor-command">{card.command}</pre>
      ) : (
        <div className="block-card warn">{card.guidance || '尚未生成可派发命令。'}</div>
      )}
      {card.command ? (
        <details className="doctor-details">
          <summary>完整任务提示词</summary>
          <pre className="doctor-command">{card.prompt}</pre>
        </details>
      ) : null}
      <div className="panel-subtitle">绑定与项目</div>
      <div className="muted">
        --end {card.bind?.end} · --client {card.bind?.client} · {card.bind?.clientTag} · 项目 {card.project?.id}（{card.project?.statePath}）
      </div>
      <div className="panel-subtitle">六项交回清单</div>
      <ol className="doctor-checklist">
        {(card.checklist || []).map((item) => <li key={item.id}>{item.label}</li>)}
      </ol>
      {card.notes?.length ? (
        <ul className="doctor-notes">
          {card.notes.map((note) => <li key={note} className="muted">{note}</li>)}
        </ul>
      ) : null}
    </div>
  );
}

function ErrorCard({ error }) {
  if (!error) return null;
  return (
    <div className="block-card bad doctor-error-card" role="alert">
      <strong>{error.code} · {error.title}</strong>
      <div className="consent-note">原因：{error.cause}</div>
      <div className="consent-note">处置：{error.action}</div>
      {error.raw ? <div className="consent-note">原文：{error.raw}</div> : null}
    </div>
  );
}

/* ── 接入新客户端向导（三步：选择 → 检测确认 → 完成）────────────────── */

const ONBOARD_PRESET_BLURB = {
  codebuddy: '技能装到工作区 .codebuddy/skills，并检查旧的用户级影子副本',
  antigravity: '技能装到工作区 .agents/skills，并检查旧的 .gemini 影子副本',
  'claude-code': '技能装到工作区 .claude/skills，并检查旧命令副本',
  cursor: '技能装到工作区 .cursor/skills',
  windsurf: '技能装到工作区 .windsurf/skills',
  cline: '技能装到工作区 .cline/skills',
  custom: '自己填写客户端标识和安装位置'
};

const ONBOARD_TARGET_ROOT_LABEL = {
  repo: '当前工作区内',
  'user-home': '用户主目录下'
};

const ONBOARD_PATH_REASON = {
  missing: '请填写安装位置。',
  backslash: '请用正斜杠 / 分隔路径，不要用反斜杠。',
  'drive-or-colon': '请填写相对路径，不要包含盘符或冒号。',
  'invalid-character': '路径里有不允许的特殊字符。',
  absolute: '请填写相对路径，不要以 / 开头。',
  'empty-segment': '路径里有空的目录层级，请检查多余的斜杠。',
  traversal: '路径里不能出现 . 或 .. 这类跳转片段。',
  'trailing-dot-or-space': '文件夹名不能以点或空格结尾。',
  'reserved-device-name': '这个名称是系统保留名，请换一个。',
  'reserved-repo-dir': '不能放在系统保留目录里（如 tool、agent、software、config、share 等）。',
  'runtime-segment': '路径里不能使用 runtime 目录。',
  'sensitive-home-dir': '不能放在敏感的用户目录里（如 .ssh、.npm、.git 等）。',
  'invalid-root': '只能选择「当前工作区内」或「用户主目录下」。',
  symlink: '这个位置是一个链接，可能指向别处，已拒绝写入。',
  duplicate: '有重复的旧副本路径，请去重。',
  'invalid-shape': '旧副本格式不正确。',
  overlap: '这个位置与现有客户端或安装位置重叠。'
};

const ONBOARD_CODE_TEXT = {
  INVALID_CLIENT_ID: ['客户端标识不合规', '只能用英文小写字母、数字和连字符，例如 mytool 或 antigravity。'],
  INVALID_DISPLAY_NAME: ['名称不合规', '请填写一个不超过 80 字的显示名称。'],
  CLIENT_EXISTS: ['这个客户端已经存在', '请返回上一步换一个客户端标识，或直接在矩阵里使用已有客户端。'],
  UNKNOWN_PLATFORM: ['平台不认识', '请选择一个当前启用中的平台。'],
  INVALID_PLATFORM: ['客户端标识不能和平台同名', '请换一个客户端标识，避免与平台自身混淆。'],
  PLATFORM_NOT_ACTIVE: ['这个平台还没有可用的客户端', '换一个已经接入活跃客户端的工作平台再试。'],
  INVALID_TARGET: ['安装位置不能使用', ''],
  INVALID_SHADOW: ['旧冲突副本的位置不安全', ''],
  TARGET_OVERLAP: ['安装位置和已有客户端冲突', '请返回上一步换一个不与现有客户端重叠的目录，或直接使用已有客户端。'],
  SHADOW_OVERLAP: ['旧冲突副本和已有内容冲突', '请检查旧副本路径是否与现有客户端或安装位置重叠。'],
  CONFIRMATION_REQUIRED: ['还没有确认', '请点击「确认并一键接入」。'],
  PLAN_PAYLOAD_MISMATCH: ['预览已经过期', '工作区文件在你确认前发生了变化，请返回上一步重新检测。'],
  HOSTS_INVALID: ['现有客户端描述文件异常', '请先在「平台与接入」视图检查适配器描述文件。'],
  INVALID_REQUEST: ['请求信息不完整', '请检查必填项后重试。'],
  ONBOARDING_VALIDATE_FAILED: ['接入后自检没通过', '已自动回滚，工作区恢复到接入前状态。'],
  ONBOARDING_STEP_FAILED: ['写入步骤失败', '已自动回滚，工作区恢复到接入前状态。'],
  ONBOARDING_APPLY_FAILED: ['安装入口技能没完成', '请查看下方步骤与备份位置。']
};

function explainOnboardingFailure(error) {
  const raw = typeof error === 'string' ? error : rawError(error);
  const match = /^([A-Z][A-Z0-9_]+):\s*(.*)$/.exec(raw);
  const explicitCode = error && typeof error === 'object' && typeof error.code === 'string' && /^[A-Z][A-Z0-9_]+$/.test(error.code)
    ? error.code
    : null;
  const code = explicitCode || (match ? match[1] : 'UNKNOWN');
  const detail = match ? match[2].trim() : raw;
  const text = ONBOARD_CODE_TEXT[code];
  if (text) {
    const [title, fallbackCause] = text;
    const cause = code === 'INVALID_TARGET' || code === 'INVALID_SHADOW'
      ? (ONBOARD_PATH_REASON[detail] || detail || fallbackCause)
      : (fallbackCause || detail);
    return {
      code,
      title,
      cause,
      action: code === 'INVALID_TARGET' || code === 'INVALID_SHADOW'
        ? '请返回上一步修改后再试。'
        : (code === 'PLAN_PAYLOAD_MISMATCH' ? '返回上一步重新检测即可。' : '请按提示修改后重试。'),
      raw: detail || raw
    };
  }
  return {
    code,
    title: '接入没有成功',
    cause: detail || raw || '没有提供错误文本。',
    action: '请保留上面的原文，核对后重试。',
    raw
  };
}

function describeTarget(root, path) {
  return `${ONBOARD_TARGET_ROOT_LABEL[root] || root} ${path}`;
}

function describeTargetStatus(status) {
  const text = String(status || '');
  if (text === 'absent') return '没有旧文件，可以放心接入。';
  if (text === 'exists') return '目录里已有文件；接入只会补齐同名的入口技能，不会删除其它文件。';
  if (text.startsWith('invalid:')) {
    const reason = text.slice('invalid:'.length);
    return ONBOARD_PATH_REASON[reason] || '这个位置不可用，请返回上一步换一个位置。';
  }
  if (text.startsWith('overlaps:')) {
    return `这个位置已经被 ${text.slice('overlaps:'.length)} 占用，请换一个位置或直接使用已有客户端。`;
  }
  return '未知状态。';
}

function shadowLinesFrom(paths) {
  return (paths || []).map((item) => `${item.root}:${item.path}`).join('\n');
}

function parseShadowLines(text) {
  const out = [];
  for (const rawLine of String(text || '').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const index = line.indexOf(':');
    if (index <= 0) {
      out.push({ root: 'invalid', path: line });
      continue;
    }
    out.push({ root: line.slice(0, index).trim(), path: line.slice(index + 1).trim() });
  }
  return out;
}

function skipReasonText(reason) {
  const text = String(reason || '');
  if (text === 'local-tamper') return '有本地改动，已跳过（不会覆盖）';
  if (text === 'requires-retire-shadows') return '有旧冲突副本需要单独确认，已跳过';
  if (text === 'status:in-sync') return '已经是最新，无需刷新';
  if (text === 'status:absent') return '本机还没安装，已跳过';
  if (text.startsWith('status:')) return `当前状态为 ${text.slice('status:'.length)}，已跳过`;
  return text || '已跳过';
}

function OnboardStepList({ step }) {
  const items = [
    { n: 1, label: '选择客户端' },
    { n: 2, label: '检测并确认' },
    { n: 3, label: '完成' }
  ];
  return (
    <ol className="onboard-steps" aria-label="接入步骤">
      {items.map((item) => (
        <li
          key={item.n}
          className={step === item.n ? 'onboard-step active' : (step > item.n ? 'onboard-step done' : 'onboard-step')}
          aria-current={step === item.n ? 'step' : undefined}
        >
          <span className="onboard-step-no" aria-hidden="true">{step > item.n ? '✓' : item.n}</span>
          {item.label}
        </li>
      ))}
    </ol>
  );
}

function ClientOnboardingWizard({ workspace, api, onClose, onApplied }) {
  const dialogRef = useRef(null);
  const [step, setStep] = useState(1);
  const [loadingDetect, setLoadingDetect] = useState(true);
  const [initError, setInitError] = useState(null);
  const [presets, setPresets] = useState([]);
  const [platforms, setPlatforms] = useState([]);
  const [existingShellCount, setExistingShellCount] = useState(0);
  const [presetKey, setPresetKey] = useState('antigravity');
  const [customId, setCustomId] = useState('');
  const [customName, setCustomName] = useState('');
  const [platform, setPlatform] = useState('');
  const [targetRoot, setTargetRoot] = useState('repo');
  const [targetPath, setTargetPath] = useState('');
  const [shadowText, setShadowText] = useState('');
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stepError, setStepError] = useState(null);
  const [detected, setDetected] = useState(null);
  const [plan, setPlan] = useState(null);
  const [retireShadows, setRetireShadows] = useState(false);
  const [syncExisting, setSyncExisting] = useState(true);
  const [result, setResult] = useState(null);
  const [cardOpen, setCardOpen] = useState(true);

  useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && !busy) {
        event.preventDefault();
        onClose?.();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [busy, onClose]);

  useEffect(() => {
    let cancelled = false;
    const init = async () => {
      if (!api?.detectClientOnboarding) {
        setInitError({ code: 'PRELOAD_STALE', title: '当前界面还不能接入新客户端', cause: '当前 preload 尚未暴露 detectClientOnboarding。', action: '请重新生成 preload 后再打开本窗口。', raw: '' });
        setLoadingDetect(false);
        return;
      }
      try {
        const doc = await api.detectClientOnboarding({ workspaceRoot: workspace });
        if (cancelled) return;
        const list = Array.isArray(doc?.presets) ? doc.presets : [];
        const plats = Array.isArray(doc?.platforms) ? doc.platforms : [];
        setPresets(list);
        setPlatforms(plats);
        setExistingShellCount(Number(doc?.existingShellCount) || 0);
        const preferred = list.find((item) => item.key === 'antigravity') || list[0] || null;
        if (preferred) {
          setPresetKey(preferred.key);
          setTargetRoot(preferred.target?.root || 'repo');
          setTargetPath(preferred.target?.path || '');
          setShadowText(shadowLinesFrom(preferred.shadowPaths));
          setAdvancedOpen(preferred.key === 'custom');
        }
        setPlatform(plats.includes('codex') ? 'codex' : (plats[0] || ''));
        setLoadingDetect(false);
      } catch (err) {
        if (cancelled) return;
        setInitError(explainOnboardingFailure(err));
        setLoadingDetect(false);
      }
    };
    void init();
    return () => { cancelled = true; };
  }, [api, workspace]);

  const onDialogKeyDown = (event) => {
    if (event.key !== 'Tab') return;
    const root = dialogRef.current;
    if (!root) return;
    const focusables = [...root.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [href], [tabindex]:not([tabindex="-1"])')];
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !root.contains(active) || !focusables.includes(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !root.contains(active) || !focusables.includes(active)) {
      event.preventDefault();
      first.focus();
    }
  };

  const selectPreset = (key) => {
    setPresetKey(key);
    const chosen = presets.find((item) => item.key === key);
    if (chosen) {
      setTargetRoot(chosen.target?.root || 'repo');
      setTargetPath(chosen.target?.path || '');
      setShadowText(shadowLinesFrom(chosen.shadowPaths));
      setAdvancedOpen(key === 'custom');
    }
    setStepError(null);
  };

  const currentPreset = presets.find((item) => item.key === presetKey) || null;
  const requestId = presetKey === 'custom' ? customId.trim() : (currentPreset?.key || presetKey);
  const requestName = presetKey === 'custom'
    ? (customName.trim() || customId.trim())
    : (currentPreset?.displayName || requestId);

  const buildRequest = (overrides = {}) => ({
    workspaceRoot: workspace,
    clientId: requestId,
    displayName: requestName,
    platform,
    targetRoot,
    targetPath,
    shadowPaths: parseShadowLines(shadowText),
    retireBlockingShadows: overrides.retireBlockingShadows ?? retireShadows,
    syncExistingShells: overrides.syncExistingShells ?? syncExisting
  });

  const goToConfirm = async () => {
    if (busy) return;
    setBusy(true);
    setStepError(null);
    try {
      const base = buildRequest({ retireBlockingShadows: false, syncExistingShells: true });
      const [det, planned] = await Promise.all([
        api.detectClientOnboarding({
          workspaceRoot: workspace,
          clientId: base.clientId,
          targetRoot: base.targetRoot,
          targetPath: base.targetPath,
          shadowPaths: base.shadowPaths
        }),
        api.previewNewClientOnboarding(base)
      ]);
      setDetected(det);
      setPlan(planned);
      setRetireShadows(false);
      setSyncExisting(true);
      setStep(2);
    } catch (err) {
      setStepError(explainOnboardingFailure(err));
    } finally {
      setBusy(false);
    }
  };

  const confirmApply = async () => {
    if (busy) return;
    setBusy(true);
    setStepError(null);
    try {
      const request = buildRequest({ retireBlockingShadows: retireShadows, syncExistingShells: syncExisting });
      const freshPlan = await api.previewNewClientOnboarding(request);
      const applied = await api.applyNewClientOnboarding(freshPlan, {
        confirmed: true,
        retireBlockingShadows: retireShadows,
        syncExistingShells: syncExisting
      });
      setResult(applied);
      setCardOpen(Boolean(applied?.ok));
      setStep(3);
      onApplied?.(applied);
    } catch (err) {
      setStepError(explainOnboardingFailure(err));
    } finally {
      setBusy(false);
    }
  };

  const restart = () => {
    setStep(1);
    setStepError(null);
    setDetected(null);
    setPlan(null);
    setResult(null);
    setRetireShadows(false);
    setSyncExisting(true);
    setCardOpen(true);
  };

  const shadows = Array.isArray(detected?.shadows) ? detected.shadows : [];
  const presentShadows = shadows.filter((item) => item.exists);
  const blockingShadows = presentShadows.filter((item) => item.root === 'user-home');
  const borrowedShadows = presentShadows.filter((item) => item.borrowedClient);
  const detectBlocked = Boolean(detected && (
    detected.clientExists
    || String(detected.targetStatus || '').startsWith('invalid:')
    || String(detected.targetStatus || '').startsWith('overlaps:')
  ));
  const retireRequired = blockingShadows.length > 0 && !retireShadows;

  const title = step === 3
    ? (result?.ok ? `已接入 ${result.displayName || result.clientId}` : '接入没有完成')
    : '接入新客户端';

  return (
    <div
      className="onboard-overlay"
      role="presentation"
      onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose?.(); }}
    >
      <div
        className="onboard-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="接入新客户端"
        tabIndex={-1}
        ref={dialogRef}
        onKeyDown={onDialogKeyDown}
      >
        <div className="onboard-head">
          <div>
            <h2 className="onboard-title">{title}</h2>
            <div className="muted">
              {step === 1 ? '三步完成：选好客户端 → 看一遍自动检测 → 确认后一键接入。全程不用手改配置文件。' : null}
              {step === 2 ? '下面只读取了工作区信息，还没有写入任何文件。确认无误后再点「确认并一键接入」。' : null}
              {step === 3 && result?.ok ? '配置和入口技能已经写入；矩阵会自动刷新。最后请按下方验收卡开一次新会话确认。' : null}
              {step === 3 && !result?.ok ? '接入在中途停下，下面列出了每一步的结果和处理办法。' : null}
            </div>
          </div>
          <button type="button" className="small-button" onClick={onClose} disabled={busy} aria-label="关闭接入向导">
            关闭
          </button>
        </div>

        <OnboardStepList step={step} />

        {loadingDetect ? <div className="panel-loading" role="status">正在读取当前工作区的客户端信息…</div> : null}
        {initError ? <ErrorCard error={initError} /> : null}

        {!loadingDetect && !initError && step === 1 ? (
          <>
            <section className="onboard-section" aria-label="选择客户端类型">
              <div className="onboard-label" id="onboard-preset-label">1. 这是哪个客户端？</div>
              <div className="onboard-presets" role="radiogroup" aria-labelledby="onboard-preset-label">
                {presets.map((item) => (
                  <button
                    type="button"
                    key={item.key}
                    role="radio"
                    aria-checked={presetKey === item.key}
                    className={presetKey === item.key ? 'onboard-preset selected' : 'onboard-preset'}
                    onClick={() => selectPreset(item.key)}
                    disabled={busy}
                  >
                    <strong>{item.displayName || '自定义'}</strong>
                    <span className="onboard-preset-note">{ONBOARD_PRESET_BLURB[item.key] || (item.target?.path ? `安装到 ${item.target.path}` : '自定义安装位置')}</span>
                  </button>
                ))}
              </div>
              {presetKey === 'custom' ? (
                <div className="onboard-grid">
                  <label className="onboard-field">
                    <span>客户端标识（英文小写，例如 mytool）</span>
                    <input
                      type="text"
                      value={customId}
                      onChange={(event) => setCustomId(event.target.value)}
                      placeholder="mytool"
                      disabled={busy}
                    />
                  </label>
                  <label className="onboard-field">
                    <span>显示名称（可选）</span>
                    <input
                      type="text"
                      value={customName}
                      onChange={(event) => setCustomName(event.target.value)}
                      placeholder="My Tool"
                      disabled={busy}
                    />
                  </label>
                </div>
              ) : null}
            </section>

            <section className="onboard-section" aria-label="选择派发平台">
              <label className="onboard-field">
                <span>2. 由哪个已有平台帮它派发任务？</span>
                <select value={platform} onChange={(event) => setPlatform(event.target.value)} disabled={busy || platforms.length === 0}>
                  {platforms.map((item) => <option key={item} value={item}>{item}</option>)}
                </select>
                <span className="muted">新客户端作为这个平台的委托端接入，不会新建平台。当前工作区有 {existingShellCount} 个可用的既有客户端。</span>
              </label>
            </section>

            <details
              className="doctor-details onboard-advanced"
              open={advancedOpen}
              onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}
            >
              <summary>高级选项：安装位置和旧副本（已按预设填好，通常不用改）</summary>
              <div className="onboard-grid">
                <label className="onboard-field">
                  <span>安装在哪里？</span>
                  <select value={targetRoot} onChange={(event) => setTargetRoot(event.target.value)} disabled={busy}>
                    <option value="repo">当前工作区内</option>
                    <option value="user-home">用户主目录下</option>
                  </select>
                </label>
                <label className="onboard-field">
                  <span>{targetRoot === 'repo' ? '工作区内的相对路径' : '用户主目录下的相对路径'}</span>
                  <input
                    type="text"
                    value={targetPath}
                    onChange={(event) => setTargetPath(event.target.value)}
                    placeholder={targetRoot === 'repo' ? '.agents/skills' : '.mytool/skills'}
                    disabled={busy}
                  />
                </label>
              </div>
              <label className="onboard-field">
                <span>需要检查 / 清理的旧冲突副本（每行一条，格式：root:相对路径）</span>
                <textarea
                  rows={3}
                  value={shadowText}
                  onChange={(event) => setShadowText(event.target.value)}
                  placeholder={'user-home:.gemini/config/skills/wf\nuser-home:.gemini/config/skills/wfa'}
                  disabled={busy}
                />
              </label>
              <div className="consent-note">只能填相对路径（正斜杠分隔）；系统保留目录、runtime 和 .ssh 等敏感目录会被拒绝。</div>
            </details>

            {stepError ? <ErrorCard error={stepError} /> : null}

            <div className="onboard-foot">
              <span className="muted">下一步只读取信息并生成预览，不会写入任何文件。</span>
              <div className="panel-tools">
                <button type="button" className="small-button" onClick={onClose} disabled={busy}>取消</button>
                <button type="button" className="small-button primary-small" onClick={() => void goToConfirm()} disabled={busy || platforms.length === 0}>
                  {busy ? '正在检测…' : '下一步：自动检测与预览'}
                </button>
              </div>
            </div>
          </>
        ) : null}

        {!loadingDetect && !initError && step === 2 && detected && plan ? (
          <>
            <div className="onboard-summary" aria-label="接入摘要">
              <div className="onboard-summary-item">
                <span>要接入的客户端</span>
                <strong>{plan.displayName}（{plan.clientId}）</strong>
              </div>
              <div className="onboard-summary-item">
                <span>由哪个平台派发</span>
                <strong>{plan.platform}</strong>
              </div>
              <div className="onboard-summary-item">
                <span>入口技能安装到</span>
                <strong>{describeTarget(plan.targetRoot, plan.targetPath)}</strong>
              </div>
              <div className="onboard-summary-item">
                <span>会顺带处理的既有客户端</span>
                <strong>{existingShellCount} 个</strong>
              </div>
            </div>

            <div className={detectBlocked ? 'block-card bad' : 'block-card'}>
              <strong>安装位置检查</strong>
              <div className="consent-note">{describeTargetStatus(detected.targetStatus)}</div>
              {detected.clientExists ? <div className="consent-note">客户端标识「{plan.clientId}」已经被占用，请返回上一步换一个。</div> : null}
            </div>

            <div className="panel-subtitle">旧冲突副本检查</div>
            {presentShadows.length === 0 ? (
              <div className="block-card">没有发现旧的同名副本，新会话会直接命中刚安装的入口技能。</div>
            ) : (
              <>
                <div className="block-card warn">
                  <strong>发现 {presentShadows.length} 份旧的同名副本</strong>
                  {borrowedShadows.length > 0 ? (
                    <div className="onboard-borrowed">
                      {borrowedShadows.map((item) => (
                        <div key={`${item.root}:${item.path}`}>
                          检测到 <code>{item.path}</code> 带着 <span className="pill warn">[client:{item.borrowedClient}]</span> 标记，看起来是 {item.borrowedClient} 之前留下的。
                        </div>
                      ))}
                    </div>
                  ) : null}
                  <div className="consent-note">不清理也能继续，只是新会话可能先命中这些旧副本；清理前会自动整份备份，不会直接删除。</div>
                </div>
                <ul className="onboard-shadow-list">
                  {shadows.map((item) => (
                    <li key={`${item.root}:${item.path}`}>
                      <code>{item.root === 'user-home' ? '用户主目录' : '当前工作区'} / {item.path}</code>
                      {' — '}
                      {item.exists ? (item.isDir ? '存在（文件夹）' : '存在（文件）') : '未发现'}
                      {item.borrowedClient ? ` · 来源标记 [client:${item.borrowedClient}]` : ''}
                    </li>
                  ))}
                </ul>
              </>
            )}

            <div className="onboard-checks">
              <label className="risk-toggle onboard-check">
                <input
                  type="checkbox"
                  checked={retireShadows}
                  disabled={busy || blockingShadows.length === 0}
                  onChange={(event) => setRetireShadows(event.target.checked)}
                />
                <span>
                  <strong>自动备份并清理检测到的旧冲突副本</strong>
                  <span className="muted">
                    {blockingShadows.length > 0
                      ? `将先整份备份，再清理 ${blockingShadows.map((item) => item.path).join('、')}。必须由你明确勾选，不会默认清理。`
                      : '没有检测到用户目录下需要清理的旧副本。'}
                  </span>
                </span>
              </label>
              <label className="risk-toggle onboard-check">
                <input
                  type="checkbox"
                  checked={syncExisting}
                  disabled={busy}
                  onChange={(event) => setSyncExisting(event.target.checked)}
                />
                <span>
                  <strong>同时一键刷新其余现有客户端（跳过有本地改动的端）</strong>
                  <span className="muted">
                    适配器升级后其它端通常会显示需要更新；只会刷新「落后于适配源」的客户端，遇到有本地改动或需要清理旧副本的会自动跳过，不会覆盖。{plan.impact?.existingOperableShells?.length
                      ? `当前可刷新：${plan.impact.existingOperableShells.join('、')}。`
                      : ''}
                  </span>
                </span>
              </label>
            </div>

            {retireRequired ? (
              <div className="block-card warn">
                <strong>还需要你确认清理旧冲突副本</strong>
                <div className="consent-note">检测到的旧副本会遮挡新技能；不勾选清理就接入，最后一步会被安全策略拒绝。请先勾选上面的清理选项，或先手动处理旧副本。</div>
              </div>
            ) : null}

            <div className="block-card">
              <strong>接入后不会自动算作已验证</strong>
              <div className="consent-note">新客户端接入后状态是「未验证」；需要你新开一次会话并按验收任务卡自证，才会变成已验证。</div>
            </div>

            {stepError ? <ErrorCard error={stepError} /> : null}

            <div className="onboard-foot">
              <span className="muted">确认后会先备份再写入，写入后立刻自检；自检不通过会自动回滚。</span>
              <div className="panel-tools">
                <button
                  type="button"
                  className="small-button"
                  onClick={() => { setStep(1); setStepError(null); }}
                  disabled={busy}
                >
                  返回修改
                </button>
                <button
                  type="button"
                  className="small-button primary-small"
                  onClick={() => void confirmApply()}
                  disabled={busy || detectBlocked || retireRequired}
                >
                  {busy ? '正在接入…' : '确认并一键接入'}
                </button>
              </div>
            </div>
          </>
        ) : null}

        {!loadingDetect && !initError && step === 3 && result ? (
          <>
            {result.ok ? (
              <div className="block-card">
                <strong>接入完成 · {result.displayName || result.clientId}（平台 {result.platform}）</strong>
                <div className="consent-note">客户端清单、描述文件和入口技能都已经写入，矩阵会自动刷新。</div>
                <div className="consent-note">原件已备份到 <code>{result.backupDir}</code>，需要时可从这里还原。</div>
              </div>
            ) : (
              <>
                <ErrorCard error={explainOnboardingFailure(result.error || { code: 'ONBOARDING_APPLY_FAILED', message: '接入未完成' })} />
                {result.rolledBack ? (
                  <div className="block-card">
                    <strong>已自动恢复到接入前状态</strong>
                    <div className="consent-note">没有留下半成品；原件备份在 <code>{result.backupDir}</code>。处理上面的问题后可以重新接入。</div>
                  </div>
                ) : result.writePerformed ? (
                  <div className="block-card warn">
                    <strong>已有部分内容写入，但接入未全部完成</strong>
                    <div className="consent-note">客户端清单等前置步骤已经写入；原件备份在 <code>{result.backupDir}</code>。请先核对下方步骤，再决定是否重试或手动还原。</div>
                  </div>
                ) : null}
              </>
            )}

            <div className="panel-subtitle">每一步的结果</div>
            <ul className="onboard-result-list">
              {[
                ['clientMap', '更新客户端清单'],
                ['descriptor', '写入客户端描述文件'],
                ['reseal', '重封适配器校验清单'],
                ['validate', '运行投影器自检'],
                ['clientApply', '安装入口技能']
              ].map(([key, label]) => {
                const item = result.steps?.[key] || {};
                const detail = item.error?.message || item.error?.code || '';
                return (
                  <li key={key}>
                    {item.ok ? <span className="pill good">完成</span> : <span className="pill bad">未完成</span>} {label}
                    {detail ? <span className="muted"> — {detail}</span> : null}
                  </li>
                );
              })}
            </ul>

            <div className="panel-subtitle">其它客户端的刷新结果</div>
            {result.syncExistingShells ? (
              <ul className="onboard-result-list">
                <li>已刷新：{(result.steps?.existingShellsSync?.applied || []).map((item) => `${item.shellId}（${item.status}）`).join('、') || '无'}</li>
                <li>
                  已跳过：
                  {(result.steps?.existingShellsSync?.skipped || []).length
                    ? (result.steps.existingShellsSync.skipped || []).map((item) => `${item.shellId}（${skipReasonText(item.reason)}）`).join('、')
                    : '无'}
                </li>
                {(result.steps?.existingShellsSync?.failed || []).length ? (
                  <li>
                    刷新失败：
                    {(result.steps.existingShellsSync.failed || []).map((item) => `${item.shellId}（${item.error?.code || item.error?.message || '未知错误'}）`).join('、')}
                  </li>
                ) : null}
              </ul>
            ) : (
              <div className="muted">本次没有勾选刷新其它客户端；以后可在矩阵里逐个同步。</div>
            )}

            {result.ok ? (
              <>
                <div className="panel-subtitle">验收任务卡（新开一次会话后按卡自证）</div>
                {cardOpen ? (
                  <ActivationCardModal card={result.activationCard} onClose={() => setCardOpen(false)} />
                ) : (
                  <div className="consent-actions">
                    <button type="button" className="small-button" onClick={() => setCardOpen(true)}>查看验收任务卡</button>
                  </div>
                )}
              </>
            ) : null}

            <div className="onboard-foot">
              <span className="muted">
                {result.ok ? '现在还不算已验证：开新会话跑一遍验收卡，才计入已验证。' : '需要重试时可以先关闭本窗口，处理问题后再打开。'}
              </span>
              <div className="panel-tools">
                {!result.ok && result.rolledBack ? (
                  <button type="button" className="small-button" onClick={restart} disabled={busy}>重新开始</button>
                ) : null}
                <button type="button" className="small-button primary-small" onClick={onClose} disabled={busy}>完成</button>
              </div>
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}

/* ── 首次启动：一键初始化本地平台向导 ─────────────────────────────── */

const BOOTSTRAP_CODE_TEXT = {
  INVALID_REQUEST: ['请求信息不完整', '请检查必填项后重试。'],
  INVALID_PLATFORM_ID: ['本地平台标识不合法', '平台标识只能用小写字母、数字和连字符，且不能与保留目录冲突。'],
  INVALID_CLIENT_ID: ['客户端标识不合规', '只能用英文小写字母、数字和连字符，且不能与保留目录冲突。'],
  INVALID_DISPLAY_NAME: ['显示名称不合规', '请填写一个不超过 80 字的显示名称。'],
  INVALID_TARGET: ['入口安装位置不能使用', '目标路径不在该客户端允许的命名空间内，请换一个客户端或联系维护者。'],
  INVALID_SHADOW: ['旧冲突副本的位置不安全', '遮蔽路径必须位于该客户端自己的命名空间内，且不能落在敏感目录。'],
  TARGET_OVERLAP: ['入口位置与现有客户端冲突', '请取消该客户端，或先处理重叠的现有壳后再初始化。'],
  HOST_DESCRIPTOR_MISSING: ['现有客户端缺少宿主描述符', '工作区登记的某个可操作客户端缺少 hosts/<client>.json；请先修复现有登记，或选择清理缺失平台登记。'],
  CLIENT_MAP_INVALID: ['客户端映射文件不可用', '当前 config/client-map.json 无法解析或校验失败；可勾选清理缺失旧平台登记（会先备份）。'],
  HOSTS_INVALID: ['现有宿主描述符异常', '请先核对 tool/harness-adapters/hosts 下的描述符；本次不会写入半成品。'],
  MISSING_HARNESS_ADAPTER: ['工作区缺少 harness-adapters', '请先在「平台与接入」完成适配源落位，或确认当前工作区是完整的架构工作区。'],
  STARTER_SHELL_INVALID: ['内置标准壳校验失败', '安装包中的标准壳缺失或被改动；请重新安装/更新管理台后重试。'],
  PYTHON_NOT_FOUND: ['没有自动找到本机 Python', '请手动填写 Python 可执行文件路径（建议 3.10 及以上）。'],
  PYTHON_EXECUTABLE_INVALID: ['填写的 Python 路径不可用', '请确认路径指向真实存在的 python 可执行文件。'],
  RESET_MISSING_REQUIRED: ['需要先确认清理缺失的旧平台登记', '检测到旧平台没有对应配置；请勾选「备份并清理缺失的旧平台登记」后重试。'],
  SHADOWS_BLOCKING: ['存在需要退役的旧冲突影子', '请勾选「退役旧的冲突影子副本」后重试；清理前会自动整份备份。'],
  CONFIRMATION_REQUIRED: ['还没有确认', '请点击「确认并一键初始化」。'],
  PLAN_PAYLOAD_MISMATCH: ['预览已过期', '工作区或主目录在确认前发生了变化，请关闭后重新打开向导。'],
  BOOTSTRAP_VALIDATE_FAILED: ['初始化后自检未通过', '已自动回滚，工作区恢复到初始化前状态；请查看备份位置并按提示排查。'],
  BOOTSTRAP_STEP_FAILED: ['写入步骤失败', '已自动回滚，工作区恢复到初始化前状态。'],
  SMOKE_SELECT_FAILED: ['本地平台冒烟选版未通过', '已自动回滚；请确认工作区的 wf-runner / runtime-contracts / repo-lint 完整后重试。'],
  MISSING_INPUT: ['缺少必要输入', '请填写缺失的路径或选项后重试。'],
  PRELOAD_STALE: ['当前界面还不能初始化本地平台', '当前 preload 尚未暴露本地引导接口，请重新生成 preload 后再打开本向导。']
};

function explainBootstrapFailure(error) {
  const raw = typeof error === 'string' ? error : rawError(error);
  const match = /^([A-Z][A-Z0-9_]+):\s*(.*)$/.exec(raw);
  const explicitCode = error && typeof error === 'object' && typeof error.code === 'string' && /^[A-Z][A-Z0-9_]+$/.test(error.code)
    ? error.code
    : null;
  const code = explicitCode || (match ? match[1] : 'UNKNOWN');
  const detail = match ? match[2].trim() : raw;
  const text = BOOTSTRAP_CODE_TEXT[code];
  if (text) {
    const [title, fallbackCause] = text;
    return {
      code,
      title,
      cause: detail && detail !== title ? detail : fallbackCause,
      action: code === 'PLAN_PAYLOAD_MISMATCH' || code === 'PRELOAD_STALE'
        ? '重新打开向导即可刷新。'
        : (code === 'RESET_MISSING_REQUIRED' || code === 'SHADOWS_BLOCKING'
          ? '勾选对应选项后重新点击「确认并一键初始化」。'
          : '请按提示处理后再试；若已发生写入失败，会自动回滚并保留备份。'),
      raw: detail || raw
    };
  }
  return {
    code,
    title: '初始化没有成功',
    cause: detail || raw || '没有提供错误文本。',
    action: '请保留上面的原文，核对后重试。',
    raw
  };
}

function describeBootstrapMode(mode) {
  if (mode === 'empty') return '全新工作区：还没有 config/client-map.json，可直接生成轻量本地母平台。';
  if (mode === 'missing-platforms') return '检测到旧平台登记，但对应平台配置缺失；需要先清理旧登记才能保证校验一致。';
  if (mode === 'ready') return '工作区已有可用平台；仍可补充本地母平台并领取所选客户端的入口壳。';
  return '未知工作区状态。';
}

function describeEvidence(entry) {
  if (!entry || typeof entry !== 'object') return '';
  if (entry.kind === 'home') return `发现 ${entry.location}`;
  if (entry.kind === 'path') return `PATH 中可执行：${entry.location}`;
  if (entry.kind === 'workspace') return `工作区存在：${entry.location}`;
  return String(entry.location || entry.kind || '');
}

function BootstrapActivationCard({ card }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    const text = card.command || card.guidance || card.prompt || '';
    try {
      if (window.navigator?.clipboard?.writeText) await window.navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand?.('copy');
        ta.remove();
      }
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="doctor-drawer">
      <div className="row-between">
        <strong>验收任务卡 · {card.client}</strong>
        <button type="button" className="small-button" onClick={() => void copy()}>{copied ? '已复制' : '复制命令'}</button>
      </div>
      <div className="muted">
        平台 {card.platform} · 派发 {card.dispatch} · 状态 {card.activationStatus === 'verified' ? '已验证' : '未验证'}（verified={String(card.verified === true)}）· 入口 {card.kind}
      </div>
      {card.command ? <pre className="doctor-command">{card.command}</pre> : <div className="block-card warn">{card.guidance || '尚未生成可派发命令。'}</div>}
      <div className="muted">
        新开一次会话后执行该命令；执行前这只是待验收指引，不代表已激活。项目 {card.project?.id}（{card.project?.statePath}）。
      </div>
    </div>
  );
}

function LocalBootstrapWizard({ workspace, api, initialDetect, onClose, onApplied }) {
  const dialogRef = useRef(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [initError, setInitError] = useState(null);
  const [detectDoc, setDetectDoc] = useState(initialDetect || null);
  const [pythonExecutable, setPythonExecutable] = useState('');
  const [selectedClients, setSelectedClients] = useState([]);
  const [resetMissing, setResetMissing] = useState(false);
  const [retireShadows, setRetireShadows] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stepError, setStepError] = useState(null);
  const [plan, setPlan] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && !busy) {
        event.preventDefault();
        onClose?.();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [busy, onClose]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      if (!api?.detectLocalBootstrapState) {
        setInitError(explainBootstrapFailure({ code: 'PRELOAD_STALE', message: '当前 preload 尚未暴露 detectLocalBootstrapState' }));
        setLoading(false);
        return;
      }
      setLoading(true);
      setInitError(null);
      try {
        const doc = await api.detectLocalBootstrapState({ workspaceRoot: workspace });
        if (cancelled) return;
        setDetectDoc(doc);
        setPythonExecutable(doc?.python?.found ? (doc.python.executable || '') : '');
        const detected = Array.isArray(doc?.clients) ? doc.clients.filter((item) => item.detected).map((item) => item.id) : [];
        setSelectedClients(detected);
        setResetMissing(false);
        setRetireShadows(false);
        setPlan(null);
        setStepError(null);
        setLoading(false);
      } catch (err) {
        if (cancelled) return;
        setInitError(explainBootstrapFailure(err));
        setLoading(false);
      }
    };
    void load();
    return () => { cancelled = true; };
  }, [api, workspace, reloadKey]);

  const onDialogKeyDown = (event) => {
    if (event.key !== 'Tab') return;
    const rootEl = dialogRef.current;
    if (!rootEl) return;
    const focusables = [...rootEl.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [href], [tabindex]:not([tabindex="-1"])')];
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !rootEl.contains(active) || !focusables.includes(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !rootEl.contains(active) || !focusables.includes(active)) {
      event.preventDefault();
      first.focus();
    }
  };

  const toggleClient = (id) => {
    setStepError(null);
    setSelectedClients((old) => (old.includes(id) ? old.filter((item) => item !== id) : [...old, id]));
  };

  const blocks = Array.isArray(detectDoc?.blockingShadows) ? detectDoc.blockingShadows : [];
  const borrowed = blocks.filter((item) => item.borrowedClient);
  const missingPlatforms = Array.isArray(detectDoc?.missingPlatforms) ? detectDoc.missingPlatforms : [];
  const clients = Array.isArray(detectDoc?.clients) ? detectDoc.clients : [];
  const python = detectDoc?.python || { found: false };

  const restart = () => {
    setResult(null);
    setPlan(null);
    setStepError(null);
    setRetireShadows(false);
    setResetMissing(false);
    setReloadKey((value) => value + 1);
  };

  const runInitialize = async () => {
    if (busy) return;
    const pythonValue = pythonExecutable.trim();
    if (!pythonValue) {
      setStepError(explainBootstrapFailure({ code: 'PYTHON_NOT_FOUND', message: '请填写 Python 可执行文件路径' }));
      return;
    }
    setBusy(true);
    setStepError(null);
    try {
      const request = {
        workspaceRoot: workspace,
        platformId: 'local',
        displayName: 'Local Default',
        pythonExecutable: pythonValue,
        selectedClients,
        resetMissingPlatforms: resetMissing,
        retireBlockingShadows: retireShadows
      };
      const preview = await api.previewLocalBootstrap(request);
      setPlan(preview);
      if (preview?.blockedReason === 'RESET_MISSING_REQUIRED') {
        setStepError(explainBootstrapFailure({
          code: 'RESET_MISSING_REQUIRED',
          message: '检测到缺失的旧平台登记；请勾选「备份并清理缺失的旧平台登记」后重试。'
        }));
        return;
      }
      if (preview?.requiresRetireShadows && !retireShadows) {
        setStepError(explainBootstrapFailure({
          code: 'SHADOWS_BLOCKING',
          message: `检测到 ${preview.blockingShadows?.length || 0} 个旧冲突影子；请勾选退役后重试。`
        }));
        return;
      }
      const applied = await api.applyLocalBootstrap(preview, {
        confirmed: true,
        resetMissingPlatforms: resetMissing,
        retireBlockingShadows: retireShadows
      });
      setResult(applied);
      onApplied?.(applied);
    } catch (err) {
      setStepError(explainBootstrapFailure(err));
    } finally {
      setBusy(false);
    }
  };

  const stepItems = [
    ['platform', '写入本地平台配置与运行时目录'],
    ['clientMap', '写入客户端映射'],
    ['descriptors', '写入宿主描述符'],
    ['reseal', '重封 harness-adapters SHA256SUMS'],
    ['skills', '渲染入口技能'],
    ['validate', '运行 projector 自检'],
    ['bridge', '经环境桥应用本地壳'],
    ['smoke', 'kernel.py select 冒烟验证']
  ];

  return (
    <div
      className="onboard-overlay"
      role="presentation"
      onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose?.(); }}
    >
      <div
        className="onboard-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="首次启动一键初始化本地平台"
        tabIndex={-1}
        ref={dialogRef}
        onKeyDown={onDialogKeyDown}
      >
        <div className="onboard-head">
          <div>
            <h2 className="onboard-title">
              {result?.ok ? '本地平台已初始化' : (result ? '初始化没有完成' : '首次启动 · 一键初始化本地平台')}
            </h2>
            <div className="muted">
              {!result ? '自动找本机 Python → 生成 1 个轻量本地母平台 local（不强制 WSL / 软件绑定）→ 探测本机已装 AI 客户端（含 CodeBuddy）→ 勾选要用的，一键领好入口壳。' : null}
            </div>
          </div>
          <button type="button" className="small-button" onClick={onClose} disabled={busy} aria-label="关闭初始化向导">
            关闭
          </button>
        </div>

        {loading ? <div className="panel-loading" role="status">正在检测本机 Python、工作区与已装 AI 客户端…</div> : null}
        {initError ? <ErrorCard error={initError} /> : null}

        {!loading && !initError && !result ? (
          <>
            <div className="onboard-summary" aria-label="环境检测摘要">
              <div className="onboard-summary-item">
                <span>工作区状态</span>
                <strong>{describeBootstrapMode(detectDoc?.workspaceMode)}</strong>
              </div>
              <div className="onboard-summary-item">
                <span>内置标准壳</span>
                <strong>{detectDoc?.starter?.ok ? `完整（${detectDoc.starter.files} 个文件，含 hosts/local.json）` : '校验失败'}</strong>
              </div>
              <div className="onboard-summary-item">
                <span>已登记的平台</span>
                <strong>{detectDoc?.declaredPlatforms?.length ? detectDoc.declaredPlatforms.join('、') : '无'}</strong>
              </div>
              <div className="onboard-summary-item">
                <span>可用 / 缺失配置</span>
                <strong>{(detectDoc?.usablePlatforms || []).join('、') || '无'} / {missingPlatforms.join('、') || '无'}</strong>
              </div>
            </div>

            {detectDoc?.workspaceMode === 'missing-platforms' ? (
              <div className="block-card warn">
                <strong>检测到 {missingPlatforms.length} 个缺失配置的旧平台登记：{missingPlatforms.join('、')}</strong>
                <div className="consent-note">为了让自检通过并只保留本机可用的 local，需要先备份再清理这些旧登记（含其 hosts 描述符）。</div>
              </div>
            ) : null}

            <section className="onboard-section" aria-label="本机 Python">
              <label className="onboard-field">
                <span>1. 本机 Python（自动探测，建议 3.10+，不依赖 WSL）</span>
                <input
                  type="text"
                  value={pythonExecutable}
                  onChange={(event) => setPythonExecutable(event.target.value)}
                  placeholder="例如 C:/Python312/python.exe 或 ~/.venv/Scripts/python.exe"
                  disabled={busy}
                  spellCheck="false"
                />
                <span className="muted">
                  {python.found
                    ? `已找到 Python ${python.versionString || ''}${python.preferred ? '（推荐版本）' : (python.supported ? '（可用，建议升级到 3.10+）' : '（版本低于最低要求 3.9，请手动改成可用路径）')}；路径可手动修改。`
                    : `没有自动找到 Python：${python.reason || '请手动填写可执行文件路径'}。`}
                </span>
              </label>
            </section>

            <section className="onboard-section" aria-label="选择要领取入口壳的 AI 客户端">
              <div className="onboard-label">2. 勾选要用的 AI 客户端（检测到即预选）</div>
              <div className="onboard-client-grid">
                {clients.map((client) => {
                  const checked = selectedClients.includes(client.id);
                  const evidence = Array.isArray(client.evidence) ? client.evidence.map(describeEvidence).filter(Boolean).join('；') : '';
                  return (
                    <label key={client.id} className={checked ? 'onboard-client-check selected' : 'onboard-client-check'}>
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={busy}
                        onChange={() => toggleClient(client.id)}
                      />
                      <span className="onboard-client-body">
                        <span className="onboard-client-title">
                          <strong>{client.displayName}</strong>
                          <code>{client.id}</code>
                          {client.detected ? <span className="pill good">已检测到</span> : <span className="pill neutral">未检测到</span>}
                        </span>
                        <span className="muted">入口技能装到工作区 {client.targetPath}</span>
                        {evidence ? <span className="muted">线索：{evidence}</span> : null}
                      </span>
                    </label>
                  );
                })}
              </div>
              <div className="consent-note">所有线索都只显示 <code>~/</code> 相对位置，不会显示你的主目录绝对路径；勾选的客户端会作为本地平台 local 的委托壳领取入口技能。</div>
            </section>

            {borrowed.length > 0 ? (
              <div className="onboard-borrowed">
                <strong>发现带借用标记的旧影子副本</strong>
                {borrowed.map((item) => (
                  <div key={`${item.clientId}:${item.path}`}>
                    <code>{item.displayPath}</code> 带有 <span className="pill warn">[client:{item.borrowedClient}]</span> 标记，看起来是 {item.borrowedClient} 之前留下的。
                  </div>
                ))}
              </div>
            ) : null}

            <div className="onboard-checks">
              {detectDoc?.workspaceMode === 'missing-platforms' ? (
                <label className="risk-toggle onboard-check">
                  <input
                    type="checkbox"
                    checked={resetMissing}
                    disabled={busy}
                    onChange={(event) => setResetMissing(event.target.checked)}
                  />
                  <span>
                    <strong>备份并清理缺失的旧平台登记（只保留本机 local）</strong>
                    <span className="muted">
                      将先把 config/client-map.json、SHA256SUMS 与 hosts 描述符备份到 inbox/backup/bootstrap/，再移除 {missingPlatforms.join('、') || '缺失平台'} 的旧登记与宿主描述符；默认不勾选。
                    </span>
                  </span>
                </label>
              ) : null}
              <label className="risk-toggle onboard-check">
                <input
                  type="checkbox"
                  checked={retireShadows}
                  disabled={busy || blocks.length === 0}
                  onChange={(event) => setRetireShadows(event.target.checked)}
                />
                <span>
                  <strong>退役旧的冲突影子副本（先整份备份，默认不清理）</strong>
                  <span className="muted">
                    {blocks.length > 0
                      ? `检测到 ${blocks.length} 个用户目录下的旧影子：${blocks.map((item) => item.displayPath).join('、')}。只有勾选后才清理。`
                      : '没有检测到需要退役的用户目录影子副本。'}
                  </span>
                </span>
              </label>
            </div>

            {blocks.length > 0 && !retireShadows ? (
              <div className="block-card warn">
                <strong>旧影子会遮挡新入口技能</strong>
                <div className="consent-note">不勾选退役就执行初始化，会被环境桥安全策略拒绝（并自动回滚）。请勾选上面的退役选项，或先手动清理旧副本。</div>
              </div>
            ) : null}

            <div className="block-card">
              <strong>初始化后仍标记为「未验证」</strong>
              <div className="consent-note">本地平台与所选客户端会登记为 active，但 activation.status 始终是 unverified；需新开会话按验收卡自证后才算已验证。</div>
            </div>

            {plan?.filesToWrite?.length ? (
              <details className="doctor-details onboard-advanced">
                <summary>最近一次预览摘要（尚未写入）</summary>
                <div className="muted">将写入 {plan.filesToWrite.length} 个文件；归档旧宿主描述符：{plan.removeHostFiles?.join('、') || '无'}；阻塞影子 {plan.blockingShadows?.length || 0} 个。</div>
              </details>
            ) : null}

            {stepError ? <ErrorCard error={stepError} /> : null}

            <div className="onboard-foot">
              <span className="muted">确认后会先备份再写入，任何一步失败都会自动回滚全部改动（保留备份目录）。</span>
              <div className="panel-tools">
                <button type="button" className="small-button" onClick={onClose} disabled={busy}>取消</button>
                <button
                  type="button"
                  className="small-button primary-small"
                  onClick={() => void runInitialize()}
                  disabled={busy || !pythonExecutable.trim()}
                >
                  {busy ? '正在初始化…' : '确认并一键初始化'}
                </button>
              </div>
            </div>
          </>
        ) : null}

        {!loading && !initError && result ? (
          <>
            {result.ok ? (
              <div className="block-card">
                <strong>初始化完成 · 本地平台 {result.platformId}（{result.displayName}）</strong>
                <div className="consent-note">已领取客户端壳：{(result.clientsClaimed || []).join('、')}；Python：{result.pythonExecutable}。</div>
                <div className="consent-note">写入前原件已备份到 <code>{result.backupDir}</code>，需要时可从这里还原。</div>
                <div className="consent-note">
                  kernel.py select 验证：{(result.smokeSelect?.accepted === true)
                    ? `accepted=true · agent=${result.smokeSelect.agent} · closure=${result.smokeSelect.closureCount} · singleSource=${String(result.smokeSelect.singleSource)}`
                    : '未通过'}
                </div>
              </div>
            ) : (
              <>
                <ErrorCard error={explainBootstrapFailure(result.error || { code: 'BOOTSTRAP_STEP_FAILED', message: '初始化未完成' })} />
                {result.rolledBack ? (
                  <div className="block-card">
                    <strong>已自动回滚到初始化前状态</strong>
                    <div className="consent-note">没有留下半成品；原件备份在 <code>{result.backupDir}</code>。处理上面的问题后可以重新尝试。</div>
                  </div>
                ) : result.writePerformed ? (
                  <div className="block-card warn">
                    <strong>已有部分内容写入，但初始化未全部完成</strong>
                    <div className="consent-note">原件备份在 <code>{result.backupDir}</code>；请核对下方步骤，再决定重试或手动还原。</div>
                  </div>
                ) : null}
              </>
            )}

            <div className="panel-subtitle">每一步的结果</div>
            <ul className="onboard-result-list">
              {stepItems.map(([key, label]) => {
                const item = result.steps?.[key] || {};
                const detail = item.error?.message || item.error?.code || '';
                return (
                  <li key={key}>
                    {item.ok ? <span className="pill good">完成</span> : <span className="pill bad">未完成</span>} {label}
                    {detail ? <span className="muted"> — {detail}</span> : null}
                  </li>
                );
              })}
            </ul>

            {result.ok ? (
              <>
                {result.retiredShadows?.length ? (
                  <div className="block-card">
                    <strong>已备份并退役的影子副本</strong>
                    <div className="consent-note">{result.retiredShadows.join('、')}</div>
                  </div>
                ) : null}
                <div className="panel-subtitle">验收任务卡（可复制命令，新开会话后按卡自证）</div>
                {(result.activationCards || []).map((card) => (
                  <BootstrapActivationCard key={`${card.client}:${card.platform}`} card={card} />
                ))}
              </>
            ) : null}

            <div className="onboard-foot">
              <span className="muted">
                {result.ok ? '现在还不算已验证：请新开会话执行上方验收卡，产生本端 run 证据后再标记 verified。' : '需要重试时可重新检测工作区，或先关闭窗口排查。'}
              </span>
              <div className="panel-tools">
                {!result.ok ? (
                  <button type="button" className="small-button" onClick={restart} disabled={busy}>重新尝试</button>
                ) : null}
                <button type="button" className="small-button primary-small" onClick={onClose} disabled={busy}>完成</button>
              </div>
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}

export function MultiEndMatrixPanel({ api, workspace, setMessage, setView, reportInspectorSelection }) {
  const [data, setData] = useState(null);
  const [phase, setPhase] = useState('idle');
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState('all');
  const [selectedClient, setSelectedClient] = useState(null);
  const [cardRow, setCardRow] = useState(null);
  const [syncRow, setSyncRow] = useState(null);
  const [syncFlags, setSyncFlags] = useState({});
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);
  const [showBatch, setShowBatch] = useState(false);
  const [batchResult, setBatchResult] = useState(null);
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const [bootstrapState, setBootstrapState] = useState(null);
  const [bootstrapError, setBootstrapError] = useState(null);
  const [bootstrapDismissed, setBootstrapDismissed] = useState(false);
  const [bootstrapOpen, setBootstrapOpen] = useState(false);
  const bootstrapSeqRef = useRef(0);
  const seqRef = useRef(0);
  // setMessage is wrapped by a per-render guard in the workspace shell; keep the latest
  // callback in a ref so `load` stays stable and the auto-load effect only fires per workspace.
  const setMessageRef = useRef(setMessage);
  setMessageRef.current = setMessage;

  const loadBootstrap = useCallback(async () => {
    if (!workspace || !api?.detectLocalBootstrapState) {
      setBootstrapState(null);
      setBootstrapError(null);
      return;
    }
    const seq = ++bootstrapSeqRef.current;
    try {
      const doc = await api.detectLocalBootstrapState({ workspaceRoot: workspace });
      if (seq !== bootstrapSeqRef.current) return;
      setBootstrapState(doc);
      setBootstrapError(null);
    } catch (err) {
      if (seq !== bootstrapSeqRef.current) return;
      setBootstrapState(null);
      setBootstrapError(explainBootstrapFailure(err));
    }
  }, [api, workspace]);

  const load = useCallback(async ({ quietMessage = false, afterMessage = null } = {}) => {
    if (!workspace || !api?.diagnoseMultiEnd) {
      setData(null);
      setPhase(workspace ? 'error' : 'idle');
      if (workspace && !api?.diagnoseMultiEnd) setError('当前 preload 尚未暴露 diagnoseMultiEnd（请重新生成 preload）');
      return;
    }
    const seq = ++seqRef.current;
    setPhase('loading');
    setError(null);
    try {
      const report = await api.diagnoseMultiEnd({ workspaceRoot: workspace });
      if (seq !== seqRef.current) return;
      setData(report);
      setPhase('ready');
      if (afterMessage) setMessageRef.current?.(afterMessage);
      else if (!quietMessage) setMessageRef.current?.('多端快速体检完成 · 未写入任何文件');
    } catch (err) {
      if (seq !== seqRef.current) return;
      const translated = translateSyncFailure(err);
      setError(translated);
      setPhase('error');
      setData((old) => old || null);
    }
  }, [api, workspace]);

  useEffect(() => {
    setSelectedClient(null);
    setCardRow(null);
    setSyncRow(null);
    setActionError(null);
    setActionMessage(null);
    setBatchResult(null);
    setOnboardingOpen(false);
    setBootstrapState(null);
    setBootstrapError(null);
    setBootstrapDismissed(false);
    setBootstrapOpen(false);
    void load();
    void loadBootstrap();
    return () => { seqRef.current += 1; bootstrapSeqRef.current += 1; };
  }, [workspace, load, loadBootstrap]);

  const reportSelection = (clientId, cellKey) => {
    setSelectedClient(clientId);
    const row = (data?.clients || []).find((item) => item.client === clientId);
    if (!row) return;
    reportInspectorSelection?.({
      kind: 'client-doctor',
      client: clientId,
      cell: cellKey || null,
      doctor: data,
      activationCard: row.activationCard || null
    });
  };

  const filtered = useMemo(() => {
    const rows = data?.clients || [];
    if (filter === 'attention') {
      return rows.filter((row) => CHECK_COLUMNS.some((column) => ['warn', 'fail'].includes(row.cells?.[column.key]?.state)));
    }
    if (filter === 'active') return rows.filter((row) => row.status === 'active');
    return rows;
  }, [data, filter]);

  const summary = data?.summary || {};
  const kpis = [
    { label: '平台', value: summary.totalPlatforms ?? 0 },
    { label: '客户端', value: summary.totalClients ?? 0 },
    { label: '一致', value: summary.inSyncCount ?? 0, tone: 'good' },
    { label: '待更新', value: summary.staleCount ?? 0, tone: 'warn' },
    { label: '影子告警', value: summary.shadowWarningCount ?? 0, tone: 'warn' },
    ...((summary.probeFailCount ?? 0) > 0 ? [{ label: '探针失败', value: summary.probeFailCount, tone: 'warn' }] : []),
    { label: '篡改阻断', value: summary.tamperCount ?? 0, tone: 'bad' }
  ];

  const openSync = (row) => {
    setSyncRow(row);
    setSyncFlags({ overwriteTamper: false, retireShadows: false });
    setActionError(null);
    setActionMessage(null);
  };

  const runApply = async (row, consent = {}) => {
    if (!row || busy) return { ok: false, stopped: true };
    setBusy(true);
    setActionError(null);
    try {
      const snapshot = await api.readHarnessSync({ workspaceRoot: workspace });
      const plan = snapshot?.plans?.[row.client] ?? null;
      if (!plan) {
        setActionMessage(`${row.client} 当前没有待应用的差异计划（可能已经 in-sync）。`);
        return { ok: true, skipped: true };
      }
      const input = {
        workspaceRoot: workspace,
        shellId: row.client,
        action: 'apply',
        sourceSha256: plan.to?.sourceSha256,
        rendererSha256: plan.to?.rendererSha256
      };
      if (consent.overwriteTamper === true) input.overwriteTamper = true;
      if (consent.retireShadows === true) input.retireShadows = true;
      const response = await api.applyHarnessSync(input, plan);
      if (!response?.ok) {
        const failure = response?.machine?.error?.code || response?.error?.code || 'HARNESS_RESPONSE_INVALID';
        throw Error(`${failure}: ${response?.machine?.error?.message || response?.humanSummary || 'apply 被拒绝'}`);
      }
      setActionMessage(`已应用 ${row.client} 同步；正在重新体检…`);
      return { ok: true };
    } catch (err) {
      const translated = translateSyncFailure(err);
      setActionError(translated);
      return { ok: false, error: translated };
    } finally {
      setBusy(false);
    }
  };

  const confirmSingleSync = async () => {
    const row = syncRow;
    if (!row || busy) return;
    const required = [];
    if (row.riskFlags?.overwriteTamper) required.push('overwrite-tamper');
    if (row.riskFlags?.retireShadows) required.push('retire-shadows');
    if (row.riskFlags?.overwriteTamper && !syncFlags.overwriteTamper) return;
    if (row.riskFlags?.retireShadows && !syncFlags.retireShadows) return;
    const approved = await api.confirm?.(
      `确认对 ${row.client} 应用适配源同步？${required.length ? `\n将带显式标记：${required.join('、')}（仅本次授权）` : '\n仅写入该客户端权威落点。'}`
    );
    if (!approved) return;
    const result = await runApply(row, syncFlags);
    if (result.ok) {
      setSyncRow(null);
      await load({
        quietMessage: true,
        afterMessage: result.skipped ? null : `已应用 ${row.client} 同步并重新完成快速体检（未写入其它文件）`
      });
    } else {
      await load({ quietMessage: true });
    }
  };

  const runBatchAutoFix = async () => {
    const plan = data?.batchPlan;
    const clients = plan?.autoFixable || [];
    if (clients.length === 0 || busy) return;
    const approved = await api.confirm?.(`将按顺序自动同步以下壳：${clients.join('、')}。每个壳都会重新读取只读计划；遇到风险标记或错误立即停止。`);
    if (!approved) return;
    setBusy(true);
    setActionError(null);
    setBatchResult({ applied: [], skipped: [], stoppedAt: null });
    let applied = [];
    let skipped = [];
    let failure = null;
    let currentClient = null;
    try {
      for (const clientId of clients) {
        currentClient = clientId;
        const snapshot = await api.readHarnessSync({ workspaceRoot: workspace });
        const shellPlan = snapshot?.plans?.[clientId] ?? null;
        if (!shellPlan) {
          skipped.push(clientId);
          setBatchResult({ applied: [...applied], skipped: [...skipped], stoppedAt: null });
          continue;
        }
        const risk = shellPlan.riskFlags || {};
        const flags = [];
        if (risk.overwriteTamper === true || risk['overwrite-tamper'] === true) flags.push('overwrite-tamper');
        if (risk.retireShadows === true || risk['retire-shadows'] === true) flags.push('retire-shadows');
        if (flags.length > 0) {
          failure = { code: 'VERSION_CONFLICT', title: `检测到风险标记，已停止：${clientId}`, cause: `只读计划带 ${flags.join('、')}，需人工批准。`, action: '在行内点击同步壳并显式勾选风险项后重试。', raw: flags.join(',') };
          setBatchResult({ applied: [...applied], skipped: [...skipped], stoppedAt: clientId });
          break;
        }
        const response = await api.applyHarnessSync({
          workspaceRoot: workspace,
          shellId: clientId,
          action: 'apply',
          sourceSha256: shellPlan.to?.sourceSha256,
          rendererSha256: shellPlan.to?.rendererSha256
        }, shellPlan);
        if (!response?.ok) {
          const code = response?.machine?.error?.code || response?.error?.code || 'HARNESS_RESPONSE_INVALID';
          throw Error(`${code}: ${response?.machine?.error?.message || response?.humanSummary || 'apply 被拒绝'}`);
        }
        applied.push(clientId);
        setBatchResult({ applied: [...applied], skipped: [...skipped], stoppedAt: null });
      }
    } catch (err) {
      failure = translateSyncFailure(err);
      setBatchResult({ applied: [...applied], skipped: [...skipped], stoppedAt: currentClient });
    } finally {
      setBusy(false);
      const parts = [];
      if (applied.length) parts.push(`已同步：${applied.join('、')}`);
      if (skipped.length) parts.push(`已一致跳过：${skipped.join('、')}`);
      const summaryMessage = parts.length ? `批量同步完成：${parts.join('；')}` : '没有需要同步的壳。';
      setActionMessage(summaryMessage);
      if (failure) setActionError(failure);
      await load({ quietMessage: true, afterMessage: parts.length ? summaryMessage : null });
    }
  };

  if (!workspace) {
    return (
      <section className="panel doctor-panel" aria-label="多端就绪矩阵">
        <div className="panel-title"><span>多端就绪矩阵与同步</span></div>
        <EmptyState compact title="尚未选择工作区" text="选择工作区后生成按客户端分行的多端就绪矩阵。" />
      </section>
    );
  }

  const batch = data?.batchPlan || { ready: [], autoFixable: [], needsApproval: [], manualOnly: [], counts: {} };

  return (
    <section className="panel doctor-panel" aria-label="多端就绪矩阵">
      <div className="panel-title">
        <span>多端就绪矩阵与同步</span>
        <div className="panel-tools">
          <button type="button" className="small-button primary-small" disabled={phase === 'loading' || busy} onClick={() => void load()}>
            {phase === 'loading' ? '体检中…' : '一键快速体检'}
          </button>
          <button
            type="button"
            className="small-button primary-small"
            disabled={busy}
            onClick={() => setOnboardingOpen(true)}
          >
            ＋ 接入新客户端
          </button>
          <button
            type="button"
            className="small-button"
            disabled={busy}
            onClick={() => setBootstrapOpen(true)}
            title="自动探测本机 Python 与已装 AI 客户端，一键生成轻量本地母平台并领取入口壳"
          >
            初始化本地平台
          </button>
          <button type="button" className="small-button" disabled={!data || busy} onClick={() => setShowBatch((old) => !old)}>
            {showBatch ? '收起批量预览' : '批量预览升级'}
          </button>
        </div>
      </div>

      {bootstrapState && bootstrapState.workspaceMode !== 'ready' && !bootstrapDismissed ? (
        <div className="bootstrap-banner" role="region" aria-label="首次启动初始化本地平台">
          <div className="bootstrap-banner-copy">
            <strong>检测到新工作区，还没有可用本地母平台</strong>
            <span className="muted">
              {bootstrapState.workspaceMode === 'missing-platforms'
                ? `旧平台登记（${(bootstrapState.missingPlatforms || []).join('、') || '—'}）缺少对应配置。`
                : '还没有 config/client-map.json。'}
              {' '}一键初始化本地平台并批量领壳：自动找本机 Python → 生成轻量 local 平台 → 探测已装 AI 客户端（含 CodeBuddy）→ 勾选后一键领好入口壳。
            </span>
          </div>
          <div className="panel-tools">
            <button type="button" className="small-button primary-small" disabled={busy} onClick={() => setBootstrapOpen(true)}>
              立即初始化
            </button>
            <button type="button" className="small-button" disabled={busy} onClick={() => setBootstrapDismissed(true)}>
              稍后
            </button>
          </div>
        </div>
      ) : null}
      {bootstrapError ? <ErrorCard error={bootstrapError} /> : null}

      {phase === 'loading' && !data ? <div className="panel-loading" role="status">正在体检多端就绪状态（不执行全量哈希）…</div> : null}
      {phase === 'error' && !data ? <ErrorCard error={error} /> : null}

      {data ? (
        <>
          <div className="doctor-kpis" role="group" aria-label="体检摘要">
            {kpis.map((item) => (
              <div className={item.tone ? `doctor-kpi pill ${item.tone}` : 'doctor-kpi pill neutral'} key={item.label}>
                <strong>{item.value}</strong> {item.label}
              </div>
            ))}
            <span className="muted">快速体检={data.fast ? '是' : '否'} · 生成于 {data.generatedAt}</span>
          </div>
          {error ? <ErrorCard error={error} /> : null}
          {actionError ? <ErrorCard error={actionError} /> : null}
          {actionMessage ? <p className="pill good" role="status">{actionMessage}</p> : null}

          <div className="panel-tools doctor-filters">
            <label className="muted" htmlFor="doctor-filter">筛选</label>
            <select id="doctor-filter" value={filter} onChange={(event) => setFilter(event.target.value)} aria-label="筛选客户端">
              <option value="all">全部</option>
              <option value="attention">需处理</option>
              <option value="active">仅活跃</option>
            </select>
            <span className="muted">点选行或单元格查看右侧检查器详情；单元格状态：✓ 通过 / ! 告警 / ✕ 失败 / ? 未验证 / — 不适用</span>
          </div>

          {filtered.length === 0 ? (
            <EmptyState compact title="没有符合条件的客户端" text="切换筛选条件，或重新运行一键快速体检。" />
          ) : (
            <ReadinessTable
              rows={filtered}
              selected={selectedClient}
              onSelect={reportSelection}
              onActivate={(row) => setCardRow(row)}
              onSync={(row) => openSync(row)}
              onJump={() => { setView?.('platform'); setMessage?.('已切换到平台与接入视图；请查看「适配源同步」面板。'); }}
              busy={busy}
            />
          )}

          <div className="doctor-row-actions doctor-actions-bar">
            {selectedClient ? (() => {
              const row = (data.clients || []).find((item) => item.client === selectedClient);
              if (!row) return null;
              return (
                <>
                  <span className="muted">已选 {row.client}（{row.shellState}）</span>
                  <button type="button" className="small-button primary-small" disabled={busy || row.dispatch === 'cli' || row.shellState === 'unverified'} onClick={() => openSync(row)}>
                    同步壳
                  </button>
                  <button type="button" className="small-button" onClick={() => setCardRow(row)}>验收任务卡</button>
                  <button
                    type="button"
                    className="small-button"
                    onClick={() => { setView?.('platform'); setMessage?.('已切换到平台与接入视图；请查看「适配源同步」面板。'); }}
                  >
                    跳转适配同步
                  </button>
                </>
              );
            })() : <span className="muted">选择一行后可执行同步壳 / 验收任务卡 / 跳转适配同步。</span>}
          </div>

          {syncRow ? (
            <div className="doctor-drawer" role="dialog" aria-modal="false" aria-label="同步壳确认">
              <div className="row-between">
                <strong>同步壳 · {syncRow.client}</strong>
                <button type="button" className="small-button" disabled={busy} onClick={() => setSyncRow(null)}>取消</button>
              </div>
              <div className="muted">
                将调用既有 readHarnessSync 生成只读计划，再经确认调用 applyHarnessSync。当前壳状态：{syncRow.shellState}。
              </div>
              {syncRow.riskFlags?.overwriteTamper ? (
                <label className="risk-toggle">
                  <input type="checkbox" checked={syncFlags.overwriteTamper === true} disabled={busy} onChange={(e) => setSyncFlags((old) => ({ ...old, overwriteTamper: e.target.checked }))} />
                  <span><strong>覆盖本地篡改 --overwrite-tamper</strong>（仅本次授权）</span>
                </label>
              ) : null}
              {syncRow.riskFlags?.retireShadows ? (
                <label className="risk-toggle">
                  <input type="checkbox" checked={syncFlags.retireShadows === true} disabled={busy} onChange={(e) => setSyncFlags((old) => ({ ...old, retireShadows: e.target.checked }))} />
                  <span><strong>同时退役影子副本 --retire-shadows</strong>（仅本次授权）</span>
                </label>
              ) : null}
              <div className="consent-actions">
                <button
                  type="button"
                  className="small-button primary-small"
                  disabled={busy || (syncRow.riskFlags?.overwriteTamper && !syncFlags.overwriteTamper) || (syncRow.riskFlags?.retireShadows && !syncFlags.retireShadows)}
                  onClick={() => void confirmSingleSync()}
                >
                  {busy ? '应用中…' : '确认并应用同步'}
                </button>
              </div>
            </div>
          ) : null}

          {showBatch ? (
            <div className="doctor-drawer" role="region" aria-label="批量同步预览">
              <div className="row-between">
                <strong>批量预览升级（基于当前只读体检）</strong>
                <button type="button" className="small-button primary-small" disabled={busy || (batch.autoFixable || []).length === 0} onClick={() => void runBatchAutoFix()}>
                  {busy ? '同步中…' : `按序同步可自动修复（${(batch.autoFixable || []).length}）`}
                </button>
              </div>
              <div className="doctor-batch-grid">
                <div>
                  <div className="panel-subtitle">已一致 ready（{(batch.ready || []).length}）</div>
                  <div className="muted">{(batch.ready || []).join('、') || '无'}</div>
                </div>
                <div>
                  <div className="panel-subtitle">可自动修复 autoFixable（{(batch.autoFixable || []).length}）</div>
                  <div className="muted">{(batch.autoFixable || []).join('、') || '无'}</div>
                </div>
                <div>
                  <div className="panel-subtitle">需审批 needsApproval（{(batch.needsApproval || []).length}）</div>
                  {(batch.needsApproval || []).length === 0 ? <div className="muted">无</div> : (
                    <ul className="doctor-notes">
                      {batch.needsApproval.map((item) => (
                        <li key={item.client}>{item.client}：{item.reasons.join('、')}（状态 {item.shellState}）</li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <div className="panel-subtitle">只能手动 manualOnly（{(batch.manualOnly || []).length}）</div>
                  {(batch.manualOnly || []).length === 0 ? <div className="muted">无</div> : (
                    <ul className="doctor-notes">
                      {batch.manualOnly.map((item) => <li key={item.client}>{item.client}：{item.reason}</li>)}
                    </ul>
                  )}
                </div>
              </div>
              {batchResult ? (
                <div className="muted" role="status">
                  已应用：{batchResult.applied.join('、') || '无'}
                  {batchResult.skipped?.length ? ` · 已一致跳过：${batchResult.skipped.join('、')}` : ''}
                  {batchResult.stoppedAt ? ` · 停止于 ${batchResult.stoppedAt}` : ''}
                </div>
              ) : null}
              <div className="consent-note">串行执行：每个壳重新读取只读计划；遇风险标记或首个错误立即停止并显示翻译后的错误卡。</div>
            </div>
          ) : null}

          {data.translatedIssues?.length ? (
            <details className="doctor-details">
              <summary>翻译后的体检问题（{data.translatedIssues.length}）</summary>
              <div className="doctor-error-list">
                {data.translatedIssues.map((issue, index) => (
                  <div className="block-card bad" key={`${issue.code}:${issue.source || index}`}>
                    <strong>{issue.code} · {issue.title}</strong>
                    <div className="consent-note">来源：{issue.source || '体检'} · 原因：{issue.cause}</div>
                    <div className="consent-note">建议：{(issue.actions || []).map((action) => action.label).join('；') || '见检查器'}</div>
                  </div>
                ))}
              </div>
            </details>
          ) : null}
        </>
      ) : null}

      {cardRow ? <ActivationCardModal card={cardRow.activationCard} onClose={() => setCardRow(null)} /> : null}

      {onboardingOpen ? (
        <ClientOnboardingWizard
          workspace={workspace}
          api={api}
          onClose={() => setOnboardingOpen(false)}
          onApplied={(result) => {
            void load({
              quietMessage: true,
              afterMessage: result?.ok
                ? `${result.displayName || result.clientId} 已接入并重新完成快速体检`
                : null
            });
          }}
        />
      ) : null}

      {bootstrapOpen ? (
        <LocalBootstrapWizard
          workspace={workspace}
          api={api}
          initialDetect={bootstrapState}
          onClose={() => setBootstrapOpen(false)}
          onApplied={(result) => {
            void loadBootstrap();
            if (result?.ok) setBootstrapDismissed(true);
            void load({
              quietMessage: true,
              afterMessage: result?.ok
                ? `本地平台 ${result.platformId} 已初始化（客户端 ${result.selectedClientIds?.join('、') || 'local'}），并重新完成快速体检`
                : null
            });
          }}
        />
      ) : null}
    </section>
  );
}
