// Read-only portability audit for a workspace / public export tree.
// Zero dependencies. Never writes to the target root; every subprocess gets an
// explicit AI_ROOT so a poisoned ambient value cannot redirect checks.
//
// usage: node scripts/check-portability.mjs [--root <dir>] [--strict-seals] [--json] [--warn]
//   --warn  report findings without failing (exit 0); default fails closed (exit 1) when !report.ok
//
// Personal-path detection covers workspace-specific markers plus generic user-home
// paths (C:\Users\<name>, C:/Users/<name>, /Users/<name>/, /home/<name>/). Explicit
// placeholders such as <user>, <name>, <home>, <...>, YOUR_USER, yourname and example
// are allowlisted so documentation and templates can show portable paths; anything
// else (including real names like alice/bob) is reported.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, lstatSync, readFileSync, readdirSync, realpathSync, statSync } from 'node:fs';
import { basename, dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HASH_RE = /^[0-9a-f]{64}$/i;
const FROZEN_RE = /^((?:tool|agent|software)\/.+?\/versions\/[^/]+)\//;
const PLATFORM_RUNTIME_RE = /^(?:codex|dsh|workbuddy|zcode|qoder|qoder-cn|doubao|trae|codebuddy)\/runtime(?:\/|$)/;
const PLATFORM_DIRS = new Set(['codex', 'dsh', 'workbuddy', 'zcode', 'qoder', 'qoder-cn', 'doubao', 'trae', 'codebuddy']);
const PLATFORM_EXTRA_CHILDREN = new Map([['qoder-cn', new Set(['agents', 'plugins'])]]);
const SKIP_DIRS = new Set([
  '.git', 'node_modules', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache',
  '.venv', 'venv', '.tox', '.nox', '.cache', '.docusaurus', '.next', '.turbo',
  'release', 'release-0910', 'dist', 'seed', 'inbox',
  '.codebuddy', '.sunmao', '.agents', '.trae', '.trae-html-share-packages', '.workbuddy', '.zcode'
]);
const TEXT_RE = /\.(json|md|mjs|js|ts|tsx|jsx|cjs|txt|yaml|yml|py|html|css|cmd|sh|ps1|bat|toml|xml|svg|example)$/i;
const MAX_SCAN_BYTES = 8 * 1024 * 1024;
const PERSONAL_PATTERNS = [
  { label: 'Users/wk', regex: /Users[\\/]+wk(?![A-Za-z0-9_-])/i },
  { label: 'Various_programming_languages', regex: /Various_programming_languages/i },
  { label: 'ctf-competition', regex: /ctf-competition/i },
  { label: 'E:/ai', regex: /E:[\\/]+ai(?![A-Za-z0-9_-])/i }
];
export const SAFE_HOME_PLACEHOLDERS = new Set([
  '<user>', '<name>', '<home>', '<username>', '<user-name>', '<your-user>', '<isolated-home>', '<isolated-dir>',
  'your_user', 'your_username', 'yourusername', 'yourname', 'your-user', 'your-name',
  'example', 'example-user', 'example_user', 'redacted', 'placeholder', 'isolated-home', 'isolated_home', 'isolated-dir'
]);
const GENERIC_USER_HOME_PATTERNS = [
  { label: 'windows-user-home', regex: /(?:^|[^A-Za-z0-9_:.-])[A-Za-z]:[\\/]+Users[\\/]+([^\\/\s"'`]+)/g },
  { label: 'macos-user-home', regex: /(?:^|[^A-Za-z0-9_.:-])\/Users\/([^\\/\s"'`]+)/g },
  { label: 'linux-user-home', regex: /(?:^|[^A-Za-z0-9_.:-])\/home\/([^\\/\s"'`]+)/g }
];
const OSS_HEALTH_FILES = ['README.md', 'LICENSE', 'CONTRIBUTING.md', 'SECURITY.md', 'CODE_OF_CONDUCT.md'];

export function isSafeHomePlaceholder(value) {
  if (typeof value !== 'string' || !value) return false;
  if (/^<[^>]+>$/.test(value)) return true;
  return SAFE_HOME_PLACEHOLDERS.has(value.toLowerCase());
}

function genericUserHomeHit(item, text) {
  item.regex.lastIndex = 0;
  let match;
  while ((match = item.regex.exec(text)) !== null) {
    const user = match[1].replace(/[.,;:)\]]+$/, '');
    if (!isSafeHomePlaceholder(user)) {
      item.regex.lastIndex = 0;
      return true;
    }
    if (match[0].length === 0) item.regex.lastIndex += 1;
  }
  item.regex.lastIndex = 0;
  return false;
}

export function detectPersonalPathLabels(text) {
  const found = [];
  for (const item of PERSONAL_PATTERNS) {
    item.regex.lastIndex = 0;
    if (item.regex.test(text)) found.push(item.label);
    item.regex.lastIndex = 0;
  }
  for (const item of GENERIC_USER_HOME_PATTERNS) {
    if (genericUserHomeHit(item, text)) found.push(item.label);
  }
  return found;
}

export function isExcludedFromPersonalPathScan(rel) {
  if (rel === 'architecture-manager/scripts/export-governance-public.mjs') return true;
  if (rel === 'architecture-manager/scripts/check-portability.mjs') return true;
  if (rel === 'architecture-manager/scripts/check-public-tree.mjs') return true;
  if (/(^|\/)(?:test|tests)\/[^/]*(?:redact|portab|export-governance)[^/]*$/i.test(rel)) return true;
  return false;
}

function isMainModule() {
  if (!process.argv[1]) return false;
  try {
    const self = fileURLToPath(import.meta.url);
    const entry = resolve(process.argv[1]);
    return process.platform === 'win32' ? self.toLowerCase() === entry.toLowerCase() : self === entry;
  } catch {
    return false;
  }
}

function sha256File(abs) {
  return createHash('sha256').update(readFileSync(abs)).digest('hex');
}

function shouldSkipWalkDir(rel) {
  const parts = rel.split('/');
  const name = parts[parts.length - 1];
  if (SKIP_DIRS.has(name)) return true;
  if (PLATFORM_RUNTIME_RE.test(`${rel}/`)) return true;
  if (parts[0] === 'architecture-manager') {
    if (rel === 'architecture-manager/Architecture Manager' || rel === 'architecture-manager/runtime') return true;
    if (name.startsWith('release')) return true;
  }
  // Tracked platform content lives only in <platform>/bridge (plus qoder-cn agents/plugins);
  // everything else under a platform dir is local runtime/client data and can be huge.
  if (parts.length === 2 && PLATFORM_DIRS.has(parts[0])) {
    if (parts[1] !== 'bridge' && !(PLATFORM_EXTRA_CHILDREN.get(parts[0])?.has(parts[1]))) return true;
  }
  return false;
}

function walkFiles(base) {
  const out = [];
  const walk = (dir, relBase) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      const rel = relBase ? `${relBase}/${entry.name}` : entry.name;
      const abs = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (shouldSkipWalkDir(rel)) continue;
        walk(abs, rel);
      } else if (entry.isFile()) {
        out.push(rel);
      }
    }
  };
  walk(base, '');
  return out.sort();
}

function main() {
  const scriptDir = dirname(fileURLToPath(import.meta.url));
  const managerRoot = resolve(scriptDir, '..');
  const args = process.argv.slice(2);
  const asJson = args.includes('--json');
  const strictSeals = args.includes('--strict-seals');
  const warnOnly = args.includes('--warn');
  function flagValue(name, fallback) {
    const index = args.indexOf(name);
    if (index < 0) return fallback;
    const value = args[index + 1];
    if (!value) throw Error(`MISSING_INPUT: ${name} 需要目录路径`);
    return value;
  }
  const root = resolve(flagValue('--root', resolve(managerRoot, '..')));
  if (!existsSync(root) || !statSync(root).isDirectory()) throw Error(`INVALID_ROOT: ${root}`);

  function listRepoFiles() {
    if (existsSync(join(root, '.git'))) {
      const result = spawnSync('git', ['-C', root, 'ls-files', '-z'], {
        encoding: 'utf8',
        maxBuffer: 64 * 1024 * 1024,
        windowsHide: true,
        shell: false,
        env: { ...process.env, AI_ROOT: root }
      });
      if (!result.error && result.status === 0 && typeof result.stdout === 'string') {
        return {
          files: result.stdout.split('\0').filter(Boolean).map((rel) => rel.replace(/\\/g, '/')).sort(),
          source: 'git',
          reason: null
        };
      }
      const why = result.error
        ? `spawn-error:${result.error.code || result.error.message || result.error}`
        : `exit-${result.status}`;
      return { files: walkFiles(root), source: 'walk', reason: `git-unavailable:${why}` };
    }
    return { files: walkFiles(root), source: 'walk', reason: 'git-unavailable:no-git-metadata' };
  }

  const rootReal = realpathSync(root);
  function isWithin(childReal, parentReal) {
    const rel = relative(parentReal, childReal);
    return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
  }

  const dirRealCache = new Map();
  function realDir(absDir) {
    const key = process.platform === 'win32' ? absDir.toLowerCase() : absDir;
    if (!dirRealCache.has(key)) {
      let value = null;
      try { value = realpathSync(absDir); } catch { value = null; }
      dirRealCache.set(key, value);
    }
    return dirRealCache.get(key);
  }

  function isSafeRelativeTarget(target) {
    if (typeof target !== 'string' || !target) return false;
    if (target.startsWith('/') || target.includes('\0') || /^[A-Za-z]:/.test(target)) return false;
    return target.split('/').every((part) => part && part !== '.' && part !== '..');
  }

  const fileList = listRepoFiles();
  const repoFiles = fileList.files.filter((rel) => {
    if (!isSafeRelativeTarget(rel)) return false;
    const abs = join(root, ...rel.split('/'));
    let info;
    try {
      info = lstatSync(abs);
    } catch {
      return false;
    }
    if (info.isSymbolicLink() || !info.isFile()) return false;
    const parentReal = realDir(dirname(abs));
    if (!parentReal) return false;
    return isWithin(join(parentReal, basename(abs)), rootReal);
  });

  const hashCache = new Map();
  function sha256FileCached(abs) {
    const key = process.platform === 'win32' ? abs.toLowerCase() : abs;
    if (!hashCache.has(key)) hashCache.set(key, sha256File(abs));
    return hashCache.get(key);
  }

  /* 1. Active flat SHA256SUMS integrity (tool/, agent/, software/; non-versions) */
  const sealPackages = [];
  const brokenActiveSeals = [];
  let sealEntries = 0;
  for (const rel of repoFiles) {
    if (rel.split('/').pop() !== 'SHA256SUMS') continue;
    if (!/^(tool|agent|software)\//.test(rel)) continue;
    if (rel.split('/').includes('versions')) continue;
    sealPackages.push(rel);
    const dirRel = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : '';
    const dirAbs = dirRel ? join(root, ...dirRel.split('/')) : root;
    const dirReal = realDir(dirAbs);
    if (!dirReal) {
      brokenActiveSeals.push({ sums: rel, file: null, reason: 'unreadable-dir', expected: null });
      continue;
    }
    const lines = readFileSync(join(root, ...rel.split('/')), 'utf8').split(/\r?\n/);
    for (const line of lines) {
      if (!line.trim()) continue;
      const index = line.indexOf('  ');
      if (index < 0) {
        brokenActiveSeals.push({ sums: rel, file: null, reason: 'malformed', line: line.slice(0, 160) });
        continue;
      }
      const expected = line.slice(0, index);
      const target = line.slice(index + 2).replaceAll('\\', '/');
      sealEntries += 1;
      if (!HASH_RE.test(expected)) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'malformed-hash', expected });
        continue;
      }
      if (!isSafeRelativeTarget(target)) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'unsafe-path', expected: expected.toLowerCase() });
        continue;
      }
      const targetAbs = join(dirAbs, ...target.split('/'));
      let info;
      try {
        info = lstatSync(targetAbs);
      } catch {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'missing', expected: expected.toLowerCase() });
        continue;
      }
      if (info.isSymbolicLink()) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'symlink-disallowed', expected: expected.toLowerCase() });
        continue;
      }
      if (!info.isFile()) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'missing', expected: expected.toLowerCase() });
        continue;
      }
      const parentReal = realDir(dirname(targetAbs));
      if (!parentReal) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'missing', expected: expected.toLowerCase() });
        continue;
      }
      if (!isWithin(join(parentReal, basename(targetAbs)), dirReal)) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'path-escape', expected: expected.toLowerCase() });
        continue;
      }
      const actual = sha256FileCached(targetAbs);
      if (actual !== expected.toLowerCase()) {
        brokenActiveSeals.push({ sums: rel, file: target, reason: 'mismatch', expected: expected.toLowerCase(), actual });
      }
    }
  }

  /* 2. starter-shell integrity via its own deterministic --check */
  const starterScript = join(root, 'architecture-manager', 'scripts', 'generate-starter-shell.mjs');
  const starterOut = join(root, 'architecture-manager', 'src', 'runtime', 'starter-shell');
  let starterShell = { ok: false, problems: ['not-checked'], checked: false };
  if (existsSync(starterScript)) {
    const result = spawnSync(process.execPath, [starterScript, '--root', root, '--out', starterOut, '--check'], {
      cwd: root,
      encoding: 'utf8',
      timeout: 120000,
      maxBuffer: 8 * 1024 * 1024,
      windowsHide: true,
      shell: false,
      env: { ...process.env, AI_ROOT: root }
    });
    if (result.error) {
      starterShell = { ok: false, checked: true, problems: [`spawn-failed:${result.error.code || result.error.message || result.error}`] };
    } else {
      try {
        const doc = JSON.parse(String(result.stdout || '').trim());
        const problems = Array.isArray(doc.problems) ? doc.problems : [];
        starterShell = {
          ok: doc.ok === true && problems.length === 0,
          checked: true,
          schema: doc.schema || null,
          manifestSha256: doc.manifestSha256 || null,
          adapterSourceSha256: doc.adapterSourceSha256 || null,
          adapterRendererSha256: doc.adapterRendererSha256 || null,
          files: doc.files ?? null,
          problems
        };
      } catch {
        starterShell = { ok: false, checked: true, problems: [`invalid-json:${String(result.stderr || result.stdout || '').slice(0, 200)}`] };
      }
    }
  } else {
    starterShell = { ok: false, checked: false, problems: ['generate-starter-shell.mjs missing'] };
  }

  /* 3. Non-frozen hardcoded personal/local paths */
  const hardcodedPaths = [];
  const skippedLargeFiles = [];
  for (const rel of repoFiles) {
    if (FROZEN_RE.test(rel)) continue;
    if (PLATFORM_RUNTIME_RE.test(rel)) continue;
    if (!TEXT_RE.test(rel)) continue;
    if (isExcludedFromPersonalPathScan(rel)) continue;
    const abs = join(root, ...rel.split('/'));
    let info;
    try {
      info = statSync(abs);
    } catch {
      continue;
    }
    if (info.size > MAX_SCAN_BYTES) {
      skippedLargeFiles.push({ path: rel, bytes: info.size, limitBytes: MAX_SCAN_BYTES });
      continue;
    }
    let bytes;
    try {
      bytes = readFileSync(abs);
    } catch {
      continue;
    }
    if (bytes.length > MAX_SCAN_BYTES) {
      skippedLargeFiles.push({ path: rel, bytes: bytes.length, limitBytes: MAX_SCAN_BYTES });
      continue;
    }
    if (bytes.subarray(0, 2048).includes(0)) continue;
    const text = bytes.toString('utf8');
    const patterns = detectPersonalPathLabels(text);
    if (patterns.length) hardcodedPaths.push({ path: rel, patterns });
  }

  /* 4. OSS root health files (report-only warnings) */
  const ossPresent = [];
  const ossMissing = [];
  for (const name of OSS_HEALTH_FILES) {
    if (existsSync(join(root, name)) && statSync(join(root, name)).isFile()) ossPresent.push(name);
    else ossMissing.push(name);
  }

  const warnings = [];
  if (fileList.source === 'walk') warnings.push(`FILE_LIST_FALLBACK_WALK:${fileList.reason || 'git-unavailable'}`);
  for (const name of ossMissing) warnings.push(`OSS_FILE_MISSING:${name}`);
  if (!starterShell.ok) warnings.push(`STARTER_SHELL_PROBLEMS:${starterShell.problems.length}`);
  if (sealPackages.length === 0) warnings.push('NO_ACTIVE_SHA256SUMS_FOUND');
  for (const item of skippedLargeFiles) warnings.push(`LARGE_FILE_SKIPPED:${item.path} (${item.bytes}B > ${item.limitBytes}B)`);

  const checks = {
    sealsOk: brokenActiveSeals.length === 0,
    starterShellOk: starterShell.ok === true,
    hardcodedPathsClean: hardcodedPaths.length === 0,
    ossHealthFilesComplete: ossMissing.length === 0
  };
  const report = {
    schema: 'ai-portability-check/v1',
    root,
    generatedAt: new Date().toISOString(),
    strictSeals,
    warn: warnOnly,
    fileListSource: fileList.source,
    fileListReason: fileList.reason,
    ok: checks.sealsOk && checks.starterShellOk && checks.hardcodedPathsClean,
    checks,
    seals: {
      packages: sealPackages.length,
      entries: sealEntries,
      brokenCount: brokenActiveSeals.length,
      broken: brokenActiveSeals
    },
    brokenActiveSeals,
    starterShell,
    hardcodedPaths,
    skippedLargeFiles,
    ossFiles: { present: ossPresent, missing: ossMissing },
    warnings
  };

  if (asJson) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else {
    const lines = [
      `portability ${report.ok ? 'OK' : 'FINDINGS'} · ${root}`,
      `file list source: ${fileList.source}${fileList.reason ? ` (${fileList.reason})` : ''}`,
      `active seals: packages=${sealPackages.length} entries=${sealEntries} broken=${brokenActiveSeals.length}`,
      `starter-shell: ${starterShell.ok ? 'ok' : `problems=${starterShell.problems.length}`}`,
      `hardcoded personal/local paths: ${hardcodedPaths.length} file(s)`,
      `skipped large files: ${skippedLargeFiles.length}`,
      `oss files: present=[${ossPresent.join(', ')}] missing=[${ossMissing.join(', ')}]`,
      `warnings: ${warnings.length ? warnings.join('; ') : 'none'}`
    ];
    for (const item of brokenActiveSeals.slice(0, 30)) lines.push(`  seal-broken ${item.sums}:${item.file || '?'} ${item.reason}`);
    if (brokenActiveSeals.length > 30) lines.push(`  ... ${brokenActiveSeals.length - 30} more`);
    for (const hit of hardcodedPaths.slice(0, 30)) lines.push(`  personal-path ${hit.path} (${hit.patterns.join(', ')})`);
    if (hardcodedPaths.length > 30) lines.push(`  ... ${hardcodedPaths.length - 30} more`);
    process.stdout.write(`${lines.join('\n')}\n`);
  }
  if (!report.ok && !warnOnly) process.exitCode = 1;
}

if (isMainModule()) main();
