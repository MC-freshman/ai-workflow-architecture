import { lstatSync, realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';

export const HASH_RE = /^[0-9a-f]{64}$/;
export const CLIENT_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
export const PLATFORM_ID_RE = /^[a-z][a-z0-9-]{1,30}$/;
export const DOT_NAMESPACE_RE = /^\.[a-z0-9][a-z0-9_-]{0,31}\//;
export const RESERVED_REPO_DIRS = new Set([
  'tool', 'agent', 'software', 'config', 'share', 'architecture-manager',
  'inbox', 'docs', 'versions', 'runtime', '.git', '.ssh', '.gnupg', '.aws',
  '.kube', '.docker', '.npm', '.cargo', '.rustup'
]);
export const SENSITIVE_HOME_PREFIXES = [
  '.ssh', '.gnupg', '.aws', '.kube', '.docker', '.config/gcloud', '.npm',
  '.cargo', '.rustup', '.git'
];
export const WINDOWS_RESERVED_RE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i;

export function fail(code, detail) {
  return Object.assign(new Error(detail ? `${code}: ${detail}` : code), { code });
}

export function resolveHomeDir(homeDir) {
  if (homeDir === undefined || homeDir === null) return resolve(homedir());
  if (typeof homeDir !== 'string' || !homeDir || !isAbsolute(homeDir)) {
    throw fail('INVALID_REQUEST', 'homeDir 必须是绝对路径');
  }
  return resolve(homeDir);
}

export function expandHome(value, home) {
  if (typeof value !== 'string') return null;
  if (value === '~') return resolve(home);
  if (value.startsWith('~/') || value.startsWith('~\\')) return resolve(home, value.slice(2));
  return value;
}

export function pathInside(child, parent) {
  const rel = relative(resolve(parent), resolve(child));
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

export function isRealPathInside(childReal, parentReal) {
  const norm = (value) => (process.platform === 'win32' ? value.toLowerCase() : value);
  const rel = relative(norm(parentReal), norm(childReal));
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

// QA-BOOT-02: workspace path guard. Rejects any existing component that is a
// symlink/junction or whose resolved realpath escapes realRoot's boundary.
export function assertSafeWorkspacePath(root, relOrAbsPath) {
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

export function relativePathReason(path) {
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

export function namespaceReason(rootKind, path) {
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

export function safeDotNamespace(path) {
  if (typeof path !== 'string' || !DOT_NAMESPACE_RE.test(path)) return false;
  const parts = path.toLowerCase().split('/');
  if (parts.includes('runtime') || RESERVED_REPO_DIRS.has(parts[0])) return false;
  return namespaceReason('user-home', path) === null;
}

export function safeSkillPrimary(path, shellId) {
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

export function clientPathReason(clientId, rootKind, path) {
  const base = namespaceReason(rootKind, path);
  if (base) return base;
  const lower = path.toLowerCase();
  const idLower = String(clientId).toLowerCase();
  if (lower.startsWith(`${idLower}/`) || lower.startsWith(`.${idLower}/`)) return null;
  return safeDotNamespace(path) ? null : 'outside-client-namespace';
}

export function overlaps(first, second) {
  if (first.root !== second.root) return false;
  const a = first.path.toLowerCase();
  const b = second.path.toLowerCase();
  return a === b || a.startsWith(`${b}/`) || b.startsWith(`${a}/`);
}

export function walkPathState(baseAbs, relPath) {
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

export function rootBase(root, home, kind) {
  return kind === 'repo' ? root : home;
}

export function validateClientId(value) {
  if (typeof value !== 'string' || !CLIENT_ID_RE.test(value)) {
    throw fail('INVALID_CLIENT_ID', '客户端 ID 只能是小写字母、数字和连字符（1–64 位），且以字母或数字开头');
  }
  if (RESERVED_REPO_DIRS.has(value.toLowerCase()) || WINDOWS_RESERVED_RE.test(value)) {
    throw fail('INVALID_CLIENT_ID', `客户端 ID 与保留目录冲突：${value}`);
  }
  return value;
}

export function validatePlatformId(value) {
  if (typeof value !== 'string' || !PLATFORM_ID_RE.test(value)) {
    throw fail('INVALID_PLATFORM_ID', '平台 ID 只能是小写字母、数字和连字符（2–31 位，字母开头）');
  }
  if (RESERVED_REPO_DIRS.has(value.toLowerCase()) || WINDOWS_RESERVED_RE.test(value)) {
    throw fail('INVALID_PLATFORM_ID', `平台 ID 与保留目录冲突：${value}`);
  }
  return value;
}

export function normalizeDisplayName(rawDisplayName) {
  if (typeof rawDisplayName !== 'string') {
    throw fail('INVALID_DISPLAY_NAME', '显示名称必须是字符串');
  }
  const name = rawDisplayName.trim();
  if (!name || rawDisplayName.length > 80 || /[\x00-\x1f\x7f]/.test(rawDisplayName)) {
    throw fail('INVALID_DISPLAY_NAME', '显示名称不能为空或含控制字符，且不超过 80 字');
  }
  return name;
}
