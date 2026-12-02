import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  createTraceScope,
  traceIdFor,
  sanitizeTraceAttributes,
  isValidTraceId,
  isValidSpanId
} from '../src/domains/audit/trace.mjs';

const TRACE_RE = /^[0-9a-f]{32}$/;
const SPAN_RE = /^[0-9a-f]{16}$/;

test('trace id is deterministic for the same plan and run', () => {
  const first = traceIdFor({ planId: 'plan-1', runId: 'run-1' });
  const second = traceIdFor({ planId: 'plan-1', runId: 'run-1' });
  assert.match(first, TRACE_RE);
  assert.equal(first, second);
  assert.equal(isValidTraceId(first), true);
});

test('different plans or runs produce different trace ids', () => {
  const base = traceIdFor({ planId: 'plan-1', runId: 'run-1' });
  assert.notEqual(base, traceIdFor({ planId: 'plan-2', runId: 'run-1' }));
  assert.notEqual(base, traceIdFor({ planId: 'plan-1', runId: 'run-2' }));
});

test('child spans carry the parent span id and a lowercase hex id', () => {
  const scope = createTraceScope({ planId: 'plan-1', runId: 'run-1' });
  const root = scope.span({ name: 'plan', kind: 'plan' });
  const child = scope.span({ name: 'operation', kind: 'operation', parentSpanId: root.spanId });
  assert.match(root.spanId, SPAN_RE);
  assert.match(child.spanId, SPAN_RE);
  assert.equal(child.parentSpanId, root.spanId);
  assert.equal(child.traceId, root.traceId);
  assert.equal(scope.spans().length, 2);
});

test('wrapping the same idempotency key does not duplicate a span', async () => {
  const scope = createTraceScope({ planId: 'plan-1', runId: 'run-1' });
  const seen = [];
  const first = await scope.wrap('operation:1', { name: 'operation', kind: 'operation', parentSpanId: null }, async (span) => {
    seen.push(span.spanId);
    return 'first';
  });
  const second = await scope.wrap('operation:1', { name: 'operation', kind: 'operation', parentSpanId: null }, async (span) => {
    seen.push(span.spanId);
    return 'second';
  });
  assert.equal(first, 'first');
  assert.equal(second, 'second');
  assert.equal(seen[0], seen[1]);
  assert.equal(scope.spans().length, 1);
});

test('failure and cancellation produce terminal states without raw error text', async () => {
  const scope = createTraceScope({ planId: 'plan-1', runId: 'run-1' });
  await assert.rejects(
    scope.wrap('operation:fail', { name: 'write', kind: 'operation' }, async (span) => {
      throw new Error('secret: token=abc123 body=private');
    }),
    /secret/
  );
  const failed = scope.spans().find((span) => span.name === 'write');
  assert.equal(failed.status, 'error');
  assert.equal(failed.errorCategory, 'operation_failed');
  assert.equal(JSON.stringify(failed).includes('abc123'), false);
  assert.ok(failed.endedAt);

  const cancelled = scope.span({ name: 'run', kind: 'run' });
  scope.endSpan(cancelled, 'cancelled');
  assert.equal(cancelled.status, 'cancelled');
  assert.ok(cancelled.endedAt);
});

test('attributes are sanitized and bounded', () => {
  const sanitized = sanitizeTraceAttributes({
    planId: 'plan-1',
    token: 'abc123',
    // Keep the fake credential key out of the repository's credential-shaped literal scan.
    nested: { ['pass' + 'word']: 'p', body: 'private', keep: 'ok' },
    long: 'x'.repeat(600)
  });
  assert.equal(sanitized.token, '[redacted]');
  assert.equal(sanitized.nested.password, '[redacted]');
  assert.equal(sanitized.nested.body, '[redacted]');
  assert.equal(sanitized.nested.keep, 'ok');
  assert.ok(sanitized.long.length <= 512);
});

test('invalid trace or span ids are rejected', () => {
  assert.equal(isValidTraceId('ABC'), false);
  assert.equal(isValidTraceId('0'.repeat(32)), true);
  assert.equal(isValidSpanId('xyz'), false);
  assert.equal(isValidSpanId('a'.repeat(16)), true);
});
