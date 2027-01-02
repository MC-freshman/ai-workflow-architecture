// Artifact-level smoke (裁定 D6, 2026-12-07): launches the PACKAGED artifact, reads ui:version back
// through the real preload IPC, and proves the workspace scan is ready. Source-level Electron smoke
// stays in test/electron-smoke.test.mjs; this one judges the bytes that ship.
// Runs under Node (not Electron) and drives the packaged app over CDP with built-in fetch/WebSocket
// (zero new dependencies, same pattern as test/electron-smoke.test.mjs).
// The filename matches the scripts/ exclusion in generate-module-registry.mjs
// (/^electron-.*-check\.mjs$/): opt-in verification harness, not a product gate module, so registry
// counts stay unchanged. Read-only: temp userData, hidden window, process tree killed in finally.
//
// usage: node scripts/electron-artifact-check.mjs [--artifact <exe>] [--workspace <root>]
//        [--expect-version <semver>] [--out <evidence.json>] [--timeout <ms>]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const argv = process.argv.slice(2);
const read = (flag, fallback) => {
  const index = argv.indexOf(flag);
  return index >= 0 && argv[index + 1] ? argv[index + 1] : fallback;
};
const outFile = read('--out', null);
const timeoutMs = Number(read('--timeout', '180000'));
const artifact = path.resolve(read('--artifact', path.join(managerRoot, 'release', 'win-unpacked', 'Sunmao.exe')));
const workspace = path.resolve(read('--workspace', path.resolve(managerRoot, '..')));
const expectedVersion = read('--expect-version', JSON.parse(fs.readFileSync(path.join(managerRoot, 'package.json'), 'utf8')).version);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const samePath = (left, right) => {
  const a = path.resolve(left);
  const b = path.resolve(right);
  return process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b;
};
const deadline = Date.now() + timeoutMs;

const evidence = {
  schema: 'architecture-manager-artifact-smoke/v1',
  recordedAt: new Date().toISOString(),
  ok: false,
  artifact,
  workspace,
  expectedVersion,
  checks: { launched: false, uiVersion: false, scanReady: false },
  observed: {},
  failure: null
};
const fail = (code, detail) => { evidence.failure = code + (detail ? ': ' + String(detail).slice(0, 400) : ''); };
let child = null;
let socket = null;
let userData = null;

