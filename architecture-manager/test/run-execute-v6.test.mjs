// P2/P3 regressions for the real run executor. The process runner is injected so
// every negative path is deterministic; the default production runner remains
// runOwnedProcess (Windows Job Object) and is exercised by the Electron harness.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { startRun } from '../src/domains/runs/execute.mjs';

const roots = [];
after(() => { for (const root of roots) { try { fs.rmSync(root, { recursive: true, force: true }); } catch { /* best effort */ } } });

function workspace({ prompt = false, stopFails = false, cancelExecute = false, pythonOutside = false } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-start-run-'));
  roots.push(root);
  const platform = path.join(root, 'demo');
  const runtime = path.join(platform, 'runtime');
  const runs = path.join(runtime, 'runs');
  const release = path.join(root, 'tool', 'wf-runner', 'versions', '1.0.0');
  const bridgeDir = path.join(platform, 'bridge');
  const python = pythonOutside ? path.join(root, 'outside', 'python.exe') : path.join(runtime, 'env', 'Scripts', 'python.exe');
  for (const directory of [runs, release, bridgeDir, path.dirname(python)]) fs.mkdirSync(directory, { recursive: true });
  fs.writeFileSync(path.join(release, 'cli.py'), '# fake runner\n', 'utf8');
  fs.writeFileSync(python, 'fake python\n', 'utf8');
  const config = path.join(bridgeDir, 'demo-config.json');
  fs.writeFileSync(config, JSON.stringify({ platform: 'demo', runner: release, runsRoot: runs }), 'utf8');
  fs.writeFileSync(path.join(platform, 'bridge.json'), JSON.stringify({
    schema: 'ai-platform-bridge/v1.1',
    platform: 'demo',
    shared: { readOnly: true },
    runner: { enabled: true, config, release, python, version: '1.0.0' }
  }), 'utf8');
  const runRootFor = (runId) => path.join(runs, runId);
  const processRunner = async ({ args }) => {
    if (args.includes('--execute')) {
      if (cancelExecute) return { stdout: '', stderr: '', exitCode: 125, cancelled: true, timedOut: false };
      const runRoot = runRootFor(args[args.indexOf('--execute') + 1]);
      fs.mkdirSync(path.join(runRoot, 'processes', 'inspect', 'stage'), { recursive: true });
      fs.writeFileSync(path.join(runRoot, 'processes', 'inspect', 'stage', 'result.json'), JSON.stringify({ exitCode: 0, processTreeEnded: true }), 'utf8');
      return { stdout: JSON.stringify({ processTreeEnded: true, exitCode: 0 }) + '\n', stderr: '', exitCode: 0, cancelled: false, timedOut: false };
    }
    const requestPath = args[args.indexOf('--request') + 1];
    const request = JSON.parse(fs.readFileSync(requestPath, 'utf8'));
    const runRoot = runRootFor(request.runId);
    const statePath = path.join(runRoot, 'state.json');
    const state = () => fs.existsSync(statePath) ? JSON.parse(fs.readFileSync(statePath, 'utf8')) : null;
    const response = (result = null, error = null) => ({
      schemaVersion: request.schemaVersion,
      kind: 'response',
      requestId: request.requestId,
      operation: request.operation,
      runId: request.runId,
      ok: !error,
      ...(error ? { error } : { result })
    });
    if (request.operation === 'prepare') {
      fs.mkdirSync(runRoot, { recursive: true });
      fs.writeFileSync(statePath, JSON.stringify({ status: 'prepared', stateRevision: 1 }), 'utf8');
      return { stdout: JSON.stringify(response({ lockSha256: 'abc123', state: { status: 'prepared', stateRevision: 1 } })) + '\n', stderr: '', exitCode: 0, cancelled: false, timedOut: false };
    }
    if (request.operation === 'next') {
      const current = state();
      fs.writeFileSync(statePath, JSON.stringify({ status: 'waiting-for-input', stateRevision: current.stateRevision + 1 }), 'utf8');
      const task = prompt ? { stageId: 'intake', action: 'prompt' } : { stageId: 'inspect', action: 'script' };
      return { stdout: JSON.stringify(response({ task })) + '\n', stderr: '', exitCode: 0, cancelled: false, timedOut: false };
    }
    if (request.operation === 'status') {
      return { stdout: JSON.stringify(response({ state: state() })) + '\n', stderr: '', exitCode: 0, cancelled: false, timedOut: false };
    }
    if (request.operation === 'stop') {
      if (stopFails) return { stdout: JSON.stringify(response(null, { code: 'STOP_FAILED', message: 'stop rejected' })) + '\n', stderr: '', exitCode: 0, cancelled: false, timedOut: false };
      const current = state();
      fs.writeFileSync(statePath, JSON.stringify({ status: 'stopped', stateRevision: current.stateRevision + 1 }), 'utf8');
      return { stdout: JSON.stringify(response({ state: { status: 'stopped', stateRevision: current.stateRevision + 1 } })) + '\n', stderr: '', exitCode: 0, cancelled: false, timedOut: false };
    }
    throw new Error('unexpected operation ' + request.operation);
  };
  return { root, platform, processRunner };
}

