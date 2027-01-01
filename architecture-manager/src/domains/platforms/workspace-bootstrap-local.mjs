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
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync,
  renameSync, rmdirSync, rmSync, statSync, symlinkSync, unlinkSync, writeFileSync
} from 'node:fs';
import { homedir } from 'node:os';
import {
  basename, delimiter as pathDelimiter, dirname, isAbsolute, join, relative, resolve, sep
} from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateClientMap } from '../../core/client-map.mjs';
import { buildActivationCard } from './multi-end-doctor.mjs';

const MODULE_DIR = dirname(fileURLToPath(import.meta.url));
const DEFAULT_STARTER_ROOT = resolve(MODULE_DIR, '..', '..', 'runtime', 'starter-shell');

const HASH_RE = /^[0-9a-f]{64}$/;
const CLIENT_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
const PLATFORM_ID_RE = /^[a-z][a-z0-9-]{1,30}$/;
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
const WINDOWS_RESERVED_RE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i;
const ENTRY_NAMES = ['wf', 'wfa', 'wfat'];
const ENTRIES = {
  wf: { description: '调用共享工作流（/wf）。', command: 'dispatch --mode workflow --ident <workflow-id>' },
  wfa: { description: '以专家模式调用共享流程（/wfa）。', command: 'dispatch --mode agent --ident <expert-id>' },
  wfat: { description: '召唤专家团执行任务（/wfat）。', command: 'dispatch --mode team --ident <team-id>' }
};
const CHECK_TIMEOUT_MS = 60000;
const APPLY_TIMEOUT_MS = 180000;
const PROBE_TIMEOUT_MS = 8000;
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

const CLIENT_PROFILES = Object.freeze([
  {
    id: 'codebuddy',
    displayName: 'CodeBuddy',
    targetPath: '.codebuddy/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.codebuddy/skills/${name}` })),
    reloadHint: '新开 CodeBuddy 会话并确认命中工作区 .codebuddy/skills',
    homeMarkers: ['.codebuddy'],
    pathCommands: ['codebuddy'],
    workspaceMarkers: ['.codebuddy']
  },
  {
    id: 'antigravity',
    displayName: 'Antigravity',
    targetPath: '.agents/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.gemini/config/skills/${name}` })),
    reloadHint: '新开 Antigravity 会话并确认命中工作区 .agents/skills',
    homeMarkers: ['.gemini', '.antigravity'],
    pathCommands: ['agy'],
    workspaceMarkers: ['.agents']
  },
  {
    id: 'codex',
    displayName: 'Codex',
    targetPath: '.codex/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.codex/skills/${name}` })),
    reloadHint: '新开 Codex 会话并确认命中工作区 .codex/skills',
    homeMarkers: ['.codex'],
    pathCommands: ['codex'],
    workspaceMarkers: ['.codex']
  },
  {
    id: 'claude-code',
    displayName: 'Claude Code',
    targetPath: '.claude/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.claude/commands/${name}.md` })),
    reloadHint: '新开 Claude Code 会话并确认命中工作区 .claude/skills',
    homeMarkers: ['.claude'],
    pathCommands: ['claude'],
    workspaceMarkers: ['.claude']
  },
  {
    id: 'cursor',
    displayName: 'Cursor',
    targetPath: '.cursor/skills',
    shadows: [],
    reloadHint: '重启 Cursor 并确认命中工作区 .cursor/skills',
    homeMarkers: ['.cursor'],
    pathCommands: ['cursor'],
    workspaceMarkers: ['.cursor']
  },
  {
    id: 'windsurf',
    displayName: 'Windsurf',
    targetPath: '.windsurf/skills',
    shadows: [],
    reloadHint: '重启 Windsurf 并确认命中工作区 .windsurf/skills',
    homeMarkers: ['.codeium/windsurf', '.windsurf'],
    pathCommands: ['windsurf'],
    workspaceMarkers: ['.windsurf']
  },
  {
    id: 'cline',
    displayName: 'Cline',
    targetPath: '.cline/skills',
    shadows: [],
    reloadHint: '重开 Cline 会话并确认命中工作区 .cline/skills',
    homeMarkers: ['.cline'],
    pathCommands: ['cline'],
    workspaceMarkers: ['.cline']
  },
  {
    id: 'workbuddy',
    displayName: 'WorkBuddy',
    targetPath: '.workbuddy/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.workbuddy/skills/${name}` })),
    reloadHint: '新开 WorkBuddy 会话并确认命中工作区 .workbuddy/skills',
    homeMarkers: ['.workbuddy'],
    pathCommands: ['workbuddy'],
    workspaceMarkers: ['.workbuddy']
  },
  {
    id: 'zcode',
    displayName: 'ZCode',
    targetPath: '.zcode/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.zcode/skills/${name}` })),
    reloadHint: '新开 ZCode 会话并确认命中工作区 .zcode/skills',
    homeMarkers: ['.zcode'],
    pathCommands: ['zcode'],
    workspaceMarkers: ['.zcode']
  },
  {
    id: 'trae',
    displayName: 'Trae',
    targetPath: '.trae/skills',
    shadows: ['wf', 'wfa', 'wfat'].map((name) => ({ root: 'user-home', path: `.trae/skills/${name}` })),
    reloadHint: '新开 Trae 会话并确认命中工作区 .trae/skills',
    homeMarkers: ['.trae', '.trae-cn'],
    pathCommands: ['trae'],
    workspaceMarkers: ['.trae', '.trae-cn']
  },
  {
    id: 'qoder',
    displayName: 'Qoder',
    targetPath: '.qoder/skills',
    shadows: [],
    reloadHint: '新开 Qoder 会话并确认命中工作区 .qoder/skills',
    homeMarkers: ['.qoder'],
    pathCommands: ['qoder'],
    workspaceMarkers: ['.qoder']
  },
  {
    id: 'doubao',
    displayName: '豆包',
    targetPath: '.doubao/skills',
    shadows: [],
    reloadHint: '新开豆包会话并确认命中工作区 .doubao/skills',
    homeMarkers: ['.doubao'],
    pathCommands: ['doubao'],
    workspaceMarkers: ['.doubao']
  }
]);
const PROFILE_BY_ID = new Map(CLIENT_PROFILES.map((item) => [item.id, item]));

