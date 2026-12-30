import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const script = path.join(managerRoot, 'scripts', 'check-governance-drift.mjs');
const versions = ['0.13.1', '0.7.0', '1.5.2', '1.6.0', '1.6.3'];
const platformIds = ['codex', 'dsh', 'workbuddy', 'zcode', 'doubao', 'qoder'];

// P2.1/P2.4 fixture: root documents are described by docs/doc-registry.json; the old named-baseline
// line and AI_ARCHITECTURE_SYSTEM_PROMPT.md / HANDOFF.md no longer exist at the root.
const AGENTS_BODY = [
  '# 启动包 · 架构工作区（模板导出，勿手改）',
  '本文件是唯一启动入口；本会话只是六个客户端之一，不是整仓权威。',
  '## 1 身份与根',
  '- 六个运行平台目录：`codex` `dsh` `workbuddy` `zcode` `doubao` `qoder`——相互隔离。',
  '## 2 真相在哪',
  '- 文档索引单一源 `docs/doc-registry.json`。',
  '## 3 怎么跑',
  '- 入口：`/wf`、`/wfa`、`/wfat`。',
  ''
].join('\n');
const DERIVE_REGISTRY_SUMMARY = [
  '<!-- derive:registry-summary:start -->',
  '| 管理表 | 机器派生读数（单源：`registry.json` / `client-map.json` / `package.json`） |',
  '| --- | --- |',
  '| `tool/registry.json` | 工作流 0（可调用 0） · 技能 1（active 1；`tool/skills/` 未登记一级目录 0） · 能力包 0 · 契约 0 · 治理工具 0 · 工具 0 |',
  '| `agent/registry.json` | 独立专家 0 |',
  '| `software/registry.json` | 软件配方 0 |',
  '| `tool/team-group/registry.json` | 团队 0（内嵌专家引用 0，按 id 去重 0） |',
  '| `config/client-map.json` | 运行平台 6 · 客户端 9 |',
  '| `architecture-manager/package.json` | 现行管理台为 0.8.14 |',
  '<!-- derive:registry-summary:end -->'
].join('\n');
const DERIVE_CLIENT_MATRIX = [
  '<!-- derive:client-matrix:start -->',
  '| 客户端 (`client`) | 显示名 | 所属平台 (`platform`) | 派发 (`dispatch`) | 状态 (`status`) |',
  '| --- | --- | --- | --- | --- |',
  '| `workbuddy` | workbuddy | `workbuddy` | `runnable` | `active` |',
  '| `codebuddy` | codebuddy | `workbuddy` | `delegated` | `active` |',
  '| `doubao` | doubao | `doubao` | `cli` | `active` |',
  '| `trae` | trae | `doubao` | `delegated` | `active` |',
  '| `qoder` | qoder | `qoder` | `runnable` | `active` |',
  '| `qoder-cn` | qoder-cn | `qoder` | `delegated` | `active` |',
  '| `codex` | codex | `codex` | `runnable` | `active` |',
  '| `zcode` | zcode | `zcode` | `runnable` | `active` |',
  '| `dsh` | dsh | `dsh` | `runnable` | `unverified` |',
  '<!-- derive:client-matrix:end -->'
].join('\n');
const README_BODY = [
  '# README',
  '',
  '- **根级一级目录（已登记，23 个）**：六个运行平台目录 + `config`（`config/client-map.json` 与治理清单）+ `trae`、`codebuddy`（只作目录登记，见 `docs/doc-registry.json` 的 `dir-trae` / `dir-codebuddy` / `dir-config` 条目）。',
  '',
  DERIVE_REGISTRY_SUMMARY,
  '',
  DERIVE_CLIENT_MATRIX,
  ''
].join('\n');
const CLIENT_MAP_BODY = JSON.stringify({
  schema: 'ai-client-map/v1',
  platforms: ['codex', 'dsh', 'workbuddy', 'zcode', 'qoder', 'doubao'],
  clients: [
    { client: 'workbuddy', platform: 'workbuddy', dispatch: 'runnable', status: 'active' },
    { client: 'codebuddy', platform: 'workbuddy', dispatch: 'delegated', status: 'active' },
    { client: 'doubao', platform: 'doubao', dispatch: 'cli', status: 'active' },
    { client: 'trae', platform: 'doubao', dispatch: 'delegated', status: 'active' },
    { client: 'qoder', platform: 'qoder', dispatch: 'runnable', status: 'active' },
    { client: 'qoder-cn', platform: 'qoder', dispatch: 'delegated', status: 'active' },
    { client: 'codex', platform: 'codex', dispatch: 'runnable', status: 'active' },
    { client: 'zcode', platform: 'zcode', dispatch: 'runnable', status: 'active' },
    { client: 'dsh', platform: 'dsh', dispatch: 'runnable', status: 'unverified' }
  ]
}, null, 2);
const ARCHIVE_ZIP = 'inbox/archive/fixture/fixture.zip';

