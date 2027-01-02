import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  chmodSync, cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync,
  statSync, symlinkSync, writeFileSync
} from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import {
  CLIENT_ONBOARDING_PRESETS,
  detectClientOnboarding,
  buildNewClientOnboardingPlan,
  applyNewClientOnboardingPlan
} from '../src/domains/platforms/client-onboarding.mjs';
import { loadClientMap } from '../src/core/client-map.mjs';

const MANAGER_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const WORKSPACE_SOURCE = resolve(MANAGER_ROOT, '..');
const CLI = join(MANAGER_ROOT, 'src', 'cli.mjs');

// Self-contained six-platform fixture map so onboarding tests do not depend on
// whether the checkout is the private governance tree or the local-only public
// starter. Author descriptors come from hosts/ in governance and presets/ in
// the exported starter.
const FIXTURE_PLATFORMS = ['codex', 'dsh', 'workbuddy', 'zcode', 'qoder', 'doubao'];
const FIXTURE_CLIENTS = [
  { client: 'workbuddy', platform: 'workbuddy', dispatch: 'runnable', status: 'active', displayName: 'WorkBuddy' },
  { client: 'codebuddy', platform: 'workbuddy', dispatch: 'delegated', status: 'active', displayName: 'CodeBuddy' },
  { client: 'doubao', platform: 'doubao', dispatch: 'cli', status: 'active', displayName: '豆包' },
  { client: 'trae', platform: 'doubao', dispatch: 'delegated', status: 'active', displayName: 'Trae' },
  { client: 'qoder', platform: 'qoder', dispatch: 'runnable', status: 'active', displayName: 'Qoder' },
  { client: 'qoder-cn', platform: 'qoder', dispatch: 'delegated', status: 'active', displayName: 'Qoder CN' },
  { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' },
  { client: 'zcode', platform: 'zcode', dispatch: 'runnable', status: 'active', displayName: 'ZCode' },
  { client: 'dsh', platform: 'dsh', dispatch: 'runnable', status: 'unverified', displayName: 'DSH' },
  { client: 'antigravity', platform: 'codex', dispatch: 'delegated', status: 'active', displayName: 'Antigravity' }
];
const FIXTURE_AUTHOR_SHELLS = [
  'workbuddy', 'codebuddy', 'trae', 'qoder', 'qoder-cn', 'codex', 'zcode', 'antigravity'
];

function authorDescriptor(shellId) {
  const root = join(WORKSPACE_SOURCE, 'tool', 'harness-adapters');
  const hosts = join(root, 'hosts', `${shellId}.json`);
  const presets = join(root, 'presets', `${shellId}.json`);
  return readFileSync(existsSync(hosts) ? hosts : presets);
}

function sha256(data) {
  return createHash('sha256').update(data).digest('hex');
}

function save(path, data) {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, data);
}

function snapshot(root) {
  const out = {};
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const abs = join(dir, entry.name);
      if (entry.isDirectory()) walk(abs);
      else if (entry.isFile()) out[abs.slice(root.length + 1)] = sha256(readFileSync(abs));
    }
  };
  if (existsSync(root)) walk(root);
  return out;
}

function resealFixtureAdapter(adapterDir) {
  const sumsPath = join(adapterDir, 'SHA256SUMS');
  const entries = [];
  const walk = (dir) => {
    for (const item of readdirSync(dir, { withFileTypes: true })) {
      const abs = join(dir, item.name);
      if (item.isDirectory()) {
        if (item.name === '__pycache__' || item.name === '.pytest_cache') continue;
        walk(abs);
      } else if (item.isFile() && abs !== sumsPath) {
        const rel = abs.slice(adapterDir.length + 1).replace(/\\/g, '/');
        const digest = createHash('sha256').update(readFileSync(abs)).digest('hex');
        entries.push({ rel, digest });
      }
    }
  };
  walk(adapterDir);
  entries.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  writeFileSync(sumsPath, `${entries.map((e) => `${e.digest}  ${e.rel}`).join('\n')}\n`);
}

function seedGovernanceFixtureAdapter(workspace, { includeAntigravity = false } = {}) {
  const adapterDir = join(workspace, 'tool', 'harness-adapters');
  const hostsDir = join(adapterDir, 'hosts');
  rmSync(hostsDir, { recursive: true, force: true });
  mkdirSync(hostsDir, { recursive: true });
  for (const shellId of FIXTURE_AUTHOR_SHELLS) {
    if (!includeAntigravity && shellId === 'antigravity') continue;
    writeFileSync(join(hostsDir, `${shellId}.json`), authorDescriptor(shellId));
  }
  save(join(workspace, 'config', 'client-map.json'), `${JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: FIXTURE_PLATFORMS,
    clients: FIXTURE_CLIENTS.filter((row) => includeAntigravity || row.client !== 'antigravity')
  }, null, 2)}\n`);
  resealFixtureAdapter(adapterDir);
}

function createFixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'client-onboarding-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const workspace = join(root, 'ws');
  const home = join(root, 'home');
  mkdirSync(workspace, { recursive: true });
  mkdirSync(home, { recursive: true });
  const filter = (src) => !src.includes('__pycache__') && !src.includes('.pytest_cache');
  for (const rel of ['tool/harness-adapters', 'tool/environment-bridge', 'tool/environment-renderer', 'tool/wf-kernel', 'config']) {
    cpSync(join(WORKSPACE_SOURCE, rel), join(workspace, rel), { recursive: true, filter });
  }
  // Keep the fixture hermetic even after the live workspace has onboarded antigravity.
  seedGovernanceFixtureAdapter(workspace);
  for (const rel of ['agent', 'software']) mkdirSync(join(workspace, rel), { recursive: true });
  cpSync(join(WORKSPACE_SOURCE, 'AGENTS.md'), join(workspace, 'AGENTS.md'));
  return { root, workspace, home };
}

