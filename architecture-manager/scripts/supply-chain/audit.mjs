import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export function npmInvocation({ platform = process.platform, execPath = process.execPath, env = process.env } = {}) {
  const candidates = [];
  if (typeof env.npm_execpath === 'string' && /\.(?:[cm]?js)$/i.test(env.npm_execpath)) candidates.push(env.npm_execpath);
  const nodeDir = dirname(execPath);
  candidates.push(
    join(nodeDir, 'node_modules', 'npm', 'bin', 'npm-cli.js'),
    join(nodeDir, '..', 'lib', 'node_modules', 'npm', 'bin', 'npm-cli.js')
  );
  for (const candidate of candidates) {
    if (existsSync(candidate)) return { command: execPath, args: [candidate] };
  }
  if (platform === 'win32') return { command: null, args: [], error: 'NPM_UNAVAILABLE' };
  return { command: 'npm', args: [] };
}

export const OFFICIAL_NPM_REGISTRY = 'https://registry.npmjs.org/';
const REGISTRY_ALLOWLIST = new Set([
  OFFICIAL_NPM_REGISTRY,
  'https://registry.npmmirror.com/'
]);

function allowedRegistry(value) {
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) return null;
    const normalized = url.href.endsWith('/') ? url.href : `${url.href}/`;
    return REGISTRY_ALLOWLIST.has(normalized) ? normalized : null;
  } catch {
    return null;
  }
}

function endpointFor(registry) {
  return `${registry}-/npm/v1/security/audits/quick`;
}

function finalError(attempts) {
  if (attempts.length !== 1) return 'AUDIT_ENDPOINT_FAILED';
  const status = attempts[0].status;
  if (status === 'http-404') return 'AUDIT_HTTP_404';
  if (status.startsWith('http-')) return 'AUDIT_HTTP_ERROR';
  if (status === 'timeout') return 'AUDIT_TIMEOUT';
  if (status === 'network-error') return 'AUDIT_NETWORK_ERROR';
  if (status === 'invalid-response') return 'AUDIT_INVALID_RESPONSE';
  return 'AUDIT_COMMAND_FAILED';
}

function runNpmAudit({ cwd, configuredRegistry, spawn = spawnSync, timeout = 120000, includeDev = false }) {
  const npm = npmInvocation();
  if (!npm.command) {
    return {
      ok: false,
      report: null,
      counts: null,
      names: [],
      blocking: false,
      offline: false,
      error: npm.error || 'NPM_UNAVAILABLE',
      attempts: []
    };
  }
  const registries = [...new Set([allowedRegistry(configuredRegistry), OFFICIAL_NPM_REGISTRY].filter(Boolean))];
  const scopeArgs = includeDev ? ['--include=dev'] : ['--omit=dev'];
  const attempts = [];
  for (const registry of registries) {
    const endpoint = endpointFor(registry);
    const run = spawn(npm.command, [...npm.args, 'audit', ...scopeArgs, '--json', `--registry=${registry}`], {
      cwd, encoding: 'utf8', windowsHide: true,
      maxBuffer: 64 * 1024 * 1024, timeout
    });
    let report = null;
    try { report = JSON.parse(run.stdout); } catch { /* classified below */ }
    const attempt = { registry, endpoint, status: 'invalid-response', exitCode: run.status ?? null };
    if (run.error?.code === 'ETIMEDOUT') attempt.status = 'timeout';
    else if (run.error || run.status === null) attempt.status = 'network-error';
    else if (Number.isInteger(report?.statusCode) && report.statusCode >= 400) {
      attempt.status = `http-${report.statusCode}`;
      attempt.httpStatus = report.statusCode;
      if (typeof report.uri === 'string') attempt.endpoint = report.uri;
    } else if (!report || typeof report !== 'object' || !report.metadata?.vulnerabilities) {
      attempt.status = 'invalid-response';
    } else if (![0, 1].includes(run.status)) {
      attempt.status = `exit-${run.status}`;
    } else {
      attempt.status = 'ok';
    }
    attempts.push(attempt);
    if (attempt.status !== 'ok') continue;
    const counts = report.metadata.vulnerabilities;
    return {
      ok: true,
      report,
      counts,
      names: Object.keys(report.vulnerabilities || {}),
      blocking: (counts.high || 0) + (counts.critical || 0) > 0,
      offline: false,
      registry,
      endpoint,
      attempts
    };
  }
  return {
    ok: false,
    report: null,
    counts: null,
    names: [],
    blocking: false,
    offline: attempts.some(attempt => ['timeout', 'network-error'].includes(attempt.status)),
    error: finalError(attempts),
    attempts
  };
}

export function runProductionAudit({ cwd, configuredRegistry, spawn = spawnSync, timeout = 120000 }) {
  return runNpmAudit({ cwd, configuredRegistry, spawn, timeout, includeDev: false });
}

