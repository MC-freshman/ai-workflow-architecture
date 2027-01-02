// Zero-token one-click client onboarding: presets, read-only detect/preview,
// and an explicitly confirmed apply with backup + reverse rollback.
// Pure Node (no Electron imports), Windows-safe (shell: false, explicit timeouts).
// Read-only detect/preview never write workspace bytes; apply is the only writer.
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, rmdirSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { loadClientMap, validateClientMap } from '../../core/client-map.mjs';
import { buildActivationCard } from './multi-end-doctor.mjs';
import {
  HASH_RE, fail, resolveHomeDir, rootBase, clientPathReason, overlaps,
  walkPathState, validateClientId, normalizeDisplayName, relativePathReason, assertSafeWorkspacePath
} from './shared/path-safety.mjs';
import { redactPaths, redactError } from './shared/redaction.mjs';
import {
  sha256Hex, stableStringify, jsonText, readHostsStrict,
  readBaseFileHashes, atomicWrite, uniqueBackupDir
} from './shared/fs-atomic.mjs';
import { inspectShadow, backupHomeShadows, restoreShadowBackups } from './shared/shadow-backup.mjs';
import {
  CHECK_TIMEOUT_MS, resolvePythonBin,
  runJsonPython as runSharedJsonPython,
  runPythonScript, runBridgeCheck as runSharedBridgeCheck, runBridgeApply as runSharedBridgeApply
} from './shared/python-runner.mjs';
import {
  CLIENT_ONBOARDING_PRESETS as SHARED_CLIENT_ONBOARDING_PRESETS,
  ENTRY_ARTIFACTS, buildDelegatedDescriptor
} from './shared/client-presets.mjs';

export const CLIENT_ONBOARDING_PRESETS = SHARED_CLIENT_ONBOARDING_PRESETS;

/* ── Filesystem inspection (read-only; never follows symlinks below base) */

function normalizeShadowList(shadowPaths) {
  if (!Array.isArray(shadowPaths)) return [];
  return shadowPaths
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({ root: typeof item.root === 'string' ? item.root : '', path: typeof item.path === 'string' ? item.path : '' }));
}

function detectShadowEntries({ root, home, shadowPaths, clientId }) {
  const rows = [];
  for (const item of normalizeShadowList(shadowPaths)) {
    const row = inspectShadow({
      baseAbs: rootBase(root, home, item.root),
      rootKind: item.root,
      path: item.path,
      clientId
    });
    rows.push({ root: row.root, path: row.path, exists: row.exists, isDir: row.isDir, borrowedClient: row.borrowedClient });
  }
  return rows;
}

/* ── Client map and host descriptors ─────────────────────────────────── */

// Workspace-local instance descriptors live in <workspace>/hosts/*.json and
// stay outside the sealed engine package; they override bundled descriptors.
function readWorkspaceLocalHosts(root) {
  const dir = join(root, 'hosts');
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((name) => name.endsWith('.json'))
    .sort()
    .map((name) => {
      const abs = join(dir, name);
      let raw = null;
      let descriptor = null;
      try {
        raw = readFileSync(abs);
        descriptor = JSON.parse(raw.toString('utf8').replace(/^\uFEFF/, ''));
      } catch {
        descriptor = null;
      }
      if (!descriptor || typeof descriptor !== 'object' || Array.isArray(descriptor)) {
        throw fail('HOSTS_INVALID', name);
      }
      return {
        name,
        stem: name.slice(0, -'.json'.length),
        abs,
        path: `hosts/${name}`,
        raw,
        descriptor
      };
    });
}