function makeWorkspace(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'governance-drift-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const put = (rel, content) => {
    const abs = path.join(root, rel);
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, content);
  };
  put('AGENTS.md', AGENTS_BODY);
  put('README.md', README_BODY);
  put('config/client-map.json', CLIENT_MAP_BODY);
  put('config/README.md', '# config 治理清单\n\n`config/client-map.json` 是唯一机器可读映射源。\n');
  put(ARCHIVE_ZIP, 'PK\u0003\u0004fixture archive bytes\n');
  const sha = rel => createHash('sha256').update(fs.readFileSync(path.join(root, rel))).digest('hex');
  const entryOf = (id, rel, extra = {}) => ({
    id, path: rel, title: id, oneLine: 'fixture', status: 'current', role: 'manual',
    sha256: sha(rel), bytes: fs.statSync(path.join(root, rel)).size, ...extra
  });
  put('docs/doc-registry.json', JSON.stringify({
    schema: 'ai-doc-registry/v1',
    entries: [
      entryOf('agents-launch-pack', 'AGENTS.md', { role: 'startup' }),
      entryOf('client-map', 'config/client-map.json', { role: 'spec' }),
      entryOf('readme-human-manual', 'README.md'),
      // kind:directory rows carry null sha/bytes and are not hashed.
      { id: 'dir-config', kind: 'directory', path: 'config/', title: 'config/', oneLine: 'fixture', status: 'current', role: 'manual', sha256: null, bytes: null },
      { id: 'dir-trae', kind: 'directory', path: 'trae/', title: 'trae/', oneLine: 'fixture', status: 'current', role: 'manual', sha256: null, bytes: null },
      // Archived rows keep the original file's sha/bytes inside the zip; only the zip is checked.
      { id: 'archive-handoff', path: ARCHIVE_ZIP, title: 'archived HANDOFF.md', oneLine: 'fixture', status: 'history', role: 'history', sha256: '0'.repeat(64), bytes: 1, archivePath: `${ARCHIVE_ZIP}#HANDOFF.md` }
    ]
  }, null, 2));
  put('versions/anchor.json', JSON.stringify({
    schema: 'ai-architecture-anchor/v1',
    engine: { version: versions[0] }, checker: { version: versions[1] },
    judge: { version: versions[2] }, contracts: { version: versions[3] },
    conformance: { version: versions[4] }
  }, null, 2));
  put('versions/平台接入清单.md', '### 8.33 现行状态\n\n共享 current：' + versions.join(' / ') + '\n');
  put('architecture-manager/package.json', JSON.stringify({ name: 'architecture-manager', version: '0.8.14' }));
  put('architecture-manager/docs/发布门禁.md', '当前口径 456 例 / skip 2。\n');
  put('docs-site/README.md', '现行管理台为 0.8.14，六平台目录。\n');
  for (const id of platformIds) put(`${id}/bridge.json`, JSON.stringify({ platform: id }));
  // S3 P3: the delegate-pointer section reads this file; the clients themselves carry no bridge.json,
  // so they must not change the platform count.
  put('versions/delegate-pointers.json', JSON.stringify({
    schema: 'ai-delegate-pointers/v1',
    pointers: [
      { client: 'trae', clientPath: 'trae/', delegatesTo: 'doubao' },
      { client: 'codebuddy', clientPath: 'codebuddy/', delegatesTo: 'workbuddy' }
    ]
  }, null, 2));
  for (const id of ['trae', 'codebuddy']) fs.mkdirSync(path.join(root, id), { recursive: true });
  // PE.1a derive:facts fixture — minimal registries and literal derive blocks matching derive-docs.mjs.
  put('tool/registry.json', JSON.stringify({
    schema: 'ai-tool-registry/v2',
    workflows: [],
    skills: [{ id: 'demo-skill', state: 'active', path: 'tool/skills/demo-skill' }],
    packs: [], contracts: [], governance: [], tools: []
  }, null, 2));
  fs.mkdirSync(path.join(root, 'tool', 'skills', 'demo-skill'), { recursive: true });
  put('agent/registry.json', JSON.stringify({ schema: 'ai-agent-registry/v2', agents: [] }, null, 2));
  put('software/registry.json', JSON.stringify({ schema: 'ai-software-registry/v1', software: [] }, null, 2));
  put('tool/team-group/registry.json', JSON.stringify({ schema: 'ai-team-group-registry/v1', teams: [] }, null, 2));
  put('tool/README.md', `# tool\n\n${DERIVE_REGISTRY_SUMMARY}\n`);
  put('agent/README.md', `# agent\n\n${DERIVE_REGISTRY_SUMMARY}\n`);
  put('software/README.md', `# software\n\n${DERIVE_REGISTRY_SUMMARY}\n`);
  put('docs/接入工具更新规范.md', `# 接入工具更新规范\n\n${DERIVE_REGISTRY_SUMMARY}\n`);
  put('docs/环境环-使用与更新手册.md', `# 环境环-使用与更新手册\n\n${DERIVE_CLIENT_MATRIX}\n`);
  return root;
}

