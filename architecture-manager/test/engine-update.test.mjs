import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  ENGINE_TOOL_PACKAGES,
  planEngineUpdate,
  applyEngineUpdate,
  rollbackEngineUpdate,
  writeAtomicFile,
  isProtectedEnginePath
} from '../scripts/engine-update.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const scriptPath = path.join(managerRoot, 'scripts', 'engine-update.mjs');

function tempRoot(t, prefix) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

function sha256(bytes) {
  return createHash('sha256').update(bytes).digest('hex');
}

function put(root, rel, value) {
  const abs = path.join(root, ...rel.split('/'));
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  fs.writeFileSync(abs, value);
}

function walkDir(dir, prefix = '') {
  if (!fs.existsSync(dir)) return [];
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.isDirectory()) out.push(...walkDir(path.join(dir, entry.name), rel));
    else if (entry.isFile()) out.push(rel);
  }
  return out;
}

function writeSums(packageDir, exclude = []) {
  const excluded = new Set([...exclude, 'SHA256SUMS']);
  const lines = walkDir(packageDir)
    .filter((rel) => !excluded.has(rel))
    .sort()
    .map((rel) => `${sha256(fs.readFileSync(path.join(packageDir, ...rel.split('/'))))}  ${rel}`);
  fs.writeFileSync(path.join(packageDir, 'SHA256SUMS'), `${lines.join('\n')}\n`);
  return sha256(fs.readFileSync(path.join(packageDir, 'SHA256SUMS')));
}

function buildRelease(t) {
  const root = tempRoot(t, 'engine-release-');
  put(root, 'tool/wf-kernel/manifest.json', '{"version":"2.0.0","id":"wf-kernel"}\n');
  put(root, 'tool/wf-kernel/kernel.py', '# kernel v2\n');
  put(root, 'tool/wf-kernel/newfile.py', '# new in v2\n');
  const wfSums = writeSums(path.join(root, 'tool', 'wf-kernel'));
  put(root, 'tool/harness-adapters/projector.py', '# projector v2\n');
  put(root, 'tool/harness-adapters/hosts/local.json', '{"host":"release-default"}\n');
  put(root, 'tool/harness-adapters/presets/codex.json', '{"preset":"codex"}\n');
  writeSums(path.join(root, 'tool', 'harness-adapters'));
  put(root, 'tool/team-group/update_team.py', '# update team v2\n');
  put(root, 'tool/team-group/manifest.json', '{"id":"team-group","version":"2.0.0"}\n');
  put(root, 'tool/team-group/registry.json', '{"teams":[{"id":"release-team"}]}\n');
  writeSums(path.join(root, 'tool', 'team-group'), ['registry.json']);
  put(root, 'architecture-manager/src/runtime/cli_client.py', '# cli client v2\n');
  put(root, 'architecture-manager/src/runtime/platform_defaults.mjs', 'export const v = 2;\n');
  // Out-of-allowlist files must never be copied by engine update.
  put(root, 'tool/private-pkg/manifest.json', '{"id":"private-pkg","version":"99"}\n');
  put(root, 'tool/skills/evil/SKILL.md', '# should never copy\n');
  put(root, 'docs/upstream.md', '# upstream docs\n');
  put(root, 'config/client-map.json', '{"clients":["upstream"]}\n');
  put(root, 'sunmao.engine.json', JSON.stringify({
    schema: 'sunmao-engine/v1',
    packages: { 'wf-kernel': wfSums.slice(0, 12) }
  }, null, 2) + '\n');
  return root;
}