function readMergedHosts(root) {
  const merged = new Map();
  for (const host of readHostsStrict(root)) merged.set(host.name, host);
  for (const host of readWorkspaceLocalHosts(root)) merged.set(host.name, host);
  return [...merged.values()].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

function workspaceHostsHash(root) {
  const hosts = readWorkspaceLocalHosts(root);
  const lines = hosts.map((host) => `${host.name} ${sha256Hex(readFileSync(host.abs))}\n`).join('');
  return sha256Hex(Buffer.from(lines, 'utf8'));
}

function managedLocations(hosts) {
  const locations = [];
  for (const host of hosts) {
    const desc = host.descriptor || {};
    const shellId = typeof desc.shellId === 'string' && desc.shellId ? desc.shellId : host.name.replace(/\.json$/, '');
    for (const target of Array.isArray(desc.targets) ? desc.targets : []) {
      if (target && typeof target.root === 'string' && typeof target.path === 'string') {
        locations.push({ shellId, root: target.root, path: target.path });
      }
    }
    for (const item of Array.isArray(desc.writeSet) ? desc.writeSet : []) {
      if (item && typeof item.root === 'string' && typeof item.path === 'string') {
        locations.push({ shellId, root: item.root, path: item.path });
      }
    }
  }
  return locations;
}

function activePlatforms(clientMap) {
  const platforms = [];
  for (const platform of clientMap.platforms) {
    const active = clientMap.clients.some((row) => row.platform === platform && row.status === 'active'
      && (row.dispatch === 'runnable' || row.dispatch === 'delegated'));
    if (active) platforms.push(platform);
  }
  return platforms;
}

function existingOperableShells(clientMap) {
  return clientMap.clients
    .filter((row) => row.status === 'active' && (row.dispatch === 'runnable' || row.dispatch === 'delegated'))
    .map((row) => row.client);
}

/* ── Read-only detection ──────────────────────────────────────────────── */

export function detectClientOnboarding(options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) {
    throw fail('INVALID_REQUEST', 'input 必须是对象');
  }
  const { workspaceRoot, clientId, targetRoot = 'repo', targetPath, shadowPaths = [], homeDir } = options;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) {
    throw fail('INVALID_REQUEST', 'workspaceRoot 必须是绝对路径');
  }
  const root = resolve(workspaceRoot);
  if (!existsSync(root) || !statSync(root).isDirectory()) {
    throw fail('INVALID_REQUEST', 'workspaceRoot 目录不存在');
  }
  const home = resolveHomeDir(homeDir);
  const clientMap = loadClientMap(root);
  const hosts = readMergedHosts(root);
  const existingClients = clientMap.clients.map((row) => row.client);
  const id = typeof clientId === 'string' ? clientId.trim() : '';
  const clientExists = Boolean(id) && (existingClients.includes(id) || hosts.some((host) => host.name === `${id}.json`));

  let targetStatus;
  if (typeof targetPath !== 'string' || !targetPath) {
    targetStatus = 'invalid:missing-target';
  } else {
    const reason = clientPathReason(id || 'client', targetRoot, targetPath);
    if (reason) {
      targetStatus = `invalid:${reason}`;
    } else {
      const managed = managedLocations(hosts);
      const hit = managed.find((location) => overlaps({ root: targetRoot, path: targetPath }, location));
      if (hit) {
        targetStatus = `overlaps:${hit.shellId}`;
      } else {
        const walked = walkPathState(rootBase(root, home, targetRoot), targetPath);
        targetStatus = walked.symlink ? 'invalid:symlink' : (walked.exists ? 'exists' : 'absent');
      }
    }
  }

  const shadows = detectShadowEntries({ root, home, shadowPaths, clientId: id });
  return {
    schema: 'ai-client-onboarding-detect/v1',
    workspaceRoot: root,
    presets: CLIENT_ONBOARDING_PRESETS,
    platforms: activePlatforms(clientMap),
    existingClients,
    clientExists,
    targetStatus,
    shadows,
    existingShellCount: existingOperableShells(clientMap).length
  };
}

/* ── Shared spec validation (used by preview and re-validated by apply) ─ */

function checkSpec({ root, home, clientMap, hosts, spec }) {
  const {
    clientId, displayName, platform, targetRoot, targetPath, shadowPaths, reloadHint
  } = spec;
  validateClientId(clientId);
  const name = normalizeDisplayName(displayName);
  if (typeof platform !== 'string' || !clientMap.platforms.includes(platform)) {
    throw fail('UNKNOWN_PLATFORM', String(platform ?? ''));
  }
  if (platform === clientId) throw fail('INVALID_PLATFORM', '委托客户端不能与所属平台同名');
  if (clientMap.clients.some((row) => row.client === clientId) || hosts.some((host) => host.name === `${clientId}.json`)) {
    throw fail('CLIENT_EXISTS', clientId);
  }
  if (!activePlatforms(clientMap).includes(platform)) throw fail('PLATFORM_NOT_ACTIVE', platform);
  if (targetRoot !== 'repo' && targetRoot !== 'user-home') throw fail('INVALID_TARGET', 'invalid-root');
  const tReason = clientPathReason(clientId, targetRoot, targetPath);
  if (tReason) throw fail('INVALID_TARGET', tReason);
  if (!Array.isArray(shadowPaths)) throw fail('INVALID_SHADOW', 'shadowPaths 必须是数组');
  const shadows = [];
  const seen = new Set();
  for (const item of shadowPaths) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) throw fail('INVALID_SHADOW', 'invalid-shape');
    const reason = clientPathReason(clientId, item.root, item.path);
    if (reason) throw fail('INVALID_SHADOW', reason);
    const key = `${item.root}:${item.path}`;
    if (seen.has(key)) throw fail('INVALID_SHADOW', 'duplicate');
    seen.add(key);
    shadows.push({ root: item.root, path: item.path });
  }
  if (reloadHint !== undefined && (typeof reloadHint !== 'string' || reloadHint.length > 200)) {
    throw fail('INVALID_REQUEST', 'reloadHint 必须是字符串且不超过 200 字');
  }
  const managed = managedLocations(hosts);
  const newTarget = { root: targetRoot, path: targetPath };
  for (const location of managed) {
    if (overlaps(newTarget, location)) {
      throw fail('TARGET_OVERLAP', `${targetRoot}:${targetPath} 与 ${location.shellId} 的 ${location.root}:${location.path} 重叠`);
    }
  }
  for (const shadow of shadows) {
    for (const location of managed) {
      if (overlaps(shadow, location)) {
        throw fail('SHADOW_OVERLAP', `${shadow.root}:${shadow.path} 与 ${location.shellId} 的 ${location.root}:${location.path} 重叠`);
      }
    }
    if (overlaps(shadow, newTarget)) {
      throw fail('SHADOW_OVERLAP', `${shadow.root}:${shadow.path} 与新客户端目标重叠`);
    }
  }
  for (let i = 0; i < shadows.length; i += 1) {
    for (let j = i + 1; j < shadows.length; j += 1) {
      if (overlaps(shadows[i], shadows[j])) throw fail('SHADOW_OVERLAP', '遮蔽路径互相重叠');
    }
  }
  if (walkPathState(rootBase(root, home, targetRoot), targetPath).symlink) throw fail('INVALID_TARGET', 'symlink');
  for (const shadow of shadows) {
    if (walkPathState(rootBase(root, home, shadow.root), shadow.path).symlink) throw fail('INVALID_SHADOW', 'symlink');
  }
  const descriptor = buildDelegatedDescriptor({
    clientId, displayName: name, platform, targetRoot, targetPath, shadows, reloadHint
  });
  const clientEntry = { client: clientId, platform, dispatch: 'delegated', status: 'active', displayName: name };
  const filesToWrite = [
    { root: 'repo', path: 'config/client-map.json', role: 'client-map' },
    { root: 'repo', path: `hosts/${clientId}.json`, role: 'host-descriptor' },
    ...ENTRY_ARTIFACTS.map((name) => ({ root: targetRoot, path: `${targetPath}/${name}`, role: 'skill' }))
  ];
  return {
    clientId,
    displayName: name,
    platform,
    targetRoot,
    targetPath,
    shadows,
    reloadHint: typeof reloadHint === 'string' ? reloadHint : '',
    descriptor,
    clientEntry,
    filesToWrite
  };
}