function bridgeEnv(workspace, home) {
  return {
    ...process.env,
    AI_ROOT: workspace,
    PYTHONUTF8: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    HOME: home,
    USERPROFILE: home
  };
}

function runBridge(workspace, home, args, input) {
  const result = spawnSync('python', ['-B', join(workspace, 'tool', 'environment-bridge', 'bridge.py'), ...args], {
    cwd: workspace,
    env: bridgeEnv(workspace, home),
    encoding: 'utf8',
    timeout: 120000,
    maxBuffer: 16 * 1024 * 1024,
    windowsHide: true,
    shell: false,
    ...(input !== undefined ? { input } : {})
  });
  assert.ifError(result.error);
  const envelope = JSON.parse(String(result.stdout || '').trim());
  return { status: result.status, envelope };
}

function installShell(workspace, home, shellId) {
  const check = runBridge(workspace, home, ['upgrade-check', '--shell', shellId]);
  assert.equal(check.envelope.ok, true, JSON.stringify(check.envelope));
  const plan = check.envelope.machine;
  const args = ['upgrade-apply', '--shell', shellId, '--source', plan.to.sourceSha256, '--renderer', plan.to.rendererSha256];
  const applied = runBridge(workspace, home, args, JSON.stringify(check.envelope));
  assert.equal(applied.envelope.ok, true, JSON.stringify(applied.envelope));
  assert.equal(applied.envelope.machine.ok, true);
  return applied.envelope;
}

function assertCode(fn, code) {
  assert.throws(fn, (error) => {
    assert.equal(error.code, code, `expected ${code}, got ${error.code}: ${error.message}`);
    return true;
  });
}

function preset(key) {
  return CLIENT_ONBOARDING_PRESETS.find((item) => item.key === key);
}

function antigravityOptions(workspace, home, extra = {}) {
  const p = preset('antigravity');
  return {
    workspaceRoot: workspace,
    clientId: 'antigravity',
    displayName: 'Antigravity',
    platform: 'codex',
    targetRoot: p.target.root,
    targetPath: p.target.path,
    shadowPaths: p.shadowPaths.map((item) => ({ ...item })),
    homeDir: home,
    ...extra
  };
}

test('presets and detectClientOnboarding inspect borrowed shadows without leaking home paths', (t) => {
  const { workspace, home } = createFixture(t);
  assert.deepEqual(CLIENT_ONBOARDING_PRESETS.map((item) => item.key),
    ['codebuddy', 'antigravity', 'claude-code', 'cursor', 'windsurf', 'cline', 'custom']);
  assert.deepEqual({ ...preset('codebuddy').target }, { root: 'repo', path: '.codebuddy/skills' });
  assert.equal(preset('codebuddy').displayName, 'CodeBuddy');
  assert.equal(preset('codebuddy').reloadHint, '新开 CodeBuddy 会话并确认命中工作区 .codebuddy/skills');
  assert.deepEqual(preset('codebuddy').shadowPaths.map((item) => `${item.root}:${item.path}`),
    ['user-home:.codebuddy/skills/wf', 'user-home:.codebuddy/skills/wfa', 'user-home:.codebuddy/skills/wfat']);
  assert.deepEqual({ ...preset('antigravity').target }, { root: 'repo', path: '.agents/skills' });
  assert.equal(preset('antigravity').displayName, 'Antigravity');
  assert.equal(preset('antigravity').reloadHint, '新开 Antigravity 会话并确认命中工作区 .agents/skills');
  assert.deepEqual(preset('antigravity').shadowPaths.map((item) => item.path),
    ['.gemini/config/skills/wf', '.gemini/config/skills/wfa', '.gemini/config/skills/wfat']);
  assert.deepEqual({ ...preset('claude-code').target }, { root: 'repo', path: '.claude/skills' });
  assert.deepEqual(preset('claude-code').shadowPaths.map((item) => item.path),
    ['.claude/commands/wf.md', '.claude/commands/wfa.md', '.claude/commands/wfat.md']);
  for (const key of ['cursor', 'windsurf', 'cline']) {
    assert.deepEqual({ ...preset(key).target }, { root: 'repo', path: `.${key}/skills` });
  }
  assert.equal(preset('custom').target.path, '');

  const p = preset('antigravity');
  for (const entry of ['wf', 'wfa', 'wfat']) {
    save(join(home, '.gemini/config/skills', entry, 'SKILL.md'),
      `---\nname: ${entry}\n---\n来源标记：\`[client:codex]\`\n`);
  }
  const detected = detectClientOnboarding(antigravityOptions(workspace, home));
  assert.equal(detected.schema, 'ai-client-onboarding-detect/v1');
  assert.deepEqual(detected.presets.map((item) => item.key), CLIENT_ONBOARDING_PRESETS.map((item) => item.key));
  assert.deepEqual(detected.platforms, ['codex', 'workbuddy', 'zcode', 'qoder', 'doubao']);
  assert.ok(detected.existingClients.includes('codex'));
  assert.equal(detected.clientExists, false);
  assert.equal(detected.targetStatus, 'absent');
  assert.equal(detected.existingShellCount, 7);
  assert.deepEqual(detected.shadows, p.shadowPaths.map((item) => ({
    root: 'user-home', path: item.path, exists: true, isDir: true, borrowedClient: 'codex'
  })));
  const serialized = JSON.stringify(detected);
  assert.ok(!serialized.includes(home), 'detect result must not leak the absolute home path');
  assert.ok(!serialized.includes(home.replace(/\\/g, '/')), 'detect result must not leak the absolute home path');
  assert.ok(!serialized.includes('USERPROFILE'));

  const exists = detectClientOnboarding({ ...antigravityOptions(workspace, home), clientId: 'codex' });
  assert.equal(exists.clientExists, true);
  assert.equal(detectClientOnboarding({ ...antigravityOptions(workspace, home), targetPath: '.codebuddy/skills' }).targetStatus,
    'overlaps:codebuddy');
  assert.equal(detectClientOnboarding({ ...antigravityOptions(workspace, home), targetRoot: 'repo', targetPath: 'tool/skills' }).targetStatus,
    'invalid:reserved-repo-dir');
  assert.equal(detectClientOnboarding({ ...antigravityOptions(workspace, home), targetRoot: 'user-home', targetPath: '.ssh/skills' }).targetStatus,
    'invalid:sensitive-home-dir');
  assert.equal(detectClientOnboarding({ ...antigravityOptions(workspace, home), targetRoot: 'repo', targetPath: '../evil' }).targetStatus,
    'invalid:traversal');
  assert.equal(detectClientOnboarding({ ...antigravityOptions(workspace, home), targetPath: '' }).targetStatus,
    'invalid:missing-target');
});

