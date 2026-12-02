// N1 (approved U-table 20261113): read-only governance cockpit aggregation.
// Reads RECORDED evidence only (never runs drift/audit scripts live); every block carries
// its recordedAt and missing evidence degrades to null — never fabricated green.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readDefectBook } from './defects.mjs';
import { computeBinding } from '../../../scripts/check-mcp-binding.mjs';
import { sourceSnapshot } from '../../../scripts/conform-proof.mjs';
import { sha256 } from '../../core/hash.mjs';
import { stableJson } from '../../core/json.mjs';
import { readTraceWaterfall } from './trace-waterfall.mjs';

const managerRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const readJson = (file) => {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; }
};

// V6: read-only evidence reuse summary. The index is advisory: every entry is
// re-checked here (six hashes, platform path and byte hash) before any row can
// render as reused. Missing/corrupt evidence never becomes green.
const EVIDENCE_INDEX_SCHEMA = 'ai-manager-evidence-index/v1';
const EVIDENCE_FIELDS = ['configSha256', 'versionsSha256', 'adapterSha256', 'environmentSha256', 'probeSha256', 'resourceSha256'];
const EVIDENCE_STATES = ['fresh', 'reused', 'invalidated', 'missing', 'invalid'];

function evidencePathInside(root, platformId, file) {
  try {
    const target = path.resolve(file);
    const platformDir = path.join(path.resolve(root), platformId);
    const insideRoot = path.relative(path.resolve(root), target);
    const insidePlatform = path.relative(platformDir, target);
    return !!insideRoot && !insideRoot.startsWith('..') && !!insidePlatform && !insidePlatform.startsWith('..') && !path.isAbsolute(insidePlatform);
  } catch { return false; }
}

function readEvidenceReuse(workspaceRoot) {
  const file = path.join(path.resolve(workspaceRoot), 'architecture-manager', 'runtime', 'evidence-index.json');
  const empty = {schema: 'manager-evidence-reuse/v1', present: false, corrupt: false, updatedAt: null, counts: {fresh: 0, reused: 0, invalidated: 0, missing: 0, invalid: 0}, entries: []};
  if (!fs.existsSync(file)) return empty;
  let value;
  try { value = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return {...empty, present: true, corrupt: true}; }
  if (value?.schema !== EVIDENCE_INDEX_SCHEMA || !value.entries || typeof value.entries !== 'object' || Array.isArray(value.entries)) return {...empty, present: true, corrupt: true};
  const counts = {...empty.counts};
  const entries = [];
  for (const [platformId, entry] of Object.entries(value.entries).sort(([a], [b]) => a.localeCompare(b))) {
    const safePlatform = /^[a-z0-9][a-z0-9-]{0,63}$/.test(platformId);
    const complete = safePlatform && entry && EVIDENCE_FIELDS.every((field) => typeof entry.binding?.[field] === 'string' && /^[a-f0-9]{64}$/.test(entry.binding[field]));
    let state = complete && EVIDENCE_STATES.includes(entry.state) ? entry.state : 'invalid';
    let reason = complete ? null : safePlatform ? 'EVIDENCE_BINDING_INCOMPLETE' : 'EVIDENCE_PLATFORM_INVALID';
    if (state === 'reused' && (!entry.evidencePath || !evidencePathInside(workspaceRoot, platformId, entry.evidencePath))) { state = 'missing'; reason = 'EVIDENCE_MISSING'; }
    else if (state === 'reused') {
      try { if (sha256(fs.readFileSync(entry.evidencePath)) !== entry.evidenceSha256) { state = 'invalid'; reason = 'EVIDENCE_HASH_MISMATCH'; } }
      catch { state = 'missing'; reason = 'EVIDENCE_MISSING'; }
    }
    counts[state] += 1;
    entries.push({platformId, state, source: typeof entry.source === 'string' ? entry.source : null, checkedAt: typeof entry.checkedAt === 'string' ? entry.checkedAt : null, evidenceSha256: typeof entry.evidenceSha256 === 'string' ? entry.evidenceSha256 : null, reason});
  }
  return {schema: 'manager-evidence-reuse/v1', present: true, corrupt: false, updatedAt: typeof value.updatedAt === 'string' ? value.updatedAt : null, counts, entries};
}
const MCP_PLAN_SCHEMA = 'ai-mcp-plan/v1';
const MCP_AUDIT_SCHEMA = 'ai-mcp-audit/v1';
const SAFE_NAMESPACE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

function mcpRuntimePaths(workspaceRoot) {
  const managerRuntime = path.join(path.resolve(workspaceRoot), 'architecture-manager', 'runtime');
  return {
    plans: path.join(managerRuntime, 'mcp-plans'),
    audits: path.join(managerRuntime, 'mcp-audit')
  };
}

function auditEntryHash(entry) {
  const { hash: _hash, ...body } = entry || {};
  return sha256(stableJson(body));
}