function input(root, extra = {}) {
  return {
    workspaceRoot: root,
    platformId: 'demo',
    target: { mode: 'workflow', id: 'repo-lint', version: '0.7.0' },
    parameters: { scope: 'live', select: 'workflow:repo-lint@0.7.0' },
    confirmation: {
      confirmed: true,
      acknowledgedWrite: true,
      acknowledgedSingleStage: true,
      platformId: 'demo',
      workflowId: 'repo-lint',
      version: '0.7.0'
    },
    ...extra
  };
}

test('script success requires exit 0, process tree ended and stopped state', async () => {
  const fixture = workspace();
  const result = await startRun(input(fixture.root), { processRunner: fixture.processRunner });
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.equal(result.stageExecuted, true);
  assert.equal(result.stopped, true);
  assert.equal(result.runStatus, 'stopped');
  assert.equal(result.stageStatus, 'executed');
  assert.equal(result.writePerformed, true);
});

test('missing or mismatched confirmation fails before any write', async () => {
  const fixture = workspace();
  const missing = input(fixture.root);
  delete missing.confirmation;
  const result = await startRun(missing, { processRunner: fixture.processRunner });
  assert.equal(result.ok, false);
  assert.equal(result.error.code, 'RUN_CONFIRMATION_REQUIRED');
  assert.equal(result.writePerformed, false);
  assert.equal(fs.existsSync(path.join(fixture.platform, 'runtime', 'runs', 'run-1')), false);
});

test('prompt stage is refused and the prepared run is stopped', async () => {
  const fixture = workspace({ prompt: true });
  const result = await startRun(input(fixture.root), { processRunner: fixture.processRunner });
  assert.equal(result.ok, false);
  assert.equal(result.error.code, 'RUN_STAGE_NOT_SCRIPT');
  assert.equal(result.stageDispatched, false);
  assert.equal(result.writePerformed, true);
  assert.equal(result.stopped, true);
  assert.equal(result.stageStatus, 'rejected');
});

test('stop rejection is not reported as success', async () => {
  const fixture = workspace({ stopFails: true });
  const result = await startRun(input(fixture.root), { processRunner: fixture.processRunner });
  assert.equal(result.ok, false);
  assert.equal(result.error.code, 'RUN_STOP_FAILED');
  assert.equal(result.stageExecuted, true);
  assert.equal(result.stopped, false);
  assert.equal(result.stageStatus, 'cleanup-failed');
});

test('cancelled execution is distinguished and still cleaned up', async () => {
  const fixture = workspace({ cancelExecute: true });
  const result = await startRun(input(fixture.root), { processRunner: fixture.processRunner });
  assert.equal(result.ok, false);
  assert.equal(result.error.code, 'RUN_CANCELLED');
  assert.equal(result.cancelled, true);
  assert.equal(result.stageDispatched, true);
  assert.equal(result.stopped, true);
  assert.equal(result.stageStatus, 'cancelled');
});

test('python outside the platform runtime fails closed', async () => {
  const fixture = workspace({ pythonOutside: true });
  const result = await startRun(input(fixture.root), { processRunner: fixture.processRunner });
  assert.equal(result.ok, false);
  assert.equal(result.error.code, 'RUNNER_PYTHON_OUTSIDE_PLATFORM');
  assert.equal(result.writePerformed, false);
});
