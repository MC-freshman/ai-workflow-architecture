import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  planPythonBootstrap,
  applyPythonBootstrap,
  parseLockfile,
  probePython,
  venvPythonPath
} from '../scripts/bootstrap-python.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const scriptPath = path.join(managerRoot, 'scripts', 'bootstrap-python.mjs');
const HASH_A = 'a'.repeat(64);
const HASH_B = 'b'.repeat(64);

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

function lockText() {
  return [
    '# hash-pinned fixture',
    'packaging==25.0 \\',
    `    --hash=sha256:${HASH_A}`,
    `jsonschema==4.25.1 --hash=sha256:${HASH_B}`,
    ''
  ].join('\n');
}

function fixtureWorkspace(t) {
  const root = tempRoot(t, 'bootstrap-python-');
  put(root, 'tool/wf-runner/requirements.lock.txt', lockText());
  return root;
}

function mockSpawn({ root, pipExit = 0, versions = { 'packaging': '25.0', 'jsonschema': '4.25.1' }, probeVersion = [3, 9, 13], probeExecutable } = {}) {
  const calls = [];
  const spawn = (command, args) => {
    calls.push({ command, args: [...args] });
    if (args.some((arg) => String(arg).includes('sys.version_info'))) {
      return {
        status: 0,
        stdout: `${JSON.stringify({ version: probeVersion, executable: probeExecutable || path.join(root, 'tool-python', 'python.exe') })}\n`,
        stderr: ''
      };
    }
    if (args.includes('venv')) {
      const venvDir = args[args.length - 1];
      const python = venvPythonPath(venvDir);
      fs.mkdirSync(path.dirname(python), { recursive: true });
      fs.writeFileSync(python, 'fixture');
      return { status: 0, stdout: '', stderr: '' };
    }
    if (args.includes('install')) {
      return { status: pipExit, stdout: '', stderr: pipExit === 0 ? '' : 'pip boom' };
    }
    if (args.some((arg) => String(arg).includes('importlib.metadata'))) {
      const names = JSON.parse(args[args.length - 1]);
      const out = {};
      for (const name of names) out[name] = versions[name] ?? null;
      return { status: 0, stdout: `${JSON.stringify(out)}\n`, stderr: '' };
    }
    return { status: 1, stdout: '', stderr: `unexpected command ${command} ${args.join(' ')}` };
  };
  return { spawn, calls };
}

test('parseLockfile extracts exact pinned versions and refuses missing hashes', () => {
  const parsed = parseLockfile(lockText());
  assert.equal(parsed.exactPins, true);
  assert.equal(parsed.allHashed, true);
  assert.deepEqual(parsed.requirements, [
    { name: 'packaging', version: '25.0', hashes: [HASH_A], hashed: true },
    { name: 'jsonschema', version: '4.25.1', hashes: [HASH_B], hashed: true }
  ]);
  const unpinned = parseLockfile('packaging>=25.0 --hash=sha256:' + HASH_A + '\n');
  assert.equal(unpinned.exactPins, false);
  const unhashed = parseLockfile('packaging==25.0\n');
  assert.equal(unhashed.exactPins, true);
  assert.equal(unhashed.allHashed, false);
});

test('probePython rejects WindowsApps aliases and Python older than 3.9', t => {
  const root = tempRoot(t, 'bootstrap-probe-');
  const windowsApps = mockSpawn({ root, probeExecutable: 'C:\\Users\\example\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe' });
  const rejected = probePython({ python: 'python', spawn: windowsApps.spawn, env: {} });
  assert.equal(rejected.selected, null);
  assert.equal(rejected.probed[0].error, 'WINDOWSAPPS_ALIAS');

  const old = mockSpawn({ root, probeVersion: [3, 8, 18] });
  const tooOld = probePython({ python: 'python', spawn: old.spawn, env: {} });
  assert.equal(tooOld.selected, null);
  assert.equal(tooOld.probed[0].error, 'PYTHON_TOO_OLD');

  const good = mockSpawn({ root, probeVersion: [3, 11, 7] });
  const selected = probePython({ python: 'python', spawn: good.spawn, env: {} });
  assert.equal(selected.selected.version, '3.11.7');
});