function safePlanRecord(value) {
  if (!value || !Number.isFinite(value.expiresAt) || !(typeof value.createdAt === 'string' || Number.isFinite(value.createdAt))) return null;
  if (value.schema !== MCP_PLAN_SCHEMA || typeof value.planId !== 'string' || typeof value.tool !== 'string') return null;
  return {
    planId: value.planId,
    tool: value.tool,
    argsSha256: typeof value.argsSha256 === 'string' ? value.argsSha256 : null,
    createdAt: value.createdAt,
    expiresAt: value.expiresAt,
    clientId: typeof value.clientId === 'string' ? value.clientId : null,
    planDigest: typeof value.planDigest === 'string' ? value.planDigest : null
  };
}

function readMcpPlanAudit(workspaceRoot, namespace) {
  if (typeof namespace !== 'string' || !SAFE_NAMESPACE.test(namespace)) {
    return {schema: 'manager-mcp-plan-audit/v1', namespace: null, status: 'invalid', ok: false, reason: 'MCP_NAMESPACE_INVALID', planCounts: {pending: 0, consumed: 0, expired: 0, invalid: 0}, plans: [], audit: {present: false, ok: false, entries: 0, auditSha256: null, lastHash: null, reason: 'MCP_NAMESPACE_INVALID', latest: []}};
  }
  const {plans, audits} = mcpRuntimePaths(workspaceRoot);
  const planDir = path.join(plans, namespace);
  const auditFile = path.join(audits, `${namespace}.jsonl`);
  const planCounts = {pending: 0, consumed: 0, expired: 0, invalid: 0};
  const planRows = [];
  const now = Date.now();
  if (fs.existsSync(planDir) && fs.statSync(planDir).isDirectory()) {
    for (const name of fs.readdirSync(planDir).sort()) {
      const full = path.join(planDir, name);
      if (!fs.statSync(full).isFile()) continue;
      if (name.endsWith('.consumed.json')) { planCounts.consumed += 1; continue; }
      if (name.startsWith('.') || name.includes('.tmp-')) continue;
      const record = safePlanRecord(readJson(full));
      if (!record) { planCounts.invalid += 1; continue; }
      const expired = record.expiresAt <= now;
      if (expired) planCounts.expired += 1; else planCounts.pending += 1;
      planRows.push({...record, expired});
    }
  }
  planRows.sort((a, b) => b.createdAt - a.createdAt);
  const audit = {present: false, ok: false, entries: 0, auditSha256: null, lastHash: null, reason: 'MCP_AUDIT_MISSING', latest: []};
  let auditStatus = 'missing';
  if (fs.existsSync(auditFile)) {
    audit.present = true;
    audit.auditSha256 = sha256(fs.readFileSync(auditFile));
    const lines = fs.readFileSync(auditFile, 'utf8').split('\n').filter(Boolean);
    let prev = 'GENESIS';
    let expectedSeq = 1;
    let broken = lines.length === 0;
    for (const line of lines) {
      let entry;
      try { entry = JSON.parse(line); } catch { broken = true; break; }
      if (!entry || entry.schema !== MCP_AUDIT_SCHEMA || typeof entry.hash !== 'string' || entry.seq !== expectedSeq || entry.prev !== prev || auditEntryHash(entry) !== entry.hash) { broken = true; break; }
      audit.latest.push({
        seq: entry.seq,
        at: entry.at || null,
        decision: entry.decision || null,
        code: entry.code || null,
        tool: entry.tool || null,
        planId: entry.planId || null,
        clientId: entry.clientId || null,
        hash: entry.hash
      });
      prev = entry.hash;
      expectedSeq += 1;
    }
    audit.entries = audit.latest.length;
    audit.lastHash = audit.latest.at(-1)?.hash || null;
    audit.ok = !broken;
    audit.reason = broken ? 'MCP_AUDIT_CORRUPT' : null;
    auditStatus = broken ? 'failed' : 'ok';
    audit.latest = audit.latest.slice(-30).reverse();
  }
  let status = auditStatus;
  let reason = audit.reason;
  if (status === 'ok' && planCounts.invalid > 0) { status = 'unknown'; reason = 'MCP_PLAN_RECORD_INVALID'; }
  if (status === 'ok' && planCounts.expired > 0) { status = 'expired'; reason = 'MCP_PLAN_EXPIRED'; }
  const ok = status === 'ok' || status === 'expired';
  return {
    schema: 'manager-mcp-plan-audit/v1',
    namespace,
    status,
    ok,
    reason,
    planCounts,
    plans: planRows.slice(0, 30),
    audit
  };
}

