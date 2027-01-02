// Multi-end readiness doctor + activation card + batch harness plan.
// Pure Node: no Electron imports, Windows-safe (shell: false, explicit timeout),
// and never reads another platform's runtime/ bytes. Fast mode inspects metadata
// only and never claims a fresh full-hash verification.
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { delimiter, isAbsolute, join, resolve } from 'node:path';
import { loadClientMap } from '../../core/client-map.mjs';

function isWindowsStorePath(value) {
  return /(^|\/)microsoft\/windowsapps(\/|$)/i.test(String(value || '').replace(/\\/g, '/'));
}

function pythonChildEnv(workspaceRoot) {
  const env = { ...process.env, AI_ROOT: workspaceRoot, PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1' };
  if (process.platform === 'win32') {
    for (const key of Object.keys(env)) {
      if (key.toUpperCase() === 'PATH' && typeof env[key] === 'string') {
        env[key] = env[key].split(delimiter).filter((entry) => entry && !isWindowsStorePath(entry)).join(delimiter);
      }
    }
  }
  return env;
}

const CELL_KEYS = [
  'clientPresent',
  'shellInSync',
  'noShadow',
  'envHealthy',
  'policyReady',
  'mcpReachable',
  'activationVerified'
];

const PROJECT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

function cell(state, label, detail, remediation, actionKind, extra = {}) {
  return { state, label, detail, remediation, actionKind, ...extra };
}

function readJson(file) {
  if (!existsSync(file)) return { exists: false, ok: false, value: null, error: 'missing' };
  try {
    const text = readFileSync(file, 'utf8').replace(/^\uFEFF/, '');
    return { exists: true, ok: true, value: JSON.parse(text), error: null };
  } catch (error) {
    return { exists: true, ok: false, value: null, error: String(error?.message || error) };
  }
}

/* ── Error translation ─────────────────────────────────────────── */

function rawOf(input) {
  if (input instanceof Error) return String(input.message || input);
  if (input && typeof input === 'object') {
    if (typeof input.message === 'string' && input.message) return input.message;
    if (typeof input.code === 'string' && input.code) return input.code;
  }
  return String(input ?? '');
}

export function translateMultiEndError(codeOrMessage) {
  const raw = rawOf(codeOrMessage);

  if (/tmp\/4\.0\.0-kernel|(^|[^A-Za-z])DENIED([^A-Za-z]|$)/i.test(raw)) {
    return {
      code: 'DENIED',
      title: '访问被拒绝（DENIED / tmp/4.0.0-kernel）',
      severity: 'error',
      cause: '子进程对临时内核目录 tmp/4.0.0-kernel 或目标路径没有读写权限，或被系统策略拒绝。',
      impact: '脚本阶段、交接包准备或探针无法启动，本轮不会产生有效证据。',
      actions: [
        { label: '核对目录权限', kind: 'manual', detail: '确认当前用户可读写属主端的 runtime 临时目录，且没有安全软件锁定该目录。' },
        { label: '重跑最小探针', kind: 'command', detail: '在仓库根重试 projector validate，确认 DENIED 是否仍出现并保留原始错误码。' }
      ],
      raw
    };
  }
  if (/WinError\s*5\b|wsl\.exe/i.test(raw)) {
    return {
      code: 'WINERROR_5',
      title: 'Windows 权限不足或被策略拒绝（WinError 5 / wsl.exe）',
      severity: 'error',
      cause: '子进程创建或调用 wsl.exe / 受保护可执行文件时被 Windows 拒绝访问（WinError 5）。',
      impact: '依赖 WSL 或系统解释器的阶段无法执行；不能把未执行写成通过。',
      actions: [
        { label: '改用原生后端或放行 wsl.exe', kind: 'manual', detail: '核对平台 bridge 的 executionBackend 与宿主安全策略；不要假设沙箱允许 wsl.exe。' },
        { label: '保留失败原文', kind: 'manual', detail: '记录完整 WinError 5 文本与调用位置，交给平台管理员处理，不静默重试。' }
      ],
      raw
    };
  }
  if (/HASH_MISMATCH|Script environment content changed/i.test(raw)) {
    return {
      code: 'HASH_MISMATCH',
      title: '脚本环境内容哈希不一致（HASH_MISMATCH）',
      severity: 'error',
      cause: '安装的脚本环境内容与登记哈希不同（Script environment content changed），可能被本地改动或存在旧版本残留。',
      impact: '门禁会拒绝派发，防止在不一致的环境上生成证据。',
      actions: [
        { label: '运行适配源同步预览', kind: 'auto', detail: '读取当前预览确认差异；若为 stale-upstream，在用户明确批准后应用 upgrade-apply。' },
        { label: '本地改动须单独授权', kind: 'manual', detail: '若确认是本地刻意修改，需显式批准 --overwrite-tamper 并记录原因，不能自动覆盖。' }
      ],
      raw
    };
  }
  if (/ENVIRONMENT_VERIFY_TIMEOUT/i.test(raw)) {
    return {
      code: 'ENVIRONMENT_VERIFY_TIMEOUT',
      title: '环境校验超时（ENVIRONMENT_VERIFY_TIMEOUT）',
      severity: 'error',
      cause: '环境验证在限定时间内未完成（常见于全量哈希或解释器启动过慢，默认超时 30 秒）。',
      impact: '本次体检未取得完整读数，相关单元格只能标记为未验证。',
      actions: [
        { label: '确认 Python 解释器可用', kind: 'manual', detail: '检查 python -B 能否在当前会话运行；关闭占用进程后重试。' },
        { label: '重跑快速体检', kind: 'command', detail: '运行 node src/cli.mjs doctor --root <workspace-root> --json 或点击一键快速体检。' }
      ],
      raw
    };
  }
  if (/LOCAL_TAMPER/.test(raw)) {
    return {
      code: 'LOCAL_TAMPER',
      title: '本地壳文件被改动（LOCAL_TAMPER）',
      severity: 'error',
      cause: 'projector validate 发现权威落点字节与当前适配源投影不一致，且不是可识别的旧版（local-tamper）。',
      impact: 'fail-closed：不会自动覆盖本地改动，也不会把该壳写成 in-sync 或可调用。',
      actions: [
        { label: '核对本地改动', kind: 'manual', detail: '检查被标记 local-tamper 的落点文件，确认是否需要保留本地修改。' },
        { label: '显式批准覆盖', kind: 'manual', detail: '仅在确认要丢弃本地改动时，经用户当次授权运行适配源同步并接受 --overwrite-tamper。' }
      ],
      raw
    };
  }
  if (/VERSION_CONFLICT|local-tamper/i.test(raw)) {
    return {
      code: 'VERSION_CONFLICT',
      title: '版本冲突或本地篡改（VERSION_CONFLICT / local-tamper）',
      severity: 'error',
      cause: '检测到本地壳文件与当前适配源不一致（local-tamper），或版本组合不符合约定。',
      impact: 'fail-closed：不会自动覆盖本地篡改，也不会把旧版本当成可调用。',
      actions: [
        { label: '先看差异预览', kind: 'auto', detail: '在适配源同步中生成只读计划，核对 writeSet 与 diff 后再决定。' },
        { label: '显式批准覆盖本地篡改', kind: 'manual', detail: '仅在确认要丢弃本地改动时勾选 --overwrite-tamper 并当次授权。' }
      ],
      raw
    };
  }
  if (/stale[-_]upstream/i.test(raw)) {
    return {
      code: 'STALE_UPSTREAM',
      title: '本地壳落后于适配源（stale-upstream）',
      severity: 'warn',
      cause: '已安装的入口技能字节落后于当前适配源，需要同步新的投影结果。',
      impact: '旧入口技能可能缺少最新约束或入口修正，调用可能出现旧行为。',
      actions: [
        { label: '预览并同步壳', kind: 'auto', detail: '先用 readHarnessSync 生成只读计划，再经用户确认调用 applyHarnessSync。' },
        { label: '验证入口技能已刷新', kind: 'manual', detail: '应用后重新读取状态，确认 in-sync 并保留回执哈希。' }
      ],
      raw
    };
  }
  if (/SHELL_ABSENT/.test(raw)) {
    return {
      code: 'SHELL_ABSENT',
      title: '工作区缺少已登记的客户端壳落点（SHELL_ABSENT）',
      severity: 'warn',
      cause: 'projector validate 发现仓库内主目标壳目录或入口文件缺失（常见于公开克隆只包含配置、未包含被忽略的客户端入口目录）。',
      impact: '这些壳当前不可派发；在同步/认领前不能把它们写成 in-sync，也不影响已显式认领的本端壳。',
      actions: [
        { label: '在本端认领入口', kind: 'command', detail: '在目标客户端运行 node architecture-manager/src/cli.mjs bootstrap-local --clients <id> --apply --root <工作区>。' },
        { label: '确认缺失是否预期', kind: 'manual', detail: '若该壳不应在本端使用，可忽略此告警并避免把它计为已验证。' }
      ],
      raw
    };
  }
  if (/AI_ROOT_MISMATCH/.test(raw)) {
    return {
      code: 'AI_ROOT_MISMATCH',
      title: '环境变量 AI_ROOT 与目标工作区不一致（AI_ROOT_MISMATCH）',
      severity: 'warn',
      cause: '调用者进程的 AI_ROOT 指向另一个目录，可能让未显式覆盖环境的子进程读取到其它工作区。',
      impact: '本次体检子进程已显式传入 --root 作为 AI_ROOT；其它脚本仍可能受环境变量影响。',
      actions: [
        { label: '校对 AI_ROOT', kind: 'manual', detail: '清除 AI_ROOT，或将其指向本次 --root 指定的目标工作区后重试。' }
      ],
      raw
    };
  }
  if (/\bshadow\b|影子/i.test(raw)) {
    return {
      code: 'SHADOW',
      title: '重复技能名影子副本（shadow）',
      severity: 'warn',
      cause: '同名入口技能在另一个可见目录（例如用户主目录或另一个客户端目录）也存在，可能遮蔽权威落点。',
      impact: '客户端可能加载到旧副本，导致入口行为与新适配源不一致。',
      actions: [
        { label: '核对影子路径', kind: 'manual', detail: '确认列出的相对路径是否属于其它客户端；不要在未确认归属时直接删除。' },
        { label: '显式批准退役影子', kind: 'manual', detail: '仅在确认应对本壳退役时勾选 --retire-shadows，并由用户当次授权。' }
      ],
      raw
    };
  }
  if (/REVISION_CONFLICT/i.test(raw)) {
    return {
      code: 'REVISION_CONFLICT',
      title: '共享状态修订号冲突（REVISION_CONFLICT）',
      severity: 'error',
      cause: '项目 state.json 在本次操作期间被其它写入推进，期望修订号与盘面不一致。',
      impact: '写入被拒绝以避免覆盖其它端的并发更新；本轮状态未提交。',
      actions: [
        { label: '重新读取项目状态', kind: 'auto', detail: '刷新 share/projects/<项目>/state.json 与 summary 读数后重新生成计划。' },
        { label: '核对并发写入来源', kind: 'manual', detail: '确认是否另一个客户端同时写同一项目副本；同机多客户端不会自动互斥。' }
      ],
      raw
    };
  }
  if (/MISSING_INPUT|INVALID_REQUEST/i.test(raw)) {
    return {
      code: 'MISSING_INPUT',
      title: '缺少必要输入（MISSING_INPUT）',
      severity: 'warn',
      cause: '请求缺少必需参数（例如 workspaceRoot、client、relativePath）或参数格式不合法。',
      impact: '未执行任何读取或写入，返回空结果或明确错误。',
      actions: [
        { label: '补齐参数后重试', kind: 'manual', detail: '确认 workspaceRoot 为绝对路径、client 在 config/client-map.json 内。' }
      ],
      raw
    };
  }
  if (/UNSUPPORTED_HOST/i.test(raw)) {
    return {
      code: 'UNSUPPORTED_HOST',
      title: '宿主不受支持（UNSUPPORTED_HOST）',
      severity: 'error',
      cause: '当前客户端/平台没有对应的宿主描述符或适配实现，无法执行该操作。',
      impact: '该客户端不能按常规壳同步或真激活路径派发，只能标记为未验证/手动。',
      actions: [
        { label: '补齐宿主描述符', kind: 'manual', detail: '在 tool/harness-adapters/hosts/<client>.json 登记并按适配源重新投影。' },
        { label: '改用已支持客户端', kind: 'manual', detail: '在接入完成前不要把该端写成可运行。' }
      ],
      raw
    };
  }
  if (/HARNESS_RESPONSE_INVALID/i.test(raw)) {
    return {
      code: 'HARNESS_RESPONSE_INVALID',
      title: 'Harness 返回格式不符合约定（HARNESS_RESPONSE_INVALID）',
      severity: 'error',
      cause: 'projector.py validate 输出不是合法 JSON 或缺少 rows/shadows 等必需字段。',
      impact: '无法据此判断壳状态；所有相关单元格保持未验证或失败，不猜测为通过。',
      actions: [
        { label: '单独运行投影校验', kind: 'command', detail: '运行 python -B tool/harness-adapters/projector.py validate 查看原始输出与退出码。' },
        { label: '核对适配源版本', kind: 'manual', detail: '确认 tool/harness-adapters 与当前管理台期望的协议一致。' }
      ],
      raw
    };
  }
  return {
    code: 'UNKNOWN',
    title: '未分类错误',
    severity: 'error',
    cause: raw ? raw.slice(0, 240) : '没有提供错误文本。',
    impact: '操作未确认成功；请保留原文并按恢复选项排查。',
    actions: [
      { label: '保留原始错误', kind: 'manual', detail: '复制完整错误文本与触发操作，便于定位。' }
    ],
    raw
  };
}

/* ── Activation card ───────────────────────────────────────────── */

const RECEIPT_CHECKLIST = [
  { id: 'source-and-bytes', label: '真实加载来源、权威落点、in-sync、技能哈希、源哈希和整包哈希' },
  { id: 'native-run', label: '新会话经原生入口派发的本端 runId、锁哈希、资源身份与来源' },
  { id: 'stages-and-gates', label: '同一运行全部 3 阶段（INTAKE/WORK/REPORT）获接收、2 道门禁（work-integrity / report-complete）的相对证据和哈希、succeeded 及已闭合交接' },
  { id: 'project-state-rev', label: 'share/projects/<项目>/state.json 中同一运行的起止修订号、末记录和成功状态' },
  { id: 'summary-anchor-twice', label: '对最后修订号连续两次执行 bridge.py summary --project <项目> --anchor-state-rev <修订号>，两次均 anchor.action=continue 且 stateRev 相等' },
  { id: 'report-receipt', label: '报告中明确 shellId、runId、安装回执相对位置与文件哈希且源哈希一致；保留失败原文、回退点与未验证项' }
];

export function buildActivationCard({
  workspaceRoot,
  client,
  platform,
  dispatch,
  status,
  activationStatus,
  descriptorPresent,
  suggestedProject
} = {}) {
  let resolvedDispatch = dispatch;
  let resolvedPlatform = platform;
  let resolvedStatus = status;
  let resolvedActivation = activationStatus;
  let resolvedDescriptorPresent = descriptorPresent;
  if ((!resolvedDispatch || !resolvedPlatform || !resolvedStatus) && typeof workspaceRoot === 'string' && workspaceRoot) {
    try {
      const map = loadClientMap(workspaceRoot);
      const row = map.clients.find((entry) => entry.client === client);
      if (row) {
        resolvedDispatch = resolvedDispatch || row.dispatch;
        resolvedPlatform = resolvedPlatform || row.platform;
        resolvedStatus = resolvedStatus || row.status;
      }
    } catch {
      // tolerate: caller supplied explicit values or workspace unavailable
    }
  }
  const clientId = typeof client === 'string' && client ? client : 'unknown-client';
  if ((resolvedActivation === undefined || resolvedDescriptorPresent === undefined) && typeof workspaceRoot === 'string' && workspaceRoot) {
    const descriptorRead = readJson(join(workspaceRoot, 'tool', 'harness-adapters', 'hosts', `${clientId}.json`));
    const descriptor = descriptorRead.ok && descriptorRead.value && typeof descriptorRead.value === 'object' && !Array.isArray(descriptorRead.value) ? descriptorRead.value : null;
    if (resolvedDescriptorPresent === undefined) resolvedDescriptorPresent = Boolean(descriptor);
    if (resolvedActivation === undefined && descriptor) {
      resolvedActivation = typeof descriptor.activation?.status === 'string' ? descriptor.activation.status : null;
    }
  }
  const platformId = typeof resolvedPlatform === 'string' && resolvedPlatform ? resolvedPlatform : clientId;
  const dispatchKind = typeof resolvedDispatch === 'string' && resolvedDispatch ? resolvedDispatch : 'unverified';
  const clientStatus = typeof resolvedStatus === 'string' && resolvedStatus ? resolvedStatus : 'unverified';
  const activation = typeof resolvedActivation === 'string' && resolvedActivation ? resolvedActivation : null;
  const projectId = typeof suggestedProject === 'string' && PROJECT_RE.test(suggestedProject)
    ? suggestedProject
    : `activation-${clientId.replace(/[^a-z0-9-]/gi, '-').toLowerCase()}`;
  const clientTag = `[client:${clientId}]`;
  const end = platformId;
  const bind = { end, client: clientId, clientTag, dispatch: dispatchKind, status: clientStatus };
  const commonTail = `--end ${end} --client ${clientId} ${clientTag} --project ${projectId}`;

  let kind;
  let command = null;
  let guidance = null;
  let prefix = '/wfa';

  if (dispatchKind === 'cli') {
    kind = 'cli-command';
    command = `PYTHONUTF8=1 python -B tool/wf-kernel/kernel.py dispatch --project ${projectId} --ident data-analyst --mode agent --end ${end} --client ${clientId} --objective "${clientTag} 真激活验收：在 ${projectId} 中只读统计 config/client-map.json 并完成 INTAKE/WORK/REPORT 与双门禁核验"`;
    prefix = 'cli';
  } else if (!['runnable', 'delegated'].includes(dispatchKind) || clientStatus !== 'active' || resolvedDescriptorPresent === false) {
    kind = 'unverified-guidance';
    const why = clientStatus !== 'active'
      ? `status=${clientStatus}`
      : resolvedDescriptorPresent === false
        ? '缺少 host 描述符'
        : `dispatch=${dispatchKind}`;
    guidance = `${clientId} 当前未验证接入（${why}）。先完成 Harness 适配投影与真激活验收，再生成宿主入口命令；未验证前不声称可派发。`;
  } else if (clientId === 'codex') {
    kind = 'dollar-command';
    prefix = '$wfa';
    command = `${prefix} data-analyst ${commonTail}`;
  } else {
    kind = 'slash-command';
    command = `${prefix} data-analyst ${commonTail}`;
  }

  const activationVerified = dispatchKind === 'cli'
    ? clientStatus === 'active' && (activation === null || activation === 'verified')
    : activation === 'verified';
  const taskBody = `只读统计 config/client-map.json，按运行平台分组列出客户端、总数与重复项；使用 balanced，完成 INTAKE、WORK、REPORT 与 work-integrity / report-complete 双门禁。`;
  const prompt = command
    ? `请在 ${clientId}（平台 ${platformId}）的新会话中执行：\n${command}\n任务：${taskBody}\n（注：若需单独抽验 /wf 入口，可改派发 game-scope-check：2 阶段 EXECUTE/SELFCHECK + 1 门禁 scope-integrity，必填 objective≥20 字符。）\n\n要求：\n1. 经本端原生入口派发，不借用旧 MCP 或其它端证据；\n2. objective 携带 ${clientTag}（长度 ≥20 字符）；\n3. 运行落点 ${platformId}/runtime/runs/<runId>/，项目状态落 share/projects/${projectId}/state.json；\n4. 交回六项交回清单证据：\n${RECEIPT_CHECKLIST.map((item, index) => `  ${index + 1}. ${item.label}`).join('\n')}`
    : `${guidance}\n\n未验证前不提供可派发命令；补齐宿主描述符并完成真激活验收后再生成入口命令。`;

  return {
    schema: 'ai-activation-card/v1',
    client: clientId,
    platform: platformId,
    dispatch: dispatchKind,
    status: clientStatus,
    activationStatus: activation,
    descriptorPresent: resolvedDescriptorPresent,
    kind,
    verified: clientStatus === 'active' && activationVerified && kind !== 'unverified-guidance',
    command,
    prompt,
    guidance,
    bind,
    project: { id: projectId, statePath: `share/projects/${projectId}/state.json` },
    cli: {
      dispatch: `PYTHONUTF8=1 python -B tool/wf-kernel/kernel.py dispatch --project ${projectId} --ident data-analyst --mode agent --end ${end} --client ${clientId} --objective "${clientTag} 真激活验收"`,
      summary: `PYTHONUTF8=1 python -B tool/environment-bridge/bridge.py summary --project ${projectId}`
    },
    checklist: RECEIPT_CHECKLIST.map((item) => ({ ...item, checked: false })),
    notes: [
      '本卡只给出命令与验收清单，不代表已派发或已验收。',
      '未实测前不得把激活状态写成 verified；证据落点必须是本端原生 run。'
    ],
    raw: null
  };
}

/* ── Batch plan ────────────────────────────────────────────────── */

export function buildBatchHarnessPlan(doctorReport) {
  const clients = Array.isArray(doctorReport?.clients) ? doctorReport.clients : [];
  const ready = [];
  const autoFixable = [];
  const needsApproval = [];
  const manualOnly = [];
  for (const row of clients) {
    const client = row.client;
    const flags = row.riskFlags || {};
    if (!row.operable) {
      manualOnly.push({ client, reason: '非活跃可操作壳（status/dispatch 不参与壳同步）' });
      continue;
    }
    if (row.dispatch === 'cli') {
      manualOnly.push({ client, reason: 'cli 派发：不走宿主壳同步，请按 CLI 命令验收' });
      continue;
    }
    if (row.shellState === 'unverified' || row.shellState === 'probe-failed') {
      manualOnly.push({
        client,
        reason: row.shellState === 'probe-failed'
          ? '投影校验失败，先修复探针再同步'
          : '尚未验证接入（缺 host 描述符或壳行）'
      });
      continue;
    }
    if (row.shellState === 'n/a') {
      manualOnly.push({ client, reason: '该端不适用宿主壳同步' });
      continue;
    }
    const reasons = [];
    if (row.shellState === 'local-tamper' || flags.overwriteTamper === true) reasons.push('overwrite-tamper');
    if (flags.retireShadows === true) reasons.push('retire-shadows');
    if (reasons.length > 0) {
      needsApproval.push({ client, reasons, shellState: row.shellState });
      continue;
    }
    if (row.shellState === 'in-sync') {
      ready.push(client);
      continue;
    }
    if (row.shellState === 'stale-upstream' || row.shellState === 'absent') {
      autoFixable.push(client);
      continue;
    }
    manualOnly.push({ client, reason: `未知壳状态：${row.shellState || '—'}` });
  }
  return {
    schema: 'ai-batch-harness-plan/v1',
    ready,
    autoFixable,
    needsApproval,
    manualOnly,
    counts: {
      ready: ready.length,
      autoFixable: autoFixable.length,
      needsApproval: needsApproval.length,
      manualOnly: manualOnly.length
    }
  };
}

/* ── Doctor ────────────────────────────────────────────────────── */

const MAX_HARNESS_ROWS = 2000;

function validateHarnessDoc(doc, label) {
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || !Array.isArray(doc.rows) || !Array.isArray(doc.shadows)) {
    throw Error(`HARNESS_RESPONSE_INVALID: ${label}结果缺少 rows/shadows`);
  }
  for (const [name, list] of [['rows', doc.rows], ['shadows', doc.shadows]]) {
    if (list.length > MAX_HARNESS_ROWS) {
      throw Error(`HARNESS_RESPONSE_INVALID: ${label}${name} 数量 ${list.length} 超过上限 ${MAX_HARNESS_ROWS}`);
    }
    for (let index = 0; index < list.length; index += 1) {
      const entry = list[index];
      if (!entry || typeof entry !== 'object' || Array.isArray(entry) || typeof entry.shellId !== 'string' || !entry.shellId) {
        throw Error(`HARNESS_RESPONSE_INVALID: ${label}${name}[${index}] 不是带 shellId 的对象`);
      }
    }
  }
  return doc;
}

