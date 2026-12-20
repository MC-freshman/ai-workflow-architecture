// .xmind package I/O.
//   modern  : content.json (XMind Zen / 2020+ / 2021+ / 2023+)
//   xmind8  : content.xml + meta.xml + styles.xml + META-INF/manifest.xml (XMind 8, 2018)
//   both    : write real content.json AND real content.xml so either generation opens the file.
import fs from 'node:fs';
import { unzipSync, zipSync, strToU8, strFromU8 } from 'fflate';
import { XMLParser, XMLValidator } from 'fast-xml-parser';
import { fail, need, asArray, sha256, assertReadable } from './util.mjs';
import { newId, emptyTopic, emptySheet, getNotes, getLabels, getMarkers, getHref, setNotes, childrenOf, walk, idIndex } from './model.mjs';

const XMLNS_CONTENT = 'urn:xmind:xmap:xmlns:content:2.0';
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&apos;');

const xmlParser = new XMLParser({
  ignoreAttributes: false, attributeNamePrefix: '@_', removeNSPrefix: true,
  textNodeName: '#text', parseTagValue: false, parseAttributeValue: false, trimValues: true,
  isArray: (tag) => ['sheet', 'topic', 'topics', 'label', 'marker-ref', 'relationship', 'boundary', 'file-entry'].includes(tag),
});

function textOf(v) {
  if (v == null) return '';
  if (typeof v === 'string' || typeof v === 'number') return String(v);
  if (Array.isArray(v)) return v.map(textOf).join('');
  if (typeof v === 'object') {
    if ('#text' in v) return String(v['#text']);
    if (v.plain != null) return textOf(v.plain);
    if (v.content != null) return textOf(v.content);
  }
  return '';
}

// ---------------------------------------------------------------- READ

export function listEntries(buf) {
  const entries = unzipSync(new Uint8Array(buf));
  return Object.entries(entries).map(([name, data]) => ({ name, bytes: data.length })).sort((a, b) => a.name.localeCompare(b.name));
}

/** Read a .xmind from a Buffer/Uint8Array or a file path. */
export function readXmind(input) {
  const buf = (Buffer.isBuffer(input) || input instanceof Uint8Array) ? Buffer.from(input) : fs.readFileSync(assertReadable(input));
  let entries;
  try { entries = unzipSync(new Uint8Array(buf)); }
  catch (e) { fail('NOT_A_ZIP', `Cannot unzip .xmind package: ${e.message}. The file may be corrupted, encrypted, or not an XMind workbook.`); }
  const get = (n) => entries[n] ? strFromU8(entries[n]) : null;
  const names = Object.keys(entries);
  const hasJson = !!entries['content.json'];
  const hasXml = !!entries['content.xml'];
  need(hasJson || hasXml, 'NO_CONTENT', 'Neither content.json nor content.xml found in the package', { files: names });

  let sheets = [], xmlRaw = null, jsonRaw = null;
  if (hasJson) {
    jsonRaw = get('content.json');
    try { sheets = parseContentJson(jsonRaw); }
    catch (e) {
      if (!hasXml) fail('ENCRYPTED_OR_BAD_JSON', `content.json is not readable: ${e.message}. The file may be password-protected.`, { head: String(jsonRaw).slice(0, 120) });
      log('content.json unreadable, falling back to content.xml');
    }
  }
  if (!sheets.length && hasXml) {
    xmlRaw = get('content.xml');
    sheets = parseContentXml(xmlRaw);
  }
  need(sheets.length, 'EMPTY_WORKBOOK', 'The workbook contains no sheets');

  let metadata = null;
  for (const f of ['metadata.json', 'meta.xml']) {
    const raw = get(f);
    if (!raw) continue;
    if (f.endsWith('.json')) { try { metadata = JSON.parse(raw); } catch { /* keep null */ } }
    else metadata = { legacyMetaXml: raw.slice(0, 4000) };
    break;
  }
  const resources = names.filter(n => /^resources\//i.test(n) || /^attachments\//i.test(n) || /^Thumbnails\//i.test(n));
  return {
    model: { sheets },
    meta: {
      format: hasJson && sheets.length ? 'json' : 'xml', hasJson, hasXml, files: names,
      bytes: buf.length, sha256: sha256(buf), resources, metadata,
      legacyXmlBytes: xmlRaw?.length ?? 0, jsonBytes: jsonRaw?.length ?? 0,
    },
    entries,
  };
}

export function parseContentJson(raw) {
  const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
  const list = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.sheets) ? parsed.sheets : (parsed?.rootTopic ? [parsed] : []));
  return list.map((s, i) => {
    const sheet = { ...s };
    sheet.id = sheet.id || newId();
    sheet.title = sheet.title ?? `画布 ${i + 1}`;
    if (!sheet.rootTopic) sheet.rootTopic = emptyTopic('中心主题');
    if (!sheet.rootTopic.id) sheet.rootTopic.id = newId();
    if (!sheet.rootTopic.title) sheet.rootTopic.title = '中心主题';
    // Old/new XMind both use children.attached; detached floating topics may live on the sheet.
    if (Array.isArray(sheet.detached) && !sheet.detachedTopics) sheet.detachedTopics = sheet.detached;
    return sheet;
  });
}

