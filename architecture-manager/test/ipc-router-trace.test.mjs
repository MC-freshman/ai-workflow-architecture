// Regression: backend-dispatched operations must be traced, not only handler-only operations.
// The previous trace wrapper lived on registerOperations' handler and was bypassed whenever
// operation-registry dispatched a declared backend directly.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createOperationRouter } from '../src/electron/ipc-router.mjs';
import { createOperationTrace } from '../src/electron/operation-trace.mjs';

const TRACE_ID = '0123456789abcdef0123456789abcdef';

test('runs:start backend dispatch is traced with runId/stageId/stageStatus', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-router-trace-'));
  const handlers = new Map();
  const ipcMain = { handle: (channel, handler) => handlers.set(channel, handler) };
  const trace = createOperationTrace({ traceRoot: root, traceId: TRACE_ID });
  const seen = [];
  createOperationRouter({
    ipcMain,
    lifecycle: { track: (fn) => fn() },
    rememberWorkspace: () => {},
    trace,
    runTask: async (request) => {
      seen.push(request);
      return { ok: true, runId: 'v7-test-run', stageId: 'inspect', stageStatus: 'executed', exitCode: 0, runStatus: 'stopped' };
    }
  })('runs:start', () => { throw new Error('backend dispatch should bypass dummy handler'); });
  const handler = handlers.get('runs:start');
  assert.equal(typeof handler, 'function');
  const result = await handler({ sender: { send: () => {} } }, {
    workspaceRoot: 'C:/workspace/root',
    platformId: 'doubao',
    runId: 'v7-test-run',
    target: { mode: 'workflow', id: 'repo-lint', version: '0.7.0' }
  });
  assert.equal(result.ok, true);
  assert.equal(seen[0].method, 'startRun');
  const read = trace.readSpans();
  assert.equal(read.spans.length, 1);
  const span = read.spans[0];
  assert.equal(span.name, 'runs:start');
  assert.equal(span.kind, 'run');
  assert.equal(span.status, 'ok');
  assert.equal(span.attributes.runId, 'v7-test-run');
  assert.equal(span.attributes.stageId, 'inspect');
  assert.equal(span.attributes.stageStatus, 'executed');
  fs.rmSync(root, { recursive: true, force: true });
});
