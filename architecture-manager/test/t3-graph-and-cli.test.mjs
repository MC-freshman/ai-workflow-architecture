// CLI 只读子命令：doctor / t3-graph，以及 T3 图解析的边界与只读性。
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const cli = path.join(ROOT, 'src', 'cli.mjs');
const run = (args) => spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8', cwd: ROOT });

const fixtureRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-cli-t3-'));
const outsideDir = fs.mkdtempSync(path.join(os.tmpdir(), 'manager-cli-outside-'));
after(() => {
  fs.rmSync(fixtureRoot, { recursive: true, force: true });
  fs.rmSync(outsideDir, { recursive: true, force: true });
});

function write(root, relative, content) {
  const target = path.join(root, relative);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, typeof content === 'string' ? content : `${JSON.stringify(content, null, 2)}\n`);
  return target;
}

write(fixtureRoot, 'config/client-map.json', {
  schema: 'ai-client-map/v1',
  platforms: ['codebuddy'],
  clients: [{ client: 'codebuddy', platform: 'codebuddy', dispatch: 'runnable', status: 'active' }]
});
write(fixtureRoot, 'codebuddy/bridge.json', { schema: 'ai-platform-bridge/v1.1', runner: { enabled: true }, modes: ['workflow'] });
write(fixtureRoot, 'tool/harness-adapters/hosts/codebuddy.json', { schema: 'ai-harness-host/v1', activation: { status: 'unverified' } });
write(fixtureRoot, 'tool/wf-hub-mcp/manifest.json', { schema: 'ai-tool/v1', id: 'wf-hub-mcp', version: '1.0.0' });

const PLAN_JSON = {
  schema: 'ai-t3-orchestration-graph/v1',
  graphId: 'plan-01',
  title: 'CLI 测试图',
  nodes: [
    { id: 'A', goal: '准备', writeScope: ['docs/'] },
    { id: 'B', dependsOn: ['A'], goal: '施工', writeScope: ['src/'] }
  ]
};
write(fixtureRoot, 'docs/plan-01.json', PLAN_JSON);
write(fixtureRoot, 'docs/p-table.md', `# P9 CLI 表

| 阶段 | 目标 | 前置 | 写域 | 退出门 | 端 |
| --- | --- | --- | --- | --- | --- |
| P0 | 准备 | — | docs/ | 就绪 | codebuddy |
| P1 | 施工 | P0 | src/ | 全绿 | codebuddy |
`);
write(outsideDir, 'secret.md', '# secret\n');

function snapshot(dir) {
  const entries = [];
  const visit = (current) => {
    for (const item of fs.readdirSync(current, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(current, item.name);
      const rel = path.relative(dir, full).replaceAll('\\', '/');
      if (item.isDirectory()) { entries.push(`${rel}/`); visit(full); }
      else entries.push(`${rel}:${fs.readFileSync(full, 'utf8')}`);
    }
  };
  visit(dir);
  return entries;
}

test('doctor --json emits the structured multi-end report for the fixture root', () => {
  const before = snapshot(fixtureRoot);
  const r = run(['doctor', '--root', fixtureRoot, '--json']);
  assert.equal(r.status, 0, r.stderr);
  const report = JSON.parse(r.stdout);
  assert.equal(report.schema, 'ai-multi-end-doctor/v1');
  assert.equal(report.fast, true);
  assert.equal(report.summary.totalPlatforms, 1);
  assert.equal(report.summary.totalClients, 1);
  assert.equal(report.clients.length, 1);
  assert.equal(report.clients[0].client, 'codebuddy');
  assert.equal(report.clients[0].platform, 'codebuddy');
  assert.ok(Object.keys(report.clients[0].cells).length === 7);
  assert.ok(report.batchPlan && typeof report.batchPlan === 'object');
  // 夹具不含 projector.py：探针必须诚实失败而不是伪造成功
  assert.equal(report.probe.ok, false);
  assert.equal(typeof report.probe.errorCode, 'string');
  assert.ok(report.probe.errorCode.length > 0);
  assert.deepEqual(snapshot(fixtureRoot), before, 'doctor CLI must be read-only');
});

test('doctor text output summarizes platforms, clients and batch plan', () => {
  const r = run(['doctor', '--root', fixtureRoot]);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /^multi-end doctor · ai-multi-end-doctor\/v1 · fast=true · probe=/);
  assert.match(r.stdout, /platforms 1 · clients 1/);
  assert.match(r.stdout, /batchPlan: ready \d+ · autoFixable \d+ · needsApproval \d+ · manualOnly \d+/);
  assert.match(r.stdout, /codebuddy \(codebuddy\/runnable\/active\) shell=/);
  assert.ok(r.stdout.includes('activationVerified='));
});

