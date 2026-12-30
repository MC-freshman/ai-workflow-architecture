// Check that the "current state" numbers written in governance texts still match
// machine-readable sources. Complements docs-site's C1..C11 (source lock / line fidelity);
// this script only judges numeric and pointer consistency. Read-only.
//
// usage: node scripts/check-governance-drift.mjs --root <workspaceRoot> [--warn]
//   --warn  report drift without failing
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { runDeriveDocs } from './derive-docs.mjs';

const argv = process.argv.slice(2);
const read = (flag, fallback = null) => {
  const i = argv.indexOf(flag);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback;
};
const warn = argv.includes('--warn');
const root = path.resolve(read('--root', '..'));
const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const text = rel => {
  try { return fs.readFileSync(path.join(root, rel), 'utf8'); }
  catch { return ''; }
};
const json = rel => {
  try { return JSON.parse(text(rel)); }
  catch { return null; }
};

const checks = [];
const add = (id, ok, detail) => checks.push({ id, ok: !!ok, detail });

// Strict helpers: a file that exists but cannot be parsed must produce a red row instead of a
// silent skip; a declared pointer must stay inside the workspace root and resolve to a regular
// file; sha256 comparison is case- and whitespace-insensitive so a cosmetic edit is not a red.
const normalizeSha = (value) => (typeof value === 'string' ? value.trim().toLowerCase() : null);
const insideRoot = (candidate) => {
  const relative = path.relative(root, path.resolve(candidate));
  return relative === '' || (!relative.startsWith('..') && !path.isAbsolute(relative));
};
const readJsonStrict = (rel) => {
  const raw = text(rel);
  if (!raw) return { ok: false, reason: 'MISSING' };
  try { return { ok: true, value: JSON.parse(raw.replace(/^\uFEFF/, '')) }; }
  catch { return { ok: false, reason: 'UNPARSEABLE' }; }
};
const isRegularFile = (candidate) => { try { return fs.statSync(candidate).isFile(); } catch { return false; } };
const isDirectory = (candidate) => { try { return fs.statSync(candidate).isDirectory(); } catch { return false; } };
const readFileSha = (abs) => {
  try { return { sha256: createHash('sha256').update(fs.readFileSync(abs)).digest('hex'), bytes: fs.statSync(abs).size }; }
  catch { return null; }
};

// 1a. Root-document identity moved to docs/doc-registry.json (P2.1). The old "当前命名基线 … 3.7.0"
// line and the root AI_ARCHITECTURE_SYSTEM_PROMPT.md / HANDOFF.md files were retired in P2.4 and
// are only kept inside the archive zip, so the registry replaces the named-baseline text check.
const registryParsed = readJsonStrict('docs/doc-registry.json');
const registryEntries = registryParsed.ok && Array.isArray(registryParsed.value?.entries) ? registryParsed.value.entries : null;
add('doc-registry:parse',
  registryParsed.ok && registryParsed.value?.schema === 'ai-doc-registry/v1' && registryEntries !== null && registryEntries.length > 0,
  registryParsed.ok
    ? `schema=${registryParsed.value?.schema} entries=${registryEntries ? registryEntries.length : 'not-an-array'}`
    : `docs/doc-registry.json ${registryParsed.reason}`);

// 1b. Every non-directory entry without an archivePath must match the bytes on disk (computed here,
// never copied). Archived rows carry the original file's sha256/bytes inside the zip, so only the
// zip itself is checked; kind:directory rows carry null sha/bytes by design.
const registryById = new Map();
for (const entry of registryEntries ?? []) {
  const id = typeof entry?.id === 'string' && entry.id.length > 0 ? entry.id : null;
  if (id === null) {
    add('doc-registry:<invalid>:shape', false, 'entry id must be a non-empty string');
    continue;
  }
  if (registryById.has(id)) {
    add(`doc-registry:${id}:duplicate`, false, 'duplicate entry id');
    continue;
  }
  registryById.set(id, entry);
  if (typeof entry.path !== 'string' || entry.path.length === 0) {
    add(`doc-registry:${id}`, false, 'entry path must be a non-empty string');
    continue;
  }
  const abs = path.resolve(root, entry.path);
  if (entry.kind === 'directory') continue;
  if (entry.archivePath) {
    if (entry.archiveSha256 !== undefined || entry.archiveBytes !== undefined) {
      const zipActual = readFileSha(abs);
      const declaredZipSha = normalizeSha(entry.archiveSha256);
      add(`doc-registry:${id}:archive`,
        insideRoot(abs) && isRegularFile(abs) && zipActual !== null && declaredZipSha !== null
          && zipActual.sha256 === declaredZipSha
          && Number.isInteger(entry.archiveBytes) && entry.archiveBytes === zipActual.bytes,
        `archive zip=${entry.path} declared=${declaredZipSha}/${entry.archiveBytes}B actual=${zipActual ? `${zipActual.sha256}/${zipActual.bytes}B` : 'MISSING'}`);
    } else {
      add(`doc-registry:${id}:archive`, insideRoot(abs) && isRegularFile(abs), `archive zip=${entry.path}`);
    }
    continue;
  }
  const actual = readFileSha(abs);
  const declaredSha = normalizeSha(entry.sha256);
  add(`doc-registry:${id}`,
    actual !== null && declaredSha !== null && actual.sha256 === declaredSha
      && Number.isInteger(entry.bytes) && entry.bytes === actual.bytes,
    `path=${entry.path} declared=${declaredSha}/${entry.bytes}B actual=${actual ? `${actual.sha256}/${actual.bytes}B` : 'MISSING'}`);
}

