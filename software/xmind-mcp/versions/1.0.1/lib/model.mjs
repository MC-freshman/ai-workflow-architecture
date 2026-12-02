// Unified in-memory mind-map model.
// Strategy: keep the native XMind content.json object graph intact (so notes/markers/styles/
// boundaries are never lost on round-trip) and expose view/operation helpers over it.
// Topics read from legacy XMind 8 content.xml are converted into the same shape.
import crypto from 'node:crypto';
import { fail, need, asArray, clamp } from './util.mjs';

export const newId = () => crypto.randomBytes(13).toString('hex');
export const clone = (o) => structuredClone(o);
const BRANCHES = ['attached', 'detached', 'callout'];

// ---------------------------------------------------------------- constructors

export function getNotes(topic) {
  const n = topic?.notes;
  if (!n) return '';
  if (typeof n === 'string') return n;
  if (typeof n.plain === 'string') return n.plain;
  if (n.plain?.content != null) return String(n.plain.content);
  if (typeof n.content === 'string') return n.content;
  if (n.html?.content) return String(n.html.content).replace(/<[^>]+>/g, ' ').trim();
  return '';
}
export function setNotes(topic, text) {
  const s = String(text ?? '');
  if (!s) { delete topic.notes; return topic; }
  // Preserve existing rich shape when possible, else use the modern XMind shape.
  if (topic.notes && typeof topic.notes === 'object' && !Array.isArray(topic.notes)) {
    if (topic.notes.plain && typeof topic.notes.plain === 'object') topic.notes.plain.content = s;
    else if ('content' in topic.notes) topic.notes.content = s;
    else topic.notes.plain = { content: s };
  } else topic.notes = { plain: { content: s } };
  return topic;
}
export function getLabels(topic) {
  return asArray(topic?.labels).map(l => typeof l === 'string' ? l : (l?.content ?? l?.title ?? '')).filter(Boolean);
}
export function getMarkers(topic) {
  return asArray(topic?.markers).map(m => typeof m === 'string' ? m : (m?.markerId ?? m?.id ?? '')).filter(Boolean);
}
export function getHref(topic) {
  const h = topic?.href;
  if (!h) return null;
  if (typeof h === 'string') return h;
  return h.url ?? h.href ?? null;
}

export function emptyTopic(title = '中心主题', spec = {}) {
  const t = { id: spec.id || newId(), title: String(title ?? '') };
  if (spec.notes) setNotes(t, spec.notes);
  if (spec.labels?.length) t.labels = spec.labels.map(String);
  if (spec.markers?.length) t.markers = spec.markers.map(m => typeof m === 'string' ? { markerId: m } : m);
  if (spec.href) t.href = String(spec.href);
  if (spec.image) t.image = typeof spec.image === 'string' ? { src: spec.image } : spec.image;
  if (spec.structureClass) t.structureClass = spec.structureClass;
  if (spec.branch === 'folded') t.branch = 'folded';
  if (spec.style) t.style = spec.style;
  return t;
}

/** Recursively build a topic tree from a scalar / object / nested array spec. */
export function buildTopic(spec) {
  if (typeof spec === 'string' || typeof spec === 'number') return emptyTopic(String(spec));
  if (Array.isArray(spec)) return spec.map(buildTopic);
  need(spec && typeof spec === 'object', 'BAD_TOPIC_SPEC', 'topic spec must be a string, array or object');
  const t = emptyTopic(spec.title ?? spec.topic ?? '', spec);
  const kids = spec.children ?? spec.topics ?? spec.attached;
  if (kids != null) {
    const arr = Array.isArray(kids) ? kids : (kids.attached ?? kids.detached ?? []);
    for (const k of arr) {
      const built = buildTopic(k);
      for (const one of asArray(built)) childrenOf(t, 'attached', true).push(one);
    }
  }
  if (spec.detached?.length) t.children = t.children || {}, (t.children.detached = spec.detached.map(buildTopic));
  if (spec.callout?.length) t.children = t.children || {}, (t.children.callout = spec.callout.map(buildTopic));
  return t;
}

export function emptySheet(title = '画布 1', rootTitle = '中心主题') {
  return { id: newId(), title: String(title), rootTopic: emptyTopic(rootTitle), relationships: [] };
}

export function childrenOf(topic, branch = 'attached', create = false) {
  need(BRANCHES.includes(branch), 'BAD_BRANCH', `branch must be one of ${BRANCHES.join(', ')}`);
  const arr = topic?.children?.[branch];
  if (Array.isArray(arr)) return arr;
  if (!create) return [];
  topic.children = topic.children || {};
  topic.children[branch] = [];
  return topic.children[branch];
}

