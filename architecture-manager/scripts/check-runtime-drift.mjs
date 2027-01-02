// Check that every managed platform's laid-out runtime components still match
// the canonical copies in src/runtime/. Detects D-176 (platform copies lagging behind).
// Read-only; never writes to the workspace.
//
// usage: node scripts/check-runtime-drift.mjs --root <workspaceRoot> [--warn]
//   --warn  report drift without failing (used until the lagging platforms are refreshed)
import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {allPlatformIds} from '../src/core/platforms.mjs';

const argv = process.argv.slice(2);
const read = (flag, fallback = null) => {
  const i = argv.indexOf(flag);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback;
};
const warn = argv.includes('--warn');
const root = path.resolve(read('--root', '..'));
const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const runtimeDir = path.join(managerRoot, 'src', 'runtime');

const COMPONENTS = [
  'bridge/manager-client/cli_client.py',
  'bridge/manager-client/platform_defaults.mjs',
  'bridge/manager-providers/platform_provider.py'
].map(rel => ({rel, name: path.basename(rel)}));

const sha256 = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const canonical = {};
for (const c of COMPONENTS) {
  const src = path.join(runtimeDir, c.name);
  canonical[c.name] = fs.existsSync(src) ? sha256(src) : null;
}

const managerVersion = JSON.parse(fs.readFileSync(path.join(managerRoot, 'package.json'), 'utf8')).version;
// A managed platform is any registered platform id from src/core/platforms.mjs.
const platforms = allPlatformIds(root);

const rows = platforms.map(id => {
  const components = COMPONENTS.map(c => {
    const file = path.join(root, id, c.rel);
    if (!fs.existsSync(file)) return {path: c.rel, status: 'absent'};
    if (!canonical[c.name]) return {path: c.rel, status: 'no-canonical'};
    const installed = sha256(file);
    return {path: c.rel, status: installed === canonical[c.name] ? 'current' : 'drift', installedSha256: installed};
  });
  let pinned = null;
  let pinError = null;
  // The root-level bridge.json is the governance config entry point and takes
  // precedence; the laid-out bridge/ copy is only a fallback for platforms that
  // do not keep a root-level descriptor.
  for (const candidate of [path.join(root, id, 'bridge.json'), path.join(root, id, 'bridge', 'bridge.json')]) {
    if (!fs.existsSync(candidate)) continue;
    try {
      const value = JSON.parse(fs.readFileSync(candidate, 'utf8')).runtimeComponentVersion ?? null;
      if (value !== null) { pinned = value; break; }
    } catch (error) {
      pinError = {
        code: 'UNPARSEABLE_BRIDGE_JSON',
        path: path.relative(root, candidate).split(path.sep).join('/'),
        message: String(error?.message ?? error)
      };
      break;
    }
  }
  const pinStatus = pinError ? 'corrupt' : pinned === null ? 'unpinned' : pinned === managerVersion ? 'current' : 'stale';
  const drift = components.filter(row => row.status === 'drift');
  const ok = drift.length === 0 && pinStatus !== 'stale' && pinStatus !== 'corrupt';
  return {platformId: id, ok, pinStatus, pinned, expectedVersion: managerVersion, ...(pinError ? {pinError} : {}), drifted: drift.map(row => row.path), components};
});

const report = {
  schema: 'architecture-manager-runtime-drift/v1',
  mode: warn ? 'warn' : 'fail',
  managerVersion,
  checkedAt: new Date().toISOString(),
  platforms: rows,
  drifted: rows.filter(row => !row.ok).map(row => row.platformId),
  corrupt: rows.filter(row => row.pinStatus === 'corrupt').map(row => row.platformId),
  ok: rows.every(row => row.ok)
};
console.log(JSON.stringify(report, null, 2));
if (!report.ok && !warn) {
  const corrupt = rows.filter(row => row.pinStatus === 'corrupt').map(row => `${row.platformId}(${row.pinError.path})`);
  console.error(`RUNTIME_COMPONENT_DRIFT: ${report.drifted.length} platform(s) need re-layout: ${report.drifted.join(', ')}${corrupt.length ? `; corrupt: ${corrupt.join(', ')}` : ''}`);
  process.exitCode = 1;
}
