#!/usr/bin/env node
// Self-test: offline functionality, real MCP stdio handshake, and (--online) live network sources.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

import * as X from '../lib/xmind.mjs';
import * as M from '../lib/model.mjs';
import * as C from '../lib/convert.mjs';
import * as O from '../lib/online.mjs';
import * as L from '../lib/local.mjs';
import { XError } from '../lib/util.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.dirname(HERE);
const ONLINE = process.argv.includes('--online');
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'xmind-mcp-test-'));
let passed = 0, failed = 0;
const cases = [];
async function test(name, fn) {
  const t0 = Date.now();
  try { await fn(); passed++; cases.push({ name, ok: true, ms: Date.now() - t0 }); console.log(`  PASS  ${name} (${Date.now() - t0}ms)`); }
  catch (e) { failed++; cases.push({ name, ok: false, ms: Date.now() - t0, error: `${e.code || ''} ${e.message}` }); console.log(`  FAIL  ${name}: ${e.message}`); }
}
const textOf = (r) => r?.content?.[0]?.text || '';
const jsonOf = (r) => JSON.parse(textOf(r));

console.log(`\n=== xmind-mcp selftest (offline + ${ONLINE ? 'ONLINE' : 'no-network'}) ===\ntmp=${TMP}\n`);

// ---------------------------------------------------------------- offline
console.log('[1] package / format kernel');
const SAMPLE_MD = `# 项目规划
## 目标
- 交付 MVP
- 用户增长
## 里程碑
- M1 需求
  - 调研
  - 评审
> 需要两周
- M2 开发
## 风险
- 进度
`;

await test('markdown import builds a tree with notes', async () => {
  const sheets = C.parseMarkdown(SAMPLE_MD);
  assert.equal(sheets.length, 1);
  assert.equal(sheets[0].rootTopic.title, '项目规划');
  const stats = M.stats(sheets[0]);
  assert.ok(stats.topics >= 10, `topics=${stats.topics}`);
  assert.ok(stats.notes >= 1, `notes=${stats.notes}`);
});

await test('write "both" package exposes content.json AND content.xml', async () => {
  const sheets = C.parseMarkdown(SAMPLE_MD);
  const buf = X.writeXmind({ sheets }, { format: 'both' });
  const entries = X.listEntries(buf).map(e => e.name);
  assert.ok(entries.includes('content.json'));
  assert.ok(entries.includes('content.xml'));
  assert.ok(entries.includes('META-INF/manifest.xml'));
  assert.ok(entries.includes('metadata.json'));
  const back = X.readXmind(buf);
  assert.equal(back.meta.format, 'json');
  assert.equal(back.model.sheets[0].rootTopic.title, '项目规划');
});

await test('XMind 8 XML is well-formed and re-parses to the same tree', async () => {
  const sheets = C.parseMarkdown(SAMPLE_MD);
  const xml = X.toContentXml({ sheets });
  const parsed = X.parseContentXml(xml);
  assert.equal(parsed[0].rootTopic.title, '项目规划');
  assert.equal(M.stats(parsed[0]).topics, M.stats(sheets[0]).topics);
  const buf8 = X.writeXmind({ sheets }, { format: 'xmind8' });
  const back = X.readXmind(buf8);
  assert.equal(back.meta.format, 'xml');
  assert.equal(back.model.sheets[0].rootTopic.title, '项目规划');
});

await test('modern-only package still opens as ZIP with content.json', async () => {
  const buf = X.writeXmind({ sheets: C.parseMarkdown(SAMPLE_MD) }, { format: 'modern' });
  const back = X.readXmind(buf);
  assert.equal(back.model.sheets[0].rootTopic.title, '项目规划');
});

await test('round-trip preserves notes / labels / markers / href', async () => {
  const sheets = C.parseMarkdown('# 根\n- A\n- B');
  M.setNotes(sheets[0].rootTopic, '这是备注\n第二行');
  const a = M.childrenOf(sheets[0].rootTopic, 'attached')[0];
  a.labels = ['重要', 'Q4']; a.markers = [{ markerId: 'priority-1' }, { markerId: 'flag-red' }]; a.href = 'https://example.com';
  const buf = X.writeXmind({ sheets }, { format: 'both' });
  const back = X.readXmind(buf).model.sheets[0];
  assert.equal(M.getNotes(back.rootTopic), '这是备注\n第二行');
  assert.deepEqual(M.getLabels(M.childrenOf(back.rootTopic, 'attached')[0]), ['重要', 'Q4']);
  assert.deepEqual(M.getMarkers(M.childrenOf(back.rootTopic, 'attached')[0]), ['priority-1', 'flag-red']);
  assert.equal(M.getHref(M.childrenOf(back.rootTopic, 'attached')[0]), 'https://example.com');
});