export function rootsOf(sheet) {
  const out = [];
  if (sheet?.rootTopic) out.push(sheet.rootTopic);
  for (const d of asArray(sheet?.detachedTopics)) out.push(d);
  return out;
}

// ---------------------------------------------------------------- traversal

/**
 * Depth-first walk. fn(topic, ctx) where ctx =
 * { depth, parent, branch, index, path, sheet, rootId }.
 * path is a dotted index path relative to the root topic (root = '' ).
 */
export function walk(sheet, fn, { includeDetached = true } = {}) {
  const roots = rootsOf(sheet);
  let rootIndex = 0;
  for (const root of roots) {
    const rec = (topic, depth, parent, branch, index, path) => {
      const ctx = { depth, parent, branch, index, path, sheet, rootId: root.id, rootIndex };
      if (fn(topic, ctx) === false) return false;
      for (const br of BRANCHES) {
        if (br !== 'attached' && !includeDetached) continue;
        const list = childrenOf(topic, br);
        for (let i = 0; i < list.length; i++) {
          const childPath = path ? `${path}.${i}` : String(i);
          if (rec(list[i], depth + 1, topic, br, i, childPath) === false) return false;
        }
      }
      return true;
    };
    if (rec(root, 0, null, 'root', rootIndex, '') === false) break;
    rootIndex++;
  }
}

export function allTopics(sheet) {
  const out = [];
  walk(sheet, (t, ctx) => { out.push({ topic: t, ...ctx }); });
  return out;
}

export const idIndex = (sheet) => {
  const m = new Map();
  walk(sheet, (t, ctx) => { if (t.id && !m.has(t.id)) m.set(t.id, { topic: t, ...ctx }); });
  return m;
};

// ---------------------------------------------------------------- references

/**
 * Resolve a topic reference:
 *   "#<id>" / "id:<id>"        exact id
 *   "@0.2.1" / "@root.0.2"     dotted index path from root
 *   "/A/B"                     title path from root
 *   "A"                        exact title, then case-insensitive substring
 *   { id } / { path } / { title }
 * Returns the first match plus { matchCount }, or { all: [...] } when opts.all.
 */
