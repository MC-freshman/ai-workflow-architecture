// Launch-pack exporter (Map 3 batch 2, P2.2). Deterministic, stdlib-only.
//
// Source of truth: src/runtime/launch-pack/AGENTS.md.tmpl + <root>/docs/doc-registry.json.
// The rendered root AGENTS.md is template bytes with {{DOC_COUNT}} substituted from the
// registry; no other substitution, no clock, no randomness — re-export is byte-identical.
// Registry entries are documents by default; `kind: "directory"` entries (registered
// first-level client directories, Map 3 D-198) carry a trailing-slash path and null
// sha256/bytes — they are landing registrations, not document bytes.
// This is a ROOT launch pack. It is NOT the per-platform host-rules fragment: the host-rules
// SLOTS / shared.hostRules pointers in host-rules-export.mjs are untouched by this script.
//
// Invariants enforced before writing (fail closed, exit 2):
//   6 blocks (## N headings) · total lines <= 30 · no drive-letter paths · six run platforms
//   listed in block 1 · block 4 has <= 6 numbered constraints · no BP-1..BP-7 text ·
//   no unresolved {{PLACEHOLDER}} · token estimate <= 8192 (warn above 4096).
// Token estimate rule (documented, approximate): each CJK/full-width char = 1 token,
// every 4 remaining non-space chars = 1 token. Target <= 4096, hard cap 8192.
//
// usage: node scripts/generate-launch-pack.mjs [--root <workspaceRoot>] [--check]
//   (no flag)   render and write <root>/AGENTS.md
//   --check     render in memory and compare with the file on disk (drift check; exit 1 on drift)
import { readFileSync, writeFileSync, existsSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve } from 'node:path';

const argv = process.argv.slice(2);
const arg = (flag, dflt = null) => {
  const i = argv.indexOf(flag);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : dflt;
};
const check = argv.includes('--check');
const managerRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const templatePath = join(managerRoot, 'src', 'runtime', 'launch-pack', 'AGENTS.md.tmpl');
const registryRel = 'docs/doc-registry.json';
const targetRel = 'AGENTS.md';

const sha256 = (buf) => createHash('sha256').update(buf).digest('hex');
const fail = (code, message) => {
  console.error(JSON.stringify({ ok: false, error: { code, message } }, null, 2));
  process.exit(2);
};

const ROOT_MARKERS = ['tool', 'agent', 'software'];
const isWorkspaceRoot = (dir) => ROOT_MARKERS.every((name) => existsSync(join(dir, name)));
const samePath = (a, b) => (process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b);

let root;
const explicitRoot = arg('--root', null);
if (explicitRoot) {
  root = resolve(explicitRoot);
} else {
  const scriptRoot = resolve(managerRoot, '..');
  const envRoot = process.env.AI_ROOT;
  if (envRoot) {
    const resolvedEnv = resolve(envRoot);
    if (!isWorkspaceRoot(resolvedEnv)) {
      fail('ROOT_NOT_FOUND', 'AI_ROOT does not contain tool/, agent/ and software/');
    }
    if (isWorkspaceRoot(scriptRoot) && !samePath(resolvedEnv, scriptRoot)) {
      fail('ROOT_CONFLICT', `AI_ROOT (${resolvedEnv}) does not match script workspace root (${scriptRoot}); refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT.`);
    }
    root = resolvedEnv;
  } else {
    root = scriptRoot;
  }
}

const STATUSES = new Set(['current', 'companion', 'history', 'frozen', 'proposal']);
const ROLES = new Set(['startup', 'manual', 'spec', 'role-prompt', 'history']);
const KINDS = new Set(['document', 'directory']);
const MAP_REL = 'config/client-map.json';

// 1. Workspace root sanity: three shared repos + the doc registry + the client map.
for (const rel of ['tool', 'agent', 'software', registryRel, MAP_REL]) {
  if (!existsSync(join(root, rel))) fail('ROOT_INVALID', `missing ${rel} under resolved root`);
}

