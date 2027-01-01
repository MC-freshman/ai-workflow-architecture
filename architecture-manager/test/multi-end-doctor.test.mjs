// 多端接入自动化：错误翻译、激活卡、批量计划、多端体检域模块测试。
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {
  translateMultiEndError,
  buildActivationCard,
  buildBatchHarnessPlan,
  diagnoseMultiEnd
} from '../src/domains/platforms/multi-end-doctor.mjs';

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-multi-end-doctor-'));
after(() => { fs.rmSync(root, { recursive: true, force: true }); });

function writeJson(relative, value) {
  const target = path.join(root, relative);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, JSON.stringify(value, null, 2));
  return target;
}

writeJson('config/client-map.json', {
  schema: 'ai-client-map/v1',
  platforms: ['codex', 'workbuddy', 'doubao', 'dsh', 'qoder'],
  clients: [
    { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active', displayName: 'Codex' },
    { client: 'workbuddy', platform: 'workbuddy', dispatch: 'runnable', status: 'active', displayName: 'WorkBuddy' },
    { client: 'codebuddy', platform: 'workbuddy', dispatch: 'delegated', status: 'active', displayName: 'CodeBuddy' },
    { client: 'doubao', platform: 'doubao', dispatch: 'cli', status: 'active', displayName: '豆包' },
    { client: 'qoder', platform: 'qoder', dispatch: 'runnable', status: 'active', displayName: 'Qoder' },
    { client: 'dsh', platform: 'dsh', dispatch: 'runnable', status: 'unverified', displayName: 'dsh' }
  ]
});

const bridge = {
  schema: 'ai-platform-bridge/v1.1',
  runner: { enabled: true, config: 'bridge/runner-config.json' },
  modes: ['workflow', 'agent-workflow'],
  defaults: { workflowVersions: {}, agentVersions: {} },
  shared: { readOnly: true },
  runtimeRoot: 'runtime'
};
for (const platform of ['codex', 'workbuddy', 'doubao', 'dsh', 'qoder']) {
  writeJson(`${platform}/bridge.json`, bridge);
}

writeJson('tool/harness-adapters/hosts/codex.json', { dispatch: 'runnable', activation: { status: 'verified', signal: 'codex 新会话派发回执' } });
writeJson('tool/harness-adapters/hosts/workbuddy.json', { dispatch: 'runnable', activation: { status: 'unverified' } });
writeJson('tool/harness-adapters/hosts/codebuddy.json', { dispatch: 'delegated', activation: { status: 'verified' } });
writeJson('tool/wf-hub-mcp/manifest.json', { schema: 'ai-tool/v1', id: 'wf-hub-mcp', version: '0.9.0' });

function healthyHarness() {
  return {
    rows: [
      { shellId: 'codex', root: 'home', path: '.codex/skills/repo-lint', present: true, status: 'in-sync' },
      { shellId: 'workbuddy', root: 'home', path: '.workbuddy/skills/repo-lint', present: true, status: 'local-tamper' },
      { shellId: 'codebuddy', root: 'home', path: '.codebuddy/skills/repo-lint', present: true, status: 'stale-upstream' }
    ],
    shadows: [
      { shellId: 'workbuddy', root: 'home', path: '.codebuddy/skills/repo-lint', present: true, retired: false },
      { shellId: 'workbuddy', root: 'home', path: '.codebuddy/skills/old', present: true, retired: true },
      { shellId: 'codex', root: 'home', path: '.codex/old/repo-lint', present: false, retired: false }
    ]
  };
}

test('translateMultiEndError covers every required failure class with structured actions', () => {
  const cases = [
    ['DENIED: tmp/4.0.0-kernel denied', 'DENIED', 'error'],
    ['spawn wsl.exe EACCES (WinError 5)', 'WINERROR_5', 'error'],
    ['HASH_MISMATCH: Script environment content changed', 'HASH_MISMATCH', 'error'],
    ['ENVIRONMENT_VERIFY_TIMEOUT', 'ENVIRONMENT_VERIFY_TIMEOUT', 'error'],
    ['VERSION_CONFLICT: local-tamper detected', 'VERSION_CONFLICT', 'error'],
    ['stale-upstream: shell bytes older than adapter source', 'STALE_UPSTREAM', 'warn'],
    ['shadow: .codebuddy/skills/wf', 'SHADOW', 'warn'],
    ['REVISION_CONFLICT expected rev 3 got 2', 'REVISION_CONFLICT', 'error'],
    ['MISSING_INPUT: workspaceRoot 必填', 'MISSING_INPUT', 'warn'],
    ['UNSUPPORTED_HOST: projector.py 不存在', 'UNSUPPORTED_HOST', 'error'],
    ['HARNESS_RESPONSE_INVALID: projector validate 没有输出', 'HARNESS_RESPONSE_INVALID', 'error'],
    ['LOCAL_TAMPER: workbuddy:repo:.workbuddy/skills', 'LOCAL_TAMPER', 'error'],
    ['SHELL_ABSENT: codex, workbuddy', 'SHELL_ABSENT', 'warn'],
    ['AI_ROOT_MISMATCH', 'AI_ROOT_MISMATCH', 'warn']
  ];
  const kinds = new Set(['auto', 'manual', 'command']);
  for (const [raw, code, severity] of cases) {
    const translated = translateMultiEndError(raw);
    assert.equal(translated.code, code, raw);
    assert.equal(translated.severity, severity, raw);
    assert.equal(translated.raw, raw, raw);
    assert.ok(translated.title && translated.cause && translated.impact, code);
    assert.ok(Array.isArray(translated.actions) && translated.actions.length > 0, code);
    for (const action of translated.actions) {
      assert.ok(action.label && action.detail, code);
      assert.ok(kinds.has(action.kind), `${code}:${action.kind}`);
    }
  }
  const fallback = translateMultiEndError('something completely unexpected');
  assert.equal(fallback.code, 'UNKNOWN');
  assert.equal(fallback.raw, 'something completely unexpected');
  assert.ok(fallback.actions.length > 0);
  assert.equal(translateMultiEndError(Error('ENVIRONMENT_VERIFY_TIMEOUT')).code, 'ENVIRONMENT_VERIFY_TIMEOUT');
  assert.equal(translateMultiEndError({ code: 'REVISION_CONFLICT' }).code, 'REVISION_CONFLICT');
});

test('buildActivationCard emits per-dispatch entry commands, bind markers and the six-item receipt checklist', () => {
  const codex = buildActivationCard({ workspaceRoot: root, client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active' });
  assert.equal(codex.schema, 'ai-activation-card/v1');
  assert.equal(codex.kind, 'dollar-command');
  assert.match(codex.command, /^\$wfa data-analyst --end codex --client codex \[client:codex\] --project /);
  assert.equal(codex.bind.end, 'codex');
  assert.equal(codex.bind.client, 'codex');
  assert.equal(codex.bind.clientTag, '[client:codex]');
  assert.equal(codex.project.statePath, `share/projects/${codex.project.id}/state.json`);
  assert.equal(codex.checklist.length, 6);
  assert.equal(codex.verified, true);
  assert.ok(codex.notes.some((note) => note.includes('不代表已派发')));
  assert.ok(codex.prompt.includes('[client:codex]'));

  const workbuddy = buildActivationCard({ workspaceRoot: root, client: 'workbuddy', platform: 'workbuddy', dispatch: 'runnable', status: 'active', suggestedProject: 'demo-proj' });
  assert.equal(workbuddy.kind, 'slash-command');
  assert.equal(workbuddy.command, '/wfa data-analyst --end workbuddy --client workbuddy [client:workbuddy] --project demo-proj');
  assert.equal(workbuddy.project.id, 'demo-proj');

  const delegated = buildActivationCard({ client: 'codebuddy', platform: 'workbuddy', dispatch: 'delegated', status: 'active' });
  assert.equal(delegated.kind, 'slash-command');
  assert.ok(delegated.command.includes('--end workbuddy --client codebuddy [client:codebuddy]'));

  const doubao = buildActivationCard({ workspaceRoot: root, client: 'doubao', platform: 'doubao', dispatch: 'cli', status: 'active' });
  assert.equal(doubao.kind, 'cli-command');
  assert.match(doubao.command, /^PYTHONUTF8=1 python -B tool\/wf-kernel\/kernel\.py dispatch /);
  assert.ok(doubao.command.includes('--end doubao --client doubao'));
  assert.ok(doubao.command.includes('[client:doubao]'));
  assert.ok(doubao.cli.summary.startsWith('PYTHONUTF8=1 python -B tool/environment-bridge/bridge.py summary'));
  assert.equal(doubao.verified, true);

  const dsh = buildActivationCard({ workspaceRoot: root, client: 'dsh', platform: 'dsh', dispatch: 'runnable', status: 'unverified' });
  assert.equal(dsh.kind, 'unverified-guidance');
  assert.equal(dsh.command, null);
  assert.match(dsh.guidance, /未验证/);
  assert.equal(dsh.verified, false);
  assert.ok(dsh.prompt.includes('未验证'));
});

test('buildBatchHarnessPlan never auto-approves risk flags or unverified clients', () => {
  const plan = buildBatchHarnessPlan({
    clients: [
      { client: 'ready-one', operable: true, dispatch: 'runnable', shellState: 'in-sync', riskFlags: {} },
      { client: 'stale-one', operable: true, dispatch: 'runnable', shellState: 'stale-upstream', riskFlags: {} },
      { client: 'absent-one', operable: true, dispatch: 'delegated', shellState: 'absent', riskFlags: {} },
      { client: 'tamper-one', operable: true, dispatch: 'runnable', shellState: 'local-tamper', riskFlags: { overwriteTamper: true, retireShadows: true } },
      { client: 'shadow-one', operable: true, dispatch: 'runnable', shellState: 'stale-upstream', riskFlags: { retireShadows: true } },
      { client: 'cli-one', operable: false, dispatch: 'cli', shellState: 'n/a', riskFlags: {} },
      { client: 'unverified-one', operable: true, dispatch: 'runnable', shellState: 'unverified', riskFlags: {} },
      { client: 'inactive-one', operable: false, dispatch: 'runnable', shellState: 'in-sync', riskFlags: {} }
    ]
  });
  assert.equal(plan.schema, 'ai-batch-harness-plan/v1');
  assert.deepEqual(plan.ready, ['ready-one']);
  assert.deepEqual(plan.autoFixable, ['stale-one', 'absent-one']);
  assert.deepEqual(plan.needsApproval.map((item) => item.client), ['tamper-one', 'shadow-one']);
  assert.deepEqual(plan.needsApproval[0].reasons, ['overwrite-tamper', 'retire-shadows']);
  assert.deepEqual(plan.needsApproval[1].reasons, ['retire-shadows']);
  assert.deepEqual(plan.manualOnly.map((item) => item.client), ['cli-one', 'unverified-one', 'inactive-one']);
  for (const entry of [...plan.ready, ...plan.autoFixable]) {
    assert.ok(!plan.needsApproval.some((item) => item.client === entry));
  }
  assert.equal(plan.counts.ready + plan.counts.autoFixable + plan.counts.needsApproval + plan.counts.manualOnly, 8);
});

test('diagnoseMultiEnd reports per-client 7-cell readiness honestly from metadata + injected harness', () => {
  const report = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: () => healthyHarness() });
  assert.equal(report.schema, 'ai-multi-end-doctor/v1');
  assert.equal(report.fast, true);
  assert.equal(report.probe.ok, true);
  assert.equal(report.summary.totalPlatforms, 5);
  assert.equal(report.summary.totalClients, 6);

  const byClient = Object.fromEntries(report.clients.map((row) => [row.client, row]));
  for (const row of report.clients) {
    assert.deepEqual(Object.keys(row.cells).sort(), [
      'activationVerified', 'clientPresent', 'envHealthy', 'mcpReachable', 'noShadow', 'policyReady', 'shellInSync'
    ]);
    for (const [key, cell] of Object.entries(row.cells)) {
      assert.ok(['ok', 'warn', 'fail', 'unverified', 'n/a'].includes(cell.state), `${row.client}.${key}:${cell.state}`);
      assert.ok(cell.label && cell.detail && cell.remediation, `${row.client}.${key}`);
      assert.ok(cell.actionKind, `${row.client}.${key}`);
    }
  }

  const codex = byClient.codex;
  assert.equal(codex.shellState, 'in-sync');
  assert.equal(codex.cells.clientPresent.state, 'ok');
  assert.equal(codex.cells.shellInSync.state, 'ok');
  assert.equal(codex.cells.noShadow.state, 'ok');
  assert.equal(codex.cells.envHealthy.state, 'unverified');
  assert.equal(codex.cells.policyReady.state, 'unverified');
  assert.equal(codex.cells.mcpReachable.state, 'unverified');
  assert.equal(codex.cells.activationVerified.state, 'ok');
  assert.equal(codex.descriptor.activationStatus, 'verified');

  const workbuddy = byClient.workbuddy;
  assert.equal(workbuddy.shellState, 'local-tamper');
  assert.equal(workbuddy.cells.shellInSync.state, 'fail');
  assert.equal(workbuddy.cells.noShadow.state, 'warn');
  assert.deepEqual(workbuddy.shadows, [{ root: 'home', path: '.codebuddy/skills/repo-lint' }]);
  assert.equal(workbuddy.riskFlags.overwriteTamper, true);
  assert.equal(workbuddy.riskFlags.retireShadows, true);
  assert.equal(workbuddy.cells.activationVerified.state, 'unverified');

  const codebuddy = byClient.codebuddy;
  assert.equal(codebuddy.shellState, 'stale-upstream');
  assert.equal(codebuddy.cells.shellInSync.state, 'warn');
  assert.equal(codebuddy.cells.noShadow.state, 'ok');
  assert.equal(codebuddy.cells.activationVerified.state, 'ok');
  assert.equal(codebuddy.riskFlags.overwriteTamper, false);
  assert.equal(codebuddy.riskFlags.retireShadows, false);

  const doubao = byClient.doubao;
  assert.equal(doubao.shellState, 'n/a');
  assert.equal(doubao.cells.clientPresent.state, 'ok');
  assert.equal(doubao.cells.shellInSync.state, 'n/a');
  assert.equal(doubao.cells.noShadow.state, 'n/a');
  assert.equal(doubao.cells.activationVerified.state, 'n/a');

  const qoder = byClient.qoder;
  assert.equal(qoder.cells.clientPresent.state, 'warn');
  assert.equal(qoder.cells.clientPresent.label, '缺宿主描述符');
  assert.equal(qoder.shellState, 'unverified');
  assert.equal(qoder.cells.shellInSync.state, 'unverified');

  const dsh = byClient.dsh;
  assert.equal(dsh.status, 'unverified');
  assert.equal(dsh.shellState, 'unverified');
  assert.equal(dsh.cells.shellInSync.state, 'unverified');
  assert.equal(dsh.cells.activationVerified.state, 'unverified');

  // 影子副本进入翻译后的问题列表，且只记录未退休的活跃影子。
  const shadowIssue = report.translatedIssues.find((issue) => issue.code === 'SHADOW' && issue.source === 'workbuddy.shadows');
  assert.ok(shadowIssue, 'expected SHADOW issue for workbuddy');
  assert.ok(!shadowIssue.raw.includes('skills/old'), 'retired shadow must not be reported');
  assert.ok(report.translatedIssues.some((issue) => issue.code === 'VERSION_CONFLICT' && issue.source === 'workbuddy.shell'));

  // 汇总计数与批量计划一致：风险标记只进 needsApproval，绝不进 autoFixable。
  assert.equal(report.batchPlan.schema, 'ai-batch-harness-plan/v1');
  assert.deepEqual(report.batchPlan.ready, ['codex']);
  assert.deepEqual(report.batchPlan.autoFixable, ['codebuddy']);
  assert.deepEqual(report.batchPlan.needsApproval.map((item) => item.client), ['workbuddy']);
  assert.deepEqual(report.batchPlan.needsApproval[0].reasons, ['overwrite-tamper', 'retire-shadows']);
  assert.deepEqual(report.batchPlan.manualOnly.map((item) => item.client).sort(), ['doubao', 'dsh', 'qoder']);
  assert.equal(report.summary.inSyncCount, 1);
  assert.equal(report.summary.staleCount, 1);
  assert.equal(report.summary.tamperCount, 1);
  assert.equal(report.summary.shadowWarningCount, 1);
  assert.ok(report.summary.needsAttentionCount >= 3);
  assert.ok(report.summary.unverifiedCount >= 4);
  assert.equal(Object.values(report.summary.cellStates).reduce((sum, count) => sum + count, 0), 6 * 7);

  // 输出不应泄漏绝对工作区路径。
  const serialized = JSON.stringify(report);
  assert.ok(!serialized.includes(root), 'report must not leak absolute workspace root');
  assert.ok(!serialized.includes(root.replaceAll('\\', '/')), 'report must not leak absolute workspace root (posix)');
});

test('diagnoseMultiEnd tolerates probe failures without throwing and translates the raw error', () => {
  const denied = diagnoseMultiEnd({
    workspaceRoot: root,
    harnessLoader: () => { throw Error('DENIED: EACCES tmp/4.0.0-kernel'); }
  });
  assert.equal(denied.probe.ok, false);
  assert.equal(denied.probe.errorCode, 'DENIED');
  const probeIssue = denied.translatedIssues.find((issue) => issue.source === 'projector.validate');
  assert.equal(probeIssue.code, 'DENIED');
  assert.ok(probeIssue.actions.length > 0);
  const codex = denied.clients.find((row) => row.client === 'codex');
  assert.equal(codex.shellState, 'probe-failed');
  assert.equal(codex.cells.shellInSync.state, 'fail');
  assert.equal(codex.cells.shellInSync.error.code, 'DENIED');
  assert.equal(codex.cells.noShadow.state, 'unverified');
  const doubao = denied.clients.find((row) => row.client === 'doubao');
  assert.equal(doubao.cells.shellInSync.state, 'n/a');

  const malformed = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: () => ({ rows: 'nope' }) });
  assert.equal(malformed.probe.ok, false);
  assert.equal(malformed.probe.errorCode, 'HARNESS_RESPONSE_INVALID');

  const asyncLoader = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: async () => healthyHarness() });
  assert.equal(asyncLoader.probe.ok, false);
  assert.equal(asyncLoader.probe.errorCode, 'HARNESS_RESPONSE_INVALID');
});