test('buildNewClientOnboardingPlan validates safety rules and stays read-only', (t) => {
  const { workspace, home } = createFixture(t);
  const base = antigravityOptions(workspace, home);
  const before = { workspace: snapshot(workspace), home: snapshot(home) };

  assertCode(() => buildNewClientOnboardingPlan({ ...base, clientId: '../evil' }), 'INVALID_CLIENT_ID');
  assertCode(() => buildNewClientOnboardingPlan({ ...base, clientId: 'codex', platform: 'workbuddy' }), 'CLIENT_EXISTS');
  assertCode(() => buildNewClientOnboardingPlan({ ...base, displayName: '   ' }), 'INVALID_DISPLAY_NAME');
  assertCode(() => buildNewClientOnboardingPlan({ ...base, platform: 'unknown' }), 'UNKNOWN_PLATFORM');
  assertCode(() => buildNewClientOnboardingPlan({ ...base, platform: 'dsh' }), 'PLATFORM_NOT_ACTIVE');
  assertCode(() => buildNewClientOnboardingPlan({ ...base, clientId: 'dsh', platform: 'dsh' }), 'INVALID_PLATFORM');
  const badTargets = [
    ['repo', 'tool/skills'], ['repo', 'agent/skills'], ['repo', 'software/skills'], ['repo', 'config/skills'],
    ['repo', 'share/skills'], ['repo', 'architecture-manager/skills'], ['repo', 'inbox/skills'],
    ['repo', 'docs/skills'], ['repo', 'versions/skills'], ['repo', '.git/hooks'],
    ['repo', '../evil'], ['repo', '/absolute/skills'], ['repo', 'foo\\bar'], ['repo', 'C:/skills'],
    ['repo', 'foo/runtime/skills'], ['user-home', '.ssh/skills'], ['user-home', '.gnupg/skills'],
    ['user-home', '.aws/skills'], ['user-home', '.kube/skills'], ['user-home', '.docker/skills'],
    ['user-home', '.config/gcloud/skills'], ['user-home', '.npm/skills'], ['user-home', '.cargo/skills'],
    ['user-home', '.rustup/skills'], ['user-home', '.git/skills'], ['user-home', 'foo/runtime/skills'],
    ['user-home', '.gemini/config/skills/../escape']
  ];
  for (const [targetRoot, targetPath] of badTargets) {
    assertCode(() => buildNewClientOnboardingPlan({ ...base, targetRoot, targetPath }), 'INVALID_TARGET');
  }
  const badShadows = [
    { root: 'user-home', path: '.ssh/old' }, { root: 'user-home', path: '.config/gcloud/old' },
    { root: 'repo', path: 'tool/old' }, { root: 'repo', path: '.git/old' },
    { root: 'user-home', path: 'foo/runtime/skills/wf' }, { root: 'repo', path: '../escape' },
    { root: 'repo', path: '/absolute/old' }, { root: 'repo', path: 'foo\\bar' }
  ];
  for (const shadow of badShadows) {
    assertCode(() => buildNewClientOnboardingPlan({ ...base, shadowPaths: [shadow] }), 'INVALID_SHADOW');
  }
  assertCode(() => buildNewClientOnboardingPlan({ ...base, targetRoot: 'repo', targetPath: '.codebuddy/skills' }), 'TARGET_OVERLAP');
  assertCode(() => buildNewClientOnboardingPlan({
    ...base, shadowPaths: [{ root: 'repo', path: '.codebuddy/skills/wf' }]
  }), 'SHADOW_OVERLAP');
  assertCode(() => buildNewClientOnboardingPlan({
    ...base, shadowPaths: [{ root: 'repo', path: '.agents/skills/wf' }]
  }), 'SHADOW_OVERLAP');

  const plan = buildNewClientOnboardingPlan(base);
  assert.equal(plan.schema, 'architecture-manager-plan/v1');
  assert.equal(plan.kind, 'client-onboarding');
  assert.equal(plan.applyMode, 'confirmation-required');
  assert.equal(plan.writePerformed, false);
  assert.equal(plan.clientId, 'antigravity');
  assert.equal(plan.platform, 'codex');
  assert.deepEqual(plan.clientEntry, {
    client: 'antigravity', platform: 'codex', dispatch: 'delegated', status: 'active', displayName: 'Antigravity'
  });
  assert.equal(plan.descriptor.activation.status, 'unverified');
  assert.equal(plan.descriptor.dispatch, 'delegated');
  assert.equal(plan.descriptor.shellId, 'antigravity');
  assert.equal(plan.descriptor.client, 'antigravity');
  assert.equal(plan.descriptor.rollbackSlot.path, 'inbox/backup/harness-shell-vault/antigravity');
  assert.equal(plan.descriptor.preflight.find((item) => item.id === 'retire-shadows').blocking, true);
  assert.equal(plan.impact.willResealAdapter, false);
  assert.deepEqual(plan.impact.existingOperableShells,
    ['workbuddy', 'codebuddy', 'trae', 'qoder', 'qoder-cn', 'codex', 'zcode']);
  assert.equal(plan.impact.syncExistingShells, false);
  assert.equal(plan.impact.retireBlockingShadows, false);
  assert.deepEqual(plan.filesToWrite.map((item) => item.path), [
    'config/client-map.json',
    'hosts/antigravity.json',
    '.agents/skills/wf/SKILL.md',
    '.agents/skills/wfa/SKILL.md',
    '.agents/skills/wfat/SKILL.md'
  ]);
  assert.match(plan.planSha256, /^[0-9a-f]{64}$/);
  assert.match(plan.baseHashes.clientMap, /^[0-9a-f]{64}$/);
  assert.match(plan.baseHashes.sha256sums, /^[0-9a-f]{64}$/);
  assert.match(plan.baseHashes.hosts, /^[0-9a-f]{64}$/);
  assert.match(plan.baseHashes.workspaceHosts, /^[0-9a-f]{64}$/);
  assert.deepEqual({ workspace: snapshot(workspace), home: snapshot(home) }, before, 'preview must write zero bytes');

  const custom = buildNewClientOnboardingPlan({
    workspaceRoot: workspace, clientId: 'mytool', displayName: 'My Tool', platform: 'codex',
    targetRoot: 'user-home', targetPath: '.mytool/skills', shadowPaths: [], homeDir: home
  });
  assert.equal(custom.descriptor.activation.status, 'unverified');
  assert.equal(custom.descriptor.preflight.some((item) => item.id === 'retire-shadows'), false);
  assert.equal(custom.descriptor.targets[0].root, 'user-home');
});

