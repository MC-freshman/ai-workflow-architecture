import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import {
  cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync,
  readlinkSync, rmSync, symlinkSync, writeFileSync
} from 'node:fs';
import { spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { basename, delimiter as pathDelimiter, dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  applyLocalBootstrapPlan, buildLocalBootstrapPlan, detectLocalBootstrapState, verifyStarterShell
} from '../src/domains/platforms/workspace-bootstrap-local.mjs';
import {
  applyNewClientOnboardingPlan, buildNewClientOnboardingPlan
} from '../src/domains/platforms/client-onboarding.mjs';
import { validateClientMap } from '../src/core/client-map.mjs';

const MANAGER_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const WORKSPACE_ROOT = resolve(MANAGER_ROOT, '..');
const STARTER = join(MANAGER_ROOT, 'src', 'runtime', 'starter-shell');
const CLI = join(MANAGER_ROOT, 'src', 'cli.mjs');

function findPython() {
  const candidates = process.platform === 'win32'
    ? [['py', ['-3']], ['python', []], ['python3', []]]
    : [['python3', []], ['python', []]];
  for (const [command, prefix] of candidates) {
    try {
      const result = spawnSync(command, [...prefix, '-c', 'import sys;print(sys.executable)'], {
        encoding: 'utf8', timeout: 15000, shell: false
      });
      const out = String(result.stdout || '').trim().split(/\r?\n/).pop();
      if (result.status === 0 && out && existsSync(out)) return out;
    } catch {
      // try the next command
    }
  }
  return null;
}

const PYTHON = findPython() || 'python';

function sha256(value) {
  return createHash('sha256').update(value).digest('hex');
}

function stableStringify(value) {
  if (value === null || value === undefined) return 'null';
  if (typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map((item) => stableStringify(item)).join(',')}]`;
  const keys = Object.keys(value).filter((key) => value[key] !== undefined).sort();
  return `{${keys.map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`;
}

function assertCode(fn, code) {
  assert.throws(fn, (error) => {
    assert.equal(error.code, code, `expected ${code}, got ${error.code}: ${error.message}`);
    return true;
  });
}

function treeDigest(dir, { exclude = [] } = {}) {
  const out = {};
  const walk = (current, relBase) => {
    for (const entry of readdirSync(current, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const rel = relBase ? `${relBase}/${entry.name}` : entry.name;
      if (exclude.some((prefix) => rel === prefix || rel.startsWith(`${prefix}/`))) continue;
      const abs = join(current, entry.name);
      const info = lstatSync(abs);
      if (info.isSymbolicLink()) out[rel] = `link:${readlinkSync(abs)}`;
      else if (info.isDirectory()) { out[rel] = 'dir'; walk(abs, rel); }
      else out[rel] = sha256(readFileSync(abs));
    }
  };
  walk(dir, '');
  return out;
}

function copyInto(root, rel, { skipTests = false } = {}) {
  cpSync(join(WORKSPACE_ROOT, rel), join(root, rel), {
    recursive: true,
    filter: (p) => {
      const name = basename(p);
      if (name === '__pycache__' || name === '.pytest_cache') return false;
      if (skipTests && p.split(/[\\/]+/).includes('tests')) return false;
      return true;
    }
  });
}

function resealFixtureAdapter(adapterDir) {
  const sumsPath = join(adapterDir, 'SHA256SUMS');
  const entries = [];
  const walk = (dir) => {
    for (const item of readdirSync(dir, { withFileTypes: true })) {
      if (item.name === '__pycache__' || item.name === '.pytest_cache' || item.name === '.mypy_cache' || item.name === '.ruff_cache') continue;
      const abs = join(dir, item.name);
      if (item.isDirectory()) {
        walk(abs);
      } else if (item.isFile() && abs !== sumsPath) {
        const rel = abs.slice(adapterDir.length + 1).replace(/\\/g, '/');
        entries.push({ rel, digest: sha256(readFileSync(abs)) });
      }
    }
  };
  walk(adapterDir);
  entries.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  writeFileSync(sumsPath, entries.map((entry) => `${entry.digest}  ${entry.rel}\n`).join(''));
}

// Minimal cloned workspace: kernel packages, adapters and analyzer agent only.
// Host descriptors are emptied so every scenario starts from a known state.
function fixture(t, { homeDirs = [], workspaceDirs = [] } = {}) {
  const temp = mkdtempSync(join(tmpdir(), 'local bootstrap '));
  const root = join(temp, 'workspace');
  const home = join(temp, 'home');
  const emptyBin = join(temp, 'empty-bin');
  mkdirSync(root, { recursive: true });
  mkdirSync(home, { recursive: true });
  mkdirSync(emptyBin, { recursive: true });
  t.after(() => rmSync(temp, { recursive: true, force: true, maxRetries: 5 }));
  copyInto(root, 'AGENTS.md');
  copyInto(root, 'tool/harness-adapters', { skipTests: true });
  rmSync(join(root, 'tool/harness-adapters/hosts'), { recursive: true, force: true });
  mkdirSync(join(root, 'tool/harness-adapters/hosts'), { recursive: true });
  for (const rel of [
    'tool/environment-bridge', 'tool/environment-renderer', 'tool/wf-kernel', 'tool/wf-runner',
    'tool/repo-lint', 'tool/runtime-contracts', 'tool/team-group', 'tool/registry.json',
    'agent/registry.json', 'agent/data-analyst', 'software/registry.json'
  ]) copyInto(root, rel);
  // Hermetic fixture: hosts were stripped and tests skipped above, so re-seal
  // the cloned package to keep its own SHA256SUMS self-consistent.
  resealFixtureAdapter(join(root, 'tool', 'harness-adapters'));
  for (const dir of homeDirs) mkdirSync(join(home, ...dir.split('/')), { recursive: true });
  for (const dir of workspaceDirs) mkdirSync(join(root, ...dir.split('/')), { recursive: true });
  const env = {
    ...process.env,
    HOME: home,
    USERPROFILE: home,
    AI_ROOT: root,
    PYTHON,
    PATH: emptyBin
  };
  return { temp, root, home, env };
}

test('standard starter shell is intact, deterministic, and free of host paths or credentials', (t) => {
  const verified = verifyStarterShell();
  const manifest = verified.manifest;
  assert.equal(manifest.schema, 'ai-starter-shell/v1');
  assert.equal(manifest.platformId, 'local');
  assert.match(manifest.adapterSourceSha256, /^[0-9a-f]{64}$/);
  assert.match(manifest.adapterRendererSha256, /^[0-9a-f]{64}$/);
  assert.equal(verified.manifestSha256, sha256(readFileSync(join(STARTER, 'manifest.json'))));
  const expectedFiles = [
    'README.md', 'config/client-map.json', 'hosts/local.json', 'local/bridge.json',
    'local/bridge/capabilities.json', 'local/bridge/runner-config.json',
    'skills/wf/SKILL.md', 'skills/wfa/SKILL.md', 'skills/wfat/SKILL.md'
  ];
  assert.deepEqual(Object.keys(manifest.files).sort(), expectedFiles.slice().sort());
  for (const rel of expectedFiles) {
    const bytes = readFileSync(join(STARTER, ...rel.split('/')));
    assert.equal(manifest.files[rel], sha256(bytes), rel);
    assert.equal(verified.files[rel].equals(bytes), true, rel);
  }
  assert.deepEqual(Object.keys(verified.files).sort(), expectedFiles.slice().sort());
  assert.equal(Object.keys(verified.files).includes('manifest.json'), false);
  const capabilities = JSON.parse(readFileSync(join(STARTER, 'local/bridge/capabilities.json'), 'utf8'));
  assert.equal(capabilities.status, 'declared-unverified');
  assert.ok(capabilities.declaredAbsent.includes('wsl-backend'));
  assert.ok(capabilities.declaredAbsent.includes('software-recipe-binding'));
  const host = JSON.parse(readFileSync(join(STARTER, 'hosts/local.json'), 'utf8'));
  assert.equal(host.activation.status, 'unverified');
  assert.equal(host.dispatch, 'runnable');
  const bridge = JSON.parse(readFileSync(join(STARTER, 'local/bridge.json'), 'utf8'));
  assert.equal(bridge.platform, 'local');
  assert.equal(bridge.runner.enabled, true);
  assert.equal(bridge.runner.config, 'local/bridge/runner-config.json');
  const clientMap = JSON.parse(readFileSync(join(STARTER, 'config/client-map.json'), 'utf8'));
  assert.doesNotThrow(() => validateClientMap(clientMap));
  assert.deepEqual(clientMap.platforms, ['local']);

  for (const rel of expectedFiles) {
    const text = readFileSync(join(STARTER, ...rel.split('/')), 'utf8');
    assert.doesNotMatch(text, /[A-Za-z]:[\\/]/, `${rel}: drive path leak`);
    assert.doesNotMatch(text, /(^|["'\s])\/(Users|home|root)\//, `${rel}: posix home leak`);
    assert.doesNotMatch(text, /(api[_-]?key|password|secret|bearer\s+[a-z0-9])/i, `${rel}: credential-like text`);
  }

  const generate = join(MANAGER_ROOT, 'scripts', 'generate-starter-shell.mjs');
  const check = spawnSync(process.execPath, [generate, '--root', WORKSPACE_ROOT, '--check'], {
    cwd: MANAGER_ROOT, encoding: 'utf8', shell: false
  });
  assert.equal(check.status, 0, check.stderr || check.stdout);
  const checkDoc = JSON.parse(check.stdout);
  assert.equal(checkDoc.schema, 'ai-starter-shell-check/v1');
  assert.equal(checkDoc.ok, true);
  assert.equal(checkDoc.files, 10);
  assert.deepEqual(checkDoc.problems, []);
  assert.equal(checkDoc.manifestSha256, verified.manifestSha256);

  const outParent = mkdtempSync(join(tmpdir(), 'starter check '));
  t.after(() => rmSync(outParent, { recursive: true, force: true, maxRetries: 5 }));
  const out = join(outParent, 'starter-copy');
  const generated = spawnSync(process.execPath, [generate, '--root', WORKSPACE_ROOT, '--out', out], {
    cwd: MANAGER_ROOT, encoding: 'utf8', shell: false
  });
  assert.equal(generated.status, 0, generated.stderr || generated.stdout);
  assert.equal(JSON.parse(generated.stdout).ok, true);
  assert.deepEqual(treeDigest(out), treeDigest(STARTER));

  writeFileSync(join(out, 'skills', 'wf', 'SKILL.md'), 'tampered\n');
  const drift = spawnSync(process.execPath, [generate, '--root', WORKSPACE_ROOT, '--out', out, '--check'], {
    cwd: MANAGER_ROOT, encoding: 'utf8', shell: false
  });
  assert.notEqual(drift.status, 0);
  const driftDoc = JSON.parse(drift.stdout);
  assert.equal(driftDoc.ok, false);
  assert.ok(driftDoc.problems.some((item) => item.file === 'skills/wf/SKILL.md' && item.problem === 'drift'));
  assertCode(() => verifyStarterShell(out), 'STARTER_SHELL_INVALID');
});

test('detect reports empty workspace, host python, codebuddy evidence and never leaks home paths', (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy'], workspaceDirs: ['.cursor'] });
  const beforeWorkspace = treeDigest(f.root);
  const beforeHome = treeDigest(f.home);
  const doc = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  assert.equal(doc.schema, 'ai-local-bootstrap-detect/v1');
  assert.equal(doc.workspaceMode, 'empty');
  assert.equal(doc.clientMap.present, false);
  assert.equal(doc.requiresResetMissing, false);
  assert.deepEqual(doc.declaredPlatforms, []);
  assert.deepEqual(doc.missingPlatforms, []);
  assert.equal(doc.starter.ok, true);
  assert.equal(doc.starter.files, 9);
  assert.match(doc.starter.manifestSha256, /^[0-9a-f]{64}$/);
  assert.deepEqual(doc.starter.problems, []);
  assert.equal(doc.python.found, true);
  assert.equal(doc.python.executable, PYTHON);
  assert.equal(doc.python.supported, true);
  assert.equal(doc.python.reason, null);

  const codebuddy = doc.clients.find((item) => item.id === 'codebuddy');
  assert.ok(codebuddy, 'codebuddy must be present in detect output');
  assert.equal(codebuddy.detected, true);
  assert.equal(codebuddy.targetPath, '.codebuddy/skills');
  assert.deepEqual(codebuddy.evidence, [{ kind: 'home', location: '~/.codebuddy' }]);
  assert.deepEqual(codebuddy.shadows.map((item) => item.displayPath),
    ['~/.codebuddy/skills/wf', '~/.codebuddy/skills/wfa', '~/.codebuddy/skills/wfat']);
  const cursor = doc.clients.find((item) => item.id === 'cursor');
  assert.equal(cursor.detected, true);
  assert.deepEqual(cursor.evidence, [{ kind: 'workspace', location: '.cursor' }]);
  const undetected = doc.clients.filter((item) => !item.detected);
  assert.ok(undetected.length > 0);
  assert.equal(undetected.every((item) => item.id !== 'codebuddy'), true);

  // No string field may carry the absolute home path; home evidence is shown as ~/...
  const visit = (value) => {
    if (typeof value === 'string') assert.equal(value.includes(f.home), false, `home leaked: ${value}`);
    else if (Array.isArray(value)) value.forEach(visit);
    else if (value && typeof value === 'object') Object.values(value).forEach(visit);
  };
  visit(doc);
  for (const client of doc.clients) {
    for (const shadow of client.shadows) assert.match(shadow.displayPath, /^~\//, client.id);
  }

  const injected = detectLocalBootstrapState({
    workspaceRoot: f.root, homeDir: f.home, env: f.env, installedProber: () => ['codebuddy']
  });
  assert.deepEqual(injected.clients.filter((item) => item.detected).map((item) => item.id), ['codebuddy']);
  assert.equal(injected.clients.find((item) => item.id === 'codebuddy').evidence[0].kind, 'probe');
  const none = detectLocalBootstrapState({
    workspaceRoot: f.root, homeDir: f.home, env: f.env, installedProber: () => []
  });
  assert.equal(none.clients.every((item) => item.detected === false), true);
  assert.ok(none.clients.some((item) => item.id === 'codebuddy'));

  const noPython = detectLocalBootstrapState({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonProber: () => ({ found: false, executable: null, reason: 'fixture no python' })
  });
  assert.equal(noPython.python.found, false);
  assert.equal(noPython.python.executable, null);
  assert.equal(noPython.python.reason, 'fixture no python');

  assert.deepEqual(treeDigest(f.root), beforeWorkspace);
  assert.deepEqual(treeDigest(f.home), beforeHome);
});

test('detect reports borrowed and symlinked shadows plus missing declared platforms', (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy/skills/wf', '.codex/skills'] });
  writeFileSync(join(f.home, '.codebuddy', 'skills', 'wf', 'SKILL.md'), '# old entry [client:antigravity]\n');
  const outside = join(f.temp, 'outside-skills');
  mkdirSync(outside, { recursive: true });
  writeFileSync(join(outside, 'SKILL.md'), '# borrowed [client:codex]\n');
  let linked = true;
  try {
    symlinkSync(outside, join(f.home, '.codex', 'skills', 'wf'), 'junction');
  } catch {
    linked = false;
  }
  const doc = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  const borrowed = doc.blockingShadows.find((item) => item.clientId === 'codebuddy' && item.path === '.codebuddy/skills/wf');
  assert.ok(borrowed);
  assert.equal(borrowed.borrowedClient, 'antigravity');
  assert.equal(borrowed.displayPath, '~/.codebuddy/skills/wf');
  assert.equal(borrowed.symlink, false);
  if (linked) {
    const symbolic = doc.blockingShadows.find((item) => item.clientId === 'codex' && item.path === '.codex/skills/wf');
    assert.ok(symbolic, 'symlinked shadow must be reported');
    assert.equal(symbolic.symlink, true);
    assert.match(symbolic.displayPath, /^~\//);
    assert.equal(symbolic.borrowedClient, null);
  }

  mkdirSync(join(f.root, 'config'), { recursive: true });
  writeFileSync(join(f.root, 'config', 'client-map.json'), JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['codex', 'dsh'],
    clients: [
      { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' },
      { client: 'dsh', platform: 'dsh', dispatch: 'runnable', status: 'unverified', displayName: 'DSH' }
    ]
  }, null, 2));
  const missing = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  assert.equal(missing.workspaceMode, 'missing-platforms');
  assert.equal(missing.requiresResetMissing, true);
  assert.equal(missing.clientMap.present, true);
  assert.equal(missing.clientMap.valid, true);
  assert.deepEqual(missing.declaredPlatforms, ['codex', 'dsh']);
  assert.deepEqual(missing.usablePlatforms, []);
  assert.deepEqual(missing.missingPlatforms, ['codex', 'dsh']);

  mkdirSync(join(f.root, 'local', 'bridge'), { recursive: true });
  cpSync(join(STARTER, 'local/bridge.json'), join(f.root, 'local', 'bridge.json'));
  cpSync(join(STARTER, 'local/bridge/runner-config.json'), join(f.root, 'local', 'bridge', 'runner-config.json'));
  writeFileSync(join(f.root, 'config', 'client-map.json'), JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['local'],
    clients: [{ client: 'local', platform: 'local', dispatch: 'runnable', status: 'active', displayName: 'Local Default' }]
  }, null, 2));
  const ready = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  assert.equal(ready.workspaceMode, 'ready');
  assert.deepEqual(ready.usablePlatforms, ['local']);
  assert.deepEqual(ready.missingPlatforms, []);
  assert.equal(ready.requiresResetMissing, false);
});

test('buildLocalBootstrapPlan binds hashes, stays read-only and rejects unsafe input', (t) => {
  const f = fixture(t);
  const before = treeDigest(f.root);
  const base = {
    workspaceRoot: f.root,
    platformId: 'local',
    displayName: 'Local Default',
    pythonExecutable: PYTHON,
    selectedClients: ['codebuddy'],
    homeDir: f.home,
    env: f.env
  };
  const plan = buildLocalBootstrapPlan(base);
  const starter = verifyStarterShell();
  assert.equal(plan.schema, 'architecture-manager-plan/v1');
  assert.equal(plan.kind, 'local-bootstrap');
  assert.equal(plan.applyMode, 'confirmation-required');
  assert.equal(plan.writePerformed, false);
  assert.equal(plan.workspaceMode, 'empty');
  assert.equal(plan.blockedReason, null);
  assert.equal(plan.requiresResetMissing, false);
  assert.equal(plan.requiresRetireShadows, false);
  assert.deepEqual(plan.blockingShadows, []);
  assert.match(plan.planSha256, /^[0-9a-f]{64}$/);
  assert.equal(plan.homeDirSha256, sha256(resolve(f.home).toLowerCase()));
  assert.equal(plan.pythonExecutable, PYTHON);
  assert.deepEqual(plan.selectedClientIds, ['codebuddy']);
  assert.equal(plan.selectedClients.length, 1);
  assert.equal(plan.selectedClients[0].client, 'codebuddy');
  assert.equal(plan.selectedClients[0].targetPath, '.codebuddy/skills');
  assert.deepEqual(plan.baseHashes, {
    clientMap: null,
    sha256sums: sha256(readFileSync(join(f.root, 'tool/harness-adapters/SHA256SUMS'))),
    hosts: sha256(Buffer.from('', 'utf8')),
    platformTree: null,
    adapterSourceSha256: starter.manifest.adapterSourceSha256,
    adapterRendererSha256: starter.manifest.adapterRendererSha256
  });
  assert.equal(plan.starterShell.manifestSha256, starter.manifestSha256);
  assert.equal(plan.starterShell.adapterSourceSha256, starter.manifest.adapterSourceSha256);
  assert.equal(plan.starterShell.adapterRendererSha256, starter.manifest.adapterRendererSha256);
  assert.equal(plan.starterShell.platformId, 'local');
  assert.equal(plan.impact.mode, 'reset');
  assert.equal(plan.impact.willResealAdapter, false);
  assert.deepEqual(plan.steps, [
    '写入本地平台配置与运行时目录',
    '写入客户端映射',
    '写入宿主描述符',
    '保留 harness-adapters SHA256SUMS 字节原样',
    '渲染入口技能并校验',
    '经环境桥应用本地壳',
    'kernel.py select 冒烟'
  ]);

  assert.deepEqual(plan.finalClientMap.platforms, ['local']);
  assert.deepEqual(plan.finalClientMap.clients.map((row) => [row.client, row.platform, row.dispatch, row.status]), [
    ['local', 'local', 'runnable', 'active'],
    ['codebuddy', 'local', 'delegated', 'active']
  ]);
  assert.doesNotThrow(() => validateClientMap(plan.finalClientMap));
  assert.deepEqual(Object.keys(plan.descriptors).sort(), ['codebuddy', 'local']);
  const descriptor = plan.descriptors.codebuddy;
  assert.equal(descriptor.shellId, 'codebuddy');
  assert.equal(descriptor.client, 'codebuddy');
  assert.equal(descriptor.platform, 'local');
  assert.equal(descriptor.dispatch, 'delegated');
  assert.equal(descriptor.targets[0].root, 'repo');
  assert.equal(descriptor.targets[0].path, '.codebuddy/skills');
  assert.deepEqual(descriptor.writeSet.map((item) => item.path).sort(), [
    '.codebuddy/skills/wf/SKILL.md', '.codebuddy/skills/wfa/SKILL.md', '.codebuddy/skills/wfat/SKILL.md'
  ]);
  assert.equal(descriptor.activation.status, 'unverified');
  assert.equal(descriptor.rollbackSlot.path, '.sunmao/backup/harness-shell-vault/codebuddy');
  assert.deepEqual(descriptor.shadowPaths.map((item) => item.path),
    ['.codebuddy/skills/wf', '.codebuddy/skills/wfa', '.codebuddy/skills/wfat']);
  assert.equal(plan.descriptors.local.activation.status, 'unverified');
  assert.equal(plan.descriptors.local.dispatch, 'runnable');
  assert.deepEqual(plan.platformFiles,
    ['local/bridge.json', 'local/bridge/runner-config.json', 'local/bridge/capabilities.json']);
  assert.deepEqual(plan.skillTargets.map((item) => [item.shellId, item.targetPath, item.dispatch, item.platform]), [
    ['local', 'local/skills', 'runnable', 'local'],
    ['codebuddy', '.codebuddy/skills', 'delegated', 'local']
  ]);
  for (const rel of [
    'local/bridge.json', 'local/bridge/runner-config.json', 'local/bridge/capabilities.json',
    'config/client-map.json', 'hosts/local.json', 'hosts/codebuddy.json',
    'local/skills/wf/SKILL.md', 'local/skills/wfa/SKILL.md', 'local/skills/wfat/SKILL.md',
    '.codebuddy/skills/wf/SKILL.md', '.codebuddy/skills/wfa/SKILL.md', '.codebuddy/skills/wfat/SKILL.md'
  ]) assert.ok(plan.filesToWrite.includes(rel), rel);
  assert.equal(plan.filesToWrite.includes('tool/harness-adapters/SHA256SUMS'), false);
  assert.equal(plan.filesToWrite.some((rel) => rel.startsWith('tool/harness-adapters/hosts/')), false);
  assert.equal(plan.filesToWrite.length, 12);
  assert.deepEqual(treeDigest(f.root), before);

  assertCode(() => buildLocalBootstrapPlan({ ...base, platformId: 'x' }), 'INVALID_PLATFORM_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, platformId: 'tool' }), 'INVALID_PLATFORM_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, platformId: '../escape' }), 'INVALID_PLATFORM_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, platformId: 'con' }), 'INVALID_PLATFORM_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, displayName: '   ' }), 'INVALID_DISPLAY_NAME');
  assertCode(() => buildLocalBootstrapPlan({ ...base, displayName: 'x'.repeat(81) }), 'INVALID_DISPLAY_NAME');
  assertCode(() => buildLocalBootstrapPlan({ ...base, displayName: 'bad\u0007name' }), 'INVALID_DISPLAY_NAME');
  assertCode(() => buildLocalBootstrapPlan({ ...base, selectedClients: 'codebuddy' }), 'INVALID_REQUEST');
  assertCode(() => buildLocalBootstrapPlan({ ...base, selectedClients: ['codebuddy', 'codebuddy'] }), 'INVALID_CLIENT_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, selectedClients: ['local'] }), 'INVALID_PLATFORM');
  assertCode(() => buildLocalBootstrapPlan({ ...base, selectedClients: ['../x'] }), 'INVALID_CLIENT_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, selectedClients: ['tool'] }), 'INVALID_CLIENT_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, selectedClients: ['con'] }), 'INVALID_CLIENT_ID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, resetMissingPlatforms: 'yes' }), 'INVALID_REQUEST');
  assertCode(() => buildLocalBootstrapPlan({ ...base, retireBlockingShadows: 1 }), 'INVALID_REQUEST');
  assertCode(() => buildLocalBootstrapPlan({ ...base, homeDir: 'relative-home' }), 'INVALID_REQUEST');
  assertCode(() => buildLocalBootstrapPlan({ ...base, pythonExecutable: join(f.root, 'missing-python.exe') }),
    'PYTHON_EXECUTABLE_INVALID');
  assertCode(() => buildLocalBootstrapPlan({ ...base, pythonExecutable: 'relative/python.exe' }), 'INVALID_REQUEST');
  assertCode(() => buildLocalBootstrapPlan({ ...base, pythonExecutable: '', env: { PATH: join(f.temp, 'empty-bin') } }),
    'PYTHON_NOT_FOUND');
  assert.deepEqual(treeDigest(f.root), before);

  mkdirSync(join(f.home, '.codebuddy', 'skills', 'wf'), { recursive: true });
  const shadowPlan = buildLocalBootstrapPlan(base);
  assert.equal(shadowPlan.requiresRetireShadows, true);
  assert.equal(shadowPlan.retireBlockingShadows, false);
  assert.equal(shadowPlan.blockingShadows.length, 1);
  assert.equal(shadowPlan.blockingShadows[0].displayPath, '~/.codebuddy/skills/wf');
  const retirePlan = buildLocalBootstrapPlan({ ...base, retireBlockingShadows: true });
  assert.equal(retirePlan.retireBlockingShadows, true);
});

test('missing declared platforms stay blocked until reset, then reset removes stale host descriptors', (t) => {
  const f = fixture(t);
  const engineHostsDir = join(f.root, 'tool/harness-adapters/hosts');
  const hostsDir = join(f.root, 'hosts');
  mkdirSync(hostsDir, { recursive: true });
  writeFileSync(join(hostsDir, 'codex.json'), JSON.stringify({
    shellId: 'codex', targets: [{ root: 'repo', path: '.codex/skills' }], writeSet: []
  }, null, 2));
  const sumsPath = join(f.root, 'tool/harness-adapters/SHA256SUMS');
  const sumsBefore = readFileSync(sumsPath);
  mkdirSync(join(f.root, 'config'), { recursive: true });
  writeFileSync(join(f.root, 'config', 'client-map.json'), JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['codex'],
    clients: [{ client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' }]
  }, null, 2));
  const base = {
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  };
  const detected = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  assert.equal(detected.workspaceMode, 'missing-platforms');
  assert.deepEqual(detected.missingPlatforms, ['codex']);

  const blocked = buildLocalBootstrapPlan(base);
  assert.equal(blocked.workspaceMode, 'missing-platforms');
  assert.equal(blocked.requiresResetMissing, true);
  assert.equal(blocked.resetMissingPlatforms, false);
  assert.equal(blocked.blockedReason, 'RESET_MISSING_REQUIRED');
  assert.equal(blocked.finalClientMap, null);
  const beforeBlocked = treeDigest(f.root);
  const blockedHome = treeDigest(f.home);
  assertCode(() => applyLocalBootstrapPlan(blocked, { confirmed: true, homeDir: f.home }), 'RESET_MISSING_REQUIRED');
  assertCode(() => applyLocalBootstrapPlan({ ...blocked, resetMissingPlatforms: true }, { confirmed: true, homeDir: f.home }),
    'PLAN_PAYLOAD_MISMATCH');
  assert.deepEqual(treeDigest(f.root), beforeBlocked);
  assert.deepEqual(treeDigest(f.home), blockedHome);

  const plan = buildLocalBootstrapPlan({ ...base, resetMissingPlatforms: true });
  assert.equal(plan.blockedReason, null);
  assert.equal(plan.resetMissingPlatforms, true);
  assert.equal(plan.resetMissingPlatformsOption, true);
  assert.deepEqual(plan.removeHostFiles, ['codex.json']);
  assert.deepEqual(plan.existingHostFiles, ['codex.json']);
  assert.equal(plan.impact.mode, 'reset');
  assert.deepEqual(plan.impact.removesHostFiles, ['codex.json']);
  assert.equal(plan.finalClientMap.platforms.join(','), 'local');

  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, resetMissingPlatforms: true });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.equal(result.writePerformed, true);
  assert.equal(result.rolledBack, false);
  for (const key of ['platform', 'clientMap', 'descriptors', 'reseal', 'skills', 'validate', 'bridge', 'smoke']) {
    assert.equal(result.steps[key].ok, true, key);
  }
  assert.deepEqual(result.steps.descriptors.removed, ['codex.json']);
  assert.equal(existsSync(join(hostsDir, 'codex.json')), false);
  assert.equal(existsSync(join(hostsDir, 'local.json')), true);
  assert.equal(existsSync(join(hostsDir, 'codebuddy.json')), true);
  assert.equal(existsSync(join(engineHostsDir, 'codex.json')), false);
  assert.equal(existsSync(join(engineHostsDir, 'local.json')), false);
  assert.equal(existsSync(join(engineHostsDir, 'codebuddy.json')), false);
  assert.equal(readFileSync(sumsPath).equals(sumsBefore), true);
  assert.equal(existsSync(join(f.root, 'codex')), false);
  const map = JSON.parse(readFileSync(join(f.root, 'config', 'client-map.json'), 'utf8'));
  assert.deepEqual(map, plan.finalClientMap);
  assert.deepEqual(map.platforms, ['local']);
  assert.match(result.backupDir, /^inbox\/backup\/bootstrap\/local-/);
  const backupAbs = join(f.root, ...result.backupDir.split('/'));
  const backupMeta = JSON.parse(readFileSync(join(backupAbs, 'backup.json'), 'utf8'));
  assert.equal(backupMeta.schema, 'ai-local-bootstrap-backup/v1');
  assert.ok(Object.keys(backupMeta.files).includes('config/client-map.json'));
  assert.ok(Object.keys(backupMeta.files).includes('hosts/codex.json'));
  assert.equal(readFileSync(join(backupAbs, 'config', 'client-map.json'), 'utf8'), JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['codex'],
    clients: [{ client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' }]
  }, null, 2));
  assert.equal(existsSync(join(backupAbs, 'hosts', 'codex.json')), true);
});

test('apply completes seven steps for local + codebuddy, retires old shadows and keeps activation unverified', (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy/skills/wf'] });
  const sumsPath = join(f.root, 'tool/harness-adapters/SHA256SUMS');
  const sumsBefore = readFileSync(sumsPath);
  writeFileSync(join(f.home, '.codebuddy', 'skills', 'wf', 'SKILL.md'), '# old shadow [client:codebuddy]\n');
  const base = {
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  };
  const detected = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  assert.equal(detected.blockingShadows.length, 1);
  assert.equal(detected.blockingShadows[0].displayPath, '~/.codebuddy/skills/wf');
  assert.equal(detected.blockingShadows[0].borrowedClient, null);

  const withoutRetire = buildLocalBootstrapPlan(base);
  assert.equal(withoutRetire.requiresRetireShadows, true);
  assert.equal(withoutRetire.retireBlockingShadows, false);
  const snapshotBeforeReject = treeDigest(f.root);
  assertCode(() => applyLocalBootstrapPlan(withoutRetire, { confirmed: true, homeDir: f.home }), 'SHADOWS_BLOCKING');
  assert.deepEqual(treeDigest(f.root), snapshotBeforeReject);

  const plan = buildLocalBootstrapPlan({ ...base, retireBlockingShadows: true });
  assert.equal(plan.retireBlockingShadows, true);
  assert.equal(plan.blockingShadows.length, 1);
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, retireBlockingShadows: true });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.equal(result.schema, 'ai-local-bootstrap-result/v1');
  assert.equal(result.kind, 'local-bootstrap');
  assert.equal(result.platformId, 'local');
  assert.equal(result.writePerformed, true);
  assert.equal(result.rolledBack, false);
  assert.equal(result.error, null);
  for (const key of ['platform', 'clientMap', 'descriptors', 'reseal', 'skills', 'validate', 'bridge', 'smoke']) {
    assert.equal(result.steps[key].ok, true, key);
  }
  assert.deepEqual(result.steps.bridge.shells.map((item) => [item.shellId, item.ok, item.status]), [
    ['local', true, 'in-sync'], ['codebuddy', true, 'in-sync']
  ]);
  assert.equal(result.steps.validate.rowCount, 3);
  assert.equal(result.steps.validate.sourceSha256, plan.baseHashes.adapterSourceSha256);
  assert.deepEqual(result.clientsClaimed, ['local', 'codebuddy']);
  assert.deepEqual(result.selectedClientIds, ['codebuddy']);
  assert.deepEqual(result.claimedDetails.map((item) => [item.client, item.platform, item.dispatch, item.targetPath]), [
    ['local', 'local', 'runnable', 'local/skills'],
    ['codebuddy', 'local', 'delegated', '.codebuddy/skills']
  ]);
  assert.equal(result.smokeSelect.accepted, true);
  assert.equal(result.smokeSelect.agent, 'data-analyst');
  assert.equal(result.smokeSelect.singleSource, true);
  assert.equal(result.retireBlockingShadows, true);
  assert.deepEqual(result.retiredShadows, ['~/.codebuddy/skills/wf']);

  // Activation cards must never claim verified.
  assert.equal(result.activationCards.length, 2);
  for (const card of result.activationCards) {
    assert.equal(card.verified, false, card.client);
    assert.equal(card.activationStatus, 'unverified', card.client);
    assert.match(card.command, /--end local/);
  }
  const localCard = result.activationCards.find((card) => card.client === 'local');
  const clientCard = result.activationCards.find((card) => card.client === 'codebuddy');
  assert.equal(localCard.dispatch, 'runnable');
  assert.equal(clientCard.dispatch, 'delegated');
  assert.match(clientCard.command, /--client codebuddy/);
  assert.match(clientCard.command, /\[client:codebuddy\]/);

  const map = JSON.parse(readFileSync(join(f.root, 'config', 'client-map.json'), 'utf8'));
  assert.deepEqual(map, plan.finalClientMap);
  assert.doesNotThrow(() => validateClientMap(map));
  const required = [
    'local/bridge.json', 'local/bridge/runner-config.json', 'local/bridge/capabilities.json',
    'local/runtime/runs', 'local/runtime/tmp', 'local/runtime/logs',
    'hosts/local.json', 'hosts/codebuddy.json',
    'local/skills/wf/SKILL.md', 'local/skills/wfa/SKILL.md', 'local/skills/wfat/SKILL.md',
    '.codebuddy/skills/wf/SKILL.md', '.codebuddy/skills/wfa/SKILL.md', '.codebuddy/skills/wfat/SKILL.md'
  ];
  for (const rel of required) assert.ok(existsSync(join(f.root, ...rel.split('/'))), rel);
  // S1A-HOSTS-01: the sealed engine package must stay byte-identical.
  assert.equal(result.steps.reseal.ok, true);
  assert.equal(result.steps.reseal.skipped, true);
  assert.equal(result.steps.reseal.sha256, sha256(sumsBefore));
  assert.equal(readFileSync(sumsPath).equals(sumsBefore), true);
  for (const name of ['local.json', 'codebuddy.json']) {
    assert.equal(existsSync(join(f.root, 'tool/harness-adapters/hosts', name)), false, name);
  }
  const bridge = JSON.parse(readFileSync(join(f.root, 'local/bridge.json'), 'utf8'));
  assert.equal(bridge.platform, 'local');
  assert.equal(bridge.displayName, 'Local Default');
  assert.equal(bridge.runner.enabled, true);
  assert.equal(bridge.runner.config, 'local/bridge/runner-config.json');
  const runnerConfig = JSON.parse(readFileSync(join(f.root, 'local/bridge/runner-config.json'), 'utf8'));
  assert.equal(runnerConfig.platform, 'local');
  assert.equal(runnerConfig.platformRoot, 'local');
  assert.equal(runnerConfig.runsRoot, 'local/runtime/runs');
  assert.equal(runnerConfig.runner, 'tool/wf-runner');
  const capabilities = JSON.parse(readFileSync(join(f.root, 'local/bridge/capabilities.json'), 'utf8'));
  assert.equal(capabilities.platform, 'local');
  assert.equal(capabilities.status, 'declared-unverified');
  assert.deepEqual(capabilities.checks, {});
  assert.ok(capabilities.declaredAbsent.includes('wsl-backend'));
  assert.ok(capabilities.declaredAbsent.includes('software-recipe-binding'));
  const localDescriptor = JSON.parse(readFileSync(join(f.root, 'hosts/local.json'), 'utf8'));
  assert.equal(localDescriptor.activation.status, 'unverified');
  const codebuddyDescriptor = JSON.parse(readFileSync(join(f.root, 'hosts/codebuddy.json'), 'utf8'));
  assert.deepEqual(localDescriptor.rollbackSlot, { root: 'repo', path: '.sunmao/backup/harness-shell-vault/local' });
  assert.deepEqual(codebuddyDescriptor.rollbackSlot, { root: 'repo', path: '.sunmao/backup/harness-shell-vault/codebuddy' });
  assert.equal(JSON.stringify(localDescriptor).includes('inbox/'), false);
  assert.equal(JSON.stringify(codebuddyDescriptor).includes('inbox/'), false);
  const skillText = readFileSync(join(f.root, '.codebuddy/skills/wf/SKILL.md'), 'utf8');
  assert.match(skillText, /client: codebuddy/);
  assert.match(skillText, /\[client:codebuddy\]/);
  assert.match(skillText, /--end local/);
  assert.match(skillText, /--client codebuddy/);
  const localSkillText = readFileSync(join(f.root, 'local/skills/wfa/SKILL.md'), 'utf8');
  assert.match(localSkillText, /client: local/);
  assert.match(localSkillText, /--end local/);

  // The retired shadow is gone; the backup directory is retained.
  assert.equal(existsSync(join(f.home, '.codebuddy/skills/wf')), false);
  assert.match(result.backupDir, /^inbox\/backup\/bootstrap\/local-/);
  assert.equal(existsSync(join(f.root, ...result.backupDir.split('/'), 'backup.json')), true);

  // External validator agrees that the two claimed shells are in-sync.
  const validated = spawnSync(PYTHON, ['-B', join(f.root, 'tool/harness-adapters/projector.py'), 'validate'], {
    cwd: f.root, encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1', AI_ROOT: f.root }, shell: false
  });
  assert.equal(validated.error, undefined);
  const doc = JSON.parse(validated.stdout);
  assert.ok(doc.descriptors, `validate failed: status=${validated.status} stderr=${validated.stderr} stdout=${String(validated.stdout).slice(0, 400)}`);
  assert.equal(Object.keys(doc.descriptors).filter((id) => id !== 'architecture-manager').sort().join(','), 'codebuddy,local');
  for (const shellId of ['local', 'codebuddy']) {
    const rows = doc.rows.filter((row) => row.shellId === shellId);
    assert.ok(rows.length > 0, shellId);
    assert.equal(rows.every((row) => row.present === true && row.status === 'in-sync'), true, shellId);
  }
});

test('F1: bootstrap materializes .sunmao rollback slots and leaks no inbox/ harness-shell-vault', (t) => {
  const f = fixture(t);
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  assert.deepEqual(plan.descriptors.local.rollbackSlot, { root: 'repo', path: '.sunmao/backup/harness-shell-vault/local' });
  assert.deepEqual(plan.descriptors.codebuddy.rollbackSlot, { root: 'repo', path: '.sunmao/backup/harness-shell-vault/codebuddy' });
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  for (const [shellId, expected] of [
    ['local', '.sunmao/backup/harness-shell-vault/local'],
    ['codebuddy', '.sunmao/backup/harness-shell-vault/codebuddy']
  ]) {
    const abs = join(f.root, 'hosts', `${shellId}.json`);
    const raw = readFileSync(abs, 'utf8');
    const descriptor = JSON.parse(raw);
    assert.deepEqual(descriptor.rollbackSlot, { root: 'repo', path: expected }, shellId);
    assert.equal(raw.includes('inbox/'), false, `${shellId} descriptor must not leak inbox/ rollbackSlot`);
  }
});

test('apply fails closed on unconfirmed, tampered or stale plans and rolls back every byte on late failure', (t) => {
  const f = fixture(t);
  const base = {
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  };
  const plan = buildLocalBootstrapPlan(base);
  const before = treeDigest(f.root);
  const beforeHome = treeDigest(f.home);
  const sumsBefore = readFileSync(join(f.root, 'tool', 'harness-adapters', 'SHA256SUMS'));

  assertCode(() => applyLocalBootstrapPlan(plan, { homeDir: f.home }), 'CONFIRMATION_REQUIRED');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: 'yes', homeDir: f.home }), 'CONFIRMATION_REQUIRED');
  assertCode(() => applyLocalBootstrapPlan(null, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan([], { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan({ ...plan, kind: 'other' }, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan({ ...plan, displayName: 'Evil' }, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan({ ...plan, selectedClientIds: ['codebuddy', 'cursor'] }, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  const { planSha256, ...unsigned } = plan;
  assertCode(() => applyLocalBootstrapPlan({ ...unsigned, displayName: 'Evil', planSha256 }, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: join(f.temp, 'other-home') }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, resetMissingPlatforms: true }), 'PLAN_PAYLOAD_MISMATCH');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, retireBlockingShadows: true }), 'PLAN_PAYLOAD_MISMATCH');
  assert.deepEqual(treeDigest(f.root), before);
  assert.deepEqual(treeDigest(f.home), beforeHome);

  // Base files changed after preview.
  mkdirSync(join(f.root, 'config'), { recursive: true });
  writeFileSync(join(f.root, 'config', 'client-map.json'), '{"schema":"ai-client-map/v1","platforms":["local"],"clients":[]}');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  rmSync(join(f.root, 'config'), { recursive: true, force: true });
  const rulesPath = join(f.root, 'tool', 'harness-adapters', 'source', 'entry-rules.md');
  const originalRules = readFileSync(rulesPath);
  writeFileSync(rulesPath, Buffer.concat([originalRules, Buffer.from('\nchanged after preview\n', 'utf8')]));
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home }), 'PLAN_PAYLOAD_MISMATCH');
  writeFileSync(rulesPath, originalRules);

  // Starter shell tampering fails closed.
  const starterCopy = join(f.temp, 'starter-copy');
  cpSync(STARTER, starterCopy, { recursive: true });
  writeFileSync(join(starterCopy, 'skills', 'wf', 'SKILL.md'), 'tampered\n');
  assertCode(() => verifyStarterShell(starterCopy), 'STARTER_SHELL_INVALID');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, starterShellRoot: starterCopy }), 'STARTER_SHELL_INVALID');
  assert.deepEqual(treeDigest(f.root), before);
  assert.deepEqual(treeDigest(f.home), beforeHome);

  // Late failure: the smoke select step cannot resolve the analyzer after preview.
  rmSync(join(f.root, 'agent', 'data-analyst'), { recursive: true, force: true });
  const beforeFailure = treeDigest(f.root);
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.writePerformed, false);
  assert.equal(result.error.code, 'SMOKE_SELECT_FAILED');
  assert.equal(result.steps.bridge.ok, true);
  assert.equal(result.steps.smoke.ok, false);
  assert.equal(result.steps.validate.ok, true);
  assert.deepEqual(result.activationCards, []);
  assert.equal(result.clientsClaimed.join(','), 'local,codebuddy');
  assert.ok(existsSync(join(f.root, ...result.backupDir.split('/'), 'backup.json')));
  assert.deepEqual(treeDigest(f.root, { exclude: ['inbox'] }),
    Object.fromEntries(Object.entries(beforeFailure).filter(([key]) => !key.startsWith('inbox'))));
  assert.equal(existsSync(join(f.root, 'config', 'client-map.json')), false);
  assert.equal(existsSync(join(f.root, 'local')), false);
  assert.deepEqual(readdirSync(join(f.root, 'tool', 'harness-adapters', 'hosts')), []);
  assert.equal(existsSync(join(f.root, 'hosts')), false);
  assert.equal(existsSync(join(f.root, '.codebuddy')), false);
  assert.equal(readFileSync(join(f.root, 'tool', 'harness-adapters', 'SHA256SUMS')).equals(sumsBefore), true);
  // Workspace-scoped receipts created during bridge apply are rolled back as well.
  for (const shellId of ['local', 'codebuddy']) {
    assert.equal(existsSync(join(f.root, '.sunmao', 'receipts', `${shellId}.json`)), false, shellId);
    assert.equal(existsSync(join(f.home, `.${shellId}`, 'harness-adapters', 'receipt.json')), false, shellId);
  }
  assert.deepEqual(treeDigest(f.home), beforeHome);
});

test('CLI bootstrap-detect and bootstrap-local dry-run write zero bytes; --apply completes the flow', (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy'] });
  const beforeWorkspace = treeDigest(f.root);
  const beforeHome = treeDigest(f.home);
  const run = (...args) => spawnSync(process.execPath, [CLI, ...args], {
    cwd: MANAGER_ROOT, encoding: 'utf8', env: f.env, shell: false
  });

  const detected = run('bootstrap-detect', '--root', f.root, '--json');
  assert.equal(detected.status, 0, detected.stderr);
  const report = JSON.parse(detected.stdout);
  assert.equal(report.schema, 'ai-local-bootstrap-detect/v1');
  assert.equal(report.workspaceMode, 'empty');
  assert.equal(report.clients.find((item) => item.id === 'codebuddy').detected, true);
  assert.deepEqual(treeDigest(f.root), beforeWorkspace);
  assert.deepEqual(treeDigest(f.home), beforeHome);

  const preview = run('bootstrap-local', '--root', f.root, '--platform', 'local', '--clients', 'codebuddy', '--json');
  assert.equal(preview.status, 0, preview.stderr);
  const plan = JSON.parse(preview.stdout);
  assert.equal(plan.kind, 'local-bootstrap');
  assert.equal(plan.writePerformed, false);
  assert.deepEqual(plan.selectedClientIds, ['codebuddy']);
  assert.equal(plan.pythonExecutable, PYTHON);
  assert.deepEqual(treeDigest(f.root), beforeWorkspace);
  assert.deepEqual(treeDigest(f.home), beforeHome);

  const applied = run('bootstrap-local', '--root', f.root, '--platform', 'local', '--clients', 'codebuddy',
    '--apply', '--json');
  assert.equal(applied.status, 0, applied.stderr || applied.stdout);
  const result = JSON.parse(applied.stdout);
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.deepEqual(result.clientsClaimed, ['local', 'codebuddy']);
  assert.equal(existsSync(join(f.root, 'local', 'bridge.json')), true);
  assert.equal(existsSync(join(f.root, '.codebuddy', 'skills', 'wf', 'SKILL.md')), true);
  assert.equal(JSON.parse(readFileSync(join(f.root, 'config', 'client-map.json'), 'utf8')).platforms.join(','), 'local');
});

test('QA-BOOT-01: home shadows are backed up byte-exact before retire-shadows deletes them', (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy/skills/wf'] });
  const marker = `QA-BOOT-01 marker ${Date.now()} bytes`;
  writeFileSync(join(f.home, '.codebuddy', 'skills', 'wf', 'SKILL.md'), marker);
  writeFileSync(join(f.home, '.codebuddy', 'skills', 'wf', 'nested.txt'), 'nested-bytes');
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy'], retireBlockingShadows: true
  });
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, retireBlockingShadows: true });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.equal(existsSync(join(f.home, '.codebuddy', 'skills', 'wf')), false);
  assert.ok(Array.isArray(result.backedUpShadows));
  const entry = result.backedUpShadows.find((item) => item.path === '.codebuddy/skills/wf');
  assert.ok(entry, JSON.stringify(result.backedUpShadows));
  assert.equal(entry.source, '~/.codebuddy/skills/wf');
  assert.equal(entry.backupPath, 'home-shadows/user-home/.codebuddy/skills/wf');
  const backupAbs = join(f.root, ...result.backupDir.split('/'));
  const skillBackup = join(backupAbs, 'home-shadows', 'user-home', '.codebuddy', 'skills', 'wf', 'SKILL.md');
  assert.equal(readFileSync(skillBackup, 'utf8'), marker);
  assert.equal(readFileSync(join(backupAbs, 'home-shadows', 'user-home', '.codebuddy', 'skills', 'wf', 'nested.txt'), 'utf8'), 'nested-bytes');
  const meta = JSON.parse(readFileSync(join(backupAbs, 'backup.json'), 'utf8'));
  assert.ok(Array.isArray(meta.homeShadows));
  const metaEntry = meta.homeShadows.find((item) => item.path === '.codebuddy/skills/wf');
  assert.ok(metaEntry);
  const fileRow = metaEntry.files.find((file) => file.rel === 'SKILL.md');
  assert.ok(fileRow);
  assert.equal(fileRow.sha256, sha256(Buffer.from(marker, 'utf8')));
  assert.equal(fileRow.backupPath, 'home-shadows/user-home/.codebuddy/skills/wf/SKILL.md');
  assert.equal(readFileSync(join(backupAbs, ...fileRow.backupPath.split('/')), 'utf8'), marker);
});

function authorDescriptor(id) {
  const hosts = join(WORKSPACE_ROOT, 'tool', 'harness-adapters', 'hosts', `${id}.json`);
  const presets = join(WORKSPACE_ROOT, 'tool', 'harness-adapters', 'presets', `${id}.json`);
  return readFileSync(existsSync(hosts) ? hosts : presets);
}

function codexJunctionFixture(t) {
  const f = fixture(t);
  mkdirSync(join(f.root, 'codex', 'bridge'), { recursive: true });
  writeFileSync(join(f.root, 'codex', 'bridge.json'), '{"platform":"codex"}\n');
  writeFileSync(join(f.root, 'codex', 'bridge', 'runner-config.json'), '{}\n');
  mkdirSync(join(f.root, 'config'), { recursive: true });
  writeFileSync(join(f.root, 'config', 'client-map.json'), JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['codex'],
    clients: [
      { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' }
    ]
  }, null, 2));
  mkdirSync(join(f.root, 'hosts'), { recursive: true });
  writeFileSync(join(f.root, 'hosts', 'codex.json'), authorDescriptor('codex'));

  const foreignHome = join(f.temp, 'foreign-codex-home');
  mkdirSync(join(foreignHome, 'harness-adapters'), { recursive: true });
  writeFileSync(join(foreignHome, 'harness-adapters', 'receipt.json'), '{"foreign":"do-not-touch"}\n');
  mkdirSync(join(foreignHome, 'skills', 'wf'), { recursive: true });
  writeFileSync(join(foreignHome, 'skills', 'wf', 'SKILL.md'), 'foreign-skill-marker');
  try {
    symlinkSync(foreignHome, join(f.home, '.codex'), 'junction');
  } catch (error) {
    t.skip(`junction unavailable: ${error.message}`);
    return null;
  }
  return { ...f, foreignHome, foreignBefore: treeDigest(foreignHome) };
}

test('codex foreign home junction: ready workspace bootstrap local+codebuddy passes and never touches junction target', (t) => {
  const f = codexJunctionFixture(t);
  if (!f) return;
  for (const name of ['wf', 'wfa', 'wfat']) {
    mkdirSync(join(f.home, '.codebuddy', 'skills', name), { recursive: true });
    writeFileSync(join(f.home, '.codebuddy', 'skills', name, 'SKILL.md'), `borrowed-${name}-marker`);
  }
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy'], retireBlockingShadows: true
  });
  assert.equal(plan.workspaceMode, 'ready');
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home, retireBlockingShadows: true });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.equal(result.steps.validate.ok, true);
  assert.equal(result.steps.bridge.ok, true);
  assert.equal(result.steps.smoke.ok, true);
  assert.ok(result.pendingSiblingShells.includes('codex'), JSON.stringify(result.pendingSiblingShells));
  assert.equal(existsSync(join(f.root, '.codebuddy', 'skills', 'wf', 'SKILL.md')), true);
  assert.deepEqual(treeDigest(f.foreignHome), f.foreignBefore);
  assert.equal(lstatSync(join(f.home, '.codex')).isSymbolicLink(), true);
});

test('codex foreign home junction: late bootstrap failure rollback never restores/deletes through junction', (t) => {
  const f = codexJunctionFixture(t);
  if (!f) return;
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  assert.equal(plan.workspaceMode, 'ready');
  rmSync(join(f.root, 'agent', 'data-analyst'), { recursive: true, force: true });
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.steps.bridge.ok, true);
  assert.equal(result.steps.smoke.ok, false);
  assert.deepEqual(treeDigest(f.foreignHome), f.foreignBefore);
  assert.equal(lstatSync(join(f.home, '.codex')).isSymbolicLink(), true);
});

test('QA-BOOT-02: workspace-root junction escapes are rejected without writing outside', (t) => {
  const f = fixture(t);
  const outside = join(f.temp, 'outside-config');
  mkdirSync(outside, { recursive: true });
  try {
    symlinkSync(outside, join(f.root, 'config'), process.platform === 'win32' ? 'junction' : 'dir');
  } catch (error) {
    t.skip(`junction/symlink unavailable: ${error.message}`);
    return;
  }
  assert.equal(lstatSync(join(f.root, 'config')).isSymbolicLink(), true);
  const base = {
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  };
  assertCode(() => buildLocalBootstrapPlan(base), 'WORKSPACE_PATH_UNSAFE');
  assert.deepEqual(treeDigest(outside), {});

  const g = fixture(t);
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: g.root, homeDir: g.home, env: g.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  const outsideApply = join(g.temp, 'outside-apply');
  mkdirSync(outsideApply, { recursive: true });
  symlinkSync(outsideApply, join(g.root, 'config'), process.platform === 'win32' ? 'junction' : 'dir');
  assertCode(() => applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: g.home }), 'WORKSPACE_PATH_UNSAFE');
  assert.deepEqual(treeDigest(outsideApply), {});
  assert.equal(existsSync(join(outsideApply, 'client-map.json')), false);
});

test('QA-BOOT-03: apply rejects forged self-hashed plans with reserved client IDs before any write', (t) => {
  const f = fixture(t);
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  const forged = JSON.parse(JSON.stringify(plan));
  delete forged.planSha256;
  forged.selectedClientIds = ['tool'];
  forged.planSha256 = sha256(stableStringify(forged));
  const before = treeDigest(f.root);
  const beforeHome = treeDigest(f.home);
  assertCode(() => applyLocalBootstrapPlan(forged, { confirmed: true, homeDir: f.home }), 'INVALID_CLIENT_ID');
  assert.deepEqual(treeDigest(f.root), before);
  assert.deepEqual(treeDigest(f.home), beforeHome);
  assert.equal(existsSync(join(f.root, 'tool', 'skills')), false);
  assert.equal(existsSync(join(f.root, 'tool', 'harness-adapters', 'hosts', 'tool.json')), false);
  assert.equal(existsSync(join(f.root, 'hosts', 'tool.json')), false);
});

test('QA-BOOT-05: CLI --home routes detect/preview/apply to fake home and leaves USERPROFILE untouched', (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy'] });
  const otherHome = join(f.temp, 'real-profile');
  mkdirSync(otherHome, { recursive: true });
  const env = { ...f.env, HOME: otherHome, USERPROFILE: otherHome };
  const run = (...args) => spawnSync(process.execPath, [CLI, ...args], {
    cwd: MANAGER_ROOT, encoding: 'utf8', env, shell: false
  });
  const detected = run('bootstrap-detect', '--root', f.root, '--home', f.home, '--json');
  assert.equal(detected.status, 0, detected.stderr);
  const report = JSON.parse(detected.stdout);
  assert.equal(report.clients.find((item) => item.id === 'codebuddy').detected, true);
  assert.equal(report.clients.find((item) => item.id === 'codex').detected, false);
  assert.deepEqual(treeDigest(otherHome), {});

  const preview = run('bootstrap-local', '--root', f.root, '--home', f.home, '--platform', 'local', '--clients', 'codebuddy', '--json');
  assert.equal(preview.status, 0, preview.stderr);
  const plan = JSON.parse(preview.stdout);
  assert.equal(plan.homeDirSha256, sha256(resolve(f.home).toLowerCase()));
  assert.deepEqual(treeDigest(otherHome), {});

  const applied = run('bootstrap-local', '--root', f.root, '--home', f.home, '--platform', 'local', '--clients', 'codebuddy', '--apply', '--json');
  assert.equal(applied.status, 0, applied.stderr || applied.stdout);
  const result = JSON.parse(applied.stdout);
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.equal(existsSync(join(f.root, '.sunmao', 'receipts', 'local.json')), true);
  assert.equal(existsSync(join(f.root, '.sunmao', 'receipts', 'codebuddy.json')), true);
  assert.deepEqual(treeDigest(otherHome), {});
  assert.equal(JSON.stringify(result).includes(f.home), false, 'result must not leak absolute home path');
});

test('QA-BOOT-08: subprocess error messages redact absolute home/root paths', (t) => {
  const f = fixture(t);
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  const kernelPath = join(f.root, 'tool', 'wf-kernel', 'kernel.py');
  const kernelRealPath = join(f.root, 'tool', 'wf-kernel', 'kernel_guard_real.py');
  const original = readFileSync(kernelPath);
  writeFileSync(kernelRealPath, original);
  const payload = Buffer.from(JSON.stringify({
    accepted: false,
    error: { code: 'QA_BOOT_08', message: `failed under ${f.home} inside ${f.root}` }
  }), 'utf8').toString('base64');
  writeFileSync(kernelPath, [
    'import base64, os, subprocess, sys',
    'args = sys.argv[1:]',
    'real = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kernel_guard_real.py")',
    'if args and args[0] == "guard":',
    '    sys.exit(subprocess.call([sys.executable, "-B", real] + args))',
    `print(base64.b64decode(${JSON.stringify(payload)}).decode("utf-8"))`,
    ''
  ].join('\n'));
  let result;
  try {
    result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home });
  } finally {
    writeFileSync(kernelPath, original);
    rmSync(kernelRealPath, { force: true });
  }
  assert.equal(result.ok, false);
  assert.equal(result.error.code, 'SMOKE_SELECT_FAILED');
  assert.equal(result.error.message.includes(f.home), false, result.error.message);
  assert.equal(result.error.message.includes(f.root), false, result.error.message);
  assert.equal(result.steps.smoke.error.message.includes(f.home), false, result.steps.smoke.error.message);
  assert.equal(result.steps.smoke.error.message.includes(f.root), false, result.steps.smoke.error.message);
  assert.match(result.error.message, /~/);
});

test('WindowsApps Store python aliases are rejected and a real PATH Python is selected', { skip: process.platform !== 'win32' }, (t) => {
  const f = fixture(t, { homeDirs: ['.codebuddy'] });
  const windowsApps = join(f.temp, 'fake-bin', 'Microsoft', 'WindowsApps');
  mkdirSync(windowsApps, { recursive: true });
  const fakeAlias = join(windowsApps, 'python.exe');
  writeFileSync(fakeAlias, '');
  writeFileSync(join(windowsApps, 'python3.exe'), '');
  const realDir = dirname(PYTHON);
  const env = {
    ...f.env,
    PATH: [windowsApps, realDir].join(pathDelimiter),
    PYTHON: fakeAlias
  };
  const doc = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env });
  assert.equal(doc.python.found, true, JSON.stringify(doc.python));
  assert.equal(doc.python.executable.toLowerCase(), PYTHON.toLowerCase());
  assert.equal(/microsoft[\\/]windowsapps/i.test(doc.python.executable), false);
  for (const candidate of doc.python.candidates) {
    assert.equal(/microsoft[\\/]windowsapps/i.test(candidate.executable), false, candidate.executable);
  }
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env,
    pythonExecutable: doc.python.executable, selectedClients: ['codebuddy']
  });
  assert.equal(plan.pythonExecutable.toLowerCase(), PYTHON.toLowerCase());
});

function readyWorkspaceFixture(t, { tamperWorkbuddy = false } = {}) {
  const f = fixture(t, { homeDirs: ['.codebuddy'] });
  const hostsDir = join(f.root, 'hosts');
  mkdirSync(hostsDir, { recursive: true });
  for (const id of ['workbuddy', 'codebuddy', 'codex', 'antigravity']) {
    writeFileSync(join(hostsDir, `${id}.json`), authorDescriptor(id));
  }
  mkdirSync(join(f.root, 'config'), { recursive: true });
  writeFileSync(join(f.root, 'config', 'client-map.json'), JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['workbuddy', 'codex'],
    clients: [
      { client: 'workbuddy', platform: 'workbuddy', dispatch: 'runnable', status: 'active', displayName: 'WorkBuddy' },
      { client: 'codebuddy', platform: 'workbuddy', dispatch: 'delegated', status: 'active', displayName: 'CodeBuddy' },
      { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' },
      { client: 'antigravity', platform: 'codex', dispatch: 'delegated', status: 'active', displayName: 'Antigravity' }
    ]
  }, null, 2));
  for (const platformId of ['workbuddy', 'codex']) {
    mkdirSync(join(f.root, platformId, 'bridge'), { recursive: true });
    writeFileSync(join(f.root, platformId, 'bridge.json'), JSON.stringify({
      schema: 'ai-platform-bridge/v1.1',
      platform: platformId,
      runtimeRoot: `${platformId}/runtime`,
      runner: { enabled: true, config: `${platformId}/bridge/runner-config.json` }
    }, null, 2));
    writeFileSync(join(f.root, platformId, 'bridge', 'runner-config.json'), JSON.stringify({
      platform: platformId,
      platformRoot: platformId,
      runner: 'tool/wf-runner',
      contracts: 'tool/runtime-contracts',
      scannerRelease: 'tool/repo-lint',
      runsRoot: `${platformId}/runtime/runs`
    }, null, 2));
  }
  if (tamperWorkbuddy) {
    mkdirSync(join(f.root, '.workbuddy', 'skills', 'wf'), { recursive: true });
    writeFileSync(join(f.root, '.workbuddy', 'skills', 'wf', 'SKILL.md'), 'local sibling tamper\n');
  }
  return f;
}

test('workspaceMode=ready claims codebuddy while sibling repo shells stay absent (pendingSiblingShells)', (t) => {
  const f = readyWorkspaceFixture(t);
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  assert.equal(plan.workspaceMode, 'ready');
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home });
  assert.equal(result.ok, true, JSON.stringify(result.error));
  assert.equal(result.writePerformed, true);
  assert.equal(result.rolledBack, false);
  assert.equal(result.steps.validate.ok, true);
  for (const sibling of ['antigravity', 'codex', 'workbuddy']) {
    assert.ok(result.pendingSiblingShells.includes(sibling), `expected pending sibling ${sibling}: ${JSON.stringify(result.pendingSiblingShells)}`);
    assert.equal(result.steps.validate.pendingSiblingShells.includes(sibling), true, sibling);
  }
  assert.equal(result.pendingSiblingShells.includes('local'), false);
  assert.equal(result.pendingSiblingShells.includes('codebuddy'), false);
  assert.equal(existsSync(join(f.root, '.codebuddy', 'skills', 'wf', 'SKILL.md')), true);
  assert.equal(existsSync(join(f.root, '.workbuddy')), false);
  const bridgeSteps = result.steps.bridge.shells.map((item) => [item.shellId, item.ok]);
  assert.deepEqual(bridgeSteps, [['local', true], ['codebuddy', true]]);
  const map = JSON.parse(readFileSync(join(f.root, 'config', 'client-map.json'), 'utf8'));
  assert.ok(map.clients.some((row) => row.client === 'local' && row.platform === 'local'));
  assert.ok(map.clients.some((row) => row.client === 'codebuddy' && row.platform === 'local'));
});

test('workspaceMode=ready still fails closed and rolls back when a sibling shell is local-tamper', (t) => {
  const f = readyWorkspaceFixture(t, { tamperWorkbuddy: true });
  const beforeMap = readFileSync(join(f.root, 'config', 'client-map.json'));
  const beforeSums = readFileSync(join(f.root, 'tool', 'harness-adapters', 'SHA256SUMS'));
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  assert.equal(plan.workspaceMode, 'ready');
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: f.home });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.writePerformed, false);
  assert.equal(result.error.code, 'BOOTSTRAP_VALIDATE_FAILED');
  assert.match(result.error.message, /local-tamper/);
  assert.equal(result.steps.validate.ok, false);
  assert.equal(result.steps.smoke.ok, false);
  assert.equal(existsSync(join(f.root, '.codebuddy', 'skills', 'wf', 'SKILL.md')), false);
  assert.equal(existsSync(join(f.root, 'local')), false);
  assert.equal(readFileSync(join(f.root, 'config', 'client-map.json')).equals(beforeMap), true);
  assert.equal(readFileSync(join(f.root, 'tool', 'harness-adapters', 'SHA256SUMS')).equals(beforeSums), true);
  assert.equal(readFileSync(join(f.root, '.workbuddy', 'skills', 'wf', 'SKILL.md'), 'utf8'), 'local sibling tamper\n');
});

test('S1A-HOSTS-01: merged workspace hosts are visible to detect/plan/apply including client-onboarding descriptors', (t) => {
  const f = fixture(t);
  const sumsPath = join(f.root, 'tool', 'harness-adapters', 'SHA256SUMS');
  const engineHostsDir = join(f.root, 'tool', 'harness-adapters', 'hosts');
  const sumsBefore = readFileSync(sumsPath);

  const firstPlan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  const first = applyLocalBootstrapPlan(firstPlan, { confirmed: true, homeDir: f.home });
  assert.equal(first.ok, true, JSON.stringify(first.error));
  assert.equal(readFileSync(sumsPath).equals(sumsBefore), true);
  assert.deepEqual(readdirSync(engineHostsDir), []);
  assert.equal(existsSync(join(f.root, 'hosts', 'local.json')), true);
  assert.equal(existsSync(join(f.root, 'hosts', 'codebuddy.json')), true);

  // client-onboarding.mjs writes its descriptor to <workspace>/hosts/ as well.
  const onboardingPlan = buildNewClientOnboardingPlan({
    workspaceRoot: f.root, clientId: 'antigravity', displayName: 'Antigravity', platform: 'local',
    targetRoot: 'repo', targetPath: '.agents/skills', shadowPaths: [], homeDir: f.home
  });
  assert.deepEqual(onboardingPlan.filesToWrite.map((item) => item.path), [
    'config/client-map.json',
    'hosts/antigravity.json',
    '.agents/skills/wf/SKILL.md',
    '.agents/skills/wfa/SKILL.md',
    '.agents/skills/wfat/SKILL.md'
  ]);
  const onboarded = applyNewClientOnboardingPlan(onboardingPlan, { homeDir: f.home, confirmed: true });
  assert.equal(onboarded.ok, true, JSON.stringify(onboarded.error || onboarded));
  assert.equal(existsSync(join(f.root, 'hosts', 'antigravity.json')), true);
  assert.equal(readFileSync(sumsPath).equals(sumsBefore), true);
  assert.deepEqual(readdirSync(engineHostsDir), []);

  const detected = detectLocalBootstrapState({ workspaceRoot: f.root, homeDir: f.home, env: f.env });
  assert.equal(detected.workspaceMode, 'ready');
  assert.deepEqual(detected.usablePlatforms, ['local']);

  const mergedPlan = buildLocalBootstrapPlan({
    workspaceRoot: f.root, homeDir: f.home, env: f.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  assert.equal(mergedPlan.workspaceMode, 'ready');
  assert.deepEqual(mergedPlan.existingHostFiles, ['antigravity.json', 'codebuddy.json', 'local.json']);
  assert.deepEqual(mergedPlan.removeHostFiles, []);
  assert.equal(mergedPlan.filesToWrite.includes('tool/harness-adapters/SHA256SUMS'), false);

  const mergedResult = applyLocalBootstrapPlan(mergedPlan, { confirmed: true, homeDir: f.home });
  assert.equal(mergedResult.ok, true, JSON.stringify(mergedResult.error));
  assert.equal(existsSync(join(f.root, 'hosts', 'antigravity.json')), true);
  assert.equal(existsSync(join(engineHostsDir, 'antigravity.json')), false);
  assert.equal(readFileSync(sumsPath).equals(sumsBefore), true);
  assert.equal(mergedResult.steps.reseal.skipped, true);
  assert.equal(mergedResult.steps.reseal.sha256, sha256(sumsBefore));
});

test('S1A-HOSTS-01: workspace hosts/ symlink escape is rejected and rollback removes created hosts/', (t) => {
  const f = fixture(t);
  const outside = join(f.temp, 'outside-hosts');
  mkdirSync(outside, { recursive: true });
  let linked = false;
  try {
    symlinkSync(outside, join(f.root, 'hosts'), process.platform === 'win32' ? 'junction' : 'dir');
    linked = true;
  } catch {
    // Junction/symlink privilege unavailable; rollback assertion below still runs.
  }
  if (linked) {
    const base = {
      workspaceRoot: f.root, homeDir: f.home, env: f.env,
      pythonExecutable: PYTHON, selectedClients: ['codebuddy']
    };
    assertCode(() => buildLocalBootstrapPlan(base), 'WORKSPACE_PATH_UNSAFE');
    assert.deepEqual(treeDigest(outside), {});
    rmSync(join(f.root, 'hosts'), { recursive: true, force: true });
  }

  const g = fixture(t);
  const sumsPath = join(g.root, 'tool', 'harness-adapters', 'SHA256SUMS');
  const sumsBefore = readFileSync(sumsPath);
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: g.root, homeDir: g.home, env: g.env,
    pythonExecutable: PYTHON, selectedClients: ['codebuddy']
  });
  rmSync(join(g.root, 'agent', 'data-analyst'), { recursive: true, force: true });
  const result = applyLocalBootstrapPlan(plan, { confirmed: true, homeDir: g.home });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.error.code, 'SMOKE_SELECT_FAILED');
  assert.equal(existsSync(join(g.root, 'hosts')), false);
  assert.deepEqual(readdirSync(join(g.root, 'tool', 'harness-adapters', 'hosts')), []);
  assert.equal(readFileSync(sumsPath).equals(sumsBefore), true);
});
