// Zero-token one-click client onboarding: presets, read-only detect/preview,
// and an explicitly confirmed apply with backup + reverse rollback.
// Pure Node (no Electron imports), Windows-safe (shell: false, explicit timeouts).
// Read-only detect/preview never write workspace bytes; apply is the only writer.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, delimiter as pathDelimiter, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { loadClientMap, validateClientMap } from '../../core/client-map.mjs';
import { buildActivationCard } from './multi-end-doctor.mjs';

const CLIENT_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
const HASH_RE = /^[0-9a-f]{64}$/;
const DOT_NAMESPACE_RE = /^\.[a-z0-9][a-z0-9_-]{0,31}\//;
const RESERVED_REPO_DIRS = new Set([
  'tool', 'agent', 'software', 'config', 'share', 'architecture-manager',
  'inbox', 'docs', 'versions', 'runtime', '.git', '.ssh', '.gnupg', '.aws',
  '.kube', '.docker', '.npm', '.cargo', '.rustup'
]);
const SENSITIVE_HOME_PREFIXES = [
  '.ssh', '.gnupg', '.aws', '.kube', '.docker', '.config/gcloud', '.npm',
  '.cargo', '.rustup', '.git'
];
const ARTIFACTS = ['wf/SKILL.md', 'wfa/SKILL.md', 'wfat/SKILL.md'];
const CHECK_TIMEOUT_MS = 60000;
const APPLY_TIMEOUT_MS = 180000;
const WINDOWS_RESERVED_RE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i;
const BORROWED_CLIENT_RE = /\[client:([a-z0-9][a-z0-9-]{0,63})\]/;

export const CLIENT_ONBOARDING_PRESETS = Object.freeze([
  Object.freeze({
    key: 'codebuddy',
    displayName: 'CodeBuddy',
    target: Object.freeze({ root: 'repo', path: '.codebuddy/skills' }),
    shadowPaths: Object.freeze([
      Object.freeze({ root: 'user-home', path: '.codebuddy/skills/wf' }),
      Object.freeze({ root: 'user-home', path: '.codebuddy/skills/wfa' }),
      Object.freeze({ root: 'user-home', path: '.codebuddy/skills/wfat' })
    ]),
    reloadHint: '新开 CodeBuddy 会话并确认命中工作区 .codebuddy/skills'
  }),
  Object.freeze({
    key: 'antigravity',
    displayName: 'Antigravity',
    target: Object.freeze({ root: 'repo', path: '.agents/skills' }),
    shadowPaths: Object.freeze([
      Object.freeze({ root: 'user-home', path: '.gemini/config/skills/wf' }),
      Object.freeze({ root: 'user-home', path: '.gemini/config/skills/wfa' }),
      Object.freeze({ root: 'user-home', path: '.gemini/config/skills/wfat' })
    ]),
    reloadHint: '新开 Antigravity 会话并确认命中工作区 .agents/skills'
  }),
  Object.freeze({
    key: 'claude-code',
    displayName: 'Claude Code',
    target: Object.freeze({ root: 'repo', path: '.claude/skills' }),
    shadowPaths: Object.freeze([
      Object.freeze({ root: 'user-home', path: '.claude/commands/wf.md' }),
      Object.freeze({ root: 'user-home', path: '.claude/commands/wfa.md' }),
      Object.freeze({ root: 'user-home', path: '.claude/commands/wfat.md' })
    ]),
    reloadHint: '新开 Claude Code 会话并确认命中工作区 .claude/skills'
  }),
  Object.freeze({
    key: 'cursor',
    displayName: 'Cursor',
    target: Object.freeze({ root: 'repo', path: '.cursor/skills' }),
    shadowPaths: Object.freeze([]),
    reloadHint: '重启 Cursor 并确认命中工作区 .cursor/skills'
  }),
  Object.freeze({
    key: 'windsurf',
    displayName: 'Windsurf',
    target: Object.freeze({ root: 'repo', path: '.windsurf/skills' }),
    shadowPaths: Object.freeze([]),
    reloadHint: '重启 Windsurf 并确认命中工作区 .windsurf/skills'
  }),
  Object.freeze({
    key: 'cline',
    displayName: 'Cline',
    target: Object.freeze({ root: 'repo', path: '.cline/skills' }),
    shadowPaths: Object.freeze([]),
    reloadHint: '重开 Cline 会话并确认命中工作区 .cline/skills'
  }),
  Object.freeze({
    key: 'custom',
    displayName: '',
    target: Object.freeze({ root: 'repo', path: '' }),
    shadowPaths: Object.freeze([]),
    reloadHint: ''
  })
]);

