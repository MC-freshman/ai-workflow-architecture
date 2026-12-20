#!/usr/bin/env node
// xmind-mcp 1.0.0 — full-featured MCP server for XMind mind maps.
// Transport: stdio (JSON-RPC 2.0). stdout is reserved for the protocol; logs go to stderr.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import {
  ListToolsRequestSchema, CallToolRequestSchema,
  ListResourcesRequestSchema, ReadResourceRequestSchema, ListResourceTemplatesRequestSchema,
  ListPromptsRequestSchema, GetPromptRequestSchema,
} from '@modelcontextprotocol/sdk/types.js';

import { VERSION, log, XError, fail, need, ok, bad, sha256, shortId, normalizePath, assertReadable, atomicWrite, clamp } from './lib/util.mjs';
import * as M from './lib/model.mjs';
import * as X from './lib/xmind.mjs';
import * as C from './lib/convert.mjs';
import * as O from './lib/online.mjs';
import * as L from './lib/local.mjs';

const WORKDIR = normalizePath(process.env.XMIND_WORKDIR || path.join(os.homedir(), 'Documents', 'xmind-mcp'));
const MAX_DOCS = 60;

// ---------------------------------------------------------------- document session store
const docs = new Map();
function register(parsed, srcPath = null) {
  if (docs.size >= MAX_DOCS) docs.delete(docs.keys().next().value);
  const docId = shortId(10);
  docs.set(docId, {
    docId, path: srcPath, model: parsed.model, meta: parsed.meta, dirty: false,
    format: parsed.meta.hasJson && parsed.meta.hasXml ? 'both' : (parsed.meta.hasJson ? 'modern' : 'xmind8'),
    openedAt: new Date().toISOString(),
  });
  return docs.get(docId);
}
function openPath(p) {
  const abs = assertReadable(p);
  return register(X.readXmind(abs), abs);
}
function getDoc(a) {
  if (a.docId) {
    const d = docs.get(String(a.docId));
    if (!d) fail('DOC_NOT_FOUND', `Unknown docId "${a.docId}". Call xmind_open / xmind_list_docs first.`, { known: [...docs.keys()] });
    return d;
  }
  if (a.path) return openPath(a.path);
  fail('MISSING_DOC', 'Provide docId (from xmind_open) or path to a .xmind file.');
}
function getSheet(doc, ref) {
  const list = doc.model.sheets;
  if (ref == null || ref === '') return list[0];
  let s;
  if (typeof ref === 'number' || /^\d+$/.test(String(ref))) s = list[Number(ref)];
  else s = list.find(x => x.id === String(ref)) || list.find(x => x.title === String(ref));
  if (!s) fail('SHEET_NOT_FOUND', `Sheet not found: ${ref}`, { available: list.map((x, i) => ({ index: i, id: x.id, title: x.title })) });
  return s;
}
function markDirty(doc) { doc.dirty = true; doc.updatedAt = new Date().toISOString(); }
function saveDoc(doc, { path: p, format, backup = false } = {}) {
  const target = p ? normalizePath(p) : doc.path;
  need(target, 'NO_OUTPUT_PATH', 'No output path: pass "path" or open a file first');
  const buf = X.writeXmind(doc.model, { format: format || doc.format || 'both' });
  const w = atomicWrite(target, buf, { backup });
  doc.path = w.path; doc.dirty = false; doc.format = format || doc.format;
  doc.meta = X.readXmind(buf).meta;
  return w;
}
const docState = (doc) => ({ docId: doc.docId, path: doc.path, dirty: doc.dirty, format: doc.format, sheets: doc.model.sheets.length });

function treeView(sheet, maxDepth = Infinity, withMeta = true) {
  const rec = (t, d) => {
    const n = { id: t.id, title: t.title ?? '' };
    if (withMeta) {
      const notes = M.getNotes(t), labels = M.getLabels(t), markers = M.getMarkers(t), href = M.getHref(t);
      if (notes) n.notes = notes;
      if (labels.length) n.labels = labels;
      if (markers.length) n.markers = markers;
      if (href) n.href = href;
      if (t.image) n.image = t.image;
    }
    const kids = M.childrenOf(t, 'attached');
    if (kids.length && d < maxDepth) n.children = kids.map(k => rec(k, d + 1));
    if (kids.length && d >= maxDepth) n.childCount = kids.length;
    return n;
  };
  return rec(sheet.rootTopic, 0);
}
function writeText(out, data, ext) {
  const target = normalizePath(out);
  const buf = Buffer.isBuffer(data) ? data : Buffer.from(String(data), 'utf8');
  const w = atomicWrite(target, buf);
  return { ...w, ext };
}
function defaultOut(name, ext) {
  fs.mkdirSync(WORKDIR, { recursive: true });
  return path.join(WORKDIR, `${name}.${ext}`);
}

