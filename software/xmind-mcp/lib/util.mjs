// Shared infrastructure: logging, errors, paths, hashing, HTTP with proxy support.
// IMPORTANT: on MCP stdio, stdout is the JSON-RPC channel. All diagnostics go to stderr.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { fetch as uFetch, ProxyAgent } from 'undici';

export const VERSION = '1.0.0';
export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.dirname(HERE);

export const log = (...args) => {
  try { process.stderr.write(`[xmind-mcp] ${args.map(a => typeof a === 'string' ? a : JSON.stringify(a)).join(' ')}\n`); } catch { /* never break the protocol */ }
};

export class XError extends Error {
  constructor(code, message, details) {
    super(message);
    this.name = 'XError';
    this.code = code;
    this.details = details ?? null;
  }
}
export const fail = (code, message, details) => { throw new XError(code, message, details); };
export const need = (cond, code, message, details) => { if (!cond) fail(code, message, details); };

export const sha256 = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
export const shortId = (n = 8) => crypto.randomBytes(Math.ceil(n / 2)).toString('hex').slice(0, n);

// ---------------------------------------------------------------- paths

/** Accept both Windows ("E:/x", "E:\\x") and Git-Bash ("/e/x") spellings. */
export function normalizePath(p, cwd) {
  if (typeof p !== 'string' || !p.trim()) fail('INVALID_PATH', 'path must be a non-empty string');
  let s = p.trim().replace(/^file:\/\//i, '');
  const m = /^\/([a-zA-Z])\/(.*)$/.exec(s);
  if (m) s = `${m[1].toUpperCase()}:/${m[2]}`;
  s = s.replace(/\\/g, '/');
  return path.resolve(cwd || process.cwd(), s);
}

export function assertReadable(p) {
  const abs = normalizePath(p);
  if (!fs.existsSync(abs)) fail('FILE_NOT_FOUND', `File not found: ${abs}`, { path: abs });
  if (!fs.statSync(abs).isFile()) fail('NOT_A_FILE', `Not a file: ${abs}`, { path: abs });
  return abs;
}

const PROTECTED = [/^[a-z]:[/\\]windows([/\\]|$)/i, /^[a-z]:[/\\]program files/i, /^[a-z]:[/\\]programdata[/\\]/i, /^\/etc\//i, /^\/usr\//i, /^\/system/i];
export function assertWritable(p) {
  const abs = normalizePath(p);
  if (PROTECTED.some(re => re.test(abs)) && process.env.XMIND_ALLOW_PROTECTED_WRITE !== '1') {
    fail('PROTECTED_PATH', `Refusing to write into a protected system path: ${abs}. Set XMIND_ALLOW_PROTECTED_WRITE=1 to override.`, { path: abs });
  }
  return abs;
}

/** Atomic replace + optional .bak copy. Returns { path, bytes, backup }. */
export function atomicWrite(p, data, { backup = false } = {}) {
  const abs = assertWritable(p);
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  const buf = Buffer.isBuffer(data) ? data : Buffer.from(data);
  let backupPath = null;
  if (backup && fs.existsSync(abs)) {
    backupPath = `${abs}.bak`;
    fs.copyFileSync(abs, backupPath);
  }
  const tmp = path.join(path.dirname(abs), `.${path.basename(abs)}.${process.pid}.${shortId(6)}.tmp`);
  try {
    fs.writeFileSync(tmp, buf);
    fs.renameSync(tmp, abs);
  } catch (e) {
    try { fs.unlinkSync(tmp); } catch { /* ignore */ }
    fail('WRITE_FAILED', `Cannot write ${abs}: ${e.message}`, { path: abs });
  }
  return { path: abs, bytes: buf.length, backup: backupPath, sha256: sha256(buf) };
}

// ---------------------------------------------------------------- output helpers

export function ok(value, extra = {}) {
  const payload = { ok: true, ...extra, ...(value === undefined ? {} : { result: value }) };
  return { content: [{ type: 'text', text: JSON.stringify(payload, null, 2) }] };
}
export function bad(e) {
  const code = e instanceof XError ? e.code : 'INTERNAL_ERROR';
  const payload = { ok: false, error: { code, message: e?.message || String(e), details: e?.details ?? null } };
  log(`ERROR ${code}: ${payload.error.message}`);
  return { content: [{ type: 'text', text: JSON.stringify(payload, null, 2) }], isError: true };
}

// ---------------------------------------------------------------- HTTP

const DEFAULT_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36';
let _dispatcher;
function dispatcher() {
  if (_dispatcher !== undefined) return _dispatcher;
  const proxy = process.env.XMIND_PROXY || process.env.HTTPS_PROXY || process.env.https_proxy || process.env.HTTP_PROXY || process.env.http_proxy || null;
  _dispatcher = proxy ? new ProxyAgent(proxy) : null;
  if (proxy) log(`HTTP proxy: ${proxy}`);
  return _dispatcher;
}

function assertPublicUrl(urlStr) {
  let u;
  try { u = new URL(urlStr); } catch { fail('INVALID_URL', `Invalid URL: ${urlStr}`); }
  if (!/^https?:$/.test(u.protocol)) fail('UNSUPPORTED_SCHEME', `Only http/https are allowed, got ${u.protocol}`, { url: urlStr });
  if (process.env.XMIND_ALLOW_PRIVATE_NETWORK === '1') return u;
  const h = u.hostname.toLowerCase().replace(/^\[|\]$/g, '');
  const blocked = h === 'localhost' || h === '::1' || h === '0.0.0.0' || /^127\./.test(h) || /^10\./.test(h)
    || /^192\.168\./.test(h) || /^169\.254\./.test(h) || /^172\.(1[6-9]|2\d|3[01])\./.test(h)
    || h.endsWith('.local') || h.endsWith('.internal') || /^\d+$/.test(h);
  if (blocked) fail('PRIVATE_NETWORK_BLOCKED', `Refusing to fetch private/loopback address: ${u.hostname}. Set XMIND_ALLOW_PRIVATE_NETWORK=1 to override.`, { url: urlStr });
  return u;
}

export const MAX_BYTES = Number(process.env.XMIND_MAX_DOWNLOAD_BYTES || 32 * 1024 * 1024);

/**
 * GET with proxy, timeout, redirect cap and hard size limit.
 * Returns { status, url, headers, body: Buffer, text: string, contentType }.
 */
export async function httpGet(url, { timeout = 20000, headers = {}, maxBytes = MAX_BYTES, allowPrivate = false } = {}) {
  let current = String(url);
  for (let hop = 0; hop < 5; hop++) {
    const u = allowPrivate ? new URL(current) : assertPublicUrl(current);
    const res = await uFetch(current, {
      method: 'GET',
      dispatcher: dispatcher() || undefined,
      headers: { 'user-agent': DEFAULT_UA, 'accept': '*/*', 'accept-encoding': 'gzip, deflate, br', ...headers },
      signal: AbortSignal.timeout(timeout),
      redirect: 'manual',
    });
    const loc = res.headers.get('location');
    if ([301, 302, 303, 307, 308].includes(res.status) && loc) {
      current = new URL(loc, current).toString();
      res.body?.cancel?.().catch(() => {});
      continue;
    }
    const declared = Number(res.headers.get('content-length') || 0);
    if (declared > maxBytes) fail('TOO_LARGE', `Response declares ${declared} bytes, limit is ${maxBytes}`, { url: current });
    const ab = await res.arrayBuffer();
    const body = Buffer.from(ab);
    if (body.length > maxBytes) fail('TOO_LARGE', `Response is ${body.length} bytes, limit is ${maxBytes}`, { url: current });
    const text = body.toString('utf8');
    return { status: res.status, url: current, headers: Object.fromEntries(res.headers.entries()), body, text, contentType: res.headers.get('content-type') || '' };
  }
  fail('TOO_MANY_REDIRECTS', `Too many redirects starting from ${url}`);
}

export async function httpGetJson(url, opts = {}) {
  const r = await httpGet(url, { ...opts, headers: { accept: 'application/json, text/plain, */*', ...(opts.headers || {}) } });
  if (r.status < 200 || r.status >= 300) fail('HTTP_ERROR', `HTTP ${r.status} from ${r.url}`, { body: r.text.slice(0, 400) });
  try { return JSON.parse(r.text); } catch (e) { fail('BAD_JSON', `Response from ${r.url} is not JSON: ${e.message}`, { head: r.text.slice(0, 300) }); }
}

/** Try several URLs and return the first 2xx response; collect failures for diagnostics. */
export async function httpFirst(urls, opts = {}) {
  const errors = [];
  for (const u of urls) {
    try {
      const r = await httpGet(u, opts);
      if (r.status >= 200 && r.status < 300) return r;
      errors.push({ url: u, status: r.status });
    } catch (e) { errors.push({ url: u, error: `${e.code || ''} ${e.message}` }); }
  }
  fail('ALL_SOURCES_FAILED', 'All candidate URLs failed', { errors });
}

// ---------------------------------------------------------------- misc

export function stripTags(html) {
  return String(html || '')
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/gi, ' ').replace(/&amp;/gi, '&').replace(/&lt;/gi, '<').replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"').replace(/&#39;/gi, "'").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n))
    .replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
}
export const asArray = (v) => v == null ? [] : (Array.isArray(v) ? v : [v]);
export const clamp = (n, lo, hi, dflt) => { const x = Number(n); return Number.isFinite(x) ? Math.min(hi, Math.max(lo, x)) : dflt; };
