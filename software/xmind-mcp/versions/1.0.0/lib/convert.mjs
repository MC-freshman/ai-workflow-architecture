// Import / export between the unified model and common outline formats.
import { XMLParser, XMLValidator } from 'fast-xml-parser';
import { parse as parseHtml } from 'node-html-parser';
import { fail, need, asArray, stripTags } from './util.mjs';
import { newId, emptyTopic, emptySheet, buildTopic, getNotes, getLabels, getMarkers, getHref, setNotes, childrenOf, walk } from './model.mjs';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&apos;');
const FORMATS = ['markdown', 'md', 'opml', 'json', 'outline', 'text', 'csv', 'mermaid', 'html', 'svg', 'freemind', 'mm'];

// ---------------------------------------------------------------- line-based parsing

function buildFromLines(items, { rootTitle = null, sheetTitle = 'Markdown 导入' } = {}) {
  const clean = items.filter(x => x.text && String(x.text).trim());
  if (!clean.length) return [emptySheet(sheetTitle, rootTitle || '中心主题')];
  const min = Math.min(...clean.map(x => x.depth));
  let root, start;
  const first = clean[0];
  const onlyMin = clean.filter(x => x.depth === min).length === 1;
  if (rootTitle) { root = emptyTopic(rootTitle); start = 0; }
  else if (onlyMin && first.depth === min) { root = emptyTopic(first.text); setNotes(root, first.notes || ''); start = 1; }
  else { root = emptyTopic('中心主题'); start = 0; }
  const base = rootTitle ? min : (onlyMin ? min + 1 : min);
  const stack = [];
  for (let i = start; i < clean.length; i++) {
    const it = clean[i];
    const d = Math.max(0, it.depth - base);
    const t = emptyTopic(it.text);
    if (it.notes) setNotes(t, it.notes);
    const parent = d === 0 ? root : (stack[d - 1] || root);
    childrenOf(parent, 'attached', true).push(t);
    stack[d] = t;
    stack.length = d + 1;
  }
  const sheet = emptySheet(sheetTitle, root.title);
  sheet.rootTopic = root;
  return [sheet];
}