// ---------------------------------------------------------------- tool schema helpers
const str = (description, extra = {}) => ({ type: 'string', description, ...extra });
const num = (description, extra = {}) => ({ type: 'number', description, ...extra });
const bool = (description, extra = {}) => ({ type: 'boolean', description, ...extra });
const arr = (description, items = {}) => ({ type: 'array', description, items });
const obj = (description, extra = {}) => ({ type: 'object', description, ...extra });
const S = (properties, required = []) => ({ type: 'object', properties, required, additionalProperties: true });

const DOC_REF = S({ docId: str('Session docId returned by xmind_open'), path: str('Or a .xmind file path (auto-opened, read-only unless autoSave is set)') });
const SHEET = str('Sheet index (0-based), id or title. Defaults to the first sheet.');
const docProps = () => ({ docId: DOC_REF.properties.docId, path: DOC_REF.properties.path, sheet: SHEET });

// ---------------------------------------------------------------- tools
const TOOLS = [];
const tool = (name, description, inputSchema, run) => TOOLS.push({ name, description, inputSchema, run });

// ---- file / structure ----
tool('xmind_open', '打开本地 .xmind 文件并返回一个 docId。自动识别新版 content.json 与 XMind 8 content.xml。view 可选 summary/tree/outline/flat/stats/json。',
  S({ path: str('.xmind 文件路径'), view: str('summary | tree | outline | flat | stats | json', { default: 'summary' }), maxDepth: num('tree/outline 最大深度'), sheet: SHEET, withMeta: bool('outline 是否带标签/标记') }),
  async (a) => {
    const doc = openPath(a.path);
    const sheet = getSheet(doc, a.sheet);
    const view = a.view || 'summary';
    let data;
    switch (view) {
      case 'tree': data = treeView(sheet, a.maxDepth ?? 5, a.withMeta !== false); break;
      case 'outline': data = M.toOutline(sheet, { maxDepth: a.maxDepth ?? Infinity, withMeta: a.withMeta !== false }); break;
      case 'flat': data = M.toFlat(sheet); break;
      case 'stats': data = M.stats(sheet); break;
      case 'json': data = { sheets: X.toContentJson(doc.model) }; break;
      default: data = { sheets: doc.model.sheets.map((s, i) => M.sheetSummary(s, i)), stats: M.stats(sheet), resources: doc.meta.resources };
    }
    return ok(data, { doc: docState(doc), meta: { format: doc.meta.format, bytes: doc.meta.bytes, sha256: doc.meta.sha256, files: doc.meta.files }, view, sheet: sheet.title });
  });

tool('xmind_create', '新建思维导图。可从 Markdown/大纲/JSON 内容创建，或只建空白中心主题；给 path 则立即写盘。',
  S({ path: str('输出 .xmind 路径（可选）'), content: str('Markdown / 缩进大纲 / JSON / OPML / CSV 文本内容'), contentFormat: str('markdown | outline | json | opml | freemind | csv', { default: 'markdown' }), rootTitle: str('中心主题（content 为空时生效）', { default: '中心主题' }), sheetTitle: str('画布标题'), format: str('both | modern | xmind8', { default: 'both' }), backup: bool('覆盖已有文件时先备份') }),
  async (a) => {
    let sheets;
    if (a.content) sheets = C.importAsSheets(a.content, a.contentFormat || 'markdown', { rootTitle: a.rootTitle, sheetTitle: a.sheetTitle });
    else {
      const s = M.emptySheet(a.sheetTitle || '画布 1', a.rootTitle || '中心主题');
      sheets = [s];
    }
    const format = a.format || 'both';
    const buf = X.writeXmind({ sheets }, { format });
    const doc = register({ model: { sheets }, meta: { hasJson: format !== 'xmind8', hasXml: true, files: [], resources: [], bytes: buf.length, sha256: sha256(buf), format: format === 'xmind8' ? 'xml' : 'json' } }, a.path ? normalizePath(a.path) : null);
    doc.format = format;
    doc.dirty = !a.path;
    let written = null;
    if (a.path) written = saveDoc(doc, { format, backup: a.backup !== false });
    return ok({ sheets: sheets.map((s, i) => M.sheetSummary(s, i)), outline: M.toOutline(sheets[0]), written }, { doc: docState(doc) });
  });

tool('xmind_save', '把会话中的修改写回 .xmind 文件（原子替换，可选备份）。',
  S({ docId: str('docId'), path: str('另存为路径（可选）'), format: str('both | modern | xmind8'), backup: bool('写前备份 .bak', { default: true }) }),
  async (a) => { const d = getDoc(a); return ok(saveDoc(d, { path: a.path, format: a.format, backup: a.backup !== false }), { doc: docState(d) }); });

tool('xmind_close', '关闭一个会话文档（不写盘）。', S({ docId: str('docId') }, ['docId']),
  async (a) => { const had = docs.delete(String(a.docId)); return ok({ closed: had, docId: a.docId }); });