function fail(code, detail) {
  return Object.assign(new Error(detail ? `${code}: ${detail}` : code), { code });
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function pathTextPattern(target) {
  const trimmed = resolve(target).replace(/[\\/]+$/, '');
  const sep = '(?:\\\\\\\\|\\\\/|\\\\|/)';
  if (!trimmed) return new RegExp(`${sep}+`, 'g');
  if (/^[A-Za-z]:$/.test(trimmed)) {
    return new RegExp(`${escapeRegExp(trimmed)}${sep}`, process.platform === 'win32' ? 'gi' : 'g');
  }
  const source = trimmed.split(/[\\/]+/).map((part) => escapeRegExp(part)).join(sep);
  return new RegExp(source, process.platform === 'win32' ? 'gi' : 'g');
}

function redactTextPath(text, target, replacement) {
  if (typeof text !== 'string' || !text || typeof target !== 'string' || !target) return text;
  return text.replace(pathTextPattern(target), replacement);
}

// QA-BOOT-08: strip absolute home/workspace prefixes from messages shown to UI/logs.
function redactPaths(text, root, home) {
  if (typeof text !== 'string' || !text) return text;
  let out = text;
  if (home) out = redactTextPath(out, home, '~');
  if (root) out = redactTextPath(out, root, '.');
  return out;
}

function redactError(error, root, home) {
  if (!error || typeof error !== 'object') return error;
  const out = { ...error };
  if (error.code !== undefined && out.code === undefined) out.code = error.code;
  if (typeof error.message === 'string') out.message = redactPaths(error.message, root, home);
  if (error.cause && typeof error.cause === 'object') out.cause = redactError(error.cause, root, home);
  return out;
}

function sha256Hex(value) {
  return createHash('sha256').update(value).digest('hex');
}

function stableStringify(value) {
  if (value === null || value === undefined) return 'null';
  if (typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map((item) => stableStringify(item)).join(',')}]`;
  const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
  return `{${keys.map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`;
}

function readJsonText(absPath) {
  return JSON.parse(readFileSync(absPath, 'utf8').replace(/^\uFEFF/, ''));
}

/* ── Path safety mirrors of tool/harness-adapters/projector.py ───────── */

function relativePathReason(path) {
  if (typeof path !== 'string' || !path) return 'missing';
  if (/[\\]/.test(path)) return 'backslash';
  if (/[:]/.test(path)) return 'drive-or-colon';
  if (/[\x00-\x1f$%~]/.test(path)) return 'invalid-character';
  if (path.startsWith('/')) return 'absolute';
  for (const part of path.split('/')) {
    if (!part) return 'empty-segment';
    if (part === '.' || part === '..') return 'traversal';
    if (part !== part.replace(/[. ]+$/, '')) return 'trailing-dot-or-space';
    if (WINDOWS_RESERVED_RE.test(part)) return 'reserved-device-name';
  }
  return null;
}

function namespaceReason(root, path) {
  if (root !== 'repo' && root !== 'user-home') return 'invalid-root';
  const rel = relativePathReason(path);
  if (rel) return rel;
  const lower = path.toLowerCase();
  const parts = lower.split('/');
  if (parts.includes('runtime')) return 'runtime-segment';
  if (root === 'repo' && RESERVED_REPO_DIRS.has(parts[0])) return 'reserved-repo-dir';
  if (root === 'user-home') {
    for (const prefix of SENSITIVE_HOME_PREFIXES) {
      if (lower === prefix || lower.startsWith(`${prefix}/`)) return 'sensitive-home-dir';
    }
  }
  return null;
}

function safeDotNamespace(path) {
  if (typeof path !== 'string' || !DOT_NAMESPACE_RE.test(path)) return false;
  const parts = path.toLowerCase().split('/');
  if (parts.includes('runtime') || RESERVED_REPO_DIRS.has(parts[0])) return false;
  return namespaceReason('user-home', path) === null;
}

function targetReason(clientId, root, path) {
  const base = namespaceReason(root, path);
  if (base) return base;
  const lower = path.toLowerCase();
  const idLower = String(clientId).toLowerCase();
  if (lower.startsWith(`${idLower}/`) || lower.startsWith(`.${idLower}/`)) return null;
  return safeDotNamespace(path) ? null : 'outside-client-namespace';
}

function shadowReason(clientId, root, path) {
  const base = namespaceReason(root, path);
  if (base) return base;
  const lower = path.toLowerCase();
  const idLower = String(clientId).toLowerCase();
  if (lower.startsWith(`${idLower}/`) || lower.startsWith(`.${idLower}/`)) return null;
  return safeDotNamespace(path) ? null : 'outside-client-namespace';
}

function overlaps(first, second) {
  if (first.root !== second.root) return false;
  const a = first.path.toLowerCase();
  const b = second.path.toLowerCase();
  return a === b || a.startsWith(`${b}/`) || b.startsWith(`${a}/`);
}

/* ── Filesystem inspection (read-only; never follows symlinks below base) */

function walkExisting(baseAbs, relPath) {
  const parts = relPath.split('/');
  let current = baseAbs;
  for (let index = 0; index < parts.length; index += 1) {
    current = join(current, parts[index]);
    let info;
    try {
      info = lstatSync(current);
    } catch (error) {
      if (error?.code === 'ENOENT' || error?.code === 'ENOTDIR') {
        return { exists: false, isDir: false, symlink: false, notDir: error.code === 'ENOTDIR' };
      }
      throw error;
    }
    if (info.isSymbolicLink()) return { exists: false, isDir: false, symlink: true, notDir: false };
    if (index < parts.length - 1 && !info.isDirectory()) return { exists: false, isDir: false, symlink: false, notDir: true };
    if (index === parts.length - 1) return { exists: true, isDir: info.isDirectory(), symlink: false, notDir: false };
  }
  return { exists: false, isDir: false, symlink: false, notDir: false };
}

function readBorrowedClient(absFile, clientId) {
  try {
    const info = lstatSync(absFile);
    if (info.isSymbolicLink() || !info.isFile() || info.size > 512 * 1024) return null;
    const text = readFileSync(absFile, 'utf8');
    const match = text.match(BORROWED_CLIENT_RE);
    if (!match) return null;
    return clientId && match[1] === clientId ? null : match[1];
  } catch {
    return null;
  }
}

function rootBase(root, home, kind) {
  return kind === 'repo' ? root : home;
}

function resolveHomeDir(homeDir) {
  if (homeDir === undefined || homeDir === null) return homedir();
  if (typeof homeDir !== 'string' || !homeDir || !isAbsolute(homeDir)) {
    throw fail('INVALID_REQUEST', 'homeDir 必须是绝对路径');
  }
  return resolve(homeDir);
}

function normalizeShadowList(shadowPaths) {
  if (!Array.isArray(shadowPaths)) return [];
  return shadowPaths
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({ root: typeof item.root === 'string' ? item.root : '', path: typeof item.path === 'string' ? item.path : '' }));
}

function detectShadowEntries({ root, home, shadowPaths, clientId }) {
  const rows = [];
  for (const item of normalizeShadowList(shadowPaths)) {
    const row = { root: item.root, path: item.path, exists: false, isDir: false, borrowedClient: null };
    if (namespaceReason(item.root, item.path)) {
      rows.push(row);
      continue;
    }
    const base = rootBase(root, home, item.root);
    const walked = walkExisting(base, item.path);
    if (walked.symlink) {
      row.exists = true;
      rows.push(row);
      continue;
    }
    row.exists = walked.exists;
    row.isDir = walked.isDir;
    if (walked.exists) {
      const abs = join(base, ...item.path.split('/'));
      if (walked.isDir) row.borrowedClient = readBorrowedClient(join(abs, 'SKILL.md'), clientId);
      else row.borrowedClient = readBorrowedClient(abs, clientId);
    }
    rows.push(row);
  }
  return rows;
}

/* ── Client map and host descriptors ─────────────────────────────────── */

function readHostsLight(root) {
  const dir = join(root, 'tool', 'harness-adapters', 'hosts');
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
      return { name, path: `tool/harness-adapters/hosts/${name}`, raw, descriptor };
    });
}

function readHostsStrict(root) {
  const hosts = readHostsLight(root);
  for (const host of hosts) {
    if (!host.descriptor || typeof host.descriptor !== 'object' || Array.isArray(host.descriptor)) {
      throw fail('HOSTS_INVALID', host.name);
    }
  }
  return hosts;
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
  const hosts = readHostsLight(root);
  const existingClients = clientMap.clients.map((row) => row.client);
  const id = typeof clientId === 'string' ? clientId.trim() : '';
  const clientExists = Boolean(id) && (existingClients.includes(id) || hosts.some((host) => host.name === `${id}.json`));

  let targetStatus;
  if (typeof targetPath !== 'string' || !targetPath) {
    targetStatus = 'invalid:missing-target';
  } else {
    const reason = targetReason(id || 'client', targetRoot, targetPath);
    if (reason) {
      targetStatus = `invalid:${reason}`;
    } else {
      const managed = managedLocations(hosts);
      const hit = managed.find((location) => overlaps({ root: targetRoot, path: targetPath }, location));
      if (hit) {
        targetStatus = `overlaps:${hit.shellId}`;
      } else {
        const walked = walkExisting(rootBase(root, home, targetRoot), targetPath);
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

function buildDescriptor({ clientId, displayName, platform, targetRoot, targetPath, shadows, reloadHint }) {
  const preflight = [{ id: 'frontmatter', rule: '统一补齐 YAML frontmatter', blocking: false }];
  const retirePaths = shadows.filter((item) => item.root === 'user-home');
  if (retirePaths.length) {
    preflight.push({
      id: 'retire-shadows',
      rule: '先消除用户级遮蔽，再开新会话验证',
      blocking: true,
      paths: retirePaths.map((item) => ({ root: item.root, path: item.path }))
    });
  }
  const hint = typeof reloadHint === 'string' && reloadHint.trim()
    ? reloadHint.trim()
    : `新开 ${displayName} 会话并确认命中${targetRoot === 'repo' ? '工作区' : '用户目录'} ${targetPath}`;
  return {
    shellId: clientId,
    client: clientId,
    platform,
    dispatch: 'delegated',
    targets: [{ root: targetRoot, path: targetPath, role: 'primary' }],
    projection: { forms: ['skill'], artifacts: [...ARTIFACTS] },
    writeSet: ARTIFACTS.map((name) => ({ root: targetRoot, path: `${targetPath}/${name}` })),
    preflight,
    shadowPaths: shadows.map((item) => ({ root: item.root, path: item.path })),
    rollbackSlot: { root: 'repo', path: `inbox/backup/harness-shell-vault/${clientId}` },
    reload: { kind: 'new-session', hint },
    activation: {
      signal: `新会话由 /wf、/wfa 或 /wfat 产生 ${platform}/runtime/runs 证据且 objective 带 [client:${clientId}]`,
      status: 'unverified'
    }
  };
}

function checkSpec({ root, home, clientMap, hosts, spec }) {
  const {
    clientId, displayName, platform, targetRoot, targetPath, shadowPaths, reloadHint
  } = spec;
  if (typeof clientId !== 'string' || !CLIENT_ID_RE.test(clientId)) {
    throw fail('INVALID_CLIENT_ID', '客户端 ID 只能是小写字母、数字和连字符（1–64 位），且以字母或数字开头');
  }
  if (typeof displayName !== 'string') throw fail('INVALID_DISPLAY_NAME', '显示名称必须是字符串');
  const name = displayName.trim();
  if (!name || name.length > 80 || /[\x00-\x1f\x7f]/.test(name)) {
    throw fail('INVALID_DISPLAY_NAME', '显示名称不能为空或含控制字符，且不超过 80 字');
  }
  if (typeof platform !== 'string' || !clientMap.platforms.includes(platform)) {
    throw fail('UNKNOWN_PLATFORM', String(platform ?? ''));
  }
  if (platform === clientId) throw fail('INVALID_PLATFORM', '委托客户端不能与所属平台同名');
  if (clientMap.clients.some((row) => row.client === clientId) || hosts.some((host) => host.name === `${clientId}.json`)) {
    throw fail('CLIENT_EXISTS', clientId);
  }
  if (!activePlatforms(clientMap).includes(platform)) throw fail('PLATFORM_NOT_ACTIVE', platform);
  if (targetRoot !== 'repo' && targetRoot !== 'user-home') throw fail('INVALID_TARGET', 'invalid-root');
  const tReason = targetReason(clientId, targetRoot, targetPath);
  if (tReason) throw fail('INVALID_TARGET', tReason);
  if (!Array.isArray(shadowPaths)) throw fail('INVALID_SHADOW', 'shadowPaths 必须是数组');
  const shadows = [];
  const seen = new Set();
  for (const item of shadowPaths) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) throw fail('INVALID_SHADOW', 'invalid-shape');
    const reason = shadowReason(clientId, item.root, item.path);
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
  if (walkExisting(rootBase(root, home, targetRoot), targetPath).symlink) throw fail('INVALID_TARGET', 'symlink');
  for (const shadow of shadows) {
    if (walkExisting(rootBase(root, home, shadow.root), shadow.path).symlink) throw fail('INVALID_SHADOW', 'symlink');
  }
  const descriptor = buildDescriptor({
    clientId, displayName: name, platform, targetRoot, targetPath, shadows, reloadHint
  });
  const clientEntry = { client: clientId, platform, dispatch: 'delegated', status: 'active', displayName: name };
  const filesToWrite = [
    { root: 'repo', path: 'config/client-map.json', role: 'client-map' },
    { root: 'repo', path: `tool/harness-adapters/hosts/${clientId}.json`, role: 'host-descriptor' },
    { root: 'repo', path: 'tool/harness-adapters/SHA256SUMS', role: 'sha256sums' },
    ...ARTIFACTS.map((name) => ({ root: targetRoot, path: `${targetPath}/${name}`, role: 'skill' }))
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

function computeBaseHashes(root) {
  const clientMapPath = join(root, 'config', 'client-map.json');
  const sumsPath = join(root, 'tool', 'harness-adapters', 'SHA256SUMS');
  if (!existsSync(clientMapPath)) throw fail('CLIENT_MAP_INVALID', 'config/client-map.json 不存在');
  if (!existsSync(sumsPath)) throw fail('VERSION_CONFLICT', 'SHA256SUMS 不存在');
  const clientMap = readFileSync(clientMapPath);
  const sums = readFileSync(sumsPath);
  const hostsDir = join(root, 'tool', 'harness-adapters', 'hosts');
  const names = existsSync(hostsDir) ? readdirSync(hostsDir).filter((name) => name.endsWith('.json')).sort() : [];
  const lines = names.map((name) => `${name} ${sha256Hex(readFileSync(join(hostsDir, name)))}\n`).join('');
  return {
    clientMap: sha256Hex(clientMap),
    sha256sums: sha256Hex(sums),
    hosts: sha256Hex(Buffer.from(lines, 'utf8'))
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
  const hosts = readHostsStrict(root);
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
  const baseHashes = computeBaseHashes(root);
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
      willResealAdapter: true,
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

let tmpCounter = 0;

function copyShadowNode(fromAbs, toAbs, relWithinShadow, context) {
  const info = lstatSync(fromAbs);
  if (info.isSymbolicLink()) return 'symlink';
  if (info.isFile()) {
    const bytes = readFileSync(fromAbs);
    mkdirSync(dirname(toAbs), { recursive: true });
    writeFileSync(toAbs, bytes);
    const verify = readFileSync(toAbs);
    if (!verify.equals(bytes)) throw fail('SHADOW_BACKUP_FAILED', `备份字节校验失败：${context.shadowPath}`);
    const digest = sha256Hex(bytes);
    const fileRel = relWithinShadow || '';
    const sourceRel = fileRel ? `${context.shadowPath}/${fileRel}` : context.shadowPath;
    const backupFileRel = fileRel ? `${context.backupPath}/${fileRel}` : context.backupPath;
    context.files.push({
      path: fileRel || basename(fromAbs),
      rel: fileRel,
      source: `~/${sourceRel}`,
      backupPath: backupFileRel,
      sha256: digest
    });
    return 'file';
  }
  if (info.isDirectory()) {
    mkdirSync(toAbs, { recursive: true });
    const entries = readdirSync(fromAbs, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      const childAbs = join(fromAbs, entry.name);
      const childInfo = lstatSync(childAbs);
      if (childInfo.isSymbolicLink()) continue;
      const childRel = relWithinShadow ? `${relWithinShadow}/${entry.name}` : entry.name;
      copyShadowNode(childAbs, join(toAbs, entry.name), childRel, context);
    }
    return 'directory';
  }
  return 'other';
}

function backupHomeShadows({ home, backupAbs, shadows }) {
  const entries = [];
  const skipped = [];
  const seen = new Set();
  for (const shadow of shadows) {
    if (!shadow || shadow.root !== 'user-home') continue;
    const key = `${shadow.root}:${shadow.path}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const parts = typeof shadow.path === 'string' ? shadow.path.split('/') : [];
    if (!parts.length || parts.some((part) => !part || part === '.' || part === '..' || /[\\/:]/.test(part))) {
      throw fail('SHADOW_BACKUP_FAILED', `遮蔽路径不合法：${shadow.path}`);
    }
    const walked = walkExisting(home, shadow.path);
    if (!walked.exists && !walked.symlink) continue;
    if (walked.symlink) {
      skipped.push({ path: shadow.path, reason: 'symlink' });
      continue;
    }
    const srcAbs = join(home, ...parts);
    const backupPath = ['home-shadows', shadow.root, ...parts].join('/');
    const destAbs = join(backupAbs, ...backupPath.split('/'));
    const context = { shadowPath: shadow.path, backupPath, files: [] };
    const kind = copyShadowNode(srcAbs, destAbs, '', context);
    if (kind === 'other') continue;
    const treeDigest = context.files.length === 1 && kind === 'file'
      ? context.files[0].sha256
      : sha256Hex(Buffer.from(context.files.map((file) => `${file.rel} ${file.sha256}\n`).join(''), 'utf8'));
    entries.push({
      root: shadow.root,
      path: shadow.path,
      source: `~/${shadow.path}`,
      backupPath,
      kind: kind === 'directory' ? 'directory' : 'file',
      sha256: treeDigest,
      files: context.files
    });
  }
  return { entries, skipped };
}

function atomicWrite(absPath, buffer) {
  mkdirSync(dirname(absPath), { recursive: true });
  const tmp = join(dirname(absPath), `.${basename(absPath)}.tmp-${process.pid}-${Date.now()}-${tmpCounter}`);
  tmpCounter += 1;
  try {
    writeFileSync(tmp, buffer);
    renameSync(tmp, absPath);
  } catch (error) {
    try {
      if (existsSync(tmp)) unlinkSync(tmp);
    } catch {
      /* best-effort cleanup */
    }
    throw error;
  }
}

function resealSha256sumsText(root) {
  const packageAbs = join(root, 'tool', 'harness-adapters');
  const entries = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (entry.name === '__pycache__') continue;
      const abs = join(dir, entry.name);
      if (entry.isDirectory()) walk(abs);
      else if (entry.isFile()) {
        const rel = relative(packageAbs, abs).split(sep).join('/');
        if (rel === 'SHA256SUMS') continue;
        entries.push({ rel, abs });
      }
    }
  };
  walk(packageAbs);
  entries.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  return entries.map(({ rel, abs }) => `${sha256Hex(readFileSync(abs))}  ${rel}\n`).join('');
}

