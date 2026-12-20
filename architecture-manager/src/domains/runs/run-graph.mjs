// Read-only run graph projection (feasibility proof for 方案-工作流可视化与搭建-20261205 P1).
// Consumes inspectRunTimeline for the event chain, and reads run-lock.json / state.json
// directly for the two fields the timeline summary drops: execution.expandedGraphSha256
// and state.status/error. Never writes anything.
// Node status is a five-value view (completed/active/pending/failed/skipped); the last
// two are derived from run-level state and always flagged via statusSource:'inferred'.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { parseJson } from '../../core/json.mjs';
import { inspectRunTimeline } from './runs.mjs';

const STAGE_ID_PATTERN = /^[A-Z][A-Z0-9_]{1,31}$/;
const LOCK_SCHEMA_PATTERN = /^ai-run-lock\/v(\d+)\.\d+$/;
const KNOWN_LOCK_MAJOR = 1;

function readJsonObject(filePath) {
  let raw;
  try {
    raw = readFileSync(filePath, 'utf8');
  } catch {
    return { status: 'missing', value: null };
  }
  try {
    return { status: 'ok', value: parseJson(raw) };
  } catch {
    return { status: 'corrupt', value: null };
  }
}

function lockStatusOf(lock) {
  if (!lock || typeof lock !== 'object') return 'corrupt';
  const major = LOCK_SCHEMA_PATTERN.exec(typeof lock.schemaVersion === 'string' ? lock.schemaVersion : '');
  return major && Number(major[1]) === KNOWN_LOCK_MAJOR ? 'ok' : 'unknown-schema';
}

function isRecord(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function completedByStage(completed) {
  const map = new Map();
  for (const entry of completed) {
    if (!isRecord(entry) || typeof entry.stageId !== 'string') continue;
    if (!map.has(entry.stageId)) map.set(entry.stageId, []);
    map.get(entry.stageId).push(entry);
  }
  return map;
}

function gateRecords(entries) {
  const records = [];
  for (const entry of entries) {
    if (!Array.isArray(entry.gates)) continue;
    for (const gate of entry.gates) {
      if (!isRecord(gate) || typeof gate.gateId !== 'string') continue;
      records.push({
        gateId: gate.gateId,
        status: typeof gate.status === 'string' ? gate.status : null,
        attempt: typeof entry.attempt === 'number' ? entry.attempt : null,
        evidence: isRecord(gate.evidence) ? gate.evidence : null
      });
    }
  }
  return records;
}

function artifactsOf(entries) {
  const artifacts = [];
  for (const entry of entries) {
    if (!Array.isArray(entry.outputs)) continue;
    for (const output of entry.outputs) {
      if (!isRecord(output) || typeof output.path !== 'string') continue;
      artifacts.push({
        path: output.path,
        sha256: typeof output.sha256 === 'string' ? output.sha256 : null,
        size: typeof output.size === 'number' ? output.size : null,
        attempt: typeof entry.attempt === 'number' ? entry.attempt : null,
        mediaType: output.path.endsWith('.json') ? 'json' : null
      });
    }
  }
  return artifacts;
}

function deriveStatus(stageId, completedMap, activeAttempt, runStatus) {
  if (completedMap.has(stageId)) return { status: 'completed', statusSource: 'completed-record' };
  if (isRecord(activeAttempt) && activeAttempt.stageId === stageId) {
    return { status: 'active', statusSource: 'active-record' };
  }
  if (runStatus === 'failed') return { status: 'failed', statusSource: 'inferred' };
  if (runStatus === 'succeeded') return { status: 'skipped', statusSource: 'inferred' };
  return { status: 'pending', statusSource: 'inferred' };
}

export function inspectRunGraph({ workspaceRoot, platformId, runId } = {}) {
  if (!workspaceRoot || !platformId || !runId) {
    throw Object.assign(new Error('RUN_GRAPH_INPUT_REQUIRED'), { code: 'RUN_GRAPH_INPUT_REQUIRED' });
  }
  if (typeof runId !== 'string' || /[\\/]/.test(runId) || runId.includes('..')) {
    throw Object.assign(new Error('RUN_GRAPH_PATH_ESCAPE'), { code: 'RUN_GRAPH_PATH_ESCAPE' });
  }
  const runRoot = join(workspaceRoot, platformId, 'runtime', 'runs', runId);
  const lockFile = readJsonObject(join(runRoot, 'run-lock.json'));
  const stateFile = readJsonObject(join(runRoot, 'state.json'));
  const lockStatus = lockFile.status === 'ok' ? lockStatusOf(lockFile.value) : lockFile.status;
  const lock = lockStatus === 'ok' && isRecord(lockFile.value) ? lockFile.value : null;
  const execution = lock && isRecord(lock.execution) ? lock.execution : {};
  const stageDefs = Array.isArray(execution.stages) ? execution.stages.filter(isRecord) : [];
  const state = lockStatus === 'ok' && stateFile.status === 'ok' && isRecord(stateFile.value) ? stateFile.value : {};
  const completed = Array.isArray(state.completed) ? state.completed : [];
  const completedMap = completedByStage(completed);
  const activeAttempt = isRecord(state.activeAttempt) ? state.activeAttempt : null;
  const runStatus = typeof state.status === 'string' ? state.status : null;
  const error = typeof state.error === 'string' ? state.error : null;

  const nodes = [];
  const edges = [];
  let danglingDependsOn = 0;
  let stageStatusInferred = 0;
  const stageIds = new Set(stageDefs.map((stage) => stage.id).filter((id) => typeof id === 'string'));

  for (const stage of stageDefs) {
    const id = stage.id;
    if (typeof id !== 'string' || !STAGE_ID_PATTERN.test(id)) continue;
    const dependsOn = Array.isArray(stage.dependsOn) ? stage.dependsOn.filter((dep) => typeof dep === 'string') : [];
    const entries = completedMap.get(id) || [];
    const derived = deriveStatus(id, completedMap, activeAttempt, runStatus);
    if (derived.statusSource === 'inferred') stageStatusInferred += 1;
    nodes.push({
      id,
      action: typeof stage.action === 'string' ? stage.action : null,
      dependsOn,
      status: derived.status,
      statusSource: derived.statusSource,
      attempts: entries.length,
      requiredGates: Array.isArray(stage.requiredGates) ? stage.requiredGates.filter((gate) => typeof gate === 'string') : [],
      gateRecords: gateRecords(entries),
      artifacts: artifactsOf(entries)
    });
    for (const dep of dependsOn) {
      if (!stageIds.has(dep)) {
        danglingDependsOn += 1;
        continue;
      }
      edges.push({ from: dep, to: id });
    }
  }

  let events = [];
  let eventChain = null;
  let corruptLines = null;
  if (lockStatus === 'ok') {
    const timeline = inspectRunTimeline({ workspaceRoot, platformId, runId });
    events = Array.isArray(timeline.events) ? timeline.events : [];
    eventChain = typeof timeline.eventChain === 'string' ? timeline.eventChain : null;
    corruptLines = typeof timeline.corruptLines === 'number' ? timeline.corruptLines : null;
  }

  return {
    schema: 'ai-run-graph/v1',
    runId,
    platform: typeof platformId === 'string' ? platformId : null,
    lockStatus,
    graphSha256: lockStatus === 'ok' && typeof execution.expandedGraphSha256 === 'string' ? execution.expandedGraphSha256 : null,
    runStatus,
    error,
    nodes,
    edges,
    events,
    diagnostics: { eventChain, corruptLines, danglingDependsOn, stageStatusInferred }
  };
}