tool('xmind_list_docs', '列出当前会话中已打开/新建的文档。', S({}), async () => ok([...docs.values()].map(docState)));

tool('xmind_info', '查看 .xmind 包内文件清单、格式、版本元数据、资源列表（不修改文件）。',
  S({ path: DOC_REF.properties.path, docId: DOC_REF.properties.docId }),
  async (a) => { const d = getDoc(a); return ok({ ...docState(d), meta: d.meta, entries: d.path ? X.listEntries(fs.readFileSync(d.path)) : null }); });

tool('xmind_validate', '校验 .xmind 包：ZIP、content.json / content.xml、ID 唯一性、关系引用、XML 合法性。',
  S({ path: DOC_REF.properties.path, docId: DOC_REF.properties.docId }),
  async (a) => {
    const d = getDoc(a);
    const buf = d.path ? fs.readFileSync(d.path) : X.writeXmind(d.model, { format: d.format });
    return ok(X.validateXmind(buf), { doc: docState(d) });
  });

tool('xmind_list_sheets', '列出所有画布及统计。', S({ ...docProps() }), async (a) => {
  const d = getDoc(a); return ok(d.model.sheets.map((s, i) => M.sheetSummary(s, i)), { doc: docState(d) });
});
tool('xmind_add_sheet', '新增画布。', S({ docId: str('docId'), title: str('画布标题', { default: '新画布' }), rootTitle: str('中心主题', { default: '中心主题' }) }, ['docId']),
  async (a) => { const d = getDoc(a); const s = M.emptySheet(a.title || '新画布', a.rootTitle || '中心主题'); d.model.sheets.push(s); markDirty(d); return ok({ sheet: M.sheetSummary(s, d.model.sheets.length - 1) }, { doc: docState(d) }); });
tool('xmind_rename_sheet', '重命名画布。', S({ docId: str('docId'), sheet: SHEET, title: str('新标题') }, ['docId', 'title']),
  async (a) => { const d = getDoc(a); const s = getSheet(d, a.sheet); s.title = String(a.title); markDirty(d); return ok({ id: s.id, title: s.title }, { doc: docState(d) }); });
tool('xmind_delete_sheet', '删除画布（至少保留一个）。', S({ docId: str('docId'), sheet: SHEET }, ['docId', 'sheet']),
  async (a) => { const d = getDoc(a); const s = getSheet(d, a.sheet); need(d.model.sheets.length > 1, 'LAST_SHEET', 'Cannot delete the last sheet'); d.model.sheets.splice(d.model.sheets.indexOf(s), 1); markDirty(d); return ok({ deleted: s.id, remaining: d.model.sheets.length }, { doc: docState(d) }); });

tool('xmind_get_topic', '按 id / 索引路径 / 标题路径 / 标题查询单个主题及其子树。ref 语法："#<id>"、"@0.2.1"、"/中心/分支"、或标题文本。',
  S({ ...docProps(), ref: str('主题引用'), maxDepth: num('子树展开深度', { default: 3 }) }, ['ref']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const p = M.findTopic(s, a.ref); return ok({ ...M.topicBrief(p.topic, p), subtree: treeView({ rootTopic: p.topic }, a.maxDepth ?? 3), matchCount: p.matchCount }, { doc: docState(d) }); });

tool('xmind_add_topic', '在指定父主题下添加一个或多个子主题（支持嵌套 children）。topic 可为字符串、对象或数组。',
  S({ docId: str('docId'), parent: str('父主题引用（默认 @"" 即根）', { default: '' }), topic: obj('字符串 | {title,children,notes,labels,markers,href} | 数组', {}), position: num('插入位置（默认末尾）'), branch: str('attached | detached | callout', { default: 'attached' }), sheet: SHEET, autoSave: bool('立即写回原文件') }, ['docId', 'topic']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.addChild(s, a.parent ?? '', a.topic, { position: a.position, branch: a.branch }); markDirty(d); const w = a.autoSave ? saveDoc(d) : null; return ok({ ...r, saved: w }, { doc: docState(d) }); });

tool('xmind_update_topic', '修改主题：title / notes / labels / markers / href / image / folded 等，也支持透传原生 XMind 字段。',
  S({ docId: str('docId'), ref: str('主题引用'), patch: obj('要修改的字段', {}), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'ref', 'patch']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.updateTopic(s, a.ref, { ...a.patch }); markDirty(d); const w = a.autoSave ? saveDoc(d) : null; return ok({ ...r, saved: w }, { doc: docState(d) }); });

tool('xmind_delete_topic', '删除主题及其子树，并自动清理引用它的关联线。',
  S({ docId: str('docId'), ref: str('主题引用'), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'ref']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.deleteTopic(s, a.ref); markDirty(d); const w = a.autoSave ? saveDoc(d) : null; return ok({ ...r, saved: w }, { doc: docState(d) }); });

