import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { collectEntrySkillFiles, entrySkillSlots } from '../src/domains/onboarding/onboarding-entry-skills.mjs';
import { buildOnboardingConfigPlan, applyOnboardingConfig } from '../src/domains/onboarding/onboarding-config.mjs';
import { buildOnboardingClientPlan } from '../src/domains/onboarding/onboarding-client.mjs';
import { readHarnessSync, applyHarnessSync } from '../src/domains/platforms/harness-sync.mjs';
import { syncHarnessOnce } from '../src/renderer/features/plans/commands.mjs';
import { seedRuntimeReleases } from './support/resources.mjs';

// Self-contained six-platform fixture map for both the governance checkout and
// the local-only public starter. Author descriptors come from hosts/ in
// governance and presets/ in the exported starter.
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
  const adapterRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../..', 'tool', 'harness-adapters');
  const hosts = join(adapterRoot, 'hosts', `${shellId}.json`);
  const presets = join(adapterRoot, 'presets', `${shellId}.json`);
  return readFileSync(existsSync(hosts) ? hosts : presets);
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

function seedGovernanceFixtureAdapter(workspace) {
  const adapterDir = join(workspace, 'tool', 'harness-adapters');
  const hostsDir = join(adapterDir, 'hosts');
  rmSync(hostsDir, { recursive: true, force: true });
  mkdirSync(hostsDir, { recursive: true });
  for (const shellId of FIXTURE_AUTHOR_SHELLS) {
    writeFileSync(join(hostsDir, `${shellId}.json`), authorDescriptor(shellId));
  }
  mkdirSync(join(workspace, 'config'), { recursive: true });
  writeFileSync(join(workspace, 'config', 'client-map.json'), `${JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: FIXTURE_PLATFORMS,
    clients: FIXTURE_CLIENTS
  }, null, 2)}\n`);
  resealFixtureAdapter(adapterDir);
}

function fixture(t) {
  const temp = mkdtempSync(join(tmpdir(), 'harness fixture '));
  const root = join(temp, 'workspace');
  const source = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
  for (const key of ['HOME', 'USERPROFILE', 'AI_ROOT']) {
    const prior = process.env[key];
    process.env[key] = join(temp, key === 'AI_ROOT' ? 'stale' : 'home');
    t.after(() => { if (prior === undefined) delete process.env[key]; else process.env[key] = prior; });
  }
  t.after(() => rmSync(temp, { recursive: true, force: true, maxRetries: 3 }));
  for (const dir of ['tool', 'agent', 'software']) mkdirSync(join(root, dir), { recursive: true });
  mkdirSync(process.env.HOME);
  for (const name of ['AGENTS.md', 'config', 'tool/harness-adapters', 'tool/wf-kernel', 'tool/environment-bridge',
    'tool/environment-renderer', 'architecture-manager/src/runtime/entry-skills']) {
    cpSync(join(source, name), join(root, name), { recursive: true });
  }
  seedGovernanceFixtureAdapter(root);
  return { workspaceRoot: root };
}

test('all seven mapped shells use the original read-only bridge preview, including both external bundles', t => {
  const input = fixture(t);
  for (const platformId of ['codex', 'zcode', 'qoder', 'qoder-cn', 'workbuddy', 'codebuddy', 'trae']) {
    const { files, summary } = collectEntrySkillFiles({ ...input, platformId });
    assert.deepEqual(files, []);
    assert.deepEqual(summary.exported, []);
    assert.equal(summary.plan.shellId, platformId);
    assert.equal(summary.plan.from.status, 'absent');
    assert.equal(summary.plan.diff.filter(d => d.path.endsWith('SKILL.md')).length, 3);
    assert.equal(summary.plan.diff.some(d => d.role === 'registry'), platformId.startsWith('qoder'));
    assert(!JSON.stringify(summary).includes(input.workspaceRoot));
  }
  assert.equal(existsSync(join(input.workspaceRoot, '.zcode')), false);
});