function pythonEnv(root, home) {
  const env = {
    ...process.env,
    AI_ROOT: root,
    PYTHONUTF8: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    HOME: home,
    USERPROFILE: home
  };
  if (process.platform === 'win32') {
    for (const key of Object.keys(env)) {
      if (key.toUpperCase() === 'PATH' && typeof env[key] === 'string') {
        env[key] = env[key]
          .split(pathDelimiter)
          .filter((entry) => entry && !/(^|\/)microsoft\/windowsapps(\/|$)/i.test(entry.replace(/\\/g, '/')))
          .join(pathDelimiter);
      }
    }
  }
  return env;
}

function runJsonPython(root, home, scriptRel, args, { input, timeout } = {}) {
  const script = join(root, ...scriptRel.split('/'));
  if (!existsSync(script)) return { spawnError: `MISSING_SCRIPT: ${scriptRel}` };
  const result = spawnSync('python', ['-B', script, ...args], {
    cwd: root,
    env: pythonEnv(root, home),
    encoding: 'utf8',
    timeout,
    maxBuffer: 16 * 1024 * 1024,
    windowsHide: true,
    shell: false,
    ...(input !== undefined ? { input } : {})
  });
  if (result.error) {
    const code = result.error.code === 'ETIMEDOUT' ? 'TIMEOUT' : (result.error.code || 'SPAWN_FAILED');
    return { spawnError: `${code}: ${result.error.message || result.error}`, status: result.status ?? null };
  }
  let doc = null;
  try {
    doc = JSON.parse(String(result.stdout || '').trim());
  } catch {
    doc = null;
  }
  return { status: result.status, doc };
}