export const PYTHON_LOCKFILES = [
  'tool/wf-runner/requirements.lock.txt',
  'tool/repo-lint/requirements.lock.txt'
];

export function parseRequirementsLock(rel, content) {
  const entries = [];
  const malformed = [];
  const duplicates = [];
  const seen = new Set();
  const physical = String(content).split(/\r?\n/)
    .map((rawLine) => rawLine.trim())
    .filter((line) => line && !line.startsWith('#'));
  const joined = [];
  let buffer = '';
  for (const line of physical) {
    if (line.endsWith('\\')) {
      buffer = `${buffer}${buffer ? ' ' : ''}${line.slice(0, -1).trimEnd()}`;
      continue;
    }
    if (buffer) {
      joined.push(`${buffer} ${line}`);
      buffer = '';
    } else {
      joined.push(line);
    }
  }
  if (buffer) joined.push(buffer);
  const logicalLines = [];
  for (const line of joined) {
    if (line.startsWith('--hash=') && logicalLines.length > 0) {
      logicalLines[logicalLines.length - 1] = `${logicalLines[logicalLines.length - 1]} ${line}`;
    } else {
      logicalLines.push(line);
    }
  }
  for (const line of logicalLines) {
    const match = /^([A-Za-z0-9][A-Za-z0-9._-]*(?:\[[^\]]+\])?)\s*==\s*([A-Za-z0-9][A-Za-z0-9._+!-]*)(.*)$/.exec(line);
    if (!match) {
      malformed.push(line.slice(0, 120));
      continue;
    }
    const rest = match[3].trim();
    const hashTokens = rest ? rest.split(/\s+/).filter(Boolean) : [];
    if (hashTokens.some((token) => !/^--hash=(?:sha256:[0-9a-f]{64}|sha512:[0-9a-f]{128})$/i.test(token))) {
      malformed.push(line.slice(0, 120));
      continue;
    }
    const name = match[1].toLowerCase();
    if (seen.has(name)) duplicates.push(name);
    seen.add(name);
    entries.push({ name: match[1], version: match[2], hashes: hashTokens.length });
  }
  const issues = [];
  if (entries.length === 0) issues.push('EMPTY');
  if (malformed.length > 0) issues.push(`UNPINNED_OR_MALFORMED:${malformed.length}`);
  if (duplicates.length > 0) issues.push(`DUPLICATE:${duplicates.join(',')}`);
  return {
    path: rel,
    present: true,
    ok: issues.length === 0,
    entries: entries.length,
    exactPins: entries.length > 0 && malformed.length === 0,
    hashesPinned: entries.length > 0 && entries.every((entry) => entry.hashes > 0),
    issues,
    malformed,
    duplicates
  };
}

export function inspectDocsSiteLockfile(workspaceRoot, { exists = existsSync, readFile = (file) => readFileSync(file, 'utf8') } = {}) {
  const rel = 'docs-site/package-lock.json';
  const abs = join(workspaceRoot, 'docs-site', 'package-lock.json');
  if (!exists(abs)) return { path: rel, present: false, ok: true, advisory: true, issues: [] };
  let raw;
  try {
    raw = readFile(abs);
  } catch (error) {
    return { path: rel, present: true, ok: false, advisory: true, issues: ['DOCS_SITE_LOCKFILE_UNREADABLE'], error: String(error?.message ?? error) };
  }
  let doc;
  try {
    doc = JSON.parse(raw);
  } catch {
    return { path: rel, present: true, ok: false, advisory: true, issues: ['DOCS_SITE_LOCKFILE_UNPARSEABLE'] };
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || !doc.packages || typeof doc.packages !== 'object') {
    return { path: rel, present: true, ok: false, advisory: true, lockfileVersion: doc?.lockfileVersion ?? null, issues: ['DOCS_SITE_LOCKFILE_INVALID'] };
  }
  const packages = Object.keys(doc.packages);
  const devPackageCount = Object.values(doc.packages).filter((entry) => entry && entry.dev === true).length;
  return {
    path: rel,
    present: true,
    ok: true,
    advisory: true,
    name: doc.name ?? null,
    lockfileVersion: doc.lockfileVersion ?? null,
    packageCount: packages.length,
    devPackageCount,
    issues: []
  };
}

