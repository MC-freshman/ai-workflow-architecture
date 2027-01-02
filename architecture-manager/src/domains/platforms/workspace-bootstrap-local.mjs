// First-launch one-click local platform bootstrap:
//   detect (read-only) -> buildLocalBootstrapPlan (read-only) -> applyLocalBootstrapPlan (confirmed write).
//
// It finds the host Python, parses the bundled standard starter shell
// (src/runtime/starter-shell), probes installed AI clients (including
// codebuddy, always reported with ~/ evidence), builds one lightweight local
// mother platform (default id "local", no WSL / software binding) and claims
// shell entry skills for every selected client. Any failure after the first
// write rolls back every modified byte; the backup directory is retained.
//
// Pure Node, shell:false, explicit timeouts, Windows/NTFS case-insensitive safe.
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, realpathSync, rmSync, rmdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateClientMap } from '../../core/client-map.mjs';
import { buildActivationCard } from './multi-end-doctor.mjs';
import {
  HASH_RE, CLIENT_ID_RE,
  fail, resolveHomeDir, expandHome, pathInside, assertSafeWorkspacePath,
  relativePathReason, namespaceReason, safeSkillPrimary, safeDotNamespace,
  overlaps, walkPathState, validateClientId, validatePlatformId, normalizeDisplayName
} from './shared/path-safety.mjs';
import { redactHome, redactPaths, redactError } from './shared/redaction.mjs';
import {
  sha256Hex, stableStringify, readJsonText, jsonText, listTreeFiles, treeHash,
  readBaseFileHashes, readHostsLight, readHostsStrict, resealSha256sumsText,
  createWorkspaceTransaction, uniqueBackupDir
} from './shared/fs-atomic.mjs';
import { inspectShadow, backupHomeShadows, restoreShadowBackups } from './shared/shadow-backup.mjs';
import {
  CHECK_TIMEOUT_MS, probePython, runJsonPython, runBridgeCheck, runBridgeApply,
  isWindowsStorePythonAlias, pathEntries
} from './shared/python-runner.mjs';
import {
  CLIENT_PROFILES, CLIENT_PROFILE_BY_ID, ENTRY_NAMES, buildDelegatedDescriptor
} from './shared/client-presets.mjs';

const MODULE_DIR = dirname(fileURLToPath(import.meta.url));
const DEFAULT_STARTER_ROOT = resolve(MODULE_DIR, '..', '..', 'runtime', 'starter-shell');

const ENTRIES = {
  wf: { description: '调用共享工作流（/wf）。', command: 'dispatch --mode workflow --ident <workflow-id>' },
  wfa: { description: '以专家模式调用共享流程（/wfa）。', command: 'dispatch --mode agent --ident <expert-id>' },
  wfat: { description: '召唤专家团执行任务（/wfat）。', command: 'dispatch --mode team --ident <team-id>' }
};
const REQUIRED_STARTER_FILES = [
  'config/client-map.json',
  'local/bridge.json',
  'local/bridge/runner-config.json',
  'local/bridge/capabilities.json',
  'hosts/local.json',
  'skills/wf/SKILL.md',
  'skills/wfa/SKILL.md',
  'skills/wfat/SKILL.md'
];

const PROFILE_BY_ID = CLIENT_PROFILE_BY_ID;

/* ── Starter shell (bundled, immutable template) ─────────────────────── */

export function verifyStarterShell(starterRoot = DEFAULT_STARTER_ROOT) {
  const root = resolve(starterRoot);
  const manifestPath = join(root, 'manifest.json');
  if (!existsSync(manifestPath)) throw fail('STARTER_SHELL_INVALID', '缺少 manifest.json');
  let manifest;
  try {
    manifest = readJsonText(manifestPath);
  } catch (error) {
    throw fail('STARTER_SHELL_INVALID', `manifest.json 不可读：${error?.message || error}`);
  }
  if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)
    || manifest.schema !== 'ai-starter-shell/v1'
    || typeof manifest.platformId !== 'string' || !manifest.platformId
    || !HASH_RE.test(manifest.adapterSourceSha256 || '')
    || !HASH_RE.test(manifest.adapterRendererSha256 || '')
    || !manifest.files || typeof manifest.files !== 'object' || Array.isArray(manifest.files)) {
    throw fail('STARTER_SHELL_INVALID', 'manifest.json 结构不合法');
  }
  const problems = [];
  for (const rel of REQUIRED_STARTER_FILES) {
    if (!Object.prototype.hasOwnProperty.call(manifest.files, rel)) problems.push(`missing:${rel}`);
  }
  const files = {};
  for (const rel of Object.keys(manifest.files).sort()) {
    if (typeof rel !== 'string' || !rel || rel.startsWith('/') || rel.includes('\\') || rel.split('/').some((part) => !part || part === '.' || part === '..')) {
      problems.push(`invalid-path:${rel}`);
      continue;
    }
    const digest = manifest.files[rel];
    if (typeof digest !== 'string' || !HASH_RE.test(digest)) { problems.push(`invalid-hash:${rel}`); continue; }
    const abs = join(root, ...rel.split('/'));
    if (!existsSync(abs) || !statSync(abs).isFile()) { problems.push(`missing-file:${rel}`); continue; }
    const bytes = readFileSync(abs);
    if (sha256Hex(bytes) !== digest) { problems.push(`digest-mismatch:${rel}`); continue; }
    files[rel] = bytes;
  }
  if (problems.length) throw fail('STARTER_SHELL_INVALID', problems.join(', '));
  return {
    root,
    manifest,
    manifestSha256: sha256Hex(readFileSync(manifestPath)),
    files
  };
}

function starterText(starter, rel) {
  if (!starter.files[rel]) throw fail('STARTER_SHELL_INVALID', `缺少模板文件 ${rel}`);
  return starter.files[rel].toString('utf8');
}

/* ── Workspace state inspection (read-only) ──────────────────────────── */

function platformConfigInfo(root, platformId) {
  if (typeof platformId !== 'string' || !CLIENT_ID_RE.test(platformId)) return { usable: false, runnerConfig: null };
  const base = resolve(root, platformId);
  if (!pathInside(base, root)) return { usable: false, runnerConfig: null };
  const bridge = join(base, 'bridge.json');
  if (!existsSync(bridge) || !statSync(bridge).isFile()) return { usable: false, runnerConfig: null };
  for (const name of ['runner-config.json', `${platformId}-config.json`]) {
    const candidate = join(base, 'bridge', name);
    if (existsSync(candidate) && statSync(candidate).isFile()) return { usable: true, runnerConfig: name };
  }
  return { usable: false, runnerConfig: null };
}

function inspectWorkspaceState(root) {
  const mapPath = join(root, 'config', 'client-map.json');
  if (!existsSync(mapPath)) {
    return {
      workspaceMode: 'empty',
      clientMap: { present: false, valid: false, platforms: [], error: null },
      declaredPlatforms: [],
      usablePlatforms: [],
      missingPlatforms: [],
      clientMapDoc: null
    };
  }
  let raw = null;
  let parsed = null;
  let valid = false;
  let error = null;
  try {
    raw = readFileSync(mapPath);
    parsed = JSON.parse(raw.toString('utf8').replace(/^\uFEFF/, ''));
  } catch (failure) {
    error = String(failure?.message || failure);
  }
  if (parsed && !error) {
    try {
      parsed = validateClientMap(parsed);
      valid = true;
    } catch (failure) {
      error = String(failure?.message || failure);
    }
  }
  const declared = parsed && Array.isArray(parsed.platforms)
    ? parsed.platforms.filter((item) => typeof item === 'string' && CLIENT_ID_RE.test(item))
    : [];
  const usablePlatforms = [];
  for (const item of declared) {
    const info = platformConfigInfo(root, item);
    if (info.usable) usablePlatforms.push(item);
  }
  const missingPlatforms = declared.filter((item) => !usablePlatforms.includes(item));
  return {
    workspaceMode: usablePlatforms.length > 0 ? 'ready' : 'missing-platforms',
    clientMap: { present: true, valid, platforms: declared, error },
    declaredPlatforms: declared,
    usablePlatforms,
    missingPlatforms,
    clientMapDoc: valid ? parsed : null
  };
}