const run = (root, extra = []) => new Promise((resolve, reject) => {
  const child = spawn(process.execPath, [script, '--root', root, ...extra], { cwd: managerRoot, windowsHide: true });
  let stdout = '';
  let stderr = '';
  child.stdout.on('data', chunk => { stdout += chunk; });
  child.stderr.on('data', chunk => { stderr += chunk; });
  child.on('error', reject);
  child.on('close', code => resolve({ code, stdout, stderr }));
});

const report = result => JSON.parse(result.stdout);

// Re-stamp one registry row after an edit so a test can isolate a single failing check.
function refreshRegistryEntry(root, id, rel) {
  const file = path.join(root, 'docs', 'doc-registry.json');
  const registry = JSON.parse(fs.readFileSync(file, 'utf8'));
  const entry = registry.entries.find((e) => e.id === id);
  const abs = path.join(root, rel);
  entry.sha256 = createHash('sha256').update(fs.readFileSync(abs)).digest('hex');
  entry.bytes = fs.statSync(abs).size;
  fs.writeFileSync(file, JSON.stringify(registry, null, 2));
}
const refreshAgents = root => refreshRegistryEntry(root, 'agents-launch-pack', 'AGENTS.md');
const refreshReadme = root => refreshRegistryEntry(root, 'readme-human-manual', 'README.md');

test('consistent governance texts pass in fail mode', async t => {
  const result = await run(makeWorkspace(t));
  assert.equal(result.code, 0, result.stderr);
  const data = report(result);
  assert.equal(data.mode, 'fail');
  assert.equal(data.ok, true);
  assert.deepEqual(data.failed, []);
});

test('a stale doc-registry hash for AGENTS.md is caught as FAIL', async t => {
  const root = makeWorkspace(t);
  fs.writeFileSync(path.join(root, 'AGENTS.md'), AGENTS_BODY + '- 未登记的新行。\n');
  const result = await run(root);
  assert.equal(result.code, 1);
  const data = report(result);
  assert.equal(data.ok, false);
  assert.ok(data.failed.includes('doc-registry:agents-launch-pack'));
  assert.ok(data.failed.includes('launch-pack:agents'));
  assert.match(result.stderr, /GOVERNANCE_DRIFT: 2 check\(s\) failed/);
});

test('a malformed doc registry fails closed', async t => {
  const root = makeWorkspace(t);
  fs.writeFileSync(path.join(root, 'docs/doc-registry.json'), '{ not json');
  let data = report(await run(root));
  assert.ok(data.failed.includes('doc-registry:parse'));

  fs.writeFileSync(path.join(root, 'docs/doc-registry.json'), JSON.stringify({ schema: 'ai-doc-registry/v2', entries: [] }));
  data = report(await run(root));
  assert.ok(data.failed.includes('doc-registry:parse'));
});

