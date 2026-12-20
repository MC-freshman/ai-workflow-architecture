// Execute exactly one claimed script stage through the platform's pinned wf-runner.
// This is a command with explicit acknowledgement, not a configuration transaction.
// Prompt stages and every failure path are stopped best-effort; success requires a
// stopped run and a completed process tree. No model call is made by this module.
import { randomUUID } from 'node:crypto';
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  rmSync,
  statSync,
  writeFileSync
} from 'node:fs';
import path from 'node:path';
import { runOwnedProcess } from '../../core/owned-process.mjs';

const PROTOCOL = 'ai-run-protocol/v1.1';
const PROTOCOLS = new Set([PROTOCOL, 'ai-run-protocol/v1.2', 'ai-run-protocol/v1.3']);
const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const SEMVER = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/;
const RESULT_SCHEMA = 'architecture-manager-start-run/v2';
const ENV_ALLOW = new Set([
  'PATH', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'PATHEXT', 'OS',
  'TEMP', 'TMP', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMDATA',
  'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS', 'LANG', 'LC_ALL',
  'WSLENV', 'WSL_DISTRO_NAME', 'WSL_INTEROP'
]);

function coded(code, message) {
  return Object.assign(new Error(message), { code });
}

function fail(code, message, extra = {}) {
  return {
    schema: RESULT_SCHEMA,
    ok: false,
    error: { code, message },
    cancelled: code === 'RUN_CANCELLED',
    ...extra
  };
}

function readJson(file) {
  return JSON.parse(readFileSync(file, 'utf8'));
}

function canonical(target) {
  let current = path.resolve(target);
  const tail = [];
  while (!existsSync(current)) {
    const parent = path.dirname(current);
    if (parent === current) break;
    tail.unshift(path.basename(current));
    current = parent;
  }
  const base = realpathSync(current);
  return path.resolve(base, ...tail);
}

function assertInside(root, target, code) {
  const relative = path.relative(canonical(root), canonical(target));
  if (relative === '..' || relative.startsWith('..' + path.sep) || path.isAbsolute(relative)) {
    throw coded(code, 'path escapes its declared root');
  }
}

function existingFile(target, code) {
  if (typeof target !== 'string' || !path.isAbsolute(target) || !existsSync(target) || !statSync(target).isFile()) {
    throw coded(code, 'required file is missing or not a file');
  }
  return canonical(target);
}

function existingDirectory(target, code) {
  if (typeof target !== 'string' || !path.isAbsolute(target) || !existsSync(target) || !statSync(target).isDirectory()) {
    throw coded(code, 'required directory is missing or not a directory');
  }
  return canonical(target);
}

function normalizeInput(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw coded('RUN_INPUT_REQUIRED', 'input object is required');
  if (typeof input.workspaceRoot !== 'string' || !path.isAbsolute(input.workspaceRoot)) {
    throw coded('WORKSPACE_REQUIRED', 'workspaceRoot must be an absolute path');
  }
  const platformId = input.platformId;
  if (!SAFE_ID.test(platformId || '')) throw coded('PLATFORM_ID_INVALID', 'platformId is invalid');
  const target = input.target;
  if (!target || target.mode !== 'workflow') throw coded('RUN_TARGET_MODE_UNSUPPORTED', 'only workflow targets are supported');
  if (!SAFE_ID.test(target.id || '')) throw coded('RUN_TARGET_ID_REQUIRED', 'workflow id is invalid');
  if (!SEMVER.test(target.version || '')) throw coded('RUN_TARGET_VERSION_INVALID', 'an exact semantic version is required');
  const parameters = input.parameters ?? {};
  if (!parameters || typeof parameters !== 'object' || Array.isArray(parameters)) throw coded('RUN_PARAMETERS_INVALID', 'parameters must be an object');
  if (Buffer.byteLength(JSON.stringify(parameters)) > 262144) throw coded('RUN_PARAMETERS_TOO_LARGE', 'parameters exceed 256 KiB');
  const confirmation = input.confirmation;
  if (!confirmation || confirmation.confirmed !== true || confirmation.acknowledgedWrite !== true || confirmation.acknowledgedSingleStage !== true) {
    throw coded('RUN_CONFIRMATION_REQUIRED', 'explicit write and single-stage acknowledgement is required');
  }
  if (confirmation.platformId !== platformId || confirmation.workflowId !== target.id || confirmation.version !== target.version) {
    throw coded('RUN_CONFIRMATION_MISMATCH', 'confirmation does not match platform, workflow and version');
  }
  const runId = input.runId || `manager-${Date.now()}-${randomUUID()}`;
  if (!SAFE_ID.test(runId)) throw coded('RUN_ID_INVALID', 'runId is invalid');
  return {
    workspaceRoot: canonical(input.workspaceRoot),
    platformId,
    target: { mode: 'workflow', id: target.id, version: target.version },
    parameters,
    runId
  };
}