test('diagnoseMultiEnd rejects missing or relative workspaceRoot', () => {
  assert.throws(() => diagnoseMultiEnd({}), /MISSING_INPUT/);
  assert.throws(() => diagnoseMultiEnd({ workspaceRoot: 'relative/root' }), /MISSING_INPUT/);
});

/* ── 盲审缺陷回归（D-05/D-06/D-07） ───────────────────────────── */

test('D-05 activation cards honor descriptor activation.status and never fabricate commands for unknown clients', () => {
  const activeUnverified = buildActivationCard({ workspaceRoot: root, client: 'workbuddy', platform: 'workbuddy', dispatch: 'runnable', status: 'active' });
  assert.equal(activeUnverified.activationStatus, 'unverified');
  assert.equal(activeUnverified.verified, false);
  assert.equal(activeUnverified.kind, 'slash-command');

  const codex = buildActivationCard({ workspaceRoot: root, client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active' });
  assert.equal(codex.activationStatus, 'verified');
  assert.equal(codex.verified, true);

  const ghost = buildActivationCard({ client: 'ghost' });
  assert.equal(ghost.kind, 'unverified-guidance');
  assert.equal(ghost.command, null);
  assert.equal(ghost.verified, false);
  assert.equal(ghost.dispatch, 'unverified');
  assert.equal(ghost.status, 'unverified');
  assert.ok(!ghost.prompt.includes('/wfa data-analyst'));

  const ghostActive = buildActivationCard({ workspaceRoot: root, client: 'ghost', platform: 'ghost', dispatch: 'runnable', status: 'active' });
  assert.equal(ghostActive.descriptorPresent, false);
  assert.equal(ghostActive.kind, 'unverified-guidance');
  assert.equal(ghostActive.command, null);
  assert.equal(ghostActive.verified, false);

  const report = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: () => healthyHarness() });
  const byClient = Object.fromEntries(report.clients.map((row) => [row.client, row]));
  assert.equal(byClient.codex.activationCard.verified, true);
  assert.equal(byClient.workbuddy.activationCard.verified, false);
  assert.equal(byClient.codebuddy.activationCard.verified, true);
  assert.equal(byClient.dsh.activationCard.verified, false);
  assert.equal(byClient.dsh.activationCard.command, null);
  assert.equal(byClient.qoder.activationCard.verified, false);
  assert.equal(byClient.qoder.activationCard.command, null);
});

