import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { TraceExporter, createOtlpAdapter } from '../src/domains/audit/trace-exporter.mjs';
import { createTraceScope } from '../src/domains/audit/trace.mjs';

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'ai-manager-trace-'));
}

test('exports one span per JSONL line and hides sensitive attributes', () => {
  const dir = tempDir();
  const exporter = new TraceExporter({ directory: dir });
  const scope = createTraceScope({ planId: 'plan-1', runId: 'run-1' });
  const span = scope.span({ name: 'operation', kind: 'operation', attributes: { token: 'abc', body: 'private', keep: 'ok' } });
  scope.endSpan(span, 'ok');
  exporter.append(span);
  const text = fs.readFileSync(path.join(dir, 'spans.jsonl'), 'utf8');
  assert.equal(text.trim().split('\n').length, 1);
  const parsed = JSON.parse(text.trim());
  assert.equal(parsed.traceId, scope.traceId);
  assert.equal(parsed.attributes.token, '[redacted]');
  assert.equal(parsed.attributes.body, '[redacted]');
  assert.equal(parsed.attributes.keep, 'ok');
  assert.equal(text.includes('abc'), false);
  assert.equal(text.includes('private'), false);
});

test('restart reads existing spans and detects orphan parent ids', () => {
  const dir = tempDir();
  const first = new TraceExporter({ directory: dir });
  const scope = createTraceScope({ planId: 'plan-1', runId: 'run-1' });
  const root = scope.span({ name: 'plan', kind: 'plan' });
  const orphan = scope.span({ name: 'missing-parent', kind: 'operation', parentSpanId: 'a'.repeat(16) });
  scope.endSpan(root, 'ok');
  scope.endSpan(orphan, 'ok');
  first.append(root);
  first.append(orphan);
  const restarted = new TraceExporter({ directory: dir });
  const read = restarted.read();
  assert.equal(read.spans.length, 2);
  assert.equal(read.orphanSpans, 1);
  assert.equal(read.invalidLines, 0);
  assert.equal(read.orphanSpans === read.spans.length, false);
});

test('rotates local files without losing spans and preserves terminal states', () => {
  const dir = tempDir();
  const exporter = new TraceExporter({ directory: dir, maxBytes: 500 });
  const scope = createTraceScope({ planId: 'plan-rotation', runId: 'run-rotation' });
  const statuses = ['ok', 'error', 'cancelled'];
  for (const status of statuses) {
    const span = scope.span({ name: `span-${status}`, kind: 'operation' });
    scope.endSpan(span, status, status === 'error' ? { errorCategory: 'write_failed' } : {});
    exporter.append(span);
  }
  const files = exporter.files();
  assert.ok(files.length >= 2, `expected rotation, got ${files.join(',')}`);
  const read = new TraceExporter({ directory: dir }).read();
  assert.equal(read.spans.length, 3);
  assert.deepEqual(read.spans.map((span) => span.status).sort(), statuses.sort());
  assert.equal(read.spans.some((span) => span.status === 'started'), false);
});

test('otlp is disabled by default and never blocks local export', async () => {
  const disabled = createOtlpAdapter();
  assert.deepEqual(await disabled.send({ traceId: 'a'.repeat(32), spanId: 'b'.repeat(16) }), { ok: true, skipped: 'disabled' });

  let calls = 0;
  const adapter = createOtlpAdapter({
    enabled: true,
    consent: false,
    endpoint: 'http://127.0.0.1:4318/v1/traces',
    fetchImpl: async () => { calls += 1; }
  });
  assert.equal(await adapter.send({ traceId: 'a'.repeat(32), spanId: 'b'.repeat(16) }).then((result) => result.ok), false);
  assert.equal(calls, 0);

  const failure = createOtlpAdapter({
    enabled: true,
    consent: true,
    endpoint: 'http://127.0.0.1:4318/v1/traces',
    fetchImpl: async () => { throw new Error('network down'); }
  });
  assert.deepEqual(await failure.send({ traceId: 'a'.repeat(32), spanId: 'b'.repeat(16) }), { ok: false, error: 'OTLP_SEND_FAILED' });
});

test('otlp sends only after explicit consent and a local endpoint', async () => {
  let calls = 0;
  const adapter = createOtlpAdapter({
    enabled: true,
    consent: true,
    endpoint: 'http://127.0.0.1:4318/v1/traces',
    fetchImpl: async () => { calls += 1; return { ok: true }; }
  });
  assert.deepEqual(await adapter.send({ traceId: 'a'.repeat(32), spanId: 'b'.repeat(16) }), { ok: true });
  assert.equal(calls, 1);
  const remote = createOtlpAdapter({ enabled: true, consent: true, endpoint: 'https://example.com/v1/traces', fetchImpl: async () => {} });
  assert.deepEqual(await remote.send({ traceId: 'a'.repeat(32), spanId: 'b'.repeat(16) }), { ok: false, error: 'OTLP_ENDPOINT_NOT_LOCAL' });
});