tool('xmind_move_topic', '把主题（连同子树）移动到另一个父主题下，自动阻止成环。',
  S({ docId: str('docId'), ref: str('要移动的主题'), toParent: str('新父主题引用'), position: num('插入位置'), branch: str('attached | detached | callout'), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'ref', 'toParent']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.moveTopic(s, a.ref, a.toParent, { position: a.position, branch: a.branch }); markDirty(d); const w = a.autoSave ? saveDoc(d) : null; return ok({ ...r, saved: w }, { doc: docState(d) }); });

tool('xmind_copy_topic', '复制主题子树到另一个父主题下（默认重新生成所有 id）。',
  S({ docId: str('docId'), ref: str('要复制的主题'), toParent: str('目标父主题'), position: num('插入位置'), branch: str('attached | detached | callout'), keepIds: bool('保留原 id（一般不要）'), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'ref', 'toParent']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.copyTopic(s, a.ref, a.toParent, { position: a.position, branch: a.branch, keepIds: a.keepIds }); markDirty(d); const w = a.autoSave ? saveDoc(d) : null; return ok({ ...r, saved: w }, { doc: docState(d) }); });

tool('xmind_add_relationship', '在两个主题间添加关联线。', S({ docId: str('docId'), from: str('起点主题'), to: str('终点主题'), title: str('关联线文字'), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'from', 'to']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.addRelationship(s, a.from, a.to, a.title); markDirty(d); return ok({ ...r, saved: a.autoSave ? saveDoc(d) : null }, { doc: docState(d) }); });
tool('xmind_add_boundary', '为一段同级主题添加外框。', S({ docId: str('docId'), from: str('起始主题'), to: str('结束主题'), title: str('外框标题'), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'from', 'to']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.addBoundary(s, a.from, a.to, a.title); markDirty(d); return ok({ ...r, saved: a.autoSave ? saveDoc(d) : null }, { doc: docState(d) }); });
tool('xmind_add_summary', '为一段主题添加摘要。', S({ docId: str('docId'), parent: str('承载摘要的父主题'), from: str('起始'), to: str('结束'), title: str('摘要文字'), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'parent', 'from', 'to']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.addSummary(s, a.parent, a.from, a.to, a.title || '摘要'); markDirty(d); return ok({ ...r, saved: a.autoSave ? saveDoc(d) : null }, { doc: docState(d) }); });
tool('xmind_remove_relation', '删除关联线 / 外框 / 摘要。', S({ docId: str('docId'), id: str('条目 id'), kind: str('relationships | boundaries | summaries', { default: 'relationships' }), sheet: SHEET, autoSave: bool('立即写回') }, ['docId', 'id']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.removeRelation(s, a.id, a.kind || 'relationships'); markDirty(d); return ok({ ...r, saved: a.autoSave ? saveDoc(d) : null }, { doc: docState(d) }); });

tool('xmind_find', '全文搜索主题（标题/备注/标签/标记/链接），支持正则与字段筛选。',
  S({ ...docProps(), query: str('搜索词或正则'), regex: bool('按正则解释'), caseSensitive: bool('区分大小写'), fields: arr('限定字段 title/notes/labels/markers/href', { type: 'string' }), limit: num('最多返回条数', { default: 100 }) }, ['query']),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const r = M.search(s, a.query, { regex: a.regex, caseSensitive: a.caseSensitive, fields: a.fields, limit: a.limit }); return ok({ matches: r.length, items: r }, { doc: docState(d) }); });

tool('xmind_outline', '以缩进大纲形式查看导图，可保存为 txt。',
  S({ ...docProps(), maxDepth: num('最大深度'), withMeta: bool('带标签/标记'), indent: str('缩进字符串', { default: '  ' }), saveTo: str('输出 txt 路径') }),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); const text = M.toOutline(s, { maxDepth: a.maxDepth ?? Infinity, withMeta: a.withMeta, indent: a.indent || '  ' }); return ok({ text, savedTo: a.saveTo ? writeText(a.saveTo, text, 'txt').path : null }, { doc: docState(d) }); });

tool('xmind_stats', '统计：主题数、深度、备注/标签/标记/链接/关联线数量与 marker 分布。', S({ ...docProps() }),
  async (a) => { const d = getDoc(a), s = getSheet(d, a.sheet); return ok({ sheet: s.title, ...M.stats(s) }, { doc: docState(d) }); });

tool('xmind_diff', '比对两个 .xmind（路径或 docId）的结构差异：新增/删除/改字/移动。',
  S({ a: str('A 的 docId 或路径'), b: str('B 的 docId 或路径'), pathA: str('A 路径'), pathB: str('B 路径'), sheetA: SHEET, sheetB: SHEET }),
  async (a) => {
    const A = a.pathA ? openPath(a.pathA) : getDoc({ docId: a.a });
    const B = a.pathB ? openPath(a.pathB) : getDoc({ docId: a.b });
    const r = M.diff(getSheet(A, a.sheetA), getSheet(B, a.sheetB));
    return ok(r, { a: docState(A), b: docState(B) });
  });