function workspaceAdapterIdentity(root) {
  const adapterDir = join(root, 'tool', 'harness-adapters');
  const sourceDir = join(adapterDir, 'source');
  const sumsPath = join(adapterDir, 'SHA256SUMS');
  const rulesPath = join(sourceDir, 'entry-rules.md');
  if (!existsSync(sumsPath)) throw fail('MISSING_HARNESS_ADAPTER', 'tool/harness-adapters/SHA256SUMS 不存在');
  if (!existsSync(rulesPath)) throw fail('MISSING_HARNESS_ADAPTER', 'tool/harness-adapters/source/entry-rules.md 不存在');
  const sourceFiles = listTreeFiles(sourceDir);
  if (!sourceFiles.length) throw fail('MISSING_HARNESS_ADAPTER', 'tool/harness-adapters/source 为空');
  const sourceMap = {};
  for (const { abs, rel } of sourceFiles.slice().sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0))) {
    sourceMap[rel] = sha256Hex(readFileSync(abs));
  }
  const ordered = {};
  for (const key of Object.keys(sourceMap).sort()) ordered[key] = sourceMap[key];
  const coreManifest = {};
  for (const name of ['projector.py', 'install_transaction.py', 'manifest.json']) {
    const abs = join(adapterDir, name);
    if (!existsSync(abs)) throw fail('MISSING_HARNESS_ADAPTER', `tool/harness-adapters/${name} 不存在`);
    coreManifest[name] = sha256Hex(readFileSync(abs));
  }
  for (const key of Object.keys(ordered)) coreManifest[`source/${key}`] = ordered[key];
  const orderedCore = {};
  for (const key of Object.keys(coreManifest).sort()) orderedCore[key] = coreManifest[key];
  const coreRendererSha256 = sha256Hex(Buffer.from(JSON.stringify(orderedCore), 'utf8'));
  return {
    sourceSha256: sha256Hex(Buffer.from(JSON.stringify(ordered), 'utf8')),
    rendererSha256: coreRendererSha256,
    coreRendererSha256,
    packageSha256: sha256Hex(readFileSync(sumsPath)),
    rules: readFileSync(rulesPath, 'utf8')
  };
}

function computeLocalBootstrapBaseHashes(root, platformId) {
  const base = readBaseFileHashes(root);
  const hashes = {
    clientMap: base.clientMap,
    sha256sums: base.sha256sums,
    hosts: base.hosts,
    platformTree: treeHash(join(root, platformId)),
    adapterSourceSha256: null,
    adapterRendererSha256: null
  };
  try {
    const identity = workspaceAdapterIdentity(root);
    hashes.adapterSourceSha256 = identity.sourceSha256;
    hashes.adapterRendererSha256 = identity.rendererSha256;
  } catch {
    hashes.adapterSourceSha256 = null;
    hashes.adapterRendererSha256 = null;
  }
  return hashes;
}

/* ── Python and installed client probes ──────────────────────────────── */

function publicPython(probe, home) {
  if (!probe || !probe.found) {
    return {
      found: false,
      executable: null,
      version: null,
      versionString: null,
      supported: false,
      preferred: false,
      candidates: [],
      reason: probe?.reason || '未找到 Python'
    };
  }
  return {
    found: true,
    executable: redactHome(probe.executable, home),
    version: probe.version,
    versionString: probe.versionString,
    supported: probe.supported === true,
    preferred: probe.preferred === true,
    candidates: (probe.candidates || []).map((item) => ({
      executable: redactHome(item.executable, home),
      versionString: item.versionString,
      supported: item.supported === true,
      preferred: item.preferred === true
    })),
    reason: probe.reason || null
  };
}

function findOnPath(env, commands) {
  const dirs = pathEntries(env);
  const suffixes = process.platform === 'win32' ? ['', '.exe', '.cmd', '.ps1', '.bat'] : [''];
  for (const command of commands) {
    for (const dir of dirs) {
      for (const suffix of suffixes) {
        const candidate = join(dir, `${command}${suffix}`);
        try {
          if (existsSync(candidate) && statSync(candidate).isFile()) return command;
        } catch {
          // ignore unreadable PATH entry
        }
      }
    }
  }
  return null;
}

function detectInstalledClients({ workspaceRoot, homeDir, env = {}, installedProber } = {}) {
  const rows = [];
  if (typeof installedProber === 'function') {
    const produced = installedProber({ workspaceRoot, homeDir, env });
    const list = Array.isArray(produced) ? produced : [];
    const detected = new Map();
    for (const item of list) {
      if (typeof item === 'string' && CLIENT_ID_RE.test(item)) detected.set(item, [{ kind: 'probe', location: item }]);
      else if (item && typeof item === 'object' && typeof item.id === 'string' && CLIENT_ID_RE.test(item.id)) {
        const evidence = Array.isArray(item.evidence) && item.evidence.length
          ? item.evidence.map((entry) => ({
            kind: typeof entry?.kind === 'string' ? entry.kind : 'probe',
            location: typeof entry?.location === 'string' ? entry.location : item.id
          }))
          : [{ kind: 'probe', location: item.id }];
        detected.set(item.id, evidence);
      }
    }
    const ordered = [];
    for (const profile of CLIENT_PROFILES) ordered.push(profile.id);
    for (const id of detected.keys()) if (!ordered.includes(id)) ordered.push(id);
    for (const id of ordered) {
      const profile = PROFILE_BY_ID.get(id);
      const targetPath = profile?.targetPath || `${id}/skills`;
      const shadows = (profile?.shadows || []).map((item) => ({ ...item }));
      rows.push({
        id,
        displayName: profile?.displayName || id,
        presetKey: profile ? id : null,
        detected: detected.has(id),
        evidence: detected.get(id) || [],
        targetPath,
        shadows: shadows.map((item) => ({ ...item, displayPath: item.root === 'user-home' ? redactHome(join(homeDir, ...item.path.split('/')), homeDir) : item.path })),
        reloadHint: profile?.reloadHint || '',
        selected: detected.has(id)
      });
    }
    return rows;
  }
  for (const profile of CLIENT_PROFILES) {
    const evidence = [];
    for (const marker of profile.homeMarkers) {
      const state = walkPathState(homeDir, marker);
      if (state.exists) evidence.push({ kind: 'home', location: redactHome(join(homeDir, ...marker.split('/')), homeDir) });
    }
    const onPath = findOnPath(env, profile.pathCommands);
    if (onPath) evidence.push({ kind: 'path', location: onPath });
    for (const marker of profile.workspaceMarkers) {
      const state = walkPathState(workspaceRoot, marker);
      if (state.exists) evidence.push({ kind: 'workspace', location: marker });
    }
    const shadows = profile.shadows.map((item) => ({
      ...item,
      displayPath: item.root === 'user-home' ? redactHome(join(homeDir, ...item.path.split('/')), homeDir) : item.path
    }));
    rows.push({
      id: profile.id,
      displayName: profile.displayName,
      presetKey: profile.id,
      detected: evidence.length > 0,
      evidence,
      targetPath: profile.targetPath,
      shadows,
      reloadHint: profile.reloadHint,
      selected: evidence.length > 0
    });
  }
  return rows;
}

function detectBlockingShadows(homeDir, clientIds) {
  const result = [];
  for (const clientId of clientIds) {
    const profile = PROFILE_BY_ID.get(clientId);
    if (!profile) continue;
    for (const shadow of profile.shadows) {
      if (shadow.root !== 'user-home') continue;
      const row = inspectShadow({ baseAbs: homeDir, rootKind: shadow.root, path: shadow.path, clientId });
      if (row.exists || row.symlink) {
        result.push({
          clientId,
          root: shadow.root,
          path: shadow.path,
          displayPath: redactHome(join(homeDir, ...shadow.path.split('/')), homeDir),
          symlink: row.symlink,
          borrowedClient: row.borrowedClient
        });
      }
    }
  }
  return result;
}

/* ── Read-only detect ────────────────────────────────────────────────── */

export function detectLocalBootstrapState(options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) {
    throw fail('INVALID_REQUEST', 'input 必须是对象');
  }
  const { workspaceRoot } = options;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) {
    throw fail('INVALID_REQUEST', 'workspaceRoot 必须是绝对路径');
  }
  const root = resolve(workspaceRoot);
  if (!existsSync(root) || !statSync(root).isDirectory()) throw fail('INVALID_REQUEST', 'workspaceRoot 目录不存在');
  const home = resolveHomeDir(options.homeDir);
  const env = options.env && typeof options.env === 'object' ? options.env : process.env;
  const starterRoot = options.starterShellRoot || DEFAULT_STARTER_ROOT;
  let starter;
  try {
    const verified = verifyStarterShell(starterRoot);
    const problems = [];
    if (existsSync(join(root, 'tool', 'harness-adapters', 'SHA256SUMS'))) {
      try {
        const identity = workspaceAdapterIdentity(root);
        if (verified.manifest.adapterSourceSha256 !== identity.sourceSha256) problems.push('adapter-source-drift');
        if (verified.manifest.adapterRendererSha256 !== identity.rendererSha256) problems.push('adapter-renderer-drift');
      } catch (error) {
        problems.push(`adapter-identity-error:${String(error?.code || error?.message || error)}`);
      }
    }
    starter = {
      ok: problems.length === 0,
      manifestSha256: verified.manifestSha256,
      adapterSourceSha256: verified.manifest.adapterSourceSha256,
      adapterRendererSha256: verified.manifest.adapterRendererSha256,
      platformId: verified.manifest.platformId,
      files: Object.keys(verified.files).length,
      problems
    };
  } catch (error) {
    starter = { ok: false, manifestSha256: null, platformId: null, files: 0, problems: [String(error?.message || error)] };
  }
  const workspace = inspectWorkspaceState(root);
  const rawPython = typeof options.pythonProber === 'function'
    ? options.pythonProber({ workspaceRoot: root, homeDir: home, env })
    : probePython({ env });
  const python = publicPython(rawPython, home);
  const clients = detectInstalledClients({
    workspaceRoot: root,
    homeDir: home,
    env,
    installedProber: options.installedProber
  });
  const shadows = [];
  for (const client of clients) {
    for (const shadow of client.shadows) {
      if (shadow.root !== 'user-home') continue;
      const row = inspectShadow({ baseAbs: home, rootKind: shadow.root, path: shadow.path, clientId: client.id });
      if (row.exists || row.symlink) shadows.push({
        clientId: client.id,
        root: shadow.root,
        path: shadow.path,
        displayPath: shadow.displayPath,
        symlink: row.symlink,
        borrowedClient: row.borrowedClient
      });
    }
  }
  return {
    schema: 'ai-local-bootstrap-detect/v1',
    workspaceRoot: root,
    workspaceMode: workspace.workspaceMode,
    clientMap: workspace.clientMap,
    declaredPlatforms: workspace.declaredPlatforms,
    usablePlatforms: workspace.usablePlatforms,
    missingPlatforms: workspace.missingPlatforms,
    requiresResetMissing: workspace.workspaceMode === 'missing-platforms',
    python,
    clients,
    blockingShadows: shadows,
    starter
  };
}