test('planPythonBootstrap is a zero-write dry-run with a hash-pinned venv pip command', t => {
  const workspace = fixtureWorkspace(t);
  const { spawn, calls } = mockSpawn({ root: workspace });
  const plan = planPythonBootstrap({ root: workspace, python: 'python', spawn, env: {} });
  assert.equal(plan.ok, true, JSON.stringify(plan.errors));
  assert.equal(plan.mode, 'dry-run');
  assert.equal(plan.apply, false);
  assert.equal(fs.existsSync(path.join(workspace, '.sunmao')), false, 'dry-run must not write');
  const install = plan.actions.find((item) => item.name === 'install-requirements');
  assert.equal(install.command, venvPythonPath(plan.venvDir));
  assert.deepEqual(install.args.slice(0, 5), ['-m', 'pip', 'install', '--no-cache-dir', '--require-hashes']);
  assert.equal(install.args.includes('-r'), true);
  assert.equal(install.args.at(-1), plan.lockFile);
  assert.equal(calls.length, 1);

  const missing = planPythonBootstrap({ root: workspace, python: 'python', spawn: mockSpawn({ root: workspace, pipExit: 1 }).spawn, env: {}, lockFile: path.join(workspace, 'missing.lock.txt') });
  assert.equal(missing.ok, false);
  assert.ok(missing.errors.some((item) => item.code === 'LOCKFILE_NOT_FOUND'));
});

test('applyPythonBootstrap installs only inside .sunmao/venv, reports exact versions, and is idempotent', t => {
  const workspace = fixtureWorkspace(t);
  const mock = mockSpawn({ root: workspace });
  const report = applyPythonBootstrap({ root: workspace, python: 'python', spawn: mock.spawn, env: {}, platform: process.platform });
  assert.equal(report.ok, true, JSON.stringify(report.errors));
  assert.equal(report.exitCode, 0);
  assert.deepEqual(report.installed, [
    { name: 'packaging', expected: '25.0', version: '25.0', ok: true },
    { name: 'jsonschema', expected: '4.25.1', version: '4.25.1', ok: true }
  ]);
  assert.deepEqual(report.missing, []);
  const venvPython = venvPythonPath(report.venvDir);
  assert.equal(fs.existsSync(venvPython), true);
  const pipCalls = mock.calls.filter((call) => call.args.includes('install'));
  assert.equal(pipCalls.length, 1);
  assert.equal(pipCalls[0].command, venvPython, 'pip must run from the workspace venv, never system Python');
  assert.ok(pipCalls[0].args.includes('--require-hashes'));
  assert.equal(pipCalls[0].command === mock.calls[0].command, false);
  assert.ok(mock.calls.some((call) => call.args.includes('venv') && call.args.at(-1) === report.venvDir));

  const second = applyPythonBootstrap({ root: workspace, python: 'python', spawn: mock.spawn, env: {}, platform: process.platform });
  assert.equal(second.ok, true, JSON.stringify(second.errors));
  assert.equal(second.steps.some((step) => step.name === 'install-requirements' && step.status === 'skipped-already-satisfied'), true);
  assert.equal(mock.calls.filter((call) => call.args.includes('install')).length, 1, 'idempotent apply must not reinstall');
});

test('applyPythonBootstrap fails closed on pip failure and version mismatch', t => {
  const workspace = fixtureWorkspace(t);
  const failed = applyPythonBootstrap({ root: workspace, python: 'python', spawn: mockSpawn({ root: workspace, pipExit: 2 }).spawn, env: {} });
  assert.equal(failed.ok, false);
  assert.equal(failed.exitCode, 2);
  assert.ok(failed.errors.some((item) => item.code === 'PIP_INSTALL_FAILED'));
  assert.equal(failed.installed.length, 0);

  const mismatchWorkspace = fixtureWorkspace(t);
  const mismatch = applyPythonBootstrap({
    root: mismatchWorkspace,
    python: 'python',
    spawn: mockSpawn({ root: mismatchWorkspace, versions: { packaging: '25.0', jsonschema: '4.24.0' } }).spawn,
    env: {}
  });
  assert.equal(mismatch.ok, false);
  assert.equal(mismatch.exitCode, 1);
  assert.ok(mismatch.errors.some((item) => item.code === 'INSTALLED_VERSION_MISMATCH'));
  assert.deepEqual(mismatch.missing, [{ name: 'jsonschema', expected: '4.25.1', actual: '4.24.0' }]);
});

test('bootstrap-python CLI defaults to dry-run JSON and writes nothing', t => {
  const workspace = fixtureWorkspace(t);
  const python = process.env.ARCHITECTURE_MANAGER_TEST_PYTHON || 'python';
  const run = spawnSync(process.execPath, [scriptPath, '--root', workspace, '--python', python], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(run.status, 0, run.stderr + run.stdout);
  const report = JSON.parse(run.stdout);
  assert.equal(report.ok, true, JSON.stringify(report));
  assert.equal(report.mode, 'dry-run');
  assert.equal(report.apply, false);
  assert.equal(fs.existsSync(path.join(workspace, '.sunmao')), false);
  assert.ok(report.actions.some((item) => item.name === 'install-requirements'));
});