function runProjectorValidate(workspaceRoot) {
  const script = join(workspaceRoot, 'tool', 'harness-adapters', 'projector.py');
  if (!existsSync(script)) throw Error('UNSUPPORTED_HOST: projector.py 不存在');
  const result = spawnSync('python', ['-B', script, 'validate'], {
    cwd: workspaceRoot,
    env: pythonChildEnv(workspaceRoot),
    encoding: 'utf8',
    timeout: 30000,
    maxBuffer: 4 * 1024 * 1024,
    windowsHide: true,
    shell: false
  });
  if (result.error) {
    if (result.error.code === 'ETIMEDOUT') throw Error('ENVIRONMENT_VERIFY_TIMEOUT');
    throw Error(result.error.message || String(result.error));
  }
  const status = result.status;
  const stderr = String(result.stderr || '').trim();
  const stdout = String(result.stdout || '');
  const suffix = `（退出码 ${status}${stderr ? `；stderr ${stderr.slice(0, 200)}` : ''}）`;
  if (!stdout.trim()) throw Error(`HARNESS_RESPONSE_INVALID: projector validate 没有输出${suffix}`);
  let doc;
  try {
    doc = JSON.parse(stdout);
  } catch {
    throw Error(`HARNESS_RESPONSE_INVALID: projector validate 输出不是合法 JSON${suffix}`);
  }
  if (status !== 0 && status !== 1) {
    const detail = doc?.error?.code ? `${doc.error.code}${doc.error.message ? `: ${doc.error.message}` : ''}` : 'projector validate 异常退出';
    throw Error(`HARNESS_RESPONSE_INVALID: ${detail}${suffix}`);
  }
  if (doc?.ok !== (status === 0)) {
    throw Error(`HARNESS_RESPONSE_INVALID: projector validate ok=${String(doc?.ok)} 与退出码 ${status} 不一致${suffix}`);
  }
  validateHarnessDoc(doc, 'projector validate ');
  return doc;
}