/* ── Render helpers (mirror tool/harness-adapters/projector.py) ──────── */

function renderSkill(entry, { platform, client, dispatch, sourceText, sourceSha, rendererSha, descriptorSha }) {
  const meta = ENTRIES[entry];
  const lines = [
    '---',
    `name: ${entry}`,
    `description: "${meta.description}"`,
    '---',
    '',
    `# ${entry} 入口（生成物，勿手改）`,
    '',
    'generated: true',
    'adapterSourceId: harness-adapters',
    `platform: ${platform}`,
    `client: ${client}`,
    `dispatch: ${dispatch}`,
    `sourceSha256: ${sourceSha}`,
    `coreRendererSha256: ${rendererSha}`,
    `descriptorSha256: ${descriptorSha}`,
    `rendererSha256: ${rendererSha}`,
    '',
    `来源标记：\`[client:${client}]\``,
    '',
    `本入口参数：\`${meta.command} --end ${platform} --project <id> --objective <任务> --client ${client}\`。`,
    '',
    sourceText.replace(/\n+$/, ''),
    ''
  ];
  return lines.join('\n');
}

function rollbackBaseFromHost(host) {
  const slot = host?.rollbackSlot;
  if (slot && slot.root === 'repo' && typeof slot.path === 'string') {
    const index = slot.path.lastIndexOf('/');
    if (index > 0) return slot.path.slice(0, index);
  }
  return '.sunmao/backup/harness-shell-vault';
}

function rollbackSlotFor(host, shellId) {
  return { root: 'repo', path: `${rollbackBaseFromHost(host)}/${shellId}` };
}

function buildLocalDescriptor(starter, { platformId, displayName }) {
  const host = JSON.parse(starterText(starter, 'hosts/local.json'));
  const targetPath = `${platformId}/skills`;
  const notesText = host.activation?.signal || '';
  return {
    shellId: platformId,
    client: platformId,
    platform: platformId,
    dispatch: 'runnable',
    targets: [{ root: 'repo', path: targetPath, role: 'primary' }],
    projection: { forms: ['skill'], artifacts: ENTRY_NAMES.map((name) => `${name}/SKILL.md`) },
    writeSet: ENTRY_NAMES.map((name) => ({ root: 'repo', path: `${targetPath}/${name}/SKILL.md` })),
    preflight: [{ id: 'frontmatter', rule: '统一补齐 YAML frontmatter', blocking: false }],
    shadowPaths: [],
    rollbackSlot: rollbackSlotFor(host, platformId),
    reload: { kind: 'new-session', hint: `新开会话并核对工作区 ${targetPath} 独立入口与来源标记` },
    activation: {
      signal: (`新会话由 /wf、/wfa 或 /wfat 产生 ${platformId}/runtime/runs 证据且 objective 带 [client:${platformId}]`) || notesText,
      status: 'unverified'
    }
  };
}

function validateSelectedClientIds(rawSelected, platformId) {
  if (!Array.isArray(rawSelected)) throw fail('INVALID_REQUEST', 'selectedClients 必须是数组');
  const selectedClientIds = [];
  const seenClients = new Set();
  for (const item of rawSelected) {
    validateClientId(item);
    if (item === platformId) throw fail('INVALID_PLATFORM', '委托客户端不能与所属平台同名');
    if (seenClients.has(item)) throw fail('INVALID_CLIENT_ID', `重复的客户端 ID：${item}`);
    seenClients.add(item);
    selectedClientIds.push(item);
  }
  return selectedClientIds;
}

function validateDescriptorNamespaces(state, platformId) {
  for (const [shellId, descriptor] of Object.entries(state.descriptors)) {
    if (shellId === platformId) continue;
    const primary = descriptor.targets.find((item) => item.role === 'primary');
    const reason = safeSkillPrimary(primary?.path, shellId);
    if (reason) throw fail('INVALID_TARGET', `${shellId} 目标路径不合法：${reason}`);
    for (const shadow of descriptor.shadowPaths) {
      const shadowReason = namespaceReason(shadow.root, shadow.path);
      if (shadowReason) throw fail('INVALID_SHADOW', `${shellId} 遮蔽路径不合法：${shadowReason}`);
      if (shadow.root === 'user-home') {
        const lower = shadow.path.toLowerCase();
        const idLower = shellId.toLowerCase();
        if (!lower.startsWith(`${idLower}/`) && !lower.startsWith(`.${idLower}/`) && !safeDotNamespace(shadow.path)) {
          throw fail('INVALID_SHADOW', `${shellId} 遮蔽路径不在命名空间内`);
        }
      }
    }
  }
  const managed = state.targetPaths;
  for (let i = 0; i < managed.length; i += 1) {
    for (let j = i + 1; j < managed.length; j += 1) {
      if (overlaps(managed[i], managed[j])) {
        throw fail('TARGET_OVERLAP', `${managed[i].shellId} 与 ${managed[j].shellId} 的目标路径重叠`);
      }
    }
  }
}

function assertBootstrapBasePathsSafe(root, platformId) {
  for (const rel of [
    'config',
    'tool/harness-adapters',
    'tool/harness-adapters/hosts',
    platformId,
    'inbox/backup',
    '.sunmao/backup'
  ]) assertSafeWorkspacePath(root, rel);
}

function assertBootstrapStatePathsSafe(root, state, platformId) {
  for (const target of state.skillTargets) {
    assertSafeWorkspacePath(root, target.targetPath);
    for (const entry of ENTRY_NAMES) {
      assertSafeWorkspacePath(root, `${target.targetPath}/${entry}/SKILL.md`);
    }
  }
  for (const shellId of Object.keys(state.descriptors)) {
    assertSafeWorkspacePath(root, `tool/harness-adapters/hosts/${shellId}.json`);
  }
  assertSafeWorkspacePath(root, 'config/client-map.json');
  assertSafeWorkspacePath(root, 'tool/harness-adapters/SHA256SUMS');
  for (const rel of [
    `${platformId}/bridge.json`,
    `${platformId}/bridge/runner-config.json`,
    `${platformId}/bridge/capabilities.json`
  ]) assertSafeWorkspacePath(root, rel);
}

/* ── Read-only preview plan ──────────────────────────────────────────── */