/* ── Hashing helpers for plan integrity ──────────────────────────────── */

function computeOnboardingBaseHashes(root) {
  const base = readBaseFileHashes(root);
  if (!base.clientMapExists) throw fail('CLIENT_MAP_INVALID', 'config/client-map.json 不存在');
  if (!base.sumsExists) throw fail('VERSION_CONFLICT', 'SHA256SUMS 不存在');
  return {
    clientMap: base.clientMap,
    sha256sums: base.sha256sums,
    hosts: base.hosts,
    workspaceHosts: workspaceHostsHash(root)
  };
}

/* ── Read-only preview plan ──────────────────────────────────────────── */

export function buildNewClientOnboardingPlan(options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) {
    throw fail('INVALID_REQUEST', 'input 必须是对象');
  }
  const {
    workspaceRoot, clientId, displayName, platform,
    targetRoot = 'repo', targetPath, shadowPaths = [],
    retireBlockingShadows = false, syncExistingShells = false, reloadHint, homeDir
  } = options;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) {
    throw fail('INVALID_REQUEST', 'workspaceRoot 必须是绝对路径');
  }
  const root = resolve(workspaceRoot);
  if (!existsSync(root) || !statSync(root).isDirectory()) {
    throw fail('INVALID_REQUEST', 'workspaceRoot 目录不存在');
  }
  const home = resolveHomeDir(homeDir);
  if (typeof retireBlockingShadows !== 'boolean' || typeof syncExistingShells !== 'boolean') {
    throw fail('INVALID_REQUEST', 'retireBlockingShadows 与 syncExistingShells 必须是布尔值');
  }
  const clientMap = loadClientMap(root);
  const hosts = readMergedHosts(root);
  const spec = checkSpec({
    root, home, clientMap, hosts,
    spec: {
      clientId,
      displayName: displayName === undefined || displayName === null ? clientId : displayName,
      platform,
      targetRoot,
      targetPath,
      shadowPaths,
      reloadHint
    }
  });
  const detectedShadows = detectShadowEntries({
    root, home, shadowPaths: spec.shadows, clientId: spec.clientId
  }).filter((row) => row.exists);
  const existingShells = existingOperableShells(clientMap);
  const baseHashes = computeOnboardingBaseHashes(root);
  const plan = {
    schema: 'architecture-manager-plan/v1',
    kind: 'client-onboarding',
    applyMode: 'confirmation-required',
    writePerformed: false,
    workspaceRoot: root,
    clientId: spec.clientId,
    displayName: spec.displayName,
    platform: spec.platform,
    targetRoot: spec.targetRoot,
    targetPath: spec.targetPath,
    shadowPaths: spec.shadows,
    retireBlockingShadows,
    syncExistingShells,
    reloadHint: spec.reloadHint,
    clientEntry: spec.clientEntry,
    descriptor: spec.descriptor,
    detectedShadows,
    filesToWrite: spec.filesToWrite,
    impact: {
      willResealAdapter: false,
      existingOperableShells: existingShells,
      syncExistingShells,
      retireBlockingShadows
    },
    baseHashes,
    homeDirSha256: sha256Hex(resolve(home).toLowerCase()),
    createdAt: new Date().toISOString()
  };
  plan.planSha256 = sha256Hex(stableStringify(plan));
  return plan;
}

/* ── Apply: backup, atomic writes, validate, bridge, rollback ───────── */