test('CLI onboarding carries preview metadata without installing missing skills or reviving legacy MCP', t => {
  const input = { ...fixture(t), platformId: 'codex' };
  const root = input.workspaceRoot;
  seedRuntimeReleases(root, { flat: true });
  const python = spawnSync('python', ['-c', 'import sys;print(sys.executable)'], { encoding: 'utf8' }).stdout.trim();
  applyOnboardingConfig(buildOnboardingConfigPlan({ ...input, confirmed:true, fields: { pythonExecutable: python } }),
    { auditRoot: join(root, 'audit') });
  const client = join(root, 'codex/bridge/client-adapter.json');
  const adapter = JSON.parse(readFileSync(client));
  adapter.server = { executable: 'python', args: ['-B', 'codex/bridge/manager-client/mcp_service.py'] };
  writeFileSync(client, JSON.stringify(adapter));
  const plan = buildOnboardingClientPlan(input);
  assert.equal(plan.payload.entrySkills.plan.shellId, 'codex');
  assert(plan.payload.files.every(f => f.path.startsWith('codex/bridge/')));
  assert(!plan.payload.files.some(f => f.path.endsWith('mcp_service.py')));
  const next = JSON.parse(plan.payload.files.find(f => f.path.endsWith('client-adapter.json')).content);
  assert.equal(next.server, undefined);
  assert(next.args[1].endsWith('cli_client.py'));
  assert(!plan.payload.files.some(f => f.path.includes('registration') || f.path.includes('/skills/')));
  assert.equal(existsSync(join(root, 'codex/chatgpt')), false);
});

test('candidate and CLI-only platforms remain unplaced, invalid IDs fail early', () => {
  for (const platformId of ['doubao', 'dsh', 'unregistered-client']) {
    const view = collectEntrySkillFiles({ platformId });
    assert.equal(view.summary.plan, null);
    assert.equal(view.summary.unplaced.length, 3);
    assert.deepEqual(view.files, []);
  }
  for (const id of ['../codex', '', 'A', false]) assert.throws(() => entrySkillSlots(id), /SLOT_UNKNOWN/);
});

test('the IPC boundary rejects non-whitelisted actions before invoking any bridge', async () => {
  const valid = { workspaceRoot: tmpdir(), shellId: 'codex', action: 'apply',
    sourceSha256: 'a'.repeat(64), rendererSha256: 'b'.repeat(64) };
  const preview = { shellId: 'codex', to: valid };
  for (const extra of [{ shellId: 'architecture-manager' }, { sourceSha256: 'aa' }, { retireShadows: 'false' },
    { overwriteTamper: 1 }, { action: 'rollback' }, { action: 'remove' }, { args: [] }, { path: 'other' }]) {
    await assert.rejects(applyHarnessSync({ ...valid, ...extra }, preview), /INVALID_REQUEST/);
  }
  await assert.rejects(applyHarnessSync(valid), /INVALID_REQUEST/);
  await assert.rejects(applyHarnessSync({ workspaceRoot: tmpdir(), action: 'rollback', shellId: 'codex',
    retireShadows: false }), /INVALID_REQUEST/);
});