function planStateFromInputs({
  root, home, starter, workspace, platformId, displayName, selectedClientIds,
  resetMissingPlatforms, clientDisplayNames = {}
}) {
  const freshReset = workspace.workspaceMode === 'empty'
    || workspace.workspaceMode === 'missing-platforms'
    || resetMissingPlatforms === true;
  const descriptors = {};
  const skillTargets = [];
  const localTargetPath = `${platformId}/skills`;
  descriptors[platformId] = buildLocalDescriptor(starter, { platformId, displayName });
  skillTargets.push({ shellId: platformId, targetPath: localTargetPath, dispatch: 'runnable', platform: platformId });
  const selected = [];
  const starterHost = JSON.parse(starterText(starter, 'hosts/local.json'));
  for (const clientId of selectedClientIds) {
    const profile = PROFILE_BY_ID.get(clientId);
    const targetPath = profile?.targetPath || `${clientId}/skills`;
    const shadows = (profile?.shadows || []).map((item) => ({ root: item.root, path: item.path }));
    const name = normalizeDisplayName(clientDisplayNames[clientId] || profile?.displayName || clientId);
    const reloadHint = profile?.reloadHint || '';
    descriptors[clientId] = buildDelegatedDescriptor({
      clientId, displayName: name, platformId, targetPath, shadows, reloadHint,
      rollbackSlot: rollbackSlotFor(starterHost, clientId)
    });
    skillTargets.push({ shellId: clientId, targetPath, dispatch: 'delegated', platform: platformId });
    selected.push({ client: clientId, displayName: name, targetPath, shadows, reloadHint });
  }
  let finalDoc = null;
  if (workspace.workspaceMode === 'missing-platforms' && resetMissingPlatforms !== true) {
    finalDoc = null;
  } else if (freshReset) {
    finalDoc = {
      schema: 'ai-client-map/v1',
      platforms: [platformId],
      clients: [
        { client: platformId, platform: platformId, dispatch: 'runnable', status: 'active', displayName },
        ...selected.map((item) => ({ client: item.client, platform: platformId, dispatch: 'delegated', status: 'active', displayName: item.displayName }))
      ]
    };
    finalDoc = validateClientMap(finalDoc);
  } else {
    const base = workspace.clientMapDoc;
    if (!base) throw fail('CLIENT_MAP_INVALID', '现有 config/client-map.json 不可用，需确认清理缺失登记');
    const platforms = [...base.platforms];
    if (!platforms.includes(platformId)) platforms.push(platformId);
    const replaced = new Set([platformId, ...selectedClientIds]);
    const clients = base.clients
      .filter((row) => !replaced.has(row.client))
      .map((row) => ({ ...row }));
    clients.push({ client: platformId, platform: platformId, dispatch: 'runnable', status: 'active', displayName });
    for (const item of selected) {
      clients.push({ client: item.client, platform: platformId, dispatch: 'delegated', status: 'active', displayName: item.displayName });
    }
    finalDoc = validateClientMap({ schema: 'ai-client-map/v1', platforms, clients });
  }
  const operable = finalDoc
    ? finalDoc.clients.filter((row) => row.status === 'active' && (row.dispatch === 'runnable' || row.dispatch === 'delegated')).map((row) => row.client)
    : [platformId, ...selectedClientIds];
  const hostFiles = readHostsLight(root);
  const hostNames = hostFiles.map((host) => host.name);
  const removeHostFiles = hostNames.filter((name) => !operable.includes(name.slice(0, -'.json'.length)));
  const missingDescriptors = operable.filter((id) => !descriptors[id] && !hostNames.includes(`${id}.json`));
  if (missingDescriptors.length) {
    throw fail('HOST_DESCRIPTOR_MISSING', `现有可操作客户端缺少宿主描述符：${missingDescriptors.join(', ')}`);
  }
  return {
    freshReset,
    descriptors,
    selected,
    skillTargets,
    finalDoc,
    operable,
    hostNames,
    removeHostFiles,
    descriptorsToWrite: [...new Set([platformId, ...selectedClientIds])],
    targetPaths: skillTargets.map((item) => ({ root: 'repo', path: item.targetPath, shellId: item.shellId }))
  };
}

export function buildLocalBootstrapPlan(options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) {
    throw fail('INVALID_REQUEST', 'input 必须是对象');
  }
  const { workspaceRoot } = options;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) {
    throw fail('INVALID_REQUEST', 'workspaceRoot 必须是绝对路径');
  }
  const root = resolve(workspaceRoot);
  if (!existsSync(root) || !statSync(root).isDirectory()) throw fail('INVALID_REQUEST', 'workspaceRoot 目录不存在');
  const home = resolveHomeDir(options.homeDir);
  const platformId = validatePlatformId(options.platformId === undefined || options.platformId === null ? 'local' : options.platformId);
  const rawDisplayName = options.displayName === undefined || options.displayName === null ? 'Local Default' : options.displayName;
  const displayName = normalizeDisplayName(rawDisplayName);
  const resetMissingPlatforms = options.resetMissingPlatforms === true;
  const retireBlockingShadows = options.retireBlockingShadows === true;
  if ('resetMissingPlatforms' in options && typeof options.resetMissingPlatforms !== 'boolean') {
    throw fail('INVALID_REQUEST', 'resetMissingPlatforms 必须是布尔值');
  }
  if ('retireBlockingShadows' in options && typeof options.retireBlockingShadows !== 'boolean') {
    throw fail('INVALID_REQUEST', 'retireBlockingShadows 必须是布尔值');
  }
  const starterRoot = options.starterShellRoot || DEFAULT_STARTER_ROOT;
  const starter = verifyStarterShell(starterRoot);

  // selected clients
  const rawSelected = options.selectedClients === undefined || options.selectedClients === null ? [] : options.selectedClients;
  const selectedClientIds = validateSelectedClientIds(rawSelected, platformId);
  const clientDisplayNames = options.clientDisplayNames && typeof options.clientDisplayNames === 'object' ? options.clientDisplayNames : {};

  assertBootstrapBasePathsSafe(root, platformId);
  const workspace = inspectWorkspaceState(root);

  // python executable
  let rawPythonExecutable = options.pythonExecutable;
  if (rawPythonExecutable === undefined || rawPythonExecutable === null || rawPythonExecutable === '') {
    const probed = probePython({ env: options.env || process.env });
    if (!probed.found || !probed.executable) throw fail('PYTHON_NOT_FOUND', probed.reason || '未找到本机 Python');
    rawPythonExecutable = probed.executable;
  }
  if (typeof rawPythonExecutable !== 'string' || !rawPythonExecutable.trim() || rawPythonExecutable.length > 500 || /[\x00-\x1f]/.test(rawPythonExecutable)) {
    throw fail('INVALID_REQUEST', 'pythonExecutable 必须是可执行文件路径');
  }
  const expandedPython = expandHome(rawPythonExecutable.trim(), home);
  if (!expandedPython || !isAbsolute(expandedPython)) throw fail('INVALID_REQUEST', 'pythonExecutable 必须是绝对路径');
  if (isWindowsStorePythonAlias(expandedPython)) {
    throw fail('PYTHON_EXECUTABLE_INVALID', `Python 可执行文件是 Microsoft Store 别名（WindowsApps），请改用真实 Python 安装：${redactHome(expandedPython, home)}`);
  }
  if (!existsSync(expandedPython) || !statSync(expandedPython).isFile()) {
    throw fail('PYTHON_EXECUTABLE_INVALID', `Python 可执行文件不存在：${redactHome(expandedPython, home)}`);
  }
  const pythonExecutable = redactHome(expandedPython, home);

  const state = planStateFromInputs({
    root, home, starter, workspace, platformId, displayName,
    selectedClientIds, resetMissingPlatforms, clientDisplayNames
  });

  // namespace and overlap validation for every new/changed descriptor
  assertBootstrapStatePathsSafe(root, state, platformId);
  validateDescriptorNamespaces(state, platformId);
  const managed = state.targetPaths;
  if (!state.freshReset) {
    // Existing preserved shells must not overlap the new/changed target paths.
    const existingHosts = readHostsStrict(root);
    const changed = new Set([platformId, ...selectedClientIds]);
    for (const host of existingHosts) {
      if (changed.has(host.stem)) continue;
      for (const target of Array.isArray(host.descriptor.targets) ? host.descriptor.targets : []) {
        if (!target || typeof target.root !== 'string' || typeof target.path !== 'string') continue;
        for (const item of managed) {
          if (overlaps({ root: target.root, path: target.path }, { root: item.root, path: item.path })) {
            throw fail('TARGET_OVERLAP', `${item.shellId} 与现有 ${host.stem} 的 ${target.root}:${target.path} 重叠`);
          }
        }
      }
      for (const write of Array.isArray(host.descriptor.writeSet) ? host.descriptor.writeSet : []) {
        if (!write || typeof write.root !== 'string' || typeof write.path !== 'string') continue;
        for (const item of managed) {
          if (overlaps({ root: write.root, path: write.path }, { root: item.root, path: item.path })) {
            throw fail('TARGET_OVERLAP', `${item.shellId} 与现有 ${host.stem} 的 ${write.root}:${write.path} 重叠`);
          }
        }
      }
    }
  }
  const blockingShadows = detectBlockingShadows(home, selectedClientIds);
  const platformFiles = [
    `${platformId}/bridge.json`,
    `${platformId}/bridge/runner-config.json`,
    `${platformId}/bridge/capabilities.json`
  ];
  const hostDescriptorFiles = state.descriptorsToWrite.map((id) => `tool/harness-adapters/hosts/${id}.json`);
  const skillFiles = [];
  for (const item of state.skillTargets) {
    for (const entry of ENTRY_NAMES) skillFiles.push(`${item.targetPath}/${entry}/SKILL.md`);
  }
  const filesToWrite = [...platformFiles, ...hostDescriptorFiles, ...skillFiles, 'config/client-map.json', 'tool/harness-adapters/SHA256SUMS'];
  const requiresResetMissing = workspace.workspaceMode === 'missing-platforms';
  const blockedReason = requiresResetMissing && resetMissingPlatforms !== true ? 'RESET_MISSING_REQUIRED' : null;

  const plan = {
    schema: 'architecture-manager-plan/v1',
    kind: 'local-bootstrap',
    applyMode: 'confirmation-required',
    writePerformed: false,
    workspaceRoot: root,
    workspaceMode: workspace.workspaceMode,
    platformId,
    displayName,
    pythonExecutable,
    selectedClients: state.selected,
    selectedClientIds,
    resetMissingPlatforms,
    resetMissingPlatformsOption: resetMissingPlatforms,
    retireBlockingShadows,
    requiresResetMissing,
    requiresRetireShadows: blockingShadows.length > 0,
    blockedReason,
    blockingShadows,
    declaredPlatforms: workspace.declaredPlatforms,
    usablePlatforms: workspace.usablePlatforms,
    missingPlatforms: workspace.missingPlatforms,
    existingHostFiles: state.hostNames,
    removeHostFiles: state.removeHostFiles,
    finalClientMap: state.finalDoc,
    descriptors: state.descriptors,
    platformFiles,
    skillTargets: state.skillTargets,
    filesToWrite,
    impact: {
      mode: state.freshReset ? 'reset' : 'preserve',
      willResealAdapter: true,
      selectedClients: selectedClientIds,
      platformId,
      removesHostFiles: state.removeHostFiles,
      replacesClientMap: true,
      retainExistingPlatforms: !state.freshReset
    },
    starterShell: {
      manifestSha256: starter.manifestSha256,
      adapterSourceSha256: starter.manifest.adapterSourceSha256,
      adapterRendererSha256: starter.manifest.adapterRendererSha256,
      platformId: starter.manifest.platformId
    },
    baseHashes: computeLocalBootstrapBaseHashes(root, platformId),
    homeDirSha256: sha256Hex(resolve(home).toLowerCase()),
    steps: [
      '写入本地平台配置与运行时目录',
      '写入客户端映射',
      '写入宿主描述符',
      '重封 harness-adapters SHA256SUMS',
      '渲染入口技能并校验',
      '经环境桥应用本地壳',
      'kernel.py select 冒烟'
    ],
    createdAt: new Date().toISOString()
  };
  plan.planSha256 = sha256Hex(stableStringify(plan));
  return plan;
}

