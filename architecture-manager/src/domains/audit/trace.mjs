import { createHash, randomBytes } from 'node:crypto';

const TRACE_RE = /^[0-9a-f]{32}$/;
const SPAN_RE = /^[0-9a-f]{16}$/;
const SENSITIVE_KEY = /(?:token|secret|password|authorization|body|content|prompt|args|headers)/i;
const MAX_STRING = 512;
const MAX_DEPTH = 3;

export function isValidTraceId(value) {
  return typeof value === 'string' && TRACE_RE.test(value);
}

export function isValidSpanId(value) {
  return typeof value === 'string' && SPAN_RE.test(value);
}

function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

export function traceIdFor(parts = {}) {
  if (isValidTraceId(parts.traceId)) return parts.traceId;
  const keys = ['namespace', 'planId', 'runId', 'operationId'];
  const present = Object.fromEntries(keys.filter((key) => parts[key] !== undefined && parts[key] !== null && parts[key] !== '').map((key) => [key, String(parts[key])]));
  if (Object.keys(present).length === 0) return randomBytes(16).toString('hex');
  return createHash('sha256').update(`ai-manager-trace/v1:${canonical(present)}`).digest('hex').slice(0, 32);
}

export function sanitizeTraceAttributes(input, depth = 0) {
  if (input === null || input === undefined) return input;
  if (depth > MAX_DEPTH) return '[truncated]';
  if (typeof input === 'string') return input.length > MAX_STRING ? input.slice(0, MAX_STRING) : input;
  if (typeof input === 'number' || typeof input === 'boolean') return input;
  if (Array.isArray(input)) return input.slice(0, 32).map((item) => sanitizeTraceAttributes(item, depth + 1));
  if (typeof input === 'object') {
    const output = {};
    for (const [key, value] of Object.entries(input)) {
      output[key] = SENSITIVE_KEY.test(key) ? '[redacted]' : sanitizeTraceAttributes(value, depth + 1);
    }
    return output;
  }
  return '[unsupported]';
}

function nowIso() {
  return new Date().toISOString();
}

export function createTraceScope(options = {}) {
  const traceId = traceIdFor(options);
  const spans = [];
  const byKey = new Map();

  function span(input = {}) {
    const key = input.key;
    if (key && byKey.has(key)) return byKey.get(key);
    const parentSpanId = input.parentSpanId ?? null;
    if (parentSpanId !== null && !isValidSpanId(parentSpanId)) {
      throw Object.assign(new Error('TRACE_PARENT_INVALID'), { code: 'TRACE_PARENT_INVALID' });
    }
    const record = {
      schema: 'ai-manager-trace/v1',
      traceId,
      spanId: randomBytes(8).toString('hex'),
      parentSpanId,
      name: String(input.name || 'span'),
      kind: String(input.kind || 'operation'),
      status: 'started',
      startedAt: nowIso(),
      endedAt: null,
      errorCategory: null,
      attributes: sanitizeTraceAttributes({
        planId: options.planId ?? null,
        runId: options.runId ?? null,
        ...(input.attributes || {})
      })
    };
    spans.push(record);
    if (key) byKey.set(key, record);
    return record;
  }

  function endSpan(target, status = 'ok', meta = {}) {
    if (!target) throw Object.assign(new Error('TRACE_SPAN_MISSING'), { code: 'TRACE_SPAN_MISSING' });
    if (target.status !== 'started') return target;
    target.status = status;
    target.endedAt = nowIso();
    if (status === 'error') target.errorCategory = String(meta.errorCategory || 'operation_failed');
    if (status === 'cancelled') target.errorCategory = 'cancelled';
    return target;
  }

  async function wrap(key, input, execute) {
    if (typeof execute !== 'function') throw Object.assign(new Error('TRACE_EXECUTE_INVALID'), { code: 'TRACE_EXECUTE_INVALID' });
    const record = span({ ...input, key });
    try {
      const result = await execute(record);
      if (record.status === 'started') endSpan(record, 'ok');
      return result;
    } catch (error) {
      const cancelled = error?.name === 'AbortError' || error?.code === 'ABORT_ERR' || error?.code === 'TRACE_CANCELLED';
      endSpan(record, cancelled ? 'cancelled' : 'error', { errorCategory: cancelled ? 'cancelled' : 'operation_failed' });
      throw error;
    }
  }

  return {
    traceId,
    span,
    endSpan,
    wrap,
    spans: () => spans.slice(),
    snapshot: () => ({ schema: 'ai-manager-trace/v1', traceId, spans: spans.slice() })
  };
}