export function parseContentXml(xml) {
  const check = XMLValidator.validate(xml);
  if (check !== true) fail('BAD_XML', `content.xml is not well-formed: ${check?.err?.msg || 'unknown error'}`);
  const doc = xmlParser.parse(xml);
  const root = doc['xmap-content'] ?? doc.content ?? doc;
  const rawSheets = asArray(root.sheet);
  need(rawSheets.length, 'NO_SHEETS', 'No <sheet> found in content.xml');
  return rawSheets.map((s, i) => {
    const firstTopic = asArray(s.topic)[0];
    need(firstTopic, 'NO_ROOT_TOPIC', `Sheet ${i} has no root <topic>`);
    const sheet = {
      id: s['@_id'] || newId(),
      title: textOf(s.title) || `画布 ${i + 1}`,
      rootTopic: xmlTopic(firstTopic),
    };
    if (s['@_theme']) sheet.theme = s['@_theme'];
    const rels = asArray(s.relationships?.relationship).map(r => {
      const o = { id: r['@_id'] || newId(), end1Id: r['@_end1'], end2Id: r['@_end2'] };
      if (textOf(r.title)) o.title = textOf(r.title);
      return o;
    }).filter(r => r.end1Id && r.end2Id);
    if (rels.length) sheet.relationships = rels;
    const bds = asArray(s.boundaries?.boundary).map(b => ({ id: b['@_id'] || newId(), range: b['@_range'] || '', title: textOf(b.title) }));
    if (bds.length) sheet.boundaries = bds;
    return sheet;
  });
}

function xmlTopic(node) {
  const t = { id: node['@_id'] || newId(), title: textOf(node.title) };
  if (node['@_structure-class']) t.structureClass = node['@_structure-class'];
  if (node['@_branch']) t.branch = node['@_branch'];
  if (node['@_href'] || node['@_xlink:href'] || node['@_href']) t.href = node['@_href'] || node['@_xlink:href'];
  const notes = node.notes;
  if (notes) {
    let n = textOf(notes.plain ?? notes);
    if (!n && notes.html) n = textOf(notes.html).replace(/<[^>]+>/g, ' ').trim();
    if (n) setNotes(t, n);
  }
  const labels = asArray(node.labels?.label).map(textOf).filter(Boolean);
  if (labels.length) t.labels = labels;
  const markers = asArray(node['marker-refs']?.['marker-ref']).map(m => m['@_marker-id'] || m['@_id']).filter(Boolean);
  if (markers.length) t.markers = markers.map(m => ({ markerId: m }));
  const groups = asArray(node.children?.topics);
  for (const g of groups) {
    const type = g['@_type'] || 'attached';
    const branch = type === 'summary' ? 'callout' : (type === 'detached' ? 'detached' : 'attached');
    const kids = asArray(g.topic).map(xmlTopic);
    if (!kids.length) continue;
    t.children = t.children || {};
    t.children[branch] = (t.children[branch] || []).concat(kids);
  }
  return t;
}

// ---------------------------------------------------------------- WRITE

/** Strip internal-only keys before serialising content.json. */
export function toContentJson(model) {
  return model.sheets.map(s => {
    const out = { ...s };
    delete out.detached; // internal alias
    return out;
  });
}