const PYTHON_PROBE_SOURCE = 'import importlib.util,json,sys;mods=["jsonschema","packaging"];miss=[m for m in mods if importlib.util.find_spec(m) is None];print(json.dumps({"executable":sys.executable,"version":list(sys.version_info[:3]),"missingDeps":miss}))';

function fail(code, detail) {
  return Object.assign(new Error(detail ? `${code}: ${detail}` : code), { code });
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

function jsonText(value) {
  return `${JSON.stringify(value, null, 2)}\n`;
}

function resolveHomeDir(homeDir) {
  if (homeDir === undefined || homeDir === null) return resolve(homedir());
  if (typeof homeDir !== 'string' || !homeDir || !isAbsolute(homeDir)) {
    throw fail('INVALID_REQUEST', 'homeDir 必须是绝对路径');
  }
  return resolve(homeDir);
}

function pathInside(child, parent) {
  const rel = relative(resolve(parent), resolve(child));
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

function isRealPathInside(childReal, parentReal) {
  const norm = (value) => (process.platform === 'win32' ? value.toLowerCase() : value);
  const rel = relative(norm(parentReal), norm(childReal));
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

// QA-BOOT-02: workspace path guard. Rejects any existing component that is a
// symlink/junction or whose resolved realpath escapes realRoot's boundary.
function assertSafeWorkspacePath(root, relOrAbsPath) {
  if (typeof relOrAbsPath !== 'string' || !relOrAbsPath) {
    throw fail('WORKSPACE_PATH_UNSAFE', '路径必须是非空字符串');
  }
  const base = resolve(root);
  let realRoot;
  try {
    realRoot = realpathSync(base);
  } catch (error) {
    throw fail('WORKSPACE_PATH_UNSAFE', `工作区根不可解析：${error?.message || error}`);
  }
  const candidate = isAbsolute(relOrAbsPath)
    ? resolve(relOrAbsPath)
    : resolve(base, ...relOrAbsPath.split('/'));
  const rel = relative(base, candidate);
  if (rel.startsWith('..') || isAbsolute(rel)) {
    throw fail('WORKSPACE_PATH_UNSAFE', `路径逃逸工作区：${relOrAbsPath}`);
  }
  if (rel === '') return candidate;
  const parts = rel.split(sep).filter(Boolean);
  let current = base;
  for (const part of parts) {
    current = join(current, part);
    let info;
    try {
      info = lstatSync(current);
    } catch (error) {
      if (error?.code === 'ENOENT' || error?.code === 'ENOTDIR') break;
      throw fail('WORKSPACE_PATH_UNSAFE', `路径组件不可检查：${part}`);
    }
    if (info.isSymbolicLink()) {
      throw fail('WORKSPACE_PATH_UNSAFE', `路径组件是符号链接或联接点：${part}`);
    }
    let realCurrent;
    try {
      realCurrent = realpathSync(current);
    } catch (error) {
      throw fail('WORKSPACE_PATH_UNSAFE', `路径组件不可解析：${part}`);
    }
    if (!isRealPathInside(realCurrent, realRoot)) {
      throw fail('WORKSPACE_PATH_UNSAFE', `路径组件越界：${part}`);
    }
  }
  return candidate;
}

function redactHome(absPath, home) {
  if (typeof absPath !== 'string' || !absPath) return absPath;
  const resolved = resolve(absPath);
  const base = resolve(home);
  const same = process.platform === 'win32' ? resolved.toLowerCase() === base.toLowerCase() : resolved === base;
  if (same) return '~';
  if (pathInside(resolved, base)) {
    return `~/${relative(base, resolved).split(sep).join('/')}`;
  }
  return resolved;
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function pathTextVariants(target) {
  const abs = resolve(target);
  const variants = new Set();
  const add = (value) => { if (value) variants.add(value); };
  for (const base of [abs, abs.replace(/\\/g, '/'), abs.replace(/\//g, '\\')]) {
    add(base);
    add(base.replace(/\\/g, '\\\\'));
    add(base.replace(/\//g, '\\/'));
  }
  return [...variants].sort((a, b) => b.length - a.length);
}

function redactTextPath(text, target, replacement) {
  if (typeof text !== 'string' || !text || typeof target !== 'string' || !target) return text;
  let out = text;
  for (const variant of pathTextVariants(target)) {
    const pattern = new RegExp(escapeRegExp(variant), process.platform === 'win32' ? 'gi' : 'g');
    out = out.replace(pattern, replacement);
  }
  return out;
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
  if (typeof out.message === 'string') out.message = redactPaths(out.message, root, home);
  if (out.cause && typeof out.cause === 'object') out.cause = redactError(out.cause, root, home);
  return out;
}

function expandHome(value, home) {
  if (typeof value !== 'string') return null;
  if (value === '~') return resolve(home);
  if (value.startsWith('~/') || value.startsWith('~\\')) return resolve(home, value.slice(2));
  return value;
}

function validateStableId(value, label) {
  if (typeof value !== 'string' || !value || value.length > 64) throw fail('INVALID_REQUEST', `${label} 非法`);
  if (/[\x00-\x1f\\/:*?"<>|]/.test(value)) throw fail('INVALID_REQUEST', `${label} 非法`);
  if (WINDOWS_RESERVED_RE.test(value)) throw fail('INVALID_REQUEST', `${label} 非法`);
  return value;
}

function validatePlatformId(value) {
  if (typeof value !== 'string' || !PLATFORM_ID_RE.test(value)) {
    throw fail('INVALID_PLATFORM_ID', '平台 ID 只能是小写字母、数字和连字符（2–31 位，字母开头）');
  }
  if (RESERVED_REPO_DIRS.has(value.toLowerCase()) || WINDOWS_RESERVED_RE.test(value)) {
    throw fail('INVALID_PLATFORM_ID', `平台 ID 与保留目录冲突：${value}`);
  }
  return value;
}

/* ── Starter shell (bundled, immutable template) ─────────────────────── */

function listTreeFiles(dir, base = dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (entry.name === '__pycache__' || entry.name === '.pytest_cache') continue;
    const abs = join(dir, entry.name);
    if (entry.isDirectory()) listTreeFiles(abs, base, out);
    else if (entry.isFile()) out.push({ abs, rel: relative(base, abs).split(sep).join('/') });
  }
  return out;
}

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

function readHostsLight(root) {
  const dir = join(root, 'tool', 'harness-adapters', 'hosts');
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((name) => name.endsWith('.json'))
    .sort()
    .map((name) => {
      const abs = join(dir, name);
      let descriptor = null;
      try {
        descriptor = JSON.parse(readFileSync(abs, 'utf8').replace(/^\uFEFF/, ''));
      } catch {
        descriptor = null;
      }
      return { name, stem: name.slice(0, -'.json'.length), abs, descriptor };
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

function hashHostsDir(root) {
  const hosts = readHostsLight(root);
  const lines = hosts.map((host) => `${host.name} ${sha256Hex(readFileSync(host.abs))}\n`).join('');
  return sha256Hex(Buffer.from(lines, 'utf8'));
}

function treeHash(dir) {
  if (!existsSync(dir) || !statSync(dir).isDirectory()) return null;
  const files = listTreeFiles(dir);
  const lines = files.map(({ abs, rel }) => `${rel} ${sha256Hex(readFileSync(abs))}\n`).join('');
  return sha256Hex(Buffer.from(lines, 'utf8'));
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
  return {
    sourceSha256: sha256Hex(Buffer.from(JSON.stringify(ordered), 'utf8')),
    rendererSha256: sha256Hex(readFileSync(sumsPath)),
    rules: readFileSync(rulesPath, 'utf8')
  };
}

function computeBaseHashes(root, platformId) {
  const mapPath = join(root, 'config', 'client-map.json');
  const sumsPath = join(root, 'tool', 'harness-adapters', 'SHA256SUMS');
  const hashes = {
    clientMap: existsSync(mapPath) ? sha256Hex(readFileSync(mapPath)) : null,
    sha256sums: existsSync(sumsPath) ? sha256Hex(readFileSync(sumsPath)) : null,
    hosts: hashHostsDir(root),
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

function normalizeVersion(value) {
  if (Array.isArray(value) && value.length >= 2) {
    const nums = value.map((item) => Number(item));
    if (nums.every((item) => Number.isFinite(item))) return nums.slice(0, 3);
  }
  if (typeof value === 'string') {
    const match = value.match(/(\d+)\.(\d+)(?:\.(\d+))?/);
    if (match) return [Number(match[1]), Number(match[2]), Number(match[3] || 0)];
  }
  if (value && typeof value === 'object' && Number.isFinite(Number(value.major))) {
    return [Number(value.major), Number(value.minor || 0), Number(value.micro || 0)];
  }
  return null;
}

function versionRank(version) {
  if (!version) return null;
  const [major, minor] = version;
  return { supported: major > 3 || (major === 3 && minor >= 9), preferred: major > 3 || (major === 3 && minor >= 10) };
}

function effectEnv(env) {
  const merged = {};
  const assign = (source) => {
    if (!source || typeof source !== 'object') return;
    for (const [key, value] of Object.entries(source)) {
      if (process.platform === 'win32' && key.toUpperCase() === 'PATH') {
        for (const existing of Object.keys(merged)) {
          if (existing.toUpperCase() === 'PATH') delete merged[existing];
        }
        merged.PATH = value;
      } else {
        merged[key] = value;
      }
    }
  };
  assign(process.env);
  assign(env);
  return merged;
}

function isWindowsStorePythonAlias(exePath) {
  if (typeof exePath !== 'string' || !exePath) return false;
  const matches = (value) => {
    const normalized = String(value).replace(/\\/g, '/').toLowerCase();
    return /(^|\/)microsoft\/windowsapps(\/|$)/.test(normalized);
  };
  if (matches(exePath)) return true;
  try {
    return matches(realpathSync(exePath));
  } catch {
    return false;
  }
}

function stripWindowsAppsPathValue(pathValue) {
  if (typeof pathValue !== 'string' || !pathValue) return pathValue;
  return pathValue
    .split(pathDelimiter)
    .filter((entry) => entry && !isWindowsStorePythonAlias(entry))
    .join(pathDelimiter);
}

function cleanWindowsPathEnv(env) {
  const merged = effectEnv(env);
  if (process.platform !== 'win32') return merged;
  for (const key of Object.keys(merged)) {
    if (key.toUpperCase() === 'PATH' && typeof merged[key] === 'string') {
      merged[key] = stripWindowsAppsPathValue(merged[key]);
    }
  }
  return merged;
}

function probePythonCandidate(command, prefixArgs, env) {
  if (isWindowsStorePythonAlias(command)) return null;
  let result;
  try {
    result = spawnSync(command, [...prefixArgs, '-B', '-c', PYTHON_PROBE_SOURCE], {
      env,
      encoding: 'utf8',
      timeout: PROBE_TIMEOUT_MS,
      maxBuffer: 1024 * 1024,
      windowsHide: true,
      shell: false
    });
  } catch {
    return null;
  }
  if (result.error || result.status !== 0) return null;
  const lines = String(result.stdout || '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    if (!lines[i].startsWith('{')) continue;
    try {
      const doc = JSON.parse(lines[i]);
      if (!doc || typeof doc.executable !== 'string' || !doc.executable) continue;
      if (isWindowsStorePythonAlias(doc.executable)) continue;
      let info;
      try {
        info = statSync(doc.executable);
      } catch {
        continue;
      }
      if (!info.isFile()) continue;
      const version = normalizeVersion(doc.version);
      if (!version) continue;
      const missingDeps = Array.isArray(doc.missingDeps) ? doc.missingDeps.filter((item) => typeof item === 'string' && item) : [];
      const rank = versionRank(version);
      return {
        executable: doc.executable,
        version,
        versionString: version.join('.'),
        supported: rank.supported,
        preferred: rank.preferred,
        depsOk: missingDeps.length === 0,
        missingDeps
      };
    } catch {
      // try previous line
    }
  }
  return null;
}

function probePython({ env = {} } = {}) {
  const merged = cleanWindowsPathEnv(env);
  const runs = [];
  for (const key of Object.keys(env || {})) {
    if (key.toUpperCase() === 'PYTHON' || key.toUpperCase() === 'PYTHON3') {
      const value = env[key];
      if (typeof value === 'string' && value.trim()) runs.push([value.trim(), []]);
    }
  }
  if (process.platform === 'win32') {
    runs.push(['py', ['-3']], ['python', []], ['python3', []]);
    for (const dir of pathEntries(merged)) {
      if (isWindowsStorePythonAlias(dir)) continue;
      for (const name of ['python.exe', 'python3.exe', 'python', 'python3']) {
        const candidate = join(dir, name);
        try {
          if (existsSync(candidate) && statSync(candidate).isFile() && !isWindowsStorePythonAlias(candidate)) {
            runs.push([candidate, []]);
          }
        } catch {
          // ignore unreadable PATH candidate
        }
      }
    }
  } else {
    runs.push(['python3', []], ['python', []]);
  }
  const seen = new Set();
  const candidates = [];
  for (const [command, prefixArgs] of runs) {
    const key = `${command}\u0000${prefixArgs.join(' ')}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const found = probePythonCandidate(command, prefixArgs, merged);
    if (!found) continue;
    const duplicate = candidates.some((item) => (process.platform === 'win32'
      ? item.executable.toLowerCase() === found.executable.toLowerCase()
      : item.executable === found.executable));
    if (duplicate) continue;
    candidates.push(found);
  }
  const chosen = candidates.find((item) => item.depsOk && item.preferred)
    || candidates.find((item) => item.depsOk && item.supported)
    || candidates.find((item) => item.preferred)
    || candidates.find((item) => item.supported)
    || candidates[0]
    || null;
  if (!chosen) {
    return {
      found: false,
      executable: null,
      version: null,
      versionString: null,
      supported: false,
      preferred: false,
      candidates: [],
      reason: '未在本机 PATH 或 PYTHON/PYTHON3 中找到 Python'
    };
  }
  const missingNote = Array.isArray(chosen.missingDeps) && chosen.missingDeps.length
    ? `缺少依赖：${chosen.missingDeps.join(', ')}`
    : null;
  return {
    found: true,
    executable: chosen.executable,
    version: chosen.version,
    versionString: chosen.versionString,
    supported: chosen.supported,
    preferred: chosen.preferred,
    candidates,
    reason: !chosen.supported
      ? `Python ${chosen.versionString} 低于最低要求 3.9（建议 3.10+）`
      : missingNote
  };
}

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

function walkLstat(base, relPath) {
  const parts = relPath.split('/');
  let current = base;
  for (let index = 0; index < parts.length; index += 1) {
    current = join(current, parts[index]);
    let info;
    try {
      info = lstatSync(current);
    } catch (error) {
      if (error?.code === 'ENOENT' || error?.code === 'ENOTDIR') return { exists: false, isDir: false, symlink: false };
      throw error;
    }
    if (info.isSymbolicLink()) return { exists: false, isDir: false, symlink: true };
    if (index === parts.length - 1) return { exists: true, isDir: info.isDirectory(), symlink: false };
    if (!info.isDirectory()) return { exists: false, isDir: false, symlink: false };
  }
  return { exists: false, isDir: false, symlink: false };
}

function pathEntries(env) {
  const merged = effectEnv(env);
  for (const key of Object.keys(merged)) {
    if (key.toUpperCase() === 'PATH' && typeof merged[key] === 'string') {
      return merged[key].split(pathDelimiter).filter(Boolean);
    }
  }
  return [];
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
      const state = walkLstat(homeDir, marker);
      if (state.exists) evidence.push({ kind: 'home', location: redactHome(join(homeDir, ...marker.split('/')), homeDir) });
    }
    const onPath = findOnPath(env, profile.pathCommands);
    if (onPath) evidence.push({ kind: 'path', location: onPath });
    for (const marker of profile.workspaceMarkers) {
      const state = walkLstat(workspaceRoot, marker);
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

const BORROWED_CLIENT_RE = /\[client:([a-z0-9][a-z0-9-]{0,63})\]/;

function readBorrowedClient(absFile, clientId) {
  try {
    const info = lstatSync(absFile);
    if (info.isSymbolicLink() || !info.isFile() || info.size > 512 * 1024) return null;
    const match = readFileSync(absFile, 'utf8').match(BORROWED_CLIENT_RE);
    if (!match) return null;
    return clientId && match[1] === clientId ? null : match[1];
  } catch {
    return null;
  }
}

function borrowedForShadow(homeDir, relPath, clientId) {
  const abs = join(homeDir, ...relPath.split('/'));
  try {
    const info = lstatSync(abs);
    if (info.isSymbolicLink()) return null;
    if (info.isDirectory()) return readBorrowedClient(join(abs, 'SKILL.md'), clientId);
    if (info.isFile()) return readBorrowedClient(abs, clientId);
  } catch {
    return null;
  }
  return null;
}

function detectBlockingShadows(homeDir, clientIds) {
  const result = [];
  for (const clientId of clientIds) {
    const profile = PROFILE_BY_ID.get(clientId);
    if (!profile) continue;
    for (const shadow of profile.shadows) {
      if (shadow.root !== 'user-home') continue;
      const state = walkLstat(homeDir, shadow.path);
      if (state.exists || state.symlink) {
        result.push({
          clientId,
          root: shadow.root,
          path: shadow.path,
          displayPath: redactHome(join(homeDir, ...shadow.path.split('/')), homeDir),
          symlink: state.symlink,
          borrowedClient: borrowedForShadow(homeDir, shadow.path, clientId)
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
      const state = walkLstat(home, shadow.path);
      if (state.exists || state.symlink) shadows.push({
        clientId: client.id,
        root: shadow.root,
        path: shadow.path,
        displayPath: shadow.displayPath,
        symlink: state.symlink,
        borrowedClient: borrowedForShadow(home, shadow.path, client.id)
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

function renderSkill(entry, { platform, client, dispatch, sourceText, sourceSha, rendererSha }) {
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
    rollbackSlot: { root: 'repo', path: `inbox/backup/harness-shell-vault/${platformId}` },
    reload: { kind: 'new-session', hint: `新开会话并核对工作区 ${targetPath} 独立入口与来源标记` },
    activation: {
      signal: (`新会话由 /wf、/wfa 或 /wfat 产生 ${platformId}/runtime/runs 证据且 objective 带 [client:${platformId}]`) || notesText,
      status: 'unverified'
    }
  };
}

function buildDelegatedDescriptor({ clientId, displayName, platformId, targetPath, shadows, reloadHint }) {
  const preflight = [{ id: 'frontmatter', rule: '统一补齐 YAML frontmatter', blocking: false }];
  const retire = shadows.filter((item) => item.root === 'user-home');
  if (retire.length) {
    preflight.push({
      id: 'retire-shadows',
      rule: '先消除用户级遮蔽，再开新会话验证',
      blocking: true,
      paths: retire.map((item) => ({ root: item.root, path: item.path }))
    });
  }
  const hint = typeof reloadHint === 'string' && reloadHint.trim()
    ? reloadHint.trim()
    : `新开 ${displayName} 会话并确认命中工作区 ${targetPath}`;
  return {
    shellId: clientId,
    client: clientId,
    platform: platformId,
    dispatch: 'delegated',
    targets: [{ root: 'repo', path: targetPath, role: 'primary' }],
    projection: { forms: ['skill'], artifacts: ENTRY_NAMES.map((name) => `${name}/SKILL.md`) },
    writeSet: ENTRY_NAMES.map((name) => ({ root: 'repo', path: `${targetPath}/${name}/SKILL.md` })),
    preflight,
    shadowPaths: shadows.map((item) => ({ root: item.root, path: item.path })),
    rollbackSlot: { root: 'repo', path: `inbox/backup/harness-shell-vault/${clientId}` },
    reload: { kind: 'new-session', hint },
    activation: {
      signal: `新会话由 /wf、/wfa 或 /wfat 产生 ${platformId}/runtime/runs 证据且 objective 带 [client:${clientId}]`,
      status: 'unverified'
    }
  };
}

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

function namespaceReason(rootKind, path) {
  if (rootKind !== 'repo' && rootKind !== 'user-home') return 'invalid-root';
  const rel = relativePathReason(path);
  if (rel) return rel;
  const lower = path.toLowerCase();
  const parts = lower.split('/');
  if (parts.includes('runtime')) return 'runtime-segment';
  if (rootKind === 'repo' && RESERVED_REPO_DIRS.has(parts[0])) return 'reserved-repo-dir';
  if (rootKind === 'user-home') {
    for (const prefix of SENSITIVE_HOME_PREFIXES) {
      if (lower === prefix || lower.startsWith(`${prefix}/`)) return 'sensitive-home-dir';
    }
  }
  return null;
}

function safeSkillPrimary(path, shellId) {
  const reason = namespaceReason('repo', path);
  if (reason) return reason;
  const lower = path.toLowerCase();
  if (lower.startsWith(`${shellId.toLowerCase()}/`)) return null;
  if (lower.startsWith(`.${shellId.toLowerCase()}/`)) return null;
  if (DOT_NAMESPACE_RE.test(path) && !lower.split('/').includes('runtime') && !RESERVED_REPO_DIRS.has(lower.split('/')[0])) {
    const parts = path.split('/');
    if (parts[0].toLowerCase().startsWith('.') && safeDotNamespace(path)) return null;
  }
  return 'outside-client-namespace';
}

function safeDotNamespace(path) {
  if (typeof path !== 'string' || !DOT_NAMESPACE_RE.test(path)) return false;
  const parts = path.toLowerCase().split('/');
  if (parts.includes('runtime') || RESERVED_REPO_DIRS.has(parts[0])) return false;
  return namespaceReason('user-home', path) === null;
}

function overlaps(first, second) {
  if (first.root !== second.root) return false;
  const a = first.path.toLowerCase();
  const b = second.path.toLowerCase();
  return a === b || a.startsWith(`${b}/`) || b.startsWith(`${a}/`);
}

function normalizeDisplayName(rawDisplayName) {
  if (typeof rawDisplayName !== 'string' || !rawDisplayName.trim()
    || rawDisplayName.length > 80 || /[\x00-\x1f\x7f]/.test(rawDisplayName)) {
    throw fail('INVALID_DISPLAY_NAME', '显示名称不能为空或含控制字符，且不超过 80 字');
  }
  return rawDisplayName.trim();
}

function validateSelectedClientIds(rawSelected, platformId) {
  if (!Array.isArray(rawSelected)) throw fail('INVALID_REQUEST', 'selectedClients 必须是数组');
  const selectedClientIds = [];
  const seenClients = new Set();
  for (const item of rawSelected) {
    if (typeof item !== 'string' || !CLIENT_ID_RE.test(item)) {
      throw fail('INVALID_CLIENT_ID', '客户端 ID 只能是小写字母、数字和连字符（1–64 位），且以字母或数字开头');
    }
    if (RESERVED_REPO_DIRS.has(item.toLowerCase()) || WINDOWS_RESERVED_RE.test(item)) {
      throw fail('INVALID_CLIENT_ID', `客户端 ID 与保留目录冲突：${item}`);
    }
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
    'inbox/backup'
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
  for (const clientId of selectedClientIds) {
    const profile = PROFILE_BY_ID.get(clientId);
    const targetPath = profile?.targetPath || `${clientId}/skills`;
    const shadows = (profile?.shadows || []).map((item) => ({ root: item.root, path: item.path }));
    const name = normalizeDisplayName(clientDisplayNames[clientId] || profile?.displayName || clientId);
    const reloadHint = profile?.reloadHint || '';
    descriptors[clientId] = buildDelegatedDescriptor({
      clientId, displayName: name, platformId, targetPath, shadows, reloadHint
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
    baseHashes: computeBaseHashes(root, platformId),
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

/* ── Home shadow backup before retirement (QA-BOOT-01) ───────────────── */

function copyShadowNode(fromAbs, toAbs, relWithinShadow, context) {
  const info = lstatSync(fromAbs);
  if (info.isSymbolicLink()) return 'symlink';
  if (info.isFile()) {
    const bytes = readFileSync(fromAbs);
    mkdirSync(dirname(toAbs), { recursive: true });
    writeFileSync(toAbs, bytes);
    const verify = readFileSync(toAbs);
    if (!verify.equals(bytes)) {
      throw fail('SHADOW_BACKUP_FAILED', `备份字节校验失败：${context.shadowPath}`);
    }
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

function backupBlockingShadows({ root, home, backupAbs, shadows }) {
  const entries = [];
  const skipped = [];
  const seen = new Set();
  for (const shadow of shadows) {
    const key = `${shadow.root}:${shadow.path}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const parts = typeof shadow.path === 'string' ? shadow.path.split('/') : [];
    if (!parts.length || parts.some((part) => !part || part === '.' || part === '..' || /[\\/:]/.test(part))) {
      throw fail('SHADOW_BACKUP_FAILED', `遮蔽路径不合法：${shadow.path}`);
    }
    const state = walkLstat(home, shadow.path);
    if (!state.exists && !state.symlink) continue;
    if (state.symlink) {
      skipped.push({ clientId: shadow.clientId || null, path: shadow.path, reason: 'symlink' });
      continue;
    }
    const srcAbs = join(home, ...parts);
    const backupPath = ['home-shadows', shadow.root || 'user-home', ...parts].join('/');
    const destAbs = join(backupAbs, ...backupPath.split('/'));
    assertSafeWorkspacePath(root, destAbs);
    const context = {
      shadowPath: shadow.path,
      backupPath,
      files: []
    };
    const kind = copyShadowNode(srcAbs, destAbs, '', context);
    if (kind === 'other') continue;
    const treeDigest = context.files.length === 1 && kind === 'file'
      ? context.files[0].sha256
      : sha256Hex(Buffer.from(context.files.map((file) => `${file.rel} ${file.sha256}\n`).join(''), 'utf8'));
    entries.push({
      clientId: shadow.clientId || null,
      root: shadow.root || 'user-home',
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

/* ── Apply: backup, 7 steps, byte-level rollback ─────────────────────── */

let tmpCounter = 0;

function atomicWrite(absPath, buffer, safeRoot) {
  if (safeRoot) assertSafeWorkspacePath(safeRoot, absPath);
  mkdirSync(dirname(absPath), { recursive: true });
  const tmp = join(dirname(absPath), `.${basename(absPath)}.tmp-${process.pid}-${Date.now()}-${tmpCounter}`);
  tmpCounter += 1;
  try {
    writeFileSync(tmp, buffer);
    renameSync(tmp, absPath);
  } catch (error) {
    try { if (existsSync(tmp)) unlinkSync(tmp); } catch { /* best-effort */ }
    throw error;
  }
}

function snapshotPath(abs) {
  let info;
  try {
    info = lstatSync(abs);
  } catch (error) {
    if (error?.code === 'ENOENT') return { exists: false };
    throw error;
  }
  if (info.isSymbolicLink()) return { exists: true, type: 'link', target: readlinkSync(abs) };
  if (info.isFile()) return { exists: true, type: 'file', bytes: readFileSync(abs) };
  if (info.isDirectory()) {
    const entries = [];
    const walk = (dir, relBase) => {
      for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
        const childAbs = join(dir, entry.name);
        const rel = relBase ? `${relBase}/${entry.name}` : entry.name;
        const childInfo = lstatSync(childAbs);
        if (childInfo.isSymbolicLink()) entries.push({ rel, type: 'link', target: readlinkSync(childAbs) });
        else if (childInfo.isDirectory()) { entries.push({ rel, type: 'dir' }); walk(childAbs, rel); }
        else if (childInfo.isFile()) entries.push({ rel, type: 'file', bytes: readFileSync(childAbs) });
      }
    };
    walk(abs, '');
    return { exists: true, type: 'dir', entries };
  }
  return { exists: true, type: 'other' };
}

function restorePath(abs, snap) {
  try { rmSync(abs, { recursive: true, force: true }); } catch { /* ignore */ }
  if (!snap.exists) return;
  if (snap.type === 'file') {
    mkdirSync(dirname(abs), { recursive: true });
    writeFileSync(abs, snap.bytes);
    return;
  }
  if (snap.type === 'link') {
    mkdirSync(dirname(abs), { recursive: true });
    symlinkSync(snap.target, abs);
    return;
  }
  if (snap.type === 'dir') {
    mkdirSync(abs, { recursive: true });
    for (const entry of snap.entries) {
      const target = join(abs, ...entry.rel.split('/'));
      if (entry.type === 'dir') mkdirSync(target, { recursive: true });
      else if (entry.type === 'file') {
        mkdirSync(dirname(target), { recursive: true });
        writeFileSync(target, entry.bytes);
      } else if (entry.type === 'link') {
        mkdirSync(dirname(target), { recursive: true });
        symlinkSync(entry.target, target);
      }
    }
  }
}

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

function createTransaction(root) {
  const records = new Map();
  const order = [];
  const createdDirs = new Set();
  return {
    capture(abs) {
      if (records.has(abs)) return;
      records.set(abs, snapshotPath(abs));
      order.push(abs);
    },
    ensureDirs(dir) {
      assertSafeWorkspacePath(root, dir);
      const missing = [];
      let current = resolve(dir);
      while (!existsSync(current)) {
        missing.push(current);
        const parent = dirname(current);
        if (parent === current) break;
        current = parent;
      }
      for (const item of missing.reverse()) {
        assertSafeWorkspacePath(root, item);
        mkdirSync(item, { recursive: true });
        createdDirs.add(item);
      }
    },
    write(abs, buffer) {
      assertSafeWorkspacePath(root, abs);
      this.capture(abs);
      this.ensureDirs(dirname(abs));
      atomicWrite(abs, buffer, root);
    },
    remove(abs) {
      assertSafeWorkspacePath(root, abs);
      this.capture(abs);
      if (existsSync(abs)) unlinkSync(abs);
    },
    rollback() {
      const problems = [];
      for (const abs of order.slice().reverse()) {
        try {
          restorePath(abs, records.get(abs));
        } catch (error) {
          problems.push(`${abs}: ${error?.message || error}`);
        }
      }
      for (const dir of [...createdDirs].sort((a, b) => b.length - a.length)) {
        try {
          if (existsSync(dir) && readdirSync(dir).length === 0) rmdirSync(dir);
        } catch {
          // best effort for empty directories
        }
      }
      return problems;
    }
  };
}

function resealSha256sumsText(root) {
  const packageAbs = join(root, 'tool', 'harness-adapters');
  const entries = listTreeFiles(packageAbs).filter(({ rel }) => rel !== 'SHA256SUMS');
  entries.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  return entries.map(({ abs, rel }) => `${sha256Hex(readFileSync(abs))}  ${rel}\n`).join('');
}

function pythonEnv(root, home) {
  return {
    ...process.env,
    AI_ROOT: root,
    PYTHONUTF8: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    HOME: home,
    USERPROFILE: home
  };
}

function parseLastJson(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try { return JSON.parse(raw); } catch { /* fall through to last line scan */ }
  const lines = raw.split(/\r?\n/);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const line = lines[i].trim();
    if (!line.startsWith('{')) continue;
    try { return JSON.parse(line); } catch { /* continue */ }
  }
  return null;
}

function runJsonPython(root, home, pythonBin, scriptRel, args, { input, timeout, envExtra } = {}) {
  const script = join(root, ...scriptRel.split('/'));
  if (!existsSync(script)) return { spawnError: `MISSING_SCRIPT: ${scriptRel}` };
  const result = spawnSync(pythonBin, ['-B', script, ...args], {
    cwd: root,
    env: { ...pythonEnv(root, home), ...(envExtra || {}) },
    encoding: 'utf8',
    timeout,
    maxBuffer: 16 * 1024 * 1024,
    windowsHide: true,
    shell: false,
    ...(input !== undefined ? { input } : {})
  });
  if (result.error) {
    const code = result.error.code === 'ETIMEDOUT' ? 'TIMEOUT' : (result.error.code || 'SPAWN_FAILED');
    return { spawnError: redactPaths(`${code}: ${result.error.message || result.error}`, root, home), status: result.status ?? null };
  }
  return { status: result.status, doc: parseLastJson(result.stdout), stdout: result.stdout, stderr: result.stderr };
}

function runBridgeCheck(root, home, pythonBin, shellId) {
  const run = runJsonPython(root, home, pythonBin, 'tool/environment-bridge/bridge.py', ['upgrade-check', '--shell', shellId], { timeout: CHECK_TIMEOUT_MS });
  if (run.spawnError) return { ok: false, error: { code: 'BRIDGE_SPAWN_FAILED', message: redactPaths(run.spawnError, root, home) } };
  const envelope = run.doc;
  if (!envelope || envelope.schema !== 'ai-bridge-result/v1') {
    return { ok: false, error: { code: 'BRIDGE_RESPONSE_INVALID', message: `upgrade-check 输出不合法（退出码 ${run.status}）` } };
  }
  if (envelope.ok !== true) {
    return {
      ok: false,
      envelope,
      error: {
        code: envelope.machine?.error?.code || envelope.error?.code || 'UPGRADE_CHECK_FAILED',
        message: redactPaths(envelope.machine?.error?.message || envelope.humanSummary || 'upgrade-check 被拒绝', root, home)
      }
    };
  }
  const machine = envelope.machine;
  if (!machine || machine.shellId !== shellId || machine.verb !== 'upgrade-apply'
    || !HASH_RE.test(machine.to?.sourceSha256 || '') || !HASH_RE.test(machine.to?.rendererSha256 || '')) {
    return { ok: false, envelope, error: { code: 'BRIDGE_PREVIEW_INVALID', message: 'upgrade-check 计划缺少完整源/渲染哈希' } };
  }
  return { ok: true, envelope };
}

function runBridgeApply(root, home, pythonBin, shellId, previewEnvelope, { retireShadows = false } = {}) {
  const to = previewEnvelope.machine.to;
  const args = ['upgrade-apply', '--shell', shellId, '--source', to.sourceSha256, '--renderer', to.rendererSha256];
  if (retireShadows) args.push('--retire-shadows');
  const run = runJsonPython(root, home, pythonBin, 'tool/environment-bridge/bridge.py', args, {
    input: JSON.stringify(previewEnvelope),
    timeout: APPLY_TIMEOUT_MS
  });
  if (run.spawnError) return { ok: false, error: { code: 'BRIDGE_APPLY_FAILED', message: redactPaths(run.spawnError, root, home) } };
  const envelope = run.doc;
  if (!envelope || envelope.schema !== 'ai-bridge-result/v1') {
    return { ok: false, error: { code: 'BRIDGE_APPLY_FAILED', message: `upgrade-apply 输出不合法（退出码 ${run.status}）` } };
  }
  const ok = envelope.ok === true && envelope.machine?.ok !== false;
  if (!ok) {
    return {
      ok: false,
      error: {
        code: envelope.machine?.error?.code || envelope.error?.code || 'BRIDGE_APPLY_FAILED',
        message: redactPaths(envelope.machine?.error?.message || envelope.humanSummary || 'upgrade-apply 被拒绝', root, home)
      }
    };
  }
  return { ok: true, envelope, status: typeof envelope.machine?.status === 'string' ? envelope.machine.status : 'in-sync' };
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

function uniqueBackupDir(root, platformId, stamp) {
  let candidate = `inbox/backup/bootstrap/${platformId}-${stamp}`;
  let suffix = 1;
  while (existsSync(join(root, ...candidate.split('/')))) {
    candidate = `inbox/backup/bootstrap/${platformId}-${stamp}-${suffix}`;
    suffix += 1;
  }
  return candidate;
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
  const currentHashes = computeBaseHashes(root, platformId);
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

  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const backupDir = uniqueBackupDir(root, platformId, stamp);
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
    const shadowBackup = backupBlockingShadows({
      root,
      home,
      backupAbs,
      shadows: detectBlockingShadows(home, [platformId, ...selectedClientIds])
    });
    backedUpShadows = shadowBackup.entries;
    skippedShadowBackups = shadowBackup.skipped;
  } catch (error) {
    try { rmSync(backupAbs, { recursive: true, force: true }); } catch { /* ignore cleanup failure */ }
    if (error?.code === 'SHADOW_BACKUP_FAILED' || error?.code === 'WORKSPACE_PATH_UNSAFE') throw error;
    throw fail('SHADOW_BACKUP_FAILED', redactPaths(String(error?.message || error), root, home));
  }
  const tx = createTransaction(root);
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
    if (!bridgeTracked) return;
    for (const shellId of shellIds) {
      try {
        const receiptDir = trackedReceiptDirs[shellId];
        if (preReceiptDirs[shellId] === false && existsSync(receiptDir) && readdirSync(receiptDir).length === 0) rmdirSync(receiptDir);
        const shellDir = trackedShellDirs[shellId];
        if (shellDir && preShellDirs[shellId] === false && existsSync(shellDir) && readdirSync(shellDir).length === 0) rmdirSync(shellDir);
      } catch {
        // best effort
      }
    }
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
    cleanupBridgeDirs();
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
        for (const entry of ENTRY_NAMES) {
          const text = renderSkill(entry, {
            platform: platformId,
            client: target.shellId,
            dispatch: target.dispatch,
            sourceText: identity.rules,
            sourceSha: identity.sourceSha256,
            rendererSha: identity.rendererSha256
          });
          const rel = `${target.targetPath}/${entry}/SKILL.md`;
          tx.write(join(root, ...rel.split('/')), Buffer.from(text, 'utf8'));
          written.push(rel);
        }
        if (!descriptor) throw fail('INTERNAL_ERROR', `缺少 ${target.shellId} 描述符`);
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
        tx.capture(join(root, 'inbox', 'backup', 'harness-shell-vault', shellId));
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
