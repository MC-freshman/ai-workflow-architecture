import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { parse as parseYaml } from 'yaml';
import {
  denyReasonForPath,
  GITIGNORE_SAMPLE_PATHS,
  GITIGNORE_KEEP_PATHS
} from '../scripts/check-public-tree.mjs';
import {
  summarizeFiles,
  buildStarterExportManifest,
  assertNoSecretContent,
  assertStarterShellInSync
} from '../scripts/export-governance-public.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const scriptPath = path.join(managerRoot, 'scripts', 'check-public-tree.mjs');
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

function runGit(root, args) {
  return execFileSync('git', ['-C', root, ...args], { encoding: 'utf8', windowsHide: true });
}

function initRepo(t, prefix) {
  const root = tempRoot(t, prefix);
  runGit(root, ['init', '-q']);
  runGit(root, ['config', 'user.email', 'test@example.invalid']);
  runGit(root, ['config', 'user.name', 'Test']);
  return root;
}

function runScanner(root, extraArgs = []) {
  return spawnSync(process.execPath, [scriptPath, '--root', root, '--json', ...extraArgs], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
}

function templateNegationRules(text) {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.startsWith('!'));
}

function negationRuleCoveredByKeepPath(rule, keepPath) {
  const pattern = rule.slice(1).replace(/^\//, '');
  if (pattern.endsWith('/')) {
    const dir = pattern.slice(0, -1);
    return keepPath === dir || keepPath.startsWith(`${dir}/`);
  }
  return keepPath === pattern;
}

test('G1: denyReasonForPath blocks instance dirs, runtime output, credentials and build artifacts', () => {
  const blocked = [
    ['.codebuddy/skills/wf/SKILL.md', 'instance-directory'],
    ['.sunmao/backup/harness-shell-vault/local/current/slot.json', 'instance-directory'],
    ['.agents/x.md', 'instance-directory'],
    ['.trae/x.json', 'instance-directory'],
    ['.trae-html-share-packages/pkg/index.html', 'instance-directory'],
    ['.workbuddy/x', 'instance-directory'],
    ['.zcode/x', 'instance-directory'],
    ['local/runtime/runs/x', 'instance-directory'],
    ['inbox/x', 'instance-directory'],
    ['share/projects/x/y', 'instance-directory'],
    ['hosts/local.json', 'workspace-host-descriptor'],
    ['hosts/codebuddy.json', 'workspace-host-descriptor'],
    ['codex/runtime/runs/a', 'platform-runtime'],
    ['tool/harness-adapters/hosts/codebuddy.json', 'non-local-host-descriptor'],
    ['foo.bak-20270101', 'private-runtime-file'],
    ['.env', 'env-file'],
    ['auth.json', 'credential-file'],
    ['login-alice.json', 'credential-file'],
    ['x.state-authority.json', 'credential-file']
  ];
  for (const [rel, reason] of blocked) {
    assert.equal(denyReasonForPath(rel), reason, rel);
  }
  for (const rel of [
    'tool/harness-adapters/hosts/local.json',
    'tool/harness-adapters/presets/codex.json',
    'local/bridge.json',
    'local/skills/wf/SKILL.md',
    'config/client-map.json',
    'architecture-manager/src/runtime/starter-shell/manifest.json',
    '.githooks/pre-push',
    '.gitignore',
    '.env.example',
    '.github/workflows/ci.yml',
    'docs/最高原则.md'
  ]) {
    assert.equal(denyReasonForPath(rel), null, rel);
  }
});

test('G1: check-public-tree fails closed on secret tokens, personal paths and instance paths', t => {
  const root = initRepo(t, 'p0-gates-g1-');
  put(root, 'docs/ok.md', 'portable placeholder <home>/x\n');
  put(root, 'docs/secret.md', `token: ${'sk-' + 'x'.repeat(24)}\n`);
  put(root, 'docs/personal.md', `path: ${['C:', 'Users', 'alice', 'work'].join('\\')}\n`);
  put(root, '.codebuddy/skills/wf/SKILL.md', 'client data\n');
  runGit(root, ['add', '-A']);
  runGit(root, ['commit', '-q', '-m', 'fixture']);

  const run = runScanner(root);
  assert.equal(run.status, 1, run.stderr);
  const report = JSON.parse(run.stdout);
  assert.equal(report.ok, false);
  assert.ok(report.secretViolations.some((item) => item.path === 'docs/secret.md' && item.labels.includes('openai-like-key')));
  assert.ok(report.personalPathViolations.some((item) => item.path === 'docs/personal.md' && item.patterns.includes('windows-user-home')));
  assert.ok(report.pathViolations.some((item) => item.path === '.codebuddy/skills/wf/SKILL.md' && item.reason === 'instance-directory'));
});

test('G1: --staged and --diff-range modes fail closed on changed secret files', t => {
  const root = initRepo(t, 'p0-gates-range-');
  put(root, 'docs/clean.md', 'clean\n');
  runGit(root, ['add', '-A']);
  runGit(root, ['commit', '-q', '-m', 'clean']);
  put(root, 'docs/leak.md', `token: ${'ghp_' + 'z'.repeat(24)}\n`);
  runGit(root, ['add', 'docs/leak.md']);

  const stagedRun = runScanner(root, ['--staged']);
  assert.equal(stagedRun.status, 1, stagedRun.stderr);
  assert.ok(JSON.parse(stagedRun.stdout).secretViolations.some((item) => item.path === 'docs/leak.md'));

  runGit(root, ['commit', '-q', '-m', 'leak']);
  const rangeRun = runScanner(root, ['--diff-range', 'HEAD~1..HEAD']);
  assert.equal(rangeRun.status, 1, rangeRun.stderr);
  assert.ok(JSON.parse(rangeRun.stdout).secretViolations.some((item) => item.path === 'docs/leak.md'));
});

test('G1/G2: clean public fixture with template .gitignore passes check-public-tree --check-gitignore', t => {
  const root = initRepo(t, 'p0-gates-clean-');
  const template = fs.readFileSync(path.join(templateRoot, '.gitignore'), 'utf8');
  put(root, '.gitignore', template);
  put(root, 'docs/最高原则.md', '# principles\n');
  put(root, '.githooks/pre-push', '#!/bin/sh\nexit 0\n');
  put(root, '.env.example', 'KEY=value\n');
  put(root, 'local/bridge.json', '{}\n');
  put(root, 'local/skills/wf/SKILL.md', '# wf\n');
  put(root, 'tool/harness-adapters/hosts/local.json', '{}\n');
  put(root, 'architecture-manager/src/runtime/starter-shell/manifest.json', '{}\n');
  runGit(root, ['add', '-A']);
  runGit(root, ['commit', '-q', '-m', 'clean']);

  const run = runScanner(root, ['--check-gitignore']);
  assert.equal(run.status, 0, run.stdout + run.stderr);
  const report = JSON.parse(run.stdout);
  assert.equal(report.ok, true, JSON.stringify(report));
  assert.equal(report.gitignore.ok, true);
  assert.deepEqual(report.gitignore.notIgnored, []);
  assert.deepEqual(report.gitignore.overbroad, []);
  assert.ok(GITIGNORE_SAMPLE_PATHS.length > 0);
  assert.ok(GITIGNORE_KEEP_PATHS.includes('architecture-manager/src/runtime/starter-shell/manifest.json'));
});

test('G2: check-public-tree --check-gitignore fails closed on missing or overbroad rules', t => {
  const missingRoot = initRepo(t, 'p0-gates-missing-');
  put(missingRoot, '.gitignore', 'node_modules/\n');
  put(missingRoot, 'README.md', '# demo\n');
  runGit(missingRoot, ['add', '-A']);
  runGit(missingRoot, ['commit', '-q', '-m', 'missing-rules']);
  const missingRun = runScanner(missingRoot, ['--check-gitignore']);
  assert.equal(missingRun.status, 1, missingRun.stderr);
  const missingReport = JSON.parse(missingRun.stdout);
  assert.equal(missingReport.gitignore.ok, false);
  for (const sample of ['.codebuddy/skills/wf/SKILL.md', '.sunmao/backup/harness-shell-vault/local/current/slot.json', '.agents/x.md', '.trae/x.json', '.trae-html-share-packages/pkg/index.html', '.workbuddy/x', '.zcode/x', 'local/runtime/runs/x', 'local/backup/copy.txt', 'inbox/x', 'share/projects/x/y', 'hosts/local.json', 'hosts/codebuddy.json', 'tool/harness-adapters/hosts/codebuddy.json', 'tool/demo/runtime/out.txt', 'tool/demo/__pycache__/cache-entry', 'tool/demo/mod.pyc', 'tool/demo/mod.pyo', '.pytest_cache/v/cache/nodeids', 'foo.bak-20270101', 'app.log', 'docs/x.private.md', '.env', '.env.production', 'auth.json', 'login-alice.json', 'work.state-authority.json']) {
    assert.ok(missingReport.gitignore.notIgnored.includes(sample), `expected not-ignored sample ${sample}`);
  }

  const overbroadRoot = initRepo(t, 'p0-gates-overbroad-');
  const template = fs.readFileSync(path.join(templateRoot, '.gitignore'), 'utf8');
  put(overbroadRoot, '.gitignore', `${template}\narchitecture-manager/\n`);
  put(overbroadRoot, 'README.md', '# demo\n');
  runGit(overbroadRoot, ['add', '-A']);
  runGit(overbroadRoot, ['commit', '-q', '-m', 'overbroad']);
  const overbroadRun = runScanner(overbroadRoot, ['--check-gitignore']);
  assert.equal(overbroadRun.status, 1, overbroadRun.stderr);
  const overbroadReport = JSON.parse(overbroadRun.stdout);
  assert.equal(overbroadReport.gitignore.ok, false);
  assert.ok(overbroadReport.gitignore.overbroad.includes('architecture-manager/src/runtime/starter-shell/manifest.json'));

  const softwareOverbroadRoot = initRepo(t, 'p0-gates-overbroad-software-');
  put(softwareOverbroadRoot, '.gitignore', `${template}\nsoftware/\n`);
  put(softwareOverbroadRoot, 'README.md', '# demo\n');
  runGit(softwareOverbroadRoot, ['add', '-A']);
  runGit(softwareOverbroadRoot, ['commit', '-q', '-m', 'overbroad-software']);
  const softwareOverbroadRun = runScanner(softwareOverbroadRoot, ['--check-gitignore']);
  assert.equal(softwareOverbroadRun.status, 1, softwareOverbroadRun.stderr);
  const softwareReport = JSON.parse(softwareOverbroadRun.stdout);
  assert.equal(softwareReport.gitignore.ok, false);
  assert.ok(softwareReport.gitignore.overbroad.includes('software/registry.json'));
});

test('G2/F1-01: every template .gitignore negation rule is covered by GITIGNORE_KEEP_PATHS', () => {
  const template = fs.readFileSync(path.join(templateRoot, '.gitignore'), 'utf8');
  const negationRules = templateNegationRules(template);
  assert.ok(negationRules.length >= 16, `expected at least 16 negation rules, got ${negationRules.length}`);
  const uncovered = negationRules.filter((rule) => !GITIGNORE_KEEP_PATHS.some((keepPath) => negationRuleCoveredByKeepPath(rule, keepPath)));
  assert.deepEqual(uncovered, [], `negation rules without a keep path: ${uncovered.join(', ')}`);
});

test('G2/F1-01: --check-gitignore fails closed when overbroad rules block public metadata keeps', t => {
  const root = initRepo(t, 'p0-gates-overbroad-meta-');
  const template = fs.readFileSync(path.join(templateRoot, '.gitignore'), 'utf8');
  put(root, '.gitignore', `${template}\nLICENSE-*\nPUBLICATION-BOUNDARY.md\n`);
  put(root, 'README.md', '# demo\n');
  runGit(root, ['add', '-A']);
  runGit(root, ['commit', '-q', '-m', 'overbroad-metadata']);
  const run = runScanner(root, ['--check-gitignore']);
  assert.equal(run.status, 1, run.stderr);
  const report = JSON.parse(run.stdout);
  assert.equal(report.ok, false);
  assert.equal(report.gitignore.ok, false);
  assert.ok(report.gitignore.overbroad.includes('LICENSE-DOCS'));
  assert.ok(report.gitignore.overbroad.includes('PUBLICATION-BOUNDARY.md'));
});

test('G1/F2: --staged and --diff-range fail closed on >8MB changed files unless --allow-large-skip', t => {
  const root = initRepo(t, 'p0-gates-large-');
  put(root, 'docs/clean.md', 'clean\n');
  runGit(root, ['add', '-A']);
  runGit(root, ['commit', '-q', '-m', 'clean']);
  const bigAbs = path.join(root, 'docs', 'big.txt');
  fs.writeFileSync(bigAbs, Buffer.alloc(8 * 1024 * 1024 + 1, 0x61));
  runGit(root, ['add', 'docs/big.txt']);

  const stagedBlocked = runScanner(root, ['--staged']);
  assert.equal(stagedBlocked.status, 1, stagedBlocked.stderr);
  const stagedReport = JSON.parse(stagedBlocked.stdout);
  assert.equal(stagedReport.ok, false);
  assert.ok(stagedReport.largeFileViolations.some((item) => item.path === 'docs/big.txt'));
  assert.ok(stagedReport.warnings.includes('LARGE_FILE_BLOCKED:docs/big.txt'));

  const stagedAllowed = runScanner(root, ['--staged', '--allow-large-skip']);
  assert.equal(stagedAllowed.status, 0, stagedAllowed.stdout + stagedAllowed.stderr);
  const allowedReport = JSON.parse(stagedAllowed.stdout);
  assert.equal(allowedReport.ok, true);
  assert.deepEqual(allowedReport.largeFileViolations, []);
  assert.ok(allowedReport.warnings.includes('LARGE_FILE_SKIPPED:docs/big.txt'));

  runGit(root, ['commit', '-q', '-m', 'big']);
  const rangeBlocked = runScanner(root, ['--diff-range', 'HEAD~1..HEAD']);
  assert.equal(rangeBlocked.status, 1, rangeBlocked.stderr);
  const rangeReport = JSON.parse(rangeBlocked.stdout);
  assert.equal(rangeReport.ok, false);
  assert.ok(rangeReport.largeFileViolations.some((item) => item.path === 'docs/big.txt'));

  const rangeAllowed = runScanner(root, ['--diff-range', 'HEAD~1..HEAD', '--allow-large-skip']);
  assert.equal(rangeAllowed.status, 0, rangeAllowed.stdout + rangeAllowed.stderr);
  assert.equal(JSON.parse(rangeAllowed.stdout).ok, true);
});

test('SEC-13: starter export manifest summarizes redacted/overlay files without private names', () => {
  const manifest = buildStarterExportManifest({
    sourceHead: 'a'.repeat(40),
    removed: ['codex/runtime/x', 'inbox/y'],
    redacted: [
      'architecture-manager/docs/audit-report/secret-plan.md',
      'architecture-manager/docs/v-tables/P-TABLE-v6.md',
      'architecture-manager/docs/v-tables/V-TABLE-v5.md',
      'versions/统一实施P17记录-20261004.md'
    ],
    sealedRedacted: [],
    resealedPackages: [],
    presetsMoved: ['tool/harness-adapters/presets/codex.json'],
    workingTreeOverlay: ['architecture-manager/scripts/check-public-tree.mjs'],
    sealedPathCollisions: [],
    brokenActiveSeals: [],
    fileCount: 10
  });
  assert.deepEqual(manifest.redactedFiles, { count: 4, byTopLevelDir: { 'architecture-manager': 3, versions: 1 } });
  assert.deepEqual(manifest.removedFiles, { count: 2, byTopLevelDir: { codex: 1, inbox: 1 } });
  assert.deepEqual(manifest.workingTreeOverlayFiles, { count: 1, byTopLevelDir: { 'architecture-manager': 1 } });
  const serialized = JSON.stringify(manifest);
  for (const needle of ['P-TABLE-v6', 'V-TABLE-v5', 'audit-report', '统一实施P17']) {
    assert.equal(serialized.includes(needle), false, `manifest leaked ${needle}`);
  }
  assert.deepEqual(summarizeFiles([]), { count: 0, byTopLevelDir: {} });
});

test('SEC-17: export fails closed when the exported starter shell is out of sync', t => {
  const root = tempRoot(t, 'p0-gates-shell-');
  const scriptDir = path.join(root, 'architecture-manager', 'scripts');
  fs.mkdirSync(scriptDir, { recursive: true });
  const fakeScript = path.join(scriptDir, 'generate-starter-shell.mjs');
  fs.writeFileSync(fakeScript, 'process.stdout.write(JSON.stringify({ok:true,problems:[]}));\n');
  const okReport = assertStarterShellInSync(root);
  assert.equal(okReport.ok, true);
  fs.writeFileSync(fakeScript, 'process.stdout.write(JSON.stringify({ok:false,problems:[{file:"manifest.json",problem:"drift"}]}));\nprocess.exitCode=1;\n');
  assert.throws(() => assertStarterShellInSync(root), /STARTER_SHELL_DRIFT/);

  const exporterSource = fs.readFileSync(path.join(managerRoot, 'scripts', 'export-governance-public.mjs'), 'utf8');
  assert.ok(exporterSource.includes('assertStarterShellInSync(staging)'));
  assert.ok(exporterSource.includes('assertNoSecretContent(staging)'));
});

test('SEC-18: assertNoSecretContent rejects exported token and PEM fixtures fail-closed', t => {
  const samples = [
    ['docs/a.md', 'sk-' + 'a'.repeat(24)],
    ['docs/b.md', 'ghp_' + 'b'.repeat(24)],
    ['docs/c.md', 'github_pat_' + 'c'.repeat(24)],
    ['docs/d.md', 'gho_' + 'd'.repeat(24)],
    ['docs/e.md', 'AKIA' + 'ABCDEFGHIJKLMNOP'],
    ['docs/f.md', '-----BEGIN ' + 'RSA ' + 'PRIVATE KEY-----']
  ];
  const clean = tempRoot(t, 'p0-gates-secret-clean-');
  put(clean, 'docs/clean.md', 'no secrets\n');
  assert.deepEqual(assertNoSecretContent(clean), { ok: true });
  for (const [rel, token] of samples) {
    const dirty = tempRoot(t, 'p0-gates-secret-');
    put(dirty, 'docs/clean.md', 'no secrets\n');
    put(dirty, rel, `value: ${token}\n`);
    assert.throws(() => assertNoSecretContent(dirty), /SECRET_CONTENT_DETECTED/, rel);
  }
  const allowlisted = tempRoot(t, 'p0-gates-secret-allow-');
  put(allowlisted, 'architecture-manager/test/sensitive-scan-semantics.test.mjs', `${samples[5][1]}\n`);
  assert.deepEqual(assertNoSecretContent(allowlisted), { ok: true });
});

test('G9: CI workflow and pre-push hook wire public-tree gates and keep 40-hex action pins', () => {
  const ciPath = path.join(templateRoot, '.github', 'workflows', 'ci.yml');
  const ciText = fs.readFileSync(ciPath, 'utf8');
  assert.equal(ciText.includes('\r\n'), false, 'ci.yml must use LF line endings');
  const doc = parseYaml(ciText);
  const steps = doc.jobs.portability.steps;
  const uses = steps.map((step) => step.uses).filter(Boolean);
  assert.ok(uses.length > 0);
  for (const ref of uses) assert.match(ref, /@[0-9a-f]{40}$/, ref);
  assert.ok(steps.some((step) => typeof step.run === 'string' && step.run.includes('check-public-tree.mjs --root . --check-gitignore')));
  assert.ok(steps.some((step) => typeof step.run === 'string' && step.run.includes('check-portability.mjs --root . --strict-seals')));

  const hookPath = path.join(templateRoot, '.githooks', 'pre-push');
  const hook = fs.readFileSync(hookPath, 'utf8');
  assert.equal(hook.includes('\r\n'), false, 'pre-push must use LF line endings');
  assert.ok(hook.startsWith('#!/bin/sh\n'));
  assert.ok(hook.includes('check-public-tree.mjs --root . --check-gitignore'));
  assert.ok(hook.includes('check-portability.mjs --root . --strict-seals'));
  assert.ok(hook.includes('generate-starter-shell.mjs --check'));

  const releasePath = path.join(templateRoot, '.github', 'workflows', 'release.yml');
  const releaseText = fs.readFileSync(releasePath, 'utf8');
  assert.equal(releaseText.includes('\r\n'), false, 'release.yml must use LF line endings');
  const release = parseYaml(releaseText);
  assert.deepEqual(release.on.push.tags, ['v*']);
  const releaseSteps = release.jobs.release.steps;
  const releaseUses = releaseSteps.map((step) => step.uses).filter(Boolean);
  assert.ok(releaseUses.length > 0);
  for (const ref of releaseUses) assert.match(ref, /@[0-9a-f]{40}$/, ref);
  const releaseRuns = releaseSteps.map((step) => step.run || '').join('\n');
  for (const command of [
    'npm ci',
    'npm run lint',
    'node scripts/support/test-suite.mjs --profile starter',
    'check-public-tree.mjs --root . --check-gitignore',
    'check-portability.mjs --root . --strict-seals',
    'generate-starter-shell.mjs --check',
    'collect-seed.mjs --profile starter',
    'npm run build:ui',
    'electron-builder --win nsis portable --publish never',
    'electron-artifact-check.mjs',
    'sunmao-starter-'
  ]) {
    assert.ok(releaseRuns.includes(command), `release.yml missing command: ${command}`);
  }
});
