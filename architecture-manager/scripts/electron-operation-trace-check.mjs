// V6 real production-operation trace harness. Runs the production registerOperations
// inside Electron, creates a real BrowserWindow with the production preload, and drives
// one plan, one run and one MCP cockpit operation under a single traceId.
import { app, BrowserWindow } from 'electron';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSenderGuard } from '../src/electron/sender-guard.mjs';
import { registerOperations } from '../src/electron/register-operations.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const OUT = path.resolve(ROOT, '..', 'qoder-cn/runtime/maintenance/20261116-v6/trace');
const TRACE_ROOT = path.join(OUT, 'traces-v6-final');
const TRACE_ID = '0123456789abcdef0123456789abcdef';
const evidence = { ok: false, traceId: TRACE_ID };

function defectBookSha256() {
  return createHash('sha256').update(fs.readFileSync(path.join('E:/ai', 'versions', '缺陷状态簿.json'))).digest('hex');
}

async function makeWindow(file, preload) {
  const window = new BrowserWindow({
    show: false,
    width: 900,
    height: 600,
    webPreferences: { preload, contextIsolation: true, nodeIntegration: false, sandbox: true }
  });
  const loaded = new Promise((resolve, reject) => {
    window.webContents.once('did-finish-load', resolve);
    window.webContents.once('did-fail-load', (_event, code, description) => reject(new Error('LOAD_FAILED:' + code + ':' + description)));
  });
  await window.loadFile(file);
  await loaded;
  return window;
}

async function invoke(window, expression) {
  return window.webContents.executeJavaScript(
    `Promise.resolve(${expression}).then(value => ({ok:true,value})).catch(error => ({ok:false,error:String(error && error.message || error)}))`,
    true
  );
}

async function main() {
  await app.whenReady();
  fs.rmSync(TRACE_ROOT, { recursive: true, force: true });
  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-v7-trace-'));
  const entry = path.join(tempRoot, 'index.html');
  fs.writeFileSync(entry, '<!doctype html><html><body><div id="root">v7</div></body></html>');
  const guard = createSenderGuard();
  registerOperations({
    lifecycle: { pending: 0, track: async (fn) => fn(), close: async () => {} },
    preferences: () => ({ lastWorkspace: 'E:/ai' }),
    rememberWorkspace: () => {},
    defaultWorkspace: 'E:/ai',
    traceRoot: TRACE_ROOT,
    traceId: TRACE_ID,
    senderGuard: guard,
    onGuardFailure: () => {}
  });

  const window = await makeWindow(entry, path.join(ROOT, 'src', 'preload.cjs'));
  window.webContents.on('console-message', (_event, level, message, line, source) => {
    process.stdout.write('RENDERER_CONSOLE=' + JSON.stringify({ level, message, line, source }) + '\n');
  });
  guard.bindWindow(window);

  const baseline = defectBookSha256();
  const traceRunId = 'v6-trace-' + Date.now();
  const planInput = JSON.stringify({
    workspaceRoot: 'E:/ai', operation: 'set-status', rowId: 'D-28', newStatus: 'closed', baselineSha256: baseline
  });
  const runInput = JSON.stringify({
    workspaceRoot: 'E:/ai',
    platformId: 'qoder-cn',
    runId: traceRunId,
    target: { mode: 'workflow', id: 'repo-lint', version: '0.7.0' },
    parameters: { toolRoot: '/shared/tool', agentRoot: '/shared/agent', report: '/work/reports/v6-trace.json', scope: 'live', select: 'workflow:repo-lint@0.7.0' },
    confirmation: {
      confirmed: true,
      acknowledgedWrite: true,
      acknowledgedSingleStage: true,
      platformId: 'qoder-cn',
      workflowId: 'repo-lint',
      version: '0.7.0'
    }
  });
  const plan = await invoke(window, `window.architectureManager.previewDefectBookEditPlan(${planInput}).then(value => ({keys:Object.keys(value || {}), hasPlan:Boolean(value && (value.plan || value.diff || value.targetPath || value.schema === 'architecture-manager-plan/v1'))}))`);
  const run = await invoke(window, `window.architectureManager.startRun(${runInput}).then(value => ({ok:value && value.ok === true, runId:value && value.runId, stageId:value && value.stageId, stageStatus:value && value.stageStatus, exitCode:value && value.exitCode, runStatus:value && value.runStatus, stopped:value && value.stopped, writePerformed:value && value.writePerformed, cleanupError:value && value.cleanupError, runnerCode:value && value.runnerCode, runnerMessage:value && value.runnerMessage, error:value && value.error}))`);
  const mcp = await invoke(window, `window.architectureManager.getGateCockpit({workspaceRoot:'E:/ai'}).then(value => ({keys:Object.keys(value || {}), hasAudit:Boolean(value && (value.mcpPlanAudit || value.mcpSummary || value.mcp || value.audit))}))`);
  evidence.plan = plan;
  evidence.run = run;
  evidence.mcp = mcp;

  window.destroy();
  try { fs.rmSync(tempRoot, { recursive: true, force: true }); } catch { /* renderer file may still be held briefly */ }

  const file = path.join(TRACE_ROOT, 'spans.jsonl');
  const spans = fs.existsSync(file) ? fs.readFileSync(file, 'utf8').split(/\r?\n/).filter(Boolean).map((line) => JSON.parse(line)) : [];
  evidence.spanCount = spans.length;
  evidence.sameTrace = spans.length === 3 && spans.every((span) => span.traceId === TRACE_ID);
  evidence.kinds = spans.map((span) => span.kind);
  evidence.names = spans.map((span) => span.name);
  evidence.statuses = spans.map((span) => span.status);
  evidence.parentSpanIds = spans.map((span) => span.parentSpanId);
  evidence.spanIds = spans.map((span) => span.spanId);
  evidence.parentChainOk = spans.length === 3 && spans[1].parentSpanId === spans[0].spanId && spans[2].parentSpanId === spans[1].spanId;
  evidence.sessionIds = spans.map((span) => span.attributes?.sessionId ?? null);
  evidence.runSpan = spans.find((span) => span.name === 'runs:start')?.attributes || null;
  evidence.traceFile = file;
  const runValue = run.value || {};
  evidence.ok = evidence.sameTrace === true &&
    evidence.statuses.every((status) => status === 'ok') &&
    evidence.parentChainOk === true &&
    evidence.sessionIds.every((value) => typeof value === 'string' && value.length > 0) &&
    evidence.runSpan?.runId === runValue.runId &&
    evidence.runSpan?.stageId === runValue.stageId &&
    evidence.runSpan?.stageStatus === 'executed' &&
    plan.ok === true && run.ok === true && mcp.ok === true;
}

main().then(() => {
  fs.writeFileSync(path.join(OUT, 'v6-trace.json'), JSON.stringify(evidence, null, 2) + '\n', 'utf8');
  process.stdout.write('V6_EVIDENCE=' + JSON.stringify(evidence) + '\n');
  app.exit(evidence.ok ? 0 : 1);
}).catch((error) => {
  const failed = { ...evidence, ok: false, error: String(error && error.stack || error).slice(0, 1200) };
  fs.writeFileSync(path.join(OUT, 'v6-trace.json'), JSON.stringify(failed, null, 2) + '\n', 'utf8');
  process.stdout.write('V6_EVIDENCE=' + JSON.stringify(failed) + '\n');
  app.exit(1);
});