await test('validateXmind reports duplicate ids and dangling relationships', async () => {
  const sheets = C.parseMarkdown('# 根\n- A\n- B');
  const kids = M.childrenOf(sheets[0].rootTopic, 'attached');
  kids[1].id = kids[0].id;
  sheets[0].relationships = [{ id: 'r1', end1Id: kids[0].id, end2Id: 'does-not-exist' }];
  const v = X.validateXmind(X.writeXmind({ sheets }));
  assert.equal(v.valid, false);
  assert.ok(v.issues.some(i => i.code === 'DUPLICATE_ID'));
  assert.ok(v.issues.some(i => i.code === 'DANGLING_RELATIONSHIP'));
});

console.log('\n[2] model operations');
await test('add / update / find / move / copy / delete', async () => {
  const s = M.emptySheet('T', '中心');
  M.addChild(s, '', ['A', 'B', { title: 'C', children: ['C1', 'C2'] }]);
  assert.equal(M.stats(s).topics, 6);
  const hit = M.findTopic(s, '@2');
  assert.equal(hit.topic.title, 'C');
  M.updateTopic(s, `#${hit.topic.id}`, { title: 'C-renamed', notes: 'n', labels: ['L'] });
  assert.equal(M.getNotes(hit.topic), 'n');
  M.moveTopic(s, '@0', '@2');
  M.copyTopic(s, 'A', '');
  M.deleteTopic(s, 'C-renamed');
  assert.ok(M.stats(s).topics > 0);
  assert.equal(M.search(s, 'C1').length, 0); // C subtree deleted
});
await test('search / stats / diff / merge / batch-shaped ops', async () => {
  const a = C.parseMarkdown('# 根\n- A\n- B')[0];
  const b = M.clone(a);
  M.updateTopic(b, 'B', { title: 'B2' });
  M.addChild(b, '', 'C');
  const d = M.diff(a, b);
  assert.equal(d.summary.added, 1);
  assert.equal(d.summary.changed, 1);
  const merged = M.merge(a, b, { strategy: 'byTitle' });
  assert.equal(merged.appended, 2); // "B2" and "C" are new titles
  assert.equal(merged.skipped, 1); // "A" already exists
  assert.equal(M.stats(a).topics, 5);
});
await test('relationships / boundaries / summaries', async () => {
  const s = C.parseMarkdown('# 根\n- A\n- B\n- C')[0];
  const r = M.addRelationship(s, 'A', 'C', '关联');
  M.addBoundary(s, 'A', 'B', '范围');
  M.addSummary(s, '', 'A', 'C', '小结');
  assert.equal(s.relationships.length, 1);
  assert.equal(s.boundaries.length, 1);
  M.removeRelation(s, r.id);
  assert.equal(s.relationships.length, 0);
});

console.log('\n[3] import / export matrix');
for (const f of ['markdown', 'outline', 'opml', 'freemind', 'csv', 'json']) {
  await test(`import ${f}`, async () => {
    const src = {
      markdown: SAMPLE_MD, outline: '根\n  分支A\n    子\n  分支B',
      opml: '<?xml version="1.0"?><opml version="2.0"><head><title>T</title></head><body><outline text="根"><outline text="A"/><outline text="B"/></outline></body></opml>',
      freemind: '<map version="1.0.1"><node TEXT="根"><node TEXT="A"/><node TEXT="B"/></node></map>',
      csv: 'depth,title,notes\n0,根,\n1,A,\n2,A1,note\n1,B,',
      json: JSON.stringify({ title: '根', children: ['A', { title: 'B', children: ['B1'] }] }),
    }[f];
    const sheets = C.importAsSheets(src, f);
    assert.ok(sheets[0].rootTopic.title, `${f} produced no root title`);
    assert.ok(M.stats(sheets[0]).topics >= 2, `${f} produced too few topics`);
  });
}
for (const f of C.EXPORT_FORMATS) {
  await test(`export ${f}`, async () => {
    const r = C.exportModel({ sheets: C.parseMarkdown(SAMPLE_MD) }, f);
    assert.ok(r.text.length > 20, `${f} output too short`);
    if (f === 'opml' || f === 'freemind' || f === 'svg' || f === 'html') assert.match(r.text, /<(opml|map|svg|html|!DOCTYPE)/i);
  });
}
await test('HTML page -> outline', async () => {
  const sheets = C.parseHtmlOutline('<html><head><title>测试页</title></head><body><h1>第一章</h1><h2>小节</h2><ul><li>要点一</li><li>要点二</li></ul></body></html>');
  assert.ok(M.stats(sheets[0]).topics >= 4);
});

