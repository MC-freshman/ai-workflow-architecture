import { existsSync, lstatSync, realpathSync } from './physical-fs.mjs';
import { homedir } from 'node:os';
import { join, normalize, relative, resolve, sep } from 'node:path';
import { sha256 } from './hash.mjs';

const WINDOWS_RESERVED = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i;

export function safeRelative(value) {
  if (typeof value !== 'string' || value.trim() === '') throw new Error('INVALID_TRANSACTION_TARGET');
  const normalized = normalize(value).split(sep).join('/');
  if (normalized.startsWith('../') || normalized === '..' || normalized.startsWith('/') || /^[A-Za-z]:\//.test(normalized)) throw new Error('TRANSACTION_TARGET_OUTSIDE_WORKSPACE');
  for (const segment of normalized.split('/')) {
    if (!segment || segment === '.' || segment === '..') continue;
    // AUD-D-015: Windows silently remaps reserved device names and strips trailing
    // dots/spaces, which turns a planned path into a different file; refuse them.
    if (WINDOWS_RESERVED.test(segment) || /[. ]$/.test(segment)) throw new Error('INVALID_TRANSACTION_TARGET');
  }
  return normalized;
}

export function targetPath(workspaceRoot, relativePath) {
  const root = realpathSync(workspaceRoot);
  const lexical = resolve(root, safeRelative(relativePath));
  // Check existing ancestors even when the leaf does not exist yet: a junction
  // below the workspace must not turn a planned new file into an external write.
  let ancestor = lexical;
  while (ancestor !== root) {
    try {
      const metadata = lstatSync(ancestor);
      if (metadata.isSymbolicLink() || (metadata.mode & 0o170000) === 0o120000) throw new Error('TRANSACTION_TARGET_OUTSIDE_WORKSPACE');
      const resolvedAncestor = realpathSync(ancestor);
      const ancestorRel = relative(root, resolvedAncestor);
      if (ancestorRel === '..' || ancestorRel.startsWith(`..${sep}`) || /^[A-Za-z]:/i.test(ancestorRel)) throw new Error('TRANSACTION_TARGET_OUTSIDE_WORKSPACE');
    } catch (error) { if (!['ENOENT', 'ENOTDIR'].includes(error.code)) throw error; }
    const parent = resolve(ancestor, '..');
    if (parent === ancestor) break;
    ancestor = parent;
  }
  const target = existsSync(lexical) ? realpathSync(lexical) : lexical;
  const rel = relative(root, target);
  if (rel.startsWith(`..${sep}`) || rel === '..' || /^[A-Za-z]:/i.test(rel)) throw new Error('TRANSACTION_TARGET_OUTSIDE_WORKSPACE');
  return target;
}

function appDataRoot({ platform = process.platform, env = process.env, home = homedir() } = {}) {
  if (platform === 'win32') return env.LOCALAPPDATA || join(home, 'AppData', 'Local');
  if (platform === 'darwin') return join(home, 'Library', 'Application Support');
  return env.XDG_DATA_HOME || join(home, '.local', 'share');
}

export function defaultAuditRoot(options = {}) {
  return join(appDataRoot(options), 'ArchitectureManager', 'audit');
}

export function localViewPath(workspaceRoot, options = {}) {
  const key = sha256(realpathSync(workspaceRoot)).slice(0, 24);
  return join(appDataRoot(options), 'ArchitectureManager', 'views', `${key}.json`);
}