function topicToXml(t, depth = 0) {
  const p = '  '.repeat(depth);
  const attrs = [`id="${esc(t.id || newId())}"`];
  if (t.structureClass) attrs.push(`structure-class="${esc(t.structureClass)}"`);
  if (t.branch) attrs.push(`branch="${esc(t.branch)}"`);
  const href = getHref(t);
  if (href) attrs.push(`xlink:href="${esc(href)}"`);
  let s = `${p}<topic ${attrs.join(' ')}>\n`;
  s += `${p}  <title>${esc(t.title ?? '')}</title>\n`;
  const notes = getNotes(t);
  if (notes) s += `${p}  <notes><plain>${esc(notes)}</plain></notes>\n`;
  const labels = getLabels(t);
  if (labels.length) s += `${p}  <labels>${labels.map(l => `<label>${esc(l)}</label>`).join('')}</labels>\n`;
  const markers = getMarkers(t);
  if (markers.length) s += `${p}  <marker-refs>${markers.map(m => `<marker-ref marker-id="${esc(m)}"/>`).join('')}</marker-refs>\n`;
  const groups = [];
  for (const br of ['attached', 'detached', 'callout']) {
    const kids = childrenOf(t, br);
    if (!kids.length) continue;
    const type = br === 'callout' ? 'summary' : br;
    groups.push(`${p}    <topics type="${type}">\n${kids.map(k => topicToXml(k, depth + 3)).join('')}${p}    </topics>\n`);
  }
  if (groups.length) s += `${p}  <children>\n${groups.join('')}${p}  </children>\n`;
  s += `${p}</topic>\n`;
  return s;
}

export function toContentXml(model) {
  const sheets = model.sheets.map((s) => {
    let x = `  <sheet id="${esc(s.id || newId())}">\n`;
    x += `    <title>${esc(s.title ?? '画布')}</title>\n`;
    x += topicToXml(s.rootTopic, 2);
    for (const t of asArray(s.detachedTopics)) x += topicToXml(t, 2);
    const rels = asArray(s.relationships);
    if (rels.length) {
      x += `    <relationships>\n`;
      for (const r of rels) x += `      <relationship id="${esc(r.id || newId())}" end1="${esc(r.end1Id)}" end2="${esc(r.end2Id)}"${r.title ? ` title="${esc(r.title)}"` : ''}/>\n`;
      x += `    </relationships>\n`;
    }
    const bds = asArray(s.boundaries);
    if (bds.length) {
      x += `    <boundaries>\n`;
      for (const b of bds) x += `      <boundary id="${esc(b.id || newId())}" range="${esc(b.range || '')}"${b.title ? ` title="${esc(b.title)}"` : ''}/>\n`;
      x += `    </boundaries>\n`;
    }
    x += `  </sheet>\n`;
    return x;
  }).join('');
  return `<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<xmap-content xmlns="${XMLNS_CONTENT}" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:xhtml="http://www.w3.org/1999/xhtml" xmlns:svg="http://www.w3.org/2000/svg" xmlns:fo="http://www.w3.org/1999/XSL/Format" version="2.0">\n${sheets}</xmap-content>\n`;
}

const META_XML = () => `<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<meta xmlns="urn:xmind:xmap:xmlns:meta:2.0" version="2.0"><Author><Name>xmind-mcp</Name></Author><CreateTime>${new Date().toISOString()}</CreateTime></meta>\n`;
const STYLES_XML = `<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<xmap-styles xmlns="urn:xmind:xmap:xmlns:style:2.0" version="2.0"><styles/></xmap-styles>\n`;
const MODERN_STUB_XML = `<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<xmap-content xmlns="${XMLNS_CONTENT}" version="2.0"><sheet id="upgrade"><title>This file was created by a newer version of XMind</title><topic id="upgrade-root"><title>Please open this file with XMind 2020 or later (content.json)</title></topic></sheet></xmap-content>\n`;

function legacyManifest(includeJson) {
  const e = (p, m) => `  <manifest:file-entry manifest:full-path="${p}" manifest:media-type="${m}"/>\n`;
  let s = `<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">\n`;
  s += e('/', 'application/vnd.xmind.workbook');
  s += e('content.xml', 'text/xml');
  if (includeJson) { s += e('content.json', 'application/json'); s += e('metadata.json', 'application/json'); s += e('manifest.json', 'application/json'); }
  s += e('META-INF/', '');
  s += e('META-INF/manifest.xml', 'text/xml');
  s += e('meta.xml', 'text/xml');
  s += e('styles.xml', 'text/xml');
  s += `</manifest:manifest>\n`;
  return s;
}