test('t3-graph --json parses a workspace-relative JSON graph', () => {
  const before = snapshot(fixtureRoot);
  const r = run(['t3-graph', '--root', fixtureRoot, '--file', 'docs/plan-01.json', '--json']);
  assert.equal(r.status, 0, r.stderr);
  const graph = JSON.parse(r.stdout);
  assert.equal(graph.schema, 'ai-t3-orchestration-graph/v1');
  assert.equal(graph.relativePath, 'docs/plan-01.json');
  assert.equal(graph.format, 'json');
  assert.equal(graph.graphId, 'plan-01');
  assert.equal(graph.title, 'CLI 测试图');
  assert.deepEqual(graph.readyNodes, ['A']);
  assert.deepEqual(graph.topologicalOrder, ['A', 'B']);
  assert.ok(Array.isArray(graph.candidateSources));
  assert.ok(graph.candidateSources.some((source) => source.path === 'docs/p-table.md'));
  assert.deepEqual(snapshot(fixtureRoot), before, 't3-graph CLI must be read-only');
});

test('t3-graph text output prints schema, counts, ready nodes and order', () => {
  const r = run(['t3-graph', '--root', fixtureRoot, '--file', 'docs/p-table.md']);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /^t3-graph · ai-t3-orchestration-graph\/v1 · P9 · /);
  assert.match(r.stdout, /nodes 2 · edges 1 · ready 1 · cycles 0 · conflicts 0 · invalidBindings 0/);
  assert.match(r.stdout, /readyNodes: P0/);
  assert.match(r.stdout, /topologicalOrder: P0 → P1/);
});

test('t3-graph accepts an absolute path inside the root and normalizes it', () => {
  const absoluteInside = path.join(fixtureRoot, 'docs', 'plan-01.json');
  const r = run(['t3-graph', '--root', fixtureRoot, '--file', absoluteInside, '--json']);
  assert.equal(r.status, 0, r.stderr);
  const graph = JSON.parse(r.stdout);
  assert.equal(graph.relativePath, 'docs/plan-01.json');
});

test('t3-graph rejects missing input, escapes and missing files with structured errors', () => {
  const missing = run(['t3-graph', '--root', fixtureRoot, '--json']);
  assert.equal(missing.status, 1);
  assert.match(missing.stderr, /MISSING_INPUT/);

  const escapeRelative = run(['t3-graph', '--root', fixtureRoot, '--file', '../secret.md', '--json']);
  assert.equal(escapeRelative.status, 1);
  assert.match(escapeRelative.stderr, /T3_GRAPH_PATH_ESCAPE/);

  const escapeAbsolute = run(['t3-graph', '--root', fixtureRoot, '--file', path.join(outsideDir, 'secret.md'), '--json']);
  assert.equal(escapeAbsolute.status, 1);
  assert.match(escapeAbsolute.stderr, /T3_GRAPH_PATH_ESCAPE/);

  const notFound = run(['t3-graph', '--root', fixtureRoot, '--file', 'docs/nope.md', '--json']);
  assert.equal(notFound.status, 1);
  assert.match(notFound.stderr, /T3_GRAPH_NOT_FOUND/);

  const badJson = run(['t3-graph', '--root', fixtureRoot, '--file', 'docs/bad.json', '--json']);
  assert.equal(badJson.status, 1);
  assert.match(badJson.stderr, /T3_GRAPH_NOT_FOUND/);
  write(fixtureRoot, 'docs/bad.json', '{not-json');
  const invalidJson = run(['t3-graph', '--root', fixtureRoot, '--file', 'docs/bad.json', '--json']);
  assert.equal(invalidJson.status, 1);
  assert.match(invalidJson.stderr, /T3_GRAPH_JSON_INVALID/);
});

test('usage text lists doctor and t3-graph alongside existing commands', () => {
  const r = run([]);
  assert.equal(r.status, 2);
  assert.match(r.stderr, /node src\/cli\.mjs doctor \[--root <workspace-root>\] \[--json\]/);
  assert.match(r.stderr, /node src\/cli\.mjs t3-graph --file <path> \[--root <workspace-root>\] \[--json\]/);
  assert.match(r.stderr, /node src\/cli\.mjs modules \[--json\]/);
});