console.log('\n[4] local XMind integration');
await test('locateXmind finds the installed XMind 8', async () => {
  const info = L.locateXmind();
  assert.equal(info.found, true, 'XMind.exe not found');
  assert.equal(info.legacyFormatPreferred, true, 'expected the Eclipse-based XMind 8 layout');
  console.log(`        exe=${info.exe}`);
  console.log(`        generation=${info.guessedGeneration}`);
});
await test('scanLocal finds generated .xmind files', async () => {
  const p = path.join(TMP, 'scan.xmind');
  fs.writeFileSync(p, X.writeXmind({ sheets: C.parseMarkdown('# 扫描测试\n- 节点') }));
  const r = L.scanLocal(TMP, { summarize: true });
  assert.ok(r.count >= 1);
  assert.ok(r.files[0].sheets?.length >= 1);
});

console.log('\n[5] real MCP stdio handshake');
let client = null;
await test('client.connect + tools/list + tools/call round trip', async () => {
  const env = {};
  for (const [k, v] of Object.entries(process.env)) if (!/^(CODEBUDDY_|SERVER__|CLAUDE_|WB_)/.test(k)) env[k] = v;
  env.XMIND_WORKDIR = TMP;
  const transport = new StdioClientTransport({ command: process.execPath, args: [path.join(ROOT, 'server.mjs')], env, stderr: 'pipe' });
  transport.stderr?.on('data', d => process.stderr.write(`  [server] ${String(d).trim()}\n`));
  client = new Client({ name: 'xmind-mcp-selftest', version: '1.0.0' });
  await client.connect(transport);
  const list = await client.listTools();
  assert.ok(list.tools.length >= 40, `only ${list.tools.length} tools`);
  console.log(`        tools/list -> ${list.tools.length} tools`);
  const outFile = path.join(TMP, 'mcp-created.xmind');
  const cr = jsonOf(await client.callTool({ name: 'xmind_create', arguments: { path: outFile, content: SAMPLE_MD, contentFormat: 'markdown' } }));
  assert.equal(cr.ok, true, JSON.stringify(cr).slice(0, 300));
  assert.ok(fs.existsSync(outFile));
  const docId = cr.doc.docId;
  const op = jsonOf(await client.callTool({ name: 'xmind_open', arguments: { path: outFile, view: 'stats' } }));
  assert.equal(op.ok, true);
  const add = jsonOf(await client.callTool({ name: 'xmind_add_topic', arguments: { docId: op.doc.docId, parent: '', topic: '追加分支' } }));
  assert.equal(add.ok, true);
  const sv = jsonOf(await client.callTool({ name: 'xmind_save', arguments: { docId: op.doc.docId } }));
  assert.equal(sv.ok, true, JSON.stringify(sv).slice(0, 300));
  const val = jsonOf(await client.callTool({ name: 'xmind_validate', arguments: { path: outFile } }));
  assert.equal(val.result.valid, true, JSON.stringify(val).slice(0, 400));
  const exp = jsonOf(await client.callTool({ name: 'xmind_export', arguments: { path: outFile, to: 'markdown' } }));
  assert.match(exp.result.text, /追加分支/);
  const resources = await client.listResources();
  assert.ok(resources.resources.length >= 2);
  const prompts = await client.listPrompts();
  assert.equal(prompts.prompts.length, 3);
  console.log(`        create/open/add/save/validate/export OK, resources=${resources.resources.length}, prompts=${prompts.prompts.length}`);
});
await test('client.close', async () => { if (client) await client.close(); });

