function byKey(rows, keyFn) {
  const map = new Map();
  for (const row of rows || []) map.set(keyFn(row), row);
  return map;
}

function countBy(rows, field) {
  const counts = {};
  for (const row of rows || []) {
    const key = row?.[field] || 'unknown';
    counts[key] = (counts[key] || 0) + 1;
  }
  return counts;
}

function sameResource(left, right) {
  return left?.version === right?.version && left?.resolvedFrom === right?.resolvedFrom && left?.kind === right?.kind && left?.id === right?.id;
}

function eventSummary(run) {
  return {
    total: (run.events || []).length,
    byType: countBy(run.events, 'type'),
    byStatus: countBy(run.events, 'status'),
    eventChain: run.eventChain || null,
    corruptLines: run.corruptLines || 0
  };
}

export function diffRuns({ left, right } = {}) {
  if (!left || !right) throw Object.assign(new Error('RUN_DIFF_INPUT_REQUIRED'), { code: 'RUN_DIFF_INPUT_REQUIRED' });
  if (left.runRoot && left.runRoot === right.runRoot) throw Object.assign(new Error('RUN_DIFF_SAME_RUN'), { code: 'RUN_DIFF_SAME_RUN' });

  const leftStages = byKey(left.stages, (stage) => stage.id);
  const rightStages = byKey(right.stages, (stage) => stage.id);
  const stageIds = [...new Set([...leftStages.keys(), ...rightStages.keys()])].sort();
  const stages = stageIds.map((id) => {
    const leftStage = leftStages.get(id) || null;
    const rightStage = rightStages.get(id) || null;
    const changed = leftStage?.status !== rightStage?.status || leftStage?.attempts !== rightStage?.attempts || leftStage?.action !== rightStage?.action;
    return { id, left: leftStage, right: rightStage, changed };
  });

  const leftResources = byKey(left.run?.resources, (resource) => resource.key || `${resource.kind}:${resource.id}`);
  const rightResources = byKey(right.run?.resources, (resource) => resource.key || `${resource.kind}:${resource.id}`);
  const resourceKeys = [...new Set([...leftResources.keys(), ...rightResources.keys()])].sort();
  const resources = resourceKeys.map((key) => {
    const leftResource = leftResources.get(key) || null;
    const rightResource = rightResources.get(key) || null;
    const state = !leftResource ? 'added' : !rightResource ? 'removed' : sameResource(leftResource, rightResource) ? 'unchanged' : 'changed';
    return { key, state, left: leftResource, right: rightResource };
  });

  const summary = {
    changedStages: stages.filter((row) => row.changed).length,
    addedResources: resources.filter((row) => row.state === 'added').length,
    removedResources: resources.filter((row) => row.state === 'removed').length,
    changedResources: resources.filter((row) => row.state === 'changed').length,
    leftEvents: (left.events || []).length,
    rightEvents: (right.events || []).length
  };
  return {
    schema: 'manager-run-diff/v1',
    left: { runRoot: left.runRoot, runId: left.run?.runId || null },
    right: { runRoot: right.runRoot, runId: right.run?.runId || null },
    stages,
    resources,
    events: { left: eventSummary(left), right: eventSummary(right) },
    summary,
    businessSuccess: null
  };
}