test('symlinked target or shadow below the root is rejected', (t) => {
  const { workspace, home } = createFixture(t);
  const outside = join(home, '..', 'outside');
  mkdirSync(outside, { recursive: true });
  const link = join(home, '.linked');
  try {
    symlinkSync(outside, link, process.platform === 'win32' ? 'junction' : 'dir');
  } catch {
    t.skip('symlink/junction creation is unavailable in this environment');
    return;
  }
  assert.equal(lstatSync(link).isSymbolicLink(), true);
  assertCode(() => buildNewClientOnboardingPlan(antigravityOptions(workspace, home, {
    targetRoot: 'user-home', targetPath: '.linked/skills'
  })), 'INVALID_TARGET');
  assertCode(() => buildNewClientOnboardingPlan(antigravityOptions(workspace, home, {
    shadowPaths: [{ root: 'user-home', path: '.linked/wf' }]
  })), 'INVALID_SHADOW');
});

test('apply fails closed on missing confirmation, tampered plan, and stale base hashes', (t) => {
  const { workspace, home } = createFixture(t);
  const plan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home));
  const before = { workspace: snapshot(workspace), home: snapshot(home) };
  assertCode(() => applyNewClientOnboardingPlan(plan, { homeDir: home }), 'CONFIRMATION_REQUIRED');
  assertCode(() => applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: false }), 'CONFIRMATION_REQUIRED');
  assertCode(() => applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: 'yes' }), 'CONFIRMATION_REQUIRED');
  assertCode(() => applyNewClientOnboardingPlan({ ...plan, displayName: 'Evil' }, { homeDir: home, confirmed: true }),
    'PLAN_PAYLOAD_MISMATCH');
  assert.deepEqual({ workspace: snapshot(workspace), home: snapshot(home) }, before);

  const clientMapPath = join(workspace, 'config', 'client-map.json');
  const original = readFileSync(clientMapPath);
  writeFileSync(clientMapPath, `${original.toString('utf8')}\n`);
  const staleBefore = { workspace: snapshot(workspace), home: snapshot(home) };
  assertCode(() => applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true }), 'PLAN_PAYLOAD_MISMATCH');
  assert.deepEqual({ workspace: snapshot(workspace), home: snapshot(home) }, staleBefore);

  writeFileSync(join(workspace, 'tool', 'harness-adapters', 'hosts', 'extra.json'), '{}');
  writeFileSync(clientMapPath, original);
  const hostsBefore = { workspace: snapshot(workspace), home: snapshot(home) };
  assertCode(() => applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true }), 'PLAN_PAYLOAD_MISMATCH');
  assert.deepEqual({ workspace: snapshot(workspace), home: snapshot(home) }, hostsBefore);

  rmSync(join(workspace, 'tool', 'harness-adapters', 'hosts', 'extra.json'), { force: true });
  const freshPlan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home));
  save(join(workspace, 'hosts', 'extra.json'), '{}');
  const workspaceHostsBefore = { workspace: snapshot(workspace), home: snapshot(home) };
  assertCode(() => applyNewClientOnboardingPlan(freshPlan, { homeDir: home, confirmed: true }), 'PLAN_PAYLOAD_MISMATCH');
  assert.deepEqual({ workspace: snapshot(workspace), home: snapshot(home) }, workspaceHostsBefore);
});