function platformRunner(workspaceRoot, platformId) {
  const platformRoot = canonical(path.join(workspaceRoot, platformId));
  assertInside(workspaceRoot, platformRoot, 'PLATFORM_ROOT_ESCAPED');
  const bridgePath = existingFile(path.join(platformRoot, 'bridge.json'), 'PLATFORM_BRIDGE_MISSING');
  const bridge = readJson(bridgePath);
  if (bridge.platform !== platformId) throw coded('PLATFORM_ID_MISMATCH', 'bridge platform does not match the selected platform');
  if (bridge.shared?.readOnly !== true) throw coded('SHARED_READ_ONLY_REQUIRED', 'shared registries must be declared read-only');
  const runner = bridge.runner;
  if (!runner || runner.enabled !== true) throw coded('RUNNER_NOT_ENABLED', 'runner.enabled must be true');
  const anchored = (value) => typeof value === 'string' && value ? (path.isAbsolute(value) ? value : path.resolve(workspaceRoot, value)) : value;
  const config = existingFile(anchored(runner.config), 'RUNNER_CONFIG_MISSING');
  const release = existingDirectory(anchored(runner.release), 'RUNNER_RELEASE_MISSING');
  const python = existingFile(anchored(runner.python), 'RUNNER_PYTHON_MISSING');
  assertInside(path.join(platformRoot, 'bridge'), config, 'RUNNER_CONFIG_OUTSIDE_PLATFORM');
  assertInside(path.join(workspaceRoot, 'tool', 'wf-runner'), release, 'RUNNER_RELEASE_OUTSIDE_SHARED_TOOL');
  assertInside(path.join(platformRoot, 'runtime'), python, 'RUNNER_PYTHON_OUTSIDE_PLATFORM');
  const cli = existingFile(path.join(release, 'cli.py'), 'RUNNER_CLI_MISSING');
  const runnerConfig = readJson(config);
  if (runnerConfig.platform !== platformId) throw coded('RUNNER_CONFIG_PLATFORM_MISMATCH', 'runner config platform mismatch');
  if (canonical(anchored(runnerConfig.runner)) !== release) throw coded('RUNNER_RELEASE_MISMATCH', 'bridge and runner config select different releases');
  const runsRoot = canonical(anchored(runnerConfig.runsRoot || path.join(platformRoot, 'runtime', 'runs')));
  assertInside(path.join(platformRoot, 'runtime'), runsRoot, 'RUNS_ROOT_OUTSIDE_PLATFORM');
  const tmpRoot = path.join(platformRoot, 'runtime', 'tmp', 'manager-runs');
  assertInside(path.join(platformRoot, 'runtime'), tmpRoot, 'RUN_TMP_OUTSIDE_PLATFORM');
  mkdirSync(tmpRoot, { recursive: true });
  return { platformRoot, bridge, runner: { python, release, config, cli, runsRoot, tmpRoot } };
}

