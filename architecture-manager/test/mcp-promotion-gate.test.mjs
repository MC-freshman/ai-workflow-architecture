// V5 promotion gate: candidate, live jail lint, real r3 and rollback proof must all exist.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { evaluateMcpPromotion } from '../src/domains/software/mcp-promotion.mjs';

const green = {
  candidate: {
    version: '3.1.1',
    manifestVersion: '3.1.1',
    hashSumsVerified: true,
    staticExports: {'certification/file-governance.mjs': ['inspectFileGovernance', 'createContentAddressedSnapshot', 'restoreContentAddressedSnapshot', 'buildRetentionDryRun']},
    candidateExports: {'certification/file-governance.mjs': ['inspectFileGovernance', 'createContentAddressedSnapshot', 'restoreContentAddressedSnapshot', 'buildRetentionDryRun']},
    intentionalExclusions: []
  },
  liveLint: {
    exitCode: 0,
    errorCount: 0,
    jailMounts: [
      {path: '/shared/tool', readOnly: true},
      {path: '/shared/agent', readOnly: true},
      {path: '/shared/software', readOnly: true}
    ]
  },
  r3: {
    ok: true,
    requests: 3,
    serverVersions: ['architecture-manager-mcp@3.1.1', 'ai-novel-platform-mcp@3.2.0']
  },
  rollback: {previousCurrent: {'architecture-manager-mcp': '3.0.1'}, switchVerified: true, restoreVerified: true}
};

test('V5 gate: only all-four-green candidate may switch current', () => {
  const verdict = evaluateMcpPromotion(green);
  assert.equal(verdict.ok, true);
  assert.deepEqual(verdict.blockers, []);
  assert.deepEqual(verdict.dimensions, {exports: 'PASS', liveLint: 'PASS', r3: 'PASS', rollback: 'PASS'});
});

test('V5 gate: missing live jail mount blocks promotion', () => {
  const input = structuredClone(green);
  input.liveLint.jailMounts = input.liveLint.jailMounts.slice(0, 2);
  input.liveLint.exitCode = 1;
  input.liveLint.errorCount = 4;
  const verdict = evaluateMcpPromotion(input);
  assert.equal(verdict.ok, false);
  assert.ok(verdict.blockers.includes('LIVE_JAIL_SCOPE_INCOMPLETE'));
  assert.ok(verdict.blockers.includes('LIVE_LINT_FAILED'));
  assert.equal(verdict.dimensions.liveLint, 'BLOCKED');
});

test('V5 gate: missing V9 exports or unjustified exclusion blocks promotion', () => {
  const input = structuredClone(green);
  input.candidate.candidateExports['certification/file-governance.mjs'] = ['inspectFileGovernance'];
  input.candidate.intentionalExclusions = [{module: 'certification/file-governance.mjs', export: 'restoreContentAddressedSnapshot'}];
  const verdict = evaluateMcpPromotion(input);
  assert.equal(verdict.ok, false);
  assert.ok(verdict.blockers.includes('EXPORT_COVERAGE_GAP'));
  assert.ok(verdict.blockers.includes('INTENTIONAL_EXCLUSION_UNJUSTIFIED'));
  assert.equal(verdict.dimensions.exports, 'FAIL');
});

test('V5 gate: candidate hash drift and absent rollback block current switch', () => {
  const input = structuredClone(green);
  input.candidate.hashSumsVerified = false;
  input.rollback.restoreVerified = false;
  input.rollback.previousCurrent = {};
  const verdict = evaluateMcpPromotion(input);
  assert.equal(verdict.ok, false);
  assert.ok(verdict.blockers.includes('CANDIDATE_HASH_DRIFT'));
  assert.ok(verdict.blockers.includes('ROLLBACK_UNPROVEN'));
  assert.ok(verdict.blockers.includes('ROLLBACK_POINT_MISSING'));
});