test('full antigravity onboarding in an isolated fixture retires shadows and syncs existing shells', (t) => {
  const { workspace, home } = createFixture(t);
  const clientMapBefore = readFileSync(join(workspace, 'config', 'client-map.json'));
  const sumsBefore = readFileSync(join(workspace, 'tool', 'harness-adapters', 'SHA256SUMS'));

  // Existing codex shell installed at the pre-onboarding adapter identity.
  installShell(workspace, home, 'codex');
  const codexSkillBefore = readFileSync(join(workspace, 'codex/chatgpt/userdata/codex-home/skills/wf/SKILL.md'), 'utf8');
  const oldRenderer = /rendererSha256: ([0-9a-f]{64})/.exec(codexSkillBefore)[1];
  assert.equal(oldRenderer, /coreRendererSha256: ([0-9a-f]{64})/.exec(codexSkillBefore)[1]);
  assert.notEqual(oldRenderer, sha256(sumsBefore));
  const oldDescriptor = /descriptorSha256: ([0-9a-f]{64})/.exec(codexSkillBefore)[1];

  // Old borrowed shadows exist only in the fake home.
  for (const entry of ['wf', 'wfa', 'wfat']) {
    save(join(home, '.gemini/config/skills', entry, 'SKILL.md'),
      `---\nname: ${entry}\n---\n来源标记：\`[client:codex]\`\n`);
  }
  save(join(home, '.gemini/config/skills/unrelated/keep.md'), 'keep');

  const plan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home, {
    retireBlockingShadows: true, syncExistingShells: true
  }));
  assert.equal(plan.detectedShadows.length, 3);
  assert.ok(plan.detectedShadows.every((row) => row.exists === true && row.borrowedClient === 'codex'));
  assert.equal(plan.impact.syncExistingShells, true);
  assert.equal(plan.impact.retireBlockingShadows, true);

  const result = applyNewClientOnboardingPlan(plan, {
    homeDir: home, confirmed: true, retireBlockingShadows: true, syncExistingShells: true
  });
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.equal(result.schema, 'ai-client-onboarding-result/v1');
  assert.equal(result.writePerformed, true);
  assert.equal(result.rolledBack, false);
  assert.equal(result.error, null);
  assert.deepEqual(
    { map: result.steps.clientMap.ok, descriptor: result.steps.descriptor.ok, reseal: result.steps.reseal.ok,
      validate: result.steps.validate.ok, clientApply: result.steps.clientApply.ok },
    { map: true, descriptor: true, reseal: true, validate: true, clientApply: true }
  );
  assert.equal(result.steps.validate.okFlag, false); // other repo shells are still absent in this fixture
  assert.equal(result.steps.validatePostApply.ok, true);
  assert.equal(result.steps.validatePostApply.okFlag, true);
  assert.equal(result.steps.clientApply.status, 'in-sync');
  assert.equal(result.steps.clientApply.retiredShadows, true);
  assert.ok(result.backupDir.startsWith('inbox/backup/client-onboarding/antigravity-'));
  assert.deepEqual(readFileSync(join(workspace, ...result.backupDir.split('/'), 'config', 'client-map.json')), clientMapBefore);
  assert.deepEqual(readFileSync(join(workspace, ...result.backupDir.split('/'), 'tool', 'harness-adapters', 'SHA256SUMS')), sumsBefore);

  const map = loadClientMap(workspace);
  const entry = map.clients.find((row) => row.client === 'antigravity');
  assert.deepEqual(entry, {
    client: 'antigravity', platform: 'codex', dispatch: 'delegated', status: 'active', displayName: 'Antigravity'
  });
  assert.equal(map.clients.length, 10);

  const descriptor = JSON.parse(readFileSync(join(workspace, 'hosts', 'antigravity.json'), 'utf8'));
  assert.equal(descriptor.shellId, 'antigravity');
  assert.equal(descriptor.activation.status, 'unverified');

  // Workspace-local descriptors never touch the sealed engine SHA256SUMS or bundled hosts dir.
  const packageDir = join(workspace, 'tool/harness-adapters');
  const keptSums = readFileSync(join(packageDir, 'SHA256SUMS'));
  assert.deepEqual(keptSums, sumsBefore);
  assert.equal(result.steps.reseal.skipped, true);
  assert.equal(result.steps.reseal.sha256, sha256(keptSums));
  const lines = keptSums.toString('utf8').trimEnd().split('\n');
  assert.equal(lines.some((line) => line.endsWith('  hosts/antigravity.json')), false);
  assert.equal(existsSync(join(packageDir, 'hosts/antigravity.json')), false);
  assert.equal(existsSync(join(workspace, '.sunmao/receipts/antigravity.json')), true);

  // Skills projected to the workspace target; shadows backed up and retired; unrelated file kept.
  for (const name of ['wf', 'wfa', 'wfat']) {
    const body = readFileSync(join(workspace, '.agents/skills', name, 'SKILL.md'), 'utf8');
    assert.match(body, /client: antigravity/);
    assert.match(body, /platform: codex/);
    assert.match(body, /\[client:antigravity\]/);
    assert.ok(!existsSync(join(home, '.gemini/config/skills', name)));
  }
  assert.equal(readFileSync(join(home, '.gemini/config/skills/unrelated/keep.md'), 'utf8'), 'keep');

  // Adding a new host descriptor changes the package seal only: existing codex
  // stays in-sync (core renderer + codex descriptor unchanged) and is skipped.
  assert.deepEqual(result.steps.existingShellsSync.applied, []);
  assert.equal(result.steps.existingShellsSync.failed.length, 0);
  const skippedIds = result.steps.existingShellsSync.skipped.map((item) => item.shellId);
  assert.ok(skippedIds.includes('codex'));
  assert.ok(skippedIds.includes('workbuddy'));
  assert.ok(skippedIds.includes('qoder'));
  const codexSkillAfter = readFileSync(join(workspace, 'codex/chatgpt/userdata/codex-home/skills/wf/SKILL.md'), 'utf8');
  assert.equal(/rendererSha256: ([0-9a-f]{64})/.exec(codexSkillAfter)[1], oldRenderer);
  assert.equal(/descriptorSha256: ([0-9a-f]{64})/.exec(codexSkillAfter)[1], oldDescriptor);

  // Honest activation card: never verified before a real activation run.
  assert.equal(result.activationCard.client, 'antigravity');
  assert.equal(result.activationCard.platform, 'codex');
  assert.equal(result.activationCard.dispatch, 'delegated');
  assert.equal(result.activationCard.status, 'active');
  assert.equal(result.activationCard.activationStatus, 'unverified');
  assert.equal(result.activationCard.descriptorPresent, true);
  assert.equal(result.activationCard.verified, false);
  assert.match(result.activationCard.prompt, /\[client:antigravity\]/);
  assert.ok(!JSON.stringify(result).includes(home), 'apply result must not leak the absolute home path');

  // Final projector validate is free of descriptor/digest errors and reports new + codex in-sync.
  const validate = spawnSync('python', ['-B', join(packageDir, 'projector.py'), 'validate'], {
    cwd: workspace, env: bridgeEnv(workspace, home), encoding: 'utf8', timeout: 60000
  });
  const doc = JSON.parse(validate.stdout);
  assert.equal(doc.error, undefined);
  const rows = doc.rows.filter((row) => row.shellId === 'antigravity' || row.shellId === 'codex');
  assert.ok(rows.length >= 2);
  assert.ok(rows.every((row) => row.present === true && row.status === 'in-sync'));
  assert.equal(doc.descriptors.antigravity.activation.status, 'unverified');
});