// ---------------------------------------------------------------- online
if (ONLINE) {
  console.log('\n[6] live online sources');
  await test('gallery_search(api) returns real public maps', async () => {
    const r = await O.gallerySearch({ query: 'python', lang: 'zh', limit: 5, maxPages: 4 });
    assert.ok(r.items.length >= 1, JSON.stringify(r.errors));
    assert.ok(r.items[0].id && r.items[0].title);
    console.log(`        first="${r.items[0].title}" id=${r.items[0].id} views=${r.items[0].views} src=${r.source}`);
  });
  await test('gallery_search falls back across languages when lang=all', async () => {
    const r = await O.gallerySearch({ query: 'python', limit: 5, maxPages: 3 });
    assert.ok(r.items.length >= 1, JSON.stringify(r.errors));
    assert.ok(r.items.some(x => /python/i.test(x.title)));
    console.log(`        matched=${r.matched} scanned=${r.totalScanned} first="${r.items[0].title}"`);
  });
  await test('templates_search loads the full public catalogue', async () => {
    const r = await O.templatesSearch({ query: 'python', limit: 5 });
    assert.ok(r.items.length >= 1, JSON.stringify(r.errors));
    assert.ok(r.catalogueSize > 1000, `catalogueSize=${r.catalogueSize}`);
    console.log(`        catalogue=${r.catalogueSize} matched=${r.matched} categories=${r.availableCategories.length} first=${r.items[0]?.slug}`);
  });
  await test('github_search returns real repositories (rate-limit aware)', async () => {
    try {
      const r = await O.githubSearch({ query: 'mindmap', limit: 3 });
      assert.ok(r.items.length >= 1);
      console.log(`        totalCount=${r.totalCount} first=${r.items[0]?.fullName}${r.cached ? ' (cached)' : ''}`);
    } catch (e) {
      if (e.code !== 'GITHUB_RATE_LIMIT') throw e;
      console.log('        SKIP: anonymous GitHub search hit its 10/min limit; set GITHUB_TOKEN to raise it');
    }
  });
  await test('web_search falls back across engines', async () => {
    const r = await O.webSearch({ query: 'xmind 思维导图 模板', limit: 3 });
    assert.ok(r.items.length >= 1, JSON.stringify(r.tried));
    console.log(`        engine=${r.engine} first="${r.items[0].title.slice(0, 50)}" tried=${r.tried.length}`);
  });
  await test('fetch_url on a public HTML page produces an outline', async () => {
    const r = await O.fetchUrl({ url: 'https://templates.xmind.com/' });
    assert.equal(r.kind, 'html');
    assert.ok(r.outline?.length > 20);
    console.log(`        kind=${r.kind} title="${(r.title || '').slice(0, 50)}" outline=${r.outline.length} chars links=${r.links?.length}`);
  });
  await test('gallery_detail uses the single-item API', async () => {
    const d = await O.galleryDetail('KgzGXC');
    assert.ok(d.record?.id);
    assert.equal(d.record.title, 'python');
    console.log(`        record="${d.record.title}" author=${d.record.author} preview=${!!d.record.previewUrl}`);
  });
  await test('gallery_download fails honestly when XMind blocks original files', async () => {
    try {
      const r = await O.galleryDownload('KgzGXC', { outline: true });
      assert.ok(r.bytes > 100 && r.outline); // valid again if XMind reopens direct downloads
      console.log(`        direct download works again: ${r.bytes} bytes`);
    } catch (e) {
      assert.equal(e.code, 'GALLERY_ORIGINAL_FILE_UNAVAILABLE');
      assert.ok(e.details.alternatives.length >= 3);
      console.log(`        blocked as expected; ${e.details.alternatives.length} alternatives returned`);
    }
  });
  await test('GitHub public .xmind downloads and parses into a real outline', async () => {
    // A genuine public .xmind found via githubSearch(deep=true) on bit4woo/code2sec.com
    const target = 'https://raw.githubusercontent.com/bit4woo/code2sec.com/master/xmind/CSP.xmind';
    const parsed = await O.fetchUrl({ url: target });
    assert.equal(parsed.via, 'github-contents-api');
    assert.equal(parsed.kind, 'xmind');
    assert.ok(parsed.bytes > 1000);
    assert.ok(parsed.outline?.length > 10, JSON.stringify(parsed).slice(0, 300));
    console.log(`        bytes=${parsed.bytes} format=${parsed.format} sheets=${parsed.sheets?.length}`);
    console.log(`        outline: ${String(parsed.outline).split('\n').slice(0, 4).join(' | ')}`);
  });
  await test('search_all aggregates sources', async () => {
    const r = await O.searchAll({ query: 'python', limit: 3 });
    assert.ok(Object.keys(r.sources).length >= 2, JSON.stringify(r.errors));
    console.log(`        sources=${Object.keys(r.sources).join(',')} errors=${r.errors.length}`);
  });
}

// ---------------------------------------------------------------- report
console.log(`\n=== RESULT: ${passed} passed, ${failed} failed ===`);
console.log(`workdir=${TMP}`);
fs.writeFileSync(path.join(TMP, 'selftest-report.json'), JSON.stringify({ passed, failed, online: ONLINE, cases }, null, 2));
if (failed) process.exitCode = 1;
