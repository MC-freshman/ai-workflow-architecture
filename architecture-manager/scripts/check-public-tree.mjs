// Public tree hygiene gates (G1/G2/G9): zero dependencies, read-only.
//
// Checks exported/tracked public files for:
//   - G1 path deny list: instance/client dirs, runtime output, credentials, build/cache artifacts
//   - G1 content scan: secret tokens/private key blocks and unallowlisted personal absolute paths
//   - G2 gitignore contract: synthetic instance samples must all be ignored, core tracked files must not be
//
// usage: node scripts/check-public-tree.mjs [--root <dir>] [--staged] [--diff-range <base..head>]
//                                           [--check-gitignore] [--allow-large-skip] [--json]
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { detectPersonalPathLabels, isExcludedFromPersonalPathScan } from './check-portability.mjs';

const MAX_SCAN_BYTES = 8 * 1024 * 1024;

const SECRET_CONTENT_PATTERNS = [
  { label: 'openai-like-key', regex: /sk-[A-Za-z0-9_-]{20,}/ },
  { label: 'github-classic-token', regex: /ghp_[A-Za-z0-9]{20,}/ },
  { label: 'github-fine-grained-token', regex: /github_pat_[A-Za-z0-9_]{20,}/ },
  { label: 'github-oauth-token', regex: /gho_[A-Za-z0-9]{20,}/ },
  { label: 'aws-access-key-id', regex: /AKIA[0-9A-Z]{16}/ },
  { label: 'private-key-block', regex: /-----BEGIN [A-Z ]*PRIVATE KEY-----/ }
];

// Scanner sources and the existing synthetic PEM fixture stay out of secret scans;
// every other exported text file is scanned fail-closed.
export const SECRET_SCAN_ALLOWLIST = new Set([
  'architecture-manager/scripts/export-governance-public.mjs',
  'architecture-manager/scripts/check-portability.mjs',
  'architecture-manager/scripts/check-public-tree.mjs',
  'architecture-manager/test/sensitive-scan-semantics.test.mjs'
]);

export const GITIGNORE_SAMPLE_PATHS = [
  'node_modules/pkg/index.js',
  'architecture-manager/node_modules/pkg/index.js',
  'architecture-manager/dist/index.html',
  'architecture-manager/release/bundle.txt',
  'architecture-manager/release-0910/bundle.txt',
  'architecture-manager/seed/file.json',
  'architecture-manager/runtime/out.txt',
  'seed/file.json',
  'dist/file.js',
  'release/file.txt',
  'release-0910/file.txt',
  '.codebuddy/skills/wf/SKILL.md',
  '.sunmao/backup/harness-shell-vault/local/current/slot.json',
  '.agents/x.md',
  '.trae/x.json',
  '.trae-html-share-packages/pkg/index.html',
  '.workbuddy/x',
  '.zcode/x',
  'local/runtime/runs/x',
  'local/backup/copy.txt',
  'inbox/x',
  'share/projects/x/y',
  'hosts/local.json',
  'hosts/codebuddy.json',
  'tool/harness-adapters/hosts/codebuddy.json',
  'tool/demo/runtime/out.txt',
  'tool/demo/__pycache__/cache-entry',
  'tool/demo/mod.pyc',
  'tool/demo/mod.pyo',
  '.pytest_cache/v/cache/nodeids',
  '.DS_Store',
  'foo.bak-20270101',
  'app.log',
  'docs/x.private.md',
  'notes.local',
  '.env',
  '.env.production',
  'auth.json',
  'login-alice.json',
  'work.state-authority.json',
  'tool/demo/a.exe',
  'tool/demo/a.zip',
  'tool/demo/a.bundle'
];

export const GITIGNORE_KEEP_PATHS = [
  '.gitignore',
  '.githooks/pre-push',
  '.github/workflows/ci.yml',
  '.env.example',
  '.env.sample',
  '.env.template',
  'config/client-map.json',
  'local/bridge.json',
  'local/bridge/runner-config.json',
  'local/bridge/capabilities.json',
  'local/skills/wf/SKILL.md',
  'tool/harness-adapters/hosts/local.json',
  'architecture-manager/src/runtime/starter-shell/manifest.json',
  'docs/最高原则.md',
  'software/registry.json',
  'agent/registry.json',
  'tool/wf-kernel/kernel.py',
  'LICENSE',
  'LICENSE-DOCS',
  'README.md',
  'AGENTS.md',
  'CONTRIBUTING.md',
  'SECURITY.md',
  'CODE_OF_CONDUCT.md',
  'CHANGELOG.md',
  'PUBLICATION-BOUNDARY.md',
  'REPOSITORY-SHA256SUMS',
  'EXPORT-MANIFEST.json'
];