export function parseMarkdown(md, opts = {}) {
  const lines = String(md).replace(/\r/g, '').split('\n');
  const items = [];
  let inFence = false, lastHeading = 0;
  for (const raw of lines) {
    if (/^\s*```/.test(raw)) { inFence = !inFence; continue; }
    if (inFence) { if (items.length) items[items.length - 1].notes = (items[items.length - 1].notes || '') + raw + '\n'; continue; }
    const h = /^(#{1,6})\s+(.*)$/.exec(raw);
    if (h) { lastHeading = h[1].length; items.push({ depth: lastHeading - 1, text: h[2].trim() }); continue; }
    const li = /^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$/.exec(raw);
    if (li) {
      const indent = Math.floor(li[1].replace(/\t/g, '  ').length / 2);
      items.push({ depth: lastHeading + indent, text: li[2].replace(/\[[ xX]\]\s*/, '').trim() });
      continue;
    }
    const quote = /^\s*>\s?(.*)$/.exec(raw);
    if (quote && items.length) { items[items.length - 1].notes = (items[items.length - 1].notes || '') + quote[1] + '\n'; continue; }
    const plain = raw.trim();
    if (plain && items.length && opts.continuation !== false) items[items.length - 1].notes = (items[items.length - 1].notes || '') + plain + '\n';
  }
  return buildFromLines(items, opts);
}

export function parseIndented(text, opts = {}) {
  const items = [];
  for (const raw of String(text).replace(/\r/g, '').split('\n')) {
    if (!raw.trim()) continue;
    const m = /^(\s*)(.*)$/.exec(raw);
    const unit = opts.indentUnit || 2;
    const width = m[1].replace(/\t/g, ' '.repeat(unit)).length;
    let line = m[2].trim().replace(/^[-*+]\s+/, '').replace(/^\d+[.)]\s+/, '');
    let notes = '';
    const sep = line.indexOf(opts.noteSeparator || '|');
    if (sep > 0) { notes = line.slice(sep + 1).trim(); line = line.slice(0, sep).trim(); }
    items.push({ depth: Math.floor(width / unit), text: line, notes });
  }
  return buildFromLines(items, opts);
}

export function parseCsv(csv, opts = {}) {
  const rows = parseCsvRows(String(csv));
  if (!rows.length) return [emptySheet('CSV 导入', '中心主题')];
  let header = rows[0].map(x => x.toLowerCase().trim());
  const hasHeader = header.some(h => ['path', 'level', 'depth', 'title', 'text'].includes(h));
  if (!hasHeader) header = ['depth', 'title', 'notes', 'labels'];
  const idx = (name, dflt) => { const i = header.indexOf(name); return i < 0 ? dflt : i; };
  const iDepth = idx('depth', idx('level', -1));
  const iTitle = idx('title', idx('text', idx('topic', idx('name', 0))));
  const iNotes = idx('notes', -1);
  const iLabels = idx('labels', -1);
  const iPath = idx('path', -1);
  const items = [];
  for (const r of hasHeader ? rows.slice(1) : rows) {
    let depth = iDepth >= 0 ? (parseInt(r[iDepth], 10) || 0) : 0;
    if (iPath >= 0 && r[iPath]) depth = String(r[iPath]).split(/[.\/]/).filter(Boolean).length;
    const it = { depth, text: (r[iTitle] || '').trim(), notes: iNotes >= 0 ? r[iNotes] : '' };
    items.push(it);
  }
  return buildFromLines(items, opts);
}

function parseCsvRows(text) {
  const rows = []; let row = [], cell = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(cell); cell = ''; }
    else if (c === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
    else if (c !== '\r') cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.filter(r => r.some(x => x.trim()));
}

export function parseOpml(xml, opts = {}) {
  const v = XMLValidator.validate(xml);
  if (v !== true) fail('BAD_OPML', `OPML is not well-formed: ${v?.err?.msg || ''}`);
  const doc = new XMLParser({ ignoreAttributes: false, attributeNamePrefix: '@_', isArray: () => true }).parse(xml);
  const body = doc.opml?.[0]?.body?.[0];
  need(body, 'BAD_OPML', 'No <body> in OPML');
  const conv = (o) => {
    const t = emptyTopic(o['@_text'] || o['@_title'] || '');
    const note = o['@_note'] || o['@_ _note'];
    if (note) setNotes(t, note);
    for (const c of asArray(o.outline)) childrenOf(t, 'attached', true).push(conv(c));
    return t;
  };
  const outlines = asArray(body.outline);
  const root = outlines.length === 1 ? conv(outlines[0]) : emptyTopic('中心主题');
  if (outlines.length !== 1) for (const o of outlines) childrenOf(root, 'attached', true).push(conv(o));
  const sheet = emptySheet(doc.opml?.[0]?.head?.[0]?.title?.[0]?.['#text'] || opts.sheetTitle || 'OPML 导入', root.title);
  sheet.rootTopic = root;
  return [sheet];
}

export function parseFreeMind(xml, opts = {}) {
  const v = XMLValidator.validate(xml);
  if (v !== true) fail('BAD_FREEMIND', `FreeMind XML is not well-formed: ${v?.err?.msg || ''}`);
  const doc = new XMLParser({ ignoreAttributes: false, attributeNamePrefix: '@_', isArray: () => true }).parse(xml);
  const nodes = doc.map?.[0]?.node;
  need(nodes?.length, 'BAD_FREEMIND', 'No <node> in FreeMind map');
  const conv = (n) => {
    const t = emptyTopic(n['@_TEXT'] || n['@_text'] || '');
    if (n['@_LINK']) t.href = n['@_LINK'];
    for (const c of asArray(n.node)) childrenOf(t, 'attached', true).push(conv(c));
    return t;
  };
  const root = conv(nodes[0]);
  const sheet = emptySheet(opts.sheetTitle || 'FreeMind 导入', root.title);
  sheet.rootTopic = root;
  return [sheet];
}

export function parseJsonOutline(input, opts = {}) {
  let data = typeof input === 'string' ? JSON.parse(input) : input;
  const sheetsSpec = Array.isArray(data) && data[0]?.rootTopic ? data : (Array.isArray(data?.sheets) ? data.sheets : null);
  if (sheetsSpec) {
    return sheetsSpec.map((s, i) => {
      const sheet = { ...s, id: s.id || newId(), title: s.title || `画布 ${i + 1}` };
      sheet.rootTopic = buildTopic(s.rootTopic);
      return sheet;
    });
  }
  const conv = (n) => {
    if (typeof n === 'string' || typeof n === 'number') return emptyTopic(String(n));
    const t = emptyTopic(n.title ?? n.topic ?? n.text ?? '', n);
    for (const c of asArray(n.children ?? n.topics ?? n.nodes)) childrenOf(t, 'attached', true).push(conv(c));
    return t;
  };
  let root;
  if (Array.isArray(data)) { root = emptyTopic('中心主题'); for (const c of data) childrenOf(root, 'attached', true).push(conv(c)); }
  else root = conv(data);
  const sheet = emptySheet(opts.sheetTitle || 'JSON 导入', root.title);
  sheet.rootTopic = root;
  return [sheet];
}

/** Import dispatcher. Returns sheets[]. */
export function importAsSheets(text, format, opts = {}) {
  switch (String(format).toLowerCase()) {
    case 'markdown': case 'md': return parseMarkdown(text, opts);
    case 'outline': case 'text': case 'indented': return parseIndented(text, opts);
    case 'opml': return parseOpml(text, opts);
    case 'freemind': case 'mm': return parseFreeMind(text, opts);
    case 'csv': return parseCsv(text, opts);
    case 'json': return parseJsonOutline(text, opts);
    default: fail('UNSUPPORTED_IMPORT_FORMAT', `Unsupported import format "${format}"`, { supported: FORMATS });
  }
}

// ---------------------------------------------------------------- HTML -> outline

export function parseHtmlOutline(html, { maxItems = 400, baseUrl = '' } = {}) {
  const root = parseHtml(String(html));
  for (const sel of ['script', 'style', 'noscript', 'nav', 'footer', 'header', 'aside', 'form', 'svg']) {
    for (const el of root.querySelectorAll(sel)) el.remove();
  }
  const items = [];
  for (const el of root.querySelectorAll('h1,h2,h3,h4,h5,h6,li,p,blockquote,td')) {
    if (items.length >= maxItems) break;
    const tag = el.tagName?.toLowerCase() || '';
    let text = stripTags(el.innerHTML || el.text || '').replace(/\s+/g, ' ').trim();
    if (!text || text.length > 500) continue;
    if (/^h[1-6]$/.test(tag)) items.push({ depth: Number(tag[1]) - 1, text });
    else if (tag === 'li' || tag === 'blockquote' || tag === 'p') items.push({ depth: 6, text });
  }
  const title = stripTags(root.querySelector('title')?.text || '').trim();
  return buildFromLines(items, { rootTitle: title || '网页大纲', sheetTitle: title || '网页大纲' });
}

// ---------------------------------------------------------------- EXPORTS

function sheetLines(sheet) {
  const out = [];
  walk(sheet, (t, ctx) => out.push({ t, ctx }));
  return out;
}

export function toMarkdown(model, { frontMatter = false } = {}) {
  const chunks = [];
  for (const [i, sheet] of model.sheets.entries()) {
    if (model.sheets.length > 1) chunks.push(`# ${sheet.title}\n`);
    const lines = sheetLines(sheet);
    for (const { t, ctx } of lines) {
      const d = model.sheets.length > 1 ? ctx.depth + 1 : ctx.depth;
      chunks.push(`${'  '.repeat(d)}- ${t.title ?? ''}`);
      const meta = [];
      if (getLabels(t).length) meta.push(`\`${getLabels(t).join('`, `')}\``);
      if (getMarkers(t).length) meta.push(`[${getMarkers(t).join(', ')}]`);
      if (getHref(t)) meta.push(`<${getHref(t)}>`);
      if (meta.length) chunks.push(`${'  '.repeat(d + 1)}- ${meta.join(' · ')}`);
      const n = getNotes(t);
      if (n) for (const line of String(n).split('\n')) if (line.trim()) chunks.push(`${'  '.repeat(d + 1)}> ${line.trim()}`);
    }
    if (asArray(sheet.relationships).length) {
      chunks.push('', '## 关联线');
      const ids = new Map(lines.map(l => [l.t.id, l.t.title]));
      for (const r of sheet.relationships) chunks.push(`- ${ids.get(r.end1Id) || r.end1Id} ↔ ${ids.get(r.end2Id) || r.end2Id}${r.title ? `：${r.title}` : ''}`);
    }
    chunks.push('');
  }
  const body = chunks.join('\n').trim() + '\n';
  return frontMatter ? `---\ngenerator: xmind-mcp\nsheets: ${model.sheets.length}\n---\n\n${body}` : body;
}

export function toIndented(model, { indent = '  ', withNotes = false } = {}) {
  const out = [];
  for (const [i, sheet] of model.sheets.entries()) {
    if (model.sheets.length > 1) out.push(`[画布 ${i + 1}] ${sheet.title}`);
    for (const { t, ctx } of sheetLines(sheet)) {
      out.push(`${indent.repeat(ctx.depth)}${t.title ?? ''}`);
      if (withNotes && getNotes(t)) out.push(`${indent.repeat(ctx.depth + 1)}> ${getNotes(t).replace(/\n/g, ' ')}`);
    }
  }
  return out.join('\n') + '\n';
}

export function toOpml(model) {
  const escAttr = (s) => esc(s);
  const rec = (t, pad) => {
    const kids = childrenOf(t, 'attached');
    const n = getNotes(t);
    const attrs = `text="${escAttr(t.title ?? '')}"${n ? ` _note="${escAttr(n.replace(/\n/g, ' '))}"` : ''}`;
    if (!kids.length) return `${pad}<outline ${attrs}/>\n`;
    return `${pad}<outline ${attrs}>\n${kids.map(k => rec(k, pad + '  ')).join('')}${pad}</outline>\n`;
  };
  let s = `<?xml version="1.0" encoding="UTF-8"?>\n<opml version="2.0">\n  <head><title>${esc(model.sheets[0]?.title || 'XMind export')}</title><owner>xmind-mcp</owner></head>\n  <body>\n`;
  for (const sheet of model.sheets) s += rec(sheet.rootTopic, '    ');
  s += `  </body>\n</opml>\n`;
  return s;
}

export function toFreeMind(model) {
  const rec = (t, pad) => {
    const kids = childrenOf(t, 'attached');
    const link = getHref(t) ? ` LINK="${esc(getHref(t))}"` : '';
    if (!kids.length) return `${pad}<node TEXT="${esc(t.title ?? '')}"${link}/>\n`;
    return `${pad}<node TEXT="${esc(t.title ?? '')}"${link}>\n${kids.map(k => rec(k, pad + '  ')).join('')}${pad}</node>\n`;
  };
  return `<map version="1.0.1">\n${model.sheets.map(s => rec(s.rootTopic, '  ')).join('')}</map>\n`;
}

export function toCsv(model) {
  const q = (s) => `"${String(s ?? '').replace(/"/g, '""')}"`;
  const rows = [['sheet', 'depth', 'path', 'id', 'title', 'notes', 'labels', 'markers', 'href', 'parentId'].map(q).join(',')];
  for (const [si, sheet] of model.sheets.entries()) {
    for (const { t, ctx } of sheetLines(sheet)) {
      rows.push([sheet.title, ctx.depth, ctx.path, t.id, t.title ?? '', getNotes(t), getLabels(t).join(';'), getMarkers(t).join(';'), getHref(t) || '', ctx.parent?.id || ''].map(q).join(','));
    }
  }
  return '\ufeff' + rows.join('\r\n') + '\r\n';
}

export function toMermaid(model, { direction = 'mindmap' } = {}) {
  const sheet = model.sheets[0];
  const clean = (s) => String(s ?? '').replace(/[()[\]{}"#;]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 60);
  const out = ['mindmap', `  root((${clean(sheet.rootTopic.title)}))`];
  const rec = (t, d) => {
    for (const c of childrenOf(t, 'attached')) { out.push(`${'  '.repeat(d + 1)}${clean(c.title)}`); rec(c, d + 1); }
  };
  rec(sheet.rootTopic, 1);
  return out.join('\n') + '\n';
}

export function toHtml(model, { title = 'XMind 思维导图' } = {}) {
  const rec = (t) => {
    const kids = childrenOf(t, 'attached');
    const n = getNotes(t);
    const badges = [...getLabels(t).map(l => `<span class="label">${esc(l)}</span>`), ...getMarkers(t).map(m => `<span class="marker">${esc(m)}</span>`)].join('');
    const link = getHref(t) ? ` <a href="${esc(getHref(t))}" target="_blank" rel="noopener">↗</a>` : '';
    return `<li><details open><summary>${esc(t.title ?? '')}${badges}${link}</summary>${n ? `<div class="note">${esc(n).replace(/\n/g, '<br>')}</div>` : ''}${kids.length ? `<ul>${kids.map(rec).join('')}</ul>` : ''}</details></li>`;
  };
  const sheets = model.sheets.map((s, i) => `<section><h2>${esc(s.title || `画布 ${i + 1}`)}</h2><ul class="tree">${rec(s.rootTopic)}</ul></section>`).join('\n');
  return `<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"><title>${esc(title)}</title><style>
:root{color-scheme:light dark}body{font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;max-width:1100px;margin:32px auto;padding:0 20px;color:#20242c;background:#fafbfc}
@media(prefers-color-scheme:dark){body{background:#15181d;color:#e6e9ef}}h1{font-size:22px}section{margin:24px 0;padding:18px;border:1px solid #d8dde6;border-radius:12px;background:#fff}
@media(prefers-color-scheme:dark){section{background:#1c2027;border-color:#333b47}}.tree,.tree ul{list-style:none;padding-left:20px}.tree>li{padding-left:0}
details>summary{cursor:pointer;padding:3px 6px;border-radius:6px}details>summary:hover{background:#eef2f8}@media(prefers-color-scheme:dark){details>summary:hover{background:#2a313c}}
.note{margin:4px 0 8px 22px;padding:8px 12px;border-left:3px solid #4b8bf4;background:#f2f6fd;font-size:13px;color:#42506a}
@media(prefers-color-scheme:dark){.note{background:#222b38;color:#b9c6da}}.label,.marker{display:inline-block;margin-left:6px;padding:0 6px;font-size:11px;border-radius:9px;background:#e6f0ff;color:#2a63b8}
.marker{background:#fff1dc;color:#9a6512}a{color:#3b7ae0}
</style></head><body><h1>${esc(title)}</h1><p style="opacity:.65;font-size:13px">由 xmind-mcp 导出 · ${model.sheets.length} 个画布</p>${sheets}</body></html>\n`;
}

/** Self-contained SVG mind map (left-to-right tree). */
export function toSvg(model, { width = 1600, nodeWidth = 190, rowHeight = 34, fontSize = 13 } = {}) {
  const pad = 30, gapX = 70;
  const sheet = model.sheets[0];
  const nodes = [], edges = [];
  let leaf = 0, maxDepth = 0;
  const widthOf = (t) => Math.min(nodeWidth, Math.max(90, String(t.title ?? '').length * (fontSize * 0.95) + 26));
  const layout = (t, depth, parent) => {
    maxDepth = Math.max(maxDepth, depth);
    const node = { t, depth, x: pad + depth * (nodeWidth + gapX), y: 0, w: widthOf(t) };
    nodes.push(node);
    if (parent) edges.push({ from: parent, to: node });
    const kids = childrenOf(t, 'attached');
    if (!kids.length) { node.y = pad + leaf * rowHeight; leaf++; return node; }
    const cs = kids.map(k => layout(k, depth + 1, node));
    node.y = (cs[0].y + cs[cs.length - 1].y) / 2;
    return node;
  };
  layout(sheet.rootTopic, 0, null);
  const height = Math.max(240, pad * 2 + leaf * rowHeight);
  const totalW = Math.max(width, pad * 2 + (maxDepth + 1) * (nodeWidth + gapX));
  const colors = ['#2563eb', '#0891b2', '#7c3aed', '#db2777', '#ea580c', '#059669'];
  const path = (a, b) => { const x1 = a.x + a.w, y1 = a.y + rowHeight / 2 - 8, x2 = b.x, y2 = b.y + rowHeight / 2 - 8; const mx = (x1 + x2) / 2; return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`; };
  let s = `<svg xmlns="http://www.w3.org/2000/svg" width="${totalW}" height="${height}" viewBox="0 0 ${totalW} ${height}"><rect width="100%" height="100%" fill="#ffffff"/><style>text{font-family:system-ui,"Microsoft YaHei",sans-serif;font-size:${fontSize}px;fill:#1f2937}</style>\n`;
  for (const e of edges) s += `<path d="${path(e.from, e.to)}" fill="none" stroke="${colors[e.to.depth % colors.length]}" stroke-width="1.6" opacity=".55"/>\n`;
  for (const n of nodes) {
    const c = colors[n.depth % colors.length];
    const r = n.depth === 0 ? 10 : 7;
    s += `<g><rect x="${n.x}" y="${n.y - 8}" width="${n.w}" height="26" rx="${r}" fill="${n.depth === 0 ? c : '#ffffff'}" stroke="${c}" stroke-width="1.5"/>`;
    s += `<text x="${n.x + 10}" y="${n.y + 9}" fill="${n.depth === 0 ? '#ffffff' : '#1f2937'}">${esc(String(n.t.title ?? '').slice(0, 40))}</text></g>\n`;
  }
  return s + '</svg>\n';
}

/** Export dispatcher. Returns { text|buffer, ext, mime }. */
export function exportModel(model, format, opts = {}) {
  const f = String(format).toLowerCase();
  switch (f) {
    case 'markdown': case 'md': return { text: toMarkdown(model, opts), ext: 'md', mime: 'text/markdown' };
    case 'outline': case 'text': case 'indented': return { text: toIndented(model, opts), ext: 'txt', mime: 'text/plain' };
    case 'opml': return { text: toOpml(model), ext: 'opml', mime: 'text/x-opml' };
    case 'freemind': case 'mm': return { text: toFreeMind(model), ext: 'mm', mime: 'text/xml' };
    case 'csv': return { text: toCsv(model), ext: 'csv', mime: 'text/csv' };
    case 'mermaid': return { text: toMermaid(model, opts), ext: 'mmd', mime: 'text/plain' };
    case 'html': return { text: toHtml(model, opts), ext: 'html', mime: 'text/html' };
    case 'svg': return { text: toSvg(model, opts), ext: 'svg', mime: 'image/svg+xml' };
    case 'json': return { text: JSON.stringify({ sheets: model.sheets, exportedBy: 'xmind-mcp', exportedAt: new Date().toISOString() }, null, 2), ext: 'json', mime: 'application/json' };
    default: fail('UNSUPPORTED_EXPORT_FORMAT', `Unsupported export format "${format}"`, { supported: [...FORMATS, 'json'] });
  }
}

export const IMPORT_FORMATS = ['markdown', 'outline', 'opml', 'freemind', 'csv', 'json'];
export const EXPORT_FORMATS = ['markdown', 'outline', 'opml', 'freemind', 'csv', 'mermaid', 'html', 'svg', 'json'];