// 1b2. Client map (Map 67 P1): config/client-map.json is the single client→platform mapping
// source; missing/invalid map fails closed as CLIENT_MAP_INVALID. Governance list and
// doc-registry registration keep the file identity anchored.
const isPlain = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const clientMapParsed = readJsonStrict('config/client-map.json');
let clientMapDoc = null;
let clientMapError = null;
if (!clientMapParsed.ok) clientMapError = `config/client-map.json ${clientMapParsed.reason}`;
else {
  const doc = clientMapParsed.value;
  const allowedDispatch = new Set(['runnable', 'delegated', 'cli', 'control-only']);
  const allowedStatus = new Set(['active', 'unverified']);
  const allowedClientKeys = new Set(['client', 'platform', 'dispatch', 'status', 'displayName']);
  let error = null;
  if (!isPlain(doc)) error = 'root must be an object';
  else if (Object.keys(doc).sort().join(',') !== 'clients,platforms,schema') error = 'unknown or missing top-level field';
  else if (doc.schema !== 'ai-client-map/v1') error = 'schema must be ai-client-map/v1';
  else if (!Array.isArray(doc.platforms) || doc.platforms.length === 0) error = 'platforms must be a non-empty array';
  else if (doc.platforms.some((id) => typeof id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(id))) error = 'platforms contains invalid id';
  else if (new Set(doc.platforms).size !== doc.platforms.length) error = 'duplicate platform';
  else if (!Array.isArray(doc.clients) || doc.clients.length === 0) error = 'clients must be a non-empty array';
  else {
    const seenClients = new Set();
    for (let index = 0; index < doc.clients.length && !error; index += 1) {
      const row = doc.clients[index];
      if (!isPlain(row)) { error = `clients[${index}] must be an object`; break; }
      if (Object.keys(row).some((key) => !allowedClientKeys.has(key))) { error = `clients[${index}] has unknown field`; break; }
      for (const key of ['client', 'platform', 'dispatch', 'status']) {
        if (typeof row[key] !== 'string' || !row[key]) { error = `clients[${index}].${key} must be a non-empty string`; break; }
      }
      if (error) break;
      if (row.displayName !== undefined && (typeof row.displayName !== 'string' || !row.displayName)) { error = `clients[${index}].displayName must be a non-empty string`; break; }
      if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(row.client)) { error = `clients[${index}].client invalid id`; break; }
      if (seenClients.has(row.client)) { error = `duplicate client ${row.client}`; break; }
      seenClients.add(row.client);
      if (!doc.platforms.includes(row.platform)) { error = `client ${row.client} references unknown platform ${row.platform}`; break; }
      if (!allowedDispatch.has(row.dispatch)) { error = `client ${row.client} has invalid dispatch ${row.dispatch}`; break; }
      if (!allowedStatus.has(row.status)) { error = `client ${row.client} has invalid status ${row.status}`; break; }
      if (row.dispatch === 'runnable' && row.platform !== row.client) { error = `runnable client ${row.client} must use platform ${row.client}`; break; }
      if (row.dispatch === 'delegated' && row.platform === row.client) { error = `delegated client ${row.client} must use another platform`; break; }
    }
  }
  if (error) clientMapError = error; else clientMapDoc = doc;
}
add('client-map:schema', clientMapError === null,
  clientMapError ?? `config/client-map.json ${clientMapDoc.platforms.length} platforms / ${clientMapDoc.clients.length} clients`);