tool('xmind_merge', '把另一个 .xmind 的一级分支合并进当前文档（按标题去重可选）。',
  S({ docId: str('目标 docId'), source: str('来源 docId'), sourcePath: str('或来源 .xmind 路径'), parent: str('挂载到哪个主题下（默认根）'), strategy: str('append | byTitle', { default: 'append' }), sheet: SHEET, sourceSheet: SHEET, autoSave: bool('立即写回') }, ['docId']),
  async (a) => {
    const d = getDoc({ docId: a.docId });
    const src = a.sourcePath ? openPath(a.sourcePath) : getDoc({ docId: a.source });
    const r = M.merge(getSheet(d, a.sheet), getSheet(src, a.sourceSheet), { parentRef: a.parent ?? null, strategy: a.strategy });
    markDirty(d); return ok({ ...r, saved: a.autoSave ? saveDoc(d) : null }, { doc: docState(d) });
  });

const BATCH_OPS = {
  add_topic: (d, s, o) => M.addChild(s, o.parent ?? '', o.topic, o),
  update_topic: (d, s, o) => M.updateTopic(s, o.ref, o.patch || {}),
  delete_topic: (d, s, o) => M.deleteTopic(s, o.ref),
  move_topic: (d, s, o) => M.moveTopic(s, o.ref, o.toParent, o),
  copy_topic: (d, s, o) => M.copyTopic(s, o.ref, o.toParent, o),
  add_relationship: (d, s, o) => M.addRelationship(s, o.from, o.to, o.title),
  add_boundary: (d, s, o) => M.addBoundary(s, o.from, o.to, o.title),
};
tool('xmind_batch', '在一次调用里顺序执行多条编辑操作（add_topic / update_topic / delete_topic / move_topic / copy_topic / add_relationship / add_boundary）。',
  S({ docId: str('docId'), operations: arr('操作数组，每项含 op 字段', obj('单条操作')), sheet: SHEET, autoSave: bool('全部成功后写回'), stopOnError: bool('遇错即停', { default: true }) }, ['docId', 'operations']),
  async (a) => {
    const d = getDoc(a), s = getSheet(d, a.sheet), results = [];
    for (const [i, o] of a.operations.entries()) {
      const fn = BATCH_OPS[o.op];
      if (!fn) { const e = { index: i, ok: false, error: `unknown op "${o.op}"` }; results.push(e); if (a.stopOnError !== false) fail('BATCH_OP_FAILED', `Operation ${i} failed`, e); continue; }
      try { results.push({ index: i, ok: true, op: o.op, data: fn(d, s, o) }); markDirty(d); }
      catch (err) { results.push({ index: i, ok: false, op: o.op, error: `${err.code || 'ERROR'}: ${err.message}` }); if (a.stopOnError !== false) fail('BATCH_OP_FAILED', `Operation ${i} failed: ${err.message}`, { results }); }
    }
    return ok({ results, saved: a.autoSave ? saveDoc(d) : null }, { doc: docState(d) });
  });

tool('xmind_convert_format', '在新版 content.json / XMind 8 content.xml / 双兼容包之间转换并另存。',
  S({ ...docProps(), to: str('both | modern | xmind8', { default: 'both' }), output: str('输出路径（必填）') }, ['output']),
  async (a) => {
    const d = getDoc(a); need(['both', 'modern', 'xmind8'].includes(a.to || 'both'), 'BAD_FORMAT', 'to must be both | modern | xmind8');
    const w = saveDoc(d, { path: a.output, format: a.to || 'both' });
    return ok({ ...w, validation: X.validateXmind(fs.readFileSync(w.path)) }, { doc: docState(d) });
  });

// ---- import / export ----
tool('xmind_import', '从 Markdown / 缩进大纲 / OPML / FreeMind .mm / CSV / JSON 导入并生成 .xmind。',
  S({ content: str('源文本'), path: str('或直接读源文件'), from: str('markdown | outline | opml | freemind | csv | json', { default: 'markdown' }), output: str('输出 .xmind 路径'), rootTitle: str('中心主题'), sheetTitle: str('画布标题'), format: str('both | modern | xmind8', { default: 'both' }), open: bool('同时作为会话文档返回 docId', { default: true }) }),
  async (a) => {
    const text = a.content ?? (a.path ? fs.readFileSync(assertReadable(a.path), 'utf8') : null);
    need(text != null, 'MISSING_CONTENT', 'Provide content or path');
    const sheets = C.importAsSheets(text, a.from || 'markdown', { rootTitle: a.rootTitle, sheetTitle: a.sheetTitle });
    const buf = X.writeXmind({ sheets }, { format: a.format || 'both' });
    let written = null;
    if (a.output) written = writeText(a.output, buf, 'xmind');
    let doc = null;
    if (a.open !== false) { doc = register(X.readXmind(buf), a.output ? normalizePath(a.output) : null); doc.format = a.format || 'both'; }
    return ok({ sheets: sheets.map((s, i) => M.sheetSummary(s, i)), outline: M.toOutline(sheets[0]), written, validation: X.validateXmind(buf) }, { doc: doc ? docState(doc) : null });
  });

