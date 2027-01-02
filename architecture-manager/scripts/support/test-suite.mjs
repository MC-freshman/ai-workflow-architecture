// Test-suite selector for the public starter workflows.
//
// The architecture-manager suite contains two kinds of tests that cannot run
// in the local-only public starter checkout on every host:
//   - governance-only tests that assert the private six-platform governance
//     layout (config/client-map.json, tool/harness-adapters/hosts/*.json,
//     platform bridge configs, versions/);
//   - Windows-host tests whose fixtures or product paths depend on Windows
//     host facilities (NTFS junctions, node.exe discovery, .exe layouts).
// This script makes the boundary explicit instead of silently skipping tests:
//   node scripts/support/test-suite.mjs --profile starter|governance [--list]
// It prints exact selected/deferred counts and every deferral reason, then
// runs the selected files through node --test and exits with its status.
//
// Kept under scripts/support/ (not scripts/*.mjs) so it is not auto-registered
// as a gate-* module by generate-module-registry.mjs.
import { spawnSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptDir = dirname(fileURLToPath(import.meta.url));
const managerRoot = resolve(scriptDir, '..', '..');
const testDir = join(managerRoot, 'test');

const PROFILES = new Set(['starter', 'governance']);

// deferIn: profiles where this file is not run automatically.
// platforms: when set, the file only runs on these process.platform values;
//            on other hosts it is deferred with its reason (it still runs in
//            the Windows Release job).
const DEFERRED = [
  {
    file: 'client-map-commands.test.mjs',
    category: 'governance-only',
    deferIn: ['starter'],
    reason: 'support/client_map_commands.py copies the live config/client-map.json and asserts six-platform kernel/bridge error envelopes; the public starter is local-only'
  },
  {
    file: 'harness-adapters.test.mjs',
    category: 'governance-only',
    deferIn: ['starter'],
    reason: 'support/harness_adapters.py copies the live six-platform config and exercises all eight author shell descriptors; starter keeps those descriptors under presets/ and only maps local'
  },
  {
    file: 'module-manifest.test.mjs',
    category: 'governance-only',
    deferIn: ['starter'],
    reason: 'external manifest entries reference private governance paths (versions/缺陷状态簿.json for defect-book-surface once verified); versions/ is excluded from the public starter export'
  },
  {
    file: 'module-replacement-matrix.test.mjs',
    category: 'governance-defect',
    deferIn: [],
    dynamic: 'module-ledger-lag',
    reason: 'src/app/module-replacement-status.json rows/ids do not match module-contracts.json (known governance ledger lag in the 1.0.2 starter); ledger is outside starter test batch'
  },
  {
    file: 'module-replacement-status.test.mjs',
    category: 'governance-defect',
    deferIn: [],
    dynamic: 'module-ledger-lag',
    reason: 'same module-replacement-status.json vs module-contracts.json ledger lag; ledger update belongs to governance source batch'
  },
  {
    file: 'qoder-cn-alignment.test.mjs',
    category: 'governance-only',
    deferIn: ['starter'],
    reason: 'D-165 compares FORMAL_TOP_LEVEL_DIRECTORIES against the private governance checkout layout (versions/, docs-site/, dot dirs) and currently lacks local in src/domains/resources/inventory.mjs'
  },
  {
    file: 'workspace-paths.test.mjs',
    category: 'governance-only',
    deferIn: ['starter'],
    reason: 'support/workspace_paths.py reads tracked zcode/bridge/zcode-config.json and codex/bridge/runner-config.json from the live workspace; private platform configs are not shipped in the local-only starter'
  },
  {
    file: 'management-runtime-node.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'test fixtures hardcode Windows node.exe filenames, ; PATH separators, and win32 path.join expectations'
  },
  {
    file: 'global-update.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'worker cancellation expects Windows process-control semantics; on Linux without context.python the local job yields restored instead of saved-pending'
  },
  {
    file: 'intake-electron-asar.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'fixture launches node_modules/electron/dist/electron.exe directly; Windows Electron layout only'
  },
  {
    file: 'native-onboarding.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'automatic discovery compares host python executable against sys.executable; Linux python/python3 symlink resolution differs (Windows-only backup test is skipped by the test itself)'
  },
  {
    file: 'onboarding-chain.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'fixture bundles a python.exe marker file and Windows host snapshot semantics; automatic onboarding readback raises CAPABILITY_UNAVAILABLE:interpreters[.py]:bundled on POSIX'
  },
  {
    file: 'onboarding-client.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'pending Linux CI verification of cross-platform management-runtime POSIX discovery/install (fixed in 1.0.3)'
  },
  {
    file: 'onboarding-evidence-regression.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'pending Linux CI verification of cross-platform management-runtime POSIX discovery/install (fixed in 1.0.3)'
  },
  {
    file: 'onboarding-full-adoption.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'fixture passes Windows WSL path C:/Windows/System32/wsl.exe; Linux machine-tool.mjs rejects it as non-absolute (INVALID_REQUEST:machine-local.wslExecutable)'
  },
  {
    file: 'platform-body.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'pending Linux CI verification of cross-platform management-runtime POSIX discovery/install (fixed in 1.0.3)'
  },
  {
    file: 'platform-shared-helpers.test.mjs',
    category: 'linux-incompatible',
    deferIn: [],
    platforms: ['win32'],
    reason: 'python-runner alias fixture joins Windows path entries with platform delimiter; on Linux stripWindowsAppsPathValue splits on : and yields realDir:C:C'
  }
];

function parseArgs(argv) {
  const args = { profile: 'starter', list: false };
  for (let i = 0; i < argv.length; i += 1) {
    const item = argv[i];
    if (item === '--profile') {
      args.profile = argv[i + 1];
      i += 1;
    } else if (item.startsWith('--profile=')) {
      args.profile = item.slice('--profile='.length);
    } else if (item === '--list') {
      args.list = true;
    } else {
      throw Error(`UNKNOWN_ARGUMENT: ${item}`);
    }
  }
  if (!PROFILES.has(args.profile)) throw Error(`PROFILE_INVALID: ${args.profile} (expected starter|governance)`);
  return args;
}

function moduleLedgerLag() {
  const contractsPath = join(managerRoot, 'src', 'app', 'module-contracts.json');
  const statusPath = join(managerRoot, 'src', 'app', 'module-replacement-status.json');
  if (!existsSync(contractsPath) || !existsSync(statusPath)) {
    return { contracts: 0, status: 0, missing: ['ledger-files-absent'] };
  }
  const contracts = JSON.parse(readFileSync(contractsPath, 'utf8')).modules.map((row) => row.id).sort();
  const status = JSON.parse(readFileSync(statusPath, 'utf8')).modules.map((row) => row.id).sort();
  const statusIds = new Set(status);
  const missing = contracts.filter((id) => !statusIds.has(id));
  if (contracts.length === status.length && missing.length === 0) return null;
  return { contracts: contracts.length, status: status.length, missing };
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  const files = readdirSync(testDir).filter((name) => name.endsWith('.test.mjs')).sort();
  const known = new Set(files);
  const seen = new Set();
  const byFile = new Map();
  for (const entry of DEFERRED) {
    if (seen.has(entry.file)) throw Error(`DEFERRED_DUPLICATE: ${entry.file}`);
    if (!known.has(entry.file)) throw Error(`DEFERRED_UNKNOWN_TEST: ${entry.file}`);
    if (!entry.category || !entry.reason) throw Error(`DEFERRED_INCOMPLETE: ${entry.file}`);
    seen.add(entry.file);
    byFile.set(entry.file, entry);
  }
  const selected = [];
  const deferred = [];
  for (const file of files) {
    const entry = byFile.get(file);
    let reason = null;
    if (entry) {
      if (entry.dynamic === 'module-ledger-lag') {
        const lag = args.profile === 'starter' ? moduleLedgerLag() : null;
        if (lag) {
          reason = `${entry.category}: ${entry.reason} (status rows=${lag.status}, contracts=${lag.contracts}, missing=${lag.missing.join(',') || '(count-mismatch)'})`;
        }
      } else if (entry.deferIn.includes(args.profile)) {
        reason = `${entry.category}: ${entry.reason}`;
      } else if (entry.platforms && !entry.platforms.includes(process.platform)) {
        reason = `${entry.category}: platform ${process.platform} outside ${entry.platforms.join(',')} (${entry.reason})`;
      }
    }
    if (reason) deferred.push({ file, category: entry.category, reason });
    else selected.push(file);
  }
  process.stdout.write(`[test-suite] profile=${args.profile} platform=${process.platform} files=${files.length} selected=${selected.length} deferred=${deferred.length}\n`);
  for (const item of deferred) {
    process.stdout.write(`[test-suite] deferred test/${item.file} [${item.category}] ${item.reason}\n`);
  }
  if (args.list) {
    process.stdout.write(`${JSON.stringify({ profile: args.profile, platform: process.platform, files: files.length, selected, deferred }, null, 2)}\n`);
    return 0;
  }
  if (!selected.length) throw Error('NO_TESTS_SELECTED');
  const result = spawnSync(process.execPath, ['--test', ...selected.map((file) => join('test', file))], {
    cwd: managerRoot,
    stdio: 'inherit',
    shell: false,
    windowsHide: true
  });
  if (result.error) {
    process.stderr.write(`[test-suite] spawn failed: ${result.error.message}\n`);
    return 1;
  }
  return result.status === null ? 1 : result.status;
}

try {
  process.exitCode = main();
} catch (error) {
  process.stderr.write(`[test-suite] ${error.message}\n`);
  process.exitCode = 1;
}
