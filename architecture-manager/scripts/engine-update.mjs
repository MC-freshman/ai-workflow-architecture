// Safe, backup-first engine package updater for a Sunmao workspace.
//
// Default mode is a dry-run plan (JSON only, zero writes). `--apply` copies
// every target file that will be changed or deleted into
// <workspace>/.sunmao/backup/engine-update-<id>/ before modifying a single
// byte, then updates only allowlisted engine packages and refreshes touched
// tool/registry.json sha256 prefixes while preserving all private entries.
// `--rollback <id>` restores backed-up bytes exactly and reports every failure.
//
// Never overwrites config/client-map.json, existing hosts/*.json, share/,
// docs/, versions/, tool/skills/, platform */runtime/ or private packages.
//
// usage: node scripts/engine-update.mjs --from <clean-release-dir> --workspace <dir> [--apply] [--id <id>]
//        node scripts/engine-update.mjs --workspace <dir> --rollback <id>
import { createHash, randomUUID } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

export const ENGINE_TOOL_PACKAGES = Object.freeze([
  'wf-kernel',
  'wf-runner',
  'runtime-contracts',
  'repo-lint',
  'harness-adapters',
  'environment-bridge',
  'environment-renderer',
  'environment-probe',
  'item-update-common',
  'architecture-ops',
  'platform-conformance',
  'team-group',
  'wf-hub-mcp'
]);
export const ENGINE_RUNTIME_PREFIX = 'architecture-manager/src/runtime/';
const RUNTIME_PACKAGE_ID = 'architecture-manager/src/runtime';
const SKIP_DIRS = new Set(['.git', 'node_modules', '__pycache__', '.pytest_cache']);
const PLATFORM_RUNTIME_RE = /^(?:codex|dsh|workbuddy|zcode|qoder|qoder-cn|doubao|trae|codebuddy)\/runtime(?:\/|$)/;
const SHA_PREFIX_RE = /^[0-9a-f]{12,64}$/i;
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$/;

