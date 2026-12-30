import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

test('five shell transactions use only disposable workspaces and homes', () => {
  const script = fileURLToPath(new URL('./support/harness_adapters.py', import.meta.url));
  const result = spawnSync('python', ['-B', script, '-v'], {
    encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' }, timeout: 120000
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr + result.stdout);
});

test('legacy unified call cannot route a request or create a run', () => {
  const workspace = fileURLToPath(new URL('../../', import.meta.url));
  const root = mkdtempSync(join(tmpdir(), 'kernel-retirement-'));
  try {
    const request = join(root, 'request.json');
    const runs = join(root, 'runs');
    const projects = join(root, 'projects');
    const invoke = (script, ...args) => spawnSync('python', ['-B', join(workspace, 'tool', script), ...args], {
      cwd: root, encoding: 'utf8', env: { ...process.env, AI_ROOT: workspace, PYTHONUTF8: '1' }, timeout: 15000
    });
    for (const kind of ['run', 'pipeline', 'team']) {
      writeFileSync(request, JSON.stringify({
        schema: 'ai-call/v1', kind, project: 'retirement-negative-test',
        target: 'expert-task', input: { runsRoot: runs }
      }));
      const rejected = invoke('wf-kernel/kernel.py', 'call', '--request', request,
        '--state-root', projects, '--end', 'codex');
      assert.ifError(rejected.error);
      assert.equal(rejected.status, 2, rejected.stderr);
      assert.match(rejected.stderr, /invalid choice: 'call'/);
      assert.equal(rejected.stdout, '');
      assert.deepEqual(readdirSync(root), ['request.json']);
    }
    const response = invoke('environment-bridge/bridge.py', 'call', '--request', request, '--end', 'codex');
    assert.ifError(response.error);
    assert.notEqual(response.status, 0);
    const result = JSON.parse(response.stdout);
    assert.equal(result.ok, false);
    assert.equal(result.machine.error.code, 'VERSION_CONFLICT');
    for (const name of ['dispatch', 'pipeline']) {
      const help = invoke('wf-kernel/kernel.py', name, '--help');
      assert.ifError(help.error);
      assert.equal(help.status, 0, help.stderr);
      assert.ok(help.stdout.includes('kernel.py ' + name));
    }
    const retiredTeam = invoke('wf-kernel/kernel.py', 'team', '--help');
    assert.ifError(retiredTeam.error);
    assert.equal(retiredTeam.status, 2, retiredTeam.stderr);
    assert.match(retiredTeam.stderr, /invalid choice: 'team'/);
    assert.deepEqual(readdirSync(root), ['request.json']);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