const INSTANCE_DOT_DIR_RE = /(?:^|\/)\.(?:codebuddy|sunmao|agents|trae|trae-html-share-packages|workbuddy|zcode)(?:\/|$)/;
const PLATFORM_DIRS_RE = /^(?:codex|dsh|workbuddy|zcode|qoder|qoder-cn|doubao|trae|codebuddy)(?:\/|$)/;
const PLATFORM_RUNTIME_RE = /^(?:codex|dsh|workbuddy|zcode|qoder|qoder-cn|doubao|trae|codebuddy)\/runtime(?:\/|$)/;
const BUILD_CACHE_DIR_RE = /(?:^|\/)(?:node_modules|\.git|release|release-[^/]*|dist|seed|__pycache__|\.pytest_cache)\//;

export function detectSecretLabels(text) {
  const value = String(text ?? '');
  return SECRET_CONTENT_PATTERNS.filter((item) => item.regex.test(value)).map((item) => item.label);
}

export function denyReasonForPath(rel) {
  const norm = String(rel ?? '').replaceAll('\\', '/').replace(/^\.\//, '');
  if (!norm) return null;
  if (INSTANCE_DOT_DIR_RE.test(norm)) return 'instance-directory';
  if (/^(?:inbox|share|local\/runtime|local\/backup)(?:\/|$)/.test(norm)) return 'instance-directory';
  if (/^hosts(?:\/|$)/.test(norm)) return 'workspace-host-descriptor';
  if (PLATFORM_RUNTIME_RE.test(norm)) return 'platform-runtime';
  if (PLATFORM_DIRS_RE.test(norm)) return 'platform-directory';
  if (BUILD_CACHE_DIR_RE.test(norm)) return 'build-or-cache-directory';
  if (/^tool\/harness-adapters\/hosts\/[^/]+\.json$/.test(norm) && norm !== 'tool/harness-adapters/hosts/local.json') return 'non-local-host-descriptor';
  if (/(?:^|\/)\.env(?:\.|$)/.test(norm) && !/\.env\.(?:example|sample|template)$/.test(norm)) return 'env-file';
  if (/(?:^|\/)(?:login-[^/]*\.json|auth\.json|[^/]*\.state-authority\.json)$/i.test(norm)) return 'credential-file';
  if (/(?:^|\/)[^/]*(?:\.log|\.bak-[^/]*|\.private\.[^/]*)$/i.test(norm)) return 'private-runtime-file';
  if (/\.(?:pyc|pyo|exe|dll|msi|pyd|so|zip|bundle|7z|rar)$/i.test(norm)) return 'binary-artifact';
  return null;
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

function normalizeRel(rel) {
  return String(rel).replaceAll('\\', '/').replace(/^\.\//, '');
}

function walkFiles(base) {
  const out = [];
  const walk = (dir, prefix) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
      const abs = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name === '.git') continue;
        walk(abs, rel);
      } else if (entry.isFile()) {
        out.push(rel);
      }
    }
  };
  walk(base, '');
  return out.sort();
}

function gitText(root, args) {
  const result = spawnSync('git', ['-C', root, ...args], {
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
    windowsHide: true,
    shell: false
  });
  if (result.error || result.status !== 0) {
    const why = result.error
      ? `spawn-error:${result.error.code || result.error.message || result.error}`
      : `exit-${result.status}:${String(result.stderr || '').trim().slice(0, 200)}`;
    throw new Error(`GIT_UNAVAILABLE: ${why}`);
  }
  return result.stdout;
}

function gitBlob(root, spec) {
  const result = spawnSync('git', ['-C', root, 'show', spec], {
    maxBuffer: 64 * 1024 * 1024,
    windowsHide: true,
    shell: false
  });
  if (result.error || result.status !== 0) return null;
  return result.stdout;
}

function gitAvailable(root) {
  const result = spawnSync('git', ['-C', root, 'rev-parse', '--git-dir'], {
    encoding: 'utf8',
    windowsHide: true,
    shell: false
  });
  return !result.error && result.status === 0;
}

function readWorkingFile(root, rel) {
  return readFileSync(join(root, ...rel.split('/')));
}