export function checkPythonDependencyFiles(workspaceRoot, { exists = existsSync, readFile = (file) => readFileSync(file, 'utf8') } = {}) {
  const pyprojectAbs = join(workspaceRoot, 'pyproject.toml');
  let pyproject;
  if (!exists(pyprojectAbs)) {
    pyproject = { path: 'pyproject.toml', present: false, ok: false, requiresPython: null, hasBuildSystem: false, issues: ['MISSING'] };
  } else {
    try {
      const text = readFile(pyprojectAbs);
      const issues = [];
      const hasProject = /^\s*\[project\]\s*$/m.test(text);
      const requiresPython = /^\s*requires-python\s*=\s*"([^"]+)"/m.exec(text)?.[1] ?? null;
      if (!hasProject) issues.push('PROJECT_SECTION_MISSING');
      if (!requiresPython) issues.push('REQUIRES_PYTHON_MISSING');
      pyproject = {
        path: 'pyproject.toml',
        present: true,
        ok: issues.length === 0,
        requiresPython,
        hasBuildSystem: /^\s*\[build-system\]\s*$/m.test(text),
        issues
      };
    } catch (error) {
      pyproject = { path: 'pyproject.toml', present: true, ok: false, requiresPython: null, hasBuildSystem: false, issues: ['UNREADABLE'], error: String(error?.message ?? error) };
    }
  }
  const locks = PYTHON_LOCKFILES.map((rel) => {
    const abs = join(workspaceRoot, ...rel.split('/'));
    if (!exists(abs)) return { path: rel, present: false, ok: false, entries: 0, exactPins: false, hashesPinned: false, issues: ['MISSING'] };
    try {
      return parseRequirementsLock(rel, readFile(abs));
    } catch (error) {
      return { path: rel, present: true, ok: false, entries: 0, exactPins: false, hashesPinned: false, issues: ['UNREADABLE'], error: String(error?.message ?? error) };
    }
  });
  const issues = [];
  if (!pyproject.ok) for (const issue of pyproject.issues) issues.push(`pyproject.toml:${issue}`);
  for (const lock of locks) {
    if (lock.ok) continue;
    for (const issue of lock.issues) issues.push(`${lock.path}:${issue}`);
  }
  return { ok: pyproject.ok && locks.every((lock) => lock.ok), pyproject, locks, issues };
}

// OSS-10: structured supply-chain report. Production npm findings and Python
// lockfile presence/integrity are blocking; dev-dependency findings, the
// docs-site lockfile check, and lockfile hash-coverage notes are advisory.
// Never runs `npm audit fix` or any other auto-remediation.
export function runSupplyChainAudit({ workspaceRoot, managerRoot, configuredRegistry, includeDev = false, spawn = spawnSync, timeout = 120000 } = {}) {
  const workspace = resolve(workspaceRoot || join(managerRoot || process.cwd(), '..'));
  const manager = managerRoot || join(workspace, 'architecture-manager');
  const prodResult = runProductionAudit({ cwd: manager, configuredRegistry, spawn, timeout });
  const prod = {
    ...prodResult,
    scope: 'prod',
    advisory: false,
    blocking: prodResult.ok === false || prodResult.blocking === true
  };
  let dev;
  if (includeDev) {
    const devResult = runNpmAudit({ cwd: manager, configuredRegistry, spawn, timeout, includeDev: true });
    dev = {
      ...devResult,
      scope: 'dev',
      advisory: true,
      included: true,
      blocking: false,
      advisoryFindings: devResult.ok === true ? devResult.blocking === true : null
    };
  } else {
    dev = { scope: 'dev', advisory: true, included: false, blocking: false, ok: null, skipped: 'include-dev-not-requested' };
  }
  const docsSite = inspectDocsSiteLockfile(workspace);
  const python = checkPythonDependencyFiles(workspace);
  const blocking = prod.blocking || !python.ok;
  return {
    schema: 'ai-supply-chain-audit/v1',
    generatedAt: new Date().toISOString(),
    workspaceRoot: workspace,
    includeDev,
    ok: !blocking,
    blocking,
    prod,
    dev,
    docsSite,
    python,
    policy: {
      prodBlocking: true,
      devAdvisory: true,
      autoRemediation: false,
      note: 'Never runs npm audit fix; prod high/critical findings or missing/invalid Python locks make the report red; dev findings and docs-site lockfile findings are advisory.'
    }
  };
}

function isMainModule() {
  if (!process.argv[1]) return false;
  const self = fileURLToPath(import.meta.url);
  const entry = resolve(process.argv[1]);
  return process.platform === 'win32' ? self.toLowerCase() === entry.toLowerCase() : self === entry;
}

function main() {
  const argv = process.argv.slice(2);
  const includeDev = argv.includes('--include-dev');
  const warn = argv.includes('--warn');
  const flagValue = (name) => {
    const index = argv.indexOf(name);
    return index >= 0 && argv[index + 1] ? argv[index + 1] : null;
  };
  const managerRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
  const workspaceRoot = resolve(flagValue('--root') || flagValue('--workspace') || resolve(managerRoot, '..'));
  const report = runSupplyChainAudit({ workspaceRoot, managerRoot, includeDev });
  process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  if (!report.ok && !warn) process.exitCode = 1;
}

if (isMainModule()) main();