function evaluateValidate(root, home, clientId) {
  const run = runJsonPython(root, home, 'tool/harness-adapters/projector.py', ['validate'], { timeout: CHECK_TIMEOUT_MS });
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
  return {
    ok: true,
    okFlag: doc.ok,
    exitCode: run.status,
    sourceSha256: typeof doc.sourceSha256 === 'string' ? doc.sourceSha256 : null,
    rendererSha256: typeof doc.rendererSha256 === 'string' ? doc.rendererSha256 : null
  };
}

function runBridgeCheck(root, home, shellId) {
  const run = runJsonPython(root, home, 'tool/environment-bridge/bridge.py',
    ['upgrade-check', '--shell', shellId], { timeout: CHECK_TIMEOUT_MS });
  if (run.spawnError) return { ok: false, error: redactError({ code: 'BRIDGE_SPAWN_FAILED', message: run.spawnError }, root, home) };
  const envelope = run.doc;
  if (!envelope || envelope.schema !== 'ai-bridge-result/v1') {
    return { ok: false, error: { code: 'BRIDGE_RESPONSE_INVALID', message: `upgrade-check 输出不合法（退出码 ${run.status}）` } };
  }
  if (envelope.ok !== true) {
    return {
      ok: false,
      envelope,
      error: redactError({
        code: envelope.machine?.error?.code || envelope.error?.code || 'UPGRADE_CHECK_FAILED',
        message: envelope.machine?.error?.message || envelope.humanSummary || 'upgrade-check 被拒绝'
      }, root, home)
    };
  }
  const machine = envelope.machine;
  if (!machine || machine.shellId !== shellId || machine.verb !== 'upgrade-apply'
    || !HASH_RE.test(machine.to?.sourceSha256 || '') || !HASH_RE.test(machine.to?.rendererSha256 || '')) {
    return { ok: false, envelope, error: { code: 'BRIDGE_PREVIEW_INVALID', message: 'upgrade-check 计划缺少完整源/渲染哈希' } };
  }
  return { ok: true, envelope };
}