tool('xmind_export', '导出为 Markdown / 缩进大纲 / OPML / FreeMind / CSV / Mermaid / HTML / SVG / JSON。给 output 则写文件，否则直接返回文本。',
  S({ ...docProps(), to: str('markdown | outline | opml | freemind | csv | mermaid | html | svg | json', { default: 'markdown' }), output: str('输出路径'), frontMatter: bool('Markdown 加 front matter'), withNotes: bool('缩进大纲带备注') }, ['to']),
  async (a) => {
    const d = getDoc(a);
    const model = { sheets: a.sheet != null ? [getSheet(d, a.sheet)] : d.model.sheets };
    const r = C.exportModel(model, a.to, { frontMatter: a.frontMatter, withNotes: a.withNotes });
    const target = a.output || (process.env.XMIND_AUTO_SAVE_EXPORT === '1' ? defaultOut(`export-${shortId(6)}`, r.ext) : null);
    return ok({ format: a.to, ext: r.ext, mime: r.mime, text: target ? undefined : r.text, chars: r.text.length, savedTo: target ? writeText(target, r.text, r.ext).path : null }, { doc: docState(d) });
  });

// ---- local integration ----
tool('xmind_locate', '探测本机 XMind 安装位置、版本与其支持的文件格式（XMind 8 / 2020+）。', S({}),
  async () => ok({ ...L.locateXmind(), workdir: WORKDIR, proxy: process.env.XMIND_PROXY || process.env.HTTPS_PROXY || null }));

tool('xmind_launch', '用本机 XMind 桌面程序打开指定 .xmind 文件（异步脱离式启动）。',
  S({ path: DOC_REF.properties.path, docId: DOC_REF.properties.docId, exe: str('显式指定 XMind.exe 路径'), autoSave: bool('启动前先把会话修改写回') }, []),
  async (a) => {
    let file = a.path ? normalizePath(a.path) : null;
    if (a.docId) { const d = getDoc(a); if (a.autoSave && d.dirty) saveDoc(d); file = d.path; }
    if (file && !fs.existsSync(file)) fail('FILE_NOT_FOUND', `Cannot open: ${file}`);
    return ok(L.launchXmind(file, { exeOverride: a.exe }), { file });
  });

tool('xmind_scan_local', '扫描本机目录下的 .xmind 文件（可附带快速摘要：画布数、主题数、格式）。',
  S({ root: str('起始目录'), max: num('最多文件数', { default: 100 }), depth: num('最大递归深度', { default: 6 }), summarize: bool('读取每个文件的摘要', { default: false }) }),
  async (a) => ok(L.scanLocal(a.root || WORKDIR, { max: a.max, depth: a.depth, summarize: a.summarize })));

// ---- online discovery ----
tool('xmind_gallery_search', '联网搜索 XMind 官方图库里别人公开分享的思维导图（真实 API /_api/share/maps）。返回标题、作者、浏览量、下载量、预览图与详情链接。',
  S({ query: str('关键词（本地过滤标题/描述/作者）'), lang: str('all | zh | en | de | fr | jp', { default: 'all' }), limit: num('返回条数', { default: 20 }), featured: bool('只搜精选'), maxPages: num('最多翻页数', { default: 6 }), sortBy: str('views | downloads | newest | relevance', { default: 'views' }) }),
  async (a) => ok(await O.gallerySearch(a)));

tool('xmind_gallery_detail', '查看图库某个作品的详情：公开页面标题、描述、预览图、作者与可用下载地址。',
  S({ id: str('图库作品 id，例如 KgzGXC'), fetchPage: bool('抓取详情页', { default: true }) }, ['id']),
  async (a) => ok(await O.galleryDetail(a.id, { fetchPage: a.fetchPage !== false })));

tool('xmind_gallery_download', '下载图库中别人公开分享的 .xmind，并直接解析成大纲查看（"看别人的成果"）；可保存到本地。',
  S({ id: str('图库作品 id'), dest: str('保存路径（文件或目录），不填则只查看不落盘'), save: bool('保存到默认工作目录'), outline: bool('返回大纲与统计', { default: true }), maxOutlineChars: num('大纲截断长度', { default: 20000 }) }, ['id']),
  async (a) => {
    let dest = a.dest;
    if (!dest && a.save) { fs.mkdirSync(path.join(WORKDIR, 'downloads'), { recursive: true }); dest = path.join(WORKDIR, 'downloads'); }
    return ok(await O.galleryDownload(a.id, { dest, outline: a.outline !== false, maxOutlineChars: a.maxOutlineChars }), { workdir: WORKDIR });
  });