test('D-06 probe validates every row/shadow element and projector exit statuses', () => {
  for (const payload of [{ rows: [null], shadows: [] }, { rows: [], shadows: [null] }]) {
    const report = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: () => payload });
    assert.equal(report.probe.ok, false);
    assert.equal(report.probe.errorCode, 'HARNESS_RESPONSE_INVALID');
  }

  const stubRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-multi-end-stub-'));
  const writeAt = (relative, content) => {
    const target = path.join(stubRoot, relative);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
  };
  try {
    writeAt('config/client-map.json', JSON.stringify({
      schema: 'ai-client-map/v1',
      platforms: ['codebuddy'],
      clients: [{ client: 'codebuddy', platform: 'codebuddy', dispatch: 'runnable', status: 'active' }]
    }));
    writeAt('tool/harness-adapters/projector.py', 'import json, sys\nprint(json.dumps({"ok": True, "rows": [], "shadows": []}))\nsys.exit(2)\n');
    const statusTwo = diagnoseMultiEnd({ workspaceRoot: stubRoot });
    assert.equal(statusTwo.probe.ok, false);
    assert.equal(statusTwo.probe.errorCode, 'HARNESS_RESPONSE_INVALID');

    writeAt('tool/harness-adapters/projector.py', 'import json, sys\nprint(json.dumps({"ok": False, "error": {"code": "VERSION_CONFLICT", "message": "stale"}, "rows": [], "shadows": []}))\nsys.exit(1)\n');
    const statusOne = diagnoseMultiEnd({ workspaceRoot: stubRoot });
    assert.equal(statusOne.probe.ok, true);
    assert.ok(statusOne.translatedIssues.some((issue) => issue.source === 'projector.validate'));

    writeAt('tool/harness-adapters/projector.py', 'import json, sys\nprint(json.dumps({"ok": False, "rows": [], "shadows": []}))\nsys.exit(0)\n');
    const mismatch = diagnoseMultiEnd({ workspaceRoot: stubRoot });
    assert.equal(mismatch.probe.ok, false);
    assert.equal(mismatch.probe.errorCode, 'HARNESS_RESPONSE_INVALID');
  } finally {
    fs.rmSync(stubRoot, { recursive: true, force: true });
  }
});