function readMcpSummary(workspaceRoot) {
  const {plans, audits} = mcpRuntimePaths(workspaceRoot);
  const namespaces = new Set();
  if (fs.existsSync(plans) && fs.statSync(plans).isDirectory()) {
    for (const name of fs.readdirSync(plans)) {
      if (SAFE_NAMESPACE.test(name) && fs.existsSync(path.join(plans, name)) && fs.statSync(path.join(plans, name)).isDirectory()) namespaces.add(name);
    }
  }
  if (fs.existsSync(audits) && fs.statSync(audits).isDirectory()) {
    for (const name of fs.readdirSync(audits)) {
      if (name.endsWith('.jsonl')) {
        const id = name.slice(0, -'.jsonl'.length);
        if (SAFE_NAMESPACE.test(id)) namespaces.add(id);
      }
    }
  }
  const rows = [...namespaces].sort().map((namespace) => {
    const state = readMcpPlanAudit(workspaceRoot, namespace);
    return {
      namespace,
      status: state.status,
      ok: state.ok,
      planCounts: state.planCounts,
      audit: {
        present: state.audit.present,
        ok: state.audit.ok,
        entries: state.audit.entries,
        auditSha256: state.audit.auditSha256,
        lastHash: state.audit.lastHash,
        reason: state.audit.reason
      }
    };
  });
  return {
    schema: 'manager-mcp-audit-summary/v1',
    generatedAt: new Date().toISOString(),
    namespaces: rows,
    bundleSha256: sha256(stableJson(rows))
  };
}

export function readGateCockpit(options = {}) {
  const workspaceRoot = options.workspaceRoot ?? path.resolve(managerRoot, '..');
  const evidenceDir = options.evidenceDir ?? path.join(os.tmpdir(), 'architecture-manager-conform');
  const conform = readJson(path.join(evidenceDir, 'conform.json'));
  let sourcesDrifted = null;
  if (conform && Array.isArray(conform.sources)) {
    try { sourcesDrifted = JSON.stringify(conform.sources) !== JSON.stringify(sourceSnapshot(managerRoot)); }
    catch { sourcesDrifted = null; }
  }
  const sbom = readJson(path.join(evidenceDir, 'sbom.cdx.json'));
  const audit = readJson(path.join(evidenceDir, 'audit.json'));
  const binding = computeBinding();
  const defects = readDefectBook(workspaceRoot);
  const registry = readJson(path.join(managerRoot, 'src/app/module-registry.json'));
  const overrides = readJson(path.join(managerRoot, 'src/app/module-overrides.json'));
  return {
    schema: 'manager-gate-cockpit/v1',
    generatedAt: new Date().toISOString(),
    evidenceDir,
    conform: conform ? {
      ok: conform.ok ?? null,
      digest: conform.digest ?? null,
      recordedAt: conform.recordedAt ?? null,
      sourceStable: conform.sourceStable ?? null,
      steps: (conform.results || []).map((row) => ({ name: row.name, ok: row.ok })),
      tests: (() => { const t = (conform.results || []).find((row) => row.name === 'tests'); return t ? { tests: t.tests, pass: t.pass, fail: t.fail, skipped: t.skipped } : null; })(),
      sourcesDrifted
    } : null,
    mcpBinding: {
      manager: { count: binding.manager.count, sha256: binding.manager.sha256 },
      novel: binding.novel ? { count: binding.novel.count, sha256: binding.novel.sha256 } : null,
      novelSkipped: binding.novel === null
    },
    supplyChain: {
      sbom: sbom ? { bomFormat: sbom.bomFormat, specVersion: sbom.specVersion, components: (sbom.components || []).length } : null,
      audit: audit ? { counts: audit.metadata?.vulnerabilities ?? null, names: Object.keys(audit.vulnerabilities || {}) } : null
    },
    defects: defects.present && !defects.corrupt
      ? { total: defects.total, counts: defects.counts, redRows: defects.redRows }
      : { present: !!defects.present, corrupt: !!defects.corrupt, redRows: [] },
    registry: registry ? { summary: registry.summary, overrides: overrides?.overrides ?? {} } : null,
    mcpPlanAudit: readMcpPlanAudit(workspaceRoot, options.mcpNamespace ?? 'default'),
    mcpSummary: options.mcpSummary === false ? null : readMcpSummary(workspaceRoot),
    evidenceReuse: readEvidenceReuse(workspaceRoot),
    trace: readTraceWaterfall({ directory: path.join(path.resolve(workspaceRoot), 'architecture-manager', 'runtime', 'traces') }),
    notes: [
      '证据非实时：conform/供应链读最近一次落盘证据，drift 与审计脚本仍为手动判据。',
      '缺失证据降级为 null，不假绿；sourcesDrifted=true 表示证据源快照与当前源码不一致。',
      'MCP plan/audit 只读管理台工作区的 architecture-manager/runtime；跨台摘要包只含计数与 sha256，不读取平台私有 runtime。',
      'trace 只读 architecture-manager/runtime/traces；前端只能按状态/文本/时间筛选，不能指定任意目录。'
    ]
  };
}