test('apply rolls back steps 1-4 completely when projector validate rejects the result', (t) => {
  const { workspace, home } = createFixture(t);
  const clientMapBefore = readFileSync(join(workspace, 'config', 'client-map.json'));
  const sumsBefore = readFileSync(join(workspace, 'tool', 'harness-adapters', 'SHA256SUMS'));
  // Make the adapter manifest invalid so step 4 validate fails with VERSION_CONFLICT.
  writeFileSync(join(workspace, 'tool/harness-adapters/manifest.json'), '{"id":"not-harness-adapters"}\n');
  const plan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home));
  const hostPath = join(workspace, 'hosts', 'antigravity.json');
  const result = applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.writePerformed, false);
  assert.equal(result.steps.clientMap.ok, true);
  assert.equal(result.steps.descriptor.ok, true);
  assert.equal(result.steps.reseal.ok, true);
  assert.equal(result.steps.reseal.skipped, true);
  assert.equal(result.steps.validate.ok, false);
  assert.equal(result.error.code, 'ONBOARDING_VALIDATE_FAILED');
  assert.deepEqual(readFileSync(join(workspace, 'config', 'client-map.json')), clientMapBefore);
  assert.deepEqual(readFileSync(join(workspace, 'tool/harness-adapters/SHA256SUMS')), sumsBefore);
  assert.equal(existsSync(hostPath), false);
  assert.equal(existsSync(join(workspace, '.agents/skills/wf/SKILL.md')), false);
  assert.equal(existsSync(join(workspace, ...result.backupDir.split('/'), 'config', 'client-map.json')), true);
  assert.equal(result.activationCard.verified, false);
  assert.equal(result.activationCard.descriptorPresent, false);
});

test('blocking shadows are never retired without the explicit retire flag and step 5 rolls back cleanly', (t) => {
  const { workspace, home } = createFixture(t);
  const clientMapBefore = readFileSync(join(workspace, 'config', 'client-map.json'));
  const sumsBefore = readFileSync(join(workspace, 'tool', 'harness-adapters', 'SHA256SUMS'));
  for (const entry of ['wf', 'wfa', 'wfat']) {
    save(join(home, '.gemini/config/skills', entry, 'SKILL.md'), `[client:codex]\n`);
  }
  const plan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home));
  assert.equal(plan.retireBlockingShadows, false);
  // ONBOARD-OPTIONS-OVERRIDE-003: apply cannot escalate plan flags or redirect homeDir
  assert.throws(
    () => applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true, retireBlockingShadows: true }),
    (error) => error.code === 'PLAN_PAYLOAD_MISMATCH'
  );
  assert.throws(
    () => applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true, syncExistingShells: true }),
    (error) => error.code === 'PLAN_PAYLOAD_MISMATCH'
  );
  assert.throws(
    () => applyNewClientOnboardingPlan(plan, { homeDir: join(home, 'other'), confirmed: true }),
    (error) => error.code === 'PLAN_PAYLOAD_MISMATCH'
  );
  const result = applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.writePerformed, false);
  assert.equal(result.steps.validate.ok, true);
  assert.equal(result.steps.clientApply.ok, false);
  assert.match(JSON.stringify(result.steps.clientApply.error), /VERSION_CONFLICT|retire-shadows/i);
  assert.deepEqual(readFileSync(join(workspace, 'config', 'client-map.json')), clientMapBefore);
  assert.deepEqual(readFileSync(join(workspace, 'tool', 'harness-adapters', 'SHA256SUMS')), sumsBefore);
  assert.equal(existsSync(join(workspace, 'hosts', 'antigravity.json')), false);
  assert.equal(existsSync(join(workspace, '.sunmao', 'receipts', 'antigravity.json')), false);
  assert.equal(existsSync(join(workspace, '.agents/skills/wf/SKILL.md')), false);
  for (const entry of ['wf', 'wfa', 'wfat']) {
    assert.equal(existsSync(join(home, '.gemini/config/skills', entry)), true, 'shadow must stay without explicit flag');
  }
});

test('mixed-case runtime, reserved and sensitive paths are rejected on Windows NTFS semantics', (t) => {
  const { workspace, home } = createFixture(t);
  for (const bad of [
    { clientId: 'my-a', targetRoot: 'repo', targetPath: 'my-a/Runtime/skills' },
    { clientId: 'my-a', targetRoot: 'repo', targetPath: '.foo/Runtime/skills' },
    { clientId: 'my-a', targetRoot: 'user-home', targetPath: '.config/GCloud/skills' },
    { clientId: 'my-a', targetRoot: 'repo', targetPath: 'my-a/skills', shadowPaths: [{ root: 'user-home', path: '.config/GCloud/old' }] },
    { clientId: 'my-a', targetRoot: 'repo', targetPath: 'my-a/skills', shadowPaths: [{ root: 'repo', path: 'my-a/Runtime/old' }] }
  ]) {
    assert.throws(
      () => buildNewClientOnboardingPlan({ workspaceRoot: workspace, platform: 'codex', homeDir: home, ...bad }),
      /INVALID_TARGET|INVALID_SHADOW/,
      `expected rejection for ${JSON.stringify(bad)}`
    );
  }
});