function runBridgeApply(root, home, shellId, previewEnvelope, { retireShadows = false } = {}) {
  const to = previewEnvelope.machine.to;
  const args = ['upgrade-apply', '--shell', shellId, '--source', to.sourceSha256, '--renderer', to.rendererSha256];
  if (retireShadows) args.push('--retire-shadows');
  const run = runJsonPython(root, home, 'tool/environment-bridge/bridge.py', args, {
    input: JSON.stringify(previewEnvelope),
    timeout: APPLY_TIMEOUT_MS
  });
  if (run.spawnError) return { ok: false, error: redactError({ code: 'BRIDGE_APPLY_FAILED', message: run.spawnError }, root, home) };
  const envelope = run.doc;
  if (!envelope || envelope.schema !== 'ai-bridge-result/v1') {
    return { ok: false, error: { code: 'BRIDGE_APPLY_FAILED', message: `upgrade-apply 输出不合法（退出码 ${run.status}）` } };
  }
  const ok = envelope.ok === true && envelope.machine?.ok !== false;
  if (!ok) {
    return {
      ok: false,
      error: redactError({
        code: envelope.machine?.error?.code || envelope.error?.code || 'BRIDGE_APPLY_FAILED',
        message: envelope.machine?.error?.message || envelope.humanSummary || 'upgrade-apply 被拒绝'
      }, root, home)
    };
  }
  return { ok: true, envelope, status: typeof envelope.machine?.status === 'string' ? envelope.machine.status : 'in-sync' };
}