function normalizeRel(rel) {
  return String(rel).replaceAll('\\', '/').replace(/^\.\//, '');
}

function sha256Bytes(bytes) {
  return createHash('sha256').update(bytes).digest('hex');
}

function sha256File(abs) {
  return sha256Bytes(readFileSync(abs));
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isHostDescriptorPath(rel) {
  return /^tool\/harness-adapters\/hosts\/[^/]+\.json$/i.test(normalizeRel(rel));
}

function isPrivateTeamRegistry(rel) {
  return normalizeRel(rel) === 'tool/team-group/registry.json';
}

export function isProtectedEnginePath(rel) {
  const norm = normalizeRel(rel);
  if (!norm) return true;
  if (norm === 'config/client-map.json') return true;
  if (/^(?:share|docs|versions|inbox|tool\/skills|local\/runtime|local\/backup|\.sunmao|\.git)(?:\/|$)/.test(norm)) return true;
  if (PLATFORM_RUNTIME_RE.test(norm)) return true;
  if (/(?:^|\/)runtime\//.test(norm) && !norm.startsWith(ENGINE_RUNTIME_PREFIX)) return true;
  if (isHostDescriptorPath(norm)) return true;
  if (isPrivateTeamRegistry(norm)) return true;
  return false;
}

export function enginePackageIdForPath(rel) {
  const norm = normalizeRel(rel);
  if (norm.startsWith(ENGINE_RUNTIME_PREFIX)) return RUNTIME_PACKAGE_ID;
  const match = norm.match(/^tool\/([^/]+)\/(.+)$/);
  if (match && ENGINE_TOOL_PACKAGES.includes(match[1])) return match[1];
  return null;
}

export function writeAtomicFile(target, data) {
  mkdirSync(dirname(target), { recursive: true });
  const temp = `${target}.engine-update-${process.pid}-${randomUUID().slice(0, 8)}.tmp`;
  try {
    writeFileSync(temp, data);
    renameSync(temp, target);
  } catch (error) {
    try { unlinkSync(temp); } catch { /* temp may not exist */ }
    throw error;
  }
}

function walkFiles(base) {
  const files = [];
  const walk = (dir, prefix) => {
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
        walk(join(dir, entry.name), prefix ? `${prefix}/${entry.name}` : entry.name);
      } else if (entry.isFile()) {
        files.push(prefix ? `${prefix}/${entry.name}` : entry.name);
      }
    }
  };
  if (!existsSync(base) || !statSync(base).isDirectory()) return files;
  walk(base, '');
  return files.sort();
}

export function validateEngineDescriptor(root, label = 'workspace') {
  const file = join(root, 'sunmao.engine.json');
  if (!existsSync(file)) return { label, present: false, ok: true, file, value: null, issues: [] };
  let value;
  try {
    value = JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
  } catch (error) {
    return { label, present: true, ok: false, file, value: null, issues: [{ code: 'DESCRIPTOR_UNPARSEABLE', message: String(error?.message ?? error) }] };
  }
  const issues = [];
  if (!isPlainObject(value)) {
    issues.push({ code: 'DESCRIPTOR_NOT_OBJECT', message: 'sunmao.engine.json must be a JSON object' });
  } else {
    if ('schema' in value && (typeof value.schema !== 'string' || !value.schema.trim())) {
      issues.push({ code: 'DESCRIPTOR_SCHEMA_INVALID', message: 'schema must be a non-empty string when present' });
    }
    if ('packages' in value) {
      const packages = value.packages;
      if (Array.isArray(packages)) {
        for (const entry of packages) {
          if (!isPlainObject(entry) || typeof entry.id !== 'string' || !entry.id.trim()) {
            issues.push({ code: 'DESCRIPTOR_PACKAGE_ENTRY_INVALID', message: 'packages[] entries need string id' });
            continue;
          }
          if ('sha256' in entry && (typeof entry.sha256 !== 'string' || !SHA_PREFIX_RE.test(entry.sha256))) {
            issues.push({ code: 'DESCRIPTOR_PACKAGE_SHA_INVALID', message: `packages[${entry.id}].sha256 must be 12-64 hex` });
          }
        }
      } else if (isPlainObject(packages)) {
        for (const [id, entry] of Object.entries(packages)) {
          const hash = typeof entry === 'string' ? entry : (isPlainObject(entry) ? entry.sha256 : null);
          if (hash !== undefined && hash !== null && (typeof hash !== 'string' || !SHA_PREFIX_RE.test(hash))) {
            issues.push({ code: 'DESCRIPTOR_PACKAGE_SHA_INVALID', message: `packages.${id}.sha256 must be 12-64 hex` });
          }
        }
      } else {
        issues.push({ code: 'DESCRIPTOR_PACKAGES_INVALID', message: 'packages must be an object or array when present' });
      }
    }
  }
  return { label, present: true, ok: issues.length === 0, file, value, issues };
}

function descriptorPackageHashes(value) {
  const hashes = new Map();
  if (!isPlainObject(value) || !('packages' in value)) return hashes;
  if (Array.isArray(value.packages)) {
    for (const entry of value.packages) {
      if (isPlainObject(entry) && typeof entry.id === 'string' && typeof entry.sha256 === 'string') hashes.set(entry.id, entry.sha256.toLowerCase());
    }
  } else if (isPlainObject(value.packages)) {
    for (const [id, entry] of Object.entries(value.packages)) {
      const hash = typeof entry === 'string' ? entry : (isPlainObject(entry) ? entry.sha256 : null);
      if (typeof hash === 'string') hashes.set(id, hash.toLowerCase());
    }
  }
  return hashes;
}

function sourcePackages(sourceRoot) {
  const packages = [];
  for (const id of ENGINE_TOOL_PACKAGES) {
    const dir = join(sourceRoot, 'tool', id);
    if (!existsSync(dir) || !statSync(dir).isDirectory()) continue;
    packages.push({
      id,
      kind: 'tool',
      sourceDir: dir,
      targetDir: join(sourceRoot, '..', '..', 'workspace', 'tool', id),
      files: walkFiles(dir).map((rel) => `tool/${id}/${rel}`)
    });
  }
  const runtimeDir = join(sourceRoot, 'architecture-manager', 'src', 'runtime');
  if (existsSync(runtimeDir) && statSync(runtimeDir).isDirectory()) {
    packages.push({
      id: RUNTIME_PACKAGE_ID,
      kind: 'runtime',
      sourceDir: runtimeDir,
      targetDir: join(sourceRoot, '..', '..', 'workspace', 'architecture-manager', 'src', 'runtime'),
      files: walkFiles(runtimeDir).map((rel) => `${ENGINE_RUNTIME_PREFIX}${rel}`)
    });
  }
  return packages;
}

function packageSumsNames(sourceSumsText, id) {
  const excluded = id === 'team-group' ? new Set(['registry.json']) : new Set();
  const names = [];
  for (const line of String(sourceSumsText).split(/\r?\n/)) {
    if (!line.trim()) continue;
    const index = line.indexOf('  ');
    if (index < 0) continue;
    const name = line.slice(index + 2).replaceAll('\\', '/');
    if (!excluded.has(name)) names.push(name);
  }
  return [...new Set(names)];
}

function previewResealedSums(workspaceRoot, pkg, entries, deletions) {
  if (pkg.kind !== 'tool') return null;
  const sourceSumsAbs = join(pkg.sourceDir, 'SHA256SUMS');
  if (!existsSync(sourceSumsAbs)) return null;
  const sourceSumsText = readFileSync(sourceSumsAbs, 'utf8');
  const sourceNames = packageSumsNames(sourceSumsText, pkg.id);
  const excluded = pkg.id === 'team-group' ? new Set(['registry.json']) : new Set();
  const deletedNames = new Set(deletions.map((rel) => {
    const prefix = `tool/${pkg.id}/`;
    return rel.startsWith(prefix) ? rel.slice(prefix.length) : rel;
  }));
  const planned = new Map();
  for (const entry of entries) {
    if (entry.action === 'unchanged') continue;
    const prefix = `tool/${pkg.id}/`;
    if (!entry.path.startsWith(prefix)) continue;
    const name = entry.path.slice(prefix.length);
    if (name === 'SHA256SUMS' || excluded.has(name)) continue;
    planned.set(name, entry.sourceAbs);
  }
  const names = new Set(sourceNames);
  const packageDir = join(workspaceRoot, 'tool', pkg.id);
  for (const sub of walkFiles(packageDir)) {
    if (excluded.has(sub) || sub === 'SHA256SUMS' || deletedNames.has(sub)) continue;
    if (sourceNames.includes(sub) || planned.has(sub) || isProtectedEnginePath(`tool/${pkg.id}/${sub}`)) names.add(sub);
  }
  const lines = [...names].sort().map((name) => {
    if (planned.has(name)) return `${sha256File(planned.get(name))}  ${name}`;
    if (deletedNames.has(name)) return null;
    const abs = join(packageDir, ...name.split('/'));
    if (existsSync(abs)) return `${sha256File(abs)}  ${name}`;
    const sourceAbs = join(pkg.sourceDir, ...name.split('/'));
    if (existsSync(sourceAbs)) return `${sha256File(sourceAbs)}  ${name}`;
    return null;
  }).filter(Boolean);
  return Buffer.from(`${lines.join('\n')}\n`, 'utf8');
}

function matchesDigest(declared, fullDigest) {
  const expected = String(declared).toLowerCase();
  return SHA_PREFIX_RE.test(expected) && String(fullDigest).toLowerCase().startsWith(expected);
}

function buildChangeSet({ from, workspace }) {
  const errors = [];
  const warnings = [];
  if (!from) errors.push({ code: 'MISSING_FROM', message: '--from <clean-release-dir> is required' });
  if (!workspace) errors.push({ code: 'MISSING_WORKSPACE', message: '--workspace <dir> is required' });
  if (errors.length) return { errors, warnings, packages: [], protectedSkipped: [] };
  const sourceRoot = resolve(from);
  const workspaceRoot = resolve(workspace);
  if (!existsSync(sourceRoot) || !statSync(sourceRoot).isDirectory()) errors.push({ code: 'FROM_NOT_FOUND', message: `release source is not a directory: ${sourceRoot}` });
  if (!existsSync(workspaceRoot) || !statSync(workspaceRoot).isDirectory()) errors.push({ code: 'WORKSPACE_NOT_FOUND', message: `workspace is not a directory: ${workspaceRoot}` });
  if (errors.length) return { errors, warnings, packages: [], protectedSkipped: [] };

  const workspaceDescriptor = validateEngineDescriptor(workspaceRoot, 'workspace');
  const sourceDescriptor = validateEngineDescriptor(sourceRoot, 'source');
  if (!workspaceDescriptor.ok) errors.push({ code: 'ENGINE_DESCRIPTOR_INVALID', message: 'workspace sunmao.engine.json failed validation', issues: workspaceDescriptor.issues });
  if (!sourceDescriptor.ok) errors.push({ code: 'ENGINE_DESCRIPTOR_INVALID', message: 'release sunmao.engine.json failed validation', issues: sourceDescriptor.issues });
  const declaredHashes = descriptorPackageHashes(sourceDescriptor.value);

  const rawPackages = sourcePackages(sourceRoot);
  if (!rawPackages.length) errors.push({ code: 'ENGINE_UPDATE_SOURCE_EMPTY', message: 'release source contains no allowlisted engine packages' });
  const packages = [];
  const allProtectedSkipped = [];
  for (const raw of rawPackages) {
    const entries = [];
    const skipped = [];
    for (const rel of raw.files) {
      const sourceAbs = join(sourceRoot, ...rel.split('/'));
      const targetAbs = join(workspaceRoot, ...rel.split('/'));
      if (isProtectedEnginePath(rel)) {
        const canCreateProtected = (isHostDescriptorPath(rel) || isPrivateTeamRegistry(rel)) && !existsSync(targetAbs);
        if (!canCreateProtected) {
          skipped.push({ path: rel, reason: isHostDescriptorPath(rel) ? 'host-descriptor-preserved' : 'protected-path' });
          continue;
        }
      }
      const sourceSha = sha256File(sourceAbs);
      const existed = existsSync(targetAbs) && statSync(targetAbs).isFile();
      const action = !existed ? 'create' : (sha256File(targetAbs) === sourceSha ? 'unchanged' : 'update');
      entries.push({
        path: rel,
        packageId: raw.id,
        kind: raw.kind,
        sourceAbs,
        targetAbs,
        action,
        sha256: sourceSha,
        size: statSync(sourceAbs).size
      });
    }
    allProtectedSkipped.push(...skipped);
    const deletions = [];
    if (raw.kind === 'tool') {
      const expected = new Set(raw.files.map(normalizeRel));
      const packageDir = join(workspaceRoot, 'tool', raw.id);
      for (const sub of walkFiles(packageDir)) {
        const rel = `tool/${raw.id}/${sub}`;
        if (expected.has(rel)) continue;
        if (isProtectedEnginePath(rel) || (raw.id === 'team-group' && sub === 'registry.json')) continue;
        deletions.push({ path: rel, packageId: raw.id, targetAbs: join(workspaceRoot, ...rel.split('/')), action: 'delete' });
      }
    }
    const sourceSumsAbs = raw.kind === 'tool' ? join(sourceRoot, 'tool', raw.id, 'SHA256SUMS') : null;
    const sourceSumsExists = Boolean(sourceSumsAbs && existsSync(sourceSumsAbs));
    const sourceSumsDigest = sourceSumsExists ? sha256File(sourceSumsAbs) : null;
    if (raw.kind === 'tool' && declaredHashes.has(raw.id)) {
      if (!sourceSumsExists) {
        warnings.push({ code: 'PACKAGE_SUMS_MISSING', packageId: raw.id, message: 'descriptor declares sha256 but release lacks SHA256SUMS' });
      } else if (!matchesDigest(declaredHashes.get(raw.id), sourceSumsDigest)) {
        errors.push({
          code: 'ENGINE_DESCRIPTOR_MISMATCH',
          packageId: raw.id,
          declared: declaredHashes.get(raw.id),
          actual: sourceSumsDigest.slice(0, declaredHashes.get(raw.id).length)
        });
      }
    }
    const sumsNeedsRewrite = raw.kind === 'tool' && (
      raw.id === 'harness-adapters'
      || raw.id === 'team-group'
      || deletions.length > 0
      || skipped.some((item) => isHostDescriptorPath(item.path))
    );
    let expectedSumsDigest = sourceSumsDigest;
    if (raw.kind === 'tool' && sumsNeedsRewrite) {
      const preview = previewResealedSums(workspaceRoot, raw, entries, deletions.map((item) => item.path));
      if (preview) expectedSumsDigest = sha256Bytes(preview);
    }
    packages.push({
      id: raw.id,
      kind: raw.kind,
      sourceDir: raw.sourceDir,
      targetDir: join(workspaceRoot, ...(raw.kind === 'tool' ? ['tool', raw.id] : ['architecture-manager', 'src', 'runtime'])),
      files: entries,
      deletions,
      skipped,
      sourceSumsDigest,
      expectedSumsDigest,
      sumsNeedsRewrite,
      descriptorSha256: declaredHashes.has(raw.id) ? declaredHashes.get(raw.id) : null
    });
  }
  return {
    errors,
    warnings,
    sourceRoot,
    workspaceRoot,
    packages,
    protectedSkipped: allProtectedSkipped,
    descriptors: {
      workspace: { present: workspaceDescriptor.present, ok: workspaceDescriptor.ok, issues: workspaceDescriptor.issues },
      source: { present: sourceDescriptor.present, ok: sourceDescriptor.ok, issues: sourceDescriptor.issues }
    }
  };
}

function planRegistryRefresh(workspaceRoot, packages) {
  const registryPath = join(workspaceRoot, 'tool', 'registry.json');
  const result = { registryPath, exists: false, updates: [], document: null, nextText: null, error: null };
  if (!existsSync(registryPath)) return result;
  result.exists = true;
  let doc;
  try {
    doc = JSON.parse(readFileSync(registryPath, 'utf8').replace(/^\uFEFF/, ''));
  } catch (error) {
    result.error = { code: 'REGISTRY_UNPARSEABLE', message: String(error?.message ?? error) };
    return result;
  }
  if (!isPlainObject(doc)) {
    result.error = { code: 'REGISTRY_UNPARSEABLE', message: 'tool/registry.json must be a JSON object' };
    return result;
  }
  result.document = doc;
  for (const pkg of packages) {
    if (pkg.kind !== 'tool' || !pkg.expectedSumsDigest) continue;
    const prefix = pkg.expectedSumsDigest.slice(0, 12);
    for (const list of Object.values(doc)) {
      if (!Array.isArray(list)) continue;
      for (const row of list) {
        if (!isPlainObject(row)) continue;
        if ((row.path === pkg.id || row.id === pkg.id) && typeof row.sha256 === 'string' && row.sha256 !== prefix) {
          row.sha256 = prefix;
          result.updates.push({ id: pkg.id, sha256: prefix });
        }
      }
    }
  }
  const seen = new Set();
  result.updates = result.updates.filter((item) => {
    const key = `${item.id}:${item.sha256}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  result.nextText = `${JSON.stringify(doc, null, 2)}\n`;
  return result;
}

export function planEngineUpdate({ from, workspace, id } = {}) {
  const data = buildChangeSet({ from, workspace });
  const errors = [...data.errors];
  const warnings = [...data.warnings];
  let registryRefresh = { registryPath: null, exists: false, updates: [] };
  let changesCount = 0;
  let registryChanged = false;
  if (!errors.length) {
    const refresh = planRegistryRefresh(data.workspaceRoot, data.packages);
    if (refresh.error) errors.push(refresh.error);
    registryRefresh = { registryPath: refresh.registryPath, exists: refresh.exists, updates: refresh.updates };
    registryChanged = refresh.updates.length > 0 && refresh.nextText !== readFileSync(refresh.registryPath, 'utf8');
    changesCount = data.packages.reduce((sum, pkg) => sum + pkg.files.filter((item) => item.action !== 'unchanged').length + pkg.deletions.length, 0)
      + (registryChanged ? 1 : 0);
  }
  const ok = errors.length === 0 && data.packages.length > 0;
  return {
    schema: 'sunmao-engine-update-plan/v1',
    mode: 'dry-run',
    apply: false,
    ok,
    id: id || null,
    from: data.sourceRoot || null,
    workspace: data.workspaceRoot || null,
    packages: data.packages.map((pkg) => ({
      id: pkg.id,
      kind: pkg.kind,
      targetDir: pkg.targetDir,
      fileCount: pkg.files.length,
      changeCount: pkg.files.filter((item) => item.action !== 'unchanged').length,
      deleteCount: pkg.deletions.length,
      protectedSkipped: pkg.skipped,
      sourceSumsDigest: pkg.sourceSumsDigest,
      expectedSumsDigest: pkg.expectedSumsDigest,
      sumsNeedsRewrite: pkg.sumsNeedsRewrite,
      descriptorSha256: pkg.descriptorSha256
    })),
    changesCount,
    protectedSkipped: data.protectedSkipped,
    registryRefresh: { ...registryRefresh, changed: registryChanged },
    descriptors: data.descriptors || null,
    errors,
    warnings
  };
}

function safeTarget(workspaceRoot, rel) {
  const norm = normalizeRel(rel);
  if (!norm || norm.split('/').some((part) => part === '..' || part === '.' || part === '')) {
    throw new Error(`UNSAFE_PATH: ${rel}`);
  }
  const abs = resolve(workspaceRoot, ...norm.split('/'));
  if (!abs.startsWith(resolve(workspaceRoot) + sep)) throw new Error(`UNSAFE_PATH: ${rel}`);
  return abs;
}

function backupEntriesFor(workspaceRoot, paths) {
  return [...new Set(paths)].sort().map((rel) => {
    const targetAbs = safeTarget(workspaceRoot, rel);
    const existed = existsSync(targetAbs) && statSync(targetAbs).isFile();
    return {
      path: normalizeRel(rel),
      existed,
      sha256: existed ? sha256File(targetAbs) : null,
      backupRel: existed ? `files/${normalizeRel(rel)}` : null
    };
  });
}

function rollbackFromBackup(workspaceRoot, backupDir, manifest, writeFile) {
  const restored = [];
  const removed = [];
  const rollbackErrors = [];
  const entries = Array.isArray(manifest.entries) ? manifest.entries : [];
  for (const entry of entries) {
    let targetAbs;
    try {
      targetAbs = safeTarget(workspaceRoot, entry.path);
    } catch (error) {
      rollbackErrors.push({ path: entry.path ?? null, code: 'UNSAFE_PATH', error: String(error?.message ?? error) });
      continue;
    }
    try {
      if (entry.existed) {
        if (!entry.backupRel) throw new Error('BACKUP_ENTRY_MISSING_PATH');
        const backupAbs = join(backupDir, ...String(entry.backupRel).split('/'));
        if (!existsSync(backupAbs)) throw new Error(`BACKUP_FILE_MISSING:${entry.backupRel}`);
        writeFile(targetAbs, readFileSync(backupAbs));
        restored.push(entry.path);
      } else if (existsSync(targetAbs)) {
        unlinkSync(targetAbs);
        removed.push(entry.path);
      }
    } catch (error) {
      rollbackErrors.push({ path: entry.path ?? null, code: error?.code ?? 'ROLLBACK_FAILED', error: String(error?.message ?? error) });
    }
  }
  return { restored, removed, rollbackErrors };
}

export function rollbackEngineUpdate({ workspace, id, writeFile = writeAtomicFile } = {}) {
  const result = { schema: 'sunmao-engine-update-rollback/v1', ok: false, id: id || null, workspace: workspace ? resolve(workspace) : null, restored: [], removed: [], rollbackErrors: [] };
  if (!workspace || !existsSync(workspace) || !statSync(workspace).isDirectory()) {
    result.error = 'WORKSPACE_NOT_FOUND';
    result.rollbackErrors.push({ path: null, code: 'WORKSPACE_NOT_FOUND', error: 'workspace directory is missing' });
    return result;
  }
  if (!id || !ID_RE.test(String(id))) {
    result.error = 'INVALID_BACKUP_ID';
    result.rollbackErrors.push({ path: null, code: 'INVALID_BACKUP_ID', error: `invalid backup id: ${id}` });
    return result;
  }
  const backupDir = join(resolve(workspace), '.sunmao', 'backup', `engine-update-${id}`);
  const manifestPath = join(backupDir, 'manifest.json');
  if (!existsSync(manifestPath)) {
    result.error = 'BACKUP_NOT_FOUND';
    result.rollbackErrors.push({ path: null, code: 'BACKUP_NOT_FOUND', error: `backup manifest missing: ${manifestPath}` });
    return result;
  }
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  } catch (error) {
    result.error = 'BACKUP_MANIFEST_UNPARSEABLE';
    result.rollbackErrors.push({ path: null, code: 'BACKUP_MANIFEST_UNPARSEABLE', error: String(error?.message ?? error) });
    return result;
  }
  const outcome = rollbackFromBackup(resolve(workspace), backupDir, manifest, writeFile);
  result.restored = outcome.restored;
  result.removed = outcome.removed;
  result.rollbackErrors = outcome.rollbackErrors;
  result.ok = outcome.rollbackErrors.length === 0;
  if (!result.ok) result.error = 'ROLLBACK_FAILED';
  return result;
}

function finalSumsForPackage(changeSet, pkg) {
  if (pkg.kind !== 'tool') return null;
  if (pkg.sumsNeedsRewrite) return previewResealedSums(changeSet.workspaceRoot, pkg, pkg.files, pkg.deletions.map((item) => item.path));
  const sourceSumsAbs = join(pkg.sourceDir, 'SHA256SUMS');
  return existsSync(sourceSumsAbs) ? readFileSync(sourceSumsAbs) : null;
}

export function applyEngineUpdate({ from, workspace, id, writeFile = writeAtomicFile, now = new Date() } = {}) {
  const schema = 'sunmao-engine-update/v1';
  const data = buildChangeSet({ from, workspace });
  const baseFailure = (extra = {}) => ({
    schema,
    ok: false,
    applied: false,
    id: id || null,
    from: data.sourceRoot || (from ? resolve(from) : null),
    workspace: data.workspaceRoot || (workspace ? resolve(workspace) : null),
    updatedPackages: [],
    filesChanged: 0,
    filesCreated: 0,
    filesDeleted: 0,
    registryRefreshed: [],
    protectedSkipped: data.protectedSkipped || [],
    rollbackErrors: [],
    errors: [],
    warnings: data.warnings || [],
    ...extra
  });
  if (data.errors.length) return baseFailure({ errors: data.errors });
  const refresh = planRegistryRefresh(data.workspaceRoot, data.packages);
  if (refresh.error) return baseFailure({ errors: [refresh.error] });

  const ops = [];
  for (const pkg of data.packages) {
    for (const entry of pkg.files) {
      if (entry.action === 'unchanged') continue;
      ops.push({ kind: 'write-file', path: entry.path, sourceAbs: entry.sourceAbs, targetAbs: entry.targetAbs, packageId: pkg.id });
    }
    for (const deletion of pkg.deletions) {
      ops.push({ kind: 'delete-file', path: deletion.path, targetAbs: deletion.targetAbs, packageId: pkg.id });
    }
    if (pkg.kind === 'tool') {
      const sumsAbs = join(data.workspaceRoot, 'tool', pkg.id, 'SHA256SUMS');
      const finalBytes = finalSumsForPackage(data, pkg);
      if (finalBytes) {
        const existing = existsSync(sumsAbs) ? readFileSync(sumsAbs) : null;
        if (!existing || !existing.equals(finalBytes)) {
          ops.push({ kind: 'write-file', path: `tool/${pkg.id}/SHA256SUMS`, targetAbs: sumsAbs, finalBytes, packageId: pkg.id });
        }
      }
    }
  }
  let registryChanged = false;
  if (refresh.exists && refresh.nextText) {
    const currentText = readFileSync(refresh.registryPath, 'utf8');
    if (refresh.nextText !== currentText) {
      registryChanged = true;
      ops.push({ kind: 'write-file', path: 'tool/registry.json', targetAbs: refresh.registryPath, finalText: refresh.nextText });
    }
  }
  if (!ops.length) {
    return {
      schema,
      ok: true,
      applied: false,
      id: null,
      from: data.sourceRoot,
      workspace: data.workspaceRoot,
      updatedPackages: [],
      filesChanged: 0,
      filesCreated: 0,
      filesDeleted: 0,
      registryRefreshed: [],
      protectedSkipped: data.protectedSkipped,
      warnings: data.warnings,
      rollbackErrors: [],
      errors: []
    };
  }

  const updateId = id || `${now.toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z')}-${randomUUID().slice(0, 6)}`;
  if (!ID_RE.test(updateId)) {
    return baseFailure({ errors: [{ code: 'INVALID_UPDATE_ID', message: 'id must match [A-Za-z0-9][A-Za-z0-9._-]{0,80}' }] });
  }
  const backupDir = join(data.workspaceRoot, '.sunmao', 'backup', `engine-update-${updateId}`);
  const backupEntries = backupEntriesFor(data.workspaceRoot, ops.map((op) => op.path));
  const manifest = {
    schema: 'sunmao-engine-update-backup/v1',
    id: updateId,
    createdAt: now.toISOString(),
    from: data.sourceRoot,
    workspace: data.workspaceRoot,
    packages: data.packages.map((pkg) => pkg.id),
    entries: backupEntries
  };
  const report = {
    schema,
    ok: false,
    applied: false,
    id: updateId,
    from: data.sourceRoot,
    workspace: data.workspaceRoot,
    backupDir,
    updatedPackages: [...new Set(ops.map((op) => op.packageId).filter(Boolean))].sort(),
    filesChanged: 0,
    filesCreated: 0,
    filesDeleted: 0,
    registryRefreshed: registryChanged ? refresh.updates : [],
    protectedSkipped: data.protectedSkipped,
    warnings: data.warnings,
    rollbackErrors: [],
    errors: []
  };

  try {
    for (const entry of backupEntries) {
      if (!entry.existed) continue;
      const backupAbs = join(backupDir, ...String(entry.backupRel).split('/'));
      mkdirSync(dirname(backupAbs), { recursive: true });
      const targetAbs = safeTarget(data.workspaceRoot, entry.path);
      copyFileSync(targetAbs, backupAbs);
      if (sha256File(backupAbs) !== entry.sha256) throw Object.assign(new Error(`backup digest mismatch: ${entry.path}`), { code: 'BACKUP_VERIFY_FAILED' });
    }
    mkdirSync(backupDir, { recursive: true });
    writeFileSync(join(backupDir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');
  } catch (error) {
    return baseFailure({ id: updateId, backupDir, errors: [{ code: 'BACKUP_FAILED', message: String(error?.message ?? error) }] });
  }

  try {
    for (const op of ops) {
      const targetAbs = safeTarget(data.workspaceRoot, op.path);
      if (op.kind === 'delete-file') {
        if (existsSync(targetAbs)) unlinkSync(targetAbs);
        report.filesDeleted += 1;
        continue;
      }
      const bytes = op.finalBytes ?? (typeof op.finalText === 'string' ? Buffer.from(op.finalText, 'utf8') : readFileSync(op.sourceAbs));
      const existed = existsSync(targetAbs);
      writeFile(targetAbs, bytes);
      if (existed) report.filesChanged += 1;
      else report.filesCreated += 1;
    }
  } catch (error) {
    const rollback = rollbackFromBackup(data.workspaceRoot, backupDir, manifest, writeFile);
    report.errors.push({ code: 'ENGINE_UPDATE_APPLY_FAILED', message: String(error?.message ?? error), cause: error?.code ?? null });
    report.rollback = { restored: rollback.restored, removed: rollback.removed };
    report.rollbackErrors = rollback.rollbackErrors;
    report.applied = false;
    report.ok = false;
    report.updatedPackages = [];
    report.registryRefreshed = [];
    return report;
  }
  report.ok = true;
  report.applied = true;
  return report;
}

function parseCliArgs(argv) {
  const args = { from: null, workspace: null, apply: false, id: null, rollback: null };
  for (let i = 0; i < argv.length; i += 1) {
    const item = argv[i];
    if (item === '--from') { args.from = argv[i + 1] || null; i += 1; if (!args.from) throw new Error('MISSING_INPUT: --from 需要目录路径'); }
    else if (item === '--workspace') { args.workspace = argv[i + 1] || null; i += 1; if (!args.workspace) throw new Error('MISSING_INPUT: --workspace 需要目录路径'); }
    else if (item === '--id') { args.id = argv[i + 1] || null; i += 1; if (!args.id) throw new Error('MISSING_INPUT: --id 需要标识'); }
    else if (item === '--apply') args.apply = true;
    else if (item === '--rollback') { args.rollback = argv[i + 1] || null; i += 1; if (!args.rollback) throw new Error('MISSING_INPUT: --rollback 需要备份 id'); }
    else throw new Error(`UNKNOWN_ARGUMENT: ${item}`);
  }
  if (args.apply && args.rollback) throw new Error('CONFLICTING_MODES: --apply 与 --rollback 不能同时使用');
  return args;
}

function isMainModule() {
  if (!process.argv[1]) return false;
  try {
    const self = fileURLToPath(import.meta.url);
    const entry = resolve(process.argv[1]);
    return process.platform === 'win32' ? self.toLowerCase() === entry.toLowerCase() : self === entry;
  } catch {
    return false;
  }
}

function main() {
  try {
    const args = parseCliArgs(process.argv.slice(2));
    let report;
    if (args.rollback) report = rollbackEngineUpdate({ workspace: args.workspace, id: args.rollback });
    else if (args.apply) report = applyEngineUpdate({ from: args.from, workspace: args.workspace, id: args.id || undefined });
    else report = planEngineUpdate({ from: args.from, workspace: args.workspace, id: args.id || undefined });
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    if (!report.ok) process.exitCode = 1;
  } catch (error) {
    process.stdout.write(`${JSON.stringify({ ok: false, error: 'INVALID_ARGUMENT', message: String(error?.message ?? error) }, null, 2)}\n`);
    process.exitCode = 1;
  }
}

if (isMainModule()) main();