/* ── Apply: backup, 7 steps, byte-level rollback ─────────────────────── */

function realpathOrResolve(abs) {
  try { return realpathSync(abs); } catch { return resolve(abs); }
}

function sameFsPath(a, b) {
  const ra = resolve(a);
  const rb = resolve(b);
  return process.platform === 'win32' ? ra.toLowerCase() === rb.toLowerCase() : ra === rb;
}

function codexRepoHomeAbs(root) {
  let rel = 'codex/chatgpt/userdata/codex-home/skills';
  const hostAbs = join(root, 'tool', 'harness-adapters', 'hosts', 'codex.json');
  if (existsSync(hostAbs)) {
    try {
      const doc = JSON.parse(readFileSync(hostAbs, 'utf8'));
      const primary = Array.isArray(doc?.targets) ? doc.targets.find((item) => item?.role === 'primary') : null;
      if (primary && typeof primary.path === 'string' && primary.path && !relativePathReason(primary.path)) {
        rel = primary.path;
      }
    } catch {
      // fall back to default codex-home path
    }
  }
  return resolve(root, ...rel.split('/'), '..');
}

function receiptLocation(root, home, shellId) {
  const shellDir = join(home, `.${shellId}`);
  const receiptDir = join(shellDir, 'harness-adapters');
  const fallback = { receiptAbs: join(receiptDir, 'receipt.json'), receiptDir, shellDir, homeScoped: true };
  if (shellId !== 'codex') return fallback;
  const homeDot = join(home, '.codex');
  try { lstatSync(homeDot); } catch { return fallback; }
  const base = realpathOrResolve(homeDot);
  const expectedBase = join(realpathOrResolve(home), '.codex');
  const repoHome = codexRepoHomeAbs(root);
  const alias = realpathOrResolve(repoHome);
  if (sameFsPath(base, expectedBase) || sameFsPath(base, alias)) return fallback;
  const repoReceiptDir = join(repoHome, 'harness-adapters');
  return {
    receiptAbs: join(repoReceiptDir, 'receipt.json'),
    receiptDir: repoReceiptDir,
    shellDir: repoHome,
    homeScoped: false
  };
}

function validateWithPython(root, home, pythonBin, state, { workspaceMode = 'unknown' } = {}) {
  const run = runJsonPython(root, home, pythonBin, 'tool/harness-adapters/projector.py', ['validate'], { timeout: CHECK_TIMEOUT_MS });
  if (run.spawnError) return { ok: false, error: { code: 'PROJECTOR_SPAWN_FAILED', message: redactPaths(run.spawnError, root, home) } };
  const doc = run.doc;
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `projector validate 输出不是合法 JSON（退出码 ${run.status}）` } };
  }
  if (doc.error) {
    const cause = doc.error.code ? `${doc.error.code}: ${doc.error.message || ''}`.trim() : String(doc.error.message || 'projector error');
    return {
      ok: false,
      error: {
        code: 'BOOTSTRAP_VALIDATE_FAILED',
        message: redactPaths(cause, root, home),
        cause: { ...doc.error, ...(typeof doc.error.message === 'string' ? { message: redactPaths(doc.error.message, root, home) } : {}) }
      }
    };
  }
  if (run.status !== 0 && run.status !== 1) {
    return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `projector validate 异常退出（退出码 ${run.status}）` } };
  }
  const rows = Array.isArray(doc.rows) ? doc.rows : [];
  const targetShellIds = [state.platformId, ...state.selectedClientIds];
  const targetSet = new Set(targetShellIds);
  const pendingSiblingShells = [];
  if (workspaceMode === 'ready') {
    const tampered = rows.filter((row) => row && row.status === 'local-tamper');
    if (tampered.length) {
      return {
        ok: false,
        error: {
          code: 'BOOTSTRAP_VALIDATE_FAILED',
          message: `projector validate 检测到 local-tamper：${tampered.map((row) => `${row.shellId}:${row.root || ''}:${row.path || ''}`).join(', ')}`
        }
      };
    }
    const absentSiblings = new Set();
    const presentBadSiblings = [];
    let amAbsent = false;
    for (const row of rows) {
      if (!row || targetSet.has(row.shellId)) continue;
      if (row.shellId === 'architecture-manager') {
        if (row.present !== true) amAbsent = true;
        else if (row.status !== 'in-sync') presentBadSiblings.push(`architecture-manager:${row.status || 'missing'}`);
        continue;
      }
      if (row.present !== true) {
        absentSiblings.add(row.shellId);
        continue;
      }
      if (row.status !== 'in-sync') presentBadSiblings.push(`${row.shellId}:${row.status || 'missing'}`);
    }
    if (presentBadSiblings.length) {
      return {
        ok: false,
        error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `projector validate 未通过：${presentBadSiblings.join(', ')}` }
      };
    }
    for (const shellId of targetShellIds) {
      const shellRows = rows.filter((row) => row && row.shellId === shellId);
      if (!shellRows.length) {
        return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `projector validate 未返回 ${shellId} 的壳行` } };
      }
      if (shellRows.some((row) => row.present !== true || row.status !== 'in-sync')) {
        return {
          ok: false,
          error: {
            code: 'BOOTSTRAP_VALIDATE_FAILED',
            message: `${shellId} 壳行未全部存在且 in-sync：${shellRows.map((row) => `${row.root || ''}:${row.path || ''}:${row.present === true ? (row.status || 'missing') : 'missing'}`).join(', ')}`
          }
        };
      }
    }
    if (doc.ok !== true && absentSiblings.size === 0 && !amAbsent) {
      return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: 'projector validate ok=false' } };
    }
    pendingSiblingShells.push(...[...absentSiblings].filter((id) => id !== 'architecture-manager').sort());
  } else {
    if (doc.ok !== true) {
      const bad = rows
        .filter((row) => row && row.shellId !== 'architecture-manager'
          && (row.present ? row.status !== 'in-sync' : row.root === 'repo'))
        .map((row) => `${row.shellId || '?'}:${row.status || 'missing'}`);
      if (bad.length) {
        return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `projector validate 未通过：${bad.join(', ')}` } };
      }
    }
  }
  if (doc.budget && doc.budget.pass === false) {
    return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: '上下文预算硬上限未通过' } };
  }
  for (const shellId of targetShellIds) {
    const descriptor = doc.descriptors && doc.descriptors[shellId];
    const expectedDispatch = shellId === state.platformId ? 'runnable' : 'delegated';
    if (!descriptor || descriptor.shellId !== shellId || descriptor.platform !== state.platformId
      || descriptor.dispatch !== expectedDispatch || descriptor.activation?.status !== 'unverified') {
      return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `validate 未返回 ${shellId} 的未验证描述符` } };
    }
    const shellRows = rows.filter((row) => row && row.shellId === shellId);
    if (!shellRows.length || shellRows.some((row) => row.present !== true || row.status !== 'in-sync')) {
      return { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: `${shellId} 壳行未全部 in-sync` } };
    }
  }
  return {
    ok: true,
    sourceSha256: doc.sourceSha256 || null,
    rendererSha256: doc.rendererSha256 || null,
    rowCount: rows.length,
    pendingSiblingShells
  };
}