test('archived registry rows are checked by zip presence only, never re-hashed', async t => {
  const root = makeWorkspace(t);
  // The fixture archive row declares sha256 of zeros and bytes=1 for the original file; it must not
  // be red while the zip is on disk.
  const zipSha = createHash('sha256').update(fs.readFileSync(path.join(root, ARCHIVE_ZIP))).digest('hex');
  const zipBytes = fs.statSync(path.join(root, ARCHIVE_ZIP)).size;
  assert.deepEqual(report(await run(root)).failed, []);

  // Declaring archiveSha256/archiveBytes enables zip-byte verification while keeping member sha256/bytes intact.
  const regPath = path.join(root, 'docs', 'doc-registry.json');
  const reg = JSON.parse(fs.readFileSync(regPath, 'utf8'));
  const arch = reg.entries.find((e) => e.id === 'archive-handoff');
  arch.archiveSha256 = zipSha;
  arch.archiveBytes = zipBytes;
  fs.writeFileSync(regPath, JSON.stringify(reg, null, 2));
  assert.deepEqual(report(await run(root)).failed, []);

  arch.archiveSha256 = 'f'.repeat(64);
  fs.writeFileSync(regPath, JSON.stringify(reg, null, 2));
  let bad = report(await run(root));
  assert.deepEqual(bad.failed, ['doc-registry:archive-handoff:archive']);
  arch.archiveSha256 = zipSha;
  fs.writeFileSync(regPath, JSON.stringify(reg, null, 2));

  fs.rmSync(path.join(root, ARCHIVE_ZIP));
  const result = await run(root);
  assert.equal(result.code, 1);
  assert.deepEqual(report(result).failed, ['doc-registry:archive-handoff:archive']);
  assert.match(result.stderr, /GOVERNANCE_DRIFT: 1 check\(s\) failed/);
});

test('the launch pack must stay registered, name six platforms and not revive BP as current', async t => {
  const root = makeWorkspace(t);
  const agentsPath = path.join(root, 'AGENTS.md');

  fs.writeFileSync(agentsPath, AGENTS_BODY.replace('`doubao` ', ''));
  refreshAgents(root);
  let data = report(await run(root));
  assert.deepEqual(data.failed, ['launch-pack:agents']);

  fs.writeFileSync(agentsPath, AGENTS_BODY.replace('## 2 真相在哪', '## 2 真相在哪\n- 现行约束以 BP-1~BP-7 为准。'));
  refreshAgents(root);
  data = report(await run(root));
  assert.deepEqual(data.failed, ['launch-pack:agents']);

  fs.writeFileSync(agentsPath, AGENTS_BODY.replace('## 2 真相在哪', '## 2 真相在哪\n- BP-1~BP-7 已退役，仅历史参考。'));
  refreshAgents(root);
  data = report(await run(root));
  assert.deepEqual(data.failed, []);
});

test('README must keep the 23 registered top-level directories', async t => {
  const root = makeWorkspace(t);
  const readmePath = path.join(root, 'README.md');
  fs.writeFileSync(readmePath, `# README\n\n- **根级一级目录**：清单见后文。\n\n${DERIVE_REGISTRY_SUMMARY}\n\n${DERIVE_CLIENT_MATRIX}\n`);
  refreshReadme(root);
  let data = report(await run(root));
  assert.deepEqual(data.failed, ['readme:23']);

  fs.rmSync(readmePath);
  data = report(await run(root));
  assert.ok(data.failed.includes('doc-registry:readme-human-manual'));
  assert.ok(data.failed.includes('readme:23'));
});

test('client-map schema violations fail closed and missing map is caught', async t => {
  const root = makeWorkspace(t);
  const mapPath = path.join(root, 'config', 'client-map.json');
  const map = JSON.parse(CLIENT_MAP_BODY);
  map.clients[1].platform = 'workbuddy';
  map.clients[1].dispatch = 'runnable';
  fs.writeFileSync(mapPath, JSON.stringify(map, null, 2));
  let data = report(await run(root));
  assert.ok(data.failed.includes('client-map:schema'));
  // The registered digest is also stale once the file changes.
  assert.ok(data.failed.includes('client-map:registered') === false);
  assert.ok(data.failed.includes('doc-registry:client-map'));

  fs.rmSync(mapPath);
  data = report(await run(root));
  assert.ok(data.failed.includes('client-map:schema'));
});