function buildWorkspace(t) {
  const root = tempRoot(t, 'engine-workspace-');
  put(root, 'tool/wf-kernel/manifest.json', '{"version":"1.0.0","id":"wf-kernel"}\n');
  put(root, 'tool/wf-kernel/kernel.py', '# kernel v1\n');
  put(root, 'tool/wf-kernel/stale.txt', 'stale\n');
  const wfOldSums = writeSums(path.join(root, 'tool', 'wf-kernel'));
  put(root, 'tool/harness-adapters/projector.py', '# projector v1\n');
  put(root, 'tool/harness-adapters/hosts/local.json', '{"host":"custom-local"}\n');
  writeSums(path.join(root, 'tool', 'harness-adapters'));
  put(root, 'tool/team-group/update_team.py', '# update team v1\n');
  put(root, 'tool/team-group/manifest.json', '{"id":"team-group","version":"1.0.0"}\n');
  put(root, 'tool/team-group/registry.json', '{"teams":[{"id":"private-team"}]}\n');
  writeSums(path.join(root, 'tool', 'team-group'), ['registry.json']);
  put(root, 'architecture-manager/src/runtime/cli_client.py', '# cli client v1\n');
  put(root, 'tool/registry.json', JSON.stringify({
    schema: 'ai-tool-registry/v2',
    workflows: [
      { id: 'wf-kernel', path: 'wf-kernel', sha256: wfOldSums.slice(0, 12), state: 'active' },
      { id: 'private-flow', path: 'private-flow', sha256: 'abcdefabcdef', state: 'active' }
    ],
    tools: [
      { id: 'harness-adapters', path: 'harness-adapters', sha256: '111111111111' },
      { id: 'team-group', path: 'team-group', sha256: '222222222222' },
      { id: 'private-pkg', path: 'private-pkg', sha256: 'ffffffffffff' }
    ]
  }, null, 2) + '\n');
  put(root, 'config/client-map.json', '{"clients":["private-local"]}\n');
  put(root, 'share/projects/demo/state.json', '{"private":true}\n');
  put(root, 'codex/runtime/runs/demo/lock.json', '{"platform":"codex"}\n');
  put(root, 'docs/private.md', '# private doc\n');
  put(root, 'versions/old.md', '# old version\n');
  put(root, 'tool/skills/keep/SKILL.md', '# keep local skill\n');
  put(root, 'tool/private-pkg/manifest.json', '{"id":"private-pkg","version":"1"}\n');
  return root;
}

function snapshot(root) {
  const map = new Map();
  for (const rel of walkDir(root)) {
    if (rel.startsWith('.sunmao/')) continue;
    map.set(rel, fs.readFileSync(path.join(root, ...rel.split('/'))));
  }
  return map;
}

function assertSnapshotsEqual(actual, expected) {
  assert.deepEqual([...actual.keys()].sort(), [...expected.keys()].sort());
  for (const [rel, bytes] of expected) assert.deepEqual(actual.get(rel), bytes, rel);
}

test('planEngineUpdate is a zero-write preview with protected-path exclusions', t => {
  const release = buildRelease(t);
  const workspace = buildWorkspace(t);
  const before = snapshot(workspace);
  const plan = planEngineUpdate({ from: release, workspace });
  assert.equal(plan.ok, true, JSON.stringify(plan.errors));
  assert.equal(plan.mode, 'dry-run');
  assert.equal(plan.apply, false);
  const ids = plan.packages.map((item) => item.id);
  assert.ok(ids.includes('wf-kernel'));
  assert.ok(ids.includes('harness-adapters'));
  assert.ok(ids.includes('team-group'));
  assert.ok(ids.includes('architecture-manager/src/runtime'));
  assert.equal(ids.includes('private-pkg'), false);
  assert.ok(plan.protectedSkipped.some((item) => item.path === 'tool/harness-adapters/hosts/local.json'));
  assert.ok(plan.protectedSkipped.some((item) => item.path === 'tool/team-group/registry.json'));
  assert.equal(fs.existsSync(path.join(workspace, '.sunmao')), false);
  assertSnapshotsEqual(snapshot(workspace), before);
  assert.equal(ENGINE_TOOL_PACKAGES.includes('wf-kernel'), true);
  assert.equal(ENGINE_TOOL_PACKAGES.includes('private-pkg'), false);
  assert.equal(isProtectedEnginePath('config/client-map.json'), true);
  assert.equal(isProtectedEnginePath('codex/runtime/runs/x'), true);
  assert.equal(isProtectedEnginePath('architecture-manager/src/runtime/cli_client.py'), false);
});

