// V7 production trace session. One manager session writes sanitized plan/run/MCP spans
// to a local JSONL export. Trace failures never fail the business operation.
import { isValidSpanId, isValidTraceId, createTraceScope, traceIdFor } from '../domains/audit/trace.mjs';
import { TraceExporter } from '../domains/audit/trace-exporter.mjs';

const TRACE_CHANNEL = /^(?:plan:|runs:|gate:|transaction:|native-mcp:|onboarding:capability-probe|audit:)/;

function kindFor(channel) {
  if (channel.startsWith('plan:')) return 'plan';
  if (channel.startsWith('runs:') || channel.startsWith('onboarding:capability-probe')) return 'run';
  if (channel.startsWith('gate:') || channel.startsWith('native-mcp:')) return 'mcp';
  if (channel.startsWith('transaction:')) return 'transaction';
  if (channel.startsWith('audit:')) return 'audit';
  return 'operation';
}

function inputOf(args) {
  const first = Array.isArray(args) ? args[0] : undefined;
  return first && typeof first === 'object' ? first : {};
}

export function createOperationTrace({ traceRoot, traceId = traceIdFor({}), include = TRACE_CHANNEL, serverCatalog = {} } = {}) {
  if (!traceRoot) throw Object.assign(new Error('TRACE_ROOT_REQUIRED'), { code: 'TRACE_ROOT_REQUIRED' });
  if (!isValidTraceId(traceId)) throw Object.assign(new Error('TRACE_ID_INVALID'), { code: 'TRACE_ID_INVALID' });
  const includeFn = include instanceof RegExp ? (channel) => include.test(channel) : include;
  if (typeof includeFn !== 'function') throw Object.assign(new Error('TRACE_INCLUDE_INVALID'), { code: 'TRACE_INCLUDE_INVALID' });
  const scope = createTraceScope({ traceId });
  const exporter = new TraceExporter({ directory: traceRoot });
  const writeErrors = [];
  const lastSpanByKind = new Map();

  function parentFor(channel, input) {
    const explicit = input.traceParentSpanId || input.traceparent;
    if (isValidSpanId(explicit)) return explicit;
    if (channel.startsWith('plan:')) return null;
    if (channel.startsWith('runs:')) return lastSpanByKind.get('plan')?.spanId || null;
    if (channel.startsWith('gate:') || channel.startsWith('native-mcp:')) return lastSpanByKind.get('run')?.spanId || null;
    return lastSpanByKind.get('run')?.spanId || lastSpanByKind.get('plan')?.spanId || null;
  }

  function auditAttributes(channel, input) {
    const mcpSurface = channel.startsWith('gate:') || channel.startsWith('native-mcp:');
    const serverId = input.serverId ?? input.mcpServer?.id ?? (mcpSurface ? 'architecture-manager-mcp' : null);
    return {
      operation: input.operation ?? channel,
      sessionId: input.sessionId ?? input.runId ?? traceId,
      serverId,
      serverVersion: input.serverVersion ?? input.mcpServer?.version ?? (serverId ? serverCatalog[serverId] ?? null : null),
      tool: input.tool ?? (mcpSurface ? channel : null),
      schemaVersion: input.schemaVersion ?? 'ai-manager-trace/v1'
    };
  }

  function persist(span) {
    try {
      exporter.append(span);
    } catch (error) {
      writeErrors.push(String(error?.code || error?.message || error));
    }
  }

  async function wrap(channel, args, execute) {
    if (typeof execute !== 'function') throw Object.assign(new Error('TRACE_EXECUTE_INVALID'), { code: 'TRACE_EXECUTE_INVALID' });
    if (!includeFn(channel)) return execute();
    const input = inputOf(args);
    const kind = kindFor(channel);
    const record = scope.span({
      name: channel,
      kind,
      parentSpanId: parentFor(channel, input),
      attributes: {
        channel,
        planId: input.planId ?? null,
        runId: input.runId ?? null,
        inputKeys: Object.keys(input).sort(),
        ...auditAttributes(channel, input)
      }
    });
    if (!lastSpanByKind.has(kind)) lastSpanByKind.set(kind, record);
    try {
      const result = await execute();
      if (result && typeof result === 'object' && typeof result.planId === 'string') {
        record.attributes.planId = result.planId.slice(0, 512);
      }
      if (result && typeof result === 'object') {
        record.attributes.resultCode = result.ok === false ? 'error' : 'ok';
      }
      if (result && typeof result === 'object' && typeof result.runId === 'string') {
        record.attributes.runId = result.runId.slice(0, 512);
      }
      if (result && typeof result === 'object' && typeof result.stageId === 'string') {
        record.attributes.stageId = result.stageId.slice(0, 512);
      }
      if (result && typeof result === 'object' && typeof result.stageStatus === 'string') {
        record.attributes.stageStatus = result.stageStatus.slice(0, 64);
      }
      if (result && typeof result === 'object' && record.attributes.runId === null) {
        const runRoot = (result.platforms || []).flatMap((platform) => platform.runs || []).find((run) => typeof run?.runRoot === 'string')?.runRoot;
        if (runRoot) record.attributes.runId = String(runRoot).split(/[\\/]/).pop().slice(0, 512);
      }
      if (channel === 'runs:start' && result && typeof result === 'object') {
        for (const key of ['stageDispatched', 'stageExecuted', 'stopped', 'writePerformed', 'cancelled']) {
          if (typeof result[key] === 'boolean') record.attributes[key] = result[key];
        }
        if (typeof result.error?.code === 'string') record.attributes.errorCode = result.error.code.slice(0, 128);
        if (typeof result.cleanupError === 'string') record.attributes.cleanupError = result.cleanupError.slice(0, 128);
        record.attributes.resultCode = result.ok === true ? 'ok' : (record.attributes.errorCode || 'error');
        if (result.ok === false) {
          record.attributes.stageStatus = record.attributes.stageStatus || (result.cancelled ? 'cancelled' : (result.stageStatus || 'rejected'));
          scope.endSpan(record, result.cancelled ? 'cancelled' : 'error', { errorCategory: result.cancelled ? 'cancelled' : 'operation_rejected' });
          persist(record);
          return result;
        }
      }
      scope.endSpan(record, 'ok');
      persist(record);
      return result;
    } catch (error) {
      const cancelled = error?.name === 'AbortError' || error?.code === 'ABORT_ERR' || error?.code === 'TRACE_CANCELLED' || error?.code === 'TASK_CANCELLED';
      scope.endSpan(record, cancelled ? 'cancelled' : 'error', { errorCategory: cancelled ? 'cancelled' : 'operation_failed' });
      persist(record);
      throw error;
    }
  }

  function readSpans() {
    return exporter.read();
  }

  return { traceId, wrap, readSpans, writeErrors };
}