test('delegate-pointers must agree with the single client-map source', async t => {
  const root = makeWorkspace(t);
  fs.writeFileSync(path.join(root, 'versions', 'delegate-pointers.json'),
    JSON.stringify({
      schema: 'ai-delegate-pointers/v1',
      pointers: [{ client: 'trae', clientPath: 'trae/', delegatesTo: 'qoder' }]
    }, null, 2));
  const data = report(await run(root));
  assert.ok(data.failed.includes('delegate-pointers:trae:client-map'));
});

test('--warn reports drift without failing', async t => {
  const root = makeWorkspace(t);
  fs.writeFileSync(path.join(root, 'docs-site/README.md'), '现行管理台为 0.7.0。\n');
  const result = await run(root, ['--warn']);
  assert.equal(result.code, 0);
  const data = report(result);
  assert.equal(data.mode, 'warn');
  assert.equal(data.ok, false);
  assert.ok(data.failed.includes('manager:version'));
});

test('a qoder-cn client directory without bridge.json does not increase the platform count', async t => {
  const root = makeWorkspace(t);
  fs.mkdirSync(path.join(root, 'qoder-cn'), { recursive: true });
  const result = await run(root);
  assert.equal(result.code, 0, result.stderr);
  assert.equal(report(result).ok, true);
});

test('a missing platform is caught as FAIL', async t => {
  const root = makeWorkspace(t);
  fs.rmSync(path.join(root, 'qoder'), { recursive: true, force: true });
  const result = await run(root);
  assert.equal(result.code, 1);
  assert.equal(report(result).ok, false);
  assert.ok(report(result).failed.includes('platforms:count'));
});

test('delegate pointers must be non-empty, unique, directory-backed and never self-referential', async t => {
  const root = makeWorkspace(t);
  const pointers = value => fs.writeFileSync(
    path.join(root, 'versions', 'delegate-pointers.json'),
    JSON.stringify({ schema: 'ai-delegate-pointers/v1', pointers: value }, null, 2)
  );

  pointers([]);
  let data = report(await run(root));
  assert.ok(data.failed.includes('delegate-pointers:present'));

  pointers([
    { client: 'trae', clientPath: 'trae/', delegatesTo: 'doubao' },
    { client: 'trae', clientPath: 'trae/', delegatesTo: 'doubao' }
  ]);
  data = report(await run(root));
  assert.ok(data.failed.includes('delegate-pointers:unique'));

  fs.writeFileSync(path.join(root, 'trae', 'not-a-dir'), 'x');
  pointers([{ client: 'trae', clientPath: 'trae/not-a-dir', delegatesTo: 'doubao' }]);
  data = report(await run(root));
  assert.ok(data.failed.includes('delegate-pointers:trae:client-dir'));

  pointers([{ client: 'doubao', clientPath: 'doubao/', delegatesTo: 'doubao' }]);
  data = report(await run(root));
  assert.ok(data.failed.includes('delegate-pointers:doubao:not-a-platform'));
  assert.ok(data.failed.includes('delegate-pointers:doubao:target'));
});

test('derive block drift and missing facts source fail closed', async t => {
  const root = makeWorkspace(t);
  const okResult = await run(root);
  assert.equal(okResult.code, 0, okResult.stderr);
  assert.deepEqual(report(okResult).failed, []);

  const toolReadme = path.join(root, 'tool', 'README.md');
  const original = fs.readFileSync(toolReadme, 'utf8');
  fs.writeFileSync(toolReadme, original.replace('独立专家 0', '独立专家 99'));
  const driftResult = await run(root);
  assert.equal(driftResult.code, 1);
  assert.deepEqual(report(driftResult).failed, ['derive:tool/README.md']);

  fs.writeFileSync(toolReadme, original);
  fs.rmSync(path.join(root, 'tool', 'team-group', 'registry.json'));
  const factsResult = await run(root);
  assert.equal(factsResult.code, 1);
  assert.ok(report(factsResult).failed.includes('derive:facts'));
});
