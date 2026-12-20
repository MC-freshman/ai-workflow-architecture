import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const DEFAULT_TTL_MS = 5 * 60 * 1000;
const STATE_SCHEMA = 'ai-mcp-plan/v1';
const AUDIT_SCHEMA = 'ai-mcp-audit/v1';
const PLAN_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

function stable(value) {
  if (Array.isArray(value)) return '[' + value.map(stable).join(',') + ']';
  if (value && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map((key) => JSON.stringify(key) + ':' + stable(value[key])).join(',') + '}';
  }
  return JSON.stringify(value);
}

function hash(value) { return crypto.createHash('sha256').update(value).digest('hex'); }
function digest(value) { return hash(typeof value === 'string' ? value : stable(value)); }

function fail(code, message) {
  const error = new Error(message || code);
  error.code = code;
  return error;
}

function root() {
  const value = process.env.ARCH_WORKSPACE_ROOT || '';
  if (!value) throw fail('ARCH_WORKSPACE_ROOT_REQUIRED', 'Set ARCH_WORKSPACE_ROOT.');
  const resolved = path.resolve(value);
  if (!fs.existsSync(resolved)) throw fail('ARCH_WORKSPACE_ROOT_INVALID', 'Root missing.');
  return resolved;
}

function namespace() {
  const value = process.env.ARCH_MCP_STATE_NAMESPACE || 'default';
  if (!/^[A-Za-z0-9._-]{1,64}$/.test(value)) throw fail('MCP_NAMESPACE_INVALID', 'Invalid MCP state namespace.');
  return value;
}

function clientId(context = {}) { return String(context.clientId || process.env.ARCH_MCP_CLIENT_ID || 'stdio'); }

function ttlMs() {
  const value = Number(process.env.ARCH_MCP_PLAN_TTL_MS || DEFAULT_TTL_MS);
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : DEFAULT_TTL_MS;
}

function planDirectory() {
  const directory = path.join(root(), 'architecture-manager', 'runtime', 'mcp-plans', namespace());
  fs.mkdirSync(directory, {recursive: true});
  return directory;
}

function auditDirectory() {
  const directory = path.join(root(), 'architecture-manager', 'runtime', 'mcp-audit');
  fs.mkdirSync(directory, {recursive: true});
  return directory;
}

function auditPath() { return path.join(auditDirectory(), `${namespace()}.jsonl`); }
function planPath(planId) {
  if (!PLAN_ID_RE.test(planId)) throw fail('PLAN_DRIFT', 'Invalid plan id.');
  return path.join(planDirectory(), `${planId}.json`);
}
function consumedPath(planId) {
  if (!PLAN_ID_RE.test(planId)) throw fail('PLAN_DRIFT', 'Invalid plan id.');
  return path.join(planDirectory(), `${planId}.consumed.json`);
}

export function strip(args = {}) {
  const {planId, confirmToken, ...rest} = args || {};
  return rest;
}

function planDigest(planId, tool, argsSha256) { return digest({planId, tool, argsSha256}); }

export function auditHash(event) {
  const {hash: _ignored, ...body} = event || {};
  return digest(body);
}

function withAuditLock(fn) {
  const lock = path.join(auditDirectory(), `${namespace()}.lock`);
  let handle = null;
  for (let attempt = 0; attempt < 200; attempt += 1) {
    try {
      handle = fs.openSync(lock, 'wx');
      break;
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
      let stale = false;
      try {
        const stat = fs.statSync(lock);
        const data = JSON.parse(fs.readFileSync(lock, 'utf8'));
        const alive = typeof data.pid === 'number' && (() => {
          try { process.kill(data.pid, 0); return true; } catch (inner) { return inner.code === 'EPERM'; }
        })();
        stale = !alive && (Date.now() - stat.mtimeMs > 30000 || data.at === 0);
      } catch { stale = false; }
      if (stale) {
        try { fs.unlinkSync(lock); } catch { /* another worker may have already reclaimed it */ }
        continue;
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 5);
    }
  }
  if (handle === null) throw fail('MCP_AUDIT_BUSY', 'Audit lock is busy.');
  try {
    fs.writeSync(handle, JSON.stringify({pid: process.pid, at: Date.now()}));
    return fn();
  } finally { fs.closeSync(handle); if (fs.existsSync(lock)) fs.unlinkSync(lock); }
}