/**
 * Build a .xmind ZIP.
 * format: 'both' (default) | 'modern' | 'xmind8'
 */
export function writeXmind(model, { format = 'both', meta = {} } = {}) {
  need(['both', 'modern', 'xmind8'].includes(format), 'BAD_FORMAT', `format must be both | modern | xmind8, got ${format}`);
  need(model?.sheets?.length, 'EMPTY_MODEL', 'Model has no sheets to write');
  const files = {};
  const put = (n, text) => { files[n] = strToU8(text); };
  const contentJson = JSON.stringify(toContentJson(model));
  const contentXml = toContentXml(model);

  if (format !== 'xmind8') {
    put('content.json', contentJson);
    put('metadata.json', JSON.stringify({
      creator: { name: 'xmind-mcp', version: '1.0.0' },
      activeSheetId: model.sheets[0]?.id,
      dataStructureVersion: '2',
      ...meta.metadata,
    }));
    const entries = { 'content.json': {}, 'metadata.json': {}, 'content.xml': {} };
    put('manifest.json', JSON.stringify({ 'file-entries': entries }));
    put('content.xml', format === 'both' ? contentXml : MODERN_STUB_XML);
    put('META-INF/manifest.xml', legacyManifest(true));
    put('meta.xml', META_XML());
    put('styles.xml', STYLES_XML);
  } else {
    put('content.xml', contentXml);
    put('META-INF/manifest.xml', legacyManifest(false));
    put('meta.xml', META_XML());
    put('styles.xml', STYLES_XML);
  }
  for (const [k, v] of Object.entries(meta.extraFiles || {})) put(k, typeof v === 'string' ? v : JSON.stringify(v));
  return Buffer.from(zipSync(files, { level: 6 }));
}

/** Structural validation of a package buffer. */
export function validateXmind(buf) {
  const issues = [];
  let parsed = null;
  try {
    parsed = readXmind(buf);
  } catch (e) { return { valid: false, issues: [{ level: 'error', code: e.code || 'READ_FAILED', message: e.message }], files: [] }; }
  const { model, meta, entries } = parsed;
  if (!meta.hasJson && !meta.hasXml) issues.push({ level: 'error', code: 'NO_CONTENT', message: 'No content file' });
  for (const [i, sheet] of model.sheets.entries()) {
    const ids = new Map();
    walk(sheet, (t, ctx) => {
      if (!t.id) issues.push({ level: 'error', code: 'MISSING_ID', message: `Sheet ${i} topic at path "${ctx.path}" has no id` });
      else if (ids.has(t.id)) issues.push({ level: 'error', code: 'DUPLICATE_ID', message: `Duplicate topic id ${t.id} in sheet ${i}` });
      else ids.set(t.id, true);
      if (typeof t.title !== 'string') issues.push({ level: 'warning', code: 'MISSING_TITLE', message: `Topic ${t.id} has no title` });
    });
    for (const r of asArray(sheet.relationships)) {
      if (!ids.has(r.end1Id)) issues.push({ level: 'error', code: 'DANGLING_RELATIONSHIP', message: `Relationship ${r.id} references missing end1Id ${r.end1Id}` });
      if (!ids.has(r.end2Id)) issues.push({ level: 'error', code: 'DANGLING_RELATIONSHIP', message: `Relationship ${r.id} references missing end2Id ${r.end2Id}` });
    }
  }
  if (meta.hasXml) {
    const raw = entries['content.xml'] ? strFromU8(entries['content.xml']) : '';
    const v = XMLValidator.validate(raw);
    if (v !== true) issues.push({ level: 'error', code: 'BAD_XML', message: `content.xml invalid: ${v?.err?.msg || ''}` });
  }
  return {
    valid: !issues.some(x => x.level === 'error'),
    format: meta.format, files: meta.files, bytes: meta.bytes, sha256: meta.sha256,
    sheets: model.sheets.length, issues,
  };
}