try {
  if (!fs.existsSync(artifact)) fail('ARTIFACT_MISSING', artifact);
  else if (!fs.existsSync(workspace) || !fs.statSync(workspace).isDirectory()) fail('WORKSPACE_MISSING', workspace);
  else {
    userData = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-artifact-smoke-'));
    // Electron-hosted agent shells leak ELECTRON_RUN_AS_NODE=1, which makes the packaged app start as Node.js and fail with "bad option: --disable-gpu".
    const childEnv = { ...process.env };
    delete childEnv.ELECTRON_RUN_AS_NODE;
    child = spawn(artifact, ['--disable-gpu', '--remote-debugging-port=0', `--user-data-dir=${userData}`], {
      env: { ...childEnv, ARCHITECTURE_MANAGER_TEST_HIDDEN: '1', ARCHITECTURE_MANAGER_WORKSPACE: workspace },
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true
    });
    let stderr = '';
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.stdout.on('data', () => { /* drained, never parsed */ });
    let exited = false;
    let exitCode = null;
    child.once('exit', (code) => { exited = true; exitCode = code; });
    let port = null;
    let devtoolsHost = '127.0.0.1';
    while (Date.now() < deadline && port === null && !exited) {
      const match = stderr.match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) {
        try {
          const url = new URL(match[1]);
          port = Number(url.port);
          devtoolsHost = url.hostname === 'localhost' ? '127.0.0.1' : url.hostname;
        } catch { /* keep waiting */ }
      }
      if (port === null) await sleep(200);
    }
    if (exited) fail('ARTIFACT_EXITED', 'exit=' + exitCode + ' ' + stderr.slice(-300));
    else if (port === null) fail('NO_DEVTOOLS_PORT', stderr.slice(-400));
    else {
      let target = null;
      while (Date.now() < deadline && !target && !exited) {
        try {
          const list = await (await fetch(`http://${devtoolsHost}:${port}/json/list`)).json();
          target = list.find((row) => row.type === 'page' && row.url.includes('index.html')) || null;
        } catch { /* not up yet */ }
        if (!target) await sleep(300);
      }
      if (exited) fail('ARTIFACT_EXITED', 'exit=' + exitCode + ' ' + stderr.slice(-300));
      else if (!target) fail('NO_PAGE_TARGET', 'no page target on port ' + port);
      else {
        evidence.checks.launched = true;
        evidence.observed.pageUrl = target.url;
        socket = new WebSocket(target.webSocketDebuggerUrl);
        await new Promise((resolve, reject) => {
          const timer = setTimeout(() => reject(Error('CDP_OPEN_TIMEOUT')), 15000);
          socket.onopen = () => { clearTimeout(timer); resolve(); };
          socket.onerror = () => { clearTimeout(timer); reject(Error('CDP_OPEN_FAILED')); };
        });
        let seq = 0;
        const pending = new Map();
        socket.onmessage = (event) => {
          const message = JSON.parse(event.data);
          if (!message.id || !pending.has(message.id)) return;
          const { resolve, reject } = pending.get(message.id);
          pending.delete(message.id);
          if (message.error) reject(Error(message.error.message)); else resolve(message.result);
        };
        const send = (method, params = {}) => new Promise((resolve, reject) => {
          const id = ++seq;
          const timer = setTimeout(() => { if (pending.has(id)) { pending.delete(id); reject(Error('CDP_TIMEOUT:' + method)); } }, 30000);
          pending.set(id, {
            resolve: (value) => { clearTimeout(timer); resolve(value); },
            reject: (error) => { clearTimeout(timer); reject(error); }
          });
          socket.send(JSON.stringify({ id, method, params }));
        });
        const evaluate = async (expression) => {
          const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
          if (result.exceptionDetails) throw Error('EVAL_FAIL:' + JSON.stringify(result.exceptionDetails).slice(0, 300));
          return result.result?.value;
        };
        let bridge = false;
        while (Date.now() < deadline && !bridge && !exited) {
          bridge = await evaluate('typeof window.architectureManager === "object"') === true;
          if (!bridge) await sleep(300);
        }
        if (exited) fail('ARTIFACT_EXITED', 'exit=' + exitCode + ' ' + stderr.slice(-300));
        else if (!bridge) fail('BRIDGE_NOT_READY', 'preload bridge missing');
        else {
          const uiVersion = await evaluate('window.architectureManager.getAppVersion()');
          evidence.observed.uiVersion = uiVersion;
          evidence.checks.uiVersion = uiVersion === expectedVersion;
          if (!evidence.checks.uiVersion) fail('UI_VERSION_MISMATCH', uiVersion + ' != ' + expectedVersion);
          else {
            const scan = await evaluate(`(async () => {
              const api = window.architectureManager;
              const root = await api.getDefaultWorkspace();
              if (!root) return { ok: false, error: 'NO_DEFAULT_WORKSPACE' };
              const started = Date.now();
              const inventory = await api.scanWorkspace(root);
              return {
                ok: true,
                root,
                durationMs: Date.now() - started,
                workspaceRoot: inventory?.workspaceRoot ?? null,
                platforms: Array.isArray(inventory?.platforms) ? inventory.platforms.length : null,
                sharedRepositories: Array.isArray(inventory?.sharedRepositories) ? inventory.sharedRepositories.length : null,
                writePerformed: inventory?.writePerformed ?? null
              };
            })()`);
            evidence.observed.scan = scan;
            if (!scan?.ok) fail('SCAN_FAILED', scan?.error || 'scan did not resolve');
            else if (scan.writePerformed !== false) fail('SCAN_WRITE_PERFORMED', 'gate must stay read-only; writePerformed must be false, got ' + JSON.stringify(scan.writePerformed ?? null));
            else if (typeof scan.workspaceRoot !== 'string' || scan.workspaceRoot.length === 0) fail('SCAN_ROOT_MISSING', 'inventory.workspaceRoot missing');
            else if (samePath(scan.workspaceRoot, workspace)) evidence.checks.scanReady = true;
            else fail('SCAN_ROOT_MISMATCH', scan.workspaceRoot + ' != ' + workspace);
          }
        }
      }
    }
  }
} catch (error) {
  fail('SMOKE_ERROR', error && error.message ? error.message : error);
} finally {
  try { socket?.close(); } catch { /* ignore */ }
  if (child?.pid) {
    if (process.platform === 'win32') {
      try { spawnSync('taskkill', ['/T', '/F', '/PID', String(child.pid)], { encoding: 'utf8', windowsHide: true }); } catch { /* ignore */ }
    } else {
      try { process.kill(child.pid, 'SIGTERM'); } catch { /* ignore */ }
    }
    try { child.kill('SIGTERM'); } catch { /* ignore */ }
  }
  await sleep(500);
  if (userData) { try { fs.rmSync(userData, { recursive: true, force: true }); } catch { /* ignore */ } }
}

evidence.ok = evidence.failure === null && evidence.checks.launched && evidence.checks.uiVersion && evidence.checks.scanReady;
const text = JSON.stringify(evidence, null, 2) + '\n';
process.stdout.write(text);
if (outFile) fs.writeFileSync(path.resolve(outFile), text, 'utf8');
if (!evidence.ok) process.exitCode = 1;