function cliEnvironment() {
  const env = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (value !== undefined && ENV_ALLOW.has(key.toUpperCase()) && key.toUpperCase() !== 'PATH') env[key] = value;
  }
  const pathKey = process.platform === 'win32' ? 'Path' : 'PATH';
  env[pathKey] = process.env.Path || process.env.PATH || '';
  env.PYTHONUTF8 = '1';
  env.PYTHONIOENCODING = 'utf-8';
  env.PYTHONDONTWRITEBYTECODE = '1';
  return env;
}

async function runProcess(runner, args, { cwd, scopeRoot, timeoutMs, registerCancel, processRunner = runOwnedProcess }) {
  const result = await processRunner({
    python: runner.python,
    executable: runner.python,
    args,
    cwd,
    scopeRoot,
    timeout: timeoutMs,
    env: cliEnvironment(),
    registerCancel
  });
  if (result.cancelled) throw coded('RUN_CANCELLED', 'runner process was cancelled');
  if (result.timedOut) throw coded('RUN_TIMEOUT', 'runner process exceeded its deadline');
  if (result.exitCode !== 0) {
    const response = parseLastJson(result.stdout);
    const error = coded('RUNNER_PROCESS_FAILED', `runner process exited ${result.exitCode}`);
    error.runnerCode = response?.error?.code || 'RUNNER_PROCESS_FAILED';
    error.runnerMessage = String(response?.error?.message || '').slice(0, 300);
    throw error;
  }
  return result;
}

function parseLastJson(output) {
  const line = String(output || '').trim().split(/\r?\n/).filter(Boolean).pop();
  if (!line) return null;
  try { return JSON.parse(line); } catch { return null; }
}

async function request({ runner, runId, operation, payload = {}, revision = null, idempotencyKey = null, timeoutMs, registerCancel, scopeRoot = null, processRunner = runOwnedProcess }) {
  const directory = mkdtempSync(path.join(runner.tmpRoot, 'request-'));
  const requestPath = path.join(directory, 'request.json');
  const requestId = `manager-${operation}-${randomUUID()}`;
  const body = {
    schemaVersion: PROTOCOL,
    kind: 'request',
    requestId,
    operation,
    runId,
    ...(idempotencyKey ? { idempotencyKey } : {}),
    ...(revision == null ? {} : { expectedStateRevision: revision }),
    payload
  };
  writeFileSync(requestPath, JSON.stringify(body) + '\n', { encoding: 'utf8', flag: 'wx' });
  try {
    const result = await runProcess(runner, ['-B', runner.cli, '--config', runner.config, '--request', requestPath], {
      cwd: directory,
      scopeRoot: scopeRoot || directory,
      timeoutMs,
      registerCancel,
      processRunner
    });
    const response = parseLastJson(result.stdout);
    if (!response || response.kind !== 'response' || typeof response.ok !== 'boolean') {
      throw coded('RUNNER_PROTOCOL_NO_RESPONSE', 'runner returned no valid response document');
    }
    if (!PROTOCOLS.has(response.schemaVersion) || response.requestId !== requestId || response.operation !== operation || response.runId !== runId) {
      throw coded('RUNNER_PROTOCOL_MISMATCH', 'runner response does not match the request identity');
    }
    return response;
  } finally {
    try { rmSync(directory, { recursive: true, force: true }); } catch { /* best-effort temp cleanup */ }
  }
}

function readRunState(runner, runId) {
  const runRoot = path.join(runner.runsRoot, runId);
  assertInside(runner.runsRoot, runRoot, 'RUN_ROOT_ESCAPED');
  const statePath = path.join(runRoot, 'state.json');
  if (!existsSync(statePath)) return { runRoot, state: null };
  return { runRoot, state: readJson(statePath) };
}

function readProcessResult(runRoot, stageId) {
  if (!SAFE_ID.test(stageId || '')) throw coded('RUN_STAGE_ID_INVALID', 'stage id is invalid');
  const candidates = [
    path.join(runRoot, 'processes', stageId, 'stage', 'result.json'),
    path.join(runRoot, 'processes', stageId, 'result.json')
  ];
  for (const file of candidates) {
    assertInside(runRoot, file, 'RUN_STAGE_RESULT_ESCAPED');
    if (existsSync(file)) {
      try { return readJson(file); } catch { return null; }
    }
  }
  return null;
}