tool('xmind_templates_search', '联网搜索 XMind 官方模板市集（templates.xmind.com）的公开模板，返回模板链接与标题。',
  S({ query: str('关键词'), category: str('分类 slug，如 study/learning-roadmap'), lang: str('en | zh', { default: 'en' }), limit: num('返回条数', { default: 20 }), withDetails: bool('逐条抓详情页标题/描述/预览图（较慢）') }),
  async (a) => ok(await O.templatesSearch(a)));

tool('xmind_github_search', '联网搜索 GitHub 上公开的思维导图仓库 / .xmind 文件。匿名可搜仓库；设置 GITHUB_TOKEN 后可搜代码并展开文件树。',
  S({ query: str('关键词'), limit: num('返回条数', { default: 10 }), token: str('GitHub token（也可用环境变量 GITHUB_TOKEN）'), deep: bool('展开仓库文件树找 .xmind 文件') }),
  async (a) => ok(await O.githubSearch(a)));

tool('xmind_web_search', '联网通用网页搜索（Bing → DuckDuckGo → Google → 百度 自动降级），用于找别人分享的思维导图案例 / 教程 / 下载页。',
  S({ query: str('搜索词'), engines: arr('引擎顺序', { type: 'string' }), limit: num('返回条数', { default: 10 }) }, ['query']),
  async (a) => ok(await O.webSearch(a)));

tool('xmind_fetch_url', '联网抓取任意 URL：若是 .xmind/ZIP 则直接解析成大纲查看；若是网页则提取标题、正文、链接并生成大纲；也可保存到本地。',
  S({ url: str('http/https URL'), as: str('auto | xmind | html | text', { default: 'auto' }), saveTo: str('保存原始响应到路径'), maxOutlineChars: num('大纲截断长度', { default: 20000 }) }, ['url']),
  async (a) => ok(await O.fetchUrl(a)));

tool('xmind_search_all', '一次搜全部来源：XMind 官方图库 + 模板市集 + GitHub + 网页搜索，聚合去重返回。',
  S({ query: str('关键词'), limit: num('每个来源返回条数', { default: 8 }), lang: str('图库语言', { default: 'all' }), includeWeb: bool('含网页搜索', { default: true }), includeGithub: bool('含 GitHub', { default: true }) }, ['query']),
  async (a) => ok(await O.searchAll(a)));

// ---------------------------------------------------------------- MCP server wiring
const server = new Server(
  { name: 'xmind-mcp', version: VERSION },
  { capabilities: { tools: {}, resources: {}, prompts: {} } },
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: TOOLS.map(t => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })),
}));

server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const { name, arguments: args } = req.params;
  const t = TOOLS.find(x => x.name === name);
  if (!t) return bad(new XError('UNKNOWN_TOOL', `Unknown tool "${name}"`, { available: TOOLS.map(x => x.name) }));
  try {
    const out = await t.run(args || {});
    return out;
  } catch (e) { return bad(e); }
});

server.setRequestHandler(ListResourcesRequestSchema, async () => ({
  resources: [
    ...[...docs.values()].flatMap(d => [
      { uri: `xmind://doc/${d.docId}/outline`, name: `${path.basename(d.path || d.docId)} · 大纲`, mimeType: 'text/plain', description: '缩进大纲' },
      { uri: `xmind://doc/${d.docId}/markdown`, name: `${path.basename(d.path || d.docId)} · Markdown`, mimeType: 'text/markdown', description: 'Markdown 导出' },
      { uri: `xmind://doc/${d.docId}/json`, name: `${path.basename(d.path || d.docId)} · JSON`, mimeType: 'application/json', description: '完整 content.json' },
    ]),
    { uri: 'xmind://catalog/tools', name: '工具清单', mimeType: 'application/json', description: '全部 MCP 工具及参数 schema' },
    { uri: 'xmind://catalog/formats', name: '格式清单', mimeType: 'application/json', description: '支持的导入导出格式' },
  ],
}));

server.setRequestHandler(ListResourceTemplatesRequestSchema, async () => ({
  resourceTemplates: [
    { uriTemplate: 'xmind://file/{path}', name: '本地 .xmind 文件大纲', mimeType: 'text/plain', description: 'path 为 URL 编码的绝对路径' },
    { uriTemplate: 'xmind://gallery/{id}', name: '图库作品详情', mimeType: 'application/json', description: 'XMind 官方图库作品 id' },
  ],
}));