function runJsonPython(root, home, scriptRel, args, options = {}) {
  return runSharedJsonPython(root, home, resolvePythonBin(), scriptRel, args, options);
}

function evaluateValidate(root, home, clientId, options = {}) {
  const run = runJsonPython(root, home, 'tool/harness-adapters/projector.py',
    ['validate', '--only', clientId], { timeout: CHECK_TIMEOUT_MS });
  if (run.spawnError) return { ok: false, error: redactError({ code: 'PROJECTOR_SPAWN_FAILED', message: run.spawnError }, root, home) };
  const doc = run.doc;
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: `projector validate 输出不是合法 JSON（退出码 ${run.status}）` } };
  }
  if (doc.error) {
    const cause = doc.error.code ? `${doc.error.code}: ${doc.error.message || ''}`.trim() : String(doc.error.message || 'projector error');
    return { ok: false, error: redactError({ code: 'ONBOARDING_VALIDATE_FAILED', message: cause, cause: doc.error }, root, home) };
  }
  if (run.status !== 0 && run.status !== 1) {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: `projector validate 异常退出（退出码 ${run.status}）` } };
  }
  if (typeof doc.ok !== 'boolean' || !Array.isArray(doc.rows) || !Array.isArray(doc.shadows)) {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: 'projector validate 缺少 ok/rows/shadows' } };
  }
  if (doc.budget && doc.budget.pass === false) {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: '上下文预算硬上限未通过' } };
  }
  const descriptor = doc.descriptors && doc.descriptors[clientId];
  if (!descriptor || descriptor.shellId !== clientId || descriptor.dispatch !== 'delegated'
    || descriptor.activation?.status !== 'unverified') {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: `validate 未返回 ${clientId} 的未验证描述符` } };
  }
  const rows = doc.rows.filter((row) => row.shellId === clientId);
  if (rows.length === 0) {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: `validate 未返回 ${clientId} 的壳行` } };
  }
  if (rows.some((row) => row.status === 'local-tamper')) {
    return { ok: false, error: { code: 'ONBOARDING_VALIDATE_FAILED', message: `${clientId} 新壳被判定 local-tamper` } };
  }
  if (options.requireInSync === true) {
    const primary = rows.find((row) => row.role === 'primary');
    if (doc.ok !== true || !primary || primary.present !== true || primary.status !== 'in-sync') {
      return {
        ok: false,
        error: { code: 'ONBOARDING_VALIDATE_FAILED', message: `${clientId} 接入后 validate --only 未返回 in-sync` }
      };
    }
  }
  return {
    ok: true,
    okFlag: doc.ok,
    exitCode: run.status,
    sourceSha256: typeof doc.sourceSha256 === 'string' ? doc.sourceSha256 : null,
    rendererSha256: typeof doc.rendererSha256 === 'string' ? doc.rendererSha256 : null
  };
}

function runBridgeCheck(root, home, shellId) {
  return runSharedBridgeCheck(root, home, resolvePythonBin(), shellId);
}

function runBridgeApply(root, home, shellId, previewEnvelope, options = {}) {
  return runSharedBridgeApply(root, home, resolvePythonBin(), shellId, previewEnvelope, options);
}

function renderRepoShell(root, home, shellId, failCode) {
  const script = join(root, 'tool', 'harness-adapters', 'projector.py');
  if (!existsSync(script)) return { ok: false, error: { code: 'UNSUPPORTED_HOST', message: 'projector.py 不存在' } };
  const proc = runPythonScript(root, home, resolvePythonBin(), 'tool/harness-adapters/projector.py',
    ['render', '--shell', shellId], { timeout: 30000, maxBuffer: 4 * 1024 * 1024 });
  if (proc.spawnError || proc.status !== 0 || !proc.stdout?.trim()) {
    return { ok: false, error: redactError({ code: failCode, message: String(proc.error?.message || proc.stderr || 'render failed').slice(0, 300) }, root, home) };
  }
  let doc;
  try { doc = JSON.parse(proc.stdout); } catch {
    return { ok: false, error: { code: failCode, message: 'render 输出不是合法 JSON' } };
  }
  if (doc?.ok !== true || !Array.isArray(doc.artifacts)) {
    return { ok: false, error: { code: failCode, message: 'render 返回失败或缺少 artifacts' } };
  }
  const target = doc.target;
  if (!target || target.root !== 'repo' || typeof target.path !== 'string' || !target.path) {
    return { ok: false, error: { code: failCode, message: 'render 目标不是仓内壳' } };
  }
  try {
    assertSafeWorkspacePath(root, target.path);
  } catch {
    return { ok: false, error: { code: failCode, message: 'render 目标路径越出工作区' } };
  }
  const baseAbs = resolve(root, ...target.path.split('/'));
  const written = [];
  for (const artifact of doc.artifacts) {
    if (!artifact || typeof artifact.path !== 'string' || typeof artifact.content !== 'string') continue;
    if (relativePathReason(artifact.path)) {
      return { ok: false, error: { code: failCode, message: 'render 产物路径不合法' } };
    }
    const targetFile = resolve(baseAbs, ...artifact.path.split('/'));
    if (!targetFile.startsWith(baseAbs + (process.platform === 'win32' ? '\\' : '/'))) {
      return { ok: false, error: { code: failCode, message: 'render 产物路径越出目标目录' } };
    }
    try {
      assertSafeWorkspacePath(root, `${target.path}/${artifact.path}`);
    } catch {
      return { ok: false, error: { code: failCode, message: 'render 产物路径越出目标目录' } };
    }
    atomicWrite(targetFile, Buffer.from(artifact.content, 'utf8'));
    written.push(artifact.path);
  }
  return { ok: true, skipped: false, written, rendererSha256: doc.rendererSha256 };
}

