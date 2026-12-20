import { isAbsolute, relative, resolve } from 'node:path';
import { readJson } from '../../core/json.mjs';
import { targetPath } from '../../core/paths.mjs';
import { sha256File } from '../../core/hash.mjs';

// Only independently configured native services are eligible. Never infer a service from the CLI.
export function nativeService(root, platformId) {
  const adapter = readJson(targetPath(root, `${platformId}/bridge/client-adapter.json`));
  const server = adapter.server;
  if (!server?.executable || !Array.isArray(server.args)) throw Error('NATIVE_SERVICE_REQUIRED');
  if (server.args.some(value => typeof value !== 'string' || /(?:^|[\\/])mcp_service\.py$/i.test(value))) {
    throw Error('NATIVE_SERVICE_UPDATE_REQUIRED');
  }
  const resolveOwned = value => {
    const path = targetPath(root, isAbsolute(value) ? relative(root, resolve(value)).replaceAll('\\','/') : value);
    const own = relative(targetPath(root, platformId), path);
    if (isAbsolute(own) || own.startsWith('..')) throw Error('NATIVE_CLIENT_BINDING_CHANGED');
    return path;
  };
  const executable = resolveOwned(server.executable);
  const args = server.args.map(arg => arg.startsWith('-') ? arg : resolveOwned(arg));
  const entry = args.find(arg => /\.(py|mjs|js|cjs)$/i.test(arg)) || executable;
  const digest = sha256File(entry);
  if (server.entrySha256 && server.entrySha256 !== digest) throw Error('NATIVE_SERVICE_UPDATE_REQUIRED');
  return { executable, args, digest };
}

export function frozenReleasePins(root) {
  const releases = {};
  for (const [repo, key] of [['tool','workflows'], ['agent','agents'], ['software','software']]) {
    const registry = readJson(targetPath(root, repo + '/registry.json'));
    const row = registry[key]?.find(r => r.enabled !== false && /^[a-z0-9][a-z0-9._-]*$/.test(r.id));
    if (!row) throw Error('NATIVE_CLIENT_FROZEN_RELEASE_REQUIRED');
    const base = `${repo}/${row.id}`;
    const manifest = readJson(targetPath(root, `${base}/manifest.json`));
    if (manifest.id !== row.id || !manifest.version) throw Error('NATIVE_CLIENT_FROZEN_RELEASE_REQUIRED');
    const hashManifestSha256 = sha256File(targetPath(root, `${base}/SHA256SUMS`));
    if (row.sha256 && !hashManifestSha256.startsWith(row.sha256)) throw Error('NATIVE_CLIENT_BINDING_CHANGED');
    releases[repo] = { id: row.id, version: manifest.version, hashManifestSha256 };
  }
  return releases;
}