server.setRequestHandler(ReadResourceRequestSchema, async (req) => {
  const uri = String(req.params.uri);
  try {
    const docMatch = /^xmind:\/\/doc\/([^/]+)\/(outline|markdown|json)$/.exec(uri);
    if (docMatch) {
      const d = docs.get(docMatch[1]);
      if (!d) fail('DOC_NOT_FOUND', `Unknown docId ${docMatch[1]}`);
      const kind = docMatch[2];
      const text = kind === 'outline' ? C.toIndented(d.model)
        : kind === 'markdown' ? C.toMarkdown(d.model)
        : JSON.stringify({ sheets: X.toContentJson(d.model) }, null, 2);
      return { contents: [{ uri, mimeType: kind === 'json' ? 'application/json' : 'text/plain', text }] };
    }
    if (uri === 'xmind://catalog/tools') return { contents: [{ uri, mimeType: 'application/json', text: JSON.stringify(TOOLS.map(t => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })), null, 2) }] };
    if (uri === 'xmind://catalog/formats') return { contents: [{ uri, mimeType: 'application/json', text: JSON.stringify({ import: C.IMPORT_FORMATS, export: C.EXPORT_FORMATS, packageFormats: ['modern', 'xmind8', 'both'] }, null, 2) }] };
    const fileMatch = /^xmind:\/\/file\/(.+)$/.exec(uri);
    if (fileMatch) {
      const p = decodeURIComponent(fileMatch[1]);
      const parsed = X.readXmind(p);
      return { contents: [{ uri, mimeType: 'text/plain', text: C.toIndented(parsed.model) }] };
    }
    const galMatch = /^xmind:\/\/gallery\/(.+)$/.exec(uri);
    if (galMatch) {
      const info = await O.galleryDetail(decodeURIComponent(galMatch[1]));
      return { contents: [{ uri, mimeType: 'application/json', text: JSON.stringify(info, null, 2) }] };
    }
    fail('UNKNOWN_RESOURCE', `Unknown resource URI: ${uri}`);
  } catch (e) { fail(e.code || 'RESOURCE_ERROR', e.message, e.details); }
});

server.setRequestHandler(ListPromptsRequestSchema, async () => ({
  prompts: [
    { name: 'xmind_brainstorm', description: '围绕一个主题生成结构化思维导图并落成 .xmind', arguments: [{ name: 'topic', description: '主题', required: true }, { name: 'depth', description: '层级深度', required: false }, { name: 'output', description: '输出路径', required: false }] },
    { name: 'xmind_summarize_map', description: '阅读一份导图并给出结构化总结', arguments: [{ name: 'path', description: '.xmind 路径', required: true }] },
    { name: 'xmind_research_topic', description: '联网检索别人做的导图成果，对照后生成本地导图', arguments: [{ name: 'query', description: '检索关键词', required: true }] },
  ],
}));

server.setRequestHandler(GetPromptRequestSchema, async (req) => {
  const { name, arguments: a = {} } = req.params;
  const messages = (text) => [{ role: 'user', content: { type: 'text', text } }];
  if (name === 'xmind_brainstorm') return { description: '生成思维导图', messages: messages(`请围绕「${a.topic || '未指定主题'}」做一次结构化头脑风暴，输出 ${a.depth || 3} 层 Markdown 大纲（用 # 标题与 - 列表表达层级，必要时用 > 写备注）。\n随后调用 xmind_create（contentFormat=markdown，format=both${a.output ? `，path=${a.output}` : ''}）生成 .xmind，再用 xmind_validate 校验，最后用 xmind_export(to=html) 生成可预览版本。`)};
  if (name === 'xmind_summarize_map') return { description: '总结导图', messages: messages(`请用 xmind_open(path=${a.path || '<.xmind 路径>'}, view=outline) 读取这份思维导图，结合 xmind_stats 的统计，给出：① 核心主题与主干结构；② 关键分支要点；③ 备注/标记中值得注意的信息；④ 结构上的缺口或可补充方向。`)};
  if (name === 'xmind_research_topic') return { description: '联网调研导图', messages: messages(`请用 xmind_search_all(query=${a.query || '<关键词>'}) 检索别人公开分享的思维导图，挑选 2–3 个最相关的用 xmind_gallery_download（或 xmind_fetch_url）读成大纲；对比它们的组织方式，取长补短，最后用 xmind_create 生成一份自己的 .xmind，并说明参考了哪些作品（保留来源链接）。`)};
  fail('UNKNOWN_PROMPT', `Unknown prompt: ${name}`);
});

async function main() {
  log(`xmind-mcp ${VERSION} starting | node ${process.version} | tools=${TOOLS.length} | workdir=${WORKDIR}`);
  const transport = new StdioServerTransport();
  await server.connect(transport);
  log('ready (stdio)');
}
process.on('uncaughtException', (e) => log(`uncaughtException: ${e?.stack || e}`));
process.on('unhandledRejection', (e) => log(`unhandledRejection: ${e?.stack || e}`));
main().catch((e) => { log(`fatal: ${e?.stack || e}`); process.exit(1); });