function appendAudit(event) {
  return withAuditLock(() => {
    const file = auditPath();
    const previous = fs.existsSync(file)
      ? fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).at(-1)
      : null;
    let last = null;
    if (previous) {
      try { last = JSON.parse(previous); } catch { throw fail('MCP_AUDIT_CORRUPT', 'Audit tail is not JSON.'); }
      if (!last || typeof last.hash !== 'string' || auditHash(last) !== last.hash) throw fail('MCP_AUDIT_CORRUPT', 'Audit chain is broken.');
    }
    const body = {schema: AUDIT_SCHEMA, seq: last ? Number(last.seq) + 1 : 1, at: new Date().toISOString(), prev: last ? last.hash : 'GENESIS', ...event};
    const sealed = {...body, hash: auditHash(body)};
    const handle = fs.openSync(file, 'a');
    try {
      fs.appendFileSync(handle, JSON.stringify(sealed) + '\n', 'utf8');
      fs.fsyncSync(handle);
    } finally {
      fs.closeSync(handle);
    }
    return sealed;
  });
}

export function audit(event) { return appendAudit(event); }

function removeFile(file) {
  try { fs.unlinkSync(file); } catch (error) { if (error.code !== 'ENOENT') throw error; }
}

export function pruneExpiredPlans(now = Date.now()) {
  const directory = planDirectory();
  const removed = [];
  for (const name of fs.readdirSync(directory)) {
    if (!name.endsWith('.json') || name.endsWith('.consumed.json')) continue;
    let record;
    try { record = JSON.parse(fs.readFileSync(path.join(directory, name), 'utf8')); } catch { continue; }
    if (!Number.isFinite(record.expiresAt) || record.expiresAt > now) continue;
    removeFile(path.join(directory, name));
    appendAudit({decision: 'expired-pruned', tool: record.tool, planId: record.planId, planDigest: record.planDigest, argsSha256: record.argsSha256});
    removed.push(record.planId);
  }
  return removed;
}

export function makePlan(tool, args = {}, extra = {}, context = {}) {
  const planId = crypto.randomUUID();
  const argsBody = strip(args);
  const argsSha256 = digest(argsBody);
  const createdAt = typeof extra.now === 'string' && Number.isFinite(Date.parse(extra.now)) ? extra.now : new Date().toISOString();
  const ttl = ttlMs();
  const expiresAt = Date.parse(createdAt) + ttl;
  const owner = clientId(context);
  const nonce = crypto.randomUUID();
  const base = {planId, tool, argsSha256, createdAt, expiresAt, clientId: owner, nonce};
  const confirmToken = digest(base);
  const record = {schema: STATE_SCHEMA, planId, tool, argsSha256, createdAt, expiresAt, clientId: owner, tokenHash: digest(confirmToken), planDigest: planDigest(planId, tool, argsSha256)};
  const target = planPath(planId);
  const temporary = `${target}.tmp-${process.pid}-${nonce}`;
  try {
    fs.writeFileSync(temporary, JSON.stringify(record), 'utf8');
    fs.renameSync(temporary, target);
    appendAudit({decision: 'planned', tool, planId, planDigest: record.planDigest, argsSha256, clientId: owner});
  } catch (error) {
    removeFile(temporary);
    removeFile(target);
    throw error;
  }
  return {
    schema: 'plan/v3',
    planId,
    confirmToken,
    tool,
    arguments: argsBody,
    expiresInSeconds: Math.floor(ttl / 1000),
    persistence: 'workspace',
    note: 'Zero writes performed. Pass planId + confirmToken with identical tool and arguments.'
  };
}

