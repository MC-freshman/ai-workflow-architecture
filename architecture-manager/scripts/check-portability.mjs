// Read-only portability audit for a workspace / public export tree.
// Zero dependencies. Never writes to the target root; every subprocess gets an
// explicit AI_ROOT so a poisoned ambient value cannot redirect checks.
//
// usage: node scripts/check-portability.mjs [--root <dir>] [--strict-seals] [--json]
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, lstatSync, readFileSync, readdirSync, realpathSync, statSync } from 'node:fs';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptDir = dirname(fileURLToPath(import.meta.url));
const managerRoot = resolve(scriptDir, '..');
const args = process.argv.slice(2);
const asJson = args.includes('--json');
const strictSeals = args.includes('--strict-seals');
function flagValue(name, fallback) {
  const index = args.indexOf(name);
  if (index < 0) return fallback;
  const value = args[index + 1];
  if (!value) throw Error(`MISSING_INPUT: ${name} 需要目录路径`);
  return value;
}
const root = resolve(flagValue('--root', resolve(managerRoot, '..')));
if (!existsSync(root) || !statSync(root).isDirectory()) throw Error(`INVALID_ROOT: ${root}`);

const HASH_RE = /^[0-9a-f]{64}$/i;
const FROZEN_RE = /^((?:tool|agent|software)\/.+?\/versions\/[^/]+)\//;
const PLATFORM_RUNTIME_RE = /^(?:codex|dsh|workbuddy|zcode|qoder|qoder-cn|doubao|trae|codebuddy)\/runtime(?:\/|$)/;
const SKIP_DIRS = new Set(['.git', 'node_modules', '__pycache__', '.pytest_cache', 'release', 'release-0910', 'dist', 'seed', 'inbox']);
const TEXT_RE = /\.(json|md|mjs|js|ts|tsx|jsx|cjs|txt|yaml|yml|py|html|css|cmd|sh|ps1|bat|toml|xml|svg|example)$/i;
const PERSONAL_PATTERNS = [
  { label: 'Users/wk', regex: /Users[\\/]+wk(?![A-Za-z0-9_-])/i },
  { label: 'Various_programming_languages', regex: /Various_programming_languages/i },
  { label: 'ctf-competition', regex: /ctf-competition/i },
  { label: '<workspace-root>', regex: /E:[\\/]+ai(?![A-Za-z0-9_-])/i }
];
const OSS_HEALTH_FILES = ['README.md', 'LICENSE', 'CONTRIBUTING.md', 'SECURITY.md', 'CODE_OF_CONDUCT.md'];

function sha256File(abs) {
  return createHash('sha256').update(readFileSync(abs)).digest('hex');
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
        if (SKIP_DIRS.has(entry.name)) continue;
        if (PLATFORM_RUNTIME_RE.test(`${rel}/`)) continue;
        walk(abs, rel);
      } else if (entry.isFile()) {
        out.push(rel);
      }
    }
  };
  walk(base, '');
  return out.sort();
}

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
      return result.stdout.split('\0').filter(Boolean).map((rel) => rel.replace(/\\/g, '/')).sort();
    }
  }
  return walkFiles(root);
}

function isExcludedFromPersonalPathScan(rel) {
  if (rel === 'architecture-manager/scripts/export-governance-public.mjs') return true;
  if (rel === 'architecture-manager/scripts/check-portability.mjs') return true;
  if (/(^|\/)(?:test|tests)\/[^/]*(?:redact|portab|export-governance)[^/]*$/i.test(rel)) return true;
  return false;
}

const rootReal = realpathSync(root);
function isWithin(childReal, parentReal) {
  const rel = relative(parentReal, childReal);
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

function isSafeRelativeTarget(target) {
  if (typeof target !== 'string' || !target) return false;
  if (target.startsWith('/') || target.includes('\0') || /^[A-Za-z]:/.test(target)) return false;
  return target.split('/').every((part) => part && part !== '.' && part !== '..');
}

const repoFiles = listRepoFiles().filter((rel) => {
  if (!isSafeRelativeTarget(rel)) return false;
  const abs = join(root, ...rel.split('/'));
  let info;
  try {
    info = lstatSync(abs);
  } catch {
    return false;
  }
  if (info.isSymbolicLink() || !info.isFile()) return false;
  try {
    return isWithin(realpathSync(abs), rootReal);
  } catch {
    return false;
  }
});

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
  const dirReal = realpathSync(dirAbs);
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
    let targetReal;
    try {
      targetReal = realpathSync(targetAbs);
    } catch {
      brokenActiveSeals.push({ sums: rel, file: target, reason: 'missing', expected: expected.toLowerCase() });
      continue;
    }
    if (!isWithin(targetReal, dirReal)) {
      brokenActiveSeals.push({ sums: rel, file: target, reason: 'path-escape', expected: expected.toLowerCase() });
      continue;
    }
    const actual = sha256File(targetReal);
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
for (const rel of repoFiles) {
  if (FROZEN_RE.test(rel)) continue;
  if (PLATFORM_RUNTIME_RE.test(rel)) continue;
  if (!TEXT_RE.test(rel)) continue;
  if (isExcludedFromPersonalPathScan(rel)) continue;
  let bytes;
  try {
    bytes = readFileSync(join(root, ...rel.split('/')));
  } catch {
    continue;
  }
  if (bytes.length > 8 * 1024 * 1024) continue;
  if (bytes.subarray(0, 2048).includes(0)) continue;
  const text = bytes.toString('utf8');
  const patterns = PERSONAL_PATTERNS.filter((item) => item.regex.test(text)).map((item) => item.label);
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
for (const name of ossMissing) warnings.push(`OSS_FILE_MISSING:${name}`);
if (!starterShell.ok) warnings.push(`STARTER_SHELL_PROBLEMS:${starterShell.problems.length}`);
if (sealPackages.length === 0) warnings.push('NO_ACTIVE_SHA256SUMS_FOUND');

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
  ossFiles: { present: ossPresent, missing: ossMissing },
  warnings
};

if (asJson) {
  process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
} else {
  const lines = [
    `portability ${report.ok ? 'OK' : 'FINDINGS'} · ${root}`,
    `active seals: packages=${sealPackages.length} entries=${sealEntries} broken=${brokenActiveSeals.length}`,
    `starter-shell: ${starterShell.ok ? 'ok' : `problems=${starterShell.problems.length}`}`,
    `hardcoded personal/local paths: ${hardcodedPaths.length} file(s)`,
    `oss files: present=[${ossPresent.join(', ')}] missing=[${ossMissing.join(', ')}]`,
    `warnings: ${warnings.length ? warnings.join('; ') : 'none'}`
  ];
  for (const item of brokenActiveSeals.slice(0, 30)) lines.push(`  seal-broken ${item.sums}:${item.file || '?'} ${item.reason}`);
  if (brokenActiveSeals.length > 30) lines.push(`  ... ${brokenActiveSeals.length - 30} more`);
  for (const hit of hardcodedPaths.slice(0, 30)) lines.push(`  personal-path ${hit.path} (${hit.patterns.join(', ')})`);
  if (hardcodedPaths.length > 30) lines.push(`  ... ${hardcodedPaths.length - 30} more`);
  process.stdout.write(`${lines.join('\n')}\n`);
}
if (strictSeals && brokenActiveSeals.length) process.exitCode = 1;
