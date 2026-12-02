// V6: cross-round evidence index. Six bindings are required before any byte reuse:
// config, release versions, adapter, environment, capability probe and shared resources.
// A different platform, a changed key, missing bytes or tampered bytes never classify as reused.
import fs from 'node:fs';
import path from 'node:path';
import {sha256} from '../../core/hash.mjs';
import {stableJson} from '../../core/json.mjs';

export const EVIDENCE_BINDING_FIELDS = Object.freeze([
  'configSha256', 'versionsSha256', 'adapterSha256', 'environmentSha256', 'probeSha256', 'resourceSha256'
]);
const SAFE_PLATFORM = /^[a-z0-9][a-z0-9-]{0,63}$/;
const INDEX_SCHEMA = 'ai-manager-evidence-index/v1';
const INDEX_RELATIVE = 'architecture-manager/runtime/evidence-index.json';

function validHex(value) { return typeof value === 'string' && /^[a-f0-9]{64}$/.test(value); }
function safePlatform(value) { return typeof value === 'string' && SAFE_PLATFORM.test(value); }
function inside(root, file) {
  try {
    const target = path.resolve(file);
    const relative = path.relative(path.resolve(root), target);
    return relative && !relative.startsWith('..') && !path.isAbsolute(relative);
  } catch { return false; }
}

function bindingComplete(binding) {
  return !!binding && EVIDENCE_BINDING_FIELDS.every((field) => validHex(binding[field]));
}

function changedFields(previous, current) {
  return EVIDENCE_BINDING_FIELDS.filter((field) => previous?.[field] !== current?.[field]);
}

export function classifyEvidenceReuse({root, platformId, previous, current}) {
  if (!previous) return {state: 'fresh', platformId, changed: [], source: null};
  if (!safePlatform(platformId) || previous.platformId !== platformId) {
    return {state: 'invalidated', platformId, changed: [], source: previous.source || null, reason: 'EVIDENCE_PLATFORM_MISMATCH'};
  }
  if (!bindingComplete(previous.binding) || !bindingComplete(current)) {
    return {state: 'invalidated', platformId, changed: [], source: previous.source || null, reason: 'EVIDENCE_BINDING_INCOMPLETE'};
  }
  const changed = changedFields(previous.binding, current);
  if (changed.length > 0) return {state: 'invalidated', platformId, changed, source: previous.source || null, reason: 'EVIDENCE_BINDING_CHANGED'};
  if (!previous.evidencePath || !inside(root, previous.evidencePath)) {
    return {state: 'missing', platformId, changed: [], source: previous.source || null, reason: 'EVIDENCE_MISSING'};
  }
  try {
    const bytes = fs.readFileSync(previous.evidencePath);
    if (!fs.statSync(previous.evidencePath).isFile() || sha256(bytes) !== previous.evidenceSha256) {
      return {state: 'invalid', platformId, changed: [], source: previous.source || null, reason: 'EVIDENCE_HASH_MISMATCH'};
    }
  } catch {
    return {state: 'missing', platformId, changed: [], source: previous.source || null, reason: 'EVIDENCE_MISSING'};
  }
  return {state: 'reused', platformId, changed: [], source: previous.source || null};
}

function indexPath(root) { return path.join(path.resolve(root), INDEX_RELATIVE); }

export function readEvidenceIndex(root) {
  const file = indexPath(root);
  try {
    const value = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (value?.schema !== INDEX_SCHEMA || typeof value.entries !== 'object' || Array.isArray(value.entries)) return {present: true, schema: INDEX_SCHEMA, entries: {}, corrupt: true};
    const entries = {};
    for (const [platformId, entry] of Object.entries(value.entries)) {
      if (!safePlatform(platformId) || !entry || entry.platformId !== platformId || !bindingComplete(entry.binding)) continue;
      entries[platformId] = {
        platformId,
        binding: Object.fromEntries(EVIDENCE_BINDING_FIELDS.map((field) => [field, entry.binding[field]])),
        state: ['fresh', 'reused', 'invalidated', 'missing', 'invalid'].includes(entry.state) ? entry.state : 'invalid',
        source: typeof entry.source === 'string' ? entry.source : null,
        evidencePath: typeof entry.evidencePath === 'string' ? entry.evidencePath : null,
        evidenceSha256: validHex(entry.evidenceSha256) ? entry.evidenceSha256 : null,
        checkedAt: typeof entry.checkedAt === 'string' ? entry.checkedAt : null
      };
    }
    return {present: true, schema: INDEX_SCHEMA, updatedAt: value.updatedAt || null, entries, corrupt: false};
  } catch {
    return {present: false, schema: INDEX_SCHEMA, entries: {}, corrupt: false};
  }
}

export function recordEvidence(root, value) {
  if (!value || !safePlatform(value.platformId)) throw new Error('EVIDENCE_PLATFORM_INVALID');
  if (!bindingComplete(value.binding)) throw new Error('EVIDENCE_BINDING_INCOMPLETE');
  if (value.evidencePath) {
    if (!inside(root, value.evidencePath) || !path.resolve(value.evidencePath).startsWith(path.join(path.resolve(root), value.platformId) + path.sep)) {
      throw new Error('EVIDENCE_PLATFORM_PATH_MISMATCH');
    }
    if (!validHex(value.evidenceSha256) || sha256(fs.readFileSync(value.evidencePath)) !== value.evidenceSha256) throw new Error('EVIDENCE_HASH_MISMATCH');
  } else if (['reused', 'invalid', 'missing'].includes(value.state)) {
    throw new Error('EVIDENCE_BYTES_REQUIRED');
  }
  const previous = readEvidenceIndex(root).entries;
  const entry = {
    platformId: value.platformId,
    binding: Object.fromEntries(EVIDENCE_BINDING_FIELDS.map((field) => [field, value.binding[field]])),
    state: value.state,
    source: value.source || null,
    evidencePath: value.evidencePath || null,
    evidenceSha256: value.evidenceSha256 || null,
    checkedAt: value.checkedAt || new Date().toISOString()
  };
  const entries = {...previous, [value.platformId]: entry};
  const payload = {schema: INDEX_SCHEMA, updatedAt: new Date().toISOString(), entries};
  const file = indexPath(root);
  fs.mkdirSync(path.dirname(file), {recursive: true});
  const temp = `${file}.tmp-${process.pid}-${Date.now()}`;
  fs.writeFileSync(temp, stableJson(payload));
  fs.renameSync(temp, file);
  return payload;
}

export function summarizeEvidenceIndex(root) {
  const index = readEvidenceIndex(root);
  const rows = Object.values(index.entries).sort((a, b) => a.platformId.localeCompare(b.platformId));
  const counts = {fresh: 0, reused: 0, invalidated: 0, missing: 0, invalid: 0};
  for (const row of rows) counts[row.state] = (counts[row.state] || 0) + 1;
  return {
    schema: 'manager-evidence-reuse/v1',
    present: index.present,
    corrupt: index.corrupt,
    updatedAt: index.updatedAt || null,
    counts,
    entries: rows.map((row) => ({
      platformId: row.platformId,
      state: row.state,
      source: row.source,
      checkedAt: row.checkedAt,
      evidenceSha256: row.evidenceSha256
    }))
  };
}
