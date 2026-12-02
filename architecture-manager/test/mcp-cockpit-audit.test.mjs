import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { readGateCockpit } from '../src/domains/audit/cockpit.mjs';
import { sha256 } from '../src/core/hash.mjs';
import { stableJson } from '../src/core/json.mjs';

const ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'mcp-cockpit-'));
test.after(() => fs.rmSync(ROOT, {recursive: true, force: true}));
const runtime = path.join(ROOT, 'architecture-manager', 'runtime');
const plans = path.join(runtime, 'mcp-plans');
const audits = path.join(runtime, 'mcp-audit');

function plan(id, {expiresAt = Date.now() + 60_000, tool = 'arch_write'} = {}) {
  const record = {
    schema: 'ai-mcp-plan/v1',
    planId: id,
    tool,
    argsSha256: 'a'.repeat(64),
    createdAt: new Date().toISOString(),
    expiresAt,
    clientId: 'cockpit-test',
    tokenHash: 'b'.repeat(64),
    planDigest: 'c'.repeat(64)
  };
  fs.mkdirSync(path.join(plans, 'default'), {recursive: true});
  fs.writeFileSync(path.join(plans, 'default', `${id}.json`), JSON.stringify(record));
  return record;
}

function auditLine(previous, seq, decision, id) {
  const body = {
    schema: 'ai-mcp-audit/v1', seq, at: new Date().toISOString(), prev: previous,
    decision, tool: 'arch_write', planId: id, planDigest: 'c'.repeat(64), argsSha256: 'a'.repeat(64), clientId: 'cockpit-test'
  };
  const hash = sha256(stableJson(body));
  return {...body, hash};
}

function writeAudit(entries) {
  fs.mkdirSync(audits, {recursive: true});
  fs.writeFileSync(path.join(audits, 'default.jsonl'), entries.map((e) => JSON.stringify(e)).join('\n') + '\n');
}

test('missing audit with a pending plan is shown as unknown, never green', () => {
  plan('missing-audit');
  const cockpit = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: 'default'});
  assert.equal(cockpit.mcpPlanAudit.status, 'missing');
  assert.equal(cockpit.mcpPlanAudit.ok, false);
  assert.equal(cockpit.mcpPlanAudit.reason, 'MCP_AUDIT_MISSING');
  assert.equal(cockpit.mcpPlanAudit.planCounts.pending, 1);
});

test('broken audit chain is shown as failed and does not leak plan tokens', () => {
  const first = auditLine('GENESIS', 1, 'planned', 'broken');
  const second = {...auditLine(first.hash, 2, 'confirmed', 'broken'), prev: 'not-the-first-hash'};
  writeAudit([first, second]);
  plan('broken');
  const cockpit = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: 'default'});
  assert.equal(cockpit.mcpPlanAudit.status, 'failed');
  assert.equal(cockpit.mcpPlanAudit.ok, false);
  assert.equal(cockpit.mcpPlanAudit.reason, 'MCP_AUDIT_CORRUPT');
  assert.equal(cockpit.mcpPlanAudit.audit.entries, 1);
  const serialized = JSON.stringify(cockpit.mcpPlanAudit);
  assert.equal(serialized.includes('tokenHash'), false);
  assert.equal(serialized.includes('confirmToken'), false);
});

test('valid audit plus an expired plan is explicitly expired, with hashes preserved', () => {
  const first = auditLine('GENESIS', 1, 'planned', 'expired');
  const second = auditLine(first.hash, 2, 'confirmed', 'expired');
  writeAudit([first, second]);
  plan('expired', {expiresAt: Date.now() - 1000});
  const cockpit = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: 'default'});
  assert.equal(cockpit.mcpPlanAudit.status, 'expired');
  assert.equal(cockpit.mcpPlanAudit.ok, true);
  assert.equal(cockpit.mcpPlanAudit.planCounts.expired, 1);
  assert.equal(cockpit.mcpPlanAudit.audit.ok, true);
  assert.equal(cockpit.mcpPlanAudit.audit.entries, 2);
  assert.match(cockpit.mcpPlanAudit.audit.auditSha256, /^[0-9a-f]{64}$/);
  assert.match(cockpit.mcpPlanAudit.audit.lastHash, /^[0-9a-f]{64}$/);
});

test('cross-platform summary is a sha256 bundle of namespaces, not platform runtime reads', () => {
  fs.mkdirSync(path.join(ROOT, 'doubao', 'runtime', 'mcp-audit'), {recursive: true});
  fs.writeFileSync(path.join(ROOT, 'doubao', 'runtime', 'mcp-audit', 'private.jsonl'), JSON.stringify(auditLine('GENESIS', 1, 'planned', 'private')) + '\n');
  const cockpit = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: 'default'});
  assert.equal(cockpit.mcpSummary.schema, 'manager-mcp-audit-summary/v1');
  assert.deepEqual(cockpit.mcpSummary.namespaces.map((n) => n.namespace), ['default']);
  assert.match(cockpit.mcpSummary.bundleSha256, /^[0-9a-f]{64}$/);
  assert.equal(JSON.stringify(cockpit.mcpSummary).includes('private.jsonl'), false);
});

test('unsafe namespace is rejected instead of escaping the manager runtime', () => {
  const cockpit = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: '../escape'});
  assert.equal(cockpit.mcpPlanAudit.status, 'invalid');
  assert.equal(cockpit.mcpPlanAudit.ok, false);
  assert.equal(cockpit.mcpPlanAudit.reason, 'MCP_NAMESPACE_INVALID');
});

test('evidence reuse summary re-checks six bindings and the evidence bytes before showing green', () => {
  const proof = path.join(ROOT, 'codex', 'runtime', 'manager-check', 'proof.json');
  fs.mkdirSync(path.dirname(proof), {recursive: true});
  fs.writeFileSync(proof, 'proof');
  const fields = ['configSha256', 'versionsSha256', 'adapterSha256', 'environmentSha256', 'probeSha256', 'resourceSha256'];
  const binding = Object.fromEntries(fields.map((field) => [field, sha256(field)]));
  const index = path.join(ROOT, 'architecture-manager', 'runtime', 'evidence-index.json');
  fs.mkdirSync(path.dirname(index), {recursive: true});
  fs.writeFileSync(index, JSON.stringify({schema: 'ai-manager-evidence-index/v1', updatedAt: '2026-11-14T00:00:00.000Z', entries: {codex: {platformId: 'codex', binding, state: 'reused', source: 'onboarding-state', evidencePath: proof, evidenceSha256: sha256(fs.readFileSync(proof)), checkedAt: '2026-11-14T00:00:00.000Z'}}}));
  const cockpit = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: 'default'});
  assert.equal(cockpit.evidenceReuse.counts.reused, 1);
  assert.equal(cockpit.evidenceReuse.entries[0].reason, null);
  fs.writeFileSync(proof, 'tampered');
  const tampered = readGateCockpit({workspaceRoot: ROOT, evidenceDir: path.join(ROOT, 'evidence'), mcpNamespace: 'default'});
  assert.equal(tampered.evidenceReuse.counts.reused, 0);
  assert.equal(tampered.evidenceReuse.counts.invalid, 1);
});