// 1b. Client map is the single mapping source: its platforms (in order) are the run
// platforms the launch pack must name in block 1. Missing/invalid map fails closed.
let clientMap;
try {
  clientMap = JSON.parse(readFileSync(join(root, MAP_REL), 'utf8'));
} catch (error) {
  fail('CLIENT_MAP_INVALID', `${MAP_REL}: ${error.message}`);
}
if (clientMap?.schema !== 'ai-client-map/v1'
    || !Array.isArray(clientMap.platforms) || clientMap.platforms.length === 0
    || new Set(clientMap.platforms).size !== clientMap.platforms.length
    || clientMap.platforms.some((id) => typeof id !== 'string' || !id)
    || !Array.isArray(clientMap.clients) || clientMap.clients.length === 0) {
  fail('CLIENT_MAP_INVALID', `${MAP_REL}: schema, platforms or clients invalid`);
}
const PLATFORMS = clientMap.platforms;

// 2. Registry: schema, unique sorted ids, closed vocabularies, oneLine length.
let registry;
try {
  registry = JSON.parse(readFileSync(join(root, registryRel), 'utf8'));
} catch (error) {
  fail('REGISTRY_UNREADABLE', error.message);
}
if (registry.schema !== 'ai-doc-registry/v1') fail('REGISTRY_SCHEMA', `unexpected schema: ${registry.schema}`);
if (!Array.isArray(registry.entries) || registry.entries.length === 0) fail('REGISTRY_EMPTY', 'entries must be a non-empty array');
const ids = registry.entries.map((entry) => entry.id);
const kindOf = (entry) => entry.kind || 'document';
if (!registry.entries.some((entry) => entry.id === 'client-map' && kindOf(entry) === 'document' && entry.path === MAP_REL)) {
  fail('CLIENT_MAP_UNREGISTERED', `docs/doc-registry.json must register ${MAP_REL} as client-map`);
}
if (!registry.entries.some((entry) => entry.id === 'dir-config' && kindOf(entry) === 'directory' && entry.path === 'config/')) {
  fail('CONFIG_DIR_UNREGISTERED', 'docs/doc-registry.json must register config/ as dir-config');
}
for (let i = 0; i < ids.length; i += 1) {
  if (i > 0 && !(ids[i - 1] < ids[i])) fail('REGISTRY_ORDER', `ids must be unique and ascending at ${ids[i]}`);
  const entry = registry.entries[i];
  if (!STATUSES.has(entry.status)) fail('REGISTRY_STATUS', `${entry.id}: ${entry.status}`);
  if (!ROLES.has(entry.role)) fail('REGISTRY_ROLE', `${entry.id}: ${entry.role}`);
  if (!KINDS.has(kindOf(entry))) fail('REGISTRY_KIND', `${entry.id}: ${entry.kind}`);
  if (Array.from(entry.oneLine || '').length > 40) fail('REGISTRY_ONELINE', `${entry.id} longer than 40 chars`);
  if (entry.archivePath) {
    if (!String(entry.archivePath).startsWith(`${entry.path}#`)) fail('REGISTRY_ARCHIVE', `${entry.id}: archivePath must be path#member`);
    if (entry.archiveSha256 !== undefined && !/^[0-9a-f]{64}$/.test(String(entry.archiveSha256))) fail('REGISTRY_ARCHIVE_SHA256', `${entry.id}: archiveSha256 must be 64 lowercase hex chars`);
    if (entry.archiveBytes !== undefined && (!Number.isInteger(entry.archiveBytes) || entry.archiveBytes <= 0)) fail('REGISTRY_ARCHIVE_BYTES', `${entry.id}: archiveBytes must be a positive integer`);
  }
  if (kindOf(entry) === 'directory') {
    // Directory entries register a landing, not bytes: trailing slash, null stamps, real dir.
    if (!String(entry.path || '').endsWith('/')) fail('REGISTRY_DIRECTORY_PATH', `${entry.id}: path must end with /`);
    if (entry.sha256 !== null || entry.bytes !== null) fail('REGISTRY_DIRECTORY_STAMP', `${entry.id}: directory entries carry sha256:null and bytes:null`);
    const dirAbs = join(root, entry.path);
    if (!existsSync(dirAbs) || !statSync(dirAbs).isDirectory()) fail('REGISTRY_DIRECTORY_MISSING', `${entry.id}: ${entry.path} is not a directory under the root`);
  } else {
    if (!/^[0-9a-f]{64}$/.test(String(entry.sha256))) fail('REGISTRY_SHA256', `${entry.id}: sha256 must be 64 lowercase hex chars`);
    if (!Number.isInteger(entry.bytes) || entry.bytes <= 0) fail('REGISTRY_BYTES', `${entry.id}: bytes must be a positive integer`);
  }
}

