// V2 acceptance policy: dependency edges must form a DAG; runtime coupling is allowed only
// when every actual edge has an owned, justified entry in the committed allowlist.
const edgeKey = (edge) => edge.from + '->' + edge.to;

export function findDependencyCycles({modules}) {
  const adjacency = new Map(modules.map((module) => [module.id, [...module.dependsOn]]));
  const state = new Map();
  const stack = [];
  const cycles = new Map();
  const visit = (id) => {
    const mark = state.get(id) || 0;
    if (mark === 1) {
      const start = stack.indexOf(id);
      const cycle = stack.slice(start).concat(id);
      cycles.set(cycle.slice(0, -1).slice().sort().join('|'), cycle);
      return;
    }
    if (mark === 2) return;
    state.set(id, 1);
    stack.push(id);
    for (const target of adjacency.get(id) || []) {
      if (!adjacency.has(target)) continue;
      visit(target);
    }
    stack.pop();
    state.set(id, 2);
  };
  for (const id of adjacency.keys()) visit(id);
  return [...cycles.values()];
}

function actualEdges(contracts) {
  return contracts.modules.flatMap((row) => row.runtimeCoupling.map((target) => ({from: row.id, to: target})));
}

function validText(value) {
  return typeof value === 'string' && value.trim().length >= 12;
}

export function validateRuntimeCouplingPolicy({contracts, allowlist}) {
  const issues = [];
  const actual = actualEdges(contracts);
  const actualKeys = new Set(actual.map(edgeKey));
  const allowed = Array.isArray(allowlist.edges) ? allowlist.edges : [];
  const allowedKeys = new Set();
  const moduleIds = new Set(contracts.modules.map((row) => row.id));

  for (const edge of allowed) {
    const key = edgeKey(edge);
    if (allowedKeys.has(key)) {
      issues.push({code: 'RUNTIME_COUPLING_DUPLICATE', edge: key});
      continue;
    }
    allowedKeys.add(key);
    if (!moduleIds.has(edge.from) || !moduleIds.has(edge.to)) {
      issues.push({code: 'RUNTIME_COUPLING_UNKNOWN_MODULE', edge: key});
    }
    if (!validText(edge.owner) || !validText(edge.reason)) {
      issues.push({code: 'RUNTIME_COUPLING_UNJUSTIFIED', edge: key});
    }
  }
  for (const key of actualKeys) {
    if (!allowedKeys.has(key)) issues.push({code: 'RUNTIME_COUPLING_UNREGISTERED', edge: key});
  }
  for (const key of allowedKeys) {
    if (!actualKeys.has(key)) issues.push({code: 'RUNTIME_COUPLING_STALE', edge: key});
  }

  if (allowlist.schema !== 'ai-manager-runtime-coupling-allowlist/v1') {
    issues.push({code: 'RUNTIME_COUPLING_SCHEMA', edge: allowlist.schema || null});
  }
  if (!allowlist.summary || allowlist.summary.expectedEdgeCount !== actualKeys.size) {
    issues.push({code: 'RUNTIME_COUPLING_COUNT_DRIFT', edge: actualKeys.size});
  }

  return {edgeCount: actual.length, allowedCount: allowed.length, issues};
}