async function stopRun({ runner, runId, runRoot, registerCancel, processRunner = runOwnedProcess }) {
  try {
    let run = readRunState(runner, runId);
    if (!run.state) {
      const status = await request({ runner, runId, operation: 'status', timeoutMs: 30000, registerCancel: () => {}, scopeRoot: runRoot, processRunner });
      if (status.ok && status.result?.state) run = { runRoot: run.runRoot, state: status.result.state };
    }
    if (!Number.isInteger(run.state?.stateRevision)) {
      return { attempted: false, ok: false, cleanupError: 'RUN_STATE_REVISION_MISSING', runStatus: run.state?.status || 'unknown' };
    }
    const response = await request({
      runner,
      runId,
      operation: 'stop',
      revision: run.state.stateRevision,
      idempotencyKey: `manager-stop-${runId}`,
      payload: { reason: 'manager startRun cleanup after one observed stage or failure' },
      timeoutMs: 120000,
      registerCancel: () => {},
      scopeRoot: runRoot,
      processRunner
    });
    const finalRun = readRunState(runner, runId);
    return {
      attempted: true,
      ok: response.ok === true && finalRun.state?.status === 'stopped',
      cleanupError: response.ok === true ? null : response.error?.code || 'RUN_STOP_REJECTED',
      runStatus: finalRun.state?.status || 'unknown'
    };
  } catch (error) {
    return { attempted: true, ok: false, cleanupError: error.code || 'RUN_STOP_FAILED', runStatus: 'unknown' };
  }
}