// 3. Render: template with the one documented placeholder.
let template;
try {
  template = readFileSync(templatePath, 'utf8');
} catch (error) {
  fail('TEMPLATE_UNREADABLE', error.message);
}
const placeholders = [...new Set(template.match(/\{\{[A-Z0-9_]+\}\}/g) || [])];
const unknown = placeholders.filter((token) => token !== '{{DOC_COUNT}}');
if (unknown.length) fail('TEMPLATE_PLACEHOLDER', `unknown placeholders: ${unknown.join(', ')}`);
const rendered = template.replaceAll('{{DOC_COUNT}}', String(registry.entries.length));
if (rendered.includes('{{')) fail('TEMPLATE_PLACEHOLDER', 'unresolved placeholder after render');

// 4. Size and shape invariants.
const lines = rendered.split('\n');
if (lines[lines.length - 1] === '') lines.pop();
if (lines.length > 30) fail('PACK_LINES', `${lines.length} lines > 30`);
const headings = lines.filter((line) => /^## \d /.test(line));
if (headings.length !== 6) fail('PACK_BLOCKS', `expected 6 blocks, found ${headings.length}`);
if (/[A-Za-z]:[\\/]/.test(rendered)) fail('PACK_DRIVE_PATH', 'drive-letter path is forbidden; use repo-relative wording');
if (/\bBP-[1-7]\b/.test(rendered)) fail('PACK_BP_TEXT', 'BP text is forbidden in the launch pack');
const block1 = rendered.slice(rendered.indexOf('## 1 '), rendered.indexOf('## 2 '));
for (const platform of PLATFORMS) {
  if (!block1.includes(`\`${platform}\``)) fail('PACK_PLATFORM', `block 1 missing platform ${platform}`);
}
const block4 = rendered.slice(rendered.indexOf('## 4 '), rendered.indexOf('## 5 '));
const constraints = block4.split('\n').filter((line) => /^\d+\. /.test(line));
if (constraints.length > 6) fail('PACK_CONSTRAINTS', `${constraints.length} constraints > 6`);

// 5. Token estimate (CJK char = 1 token; remaining non-space chars / 4).
const cjk = (rendered.match(/[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]/g) || []).length;
const rest = (rendered.match(/[^\s\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]/g) || []).length;
const tokens = cjk + Math.ceil(rest / 4);
if (tokens > 8192) fail('PACK_TOKENS', `${tokens} estimated tokens > 8192 hard cap`);
const tokenWarning = tokens > 4096 ? 'ABOVE_TARGET_4096' : null;

const renderedBuf = Buffer.from(rendered, 'utf8');
const summary = {
  ok: true,
  mode: check ? 'check' : 'write',
  root,
  template: 'architecture-manager/src/runtime/launch-pack/AGENTS.md.tmpl',
  registry: registryRel,
  registryEntries: registry.entries.length,
  registryDocuments: registry.entries.filter((entry) => kindOf(entry) === 'document').length,
  registryDirectories: registry.entries.filter((entry) => kindOf(entry) === 'directory').length,
  target: targetRel,
  bytes: renderedBuf.length,
  sha256: sha256(renderedBuf),
  lines: lines.length,
  blocks: headings.length,
  constraints: constraints.length,
  tokensEstimated: tokens,
  tokenEstimateRule: 'cjk char = 1 token; other non-space chars / 4',
  tokenWarning
};

if (!check) {
  writeFileSync(join(root, targetRel), renderedBuf);
  console.log(JSON.stringify(summary, null, 2));
  process.exit(0);
}

const targetAbs = join(root, targetRel);
if (!existsSync(targetAbs)) fail('PACK_MISSING', `${targetRel} is not on disk`);
const onDisk = readFileSync(targetAbs);
if (!onDisk.equals(renderedBuf)) {
  console.log(JSON.stringify({
    ...summary,
    ok: false,
    drift: true,
    diskBytes: statSync(targetAbs).size,
    diskSha256: sha256(onDisk)
  }, null, 2));
  process.exit(1);
}
console.log(JSON.stringify({ ...summary, drift: false }, null, 2));
