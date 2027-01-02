import { lstatSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { assertSafeWorkspacePath, fail, namespaceReason, pathInside, walkPathState } from './path-safety.mjs';
import { atomicWrite, sha256Hex } from './fs-atomic.mjs';

export const BORROWED_CLIENT_RE = /\[client:([a-z0-9][a-z0-9-]{0,63})\]/;

export function readBorrowedClient(absFile, clientId) {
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

export function inspectShadow({ baseAbs, rootKind, path, clientId }) {
  const row = { root: rootKind, path, exists: false, isDir: false, symlink: false, borrowedClient: null };
  if (namespaceReason(rootKind, path)) return row;
  const walked = walkPathState(baseAbs, path);
  if (walked.symlink) {
    row.exists = true;
    row.symlink = true;
    return row;
  }
  row.exists = walked.exists;
  row.isDir = walked.isDir;
  if (walked.exists) {
    const abs = join(baseAbs, ...path.split('/'));
    row.borrowedClient = walked.isDir
      ? readBorrowedClient(join(abs, 'SKILL.md'), clientId)
      : readBorrowedClient(abs, clientId);
  }
  return row;
}

function validShadowParts(path) {
  const parts = typeof path === 'string' ? path.split('/') : [];
  if (!parts.length || parts.some((part) => !part || part === '.' || part === '..' || /[\\/:]/.test(part))) return null;
  return parts;
}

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

export function backupHomeShadows({ root, home, backupAbs, shadows, includeClientId = false }) {
  const entries = [];
  const skipped = [];
  const seen = new Set();
  if (root) assertSafeWorkspacePath(root, backupAbs);
  for (const shadow of Array.isArray(shadows) ? shadows : []) {
    if (!shadow || typeof shadow !== 'object') continue;
    const shadowRoot = shadow.root || 'user-home';
    if (shadowRoot !== 'user-home') continue;
    const key = `${shadowRoot}:${shadow.path}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const parts = validShadowParts(shadow.path);
    if (!parts) throw fail('SHADOW_BACKUP_FAILED', `遮蔽路径不合法：${shadow.path}`);
    const walked = walkPathState(home, shadow.path);
    if (!walked.exists && !walked.symlink) continue;
    if (walked.symlink) {
      skipped.push(includeClientId
        ? { clientId: shadow.clientId || null, path: shadow.path, reason: 'symlink' }
        : { path: shadow.path, reason: 'symlink' });
      continue;
    }
    const srcAbs = join(home, ...parts);
    const backupPath = ['home-shadows', shadowRoot, ...parts].join('/');
    const destAbs = join(backupAbs, ...backupPath.split('/'));
    if (root) assertSafeWorkspacePath(root, destAbs);
    const context = { shadowPath: shadow.path, backupPath, files: [] };
    const kind = copyShadowNode(srcAbs, destAbs, '', context);
    if (kind === 'other') continue;
    const treeDigest = context.files.length === 1 && kind === 'file'
      ? context.files[0].sha256
      : sha256Hex(Buffer.from(context.files.map((file) => `${file.rel} ${file.sha256}\n`).join(''), 'utf8'));
    const entry = {
      ...(includeClientId ? { clientId: shadow.clientId || null } : {}),
      root: shadowRoot,
      path: shadow.path,
      source: `~/${shadow.path}`,
      backupPath,
      kind: kind === 'directory' ? 'directory' : 'file',
      sha256: treeDigest,
      files: context.files
    };
    entries.push(entry);
  }
  return { entries, skipped };
}

export function restoreShadowBackups({ home, backupAbs, entries = [] }) {
  const restored = [];
  const rollbackErrors = [];
  const backupRoot = resolve(backupAbs);
  for (const entry of Array.isArray(entries) ? entries : []) {
    try {
      const parts = validShadowParts(entry?.path);
      if (!parts) throw fail('SHADOW_RESTORE_FAILED', `遮蔽路径不合法：${entry?.path}`);
      const destRoot = join(home, ...parts);
      const files = Array.isArray(entry.files) ? entry.files : [];
      if (entry.kind === 'directory' && files.length === 0) {
        mkdirSync(destRoot, { recursive: true });
        restored.push(entry.path);
        continue;
      }
      if (!files.length) throw fail('SHADOW_RESTORE_FAILED', `备份条目缺少文件：${entry.path}`);
      for (const file of files) {
        if (!file || typeof file.backupPath !== 'string' || !file.backupPath || typeof file.sha256 !== 'string') {
          throw fail('SHADOW_RESTORE_FAILED', `备份文件记录不合法：${entry.path}`);
        }
        const backupFileAbs = join(backupAbs, ...file.backupPath.split('/'));
        if (!pathInside(backupFileAbs, backupRoot)) {
          throw fail('SHADOW_RESTORE_FAILED', `备份路径越界：${file.backupPath}`);
        }
        const bytes = readFileSync(backupFileAbs);
        if (sha256Hex(bytes) !== file.sha256) {
          throw fail('SHADOW_RESTORE_FAILED', `备份字节校验失败：${file.backupPath}`);
        }
        const rel = typeof file.rel === 'string' && file.rel ? file.rel.split('/') : [];
        if (rel.some((part) => !part || part === '.' || part === '..' || /[\\/:]/.test(part))) {
          throw fail('SHADOW_RESTORE_FAILED', `备份相对路径不合法：${file.rel}`);
        }
        const destAbs = join(destRoot, ...rel);
        let existing = null;
        try {
          existing = lstatSync(destAbs);
        } catch (error) {
          if (error?.code !== 'ENOENT' && error?.code !== 'ENOTDIR') {
            throw fail('SHADOW_RESTORE_FAILED', `目标不可检查：${file.rel || entry.path}`);
          }
        }
        if (existing) {
          if (existing.isSymbolicLink()) {
            throw fail('SHADOW_RESTORE_FAILED', `目标为符号链接：${file.rel || entry.path}`);
          }
          if (existing.isFile() && existing.size === bytes.length && readFileSync(destAbs).equals(bytes)) continue;
        }
        atomicWrite(destAbs, bytes);
        const verify = readFileSync(destAbs);
        if (!verify.equals(bytes)) {
          throw fail('SHADOW_RESTORE_FAILED', `恢复字节校验失败：${file.rel || entry.path}`);
        }
      }
      if (entry.kind === 'directory') mkdirSync(destRoot, { recursive: true });
      restored.push(entry.path);
    } catch (error) {
      rollbackErrors.push({
        path: entry?.path ?? null,
        code: error?.code || 'SHADOW_RESTORE_FAILED',
        message: String(error?.message || error)
      });
    }
  }
  return { restored, rollbackErrors };
}
