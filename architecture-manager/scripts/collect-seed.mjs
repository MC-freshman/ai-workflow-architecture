// Collects the three shared repositories' current-pointer releases plus the
// tool skills body into architecture-manager/seed/ for installer bundling
// (owner requirement ①, rulings 2026-10-13/14). Pointer semantics follow the
// software-registry S-P2 adjudication: a registry entry's `current` is the
// path of its pointer file, and the pointer's `version` selects the release.
// Only the current-pointer face is collected — never the frozen history
// (BP-3 minimality). The seed is a regenerable derivative; the workspace
// repositories stay the single source of truth (BP-7).
//
// Profiles (--profile starter|governance; default governance):
//   governance — full registry-driven collection plus tool/skills (legacy default).
//   starter — starter allowlist only: filtered registries, allowed packages,
//     software gateway specials, and local/; the market tool/skills library is
//     never collected.
import { chmodSync, existsSync, mkdirSync, readdirSync, readFileSync, statSync, copyFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { sha256 } from '../src/core/hash.mjs';
import { parseJson } from '../src/core/json.mjs';
import { STARTER_TOOL_PACKAGES, STARTER_AGENT_PACKAGES, STARTER_SOFTWARE_PACKAGES } from './export-governance-public.mjs';

const scriptRoot = dirname(fileURLToPath(import.meta.url));
const REPOS = ['tool', 'agent', 'software'];
const STARTER_TEAM_PACKAGES = ['team-research'];
const PROFILE_ALLOWLIST = {
  tool: new Set(STARTER_TOOL_PACKAGES),
  agent: new Set(STARTER_AGENT_PACKAGES),
  software: new Set(STARTER_SOFTWARE_PACKAGES)
};

function parseArgs(argv) {
  const args = { profile: 'governance', workspace: undefined, out: undefined };
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--profile') {
      args.profile = argv[i + 1];
      i += 1;
      if (!args.profile) throw new Error('MISSING_INPUT: --profile 需要 starter 或 governance');
    } else if (argv[i] === '--workspace') {
      args.workspace = argv[i + 1];
      i += 1;
      if (!args.workspace) throw new Error('MISSING_INPUT: --workspace 需要目录路径');
    } else if (argv[i] === '--out') {
      args.out = argv[i + 1];
      i += 1;
      if (!args.out) throw new Error('MISSING_INPUT: --out 需要目录路径');
    } else {
      throw new Error(`UNKNOWN_ARGUMENT: ${argv[i]}`);
    }
  }
  if (!['starter', 'governance'].includes(args.profile)) {
    throw new Error(`UNKNOWN_PROFILE: ${args.profile} (expected starter or governance)`);
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const isStarter = args.profile === 'starter';
const workspaceRoot = resolve(args.workspace || resolve(scriptRoot, '..', '..'));
const outRoot = resolve(args.out || resolve(scriptRoot, '..', 'seed'));

const plan = [];
const filesIndex = {};
let totalBytes = 0;

function normalizeRelPath(absPath) {
  return relative(workspaceRoot, absPath).split(sep).join('/');
}

function addFile(absPath) {
  const rel = normalizeRelPath(absPath);
  if (isStarter && rel.startsWith('tool/skills/')) return;
  if (filesIndex[rel]) return;
  const stat = statSync(absPath);
  if (!stat.isFile()) return;
  const digest = sha256(readFileSync(absPath));
  filesIndex[rel] = { sha256: digest, size: stat.size };
  totalBytes += stat.size;
  plan.push({ src: absPath, rel });
}

function addVirtualFile(rel, content) {
  const normalized = String(rel).replaceAll('\\', '/');
  if (filesIndex[normalized]) {
    totalBytes -= filesIndex[normalized].size;
    const index = plan.findIndex((item) => item.rel === normalized);
    if (index >= 0) plan.splice(index, 1);
  }
  const bytes = Buffer.isBuffer(content) ? content : Buffer.from(content, 'utf8');
  filesIndex[normalized] = { sha256: sha256(bytes), size: bytes.length };
  totalBytes += bytes.length;
  plan.push({ rel: normalized, content: bytes });
}

const SKIP_DIRS = new Set(['__pycache__', '.pytest_cache', '.git', 'node_modules', 'versions']);
const SKIP_FILE_SUFFIXES = ['.pyc', '.pyo'];

function addTree(absDir, { skipDirs = [] } = {}) {
  const extraSkip = new Set(skipDirs);
  for (const entry of readdirSync(absDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (SKIP_DIRS.has(entry.name) || extraSkip.has(entry.name)) continue;
    if (SKIP_FILE_SUFFIXES.some((suffix) => entry.name.endsWith(suffix))) continue;
    const child = join(absDir, entry.name);
    const childRel = normalizeRelPath(child);
    if (isStarter && childRel === 'tool/skills') continue;
    if (entry.isDirectory()) addTree(child, { skipDirs });
    else if (entry.isFile()) addFile(child);
  }
}

function filterRegistryRows(registry, allowedIds) {
  const filtered = {};
  for (const [key, value] of Object.entries(registry)) {
    if (!Array.isArray(value)) {
      filtered[key] = value;
      continue;
    }
    filtered[key] = value.filter((row) => row && typeof row === 'object'
      && typeof row.id === 'string' && !row.id.startsWith('_') && allowedIds.includes(row.id));
  }
  return filtered;
}

function collectRepo(repo) {
  const registryPath = join(workspaceRoot, repo, 'registry.json');
  if (!existsSync(registryPath)) throw new Error(`SEED_REPO_MISSING:${repo}`);
  const registry = parseJson(readFileSync(registryPath, 'utf8'));
  const allowlist = PROFILE_ALLOWLIST[repo];
  if (isStarter) {
    const filtered = filterRegistryRows(registry, [...allowlist]);
    addVirtualFile(`${repo}/registry.json`, `${JSON.stringify(filtered, null, 2)}\n`);
  } else {
    addFile(registryPath);
  }
  const entries = [];
  for (const [section, list] of Object.entries(registry)) {
    if (!Array.isArray(list)) continue;
    for (const entry of list) {
      if (!entry?.id || entry.id.startsWith('_')) continue;
      if (isStarter && !allowlist.has(entry.id)) continue;
      if (entry.current) {
        const pointerAbs = join(workspaceRoot, repo, entry.current);
        if (!existsSync(pointerAbs)) throw new Error(`SEED_POINTER_MISSING:${repo}/${entry.current}`);
        addFile(pointerAbs);
        const pointer = parseJson(readFileSync(pointerAbs, 'utf8'));
        if (!pointer?.version) throw new Error(`SEED_POINTER_VERSION_MISSING:${repo}/${entry.current}`);
        const releaseDir = join(dirname(pointerAbs), 'versions', String(pointer.version));
        if (!existsSync(releaseDir)) throw new Error(`SEED_RELEASE_MISSING:${repo}/${entry.current}@${pointer.version}`);
        addTree(releaseDir);
        entries.push({ section, id: entry.id, pointer: entry.current, version: pointer.version });
      } else if (entry.path) {
        const targetAbs = join(workspaceRoot, repo, entry.path);
        if (existsSync(targetAbs)) {
          if (statSync(targetAbs).isDirectory()) addTree(targetAbs);
          else addFile(targetAbs);
        }
        entries.push({ section, id: entry.id, index: entry.path });
      }
    }
  }
  return {
    entries: entries.length,
    pointers: entries.filter((entry) => entry.pointer).length,
    indexes: entries.filter((entry) => entry.index).length
  };
}

const repoSummaries = {};
for (const repo of REPOS) {
  repoSummaries[repo] = collectRepo(repo);
}

// Software-side gateway faces are not registry entries; support both legacy
// current.json/versions/<v> pointers and the Map 3 flat root layout.
for (const special of ['_connector', '_gateway']) {
  const baseDir = join(workspaceRoot, 'software', special);
  const pointerAbs = join(baseDir, 'current.json');
  if (existsSync(pointerAbs)) {
    addFile(pointerAbs);
    const pointer = parseJson(readFileSync(pointerAbs, 'utf8'));
    const releaseDir = join(baseDir, 'versions', String(pointer.version));
    if (existsSync(releaseDir)) addTree(releaseDir);
    repoSummaries[special] = { entries: 1, pointers: 1, indexes: 0, version: pointer.version };
  } else if (existsSync(join(baseDir, 'manifest.json'))) {
    addTree(baseDir);
    const manifest = parseJson(readFileSync(join(baseDir, 'manifest.json'), 'utf8'));
    repoSummaries[special] = { entries: 1, pointers: 0, indexes: 1, version: manifest?.version ?? null };
  }
}

if (isStarter) {
  const teamRegistryPath = join(workspaceRoot, 'tool', 'team-group', 'registry.json');
  if (existsSync(teamRegistryPath)) {
    const teamRegistry = parseJson(readFileSync(teamRegistryPath, 'utf8'));
    const filteredTeams = filterRegistryRows(teamRegistry, STARTER_TEAM_PACKAGES);
    addVirtualFile('tool/team-group/registry.json', `${JSON.stringify(filteredTeams, null, 2)}\n`);
    for (const team of filteredTeams.teams || []) {
      const teamDir = join(workspaceRoot, 'tool', team.path || team.id);
      if (existsSync(teamDir) && statSync(teamDir).isDirectory()) addTree(teamDir);
    }
  }
  const localDir = join(workspaceRoot, 'local');
  if (existsSync(localDir) && statSync(localDir).isDirectory()) {
    addTree(localDir, { skipDirs: ['runtime', 'backup'] });
    repoSummaries.local = { entries: 1, pointers: 0, indexes: 1 };
  }
} else {
  // Skill-catalog entries are invocable:false indexes; their bodies live in
  // tool/skills. Without them, skill-dependent workflows cannot run (owner
  // requirement ④ conflict noted 2026-10-13), so the body ships with the seed.
  const skillsDir = join(workspaceRoot, 'tool', 'skills');
  if (existsSync(skillsDir)) addTree(skillsDir);
}

const manifest = {
  schema: 'ai-seed-manifest/v1',
  profile: args.profile,
  generatedAt: new Date().toISOString(),
  // The builder's workspace root is machine-local and must not leak into the
  // shipped manifest; assessSeed/applySeed take the target root from the caller.
  workspaceRoot: null,
  totals: { files: plan.length, bytes: totalBytes },
  repos: repoSummaries,
  files: filesIndex
};

// Collection overwrites in place (the sandbox bulk-delete guard blocks
// recursive removals). A stale tree from an older pointer face is cleaned by a
// manual `Remove-Item -Recurse seed` before regenerating; applySeed copies
// strictly by manifest, so stale on-disk files never enter an apply.
for (const item of plan) {
  const dest = join(outRoot, item.rel);
  mkdirSync(dirname(dest), { recursive: true });
  // Frozen releases carry the Windows read-only attribute, and CopyFile
  // propagates it to the seed copy — strip it before overwriting and after
  // writing so a recollection never dies on EPERM (2026-10-14 incident).
  if (existsSync(dest)) chmodSync(dest, 0o666);
  if (item.content) writeFileSync(dest, item.content);
  else copyFileSync(item.src, dest);
  chmodSync(dest, 0o666);
}
writeFileSync(join(outRoot, 'seed-manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);

const byRepo = {};
for (const item of plan) {
  const repo = item.rel.split('/')[0];
  byRepo[repo] = (byRepo[repo] || 0) + 1;
}
console.log(`seed written: ${outRoot}`);
console.log(`profile: ${args.profile}`);
console.log(`files: ${plan.length}  bytes: ${totalBytes}  (${(totalBytes / 1024 / 1024).toFixed(1)} MiB)`);
console.log(`per repo: ${JSON.stringify(byRepo)}  repos summary: ${JSON.stringify(repoSummaries)}`);