function selectEntries(root, mode) {
  if (mode.kind === 'staged') {
    if (!gitAvailable(root)) throw new Error('GIT_REQUIRED_FOR_STAGED: root is not a git checkout');
    const out = gitText(root, ['diff', '--cached', '--name-only', '-z', '--diff-filter=ACMR']);
    const rels = [...new Set(out.split('\0').filter(Boolean).map(normalizeRel))].sort();
    return {
      source: 'git-staged',
      entries: rels.map((rel) => ({ rel, read: () => gitBlob(root, `:${rel}`) }))
    };
  }
  if (mode.kind === 'diff-range') {
    if (!gitAvailable(root)) throw new Error('GIT_REQUIRED_FOR_DIFF_RANGE: root is not a git checkout');
    const out = gitText(root, ['diff', '--name-only', '-z', '--diff-filter=ACMR', mode.range]);
    const rels = [...new Set(out.split('\0').filter(Boolean).map(normalizeRel))].sort();
    return {
      source: 'git-diff-range',
      entries: rels.map((rel) => ({ rel, read: () => gitBlob(root, `${mode.headRef}:${rel}`) }))
    };
  }
  if (existsSync(join(root, '.git')) && gitAvailable(root)) {
    const out = gitText(root, ['ls-files', '-z', '--cached', '--others', '--exclude-standard']);
    const rels = [...new Set(out.split('\0').filter(Boolean).map(normalizeRel))].sort();
    return {
      source: 'git',
      entries: rels.map((rel) => ({ rel, read: () => readWorkingFile(root, rel) }))
    };
  }
  return {
    source: 'walk',
    entries: walkFiles(root).map((rel) => ({ rel, read: () => readWorkingFile(root, rel) }))
  };
}

function checkIgnore(root, rel) {
  const result = spawnSync('git', ['-C', root, 'check-ignore', '--no-index', '-q', '--', rel], {
    encoding: 'utf8',
    windowsHide: true,
    shell: false
  });
  if (result.error || (result.status !== 0 && result.status !== 1)) {
    const why = result.error
      ? `spawn-error:${result.error.code || result.error.message || result.error}`
      : `exit-${result.status}:${String(result.stderr || '').trim().slice(0, 160)}`;
    throw new Error(`GITIGNORE_CHECK_FAILED: ${rel}: ${why}`);
  }
  return result.status === 0;
}

function evaluateGitIgnore(root) {
  if (!gitAvailable(root)) throw new Error('GITIGNORE_REQUIRES_GIT: root is not a git checkout');
  const notIgnored = GITIGNORE_SAMPLE_PATHS.filter((sample) => !checkIgnore(root, sample));
  const overbroad = GITIGNORE_KEEP_PATHS.filter((keepPath) => checkIgnore(root, keepPath));
  return {
    requested: true,
    ok: notIgnored.length === 0 && overbroad.length === 0,
    samplePaths: GITIGNORE_SAMPLE_PATHS,
    notIgnored,
    overbroad,
    checkedKeepPaths: GITIGNORE_KEEP_PATHS
  };
}

function parseArgs(argv) {
  const args = { root: null, staged: false, diffRange: null, checkGitignore: false, allowLargeSkip: false, json: false };
  for (let i = 0; i < argv.length; i += 1) {
    const item = argv[i];
    if (item === '--root') {
      args.root = argv[i + 1] || null;
      i += 1;
      if (!args.root) throw new Error('MISSING_INPUT: --root 需要目录路径');
    } else if (item === '--staged') {
      args.staged = true;
    } else if (item === '--diff-range') {
      args.diffRange = argv[i + 1] || null;
      i += 1;
      if (!args.diffRange) throw new Error('MISSING_INPUT: --diff-range 需要 base..head');
    } else if (item === '--check-gitignore') {
      args.checkGitignore = true;
    } else if (item === '--allow-large-skip') {
      args.allowLargeSkip = true;
    } else if (item === '--json') {
      args.json = true;
    } else {
      throw new Error(`UNKNOWN_ARGUMENT: ${item}`);
    }
  }
  if (args.staged && args.diffRange) throw new Error('CONFLICTING_MODES: --staged 与 --diff-range 不能同时使用');
  return args;
}

