import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  summarizeRemovedFiles,
  isBannedExportPath,
  isStarterAllowedPath,
  buildStarterExportManifest,
  listStarterWorkingTreeChanges,
  assertNoSecretContent,
  STARTER_DOCS,
  STARTER_DOC_METADATA,
  STARTER_TEMPLATE_FILES,
  STARTER_TEMPLATE_DIRS
} from '../scripts/export-governance-public.mjs';
import {
  RELEASE_PROFILES,
  checkVersionMatch,
  assessPublicChecks
} from '../scripts/release-gate.mjs';
import {
  detectPersonalPathLabels,
  isSafeHomePlaceholder
} from '../scripts/check-portability.mjs';
import {
  npmInvocation,
  parseRequirementsLock,
  inspectDocsSiteLockfile,
  checkPythonDependencyFiles,
  runSupplyChainAudit
} from '../scripts/supply-chain/audit.mjs';
import {
  resolveResourceDirectory,
  verifyBaselineOrigins
} from '../scripts/release-proof.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const workspaceRoot = path.dirname(managerRoot);
const templateRoot = path.join(managerRoot, 'scripts', 'public-templates');

function tempRoot(t, prefix) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

function put(root, rel, content) {
  const abs = path.join(root, ...rel.split('/'));
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  fs.writeFileSync(abs, content);
}

function estimateCjkTokens(text) {
  const cjk = (text.match(/[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]/g) || []).length;
  return cjk * 1.1 + (text.length - cjk) / 3.6;
}

function sha256File(abs) {
  return createHash('sha256').update(fs.readFileSync(abs)).digest('hex');
}

const cleanAuditReport = {
  metadata: { vulnerabilities: { info: 0, low: 0, moderate: 0, high: 0, critical: 0, total: 0 } },
  vulnerabilities: {}
};
const devAuditReport = {
  metadata: { vulnerabilities: { info: 0, low: 0, moderate: 0, high: 1, critical: 0, total: 1 } },
  vulnerabilities: { 'dev-only-example': {} }
};
const auditResponse = (report, status = 0) => ({ status, stdout: JSON.stringify(report), stderr: '' });

function pythonFixture(root) {
  put(root, 'pyproject.toml', '[project]\nname = "fixture"\nrequires-python = ">=3.9"\n');
  put(root, 'tool/wf-runner/requirements.lock.txt', 'jsonschema==4.25.1\npackaging==25.0\n');
  put(root, 'tool/repo-lint/requirements.lock.txt', 'PyYAML==6.0.2\nreferencing==0.36.2\n');
  put(root, 'docs-site/package-lock.json', JSON.stringify({
    name: 'docs-site',
    lockfileVersion: 3,
    packages: {
      '': { name: 'docs-site' },
      'node_modules/example': { version: '1.0.0', dev: true }
    }
  }, null, 2) + '\n');
}