function syncAmControlEntrySkills(root, home) {
  const controlRoot = join(root, 'architecture-manager', 'src', 'runtime', 'entry-skills');
  if (!existsSync(join(root, 'architecture-manager'))) return { ok: true, skipped: true, reason: 'architecture-manager absent' };
  const script = join(root, 'tool', 'harness-adapters', 'projector.py');
  if (!existsSync(script)) return { ok: false, error: { code: 'UNSUPPORTED_HOST', message: 'projector.py 不存在' } };
  const proc = spawnSync('python', ['-B', script, 'render', '--shell', 'architecture-manager'], {
    cwd: root,
    env: pythonEnv(root, home),
    encoding: 'utf8',
    timeout: 30000,
    maxBuffer: 4 * 1024 * 1024,
    windowsHide: true,
    shell: false
  });
  if (proc.error || proc.status !== 0 || !proc.stdout?.trim()) {
    return { ok: false, error: redactError({ code: 'AM_ENTRY_RENDER_FAILED', message: String(proc.error?.message || proc.stderr || 'render failed').slice(0, 300) }, root, home) };
  }
  let doc;
  try { doc = JSON.parse(proc.stdout); } catch {
    return { ok: false, error: { code: 'AM_ENTRY_RENDER_FAILED', message: 'render 输出不是合法 JSON' } };
  }
  if (doc?.ok !== true || !Array.isArray(doc.artifacts)) {
    return { ok: false, error: { code: 'AM_ENTRY_RENDER_FAILED', message: 'render 返回失败或缺少 artifacts' } };
  }
  const written = [];
  for (const artifact of doc.artifacts) {
    if (!artifact || typeof artifact.path !== 'string' || typeof artifact.content !== 'string') continue;
    const target = join(controlRoot, ...artifact.path.split('/'));
    atomicWrite(target, Buffer.from(artifact.content, 'utf8'));
    written.push(artifact.path);
  }
  return { ok: true, skipped: false, written, rendererSha256: doc.rendererSha256 };
}