test('CLI client-presets and onboard-client dry-run write zero bytes; --apply completes the flow', (t) => {
  const { workspace, home } = createFixture(t);
  const env = { ...process.env, ...bridgeEnv(workspace, home) };
  const presets = spawnSync(process.execPath, [CLI, 'client-presets', '--json'], {
    cwd: MANAGER_ROOT, env, encoding: 'utf8', timeout: 30000
  });
  assert.equal(presets.status, 0, presets.stderr);
  const presetDoc = JSON.parse(presets.stdout);
  assert.equal(presetDoc.schema, 'architecture-manager-client-presets/v1');
  assert.deepEqual(presetDoc.presets.map((item) => item.key),
    ['codebuddy', 'antigravity', 'claude-code', 'cursor', 'windsurf', 'cline', 'custom']);

  const before = { workspace: snapshot(workspace), home: snapshot(home) };
  const dry = spawnSync(process.execPath, [CLI, 'onboard-client', '--root', workspace, '--preset', 'antigravity', '--platform', 'codex', '--json'], {
    cwd: MANAGER_ROOT, env, encoding: 'utf8', timeout: 30000
  });
  assert.equal(dry.status, 0, dry.stderr);
  const plan = JSON.parse(dry.stdout);
  assert.equal(plan.kind, 'client-onboarding');
  assert.equal(plan.writePerformed, false);
  assert.equal(plan.descriptor.activation.status, 'unverified');
  assert.deepEqual({ workspace: snapshot(workspace), home: snapshot(home) }, before, 'dry-run must write zero bytes');

  for (const entry of ['wf', 'wfa', 'wfat']) {
    save(join(home, '.gemini/config/skills', entry, 'SKILL.md'), '[client:codex]\n');
  }
  const applied = spawnSync(process.execPath, [CLI, 'onboard-client', '--root', workspace, '--preset', 'antigravity', '--platform', 'codex',
    '--retire-shadows', '--apply', '--json'], {
    cwd: MANAGER_ROOT, env, encoding: 'utf8', timeout: 120000
  });
  assert.equal(applied.status, 0, applied.stderr);
  const result = JSON.parse(applied.stdout);
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.equal(result.clientId, 'antigravity');
  assert.equal(existsSync(join(workspace, 'hosts', 'antigravity.json')), true);
  assert.equal(existsSync(join(workspace, '.agents/skills/wf/SKILL.md')), true);
  assert.equal(existsSync(join(workspace, '.sunmao/receipts/antigravity.json')), true);
  assert.equal(existsSync(join(home, '.gemini/config/skills/wf')), false);
  assert.equal(result.activationCard.verified, false);

  const bad = spawnSync(process.execPath, [CLI, 'onboard-client', '--root', workspace, '--id', 'bad id', '--platform', 'codex', '--json'], {
    cwd: MANAGER_ROOT, env, encoding: 'utf8', timeout: 30000
  });
  assert.equal(bad.status, 1);
  assert.match(bad.stderr, /INVALID_CLIENT_ID/);
});

test('QA-BOOT-01: onboarding backs up home shadows byte-exact before retire-shadows deletes them', (t) => {
  const { workspace, home } = createFixture(t);
  const marker = `QA-BOOT-01 onboarding marker ${Date.now()} bytes`;
  save(join(home, '.gemini/config/skills/wf/SKILL.md'), marker);
  save(join(home, '.gemini/config/skills/wf/nested.txt'), 'nested-bytes');
  const plan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home, { retireBlockingShadows: true }));
  assert.equal(plan.detectedShadows.length, 1);
  const result = applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true, retireBlockingShadows: true });
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.equal(existsSync(join(home, '.gemini/config/skills/wf')), false);
  assert.ok(Array.isArray(result.backedUpShadows));
  const entry = result.backedUpShadows.find((item) => item.path === '.gemini/config/skills/wf');
  assert.ok(entry, JSON.stringify(result.backedUpShadows));
  assert.equal(entry.source, '~/.gemini/config/skills/wf');
  assert.equal(entry.backupPath, 'home-shadows/user-home/.gemini/config/skills/wf');
  const backupAbs = join(workspace, ...result.backupDir.split('/'));
  assert.equal(readFileSync(join(backupAbs, 'home-shadows', 'user-home', '.gemini', 'config', 'skills', 'wf', 'SKILL.md'), 'utf8'), marker);
  assert.equal(readFileSync(join(backupAbs, 'home-shadows', 'user-home', '.gemini', 'config', 'skills', 'wf', 'nested.txt'), 'utf8'), 'nested-bytes');
  const meta = JSON.parse(readFileSync(join(backupAbs, 'backup.json'), 'utf8'));
  const metaEntry = meta.homeShadows.find((item) => item.path === '.gemini/config/skills/wf');
  assert.ok(metaEntry);
  const fileRow = metaEntry.files.find((file) => file.rel === 'SKILL.md');
  assert.ok(fileRow);
  assert.equal(fileRow.sha256, sha256(Buffer.from(marker, 'utf8')));
  assert.equal(fileRow.backupPath, 'home-shadows/user-home/.gemini/config/skills/wf/SKILL.md');
  assert.equal(readFileSync(join(backupAbs, ...fileRow.backupPath.split('/')), 'utf8'), marker);
  assert.equal(JSON.stringify(result).includes(home), false, 'result must not leak absolute home path');
});