function probeHarness(workspaceRoot, harnessLoader, fast) {
  try {
    const doc = typeof harnessLoader === 'function'
      ? harnessLoader({ workspaceRoot, fast })
      : runProjectorValidate(workspaceRoot);
    if (doc && typeof doc.then === 'function') throw Error('HARNESS_RESPONSE_INVALID: 体检探针必须是同步返回');
    validateHarnessDoc(doc, '探针');
    return { ok: true, doc, error: null };
  } catch (error) {
    return { ok: false, doc: null, error: translateMultiEndError(error) };
  }
}

function relList(rows) {
  return rows.map((row) => {
    const root = row.root || '';
    const path = row.path || '';
    return root ? `${root}:${path}` : path;
  }).filter(Boolean).join(', ');
}

function checkBridgePolicy(bridge) {
  const malformed = [];
  if (!bridge || typeof bridge !== 'object' || Array.isArray(bridge)) {
    return ['bridge.json 顶层不是对象'];
  }
  if (typeof bridge.schema !== 'string' || !bridge.schema) malformed.push('schema');
  if ('runner' in bridge && (bridge.runner === null || typeof bridge.runner !== 'object' || Array.isArray(bridge.runner))) malformed.push('runner');
  if ('modes' in bridge && !Array.isArray(bridge.modes)) malformed.push('modes');
  if ('defaults' in bridge && (bridge.defaults === null || typeof bridge.defaults !== 'object' || Array.isArray(bridge.defaults))) malformed.push('defaults');
  if ('shared' in bridge && (bridge.shared === null || typeof bridge.shared !== 'object' || Array.isArray(bridge.shared))) malformed.push('shared');
  if ('runtimeRoot' in bridge && typeof bridge.runtimeRoot !== 'string') malformed.push('runtimeRoot');
  return malformed;
}

