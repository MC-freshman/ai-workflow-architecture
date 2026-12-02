import fs from 'node:fs';
import { TraceExporter } from './trace-exporter.mjs';
import { buildTraceWaterfall } from './trace-view.mjs';

export function readTraceWaterfall({ directory, limit = 500 } = {}) {
  const empty = { schema: 'manager-trace-waterfall/v1', present: false, spans: [], traceIds: [], counts: {}, invalidLines: 0, orphanSpans: 0, truncated: false };
  if (!directory || !fs.existsSync(directory)) return empty;
  const exporter = new TraceExporter({ directory });
  const files = exporter.files();
  if (files.length === 0) return empty;
  const read = exporter.read();
  const spans = buildTraceWaterfall(read.spans, { limit });
  const counts = {};
  for (const span of read.spans) counts[span.status] = (counts[span.status] || 0) + 1;
  return {
    ...empty,
    present: true,
    spans,
    traceIds: [...new Set(read.spans.map((span) => span.traceId))].sort(),
    counts,
    invalidLines: read.invalidLines,
    orphanSpans: read.orphanSpans,
    truncated: read.spans.length > spans.length
  };
}
