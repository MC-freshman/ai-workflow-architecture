import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { buildTraceWaterfall, filterTraceSpans } from '../src/domains/audit/trace-view.mjs';
import { readTraceWaterfall } from '../src/domains/audit/trace-waterfall.mjs';
import { TraceExporter } from '../src/domains/audit/trace-exporter.mjs';

function span(id, parent, name, startedAt, endedAt, status = 'ok') {
  return {
    schema: 'ai-manager-trace/v1',
    traceId: 'a'.repeat(32),
    spanId: id,
    parentSpanId: parent,
    name,
    kind: 'operation',
    status,
    startedAt,
    endedAt,
    errorCategory: null,
    attributes: {}
  };
}

test('waterfall computes depth, relative start and duration', () => {
  const spans = [
    span('a'.repeat(16), null, 'plan', '2026-11-15T00:00:00.000Z', '2026-11-15T00:00:00.100Z'),
    span('b'.repeat(16), 'a'.repeat(16), 'run', '2026-11-15T00:00:00.020Z', '2026-11-15T00:00:00.080Z'),
    span('c'.repeat(16), 'b'.repeat(16), 'operation', '2026-11-15T00:00:00.030Z', '2026-11-15T00:00:00.050Z', 'error')
  ];
  const rows = buildTraceWaterfall(spans);
  assert.equal(rows.length, 3);
  assert.equal(rows[0].name, 'plan');
  assert.equal(rows[0].depth, 0);
  assert.equal(rows[1].depth, 1);
  assert.equal(rows[2].depth, 2);
  assert.equal(rows[1].startMs, 20);
  assert.equal(rows[1].durationMs, 60);
  assert.equal(rows[2].status, 'error');
});

test('time, status and text filters do not mutate the source spans', () => {
  const spans = [
    span('a'.repeat(16), null, 'plan', '2026-11-15T00:00:00.000Z', '2026-11-15T00:00:00.100Z'),
    span('b'.repeat(16), null, 'run', '2026-11-15T00:00:01.000Z', '2026-11-15T00:00:01.100Z', 'cancelled')
  ];
  const original = JSON.stringify(spans);
  assert.equal(filterTraceSpans(spans, { status: 'cancelled' }).length, 1);
  assert.equal(filterTraceSpans(spans, { query: 'PLAN' }).length, 1);
  assert.equal(filterTraceSpans(spans, { from: '2026-11-15T00:00:00.500Z' }).length, 1);
  assert.equal(filterTraceSpans(spans, { to: '2026-11-15T00:00:00.500Z' }).length, 1);
  assert.equal(JSON.stringify(spans), original);
});

test('large traces are bounded and orphan parents are marked', () => {
  const spans = [];
  for (let index = 0; index < 5000; index += 1) {
    const id = index.toString(16).padStart(16, '0');
    spans.push(span(id, index === 0 ? 'f'.repeat(16) : null, `span-${index}`, new Date(index).toISOString(), new Date(index + 10).toISOString()));
  }
  const started = performance.now();
  const rows = buildTraceWaterfall(spans, { limit: 200 });
  const elapsed = performance.now() - started;
  assert.equal(rows.length, 200);
  assert.equal(rows[0].orphan, true);
  assert.ok(elapsed < 1500, `waterfall took ${elapsed}ms`);
});

test('readTraceWaterfall reads only exported spans and reports corrupt lines', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'ai-manager-waterfall-'));
  const exporter = new TraceExporter({ directory });
  exporter.append(span('a'.repeat(16), null, 'plan', '2026-11-15T00:00:00.000Z', '2026-11-15T00:00:00.100Z'));
  fs.appendFileSync(path.join(directory, 'spans.jsonl'), '{broken\n', 'utf8');
  const result = readTraceWaterfall({ directory });
  assert.equal(result.present, true);
  assert.equal(result.spans.length, 1);
  assert.equal(result.invalidLines, 1);
  assert.equal(result.orphanSpans, 0);
});
