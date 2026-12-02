// P11: session-scoped parent chain plan -> run -> MCP plus audit fields.
// This is deliberately not a claim of cross-process OTel propagation.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createOperationTrace } from '../src/electron/operation-trace.mjs';

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-trace-v6-'));
after(() => fs.rmSync(root, { recursive: true, force: true }));

test('plan, run and MCP spans form a parent chain and carry audit fields', async () => {
  const trace = createOperationTrace({ traceRoot: root, traceId: '0123456789abcdef0123456789abcdef' });
  const plan = await trace.wrap('plan:defect-book-edit', [{ planId: 'p-1' }], async () => ({ ok: true, planId: 'p-1' }));
  const run = await trace.wrap('runs:start', [{ runId: 'r-1', platformId: 'qoder-cn' }], async () => ({ ok: true, runId: 'r-1', stageId: 'inspect', stageStatus: 'executed', stageExecuted: true, stopped: true, writePerformed: true }));
  const mcp = await trace.wrap('gate:cockpit', [{ runId: 'r-1', serverId: 'architecture-manager-mcp', serverVersion: '3.1.0', schemaVersion: 'ai-manager-trace/v1', tool: 'architecture_run' }], async () => ({ ok: true, mcpSummary: {} }));
  assert.equal(plan.ok, true);
  assert.equal(run.ok, true);
  assert.equal(mcp.ok, true);
  const read = trace.readSpans();
  assert.equal(read.spans.length, 3);
  const [p, r, m] = read.spans;
  assert.equal(p.parentSpanId, null);
  assert.equal(r.parentSpanId, p.spanId);
  assert.equal(m.parentSpanId, r.spanId);
  assert.equal(m.attributes.serverId, 'architecture-manager-mcp');
  assert.equal(m.attributes.serverVersion, '3.1.0');
  assert.equal(m.attributes.tool, 'architecture_run');
  assert.equal(m.attributes.schemaVersion, 'ai-manager-trace/v1');
  assert.ok(read.spans.every((span) => typeof span.attributes.sessionId === 'string' && span.attributes.sessionId.length > 0));
});

test('server catalog fills MCP version and fails soft when absent', async () => {
  const catalogRoot = path.join(root, 'catalog');
  const withCatalog = createOperationTrace({ traceRoot: catalogRoot, traceId: 'abcdef0123456789abcdef0123456789', serverCatalog: { 'architecture-manager-mcp': '3.1.0' } });
  await withCatalog.wrap('gate:cockpit', [{}], async () => ({ ok: true }));
  assert.equal(withCatalog.readSpans().spans[0].attributes.serverVersion, '3.1.0');

  const noCatalogRoot = path.join(root, 'no-catalog');
  const withoutCatalog = createOperationTrace({ traceRoot: noCatalogRoot, traceId: 'fedcba9876543210fedcba9876543210' });
  await withoutCatalog.wrap('gate:cockpit', [{}], async () => ({ ok: true }));
  assert.equal(withoutCatalog.readSpans().spans[0].attributes.serverVersion, null);
});