test('QA-BOOT-08: client-onboarding redacts absolute paths and maps bridge crash to BRIDGE_APPLY_FAILED', (t) => {
  // 1) Bridge crash (exit 7, non-JSON stdout) maps to BRIDGE_APPLY_FAILED and rolls back cleanly.
  const { workspace, home } = createFixture(t);
  const bridgePath = join(workspace, 'tool', 'environment-bridge', 'bridge.py');
  const origBridge = readFileSync(bridgePath, 'utf8');
  const fakeBridge = [
    'import sys',
    'if len(sys.argv) > 1 and sys.argv[1] == "upgrade-apply":',
    `    print("crash at ${home.replace(/\\/g, '\\\\')} and ${workspace.replace(/\\/g, '\\\\')}")`,
    '    sys.exit(7)',
    'import subprocess',
    'raise SystemExit(subprocess.call([sys.executable, "-B", __file__ + ".orig", *sys.argv[1:]]))'
  ].join('\n');
  save(`${bridgePath}.orig`, origBridge);
  save(bridgePath, fakeBridge);
  const plan = buildNewClientOnboardingPlan(antigravityOptions(workspace, home));
  const result = applyNewClientOnboardingPlan(plan, { homeDir: home, confirmed: true });
  assert.equal(result.ok, false);
  assert.equal(result.rolledBack, true);
  assert.equal(result.error.code, 'BRIDGE_APPLY_FAILED');
  assert.equal(result.steps.clientApply.error.code, 'BRIDGE_APPLY_FAILED');
  assert.equal(JSON.stringify(result.error).includes(home), false);
  assert.equal(JSON.stringify(result.error).includes(workspace), false);

  // 2) Backup failure error message redacts absolute workspace path.
  const { workspace: ws2, home: h2 } = createFixture(t);
  const plan2 = buildNewClientOnboardingPlan(antigravityOptions(ws2, h2));
  save(join(ws2, 'inbox', 'backup'), 'blocker-file');
  assert.throws(
    () => applyNewClientOnboardingPlan(plan2, { homeDir: h2, confirmed: true }),
    (error) => {
      assert.equal(error.code, 'SHADOW_BACKUP_FAILED');
      assert.equal(error.message.includes(ws2), false, `leaked workspace path: ${error.message}`);
      assert.equal(error.message.includes(h2), false, `leaked home path: ${error.message}`);
      return true;
    }
  );

  // 3) Coded bridge envelope preserves code and redacts mixed-separator Windows paths.
  const { workspace: ws3, home: h3 } = createFixture(t);
  const b3 = join(ws3, 'tool', 'environment-bridge', 'bridge.py');
  const flipFirstSep = (p) => p.replace('\\', '/');
  const mixedHome = flipFirstSep(h3);
  const mixedWs = flipFirstSep(ws3);
  save(`${b3}.orig`, readFileSync(b3, 'utf8'));
  save(b3, [
    'import json, sys',
    'if len(sys.argv) > 1 and sys.argv[1] == "upgrade-apply":',
    `    msg = "failed at " + ${JSON.stringify(mixedHome)} + " and " + ${JSON.stringify(mixedWs)}`,
    '    print(json.dumps({"schema": "ai-bridge-result/v1", "ok": False, "machine": {"ok": False, "error": {"code": "CUSTOM_ENV_ERR", "message": msg}}}))',
    '    sys.exit(1)',
    'import subprocess',
    'raise SystemExit(subprocess.call([sys.executable, "-B", __file__ + ".orig", *sys.argv[1:]]))'
  ].join('\n'));
  const plan3 = buildNewClientOnboardingPlan(antigravityOptions(ws3, h3));
  const res3 = applyNewClientOnboardingPlan(plan3, { homeDir: h3, confirmed: true });
  assert.equal(res3.ok, false);
  assert.equal(res3.rolledBack, true);
  assert.equal(res3.error.code, 'CUSTOM_ENV_ERR');
  assert.equal(res3.error.message.includes(mixedHome), false, res3.error.message);
  assert.equal(res3.error.message.includes(mixedWs), false, res3.error.message);
  assert.equal(res3.error.message.includes('~'), true, res3.error.message);
  assert.equal(res3.error.message.includes('.'), true, res3.error.message);

  // 4) Step write failure (steps.clientMap) redacts absolute workspaceRoot.
  const { workspace: ws4, home: h4 } = createFixture(t);
  const plan4 = buildNewClientOnboardingPlan(antigravityOptions(ws4, h4));
  const cm4 = join(ws4, 'config', 'client-map.json');
  const cmDir4 = join(ws4, 'config');
  // POSIX atomicWrite creates a temp file and renames over cm4, which checks directory
  // write permission rather than target file mode; Windows NTFS blocks overwriting 0o444.
  if (process.platform === 'win32') chmodSync(cm4, 0o444);
  else chmodSync(cmDir4, 0o555);
  try {
    const res4 = applyNewClientOnboardingPlan(plan4, { homeDir: h4, confirmed: true });
    assert.equal(res4.ok, false);
    assert.equal(res4.steps?.clientMap?.ok, false, JSON.stringify(res4.steps));
    const stepsText = JSON.stringify(res4.steps);
    const errText = JSON.stringify(res4.error);
    assert.equal(stepsText.includes(JSON.stringify(ws4).slice(1, -1)), false, stepsText);
    assert.equal(stepsText.includes(ws4.replace(/\\/g, '/')), false, stepsText);
    assert.equal(errText.includes(JSON.stringify(ws4).slice(1, -1)), false, errText);
    assert.equal(res4.steps.clientMap.error.message.includes(ws4), false, res4.steps.clientMap.error.message);
  } finally {
    if (process.platform === 'win32') chmodSync(cm4, 0o644);
    else chmodSync(cmDir4, 0o755);
  }
});