test('validate engine descriptor fails closed on malformed or mismatched descriptors', t => {
  const release = buildRelease(t);
  const workspace = buildWorkspace(t);
  put(workspace, 'sunmao.engine.json', '{not valid json\n');
  const invalidWorkspace = planEngineUpdate({ from: release, workspace });
  assert.equal(invalidWorkspace.ok, false);
  assert.ok(invalidWorkspace.errors.some((item) => item.code === 'ENGINE_DESCRIPTOR_INVALID'));

  const okWorkspace = buildWorkspace(t);
  put(release, 'sunmao.engine.json', JSON.stringify({ schema: 'sunmao-engine/v1', packages: { 'wf-kernel': '000000000000' } }, null, 2) + '\n');
  const mismatch = planEngineUpdate({ from: release, workspace: okWorkspace });
  assert.equal(mismatch.ok, false);
  assert.ok(mismatch.errors.some((item) => item.code === 'ENGINE_DESCRIPTOR_MISMATCH'));
});

test('applyEngineUpdate updates only allowlisted engine packages and rollback restores bytes exactly', t => {
  const release = buildRelease(t);
  const workspace = buildWorkspace(t);
  const privateBefore = {
    'config/client-map.json': fs.readFileSync(path.join(workspace, 'config', 'client-map.json')),
    'share/projects/demo/state.json': fs.readFileSync(path.join(workspace, 'share', 'projects', 'demo', 'state.json')),
    'codex/runtime/runs/demo/lock.json': fs.readFileSync(path.join(workspace, 'codex', 'runtime', 'runs', 'demo', 'lock.json')),
    'docs/private.md': fs.readFileSync(path.join(workspace, 'docs', 'private.md')),
    'versions/old.md': fs.readFileSync(path.join(workspace, 'versions', 'old.md')),
    'tool/skills/keep/SKILL.md': fs.readFileSync(path.join(workspace, 'tool', 'skills', 'keep', 'SKILL.md')),
    'tool/private-pkg/manifest.json': fs.readFileSync(path.join(workspace, 'tool', 'private-pkg', 'manifest.json')),
    'tool/harness-adapters/hosts/local.json': fs.readFileSync(path.join(workspace, 'tool', 'harness-adapters', 'hosts', 'local.json')),
    'tool/team-group/registry.json': fs.readFileSync(path.join(workspace, 'tool', 'team-group', 'registry.json'))
  };
  const before = snapshot(workspace);
  const applied = applyEngineUpdate({ from: release, workspace, id: 't1' });
  assert.equal(applied.ok, true, JSON.stringify(applied));
  assert.equal(applied.applied, true);
  assert.equal(applied.id, 't1');
  assert.equal(applied.rollbackErrors.length, 0);
  assert.equal(fs.existsSync(path.join(workspace, '.sunmao', 'backup', 'engine-update-t1', 'manifest.json')), true);

  assert.equal(fs.readFileSync(path.join(workspace, 'tool', 'wf-kernel', 'kernel.py'), 'utf8'), '# kernel v2\n');
  assert.equal(fs.readFileSync(path.join(workspace, 'tool', 'wf-kernel', 'newfile.py'), 'utf8'), '# new in v2\n');
  assert.equal(fs.existsSync(path.join(workspace, 'tool', 'wf-kernel', 'stale.txt')), false);
  assert.equal(fs.readFileSync(path.join(workspace, 'tool', 'harness-adapters', 'presets', 'codex.json'), 'utf8'), '{"preset":"codex"}\n');
  assert.equal(fs.readFileSync(path.join(workspace, 'architecture-manager', 'src', 'runtime', 'cli_client.py'), 'utf8'), '# cli client v2\n');
  assert.equal(fs.existsSync(path.join(workspace, 'tool', 'private-pkg', 'manifest.json')), true);
  assert.equal(fs.existsSync(path.join(workspace, 'tool', 'skills', 'evil')), false);

  for (const [rel, bytes] of Object.entries(privateBefore)) {
    assert.deepEqual(fs.readFileSync(path.join(workspace, ...rel.split('/'))), bytes, `private file changed: ${rel}`);
  }
  // harness-adapters SHA256SUMS must stay consistent with the preserved custom host descriptor.
  const harnessDir = path.join(workspace, 'tool', 'harness-adapters');
  for (const line of fs.readFileSync(path.join(harnessDir, 'SHA256SUMS'), 'utf8').trim().split('\n')) {
    const index = line.indexOf('  ');
    const expected = line.slice(0, index);
    const rel = line.slice(index + 2);
    assert.equal(sha256(fs.readFileSync(path.join(harnessDir, ...rel.split('/')))), expected, `seal mismatch for ${rel}`);
  }
  const registry = JSON.parse(fs.readFileSync(path.join(workspace, 'tool', 'registry.json'), 'utf8'));
  const wfRow = registry.workflows.find((row) => row.id === 'wf-kernel');
  assert.equal(wfRow.sha256, sha256(fs.readFileSync(path.join(workspace, 'tool', 'wf-kernel', 'SHA256SUMS'))).slice(0, 12));
  assert.equal(registry.workflows.find((row) => row.id === 'private-flow').sha256, 'abcdefabcdef');
  assert.equal(registry.tools.find((row) => row.id === 'private-pkg').sha256, 'ffffffffffff');

  const rolledBack = rollbackEngineUpdate({ workspace, id: 't1' });
  assert.equal(rolledBack.ok, true, JSON.stringify(rolledBack));
  assert.deepEqual(rolledBack.rollbackErrors, []);
  assertSnapshotsEqual(snapshot(workspace), before);
});

