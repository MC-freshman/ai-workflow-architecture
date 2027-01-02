// V7 production trace session: plan/run/MCP operations share one traceId and persist sanitized spans.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createOperationTrace } from '../src/electron/operation-trace.mjs';

const TRACE_ID = '0123456789abcdef0123456789abcdef';

function tempRoot() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'manager-trace-test-'));
}

test('plan, run and MCP operations share one traceId', async () => {
  const root = tempRoot();
  const trace = createOperationTrace({ traceRoot: root, traceId: TRACE_ID });
  await trace.wrap('plan:defect-book-edit', [{ planId: 'plan-1' }], async () => ({ ok: true }));
  await trace.wrap('runs:ledger', [{ runId: 'run-1' }], async () => ({ ok: true }));
  await trace.wrap('gate:cockpit', [{ workspaceRoot: 'C:/workspace/root' }], async () => ({ ok: true }));
  const read = trace.readSpans();
  assert.equal(read.invalidLines, 0);
  assert.equal(read.spans.length, 3);
  assert.deepEqual(read.spans.map((span) => span.kind), ['plan', 'run', 'mcp']);
  assert.deepEqual(new Set(read.spans.map((span) => span.traceId)), new Set([TRACE_ID]));
  assert.equal(read.spans.every((span) => span.status === 'ok'), true);
  assert.equal(read.spans[0].parentSpanId, null);
  assert.equal(read.spans[1].parentSpanId, read.spans[0].spanId);
  assert.equal(read.spans[2].parentSpanId, read.spans[1].spanId);
  assert.equal(read.spans[0].attributes.planId, 'plan-1');
  assert.equal(read.spans[1].attributes.runId, 'run-1');
  fs.rmSync(root, { recursive: true, force: true });
});

test('trace records failures and cancellations without leaking arguments', async () => {
  const root = tempRoot();
  const trace = createOperationTrace({ traceRoot: root, traceId: TRACE_ID });
  await assert.rejects(trace.wrap('plan:release', [{ token: 'secret-token', body: 'private body' }], async () => {
    throw new Error('PLAN_FAILED');
  }));
  await assert.rejects(trace.wrap('runs:detail', [{ runId: 'run-2' }], async () => {
    const error = new Error('aborted');
    error.name = 'AbortError';
    throw error;
  }));
  const read = trace.readSpans();
  assert.equal(read.spans.length, 2);
  assert.equal(read.spans[0].status, 'error');
  assert.equal(read.spans[0].errorCategory, 'operation_failed');
  assert.equal(read.spans[1].status, 'cancelled');
  const text = JSON.stringify(read.spans);
  assert.equal(text.includes('secret-token'), false);
  assert.equal(text.includes('private body'), false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('only plan/run/MCP decision surfaces are traced', async () => {
  const root = tempRoot();
  const trace = createOperationTrace({ traceRoot: root, traceId: TRACE_ID });
  await trace.wrap('ui:version', [], async () => ({ version: 'test' }));
  const read = trace.readSpans();
  assert.equal(read.spans.length, 0);
  assert.equal(fs.existsSync(path.join(root, 'spans.jsonl')), false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('invalid traceId fails closed', () => {
  assert.throws(() => createOperationTrace({ traceRoot: tempRoot(), traceId: 'not-a-trace-id' }), /TRACE_ID_INVALID/);
});