test('PORT-07/PORT-02: check-portability detects generic user homes, warns on >8MB files, and fails closed unless --warn', t => {
  const root = tempRoot(t, 'p1-4-portability-');
  put(root, 'docs/win.md', 'local path: C:\\Users\\alice\\foo\n');
  put(root, 'docs/win-forward.md', 'local path: C:/Users/alice/foo\n');
  put(root, 'docs/posix.md', 'local path: /home/bob/bar\n');
  put(root, 'docs/mac.md', 'local path: /Users/carol/work\n');
  put(root, 'docs/placeholders.md', [
    'C:\\Users\\<user>\\foo',
    'C:/Users\\yourname\\foo',
    '/Users/<name>/work',
    '/home/YOUR_USER/bar',
    '/home/example/project'
  ].join('\n') + '\n');
  const bigAbs = path.join(root, 'docs', 'big.md');
  fs.writeFileSync(bigAbs, 'C:\\Users\\alice\\should-not-be-scanned\n');
  fs.truncateSync(bigAbs, 8 * 1024 * 1024 + 1);

  const script = path.join(managerRoot, 'scripts', 'check-portability.mjs');
  const warnRun = spawnSync(process.execPath, [script, '--root', root, '--json', '--warn'], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(warnRun.status, 0, warnRun.stderr);
  const report = JSON.parse(warnRun.stdout);
  assert.equal(report.ok, false);
  assert.equal(report.warn, true);

  const byPath = Object.fromEntries(report.hardcodedPaths.map((item) => [item.path, item.patterns]));
  assert.ok(byPath['docs/win.md'].includes('windows-user-home'));
  assert.ok(byPath['docs/win-forward.md'].includes('windows-user-home'));
  assert.ok(byPath['docs/posix.md'].includes('linux-user-home'));
  assert.ok(byPath['docs/mac.md'].includes('macos-user-home'));
  assert.equal(byPath['docs/placeholders.md'], undefined);
  assert.equal(byPath['docs/big.md'], undefined);

  const skipped = report.skippedLargeFiles.find((item) => item.path === 'docs/big.md');
  assert.ok(skipped, 'large file should be listed in skippedLargeFiles');
  assert.equal(skipped.bytes, 8 * 1024 * 1024 + 1);
  assert.ok(report.warnings.some((line) => line.startsWith('LARGE_FILE_SKIPPED:docs/big.md')));

  const failRun = spawnSync(process.execPath, [script, '--root', root, '--json'], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(failRun.status, 1, 'default mode must fail closed when !report.ok');
  assert.equal(JSON.parse(failRun.stdout).ok, false);

  const labels = detectPersonalPathLabels('C:\\Users\\alice\\foo and /home/bob/bar and /Users/carol/x');
  for (const label of ['windows-user-home', 'linux-user-home', 'macos-user-home']) assert.ok(labels.includes(label));
  assert.equal(detectPersonalPathLabels('C:\\Users\\<user>\\foo /Users/<name>/x /home/YOUR_USER/y').length, 0);
  assert.equal(isSafeHomePlaceholder('<isolated-home>'), true);
  assert.equal(isSafeHomePlaceholder('alice'), false);
});

test('OSS-11: removedFiles sanitization hides private filenames and starter templates include LICENSE-DOCS/.github/docs principles', () => {
  const summary = summarizeRemovedFiles([
    'codex/runtime/logs/a.txt',
    'codex/runtime/logs/b.txt',
    'E盘ai目录健康盘点-20261105.md',
    'versions/三仓投毒与注入审计报告-20261106.md',
    'inbox/private.json'
  ]);
  assert.equal(summary.count, 5);
  assert.equal(
    JSON.stringify(summary.byTopLevelDir),
    JSON.stringify({ '(root)': 1, codex: 2, inbox: 1, versions: 1 })
  );
  const serialized = JSON.stringify(summary);
  assert.equal(serialized.includes('健康盘点'), false);
  assert.equal(serialized.includes('投毒'), false);
  assert.deepEqual(summarizeRemovedFiles([]), { count: 0, byTopLevelDir: {} });
  assert.deepEqual(summarizeRemovedFiles(undefined), { count: 0, byTopLevelDir: {} });

  assert.equal(STARTER_TEMPLATE_FILES['LICENSE-DOCS'], 'LICENSE-DOCS');
  assert.ok(STARTER_TEMPLATE_DIRS.includes('.github'));
  assert.equal(fs.existsSync(path.join(templateRoot, 'LICENSE-DOCS')), true);
  for (const rel of [
    '.github/CODEOWNERS',
    '.github/dependabot.yml',
    '.github/PULL_REQUEST_TEMPLATE.md',
    '.github/ISSUE_TEMPLATE/bug_report.yml',
    '.github/ISSUE_TEMPLATE/config.yml',
    '.github/ISSUE_TEMPLATE/feature_request.yml',
    '.github/workflows/ci.yml',
    '.github/workflows/codeql.yml'
  ]) {
    const abs = path.join(templateRoot, ...rel.split('/'));
    assert.equal(fs.existsSync(abs), true, `missing template ${rel}`);
    assert.equal(fs.readFileSync(abs, 'utf8').includes('\r\n'), false, `${rel} must use LF line endings`);
  }

  assert.ok(STARTER_DOCS.includes('docs/最高原则.md'));
  assert.equal(STARTER_DOC_METADATA['docs/最高原则.md']?.id, 'principles-sunmao');
  assert.equal(fs.existsSync(path.join(workspaceRoot, 'docs', '最高原则.md')), true);
  const ids = Object.values(STARTER_DOC_METADATA).map((entry) => entry.id);
  assert.equal(new Set(ids).size, ids.length, 'starter doc ids must be unique');
  for (const entry of Object.values(STARTER_DOC_METADATA)) {
    assert.ok(entry.oneLine.length <= 40, `${entry.id} oneLine exceeds 40 chars: ${entry.oneLine.length}`);
  }
});

test('OSS-01: starter AGENTS/README/SECURITY stay compact and document principles/licensing/quickstart/support', () => {
  const agents = fs.readFileSync(path.join(templateRoot, 'AGENTS.starter.md'), 'utf8');
  const tokens = estimateCjkTokens(agents);
  assert.ok(tokens < 1150, `AGENTS.starter.md token estimate ${tokens.toFixed(1)} must be < 1150`);
  assert.ok(agents.includes('docs/最高原则.md'));
  assert.ok(agents.includes('七准则'));
  assert.ok(agents.includes('六准则'));
  assert.ok(agents.includes('最高原则'));

  const readme = fs.readFileSync(path.join(templateRoot, 'README.starter.md'), 'utf8');
  assert.ok(readme.includes('projector.py validate'));
  assert.ok(readme.includes('bridge.py summary'));
  assert.ok(readme.includes('check-portability.mjs --root . --strict-seals --json'));
  assert.ok(readme.includes('PowerShell'));
  assert.ok(readme.includes('POSIX'));
  assert.ok(readme.includes('MIT') && readme.includes('LICENSE'));
  assert.ok(readme.includes('CC-BY-4.0') && readme.includes('LICENSE-DOCS'));
  assert.ok(readme.includes('.github/'));
  assert.equal(/E:[\\/]+ai(?![A-Za-z0-9_-])/i.test(readme), false);
  assert.equal(readme.includes('0.9.1') || readme.includes('0.9.2'), false);

  const security = fs.readFileSync(path.join(templateRoot, 'SECURITY.md'), 'utf8');
  assert.ok(security.includes('Supported Versions'));
  assert.ok(security.includes('`1.0.x`'));
  assert.ok(security.includes('`< 1.0`'));
  assert.ok(security.includes('7 days'));
  assert.ok(security.includes('/security/advisories'));
  assert.ok(/non-sensitive/i.test(security));
});

test('OSS-10: supply-chain audit preserves npmInvocation and splits blocking prod from advisory dev/python/docs-site checks', t => {
  const realInvocation = npmInvocation();
  assert.equal(typeof realInvocation.command, 'string');
  assert.ok(Array.isArray(realInvocation.args));
  assert.deepEqual(
    npmInvocation({ platform: 'linux', execPath: path.join(os.tmpdir(), 'missing-node', 'node'), env: {} }),
    { command: 'npm', args: [] }
  );

  const parsed = parseRequirementsLock('tool/x/requirements.lock.txt', 'jsonschema>=4.25\npackaging==25.0\n');
  assert.equal(parsed.ok, false);
  assert.equal(parsed.exactPins, false);
  assert.ok(parsed.issues.some((issue) => issue.startsWith('UNPINNED_OR_MALFORMED')));
  const unhashedExact = parseRequirementsLock('tool/x/requirements.lock.txt', 'packaging==25.0\n');
  assert.equal(unhashedExact.ok, true);
  assert.equal(unhashedExact.exactPins, true);
  assert.equal(unhashedExact.hashesPinned, false);
  const weakHash = parseRequirementsLock('tool/x/requirements.lock.txt', 'packaging==25.0 --hash=sha256:abcd\n');
  assert.equal(weakHash.ok, false);
  assert.equal(weakHash.hashesPinned, false);
  const hashed = parseRequirementsLock('tool/x/requirements.lock.txt', `packaging==25.0 --hash=sha256:${'a'.repeat(64)}\n`);
  assert.equal(hashed.ok, true);
  assert.equal(hashed.hashesPinned, true);

  const realPython = checkPythonDependencyFiles(workspaceRoot);
  assert.equal(realPython.ok, true, JSON.stringify(realPython.issues));
  assert.equal(realPython.pyproject.requiresPython, '>=3.9');
  assert.equal(realPython.pyproject.hasBuildSystem, false, 'root pyproject must stay metadata-only');
  assert.equal(realPython.locks.every((lock) => lock.ok && lock.exactPins), true);
  // Live lockfiles carry real PyPI sha256 hashes for every release artifact.
  assert.equal(realPython.locks.every((lock) => lock.hashesPinned === true), true, 'live locks must pin real PyPI sha256 hashes');

  const root = tempRoot(t, 'p1-4-audit-');
  pythonFixture(root);
  const docsLock = inspectDocsSiteLockfile(root);
  assert.equal(docsLock.present, true);
  assert.equal(docsLock.ok, true);
  assert.equal(docsLock.advisory, true);
  assert.equal(docsLock.packageCount, 2);
  assert.equal(docsLock.devPackageCount, 1);
  assert.deepEqual(inspectDocsSiteLockfile(tempRoot(t, 'p1-4-nodocs-')), {
    path: 'docs-site/package-lock.json', present: false, ok: true, advisory: true, issues: []
  });

  const calls = [];
  const spawn = (command, args) => {
    calls.push(args);
    if (args.includes('--omit=dev')) return auditResponse(cleanAuditReport);
    if (args.includes('--include=dev')) return auditResponse(devAuditReport, 1);
    throw new Error(`unexpected audit args: ${args.join(' ')}`);
  };
  const report = runSupplyChainAudit({
    workspaceRoot: root,
    managerRoot: path.join(root, 'architecture-manager'),
    configuredRegistry: 'https://registry.npmjs.org/',
    includeDev: true,
    spawn
  });
  assert.equal(report.schema, 'ai-supply-chain-audit/v1');
  assert.equal(report.ok, true);
  assert.equal(report.blocking, false);
  assert.equal(report.prod.advisory, false);
  assert.equal(report.prod.blocking, false);
  assert.equal(report.prod.ok, true);
  assert.equal(report.dev.advisory, true);
  assert.equal(report.dev.included, true);
  assert.equal(report.dev.blocking, false);
  assert.equal(report.dev.advisoryFindings, true);
  assert.equal(report.python.ok, true);
  assert.equal(report.docsSite.ok, true);
  assert.equal(report.policy.autoRemediation, false);
  assert.equal(calls.length, 2);
  assert.equal(calls.every((args) => args.includes('audit') && !args.includes('fix')), true);

  const defaultCalls = [];
  const defaultReport = runSupplyChainAudit({
    workspaceRoot: root,
    managerRoot: path.join(root, 'architecture-manager'),
    configuredRegistry: 'https://registry.npmjs.org/',
    spawn: (command, args) => {
      defaultCalls.push(args);
      return auditResponse(cleanAuditReport);
    }
  });
  assert.equal(defaultCalls.length, 1);
  assert.equal(defaultCalls[0].includes('--omit=dev'), true);
  assert.equal(defaultReport.includeDev, false);
  assert.equal(defaultReport.dev.included, false);
  assert.equal(defaultReport.dev.skipped, 'include-dev-not-requested');

  const blockingReport = runSupplyChainAudit({
    workspaceRoot: root,
    managerRoot: path.join(root, 'architecture-manager'),
    configuredRegistry: 'https://registry.npmjs.org/',
    spawn: () => auditResponse({
      metadata: { vulnerabilities: { high: 1, critical: 0, total: 1 } },
      vulnerabilities: { 'prod-example': {} }
    }, 1)
  });
  assert.equal(blockingReport.ok, false);
  assert.equal(blockingReport.blocking, true);
  assert.equal(blockingReport.prod.blocking, true);

  const missingPythonRoot = tempRoot(t, 'p1-4-nopython-');
  const missingPythonReport = runSupplyChainAudit({
    workspaceRoot: missingPythonRoot,
    managerRoot: path.join(missingPythonRoot, 'architecture-manager'),
    configuredRegistry: 'https://registry.npmjs.org/',
    spawn: () => auditResponse(cleanAuditReport)
  });
  assert.equal(missingPythonReport.ok, false);
  assert.equal(missingPythonReport.python.ok, false);
  assert.ok(missingPythonReport.python.issues.length > 0);
});

test('PORT-03: release-proof resolves flat resource roots before falling back to legacy versions/', t => {
  const root = tempRoot(t, 'p1-4-release-proof-');
  put(root, 'tool/flat-demo/manifest.json', '{"id":"flat-demo"}\n');
  put(root, 'tool/flat-demo/README.md', 'flat\n');

  assert.equal(
    resolveResourceDirectory(root, 'tool', 'flat-demo', '0.9.0'),
    path.join(root, 'tool', 'flat-demo')
  );
  assert.equal(
    resolveResourceDirectory(root, 'tool', 'legacy-demo', '0.9.0'),
    path.join(root, 'tool', 'legacy-demo', 'versions', '0.9.0')
  );

  const flatDir = path.join(root, 'tool', 'flat-demo');
  const sums = `${sha256File(path.join(flatDir, 'manifest.json'))}  manifest.json\n${sha256File(path.join(flatDir, 'README.md'))}  README.md\n`;
  fs.writeFileSync(path.join(flatDir, 'SHA256SUMS'), sums);
  const originSha256 = createHash('sha256').update(sums).digest('hex');
  verifyBaselineOrigins(root, { baseline: { 'flat-demo': { version: '0.9.0', originSha256 } } });
  assert.throws(
    () => verifyBaselineOrigins(root, { baseline: { 'flat-demo': { version: '0.9.0', originSha256: '0'.repeat(64) } } }),
    /AssertionError|expected|actual/i
  );
});

test('SEC-01/G2: public .gitignore template and pre-push hook are exported with LF and required rules', () => {
  assert.equal(STARTER_TEMPLATE_FILES['.gitignore'], '.gitignore');
  assert.ok(STARTER_TEMPLATE_DIRS.includes('.githooks'));
  const gitignore = fs.readFileSync(path.join(templateRoot, '.gitignore'), 'utf8');
  assert.equal(gitignore.includes('\r\n'), false, '.gitignore must use LF line endings');
  const lines = gitignore.split('\n');
  for (const rule of [
    '.codebuddy/', '.sunmao/', '.agents/', '.trae/', '.trae-html-share-packages/', '.workbuddy/', '.zcode/',
    'local/backup/', 'local/runtime/', '**/runtime/', '!architecture-manager/src/runtime/', 'inbox/', 'share/',
    'node_modules/', 'dist/', 'release/', 'release-*/', 'seed/', '**/__pycache__/', '.pytest_cache/',
    '*.pyc', '*.pyo', '*.log', '*.bak-*', '*.private.*', 'login-*.json', 'auth.json', '*.state-authority.json',
    '.env', '.env.*', '!.env.example', '!.env.sample', '!.env.template',
    'tool/harness-adapters/hosts/*.json', '!tool/harness-adapters/hosts/local.json', '*.exe', '*.zip', '*.bundle'
  ]) {
    assert.ok(lines.includes(rule), `missing gitignore rule: ${rule}`);
  }
  const hook = fs.readFileSync(path.join(templateRoot, '.githooks', 'pre-push'), 'utf8');
  assert.equal(hook.includes('\r\n'), false, 'pre-push must use LF line endings');
  assert.ok(hook.startsWith('#!/bin/sh\n'));
  assert.ok(hook.includes('check-public-tree.mjs --root . --check-gitignore'));
  assert.ok(hook.includes('check-portability.mjs --root . --strict-seals'));
  assert.ok(hook.includes('generate-starter-shell.mjs --check'));
});

test('SEC-12: export path denylist blocks instance dirs, runtime artifacts and credentials', () => {
  for (const rel of [
    '.codebuddy/skills/wf/SKILL.md', '.sunmao/backup/x.json', '.agents/a.md', '.trae/x',
    '.trae-html-share-packages/pkg/a.html', '.workbuddy/x', '.zcode/x',
    'codex/runtime/runs/a', 'trae/runtime/runs/a', 'codebuddy/runtime/runs/a', 'inbox/x',
    'deps/node_modules/x', 'dist/x', 'release/x', 'pkg/__pycache__/a.pyc',
    'app.log', 'notes.bak-20270101', 'x.private.md', 'login-alice.json', 'nested/auth.json',
    'work.state-authority.json', '.env', '.env.local', 'tool/pkg/a.exe', 'bundle.zip', 'seed.bundle'
  ]) {
    assert.equal(isBannedExportPath(rel), true, rel);
  }
  for (const rel of [
    'tool/harness-adapters/presets/codex.json', 'tool/harness-adapters/hosts/local.json',
    'local/bridge.json', 'local/skills/wf/SKILL.md', 'docs/最高原则.md', '.github/workflows/ci.yml',
    '.githooks/pre-push', '.gitignore', '.env.example', 'tool/wf-kernel/kernel.py',
    'architecture-manager/src/runtime/starter-shell/manifest.json'
  ]) {
    assert.equal(isBannedExportPath(rel), false, rel);
  }
  assert.equal(isStarterAllowedPath('sunmao.engine.json'), true);
  assert.equal(isStarterAllowedPath('sunmao.workspace.json'), true);
  const manifest = buildStarterExportManifest({ sourceHead: 'a'.repeat(40) });
  assert.ok(manifest.removedPrefixes.includes('trae/**'));
  assert.ok(manifest.removedPrefixes.includes('codebuddy/**'));
  const exporterSource = fs.readFileSync(path.join(managerRoot, 'scripts', 'export-governance-public.mjs'), 'utf8');
  assert.ok(exporterSource.includes('workbuddy|trae|codebuddy)/runtime'));
});

test('S2: public release-gate profile validates versions and fails closed on clean tree, checks and smoke', t => {
  assert.ok(RELEASE_PROFILES.includes('governance'));
  assert.ok(RELEASE_PROFILES.includes('public'));

  const root = tempRoot(t, 'p1-4-public-gate-');
  put(root, 'architecture-manager/package.json', JSON.stringify({ name: 'architecture-manager', version: '1.2.3' }, null, 2) + '\n');
  put(root, 'architecture-manager/package-lock.json', JSON.stringify({
    name: 'architecture-manager', version: '1.2.3', lockfileVersion: 3, packages: { '': { name: 'architecture-manager', version: '1.2.3' } }
  }, null, 2) + '\n');
  put(root, 'pyproject.toml', '[project]\nname = "sunmao"\nversion = "1.2.3"\n');
  const match = checkVersionMatch(root, path.join(root, 'architecture-manager'));
  assert.equal(match.ok, true, JSON.stringify(match.mismatches));
  put(root, 'pyproject.toml', '[project]\nname = "sunmao"\nversion = "9.9.9"\n');
  const mismatch = checkVersionMatch(root, path.join(root, 'architecture-manager'));
  assert.equal(mismatch.ok, false);
  assert.ok(mismatch.mismatches.some((item) => item.source === 'pyproject.toml' && item.reason === 'VERSION_MISMATCH'));

  const green = {
    cleanTree: { ok: true },
    versionMatch: { ok: true },
    publicTree: { ok: true },
    portability: { ok: true },
    starterShell: { ok: true },
    supplyChain: { ok: true },
    artifactSmoke: { ran: false, ok: null, skipped: 'SYNTHETIC_EVIDENCE' }
  };
  assert.deepEqual(assessPublicChecks(green, { synthetic: false }), { ok: true, failing: [] });
  assert.deepEqual(assessPublicChecks({ ...green, cleanTree: { ok: false, uncommitted: 2 } }, { synthetic: false }).failing, ['cleanTree']);
  assert.equal(assessPublicChecks({ ...green, cleanTree: { ok: false, uncommitted: 2 } }, { synthetic: true }).ok, true);
  assert.deepEqual(assessPublicChecks({ ...green, supplyChain: { ok: false, blocking: true } }, { synthetic: false }).failing, ['supplyChain']);
  assert.deepEqual(assessPublicChecks({ ...green, artifactSmoke: { ran: true, ok: false } }, { synthetic: true }).failing, ['artifactSmoke']);
  assert.deepEqual(assessPublicChecks({ ...green, portability: { ok: false }, starterShell: { ok: false } }, {}).failing, ['portability', 'starterShell']);
});

test('SEC-06: starter export fails closed on dirty working tree unless --allow-working-tree-overlay is passed', t => {
  const root = tempRoot(t, 'p1-4-dirty-');
  execFileSync('git', ['init', '-q'], { cwd: root, windowsHide: true });
  execFileSync('git', ['config', 'user.email', 'test@example.invalid'], { cwd: root, windowsHide: true });
  execFileSync('git', ['config', 'user.name', 'Test'], { cwd: root, windowsHide: true });
  put(root, 'architecture-manager/app.mjs', 'export const a = 1;\n');
  put(root, 'docs/private-notes.md', 'internal\n');
  execFileSync('git', ['add', '-A'], { cwd: root, windowsHide: true });
  execFileSync('git', ['commit', '-q', '-m', 'init'], { cwd: root, windowsHide: true });
  assert.deepEqual(listStarterWorkingTreeChanges(root), []);

  put(root, 'docs/private-notes.md', 'internal changed\n');
  assert.deepEqual(listStarterWorkingTreeChanges(root), []);

  put(root, 'architecture-manager/app.mjs', 'export const a = 2;\n');
  assert.deepEqual(listStarterWorkingTreeChanges(root), ['architecture-manager/app.mjs']);

  fs.rmSync(path.join(root, 'architecture-manager', 'app.mjs'));
  put(root, 'architecture-manager/new.mjs', 'export const b = 3;\n');
  assert.deepEqual(listStarterWorkingTreeChanges(root), ['architecture-manager/app.mjs', 'architecture-manager/new.mjs']);

  const exporter = path.join(managerRoot, 'scripts', 'export-governance-public.mjs');
  const staging = tempRoot(t, 'p1-4-dirty-stage-');
  const blocked = spawnSync(process.execPath, [exporter, '--profile', 'starter', root, staging], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.notEqual(blocked.status, 0, 'dirty starter files must fail closed without the overlay flag');
  assert.match(`${blocked.stderr}${blocked.stdout}`, /WORKING_TREE_OVERLAY_REQUIRES_FLAG/);

  const staging2 = tempRoot(t, 'p1-4-dirty-stage2-');
  const overlay = spawnSync(process.execPath, [exporter, '--profile', 'starter', '--allow-working-tree-overlay', root, staging2], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.doesNotMatch(`${overlay.stderr}${overlay.stdout}`, /WORKING_TREE_OVERLAY_REQUIRES_FLAG|UNKNOWN_ARGUMENT/);
});

test('SEC-18: secret content scanner fails closed on token-like values and PEM blocks', t => {
  const clean = tempRoot(t, 'p1-4-secret-clean-');
  put(clean, 'docs/clean.md', 'nothing sensitive\n');
  assert.deepEqual(assertNoSecretContent(clean), { ok: true });
  for (const token of [
    'sk-' + 'a'.repeat(24),
    'ghp_' + 'b'.repeat(24),
    'github_pat_' + 'c'.repeat(24),
    'gho_' + 'd'.repeat(24),
    'AKIA' + 'ABCDEFGHIJKLMNOP',
    '-----BEGIN ' + 'RSA ' + 'PRIVATE KEY-----'
  ]) {
    const dirty = tempRoot(t, 'p1-4-secret-');
    put(dirty, 'docs/secret.md', `value: ${token}\n`);
    assert.throws(() => assertNoSecretContent(dirty), /SECRET_CONTENT_DETECTED/);
  }
});