const clientMapRegistry = registryById.get('client-map') ?? null;
add('client-map:registered',
  clientMapRegistry?.path === 'config/client-map.json' && !clientMapRegistry?.kind,
  clientMapRegistry ? `doc-registry path=${clientMapRegistry.path}` : 'doc-registry entry client-map missing');
const configDirRegistry = registryById.get('dir-config') ?? null;
add('client-map:dir-registered',
  configDirRegistry?.kind === 'directory' && configDirRegistry?.path === 'config/',
  configDirRegistry ? `doc-registry path=${configDirRegistry.path}` : 'doc-registry entry dir-config missing');
const governanceListText = text('config/README.md');
add('client-map:governance-list',
  governanceListText.includes('config/client-map.json') && governanceListText.includes('唯一机器可读映射源'),
  'config/README.md governance list');

// 1c. The launch pack is the only startup entry: it must be byte-identical to the registered
// agents-launch-pack row, name the six run platforms in block 1, and not revive BP-1..BP-7.
const launchEntry = registryById.get('agents-launch-pack') ?? null;
const agentsDisk = readFileSha(path.join(root, 'AGENTS.md'));
const agentsText = text('AGENTS.md');
const blockOneStart = agentsText.search(/^##\s*1(?:\s|$)/m);
const blockTwoStart = agentsText.search(/^##\s*2(?:\s|$)/m);
const blockOne = blockOneStart >= 0 ? agentsText.slice(blockOneStart, blockTwoStart > blockOneStart ? blockTwoStart : undefined) : '';
const launchPlatforms = clientMapDoc ? clientMapDoc.platforms : [];
const missingLaunchPlatforms = launchPlatforms.filter((id) => !new RegExp(`(^|[^A-Za-z0-9_-])${id}([^A-Za-z0-9_-]|$)`).test(blockOne));
const staleBpLines = agentsText.split(/\r?\n/).filter((line) => /BP-[1-7]/.test(line) && !/(退役|历史|不适用|superseded)/.test(line));
add('launch-pack:agents',
  launchEntry !== null && launchEntry.path === 'AGENTS.md'
    && agentsDisk !== null && normalizeSha(launchEntry.sha256) === agentsDisk.sha256 && launchEntry.bytes === agentsDisk.bytes
    && missingLaunchPlatforms.length === 0 && staleBpLines.length === 0,
  launchEntry === null
    ? 'agents-launch-pack entry missing from docs/doc-registry.json'
    : `registry=${normalizeSha(launchEntry.sha256)}/${launchEntry.bytes}B disk=${agentsDisk ? `${agentsDisk.sha256}/${agentsDisk.bytes}B` : 'MISSING'} block1-missing=[${missingLaunchPlatforms.join(',')}] current-BP-lines=${staleBpLines.length}`);

// 1d. README §14 must keep the 23 registered top-level directories, including config/ and the
// two pure client install slots registered as dir-trae / dir-codebuddy.
const readmeText = text('README.md');
const readmeDirLine = readmeText.split(/\r?\n/).find((line) => line.includes('23 个') && line.includes('一级目录')) ?? '';
const missingReadmeIds = ['dir-trae', 'dir-codebuddy', 'dir-config'].filter((id) => !readmeDirLine.includes(id));
add('readme:23',
  readmeDirLine.length > 0 && readmeDirLine.includes('登记') && readmeDirLine.includes('config') && missingReadmeIds.length === 0,
  readmeDirLine.length === 0
    ? 'no README line with "23 个" and "一级目录"'
    : `registered line found; missing=[${missingReadmeIds.join(',')}]`);

// 2. Shared current from anchor.json must appear verbatim in the platform checklist's current section.
const anchor = json('versions/anchor.json');
const checklist = text('versions/平台接入清单.md');
const section = checklist.includes('### 8.33') ? checklist.slice(checklist.indexOf('### 8.33')) : '';
const pinned = anchor ? [
  anchor.engine?.version, anchor.checker?.version, anchor.judge?.version,
  anchor.contracts?.version, anchor.conformance?.version
].filter(Boolean) : [];
add('anchor:present', !!anchor, anchor ? 'anchor.json parsed' : 'anchor.json missing');
for (const v of pinned) add(`anchor:in-checklist:${v}`, section.includes(v), `§8.33 mentions ${v}`);

// 3. Manager version must match the docs-site current statement.
const pkg = json('architecture-manager/package.json');
const siteReadme = text('docs-site/README.md');
add('manager:version', !!pkg && siteReadme.includes(`现行管理台为 ${pkg.version}`),
  pkg ? `package.json=${pkg.version}` : 'package.json missing');

// 4. Platform count from disk must match config/client-map.json platforms; delegated client directories carry no bridge.json.
const platforms = fs.existsSync(root)
  ? fs.readdirSync(root, { withFileTypes: true })
      .filter(e => e.isDirectory() && fs.existsSync(path.join(root, e.name, 'bridge.json')))
      .map(e => e.name)
      .sort()
  : [];
const expectedPlatforms = clientMapDoc ? [...clientMapDoc.platforms].sort() : [];
add('platforms:count',
  expectedPlatforms.length > 0 && platforms.join(',') === expectedPlatforms.join(','),
  `disk=[${platforms.join(',')}] expected=[${expectedPlatforms.join(',')}]`);

// 5. No stale readouts left in the release gate doc.
const gate = text('architecture-manager/docs/发布门禁.md');
const stale = ['339 例左右', '69 files', '0.8.2 已发布'].filter(s => gate.includes(s));
add('gate:no-stale', gate.length > 0 && stale.length === 0, stale.length ? 'stale: ' + stale.join(' / ') : 'clean');

// 7. Delegate pointers (S3 P3): a client that only delegates must name a registered platform.
const delegatesParsed = readJsonStrict('versions/delegate-pointers.json');
const delegateRows = delegatesParsed.ok && Array.isArray(delegatesParsed.value?.pointers) ? delegatesParsed.value.pointers : null;
add('delegate-pointers:present',
  delegatesParsed.ok && delegatesParsed.value?.schema === 'ai-delegate-pointers/v1' && delegateRows !== null && delegateRows.length > 0,
  delegatesParsed.ok
    ? `schema=${delegatesParsed.value?.schema} pointers=${delegateRows ? delegateRows.length : 'not-an-array'}`
    : `versions/delegate-pointers.json ${delegatesParsed.reason}`);
if (delegateRows !== null) {
  const clients = delegateRows.map((row) => row?.client);
  add('delegate-pointers:unique',
    clients.every((client) => typeof client === 'string' && client.length > 0) && new Set(clients).size === clients.length,
    clients.join(','));
  for (const row of delegateRows) {
    const client = row?.client;
    if (typeof client !== 'string' || client.length === 0) {
      add('delegate-pointers:<invalid>:shape', false, 'client must be a non-empty string');
      continue;
    }
    const clientAbs = typeof row.clientPath === 'string' ? path.join(root, row.clientPath) : null;
    add(`delegate-pointers:${client}:client-dir`, clientAbs !== null && insideRoot(clientAbs) && isDirectory(clientAbs), `clientPath=${row.clientPath}`);
    add(`delegate-pointers:${client}:not-a-platform`, !platforms.includes(client), `client=${client} (registered: ${platforms.join(',')})`);
    add(`delegate-pointers:${client}:target`,
      typeof row.delegatesTo === 'string' && row.delegatesTo !== client && platforms.includes(row.delegatesTo),
      `delegatesTo=${row.delegatesTo} (registered: ${platforms.join(',')})`);
    const mapRow = (clientMapDoc?.clients ?? []).find((entry) => entry.client === client);
    add(`delegate-pointers:${client}:client-map`,
      mapRow?.dispatch === 'delegated' && mapRow?.platform === row.delegatesTo,
      `client-map platform=${mapRow?.platform} dispatch=${mapRow?.dispatch}`);
  }
}

// 8. Derived documentation blocks (Map 103 PE.1a, #114-1).
const deriveReport = runDeriveDocs(root, { mode: 'check' });
for (const chk of deriveReport.checks) {
  add(chk.id, chk.ok, chk.detail);
}

const failed = checks.filter(c => !c.ok);
const report = {
  schema: 'architecture-manager-governance-drift/v1',
  mode: warn ? 'warn' : 'fail',
  workspaceRoot: root,
  managerRoot,
  checkedAt: new Date().toISOString(),
  checks,
  failed: failed.map(c => c.id),
  ok: failed.length === 0
};
console.log(JSON.stringify(report, null, 2));
if (failed.length && !warn) {
  console.error(`GOVERNANCE_DRIFT: ${failed.length} check(s) failed: ${failed.map(c => c.id).join(', ')}`);
  process.exitCode = 1;
}