export function findTopic(sheet, ref, opts = {}) {
  need(ref != null, 'MISSING_REF', 'A topic reference is required');
  const entries = allTopics(sheet);
  let mode = ref === '' ? 'path' : 'title', value = ref === '' ? '' : String(ref);
  if (ref === '') {
    // empty reference = root topic
  } else if (typeof ref === 'object') {
    if (ref.id) { mode = 'id'; value = String(ref.id); }
    else if (ref.path != null) { mode = 'path'; value = String(ref.path); }
    else if (ref.title != null) { mode = 'title'; value = String(ref.title); }
  } else {
    if (value.startsWith('#') || value.toLowerCase().startsWith('id:')) { mode = 'id'; value = value.replace(/^#/, '').replace(/^id:/i, ''); }
    else if (value.startsWith('@')) { mode = 'path'; value = value.slice(1).replace(/^root\.?/i, ''); }
    else if (value.startsWith('/')) { mode = 'titlePath'; value = value.slice(1); }
  }
  let hits = [];
  if (mode === 'id') hits = entries.filter(e => e.topic.id === value);
  else if (mode === 'path') hits = entries.filter(e => (e.path || 'root') === value || (value === '' && e.path === ''));
  else if (mode === 'titlePath') {
    const parts = value.split('/').map(s => s.trim()).filter(Boolean);
    hits = entries.filter(e => {
      let cur = e, i = parts.length - 1;
      if (String(cur.topic.title ?? '').trim() !== parts[i]) return false;
      i--;
      while (i >= 0 && cur.parent) {
        const parentEntry = entries.find(x => x.topic === cur.parent);
        if (!parentEntry) return false;
        if (String(cur.parent.title ?? '').trim() !== parts[i]) return false;
        cur = parentEntry; i--;
      }
      return i < 0;
    });
  } else {
    const ci = opts.caseSensitive ? '' : 'i';
    const re = new RegExp(`^${escapeRe(value)}$`, ci);
    hits = entries.filter(e => re.test(String(e.topic.title ?? '')));
    if (!hits.length) {
      const loose = new RegExp(escapeRe(value), ci);
      hits = entries.filter(e => loose.test(String(e.topic.title ?? '')));
    }
  }
  if (opts.all) return { all: hits, mode, value, matchCount: hits.length };
  if (!hits.length) fail('TOPIC_NOT_FOUND', `No topic matched "${ref}" (mode=${mode})`, { ref, mode, value });
  return { ...hits[0], mode, value, matchCount: hits.length };
}

export const escapeRe = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

export function topicBrief(t, ctx = {}) {
  return {
    id: t.id, title: t.title ?? '', path: ctx.path ?? null, depth: ctx.depth ?? null,
    childCount: childrenOf(t, 'attached').length,
    notes: getNotes(t) ? getNotes(t).slice(0, 120) : undefined,
    labels: getLabels(t).length ? getLabels(t) : undefined,
    markers: getMarkers(t).length ? getMarkers(t) : undefined,
    href: getHref(t) || undefined,
  };
}

// ---------------------------------------------------------------- mutations

export function addChild(sheet, parentRef, spec, opts = {}) {
  const p = findTopic(sheet, parentRef);
  const branch = opts.branch || 'attached';
  const list = childrenOf(p.topic, branch, true);
  const built = asArray(buildTopic(spec));
  const at = opts.position == null ? list.length : clamp(opts.position, 0, list.length, list.length);
  list.splice(at, 0, ...built);
  return { parent: p.topic.id, added: built.map(t => t.id), count: built.length, position: at };
}

export function updateTopic(sheet, ref, patch) {
  const p = findTopic(sheet, ref);
  const t = p.topic;
  need(patch && typeof patch === 'object', 'BAD_PATCH', 'patch must be an object');
  if ('title' in patch) t.title = String(patch.title ?? '');
  if ('notes' in patch) setNotes(t, patch.notes);
  if ('labels' in patch) t.labels = asArray(patch.labels).map(String);
  if ('markers' in patch) t.markers = asArray(patch.markers).map(m => typeof m === 'string' ? { markerId: m } : m);
  if ('href' in patch) { if (patch.href) t.href = String(patch.href); else delete t.href; }
  if ('image' in patch) { if (patch.image) t.image = typeof patch.image === 'string' ? { src: patch.image } : patch.image; else delete t.image; }
  if ('structureClass' in patch) t.structureClass = patch.structureClass || undefined;
  if ('folded' in patch) { if (patch.folded) t.branch = 'folded'; else delete t.branch; }
  if ('style' in patch) t.style = patch.style || undefined;
  for (const k of ['title', 'notes', 'labels', 'markers', 'href', 'image', 'structureClass', 'folded', 'style']) delete patch[k];
  for (const [k, v] of Object.entries(patch)) t[k] = v; // allow native XMind fields pass-through
  return topicBrief(t, p);
}

export function collectSubtreeIds(topic) {
  const ids = [];
  const rec = (t) => { ids.push(t.id); for (const br of BRANCHES) for (const c of childrenOf(t, br)) rec(c); };
  rec(topic);
  return ids;
}

export function deleteTopic(sheet, ref) {
  const p = findTopic(sheet, ref);
  if (!p.parent) fail('CANNOT_DELETE_ROOT', 'Cannot delete the root topic; use xmind_update_topic to rename it.', { id: p.topic.id });
  const list = childrenOf(p.parent, p.branch, true);
  const idx = list.indexOf(p.topic);
  if (idx < 0) fail('INTERNAL_ERROR', 'Topic not found in its parent branch');
  list.splice(idx, 1);
  const ids = new Set(collectSubtreeIds(p.topic));
  if (Array.isArray(sheet.relationships)) sheet.relationships = sheet.relationships.filter(r => !ids.has(r.end1Id) && !ids.has(r.end2Id));
  if (Array.isArray(sheet.boundaries)) sheet.boundaries = sheet.boundaries.filter(b => !ids.has(b.range?.replace?.(/[( )]/g, '').split(',')[0]));
  return { deleted: p.topic.id, title: p.topic.title, subtreeSize: ids.size, remainingSiblings: list.length };
}

function isDescendant(ancestor, candidate) {
  for (const br of BRANCHES) for (const c of childrenOf(ancestor, br)) {
    if (c === candidate || isDescendant(c, candidate)) return true;
  }
  return false;
}

export function moveTopic(sheet, ref, newParentRef, opts = {}) {
  const p = findTopic(sheet, ref);
  if (!p.parent) fail('CANNOT_MOVE_ROOT', 'Cannot move the root topic');
  const np = findTopic(sheet, newParentRef);
  if (np.topic === p.topic || isDescendant(p.topic, np.topic)) fail('CYCLE', 'Cannot move a topic into itself or its own descendant');
  const oldList = childrenOf(p.parent, p.branch, true);
  oldList.splice(oldList.indexOf(p.topic), 1);
  const branch = opts.branch || 'attached';
  const list = childrenOf(np.topic, branch, true);
  const at = opts.position == null ? list.length : clamp(opts.position, 0, list.length, list.length);
  list.splice(at, 0, p.topic);
  return { moved: p.topic.id, from: p.parent.id, to: np.topic.id, position: at };
}

export function copyTopic(sheet, ref, newParentRef, opts = {}) {
  const p = findTopic(sheet, ref);
  const np = findTopic(sheet, newParentRef);
  const copy = clone(p.topic);
  const remap = new Map();
  const reid = (t) => { const old = t.id; t.id = newId(); remap.set(old, t.id); for (const br of BRANCHES) for (const c of childrenOf(t, br)) reid(c); };
  if (!opts.keepIds) reid(copy);
  const list = childrenOf(np.topic, opts.branch || 'attached', true);
  const at = opts.position == null ? list.length : clamp(opts.position, 0, list.length, list.length);
  list.splice(at, 0, copy);
  return { copied: p.topic.id, newId: copy.id, to: np.topic.id, position: at, remapped: remap.size };
}

export function addRelationship(sheet, fromRef, toRef, title = '') {
  const a = findTopic(sheet, fromRef), b = findTopic(sheet, toRef);
  sheet.relationships = Array.isArray(sheet.relationships) ? sheet.relationships : [];
  const rel = { id: newId(), end1Id: a.topic.id, end2Id: b.topic.id };
  if (title) rel.title = String(title);
  sheet.relationships.push(rel);
  return rel;
}
export function addBoundary(sheet, fromRef, toRef, title = '') {
  const a = findTopic(sheet, fromRef), b = findTopic(sheet, toRef);
  sheet.boundaries = Array.isArray(sheet.boundaries) ? sheet.boundaries : [];
  const bd = { id: newId(), range: `(${a.topic.id},${b.topic.id})` };
  if (title) bd.title = String(title);
  sheet.boundaries.push(bd);
  return bd;
}
export function addSummary(sheet, parentRef, fromRef, toRef, title = '摘要') {
  const p = findTopic(sheet, parentRef), a = findTopic(sheet, fromRef), b = findTopic(sheet, toRef);
  p.topic.summaries = Array.isArray(p.topic.summaries) ? p.topic.summaries : [];
  const sm = { id: newId(), range: `(${a.topic.id},${b.topic.id})`, topicId: newId() };
  p.topic.summaries.push(sm);
  const st = emptyTopic(title); st.id = sm.topicId;
  childrenOf(p.topic, 'callout', true).push(st);
  return sm;
}
export function removeRelation(sheet, id, kind = 'relationships') {
  const arr = sheet?.[kind];
  if (!Array.isArray(arr)) fail('NOT_FOUND', `No ${kind} list in sheet`);
  const i = arr.findIndex(x => x.id === id);
  if (i < 0) fail('NOT_FOUND', `${kind} item not found: ${id}`);
  arr.splice(i, 1);
  return { removed: id, kind };
}

// ---------------------------------------------------------------- queries

export function search(sheet, query, opts = {}) {
  need(typeof query === 'string' && query.length, 'BAD_QUERY', 'query must be a non-empty string');
  const fields = opts.fields?.length ? opts.fields : ['title', 'notes', 'labels', 'markers', 'href'];
  const limit = clamp(opts.limit, 1, 2000, 100);
  let test;
  if (opts.regex) { try { test = new RegExp(query, opts.caseSensitive ? '' : 'i'); } catch (e) { fail('BAD_REGEX', `Invalid regex: ${e.message}`); } }
  else { const q = opts.caseSensitive ? query : query.toLowerCase(); test = (s) => (opts.caseSensitive ? s : s.toLowerCase()).includes(q); }
  const testStr = (s) => typeof test === 'function' ? test(s) : test.test(s);
  const out = [];
  walk(sheet, (t, ctx) => {
    if (out.length >= limit) return false;
    const values = {
      title: String(t.title ?? ''), notes: getNotes(t), labels: getLabels(t).join(' '),
      markers: getMarkers(t).join(' '), href: getHref(t) || '',
    };
    for (const f of fields) {
      if (!(f in values)) continue;
      if (values[f] && testStr(values[f])) {
        out.push({ field: f, ...topicBrief(t, ctx), snippet: values[f].slice(0, 200) });
        break;
      }
    }
  });
  return out;
}

export function stats(sheet) {
  const s = { topics: 0, maxDepth: 0, attached: 0, detached: 0, callout: 0, notes: 0, labels: 0, markers: 0, links: 0, images: 0, words: 0, relationships: 0, boundaries: 0, summaries: 0, markersByType: {} };
  walk(sheet, (t, ctx) => {
    s.topics++;
    s.maxDepth = Math.max(s.maxDepth, ctx.depth);
    if (ctx.branch === 'attached') s.attached++;
    if (ctx.branch === 'detached') s.detached++;
    if (ctx.branch === 'callout') s.callout++;
    if (getNotes(t)) s.notes++;
    s.labels += getLabels(t).length;
    for (const m of getMarkers(t)) { s.markers++; s.markersByType[m] = (s.markersByType[m] || 0) + 1; }
    if (getHref(t)) s.links++;
    if (t.image) s.images++;
    s.words += String(t.title ?? '').split(/\s+|(?=[\u4e00-\u9fff])/).filter(Boolean).length + getNotes(t).length;
    s.summaries += asArray(t.summaries).length;
  });
  s.relationships = asArray(sheet.relationships).length;
  s.boundaries = asArray(sheet.boundaries).length;
  return s;
}

export function toFlat(sheet) {
  const out = [];
  walk(sheet, (t, ctx) => {
    out.push({ ...topicBrief(t, ctx), branch: ctx.branch, parentId: ctx.parent?.id ?? null, notes: getNotes(t) || undefined, labels: getLabels(t), markers: getMarkers(t) });
  });
  return out;
}

export function toOutline(sheet, { maxDepth = Infinity, withMeta = false, indent = '  ' } = {}) {
  const lines = [];
  walk(sheet, (t, ctx) => {
    if (ctx.depth > maxDepth) return;
    const prefix = indent.repeat(ctx.depth);
    const metas = withMeta ? [
      getLabels(t).length ? ` [${getLabels(t).join(', ')}]` : '',
      getMarkers(t).length ? ` {${getMarkers(t).join(',')}}` : '',
      getHref(t) ? ` -> ${getHref(t)}` : '',
    ].join('') : '';
    lines.push(`${prefix}- ${t.title ?? ''}${metas}`);
    const n = getNotes(t);
    if (n) lines.push(`${prefix}  > ${n.replace(/\n/g, `\n${prefix}  > `)}`);
  });
  return lines.join('\n');
}

// ---------------------------------------------------------------- diff / merge

export function diff(a, b) {
  const snap = (sheet) => {
    const m = new Map();
    walk(sheet, (t, ctx) => { m.set(t.id, { title: String(t.title ?? ''), notes: getNotes(t), parentId: ctx.parent?.id ?? null, path: ctx.path, labels: getLabels(t).join('|'), markers: getMarkers(t).join('|') }); });
    return m;
  };
  const A = snap(a), B = snap(b);
  const added = [], removed = [], changed = [], moved = [];
  for (const [id, v] of B) if (!A.has(id)) added.push({ id, ...v });
  for (const [id, v] of A) if (!B.has(id)) removed.push({ id, ...v });
  for (const [id, v] of B) {
    const old = A.get(id);
    if (!old) continue;
    const fields = ['title', 'notes', 'labels', 'markers'].filter(k => old[k] !== v[k]);
    if (fields.length) changed.push({ id, title: v.title, fields, before: Object.fromEntries(fields.map(k => [k, old[k]])), after: Object.fromEntries(fields.map(k => [k, v[k]])) });
    if (old.parentId !== v.parentId) moved.push({ id, title: v.title, from: old.parentId, to: v.parentId });
  }
  return { added, removed, changed, moved, summary: { added: added.length, removed: removed.length, changed: changed.length, moved: moved.length } };
}

export function merge(sheetTarget, sheetSource, { parentRef = null, strategy = 'append', keepIds = false } = {}) {
  const parent = parentRef ? findTopic(sheetTarget, parentRef).topic : sheetTarget.rootTopic;
  const list = childrenOf(parent, 'attached', true);
  const src = childrenOf(sheetSource.rootTopic, 'attached');
  let appended = 0, skipped = 0;
  for (const child of src) {
    if (strategy === 'byTitle' && list.some(x => x.title === child.title)) { skipped++; continue; }
    const c = clone(child);
    if (!keepIds) { const rec = (t) => { t.id = newId(); for (const br of BRANCHES) for (const k of childrenOf(t, br)) rec(k); }; rec(c); }
    list.push(c); appended++;
  }
  return { appended, skipped, parentId: parent.id, total: list.length };
}

export function sheetSummary(sheet, index = 0) {
  const s = stats(sheet);
  return { index, id: sheet.id, title: sheet.title ?? '', rootTitle: sheet.rootTopic?.title ?? '', topics: s.topics, maxDepth: s.maxDepth, relationships: s.relationships };
}