function main() {
  const scriptDir = dirname(fileURLToPath(import.meta.url));
  const managerRoot = resolve(scriptDir, '..');
  const args = parseArgs(process.argv.slice(2));
  const root = resolve(args.root || resolve(managerRoot, '..'));
  if (!existsSync(root) || !statSync(root).isDirectory()) throw new Error(`INVALID_ROOT: ${root}`);

  let mode = { kind: 'tree', label: 'tree', range: null, headRef: null };
  if (args.staged) mode = { kind: 'staged', label: 'staged', range: null, headRef: null };
  if (args.diffRange) {
    const match = args.diffRange.match(/^(.+?)(\.\.\.?)(.+)$/);
    if (!match) throw new Error(`INVALID_DIFF_RANGE: ${args.diffRange}`);
    mode = { kind: 'diff-range', label: 'diff-range', range: args.diffRange, headRef: match[3] || 'HEAD' };
  }

  const selected = selectEntries(root, mode);
  const pathViolations = [];
  const secretViolations = [];
  const personalPathViolations = [];
  const skippedFiles = [];
  const largeFileViolations = [];
  const unreadableFiles = [];
  const warnings = [];
  const strictChangedMode = mode.kind === 'staged' || mode.kind === 'diff-range';
  const failClosedOnReadIssues = strictChangedMode && !args.allowLargeSkip;
  let filesScanned = 0;

  for (const entry of selected.entries) {
    const rel = entry.rel;
    const reason = denyReasonForPath(rel);
    if (reason) pathViolations.push({ path: rel, reason });

    let bytes;
    try {
      bytes = entry.read();
    } catch {
      bytes = null;
    }
    if (!bytes) {
      if (failClosedOnReadIssues) unreadableFiles.push(rel);
      warnings.push(`UNREADABLE_FILE:${rel}`);
      continue;
    }
    if (bytes.length > MAX_SCAN_BYTES) {
      skippedFiles.push({ path: rel, bytes: bytes.length, limitBytes: MAX_SCAN_BYTES });
      if (failClosedOnReadIssues) largeFileViolations.push({ path: rel, bytes: bytes.length, limitBytes: MAX_SCAN_BYTES });
      warnings.push(failClosedOnReadIssues ? `LARGE_FILE_BLOCKED:${rel}` : `LARGE_FILE_SKIPPED:${rel}`);
      continue;
    }
    if (bytes.subarray(0, 2048).includes(0)) continue;
    const text = bytes.toString('utf8');
    filesScanned += 1;

    if (!SECRET_SCAN_ALLOWLIST.has(rel)) {
      const labels = detectSecretLabels(text);
      if (labels.length) secretViolations.push({ path: rel, labels });
    }
    if (!isExcludedFromPersonalPathScan(rel)) {
      const patterns = detectPersonalPathLabels(text);
      if (patterns.length) personalPathViolations.push({ path: rel, patterns });
    }
  }

  let gitignore = { requested: false, ok: true, samplePaths: [], notIgnored: [], overbroad: [], checkedKeepPaths: [] };
  if (args.checkGitignore) gitignore = evaluateGitIgnore(root);

  if (selected.source === 'walk') warnings.push('FILE_LIST_FALLBACK_WALK:no-git-metadata');

  const ok = pathViolations.length === 0
    && secretViolations.length === 0
    && personalPathViolations.length === 0
    && largeFileViolations.length === 0
    && unreadableFiles.length === 0
    && (!gitignore.requested || gitignore.ok);

  const report = {
    schema: 'ai-public-tree-gates/v1',
    root,
    mode: mode.label,
    fileListSource: selected.source,
    generatedAt: new Date().toISOString(),
    ok,
    filesScanned,
    pathViolations,
    secretViolations,
    personalPathViolations,
    largeFileViolations,
    unreadableFiles,
    gitignore,
    skippedFiles,
    warnings
  };

  if (args.json) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else {
    const lines = [
      `public-tree ${ok ? 'OK' : 'FINDINGS'} · ${root}`,
      `mode: ${mode.label} · file list: ${selected.source} · scanned: ${filesScanned}`,
      `path violations: ${pathViolations.length}`,
      `secret violations: ${secretViolations.length}`,
      `personal path violations: ${personalPathViolations.length}`,
      `large file violations: ${largeFileViolations.length}`,
      `unreadable files: ${unreadableFiles.length}`,
      `gitignore: ${gitignore.requested ? (gitignore.ok ? 'ok' : `notIgnored=${gitignore.notIgnored.length} overbroad=${gitignore.overbroad.length}`) : 'not-checked'}`,
      `warnings: ${warnings.length ? warnings.join('; ') : 'none'}`
    ];
    for (const item of pathViolations.slice(0, 30)) lines.push(`  path-denied ${item.path} (${item.reason})`);
    for (const item of secretViolations.slice(0, 30)) lines.push(`  secret ${item.path} (${item.labels.join(', ')})`);
    for (const item of personalPathViolations.slice(0, 30)) lines.push(`  personal-path ${item.path} (${item.patterns.join(', ')})`);
    for (const item of largeFileViolations.slice(0, 30)) lines.push(`  large-file ${item.path} (${item.bytes} > ${item.limitBytes})`);
    for (const rel of unreadableFiles.slice(0, 30)) lines.push(`  unreadable ${rel}`);
    for (const sample of gitignore.notIgnored) lines.push(`  gitignore-missing ${sample}`);
    for (const keepPath of gitignore.overbroad) lines.push(`  gitignore-overbroad ${keepPath}`);
    process.stdout.write(`${lines.join('\n')}\n`);
  }
  if (!ok) process.exitCode = 1;
}

if (isMainModule()) main();
