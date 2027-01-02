function time(value) {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function filterTraceSpans(spans, { status = 'all', query = '', from = null, to = null } = {}) {
  const fromMs = from ? time(from) : null;
  const toMs = to ? time(to) : null;
  const needle = String(query || '').trim().toLowerCase();
  return (spans || []).filter((span) => {
    if (status && status !== 'all' && span.status !== status) return false;
    const started = time(span.startedAt);
    if (fromMs !== null && (started === null || started < fromMs)) return false;
    if (toMs !== null && (started === null || started > toMs)) return false;
    if (!needle) return true;
    return [span.name, span.kind, span.traceId, span.spanId].some((value) => String(value || '').toLowerCase().includes(needle));
  });
}

export function buildTraceWaterfall(spans, { limit = 500 } = {}) {
  const source = (spans || []).filter((span) => time(span.startedAt) !== null);
  const sorted = source.slice().sort((left, right) => time(left.startedAt) - time(right.startedAt) || String(left.spanId).localeCompare(String(right.spanId)));
  const byId = new Map(source.map((span) => [span.spanId, span]));
  const depthCache = new Map();
  const visiting = new Set();
  function depthOf(span) {
    if (depthCache.has(span.spanId)) return depthCache.get(span.spanId);
    if (visiting.has(span.spanId)) return 0;
    visiting.add(span.spanId);
    const parent = span.parentSpanId ? byId.get(span.parentSpanId) : null;
    const depth = parent ? Math.min(32, depthOf(parent) + 1) : 0;
    visiting.delete(span.spanId);
    depthCache.set(span.spanId, depth);
    return depth;
  }
  const base = sorted.length ? time(sorted[0].startedAt) : 0;
  return sorted.slice(0, Math.max(1, Number(limit) || 500)).map((span) => {
    const start = time(span.startedAt);
    const end = time(span.endedAt);
    return {
      ...span,
      depth: depthOf(span),
      startMs: start - base,
      durationMs: end === null ? null : Math.max(0, end - start),
      orphan: !!span.parentSpanId && !byId.has(span.parentSpanId)
    };
  });
}
