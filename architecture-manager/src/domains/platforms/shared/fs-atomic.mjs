import { createHash } from 'node:crypto';
import {
  existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync,
  renameSync, rmdirSync, rmSync, statSync, symlinkSync, unlinkSync, writeFileSync
} from 'node:fs';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { assertSafeWorkspacePath, fail } from './path-safety.mjs';

export const IGNORED_TREE_NAMES = new Set([
  '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'
]);

export function sha256Hex(value) {
  return createHash('sha256').update(value).digest('hex');
}

export function stableStringify(value) {
  if (value === null || value === undefined) return 'null';
  if (typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map((item) => stableStringify(item)).join(',')}]`;
  const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
  return `{${keys.map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`;
}

export function readJsonText(absPath) {
  return JSON.parse(readFileSync(absPath, 'utf8').replace(/^\uFEFF/, ''));
}

export function jsonText(value) {
  return `${JSON.stringify(value, null, 2)}\n`;
}

export function listTreeFiles(dir, base = dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (IGNORED_TREE_NAMES.has(entry.name)) continue;
    const abs = join(dir, entry.name);
    if (entry.isDirectory()) listTreeFiles(abs, base, out);
    else if (entry.isFile()) out.push({ abs, rel: relative(base, abs).split(sep).join('/') });
  }
  return out;
}

export function treeHash(dir) {
  if (!existsSync(dir) || !statSync(dir).isDirectory()) return null;
  const files = listTreeFiles(dir);
  const lines = files.map(({ abs, rel }) => `${rel} ${sha256Hex(readFileSync(abs))}\n`).join('');
  return sha256Hex(Buffer.from(lines, 'utf8'));
}

function readHostDir(root, relDir) {
  const dir = join(root, ...relDir.split('/'));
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
      return {
        name,
        stem: name.slice(0, -'.json'.length),
        abs,
        path: `${relDir}/${name}`,
        raw,
        descriptor
      };
    });
}

// Merged hosts view: workspace-local <root>/hosts/*.json override the bundled
// tool/harness-adapters/hosts/*.json (same precedence as projector.py).
export function readHostsLight(root) {
  const merged = new Map();
  for (const host of readHostDir(root, 'tool/harness-adapters/hosts')) merged.set(host.name, host);
  for (const host of readHostDir(root, 'hosts')) merged.set(host.name, host);
  return [...merged.values()].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

export function readHostsStrict(root) {
  const hosts = readHostsLight(root);
  for (const host of hosts) {
    if (!host.descriptor || typeof host.descriptor !== 'object' || Array.isArray(host.descriptor)) {
      throw fail('HOSTS_INVALID', host.name);
    }
  }
  return hosts;
}

export function hashHostsDir(root) {
  const hosts = readHostsLight(root);
  const lines = hosts.map((host) => `${host.name} ${sha256Hex(readFileSync(host.abs))}\n`).join('');
  return sha256Hex(Buffer.from(lines, 'utf8'));
}

export function readBaseFileHashes(root) {
  const clientMapPath = join(root, 'config', 'client-map.json');
  const sumsPath = join(root, 'tool', 'harness-adapters', 'SHA256SUMS');
  const clientMapExists = existsSync(clientMapPath);
  const sumsExists = existsSync(sumsPath);
  return {
    clientMapExists,
    sumsExists,
    clientMap: clientMapExists ? sha256Hex(readFileSync(clientMapPath)) : null,
    sha256sums: sumsExists ? sha256Hex(readFileSync(sumsPath)) : null,
    hosts: hashHostsDir(root)
  };
}

export function resealSha256sumsText(root) {
  const packageAbs = join(root, 'tool', 'harness-adapters');
  const entries = listTreeFiles(packageAbs).filter(({ rel }) => rel !== 'SHA256SUMS');
  entries.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  return entries.map(({ abs, rel }) => `${sha256Hex(readFileSync(abs))}  ${rel}\n`).join('');
}

let tmpCounter = 0;

export function atomicWrite(absPath, buffer, safeRoot) {
  if (safeRoot) assertSafeWorkspacePath(safeRoot, absPath);
  mkdirSync(dirname(absPath), { recursive: true });
  const tmp = join(dirname(absPath), `.${basename(absPath)}.tmp-${process.pid}-${Date.now()}-${tmpCounter}`);
  tmpCounter += 1;
  try {
    writeFileSync(tmp, buffer);
    renameSync(tmp, absPath);
  } catch (error) {
    try {
      if (existsSync(tmp)) unlinkSync(tmp);
    } catch (cleanupError) {
      if (error && typeof error === 'object' && error.cleanupError === undefined) error.cleanupError = cleanupError;
    }
    throw error;
  }
}

export function snapshotPath(abs) {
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

export function restorePath(abs, snap) {
  rmSync(abs, { recursive: true, force: true });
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

export function createWorkspaceTransaction(root) {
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
        } catch (error) {
          problems.push(`${dir}: ${error?.message || error}`);
        }
      }
      return problems;
    }
  };
}

export function uniqueBackupDir(root, area, id, stamp) {
  let candidate = `inbox/backup/${area}/${id}-${stamp}`;
  let suffix = 1;
  while (existsSync(join(root, ...candidate.split('/')))) {
    candidate = `inbox/backup/${area}/${id}-${stamp}-${suffix}`;
    suffix += 1;
  }
  return candidate;
}