test('D-07 probe failures are counted separately from tamper and stale states', () => {
  const denied = diagnoseMultiEnd({
    workspaceRoot: root,
    harnessLoader: () => { throw Error('DENIED: EACCES tmp/4.0.0-kernel'); }
  });
  assert.equal(denied.summary.tamperCount, 0);
  assert.equal(denied.summary.staleCount, 0);
  assert.ok(denied.summary.probeFailCount > 0);

  const healthy = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: () => healthyHarness() });
  assert.equal(healthy.summary.tamperCount, 1);
  assert.equal(healthy.summary.staleCount, 1);
  assert.equal(healthy.summary.probeFailCount, 0);
});

test('D-08 projector ok=false without error classifies LOCAL_TAMPER / SHELL_ABSENT rows and AI_ROOT mismatch', () => {
  const absent = diagnoseMultiEnd({
    workspaceRoot: root,
    harnessLoader: () => ({
      ok: false,
      rows: [{ shellId: 'codex', root: 'repo', path: '.codex/skills', role: 'primary', present: false }],
      shadows: []
    })
  });
  assert.ok(absent.translatedIssues.some((issue) => issue.code === 'SHELL_ABSENT' && issue.source === 'projector.validate'));
  assert.ok(!absent.translatedIssues.some((issue) => issue.source === 'projector.validate' && issue.code === 'UNKNOWN'));

  const tampered = diagnoseMultiEnd({
    workspaceRoot: root,
    harnessLoader: () => ({
      ok: false,
      rows: [{ shellId: 'codex', root: 'repo', path: '.codex/skills', role: 'primary', present: true, status: 'local-tamper' }],
      shadows: []
    })
  });
  assert.ok(tampered.translatedIssues.some((issue) => issue.code === 'LOCAL_TAMPER' && issue.source === 'projector.validate'));

  const previous = process.env.AI_ROOT;
  process.env.AI_ROOT = path.join(root, 'different-ambient-root');
  try {
    const mismatched = diagnoseMultiEnd({ workspaceRoot: root, harnessLoader: () => healthyHarness() });
    assert.ok(mismatched.translatedIssues.some((issue) => issue.code === 'AI_ROOT_MISMATCH' && issue.source === 'env.AI_ROOT'));
  } finally {
    if (previous === undefined) delete process.env.AI_ROOT;
    else process.env.AI_ROOT = previous;
  }
});