test('read, compare original CLI preview, reject drift, apply once, refresh, reject damaged receipt', async t => {
  const input = fixture(t), shellId = 'codex';
  const before = await readHarnessSync(input);
  assert.deepEqual(Object.keys(before).sort(), ['adapterId', 'checkedAt', 'clientMap', 'descriptors', 'plans', 'receipts', 'validation']);
  assert.equal(before.clientMap.schema, 'ai-client-map/v1');
  assert.equal(before.clientMap.platforms.length, 6);
  assert.equal(before.clientMap.clients.length, 10);
  assert.equal(before.descriptors['architecture-manager'].dispatch, 'control-only');
  assert.equal(Object.keys(before.descriptors).length, 9);
  assert.equal(Object.keys(before.receipts).length, 8);
  assert.equal(before.receipts.codex, null);
  assert.equal(before.plans['architecture-manager'], undefined);
  const { plan } = collectEntrySkillFiles({ ...input, platformId: shellId }).summary;
  assert.deepEqual(before.plans.codex, plan);
  const action = { ...input, shellId, action: 'apply', ...plan.to };
  const file = join(input.workspaceRoot, plan.writeSet[0].path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, 'changed after preview');
  const result = await applyHarnessSync({ ...action, overwriteTamper: true }, plan);
  assert.equal(result.ok, false);
  assert.equal(result.machine.error.code, 'VERSION_CONFLICT');
  assert.equal(readFileSync(file, 'utf8'), 'changed after preview');
  const changed = (await readHarnessSync(input)).plans.codex;
  assert.equal(changed.riskFlags.overwriteTamper, true);
  const missingConsent = await applyHarnessSync(action, changed);
  assert.equal(missingConsent.ok, false);
  const success = await syncHarnessOnce({ readHarnessSync, applyHarnessSync },
    { ...action, overwriteTamper: true }, changed);
  assert.equal(success.response.schema, 'ai-bridge-result/v1');
  assert.equal(success.response.ok, true);
  assert.equal(success.snapshot.plans.codex, null);
  assert.equal(success.snapshot.receipts.codex.rollbackAvailable, false);
  const rollback = await applyHarnessSync({ ...input, shellId, action: 'rollback' });
  assert.equal(rollback.ok, false);
  assert.equal(rollback.machine.error.code, 'VERSION_CONFLICT');
  // Receipts are workspace-scoped (.sunmao/receipts/<shell>.json); a damaged
  // receipt must make the next read fail closed instead of being ignored.
  const receiptFile = join(input.workspaceRoot, '.sunmao', 'receipts', 'codex.json');
  mkdirSync(dirname(receiptFile), { recursive: true });
  writeFileSync(receiptFile, '{}');
  await assert.rejects(readHarnessSync(input), /VERSION_CONFLICT/);
});

test('clientMap snapshot drives grouping counts and the three-layer error matrix', async t => {
  const input = fixture(t);
  const snapshot = await readHarnessSync(input);
  assert.deepEqual(snapshot.clientMap.platforms, ['codex', 'dsh', 'workbuddy', 'zcode', 'qoder', 'doubao']);
  const operable = snapshot.clientMap.clients
    .filter((row) => row.status === 'active' && ['runnable', 'delegated'].includes(row.dispatch))
    .map((row) => row.client);
  assert.deepEqual(operable, ['workbuddy', 'codebuddy', 'trae', 'qoder', 'qoder-cn', 'codex', 'zcode', 'antigravity']);
  const readOnlyInfo = snapshot.clientMap.clients.filter((row) => !operable.includes(row.client));
  assert.deepEqual(readOnlyInfo.map((row) => [row.client, row.dispatch, row.status]), [
    ['doubao', 'cli', 'active'],
    ['dsh', 'runnable', 'unverified']
  ]);
  assert.equal(Object.keys(snapshot.descriptors).length, 9);
  assert.equal(Object.keys(snapshot.receipts).length, 8);
  assert.equal(Object.keys(snapshot.plans).length, 8);
  const mapPath = join(input.workspaceRoot, 'config', 'client-map.json');
  const original = readFileSync(mapPath, 'utf8');
  writeFileSync(mapPath, '{"schema":"wrong"}');
  await assert.rejects(readHarnessSync(input), /CLIENT_MAP_INVALID/);
  writeFileSync(mapPath, original);
  for (const shellId of ['doubao', 'dsh', 'architecture-manager']) {
    await assert.rejects(applyHarnessSync({ workspaceRoot: input.workspaceRoot, shellId, action: 'rollback' }), /INVALID_REQUEST/);
  }
  const changed = JSON.parse(original);
  changed.clients.find((row) => row.client === 'codex').dispatch = 'cli';
  writeFileSync(mapPath, JSON.stringify(changed, null, 2));
  await assert.rejects(readHarnessSync(input), /VERSION_CONFLICT/);
  writeFileSync(mapPath, original);
});

test('read failure preserves the successful write response and never retries the write', async () => {
  const calls = [];
  const response = { ok: true, machine: { shellId: 'qoder' } };
  const api = {
    applyHarnessSync: async () => { calls.push('apply'); return response; },
    readHarnessSync: async () => { calls.push('read'); throw Error('disk offline'); }
  };
  const result = await syncHarnessOnce(api, { workspaceRoot: tmpdir() });
  assert.equal(result.response, response);
  assert.equal(result.refreshError, 'disk offline');
  assert.deepEqual(calls, ['apply', 'read']);
});