function syncAmControlEntrySkills(root, home) {
  if (!existsSync(join(root, 'architecture-manager'))) return { ok: true, skipped: true, reason: 'architecture-manager absent' };
  return renderRepoShell(root, home, 'architecture-manager', 'AM_ENTRY_RENDER_FAILED');
}

function isRepoProjectedShell(root, home, shellId) {
  try {
    let hostAbs = join(root, 'hosts', `${shellId}.json`);
    if (!existsSync(hostAbs)) hostAbs = join(root, 'tool', 'harness-adapters', 'hosts', `${shellId}.json`);
    const desc = JSON.parse(readFileSync(hostAbs, 'utf8'));
    if (!Array.isArray(desc.targets) || desc.targets.length !== 1 || desc.targets[0]?.root !== 'repo') return false;
    if (existsSync(join(root, '.sunmao', 'receipts', `${shellId}.json`))) return false;
    if (existsSync(join(home, `.${shellId}`, 'harness-adapters', 'receipt.json'))) return false;
    return true;
  } catch {
    return false;
  }
}

function syncExistingShells(root, home, clientMap, newClientId) {
  const result = { applied: [], skipped: [], failed: [] };
  for (const shellId of existingOperableShells(clientMap)) {
    if (shellId === newClientId) continue;
    try {
      const check = runBridgeCheck(root, home, shellId);
      if (!check.ok) {
        if (check.error.code === 'VERSION_CONFLICT' && /local-tamper/i.test(check.error.message || '')) {
          // 仓内预渲染壳（如 starter 的 local/skills）没有用户回执，适配器重封后
          // rendererSha256 变化会被 project 判为 local-tamper；它是构建产物，可安全重渲染。
          if (isRepoProjectedShell(root, home, shellId)) {
            const rendered = renderRepoShell(root, home, shellId, 'SHELL_RENDER_FAILED');
            if (rendered.ok) result.applied.push({ shellId, status: 'in-sync', mode: 'render' });
            else result.failed.push({ shellId, error: rendered.error });
          } else {
            result.skipped.push({ shellId, reason: 'local-tamper' });
          }
        } else {
          result.failed.push({ shellId, error: check.error });
        }
        continue;
      }
      const machine = check.envelope.machine;
      const status = machine.from?.status || 'unknown';
      const risk = machine.riskFlags || {};
      if (status !== 'stale-upstream') {
        result.skipped.push({ shellId, reason: `status:${status}` });
        continue;
      }
      if (risk.overwriteTamper === true) {
        result.skipped.push({ shellId, reason: 'local-tamper' });
        continue;
      }
      if (risk.retireShadows === true) {
        result.skipped.push({ shellId, reason: 'requires-retire-shadows' });
        continue;
      }
      const applied = runBridgeApply(root, home, shellId, check.envelope, { retireShadows: false });
      if (applied.ok) result.applied.push({ shellId, status: applied.status });
      else result.failed.push({ shellId, error: applied.error });
    } catch (error) {
      result.failed.push({
        shellId,
        error: redactError({ code: error?.code || 'BRIDGE_APPLY_FAILED', message: String(error?.message || error) }, root, home)
      });
    }
  }
  return result;
}