test('applyEngineUpdate auto-rolls back on injected write failure and reports rollback errors explicitly', t => {
  const release = buildRelease(t);
  const workspace = buildWorkspace(t);
  const before = snapshot(workspace);
  let failed = false;
  const writeFile = (target, data) => {
    if (!failed && target.endsWith(path.join('tool', 'wf-kernel', 'manifest.json'))) {
      failed = true;
      throw Object.assign(new Error('SIMULATED_DISK_FAILURE'), { code: 'EIO' });
    }
    writeAtomicFile(target, data);
  };
  const failedApply = applyEngineUpdate({ from: release, workspace, id: 'fail1', writeFile });
  assert.equal(failedApply.ok, false);
  assert.equal(failedApply.applied, false);
  assert.equal(failedApply.errors[0].code, 'ENGINE_UPDATE_APPLY_FAILED');
  assert.deepEqual(failedApply.rollbackErrors, []);
  assertSnapshotsEqual(snapshot(workspace), before);

  const clean = buildWorkspace(t);
  const applied = applyEngineUpdate({ from: release, workspace: clean, id: 'rb-fail' });
  assert.equal(applied.ok, true);
  const brokenRollback = rollbackEngineUpdate({
    workspace: clean,
    id: 'rb-fail',
    writeFile: () => { throw Object.assign(new Error('ROLLBACK_WRITE_DENIED'), { code: 'EACCES' }); }
  });
  assert.equal(brokenRollback.ok, false);
  assert.equal(brokenRollback.error, 'ROLLBACK_FAILED');
  assert.ok(brokenRollback.rollbackErrors.length > 0);
  for (const item of brokenRollback.rollbackErrors) {
    assert.equal(typeof item.path, 'string');
    assert.equal(item.code, 'EACCES');
  }
});

test('engine-update CLI dry-run, apply and rollback are wired', t => {
  const release = buildRelease(t);
  const workspace = buildWorkspace(t);
  const before = snapshot(workspace);
  const planRun = spawnSync(process.execPath, [scriptPath, '--from', release, '--workspace', workspace], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(planRun.status, 0, planRun.stderr + planRun.stdout);
  const plan = JSON.parse(planRun.stdout);
  assert.equal(plan.ok, true);
  assert.equal(plan.apply, false);

  const applyRun = spawnSync(process.execPath, [scriptPath, '--from', release, '--workspace', workspace, '--apply', '--id', 'cli1'], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(applyRun.status, 0, applyRun.stderr + applyRun.stdout);
  assert.equal(JSON.parse(applyRun.stdout).ok, true);

  const rollbackRun = spawnSync(process.execPath, [scriptPath, '--workspace', workspace, '--rollback', 'cli1'], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(rollbackRun.status, 0, rollbackRun.stderr + rollbackRun.stdout);
  assert.equal(JSON.parse(rollbackRun.stdout).ok, true);
  assertSnapshotsEqual(snapshot(workspace), before);
});
