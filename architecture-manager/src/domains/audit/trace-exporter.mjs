import fs from 'node:fs';
import path from 'node:path';
import { isValidSpanId, isValidTraceId, sanitizeTraceAttributes } from './trace.mjs';

const DEFAULT_MAX_BYTES = 5 * 1024 * 1024;

function listTraceFiles(directory) {
  if (!fs.existsSync(directory)) return [];
  return fs.readdirSync(directory)
    .filter((name) => name === 'spans.jsonl' || /^spans\.\d+\.jsonl$/.test(name))
    .sort((left, right) => {
      if (left === 'spans.jsonl') return 1;
      if (right === 'spans.jsonl') return -1;
      return Number(left.match(/\d+/)?.[0] || 0) - Number(right.match(/\d+/)?.[0] || 0);
    });
}

export class TraceExporter {
  constructor({ directory, maxBytes = DEFAULT_MAX_BYTES } = {}) {
    if (!directory) throw Object.assign(new Error('TRACE_EXPORT_DIRECTORY_REQUIRED'), { code: 'TRACE_EXPORT_DIRECTORY_REQUIRED' });
    this.directory = path.resolve(directory);
    this.maxBytes = Math.max(128, Number(maxBytes) || DEFAULT_MAX_BYTES);
  }

  currentPath() {
    return path.join(this.directory, 'spans.jsonl');
  }

  files() {
    return listTraceFiles(this.directory).map((name) => path.join(this.directory, name));
  }

  rotateIfNeeded(nextBytes) {
    const current = this.currentPath();
    if (!fs.existsSync(current)) return;
    const size = fs.statSync(current).size;
    if (size === 0 || size + nextBytes <= this.maxBytes) return;
    let index = 1;
    while (fs.existsSync(path.join(this.directory, `spans.${index}.jsonl`))) index += 1;
    fs.renameSync(current, path.join(this.directory, `spans.${index}.jsonl`));
  }

  append(input) {
    if (!isValidTraceId(input?.traceId)) throw Object.assign(new Error('TRACE_ID_INVALID'), { code: 'TRACE_ID_INVALID' });
    if (!isValidSpanId(input?.spanId)) throw Object.assign(new Error('TRACE_SPAN_ID_INVALID'), { code: 'TRACE_SPAN_ID_INVALID' });
    fs.mkdirSync(this.directory, { recursive: true });
    const record = {
      schema: 'ai-manager-trace/v1',
      traceId: input.traceId,
      spanId: input.spanId,
      parentSpanId: input.parentSpanId ?? null,
      name: String(input.name || 'span'),
      kind: String(input.kind || 'operation'),
      status: String(input.status || 'started'),
      startedAt: input.startedAt ?? new Date().toISOString(),
      endedAt: input.endedAt ?? null,
      errorCategory: input.errorCategory ?? null,
      attributes: sanitizeTraceAttributes(input.attributes || {})
    };
    const line = `${JSON.stringify(record)}\n`;
    this.rotateIfNeeded(Buffer.byteLength(line));
    fs.appendFileSync(this.currentPath(), line, 'utf8');
    return record;
  }

  read() {
    const spans = [];
    let invalidLines = 0;
    for (const file of this.files()) {
      const text = fs.readFileSync(file, 'utf8');
      for (const line of text.split(/\r?\n/)) {
        if (!line.trim()) continue;
        try {
          const span = JSON.parse(line);
          if (!isValidTraceId(span.traceId) || !isValidSpanId(span.spanId)) {
            invalidLines += 1;
            continue;
          }
          spans.push(span);
        } catch {
          invalidLines += 1;
        }
      }
    }
    const ids = new Set(spans.map((span) => span.spanId));
    const orphanSpans = spans.filter((span) => span.parentSpanId && !ids.has(span.parentSpanId)).length;
    return { spans, invalidLines, orphanSpans };
  }
}

function isLocalEndpoint(endpoint) {
  try {
    const url = new URL(endpoint);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return false;
    return ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(url.hostname);
  } catch {
    return false;
  }
}

export function createOtlpAdapter({ enabled = false, consent = false, endpoint = null, fetchImpl = null } = {}) {
  async function send(span) {
    if (!enabled) return { ok: true, skipped: 'disabled' };
    if (!consent) return { ok: false, error: 'OTLP_CONSENT_REQUIRED' };
    if (!isLocalEndpoint(endpoint)) return { ok: false, error: 'OTLP_ENDPOINT_NOT_LOCAL' };
    if (typeof fetchImpl !== 'function') return { ok: false, error: 'OTLP_FETCH_UNAVAILABLE' };
    try {
      await fetchImpl(endpoint, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ resourceSpans: [], scopeSpans: [{ spans: [span] }] })
      });
      return { ok: true };
    } catch {
      return { ok: false, error: 'OTLP_SEND_FAILED' };
    }
  }
  return { enabled, consent, endpoint, send };
}