export async function startRun(input, { onProgress = () => {}, registerCancel = () => {}, timeoutMs = 900000, processRunner = runOwnedProcess } = {}) {
  let normalized;
  let platform;
  let prepared = false;
  let stageId = null;
  let stageDispatched = false;
  let stageExecuted = false;
  let exitCode = null;
  let processTreeEnded = false;
  let runRoot = null;
  let lockSha256 = null;
  const budget = Math.min(3600000, Math.max(1000, Number(timeoutMs) || 900000));
  const deadline = Date.now() + budget;
  const remaining = () => {
    const value = deadline - Date.now();
    if (value <= 0) throw coded('RUN_TIMEOUT', 'startRun exceeded its overall deadline');
    return value;
  };
  const notify = (update) => { try { onProgress(update); } catch { /* progress must not change execution semantics */ } };
  registerCancel(() => {});

  try {
    normalized = normalizeInput(input);
    platform = platformRunner(normalized.workspaceRoot, normalized.platformId);
    runRoot = path.join(platform.runner.runsRoot, normalized.runId);
    if (existsSync(runRoot)) throw coded('RUN_ALREADY_EXISTS', 'runId already exists; startRun never resumes an existing run');
  } catch (error) {
    return fail(error.code || 'RUN_INPUT_INVALID', String(error.message || error), {
      platformId: input?.platformId || null,
      target: input?.target || null,
      writePerformed: false,
      stageDispatched: false,
      stageExecuted: false,
      stopped: false
    });
  }

  const { runner } = platform;
  const { runId } = normalized;
  const context = () => ({
    runId,
    platformId: normalized.platformId,
    target: normalized.target,
    runRoot,
    lockSha256,
    stageId,
    stageDispatched,
    stageExecuted,
    exitCode,
    processTreeEnded,
    writePerformed: prepared
  });

  try {
    notify({ phase: 'prepare', runId, platformId: normalized.platformId, target: normalized.target });
    const preparedResponse = await request({
      runner,
      runId,
      operation: 'prepare',
      idempotencyKey: `manager-prepare-${runId}`,
      payload: {
        platform: normalized.platformId,
        parentRunId: null,
        target: normalized.target,
        parameters: normalized.parameters,
        inputSources: []
      },
      timeoutMs: remaining(),
      registerCancel,
      processRunner
    });
    if (!preparedResponse.ok) {
      return fail('RUN_PREPARE_REJECTED', preparedResponse.error?.code || 'prepare rejected', {
        ...context(),
        runnerCode: preparedResponse.error?.code || null
      });
    }
    prepared = true;
    lockSha256 = preparedResponse.result?.lockSha256 || null;
    const preparedState = preparedResponse.result?.state;
    if (!Number.isInteger(preparedState?.stateRevision)) throw coded('RUN_PREPARE_STATE_MISSING', 'prepare returned no state revision');
    runRoot = readRunState(runner, runId).runRoot;

    notify({ phase: 'claim', runId, stateRevision: preparedState.stateRevision });
    const claimed = await request({
      runner,
      runId,
      operation: 'next',
      revision: preparedState.stateRevision,
      idempotencyKey: `manager-next-${runId}`,
      timeoutMs: remaining(),
      registerCancel,
      scopeRoot: runRoot,
      processRunner
    });
    if (!claimed.ok) throw coded('RUN_CLAIM_REJECTED', claimed.error?.code || 'next rejected');
    const task = claimed.result?.task;
    stageId = task?.stageId || null;
    if (!SAFE_ID.test(stageId || '')) throw coded('RUN_STAGE_ID_INVALID', 'claimed stage id is invalid');
    if (task?.action !== 'script') {
      throw coded('RUN_STAGE_NOT_SCRIPT', 'startRun only executes a script stage; prompt stages require the host model');
    }

    stageDispatched = true;
    notify({ phase: 'execute', runId, stageId });
    const executed = await runProcess(runner, ['-B', runner.cli, '--config', runner.config, '--execute', runId], {
      cwd: runner.tmpRoot,
      scopeRoot: runRoot,
      timeoutMs: remaining(),
      registerCancel,
      processRunner
    });
    const processResult = parseLastJson(executed.stdout);
    const stageResult = readProcessResult(runRoot, stageId);
    exitCode = typeof stageResult?.exitCode === 'number' ? stageResult.exitCode : (typeof processResult?.exitCode === 'number' ? processResult.exitCode : null);
    processTreeEnded = stageResult?.processTreeEnded === true || processResult?.processTreeEnded === true;
    stageExecuted = exitCode === 0 && processTreeEnded;
    if (!stageExecuted) throw coded('RUN_STAGE_EXECUTION_FAILED', 'script stage did not exit 0 with a completed process tree');

    notify({ phase: 'stop', runId, stageId });
    const stop = await stopRun({ runner, runId, runRoot, registerCancel, processRunner });
    if (!stop.ok) {
      return fail('RUN_STOP_FAILED', 'stage executed but the run did not reach stopped', {
        ...context(),
        stageStatus: 'cleanup-failed',
        stopped: false,
        cleanupError: stop.cleanupError,
        runStatus: stop.runStatus
      });
    }
    return {
      schema: RESULT_SCHEMA,
      ok: true,
      ...context(),
      stageStatus: 'executed',
      stageExecuted: true,
      stopped: true,
      runStatus: 'stopped',
      writePerformed: true
    };
  } catch (error) {
    let cleanup = { attempted: false, ok: false, cleanupError: null, runStatus: 'unknown' };
    if (prepared) {
      notify({ phase: 'cleanup', runId, stageId });
      cleanup = await stopRun({ runner, runId, runRoot, registerCancel, processRunner });
    }
    return fail(error.code || 'RUN_EXECUTION_FAILED', String(error.message || error), {
      ...context(),
      stageStatus: error.code === 'RUN_CANCELLED' ? 'cancelled' : (stageExecuted ? 'cleanup-failed' : (stageDispatched ? 'failed' : 'rejected')),
      stopped: cleanup.ok,
      cleanupAttempted: cleanup.attempted,
      cleanupError: cleanup.cleanupError,
      runStatus: cleanup.runStatus,
      runnerCode: error.runnerCode || null,
      runnerMessage: error.runnerMessage || null
    });
  }
}