function smokeSelect(root, home, pythonBin, platformId) {
  const run = runJsonPython(root, home, pythonBin, 'tool/wf-kernel/kernel.py',
    ['select', '--end', platformId, '--mode', 'agent', '--ident', 'data-analyst'],
    { timeout: CHECK_TIMEOUT_MS });
  if (run.spawnError) return { ok: false, error: { code: 'SMOKE_SELECT_FAILED', message: redactPaths(run.spawnError, root, home) } };
  const doc = run.doc;
  if (!doc || doc.accepted !== true) {
    const message = String(doc?.error?.message || run.stderr || 'kernel.py select 未接受').slice(0, 400);
    return {
      ok: false,
      error: { code: 'SMOKE_SELECT_FAILED', message: redactPaths(message, root, home) },
      doc: doc || null
    };
  }
  return {
    ok: true,
    accepted: true,
    agent: doc.agent || 'data-analyst',
    workflow: doc.workflow || null,
    version: doc.version || null,
    closureCount: doc.closureCount ?? null,
    singleSource: doc.singleSource?.singleSource !== false
  };
}

export function applyLocalBootstrapPlan(plan, options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options)) {
    throw fail('INVALID_REQUEST', 'options 必须是对象');
  }
  if (options.confirmed !== true) throw fail('CONFIRMATION_REQUIRED', '必须显式确认后才能初始化本地平台');
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) throw fail('PLAN_PAYLOAD_MISMATCH', '缺少计划对象');
  if (plan.schema !== 'architecture-manager-plan/v1' || plan.kind !== 'local-bootstrap') {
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
  if ('resetMissingPlatforms' in options && options.resetMissingPlatforms !== undefined
    && (typeof options.resetMissingPlatforms !== 'boolean' || options.resetMissingPlatforms !== (plan.resetMissingPlatforms === true))) {
    throw fail('PLAN_PAYLOAD_MISMATCH', 'resetMissingPlatforms 与已确认计划不一致，请重新预览');
  }
  if ('retireBlockingShadows' in options && options.retireBlockingShadows !== undefined
    && (typeof options.retireBlockingShadows !== 'boolean' || options.retireBlockingShadows !== (plan.retireBlockingShadows === true))) {
    throw fail('PLAN_PAYLOAD_MISMATCH', 'retireBlockingShadows 与已确认计划不一致，请重新预览');
  }
  if (typeof plan.resetMissingPlatforms !== 'boolean' || typeof plan.retireBlockingShadows !== 'boolean') {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划选项字段不合法');
  }
  const platformId = validatePlatformId(plan.platformId);
  const displayName = normalizeDisplayName(plan.displayName);
  if (displayName !== plan.displayName) throw fail('PLAN_PAYLOAD_MISMATCH', '计划显示名称不合法');
  if (!Array.isArray(plan.selectedClientIds)) throw fail('PLAN_PAYLOAD_MISMATCH', '计划缺少选中客户端');
  const selectedClientIds = validateSelectedClientIds(plan.selectedClientIds.slice(), platformId);
  assertBootstrapBasePathsSafe(root, platformId);
  if (typeof plan.pythonExecutable !== 'string' || !plan.pythonExecutable) throw fail('PLAN_PAYLOAD_MISMATCH', '计划缺少 Python 路径');
  const pythonBin = expandHome(plan.pythonExecutable, home);
  if (!pythonBin || !isAbsolute(pythonBin) || isWindowsStorePythonAlias(pythonBin) || !existsSync(pythonBin) || !statSync(pythonBin).isFile()) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划中的 Python 可执行文件已不可用或为 WindowsApps 别名，请重新预览');
  }
  const starterRoot = options.starterShellRoot || DEFAULT_STARTER_ROOT;
  const starter = verifyStarterShell(starterRoot);
  if (plan.starterShell && plan.starterShell.manifestSha256 !== starter.manifestSha256) {
    throw fail('STARTER_SHELL_INVALID', '标准壳版本已变化，请重新预览');
  }
  const currentHashes = computeLocalBootstrapBaseHashes(root, platformId);
  if (stableStringify(currentHashes) !== stableStringify(plan.baseHashes)) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '工作区基础文件已变化，请重新预览');
  }
  const workspace = inspectWorkspaceState(root);
  if (workspace.workspaceMode !== plan.workspaceMode) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '工作区平台状态已变化，请重新预览');
  }
  if ((workspace.workspaceMode === 'missing-platforms' && plan.resetMissingPlatforms !== true) || plan.blockedReason === 'RESET_MISSING_REQUIRED') {
    throw fail('RESET_MISSING_REQUIRED', '检测到缺失的旧平台登记，请确认 resetMissingPlatforms 后重新预览');
  }
  const state = planStateFromInputs({
    root, home, starter, workspace, platformId,
    displayName,
    selectedClientIds,
    resetMissingPlatforms: plan.resetMissingPlatforms,
    clientDisplayNames: Object.fromEntries((plan.selectedClients || []).map((item) => [item.client, item.displayName]))
  });
  assertBootstrapStatePathsSafe(root, state, platformId);
  validateDescriptorNamespaces(state, platformId);
  if (stableStringify(state.finalDoc) !== stableStringify(plan.finalClientMap)
    || stableStringify(state.descriptors) !== stableStringify(plan.descriptors)
    || stableStringify(state.skillTargets) !== stableStringify(plan.skillTargets)
    || stableStringify(state.removeHostFiles) !== stableStringify(plan.removeHostFiles)) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '计划内容与工作区校验结果不一致，请重新预览');
  }
  const liveBlocking = detectBlockingShadows(home, selectedClientIds);
  if (liveBlocking.length && plan.retireBlockingShadows !== true) {
    throw fail('SHADOWS_BLOCKING', `存在阻塞影子目录，请确认退役后重新预览：${liveBlocking.map((item) => item.displayPath).join(', ')}`);
  }
  if (plan.retireBlockingShadows === true && liveBlocking.length === 0) {
    // No-op: flag still bound in plan; projector will simply not retire anything.
  }

  const rollbackBase = rollbackBaseFromHost(JSON.parse(starterText(starter, 'hosts/local.json')));
  const rollbackParents = rollbackBase.split('/').map((_, index, parts) => parts.slice(0, index + 1).join('/'));
  const preExistingRollbackParents = Object.fromEntries(
    rollbackParents.map((rel) => [rel, existsSync(join(root, ...rel.split('/')))])
  );

  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const backupDir = uniqueBackupDir(root, 'bootstrap', platformId, stamp);
  const backupAbs = join(root, ...backupDir.split('/'));
  const backupFiles = {};
  let backedUpShadows = [];
  let skippedShadowBackups = [];
  try {
    assertSafeWorkspacePath(root, backupDir);
    mkdirSync(join(backupAbs, 'config'), { recursive: true });
    mkdirSync(join(backupAbs, 'tool', 'harness-adapters', 'hosts'), { recursive: true });
    const copyToBackup = (abs, rel) => {
      assertSafeWorkspacePath(root, abs);
      assertSafeWorkspacePath(root, rel);
      if (!existsSync(abs) || !statSync(abs).isFile()) return;
      const bytes = readFileSync(abs);
      const dest = join(backupAbs, ...rel.split('/'));
      assertSafeWorkspacePath(root, dest);
      mkdirSync(dirname(dest), { recursive: true });
      writeFileSync(dest, bytes);
      backupFiles[rel] = sha256Hex(bytes);
    };
    copyToBackup(join(root, 'config', 'client-map.json'), 'config/client-map.json');
    copyToBackup(join(root, 'tool', 'harness-adapters', 'SHA256SUMS'), 'tool/harness-adapters/SHA256SUMS');
    for (const host of readHostsLight(root)) copyToBackup(host.abs, `tool/harness-adapters/hosts/${host.name}`);
    for (const rel of [`${platformId}/bridge.json`, `${platformId}/bridge/runner-config.json`, `${platformId}/bridge/capabilities.json`]) {
      copyToBackup(join(root, ...rel.split('/')), rel);
    }
    // QA-BOOT-01: verify a byte-exact backup of every home shadow before any
    // bridge --retire-shadows call can delete it.
    const shadowBackup = backupHomeShadows({
      root,
      home,
      backupAbs,
      shadows: detectBlockingShadows(home, [platformId, ...selectedClientIds]),
      includeClientId: true
    });
    backedUpShadows = shadowBackup.entries;
    skippedShadowBackups = shadowBackup.skipped;
  } catch (error) {
    try { rmSync(backupAbs, { recursive: true, force: true }); } catch { /* ignore cleanup failure */ }
    if (error?.code === 'SHADOW_BACKUP_FAILED' || error?.code === 'WORKSPACE_PATH_UNSAFE') throw error;
    throw fail('SHADOW_BACKUP_FAILED', redactPaths(String(error?.message || error), root, home));
  }
  const tx = createWorkspaceTransaction(root);
  const steps = {
    platform: { ok: false },
    clientMap: { ok: false },
    descriptors: { ok: false },
    reseal: { ok: false },
    skills: { ok: false },
    validate: { ok: false },
    bridge: { ok: false, shells: [] },
    smoke: { ok: false }
  };
  const shellIds = [platformId, ...selectedClientIds];
  let pendingSiblingShells = [];
  const trackedReceiptDirs = {};
  const trackedShellDirs = {};
  const preReceiptDirs = {};
  const preShellDirs = {};
  let bridgeTracked = false;
  const cleanupBridgeDirs = () => {
    const errors = [];
    if (!bridgeTracked) return errors;
    for (const shellId of shellIds) {
      try {
        const receiptDir = trackedReceiptDirs[shellId];
        if (preReceiptDirs[shellId] === false && existsSync(receiptDir) && readdirSync(receiptDir).length === 0) rmdirSync(receiptDir);
        const shellDir = trackedShellDirs[shellId];
        if (shellDir && preShellDirs[shellId] === false && existsSync(shellDir) && readdirSync(shellDir).length === 0) rmdirSync(shellDir);
      } catch (error) {
        errors.push(`bridge-dir ${shellId}: ${error?.message || error}`);
      }
    }
    return errors;
  };

  const backupMeta = {
    schema: 'ai-local-bootstrap-backup/v1',
    platformId,
    workspaceMode: plan.workspaceMode,
    resetMissingPlatforms: plan.resetMissingPlatforms,
    createdAt: new Date().toISOString(),
    files: backupFiles,
    homeShadows: backedUpShadows
  };
  if (skippedShadowBackups.length) backupMeta.skippedHomeShadows = skippedShadowBackups;
  try {
    writeFileSync(join(backupAbs, 'backup.json'), jsonText(backupMeta), 'utf8');
  } catch (error) {
    try { rmSync(backupAbs, { recursive: true, force: true }); } catch { /* ignore cleanup failure */ }
    throw fail('SHADOW_BACKUP_FAILED', redactPaths(String(error?.message || error), root, home));
  }

  const buildResult = (ok, error, rolledBack, rollbackProblems = []) => {
    const cards = [];
    if (ok) {
      cards.push(buildActivationCard({
        workspaceRoot: root,
        client: platformId,
        platform: platformId,
        dispatch: 'runnable',
        status: 'active',
        activationStatus: 'unverified',
        descriptorPresent: true
      }));
      for (const item of state.selected) {
        cards.push(buildActivationCard({
          workspaceRoot: root,
          client: item.client,
          platform: platformId,
          dispatch: 'delegated',
          status: 'active',
          activationStatus: 'unverified',
          descriptorPresent: true
        }));
      }
    }
    return {
      ok,
      schema: 'ai-local-bootstrap-result/v1',
      kind: 'local-bootstrap',
      platformId,
      displayName: plan.displayName,
      workspaceMode: plan.workspaceMode,
      writePerformed: !rolledBack,
      rolledBack,
      ...(rollbackProblems.length ? { rollbackProblems } : {}),
      backupDir,
      pythonExecutable: plan.pythonExecutable,
      selectedClientIds,
      clientsClaimed: [platformId, ...selectedClientIds],
      claimedDetails: [
        { client: platformId, displayName: plan.displayName, platform: platformId, dispatch: 'runnable', targetPath: `${platformId}/skills` },
        ...state.selected.map((item) => ({
          client: item.client,
          displayName: item.displayName,
          platform: platformId,
          dispatch: 'delegated',
          targetPath: item.targetPath
        }))
      ],
      resetMissingPlatforms: plan.resetMissingPlatforms,
      retireBlockingShadows: plan.retireBlockingShadows,
      retiredShadows: plan.retireBlockingShadows ? plan.blockingShadows.map((item) => item.displayPath) : [],
      backedUpShadows,
      pendingSiblingShells,
      steps,
      smokeSelect: steps.smoke.ok ? {
        accepted: steps.smoke.accepted,
        agent: steps.smoke.agent,
        workflow: steps.smoke.workflow,
        version: steps.smoke.version,
        closureCount: steps.smoke.closureCount,
        singleSource: steps.smoke.singleSource
      } : null,
      activationCards: cards,
      error: error ? redactError(error, root, home) : null,
      recordedAt: new Date().toISOString()
    };
  };

  const failResult = (code, message, extra = {}) => {
    const problems = tx.rollback();
    if (backedUpShadows.length) {
      const shadowRestore = restoreShadowBackups({ home, backupAbs, entries: backedUpShadows });
      for (const failure of shadowRestore.rollbackErrors) {
        problems.push(redactPaths(`home-shadows ${failure.path || ''}: ${failure.message}`, root, home));
      }
    }
    for (const cleanupError of cleanupBridgeDirs()) {
      problems.push(redactPaths(cleanupError, root, home));
    }
    for (const rel of [...rollbackParents].reverse()) {
      if (preExistingRollbackParents[rel]) continue;
      const abs = join(root, ...rel.split('/'));
      try {
        if (existsSync(abs) && statSync(abs).isDirectory() && readdirSync(abs).length === 0) rmdirSync(abs);
      } catch (cleanupError) {
        problems.push(redactPaths(`${rel}: ${cleanupError?.message || cleanupError}`, root, home));
      }
    }
    return buildResult(false, {
      code,
      message: redactPaths(String(message), root, home),
      ...(extra && typeof extra === 'object' ? extra : {})
    }, problems.length === 0, problems);
  };

  try {
    // Step 1: local platform config + runtime directories
    try {
      const bridgeTemplate = JSON.parse(starterText(starter, 'local/bridge.json'));
      const runnerTemplate = JSON.parse(starterText(starter, 'local/bridge/runner-config.json'));
      const capabilitiesTemplate = JSON.parse(starterText(starter, 'local/bridge/capabilities.json'));
      const bridge = {
        ...bridgeTemplate,
        platform: platformId,
        displayName: plan.displayName,
        runtimeRoot: `${platformId}/runtime`,
        runner: { ...(bridgeTemplate.runner || {}), enabled: true, config: `${platformId}/bridge/runner-config.json` },
        defaults: { ...(bridgeTemplate.defaults || {}), agentVersions: {} }
      };
      const runnerConfig = {
        ...runnerTemplate,
        platform: platformId,
        platformRoot: platformId,
        contracts: 'tool/runtime-contracts',
        scannerRelease: 'tool/repo-lint',
        runner: 'tool/wf-runner',
        bridge: `${platformId}/bridge.json`,
        capabilities: `${platformId}/bridge/capabilities.json`,
        runsRoot: `${platformId}/runtime/runs`,
        projectWriteRoots: [`${platformId}/workspaces`],
        inputRoots: [`${platformId}/workspaces`],
        toolRoot: 'tool',
        agentRoot: 'agent',
        softwareRoot: 'software'
      };
      const capabilities = {
        ...capabilitiesTemplate,
        platform: platformId,
        status: 'declared-unverified',
        checks: {},
        declaredAbsent: Array.isArray(capabilitiesTemplate.declaredAbsent) && capabilitiesTemplate.declaredAbsent.length
          ? capabilitiesTemplate.declaredAbsent
          : ['wsl-backend', 'software-recipe-binding', 'verified-capability-probe']
      };
      tx.write(join(root, platformId, 'bridge.json'), Buffer.from(jsonText(bridge), 'utf8'));
      tx.write(join(root, platformId, 'bridge', 'runner-config.json'), Buffer.from(jsonText(runnerConfig), 'utf8'));
      tx.write(join(root, platformId, 'bridge', 'capabilities.json'), Buffer.from(jsonText(capabilities), 'utf8'));
      for (const dir of ['runs', 'tmp', 'logs']) tx.ensureDirs(join(root, platformId, 'runtime', dir));
      steps.platform = { ok: true };
    } catch (error) {
      steps.platform = { ok: false, error: { code: 'PLATFORM_WRITE_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      return failResult('BOOTSTRAP_STEP_FAILED', `platform: ${error?.message || error}`);
    }

    // Step 2: config/client-map.json
    try {
      tx.write(join(root, 'config', 'client-map.json'), Buffer.from(jsonText(state.finalDoc), 'utf8'));
      steps.clientMap = { ok: true, platforms: state.finalDoc.platforms, clients: state.finalDoc.clients.map((row) => row.client) };
    } catch (error) {
      steps.clientMap = { ok: false, error: { code: 'CLIENT_MAP_WRITE_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      return failResult('BOOTSTRAP_STEP_FAILED', `client-map: ${error?.message || error}`);
    }

    // Step 3: host descriptors (write new/changed, remove unreferenced)
    try {
      const written = [];
      for (const shellId of Object.keys(state.descriptors)) {
        const rel = `tool/harness-adapters/hosts/${shellId}.json`;
        tx.write(join(root, 'tool', 'harness-adapters', 'hosts', `${shellId}.json`), Buffer.from(jsonText(state.descriptors[shellId]), 'utf8'));
        written.push(rel);
      }
      for (const name of state.removeHostFiles) {
        tx.remove(join(root, 'tool', 'harness-adapters', 'hosts', name));
      }
      steps.descriptors = { ok: true, written, removed: state.removeHostFiles };
    } catch (error) {
      steps.descriptors = { ok: false, error: { code: 'DESCRIPTOR_WRITE_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      return failResult('BOOTSTRAP_STEP_FAILED', `descriptors: ${error?.message || error}`);
    }

    // Step 4: deterministic re-seal of harness-adapters SHA256SUMS
    try {
      const sumsText = resealSha256sumsText(root);
      tx.write(join(root, 'tool', 'harness-adapters', 'SHA256SUMS'), Buffer.from(sumsText, 'utf8'));
      steps.reseal = { ok: true, sha256: sha256Hex(Buffer.from(sumsText, 'utf8')) };
    } catch (error) {
      steps.reseal = { ok: false, error: { code: 'RESEAL_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      return failResult('BOOTSTRAP_STEP_FAILED', `reseal: ${error?.message || error}`);
    }

    // Optional refresh of architecture-manager control-only entry skills.
    let amEntrySkills = { skipped: true, reason: 'architecture-manager absent' };
    if (existsSync(join(root, 'architecture-manager'))) {
      const controlRoot = join(root, 'architecture-manager', 'src', 'runtime', 'entry-skills');
      const renderRun = runJsonPython(root, home, pythonBin, 'tool/harness-adapters/projector.py', ['render', '--shell', 'architecture-manager'], { timeout: CHECK_TIMEOUT_MS });
      if (renderRun.spawnError || !renderRun.doc || renderRun.doc.ok !== true || !Array.isArray(renderRun.doc.artifacts)) {
        steps.reseal.error = {
          code: 'AM_ENTRY_RENDER_FAILED',
          message: redactPaths(String(renderRun.spawnError || renderRun.stderr || 'render failed').slice(0, 300), root, home)
        };
        return failResult('BOOTSTRAP_STEP_FAILED', 'architecture-manager entry-skills refresh failed');
      }
      const written = [];
      for (const artifact of renderRun.doc.artifacts) {
        if (!artifact || typeof artifact.path !== 'string' || typeof artifact.content !== 'string') continue;
        const rel = artifact.path;
        if (relativePathReason(rel)) throw fail('AM_ENTRY_RENDER_FAILED', 'invalid artifact path');
        tx.write(join(controlRoot, ...rel.split('/')), Buffer.from(artifact.content, 'utf8'));
        written.push(rel);
      }
      amEntrySkills = { skipped: false, written };
    }

    // Step 5: render entry skills against the current workspace adapter identity
    let renderedIdentity;
    try {
      const identity = workspaceAdapterIdentity(root);
      renderedIdentity = { sourceSha256: identity.sourceSha256, rendererSha256: identity.rendererSha256 };
      if (plan.baseHashes && plan.baseHashes.adapterSourceSha256
        && identity.sourceSha256 !== plan.baseHashes.adapterSourceSha256) {
        throw fail('PLAN_PAYLOAD_MISMATCH', 'harness-adapters source 在计划后发生变化');
      }
      const written = [];
      for (const target of state.skillTargets) {
        const descriptor = state.descriptors[target.shellId];
        if (!descriptor) throw fail('INTERNAL_ERROR', `缺少 ${target.shellId} 描述符`);
        const descriptorSha = sha256Hex(Buffer.from(stableStringify(descriptor), 'utf8'));
        for (const entry of ENTRY_NAMES) {
          const text = renderSkill(entry, {
            platform: platformId,
            client: target.shellId,
            dispatch: target.dispatch,
            sourceText: identity.rules,
            sourceSha: identity.sourceSha256,
            rendererSha: identity.rendererSha256,
            descriptorSha
          });
          const rel = `${target.targetPath}/${entry}/SKILL.md`;
          tx.write(join(root, ...rel.split('/')), Buffer.from(text, 'utf8'));
          written.push(rel);
        }
      }
      steps.skills = { ok: true, ...renderedIdentity, written };
    } catch (error) {
      steps.skills = { ok: false, error: { code: error?.code || 'SKILL_RENDER_FAILED', message: redactPaths(String(error?.message || error), root, home) } };
      return failResult(error?.code || 'BOOTSTRAP_STEP_FAILED', `skills: ${error?.message || error}`);
    }

    // Step 6: projector validate
    const validation = validateWithPython(root, home, pythonBin, {
      platformId,
      selectedClientIds
    }, { workspaceMode: plan.workspaceMode });
    if (!validation.ok) {
      steps.validate = { ok: false, error: validation.error };
      return failResult('BOOTSTRAP_VALIDATE_FAILED', validation.error?.message || 'projector validate 未通过');
    }
    if (renderedIdentity
      && validation.sourceSha256 !== renderedIdentity.sourceSha256) {
      steps.validate = { ok: false, error: { code: 'BOOTSTRAP_VALIDATE_FAILED', message: 'validate 源哈希与渲染身份不一致' } };
      return failResult('BOOTSTRAP_VALIDATE_FAILED', 'validate 源哈希与渲染身份不一致');
    }
    pendingSiblingShells = Array.isArray(validation.pendingSiblingShells) ? validation.pendingSiblingShells : [];
    steps.validate = {
      ok: true,
      sourceSha256: validation.sourceSha256,
      rendererSha256: validation.rendererSha256,
      rowCount: validation.rowCount,
      pendingSiblingShells
    };

    // Step 7: apply every shell through the environment bridge
    bridgeTracked = true;
    try {
      for (const shellId of shellIds) {
        const slot = state.descriptors[shellId]?.rollbackSlot;
        if (slot?.root === 'repo' && typeof slot.path === 'string') {
          tx.capture(join(root, ...slot.path.split('/')));
        }
        const profile = PROFILE_BY_ID.get(shellId);
        for (const shadow of profile?.shadows || []) {
          if (shadow.root === 'user-home') tx.capture(join(home, ...shadow.path.split('/')));
        }
        const loc = receiptLocation(root, home, shellId);
        tx.capture(loc.receiptAbs);
        trackedReceiptDirs[shellId] = loc.receiptDir;
        trackedShellDirs[shellId] = loc.homeScoped ? loc.shellDir : null;
        preReceiptDirs[shellId] = existsSync(loc.receiptDir);
        preShellDirs[shellId] = loc.homeScoped ? existsSync(loc.shellDir) : true;
      }
      for (const shellId of shellIds) {
        const check = runBridgeCheck(root, home, pythonBin, shellId);
        if (!check.ok) {
          steps.bridge.shells.push({ shellId, ok: false, error: check.error });
          steps.bridge = { ...steps.bridge, ok: false, error: check.error };
          return failResult(check.error?.code || 'BRIDGE_PREVIEW_FAILED', check.error?.message || 'upgrade-check 被拒绝');
        }
        const applied = runBridgeApply(root, home, pythonBin, shellId, check.envelope, {
          retireShadows: plan.retireBlockingShadows === true
        });
        if (!applied.ok) {
          steps.bridge.shells.push({ shellId, ok: false, error: applied.error });
          steps.bridge = { ...steps.bridge, ok: false, error: applied.error };
          return failResult(applied.error?.code || 'BRIDGE_APPLY_FAILED', applied.error?.message || 'upgrade-apply 被拒绝');
        }
        steps.bridge.shells.push({ shellId, ok: true, status: applied.status });
      }
      steps.bridge.ok = true;
    } catch (error) {
      steps.bridge = {
        ...steps.bridge,
        ok: false,
        error: { code: error?.code || 'BRIDGE_APPLY_FAILED', message: redactPaths(String(error?.message || error), root, home) }
      };
      return failResult(error?.code || 'BRIDGE_APPLY_FAILED', `bridge: ${error?.message || error}`);
    } finally {
      // On failure, remove receipt directories that did not exist before this attempt.
      if (steps.bridge.ok !== true) cleanupBridgeDirs();
    }

    // Step 8: kernel select smoke (accepted=true)
    const smoke = smokeSelect(root, home, pythonBin, platformId);
    if (!smoke.ok) {
      steps.smoke = { ok: false, error: smoke.error };
      return failResult('SMOKE_SELECT_FAILED', smoke.error?.message || 'kernel.py select 冒烟失败');
    }
    steps.smoke = { ...smoke };

    // Success: clean up empty receipt dir only never; keep everything.
    const result = buildResult(true, null, false);
    result.amEntrySkills = amEntrySkills;
    return result;
  } catch (error) {
    return failResult(error?.code || 'BOOTSTRAP_STEP_FAILED', String(error?.message || error));
  }
}