function tokenMatches(received, expectedHash) {
  try {
    const left = Buffer.from(digest(received), 'hex');
    const right = Buffer.from(expectedHash, 'hex');
    return left.length === right.length && crypto.timingSafeEqual(left, right);
  } catch { return false; }
}

export function consumePlan(tool, args = {}, context = {}) {
  const id = String(args.planId || '');
  const token = String(args.confirmToken || '');
  if (!id || !token) return {ok: false, code: 'CONFIRM_REQUIRED', message: 'Write tools require a planId and confirmToken from *.plan.'};
  if (!PLAN_ID_RE.test(id)) return {ok: false, code: 'PLAN_DRIFT', message: 'Invalid planId.'};
  const file = planPath(id);
  let record;
  try { record = JSON.parse(fs.readFileSync(file, 'utf8')); } catch (error) {
    if (error.code === 'ENOENT' && fs.existsSync(consumedPath(id))) return {ok: false, code: 'PLAN_CONSUMED', message: 'Plan already consumed.'};
    return {ok: false, code: 'PLAN_DRIFT', message: 'Unknown planId.'};
  }
  if (!record || record.schema !== STATE_SCHEMA || record.planId !== id) return {ok: false, code: 'PLAN_DRIFT', message: 'Plan record is invalid.'};
  const owner = clientId(context);
  if (record.clientId !== owner) {
    appendAudit({decision: 'rejected', code: 'PLAN_CLIENT_MISMATCH', tool, planId: id, planDigest: record.planDigest, argsSha256: record.argsSha256, clientId: owner});
    return {ok: false, code: 'PLAN_DRIFT', message: 'Client identity differs.'};
  }
  if (!Number.isFinite(record.expiresAt) || Date.now() > record.expiresAt) {
    removeFile(file);
    appendAudit({decision: 'expired', tool, planId: id, planDigest: record.planDigest, argsSha256: record.argsSha256, clientId: owner});
    return {ok: false, code: 'PLAN_EXPIRED', message: 'Plan expired.'};
  }
  const argsSha256 = digest(strip(args));
  if (record.tool !== tool || record.argsSha256 !== argsSha256 || !tokenMatches(token, record.tokenHash)) {
    appendAudit({decision: 'rejected', code: 'PLAN_DRIFT', tool, planId: id, planDigest: record.planDigest, argsSha256, clientId: owner});
    return {ok: false, code: 'PLAN_DRIFT', message: 'Tool, arguments or token differ.'};
  }
  try {
    fs.renameSync(file, consumedPath(id));
  } catch (error) {
    return {ok: false, code: error.code === 'ENOENT' ? 'PLAN_CONSUMED' : 'PLAN_DRIFT', message: 'Plan was already consumed.'};
  }
  appendAudit({decision: 'confirmed', tool, planId: id, planDigest: record.planDigest, argsSha256, clientId: owner});
  return {ok: true, planId: id};
}

export function readAudit(limit = 100) {
  const file = auditPath();
  if (!fs.existsSync(file)) return {ok: true, entries: [], present: false};
  const lines = fs.readFileSync(file, 'utf8').split('\n').filter(Boolean);
  const entries = [];
  let prev = 'GENESIS';
  let expectedSeq = 1;
  for (const line of lines) {
    let entry;
    try { entry = JSON.parse(line); } catch { return {ok: false, reason: 'MCP_AUDIT_CORRUPT', entries}; }
    if (!entry || typeof entry.hash !== 'string' || auditHash(entry) !== entry.hash) return {ok: false, reason: 'MCP_AUDIT_CORRUPT', entries};
    if (entry.seq !== expectedSeq || entry.prev !== prev) return {ok: false, reason: 'MCP_AUDIT_CORRUPT', entries};
    entries.push(entry);
    prev = entry.hash;
    expectedSeq += 1;
  }
  return {ok: true, present: true, entries: entries.slice(-Math.max(1, Math.min(500, Number(limit) || 100)))};
}