function syncExistingShells(root, home, clientMap, newClientId) {
  const result = { applied: [], skipped: [], failed: [] };
  for (const shellId of existingOperableShells(clientMap)) {
    if (shellId === newClientId) continue;
    try {
      const check = runBridgeCheck(root, home, shellId);
      if (!check.ok) {
        if (check.error.code === 'VERSION_CONFLICT' && /local-tamper/i.test(check.error.message || '')) {
          result.skipped.push({ shellId, reason: 'local-tamper' });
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

function uniqueBackupDir(root, clientId, stamp) {
  let candidate = `inbox/backup/client-onboarding/${clientId}-${stamp}`;
  let suffix = 1;
  while (existsSync(join(root, ...candidate.split('/')))) {
    candidate = `inbox/backup/client-onboarding/${clientId}-${stamp}-${suffix}`;
    suffix += 1;
  }
  return candidate;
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
    currentHashes = computeBaseHashes(root);
  } catch (error) {
    throw fail('PLAN_PAYLOAD_MISMATCH', `基础文件不可读：${error?.message || error}`);
  }
  const expectedHashes = plan.baseHashes || {};
  if (currentHashes.clientMap !== expectedHashes.clientMap
    || currentHashes.sha256sums !== expectedHashes.sha256sums
    || currentHashes.hosts !== expectedHashes.hosts) {
    throw fail('PLAN_PAYLOAD_MISMATCH', '工作区基础文件已变化，请重新预览');
  }

  const clientMap = loadClientMap(root);
  const hosts = readHostsStrict(root);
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
    willResealAdapter: true,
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
  const hostPath = join(root, 'tool', 'harness-adapters', 'hosts', `${clientId}.json`);
  const originalClientMap = readFileSync(clientMapPath);
  const originalSums = readFileSync(sumsPath);
  const backupStamp = new Date().toISOString().replace(/[:.]/g, '-');
  const backupDir = uniqueBackupDir(root, clientId, backupStamp);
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
    const shadowBackup = backupHomeShadows({ home, backupAbs, shadows: spec.shadows });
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
    writeFileSync(join(backupAbs, 'backup.json'), `${JSON.stringify(backupMeta, null, 2)}\n`, 'utf8');
  } catch (error) {
    try { rmSync(backupAbs, { recursive: true, force: true }); } catch { /* ignore cleanup failure */ }
    if (error?.code === 'SHADOW_BACKUP_FAILED') throw fail('SHADOW_BACKUP_FAILED', redactPaths(String(error.message).replace(/^SHADOW_BACKUP_FAILED:\s*/, ''), root, home));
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
    try { atomicWrite(sumsPath, originalSums); } catch (error) { problems.push(redactPaths(`SHA256SUMS: ${error.message}`, root, home)); }
    try { if (existsSync(hostPath)) unlinkSync(hostPath); } catch (error) { problems.push(redactPaths(`host descriptor: ${error.message}`, root, home)); }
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
    // Step 3: re-seal SHA256SUMS deterministically
    try {
      const sumsText = resealSha256sumsText(root);
      atomicWrite(sumsPath, Buffer.from(sumsText, 'utf8'));
      steps.reseal = { ok: true, sha256: sha256Hex(Buffer.from(sumsText, 'utf8')) };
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

  // Step 6: optionally refresh other stale operable shells without risk flags
  if (syncExistingShellsFlag) {
    const updatedMap = loadClientMap(root);
    steps.existingShellsSync = syncExistingShells(root, home, updatedMap, clientId);
    steps.amControlEntrySkills = syncAmControlEntrySkills(root, home);
  }

  return buildResult(true, null, false);
}