export function diagnoseMultiEnd({ workspaceRoot, harnessLoader, fast = true } = {}) {
  if (typeof workspaceRoot !== 'string' || !workspaceRoot) throw Error('MISSING_INPUT: workspaceRoot 必填');
  if (!isAbsolute(workspaceRoot)) throw Error('MISSING_INPUT: workspaceRoot 必须是绝对路径');
  const root = resolve(workspaceRoot);
  const clientMap = loadClientMap(root);
  const quick = fast !== false;
  const probe = probeHarness(root, harnessLoader, quick);
  const validation = probe.doc;
  const translatedIssues = [];
  if (probe.error) translatedIssues.push({ ...probe.error, source: 'projector.validate' });
  const ambientAiRoot = typeof process.env.AI_ROOT === 'string' && process.env.AI_ROOT.trim() ? process.env.AI_ROOT.trim() : null;
  if (ambientAiRoot) {
    const ambientResolved = resolve(ambientAiRoot);
    const sameRoot = process.platform === 'win32'
      ? ambientResolved.toLowerCase() === root.toLowerCase()
      : ambientResolved === root;
    if (!sameRoot) translatedIssues.push({ ...translateMultiEndError('AI_ROOT_MISMATCH'), source: 'env.AI_ROOT' });
  }
  if (validation && validation.ok === false) {
    const err = validation.error;
    if (err && (err.code || err.message)) {
      const raw = err.code || err.message || 'projector validate ok=false';
      translatedIssues.push({ ...translateMultiEndError(raw), source: 'projector.validate' });
    } else {
      const rows = Array.isArray(validation.rows) ? validation.rows.filter((row) => row && typeof row === 'object') : [];
      const loc = (row) => `${row.shellId || '?'}${row.root ? `:${row.root}` : ''}${row.path ? `:${row.path}` : ''}`;
      const tampered = rows.filter((row) => row.status === 'local-tamper');
      const stale = rows.filter((row) => row.status === 'stale-upstream');
      const absent = rows.filter((row) => row.root === 'repo' && row.present !== true && row.role !== 'control-only');
      let classified = false;
      if (tampered.length) {
        translatedIssues.push({ ...translateMultiEndError(`LOCAL_TAMPER: ${tampered.map(loc).join(', ')}`), source: 'projector.validate' });
        classified = true;
      }
      if (stale.length) {
        translatedIssues.push({ ...translateMultiEndError(`stale-upstream: ${stale.map(loc).join(', ')}`), source: 'projector.validate' });
        classified = true;
      }
      if (absent.length) {
        const shells = [...new Set(absent.map((row) => row.shellId || '?'))].sort();
        translatedIssues.push({ ...translateMultiEndError(`SHELL_ABSENT: ${shells.join(', ')}`), source: 'projector.validate' });
        classified = true;
      }
      if (!classified) translatedIssues.push({ ...translateMultiEndError('projector validate ok=false'), source: 'projector.validate' });
    }
  }

  const platformMeta = {};
  for (const platform of clientMap.platforms) {
    const dir = join(root, platform);
    const dirPresent = existsSync(dir) && statSync(dir).isDirectory();
    const bridgeRead = readJson(join(dir, 'bridge.json'));
    const bridgeValid = bridgeRead.ok && bridgeRead.value && typeof bridgeRead.value === 'object' && !Array.isArray(bridgeRead.value);
    const malformedFields = bridgeRead.exists && bridgeRead.ok ? checkBridgePolicy(bridgeRead.value) : [];
    if (bridgeRead.exists && !bridgeRead.ok) {
      translatedIssues.push({ ...translateMultiEndError('HARNESS_RESPONSE_INVALID: bridge.json 不可解析'), source: `${platform}/bridge.json` });
    }
    platformMeta[platform] = {
      id: platform,
      directoryRelative: platform,
      dirPresent,
      bridgePresent: bridgeRead.exists,
      bridgeValid: Boolean(bridgeValid),
      bridgeMalformedFields: malformedFields,
      clients: []
    };
  }

  const mcpManifest = readJson(join(root, 'tool', 'wf-hub-mcp', 'manifest.json'));

  const clients = clientMap.clients.map((mapping) => {
    const client = mapping.client;
    const platform = mapping.platform;
    const dispatch = mapping.dispatch;
    const status = mapping.status;
    const operable = status === 'active' && (dispatch === 'runnable' || dispatch === 'delegated');
    platformMeta[platform].clients.push(client);

    const descriptorRead = readJson(join(root, 'tool', 'harness-adapters', 'hosts', `${client}.json`));
    const descriptor = descriptorRead.ok && descriptorRead.value && typeof descriptorRead.value === 'object' ? descriptorRead.value : null;
    const descriptorPresent = Boolean(descriptor);
    const activationStatus = typeof descriptor?.activation?.status === 'string' ? descriptor.activation.status : null;

    const meta = platformMeta[platform];
    const rows = validation ? validation.rows.filter((row) => row.shellId === client) : [];
    const shadows = validation
      ? validation.shadows.filter((shadow) => shadow.shellId === client && shadow.present === true && shadow.retired !== true)
      : [];

    // clientPresent
    let clientPresent;
    if (!meta.dirPresent) {
      clientPresent = cell('fail', '缺平台目录', `未找到 ${platform}/ 目录`, '确认平台目录归属并重新接入', 'manual');
    } else if (!meta.bridgePresent) {
      clientPresent = cell('warn', '缺 bridge.json', `${platform}/bridge.json 不存在`, '在平台目录登记 bridge.json 后重新体检', 'manual');
    } else if (!meta.bridgeValid) {
      clientPresent = cell('fail', 'bridge.json 有误', `${platform}/bridge.json 不是合法对象`, '修复 bridge.json 语法后重新体检', 'manual');
    } else if (dispatch === 'cli') {
      clientPresent = cell('ok', 'CLI 派发已登记', `${platform}/bridge.json 可读；CLI 客户端无宿主壳描述符`, '按 CLI 命令完成真激活验收', 'none');
    } else if (descriptorPresent) {
      clientPresent = cell('ok', '目录与描述符齐全', `hosts/${client}.json 存在（dispatch=${descriptor.dispatch || dispatch}）`, '无需处理', 'none');
    } else {
      clientPresent = cell('warn', '缺宿主描述符', `平台目录存在但 tool/harness-adapters/hosts/${client}.json 缺失`, '补齐 hosts/<client>.json 并重新投影', 'manual');
    }

    // shellInSync
    let shellState = 'unverified';
    let shellInSync;
    if (dispatch === 'cli') {
      shellState = 'n/a';
      shellInSync = cell('n/a', 'CLI 派发', `${client} 为 CLI 派发，不走宿主壳同步`, '使用 CLI 命令执行并验收', 'none');
    } else if (!probe.ok) {
      shellState = 'probe-failed';
      const t = probe.error;
      shellInSync = cell('fail', `探针失败 ${t.code}`, t.title, t.actions[0]?.detail || '检查投影器输出', 'manual', {
        error: { code: t.code, message: t.raw }
      });
    } else if (!descriptorPresent && rows.length === 0) {
      shellState = status === 'unverified' ? 'unverified' : 'unverified';
      shellInSync = cell(
        'unverified',
        status === 'unverified' ? '未验证接入' : '无壳行',
        `无 host 描述符与 projector 壳行（status=${status}）`,
        '完成适配投影与真激活验收后再声称可调用',
        'refresh'
      );
    } else if (rows.length === 0) {
      shellState = 'absent';
      shellInSync = cell('warn', '未发现壳行', `projector validate 未返回 ${client} 的落点行`, '运行适配源同步预览并安装壳', 'sync');
    } else if (rows.some((row) => row.status === 'local-tamper')) {
      shellState = 'local-tamper';
      shellInSync = cell('fail', '本地篡改 local-tamper', `权威落点状态不一致：${relList(rows)}`, '需显式批准 --overwrite-tamper 后才能覆盖本地改动', 'approval');
    } else if (rows.some((row) => row.status === 'stale-upstream')) {
      shellState = 'stale-upstream';
      shellInSync = cell('warn', '待更新 stale-upstream', `壳字节落后于当前适配源（${relList(rows)}）`, '点击同步壳或适配源同步应用 upgrade-apply', 'sync');
    } else if (rows.every((row) => row.present === true && row.status === 'in-sync')) {
      shellState = 'in-sync';
      shellInSync = cell('ok', '一致 in-sync', `全部 ${rows.length} 个权威落点与适配源一致`, '无需处理', 'none');
    } else if (rows.some((row) => row.present !== true)) {
      shellState = 'absent';
      const missing = rows.filter((row) => row.present !== true);
      shellInSync = cell('warn', '未安装/缺文件', `缺失落点：${relList(missing)}`, '点击同步壳或运行适配源同步安装', 'sync');
    } else {
      shellState = 'unverified';
      shellInSync = cell('unverified', '壳状态未确认', `projector 返回了未识别状态：${rows.map((row) => row.status || '—').join(', ')}`, '运行适配源同步重新评估', 'refresh');
    }

    // noShadow
    let noShadow;
    if (dispatch === 'cli') {
      noShadow = cell('n/a', 'CLI 无影子', 'CLI 派发无宿主壳影子副本', '无需处理', 'none');
    } else if (!probe.ok) {
      noShadow = cell('unverified', '影子未检查', '投影校验失败，未取得影子列表', '修复探针后重新体检', 'refresh');
    } else if (!descriptorPresent && rows.length === 0) {
      noShadow = cell('unverified', '影子未检查', '尚无 host 描述符与壳行，无法判定影子归属', '完成适配投影后再检查', 'refresh');
    } else if (shadows.length === 0) {
      noShadow = cell('ok', '无活跃影子', '未发现同名的活跃影子副本', '无需处理', 'none');
    } else {
      const paths = shadows.map((shadow) => shadow.root ? `${shadow.root}:${shadow.path}` : String(shadow.path || '')).filter(Boolean);
      noShadow = cell('warn', `${shadows.length} 个影子副本`, paths.join(', '), '核对重复技能名来源；退役影子需显式批准 --retire-shadows', 'approval');
      translatedIssues.push({ ...translateMultiEndError(`shadow: ${paths.join(', ')}`), source: `${client}.shadows` });
    }

    // envHealthy
    let envHealthy;
    if (!meta.dirPresent) {
      envHealthy = cell('fail', '缺平台目录', `未找到 ${platform}/ 目录，无法检查环境元数据`, '确认平台目录后重新接入', 'manual');
    } else if (!meta.bridgePresent) {
      envHealthy = cell('fail', '缺 bridge.json', `${platform}/bridge.json 不存在`, '登记 bridge.json 后重新体检', 'manual');
    } else if (!meta.bridgeValid) {
      envHealthy = cell('fail', 'bridge.json 不可解析', `${platform}/bridge.json 不是合法 JSON 对象`, '修复 bridge.json 后重新体检', 'manual');
    } else {
      envHealthy = cell(
        'unverified',
        '待深度校验',
        quick ? '快速体检未执行全量哈希校验；可按需点击检查' : '本次未执行全量哈希校验；请通过探针确认脚本环境哈希',
        '运行适配源探针 / 环境自检以确认 ≤ 3,831 个文件哈希',
        'verify'
      );
    }

    // policyReady
    let policyReady;
    if (!meta.bridgeValid) {
      policyReady = cell('fail', '无有效 bridge 配置', 'bridge.json 缺失或不可解析，无法核对策略字段', '修复 bridge.json 后重新体检', 'manual');
    } else if (meta.bridgeMalformedFields.length > 0) {
      policyReady = cell('warn', '配置字段有误', `字段格式异常：${meta.bridgeMalformedFields.join('、')}`, '按标准 bridge 形状修复字段类型', 'manual');
    } else {
      policyReady = cell(
        'unverified',
        '策略待宿主验证',
        'bridge 字段可读（runner/defaults/modes）；未验证宿主机沙箱是否允许子进程（不假设 wsl.exe 可用）',
        '在目标宿主会话中实际测试解释器与后端策略',
        'verify'
      );
    }

    // mcpReachable
    let mcpReachable;
    if (!mcpManifest.exists) {
      mcpReachable = cell('warn', '未发现 MCP 清单', 'tool/wf-hub-mcp/manifest.json 缺失', '核对 wf-hub-mcp 是否随工作区发布', 'manual');
    } else if (!mcpManifest.ok) {
      mcpReachable = cell('fail', 'MCP 清单不可解析', 'tool/wf-hub-mcp/manifest.json 不是合法 JSON', '修复 wf-hub-mcp 清单', 'manual');
    } else {
      mcpReachable = cell(
        'unverified',
        '待会话实测',
        `wf-hub-mcp 清单存在（v${mcpManifest.value?.version || '?'}）；体检不启动交互式 MCP 会话`,
        '在客户端会话中实际调用 wf_summary 验证 MCP 可达',
        'verify'
      );
    }

    // activationVerified
    let activationVerified;
    if (dispatch === 'cli') {
      activationVerified = cell('n/a', 'CLI 无宿主激活验收', 'CLI 派发通过命令行验收，不经宿主描述符', '按激活卡完成 CLI 验收', 'none');
    } else if (!descriptorPresent) {
      activationVerified = cell('unverified', '未验证 unverified', '无 host 描述符，无法读取激活验收状态', '补齐 host 描述符并完成真激活验收', 'manual');
    } else if (activationStatus === 'verified') {
      activationVerified = cell('ok', '已验证 verified', descriptor.activation?.signal || '描述符登记 activation.status=verified', '无需处理', 'none');
    } else {
      activationVerified = cell('unverified', `未验证 ${activationStatus || 'unverified'}`, '描述符尚未登记 verified 真激活证据', '按激活卡的六项交回清单完成真激活验收', 'manual');
    }

    const riskFlags = {
      overwriteTamper: shellState === 'local-tamper',
      retireShadows: shadows.length > 0
    };
    const cells = { clientPresent, shellInSync, noShadow, envHealthy, policyReady, mcpReachable, activationVerified };
    if (riskFlags.overwriteTamper) translatedIssues.push({ ...translateMultiEndError('VERSION_CONFLICT: local-tamper'), source: `${client}.shell` });
    if (shellState === 'stale-upstream') translatedIssues.push({ ...translateMultiEndError('stale-upstream'), source: `${client}.shell` });

    return {
      client,
      platform,
      dispatch,
      status,
      displayName: mapping.displayName || client,
      operable,
      descriptor: {
        present: descriptorPresent,
        dispatch: descriptor?.dispatch || null,
        activationStatus
      },
      shellState,
      riskFlags,
      shadows: shadows.map((shadow) => ({ root: shadow.root || '', path: shadow.path || '' })),
      cells,
      activationCard: buildActivationCard({ workspaceRoot: root, client, platform, dispatch, status, activationStatus, descriptorPresent })
    };
  });

  const summary = {
    totalPlatforms: clientMap.platforms.length,
    totalClients: clientMap.clients.length,
    inSyncCount: clients.filter((row) => row.cells.shellInSync.state === 'ok').length,
    staleCount: clients.filter((row) => row.shellState === 'stale-upstream').length,
    tamperCount: clients.filter((row) => row.shellState === 'local-tamper').length,
    probeFailCount: clients.filter((row) => row.shellState === 'probe-failed').length,
    shadowWarningCount: clients.filter((row) => row.cells.noShadow.state === 'warn').length,
    localShell: clients.find((row) => row.client === 'local')?.shellState ?? null,
    needsAttentionCount: clients.filter((row) => CELL_KEYS.some((key) => ['warn', 'fail'].includes(row.cells[key].state))).length,
    unverifiedCount: clients.filter((row) => CELL_KEYS.some((key) => row.cells[key].state === 'unverified')).length,
    cellStates: (() => {
      const counts = { ok: 0, warn: 0, fail: 0, unverified: 0, 'n/a': 0 };
      for (const row of clients) for (const key of CELL_KEYS) counts[row.cells[key].state] += 1;
      return counts;
    })()
  };

  const report = {
    schema: 'ai-multi-end-doctor/v1',
    generatedAt: new Date().toISOString(),
    fast: quick,
    localShell: clients.find((row) => row.client === 'local')?.shellState ?? null,
    probe: {
      ok: probe.ok,
      errorCode: probe.error?.code || null,
      sourceSha256: validation?.sourceSha256 || null,
      rendererSha256: validation?.rendererSha256 || null
    },
    platforms: clientMap.platforms.map((platform) => platformMeta[platform]),
    clients,
    summary,
    translatedIssues,
    batchPlan: null
  };
  report.batchPlan = buildBatchHarnessPlan(report);
  return report;
}