export function applyNewClientOnboardingPlan(plan, options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) {
    throw fail('INVALID_REQUEST', 'options 必须是对象');
  }
  if (options.confirmed !== true) throw fail('CONFIRMATION_REQUIRED', '必须显式确认后才能接入');
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) throw fail('PLAN_PAYLOAD_MISMATCH', '缺少计划对象');
  if (plan.schema !== 'architecture-manager-plan/v1' || plan.kind !== 'client-onboarding') {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划类型不匹配');
  }
  const { planSha256, ...payload } = plan;
  if (typeof planSha256 !== 'string' || !HASH_RE.test(planSha256)
    || sha256Hex(stableStringify(payload)) !== planSha256) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划内容与指纹不一致，请重新预览');
  }
  if (typeof plan.workspaceRoot !== 'string' || !isAbsolute(plan.workspaceRoot)) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划缺少 workspaceRoot');
  }
  const root = resolve(plan.workspaceRoot);
  if (!existsSync(root) || !statSync(root).isDirectory()) throw fail('PLAN_PAYLOAD_MISMATCH', '工作区不存在');
  const home = resolveHomeDir(options.homeDir);
  if (typeof plan.homeDirSha256 !== 'string' || !HASH_RE.test(plan.homeDirSha256)
    || sha256Hex(resolve(home).toLowerCase()) !== plan.homeDirSha256) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '用户主目录已变化，请重新预览');
  }
  if ('retireBlockingShadows' in options && options.retireBlockingShadows !== undefined) {
    if (typeof options.retireBlockingShadows !== 'boolean'
      || options.retireBlockingShadows !== (plan.retireBlockingShadows === true)) {
      throw fail('PLAN_PAYLOAD_MISMATCH', 'retireBlockingShadows 与已确认计划不一致，请重新预览');
    }
  }
  if ('syncExistingShells' in options && options.syncExistingShells !== undefined) {
    if (typeof options.syncExistingShells !== 'boolean'
      || options.syncExistingShells !== (plan.syncExistingShells === true)) {
      throw fail('PLAN_PAYLOAD_MISMATCH', 'syncExistingShells 与已确认计划不一致，请重新预览');
    }
  }
  const retireBlockingShadows = plan.retireBlockingShadows === true;
  const syncExistingShellsFlag = plan.syncExistingShells === true;

  let currentHashes;
  try {
    currentHashes = computeOnboardingBaseHashes(root);
  } catch (error) {
    throw fail('PLAN_PAYLOAD_MISMATCH', `基础文件不可读：${error?.message || error}`);
  }
  const expectedHashes = plan.baseHashes || {};
  if (currentHashes.clientMap !== expectedHashes.clientMap
    || currentHashes.sha256sums !== expectedHashes.sha256sums
    || currentHashes.hosts !== expectedHashes.hosts
    || currentHashes.workspaceHosts !== expectedHashes.workspaceHosts) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '工作区基础文件已变化，请重新预览');
  }

  const clientMap = loadClientMap(root);
  const hosts = readMergedHosts(root);
  const spec = checkSpec({
    root, home, clientMap, hosts,
    spec: {
      clientId: plan.clientId,
      displayName: plan.displayName,
      platform: plan.platform,
      targetRoot: plan.targetRoot,
      targetPath: plan.targetPath,
      shadowPaths: plan.shadowPaths,
      reloadHint: plan.reloadHint
    }
  });
  const expectedImpact = {
    willResealAdapter: false,
    existingOperableShells: existingOperableShells(clientMap),
    syncExistingShells: plan.syncExistingShells === true,
    retireBlockingShadows: plan.retireBlockingShadows === true
  };
  if (stableStringify(spec.descriptor) !== stableStringify(plan.descriptor)
    || stableStringify(spec.clientEntry) !== stableStringify(plan.clientEntry)
    || stableStringify(spec.filesToWrite) !== stableStringify(plan.filesToWrite)
    || stableStringify(spec.shadows) !== stableStringify(plan.shadowPaths)
    || spec.displayName !== plan.displayName
    || stableStringify(expectedImpact) !== stableStringify(plan.impact)) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划内容与工作区校验结果不一致');
  }

  const clientId = spec.clientId;
  const displayName = spec.displayName;
  const platform = spec.platform;
  const targetRoot = spec.targetRoot;
  const targetPath = spec.targetPath;
  const clientMapPath = join(root, 'config', 'client-map.json');
  const sumsPath = join(root, 'tool', 'harness-adapters', 'SHA256SUMS');
  const hostPath = join(root, 'hosts', `${clientId}.json`);
  const hostsDir = join(root, 'hosts');
  const hostsDirBefore = existsSync(hostsDir);
  const receiptPath = join(root, '.sunmao', 'receipts', `${clientId}.json`);
  const receiptsDir = join(root, '.sunmao', 'receipts');
  const ownerPath = join(home, `.${clientId}`, 'harness-adapters', 'owner.json');
  const vaultDir = join(root, 'inbox', 'backup', 'harness-shell-vault', clientId);
  const captureFile = (abs) => {
    try { return existsSync(abs) ? readFileSync(abs) : null; } catch { return null; }
  };
  const originalClientMap = readFileSync(clientMapPath);
  const originalSums = readFileSync(sumsPath);
  const originalReceipt = captureFile(receiptPath);
  const originalOwner = captureFile(ownerPath);
  const vaultBefore = existsSync(vaultDir);
  const artifactBase = targetRoot === 'repo' ? root : home;
  const artifactFiles = ENTRY_ARTIFACTS.map((name) => {
    const rel = `${targetPath}/${name}`;
    const abs = join(artifactBase, ...rel.split('/'));
    return { rel, abs, before: captureFile(abs) };
  });
  const artifactDirs = [...new Set(artifactFiles.map((item) => dirname(item.abs)))];
  const targetDirAbs = join(artifactBase, ...targetPath.split('/'));
  const backupStamp = new Date().toISOString().replace(/[:.]/g, '-');
  const backupDir = uniqueBackupDir(root, 'client-onboarding', clientId, backupStamp);
  const backupAbs = join(root, ...backupDir.split('/'));
  const createdAt = new Date().toISOString();
  let backedUpShadows = [];
  try {
    mkdirSync(join(backupAbs, 'config'), { recursive: true });
    mkdirSync(join(backupAbs, 'tool', 'harness-adapters'), { recursive: true });
    writeFileSync(join(backupAbs, 'config', 'client-map.json'), originalClientMap);
    writeFileSync(join(backupAbs, 'tool', 'harness-adapters', 'SHA256SUMS'), originalSums);
    // QA-BOOT-01: byte-exact backup of every blocking home shadow before the
    // bridge --retire-shadows call can remove it.
    const shadowBackup = backupHomeShadows({ root, home, backupAbs, shadows: spec.shadows, includeClientId: false });
    backedUpShadows = shadowBackup.entries;
    const backupMeta = {
      schema: 'ai-client-onboarding-backup/v1',
      clientId,
      createdAt,
      files: {
        'config/client-map.json': sha256Hex(originalClientMap),
        'tool/harness-adapters/SHA256SUMS': sha256Hex(originalSums)
      },
      homeShadows: backedUpShadows
    };
    if (shadowBackup.skipped.length) backupMeta.skippedHomeShadows = shadowBackup.skipped;
    writeFileSync(join(backupAbs, 'backup.json'), jsonText(backupMeta), 'utf8');
  } catch (error) {
    try { rmSync(backupAbs, { recursive: true, force: true }); } catch { /* ignore cleanup failure */ }
    if (error?.code === 'SHADOW_BACKUP_FAILED') throw fail('SHADOW_BACKUP_FAILED', redactPaths(String(error.message).replace(/^SHADOW_BACKUP_FAILED:\s*/, ''), root, home));
    if (error?.code === 'WORKSPACE_PATH_UNSAFE') throw error;
    throw fail('SHADOW_BACKUP_FAILED', redactPaths(`主目录遮蔽备份失败：${error?.message || error}`, root, home));
  }

  const steps = {
    clientMap: { ok: false },
    descriptor: { ok: false },
    reseal: { ok: false },
    validate: { ok: false },
    clientApply: { ok: false, skipped: false },
    existingShellsSync: { applied: [], skipped: [], failed: [] }
  };

  const rollback = () => {
    const problems = [];
    try { atomicWrite(clientMapPath, originalClientMap); } catch (error) { problems.push(redactPaths(`client-map: ${error.message}`, root, home)); }
    try { if (existsSync(hostPath)) unlinkSync(hostPath); } catch (error) { problems.push(redactPaths(`host descriptor: ${error.message}`, root, home)); }
    try {
      if (!hostsDirBefore && existsSync(hostsDir) && readdirSync(hostsDir).length === 0) rmdirSync(hostsDir);
    } catch (error) { problems.push(redactPaths(`hosts dir: ${error?.message || error}`, root, home)); }
    try {
      if (originalReceipt === null) {
        if (existsSync(receiptPath)) unlinkSync(receiptPath);
      } else {
        atomicWrite(receiptPath, originalReceipt);
      }
      if (existsSync(receiptsDir) && readdirSync(receiptsDir).length === 0) rmdirSync(receiptsDir);
    } catch (error) { problems.push(redactPaths(`receipt: ${error?.message || error}`, root, home)); }
    try {
      if (originalOwner === null) {
        if (existsSync(ownerPath)) unlinkSync(ownerPath);
        const ownerDir = dirname(ownerPath);
        if (existsSync(ownerDir) && readdirSync(ownerDir).length === 0) rmdirSync(ownerDir);
      } else {
        atomicWrite(ownerPath, originalOwner);
      }
    } catch (error) { problems.push(redactPaths(`owner record: ${error?.message || error}`, root, home)); }
    try {
      if (!vaultBefore && existsSync(vaultDir)) rmSync(vaultDir, { recursive: true, force: true });
    } catch (error) { problems.push(redactPaths(`vault: ${error?.message || error}`, root, home)); }
    for (const item of artifactFiles) {
      try {
        if (item.before === null) {
          if (existsSync(item.abs)) unlinkSync(item.abs);
        } else {
          atomicWrite(item.abs, item.before);
        }
      } catch (error) { problems.push(redactPaths(`artifact ${item.rel}: ${error?.message || error}`, root, home)); }
    }
    for (const dir of [...artifactDirs, targetDirAbs]) {
      try {
        if (existsSync(dir) && readdirSync(dir).length === 0) rmdirSync(dir);
      } catch { /* ignore non-empty or transient dir cleanup */ }
    }
    if (backedUpShadows.length) {
      const shadowRestore = restoreShadowBackups({ home, backupAbs, entries: backedUpShadows });
      for (const failure of shadowRestore.rollbackErrors) {
        problems.push(redactPaths(`home-shadows ${failure.path || ''}: ${failure.message}`, root, home));
      }
    }
    return problems;
  };

  const buildResult = (ok, error, rolledBack, rollbackProblems = []) => ({
    ok,
    schema: 'ai-client-onboarding-result/v1',
    kind: 'client-onboarding',
    clientId,
    displayName,
    platform,
    targetRoot,
    targetPath,
    writePerformed: !rolledBack,
    rolledBack,
    ...(rollbackProblems.length ? { rollbackProblems } : {}),
    backupDir,
    backedUpShadows,
    retireBlockingShadows,
    syncExistingShells: syncExistingShellsFlag,
    steps,
    activationCard: buildActivationCard({
      workspaceRoot: root,
      client: clientId,
      platform,
      dispatch: 'delegated',
      status: 'active',
      activationStatus: 'unverified',
      descriptorPresent: existsSync(hostPath)
    }),
    error: error ? redactError(error, root, home) : null,
    recordedAt: new Date().toISOString()
  });

  try {
    // Step 1: update config/client-map.json (+1 delegated client)
    try {
      const rawDoc = JSON.parse(originalClientMap.toString('utf8').replace(/^\uFEFF/, ''));
      rawDoc.clients = Array.isArray(rawDoc.clients) ? rawDoc.clients : [];
      rawDoc.clients.push({ ...spec.clientEntry });
      const validated = validateClientMap(rawDoc);
      atomicWrite(clientMapPath, Buffer.from(`${JSON.stringify(validated, null, 2)}\n`, 'utf8'));
      steps.clientMap = { ok: true };
    } catch (error) {
      steps.clientMap = { ok: false, error: { code: error?.code || 'CLIENT_MAP_WRITE_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      throw fail('ONBOARDING_STEP_FAILED', `client-map: ${error.message}`);
    }
    // Step 2: write host descriptor
    try {
      atomicWrite(hostPath, Buffer.from(`${JSON.stringify(spec.descriptor, null, 2)}\n`, 'utf8'));
      steps.descriptor = { ok: true };
    } catch (error) {
      steps.descriptor = { ok: false, error: { code: 'DESCRIPTOR_WRITE_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      throw fail('ONBOARDING_STEP_FAILED', `descriptor: ${error.message}`);
    }
    // Step 3: workspace-local descriptor stays outside the sealed engine package;
    // SHA256SUMS is intentionally left byte-identical.
    try {
      const sumsText = readFileSync(sumsPath, 'utf8');
      steps.reseal = { ok: true, skipped: true, sha256: sha256Hex(Buffer.from(sumsText, 'utf8')) };
    } catch (error) {
      steps.reseal = { ok: false, error: { code: 'RESEAL_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      throw fail('ONBOARDING_STEP_FAILED', `reseal: ${error.message}`);
    }
    // Step 4: projector.py validate must be free of descriptor/digest/budget errors
    const validation = evaluateValidate(root, home, clientId);
    if (!validation.ok) {
      steps.validate = { ok: false, error: validation.error };
      const problems = rollback();
      return buildResult(false, {
        code: 'ONBOARDING_VALIDATE_FAILED',
        message: validation.error?.message || 'projector validate 未通过'
      }, problems.length === 0, problems);
    }
    steps.validate = {
      ok: true,
      okFlag: validation.okFlag,
      exitCode: validation.exitCode,
      sourceSha256: validation.sourceSha256,
      rendererSha256: validation.rendererSha256
    };
  } catch (error) {
    const problems = rollback();
    return buildResult(false, {
      code: error?.code || 'ONBOARDING_STEP_FAILED',
      message: String(error?.message || error)
    }, problems.length === 0, problems);
  }

  // Step 5: apply the new client through the environment bridge
  const check = runBridgeCheck(root, home, clientId);
  if (!check.ok) {
    steps.clientApply = { ok: false, skipped: false, error: check.error };
  } else {
    const riskFlags = check.envelope.machine.riskFlags || {};
    const retire = retireBlockingShadows === true && riskFlags.retireShadows === true;
    const applied = runBridgeApply(root, home, clientId, check.envelope, { retireShadows: retire });
    steps.clientApply = applied.ok
      ? { ok: true, skipped: false, status: applied.status, retiredShadows: retire }
      : { ok: false, skipped: false, error: applied.error };
  }

  // Roll back steps 1-3 cleanly whenever step 5 fails so no half-applied client remains.
  if (!steps.clientApply.ok) {
    const problems = rollback();
    return buildResult(false, steps.clientApply.error || {
      code: 'CLIENT_APPLY_FAILED',
      message: '新客户端应用未完成'
    }, problems.length === 0, problems);
  }

  // SEC-07: immediately prove the onboarded shell is in-sync via --only validation.
  const postValidate = evaluateValidate(root, home, clientId, { requireInSync: true });
  if (!postValidate.ok) {
    steps.validatePostApply = { ok: false, error: postValidate.error };
    const problems = rollback();
    return buildResult(false, postValidate.error, problems.length === 0, problems);
  }
  steps.validatePostApply = {
    ok: true,
    okFlag: postValidate.okFlag,
    exitCode: postValidate.exitCode,
    sourceSha256: postValidate.sourceSha256,
    rendererSha256: postValidate.rendererSha256
  };

  // Step 6: optionally refresh other stale operable shells without risk flags
  if (syncExistingShellsFlag) {
    const updatedMap = loadClientMap(root);
    steps.existingShellsSync = syncExistingShells(root, home, updatedMap, clientId);
    steps.amControlEntrySkills = syncAmControlEntrySkills(root, home);
  }

  return buildResult(true, null, false);
}
