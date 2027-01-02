import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { delimiter as pathDelimiter, dirname, join, resolve, sep } from 'node:path';
import test from 'node:test';
import {
  assertSafeWorkspacePath, clientPathReason, expandHome, namespaceReason, normalizeDisplayName,
  overlaps, relativePathReason, resolveHomeDir, safeDotNamespace, validateClientId,
  validatePlatformId, walkPathState
} from '../src/domains/platforms/shared/path-safety.mjs';
import {
  redactError, redactHome, redactPaths, redactSecrets
} from '../src/domains/platforms/shared/redaction.mjs';
import {
  atomicWrite, createWorkspaceTransaction, hashHostsDir, listTreeFiles, readBaseFileHashes,
  readHostsLight, readHostsStrict, resealSha256sumsText, sha256Hex, stableStringify
} from '../src/domains/platforms/shared/fs-atomic.mjs';
import {
  backupHomeShadows, inspectShadow, readBorrowedClient, restoreShadowBackups
} from '../src/domains/platforms/shared/shadow-backup.mjs';
import {
  cleanWindowsPathEnv, isWindowsStorePythonAlias, normalizeVersion, parseLastJson, probePython,
  probePythonCandidate, pythonEnv, resolvePythonBin, runJsonPython, runPythonScript,
  stripWindowsAppsPathValue, versionRank
} from '../src/domains/platforms/shared/python-runner.mjs';
import {
  buildDelegatedDescriptor, CLIENT_ONBOARDING_PRESETS, CLIENT_PROFILES, ENTRY_ARTIFACTS, ENTRY_NAMES
} from '../src/domains/platforms/shared/client-presets.mjs';

function tempDir(t, prefix) {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  t.after(() => rmSync(dir, { recursive: true, force: true, maxRetries: 5 }));
  return dir;
}

function assertCode(fn, code) {
  assert.throws(fn, (error) => {
    assert.equal(error.code, code, `expected ${code}, got ${error.code}: ${error.message}`);
    return true;
  });
}

test('path-safety: containment, namespace rules and walk state are separator-agnostic', (t) => {
  const root = tempDir(t, 'shared-path-');
  const inside = join(root, 'skills', 'wf');
  assert.equal(assertSafeWorkspacePath(root, 'skills/wf'), resolve(root, 'skills', 'wf'));
  assert.equal(assertSafeWorkspacePath(root, inside), resolve(inside));
  assertCode(() => assertSafeWorkspacePath(root, '../escape'), 'WORKSPACE_PATH_UNSAFE');

  const outside = tempDir(t, 'shared-outside-');
  let linked = false;
  try {
    symlinkSync(outside, join(root, 'linked'), process.platform === 'win32' ? 'junction' : 'dir');
    linked = true;
  } catch {
    // Junction/symlink privilege may be unavailable; string checks below still run.
  }
  if (linked) {
    assertCode(() => assertSafeWorkspacePath(root, 'linked/file.txt'), 'WORKSPACE_PATH_UNSAFE');
    const walked = walkPathState(root, 'linked/file.txt');
    assert.equal(walked.symlink, true);
    assert.equal(walked.exists, false);
  }

  mkdirSync(join(root, 'dir'), { recursive: true });
  writeFileSync(join(root, 'dir', 'file.txt'), 'x');
  assert.deepEqual(walkPathState(root, 'dir/file.txt'), { exists: true, isDir: false, symlink: false, notDir: false });
  assert.equal(walkPathState(root, 'dir/file.txt/child').notDir, true);
  assert.equal(walkPathState(root, 'missing/file.txt').exists, false);

  assert.equal(relativePathReason('a/b/SKILL.md'), null);
  assert.equal(relativePathReason('../escape'), 'traversal');
  assert.equal(relativePathReason('a\\b'), 'backslash');
  assert.equal(relativePathReason('con'), 'reserved-device-name');
  assert.equal(namespaceReason('repo', 'tool/skills'), 'reserved-repo-dir');
  assert.equal(namespaceReason('user-home', '.config/gcloud/skills'), 'sensitive-home-dir');
  assert.equal(namespaceReason('repo', 'foo/Runtime/skills'), 'runtime-segment');
  assert.equal(clientPathReason('antigravity', 'repo', '.agents/skills'), null);
  assert.equal(clientPathReason('antigravity', 'repo', 'other/skills'), 'outside-client-namespace');
  assert.equal(safeDotNamespace('.my-tool/skills'), true);
  assert.equal(safeDotNamespace('plain/skills'), false);
  assert.equal(overlaps({ root: 'repo', path: '.Agents/skills' }, { root: 'repo', path: '.agents/skills/wf' }), true);
  assert.equal(overlaps({ root: 'repo', path: '.agents/skills' }, { root: 'user-home', path: '.agents/skills' }), false);

  const home = tempDir(t, 'shared-home-');
  assert.equal(resolveHomeDir(undefined), resolve(homedir()));
  assert.equal(resolveHomeDir(home), resolve(home));
  assertCode(() => resolveHomeDir('relative-home'), 'INVALID_REQUEST');
  assert.equal(expandHome('~/skills', home), resolve(home, 'skills'));
  assertCode(() => validateClientId('tool'), 'INVALID_CLIENT_ID');
  assertCode(() => validateClientId('../x'), 'INVALID_CLIENT_ID');
  assertCode(() => validatePlatformId('con'), 'INVALID_PLATFORM_ID');
  assert.equal(normalizeDisplayName('  Local Default  '), 'Local Default');
  assertCode(() => normalizeDisplayName('x'.repeat(81)), 'INVALID_DISPLAY_NAME');
});

test('redaction: mixed separators, nested causes and secrets are redacted', (t) => {
  const base = tempDir(t, 'shared-redact-');
  const home = join(base, 'home');
  const root = join(base, 'workspace');
  const otherSep = sep === '\\' ? '/' : '\\';
  const mixedHome = home.split(sep).join(otherSep);
  const mixedRoot = root.split(sep).join(otherSep);
  const text = redactPaths(`failed at ${mixedHome}/skills and ${mixedRoot}/config`, root, home);
  assert.equal(text.includes(mixedHome), false, text);
  assert.equal(text.includes(mixedRoot), false, text);
  assert.ok(text.includes('~'));
  assert.ok(text.includes('.'));
  assert.equal(redactHome(join(home, 'skills', 'wf'), home), '~/skills/wf');
  assert.equal(redactHome(home, home), '~');

  const secretText = redactSecrets('Authorization: Bearer abc.def-123 token: s3cr3t password="p@ss"');
  assert.equal(secretText.includes('abc.def-123'), false, secretText);
  assert.equal(secretText.includes('s3cr3t'), false, secretText);
  assert.equal(secretText.includes('p@ss'), false, secretText);
  assert.match(secretText, /Bearer \[REDACTED\]/);
  assert.match(secretText, /token: \[REDACTED\]/);
  assert.match(secretText, /password=\[REDACTED\]/);

  const nested = Object.assign(new Error(`failed at ${home}`), {
    code: 'OUTER',
    cause: Object.assign(new Error(`root ${root}`), { code: 'INNER' })
  });
  const redacted = redactError(nested, root, home);
  assert.equal(redacted.code, 'OUTER');
  assert.equal(redacted.message.includes(home), false, redacted.message);
  assert.match(redacted.message, /~/);
  assert.equal(redacted.cause.code, 'INNER');
  assert.equal(redacted.cause.message.includes(root), false, redacted.cause.message);
  assert.match(redacted.cause.message, /\./);
});

test('fs-atomic: writes atomically, skips cache dirs consistently and seals deterministically', (t) => {
  const root = tempDir(t, 'shared-fs-');
  const target = join(root, 'deep', 'file.bin');
  atomicWrite(target, Buffer.from('one'));
  atomicWrite(target, Buffer.from('two'));
  assert.equal(readFileSync(target, 'utf8'), 'two');
  assert.deepEqual(readdirSync(dirname(target)).filter((name) => name.includes('.tmp-')), []);

  const adapter = join(root, 'tool', 'harness-adapters');
  mkdirSync(join(adapter, 'source', '__pycache__'), { recursive: true });
  mkdirSync(join(adapter, '.pytest_cache'), { recursive: true });
  mkdirSync(join(adapter, 'source', '.mypy_cache'), { recursive: true });
  writeFileSync(join(adapter, 'source', 'entry-rules.md'), 'rules');
  writeFileSync(join(adapter, 'projector.py'), 'print(1)');
  writeFileSync(join(adapter, 'SHA256SUMS'), 'old\n');
  writeFileSync(join(adapter, 'source', '__pycache__', 'cache.pyc'), 'cache');
  writeFileSync(join(adapter, '.pytest_cache', 'state'), 'cache');
  writeFileSync(join(adapter, 'source', '.mypy_cache', 'state'), 'cache');
  const files = listTreeFiles(adapter).map((file) => file.rel).sort();
  assert.deepEqual(files, ['SHA256SUMS', 'projector.py', 'source/entry-rules.md']);
  const sealed = resealSha256sumsText(root);
  const lines = sealed.trimEnd().split('\n');
  assert.deepEqual(lines.map((line) => line.slice(66)), ['projector.py', 'source/entry-rules.md']);
  assert.equal(lines[0], `${sha256Hex(readFileSync(join(adapter, 'projector.py')))}  projector.py`);

  assert.equal(stableStringify({ b: 1, a: { d: 2, c: [3] } }), '{"a":{"c":[3],"d":2},"b":1}');
});

test('fs-atomic: host readers, base hashes and transaction rollback are explicit', (t) => {
  const root = tempDir(t, 'shared-hashes-');
  const hostsDir = join(root, 'tool', 'harness-adapters', 'hosts');
  mkdirSync(hostsDir, { recursive: true });
  writeFileSync(join(hostsDir, 'alpha.json'), '\uFEFF{"shellId":"alpha"}\n');
  writeFileSync(join(hostsDir, 'beta.json'), '{broken');
  const hosts = readHostsLight(root);
  assert.deepEqual(hosts.map((host) => [host.name, host.stem, host.path]), [
    ['alpha.json', 'alpha', 'tool/harness-adapters/hosts/alpha.json'],
    ['beta.json', 'beta', 'tool/harness-adapters/hosts/beta.json']
  ]);
  assert.equal(hosts[0].descriptor.shellId, 'alpha');
  assert.equal(hosts[1].descriptor, null);
  assert.ok(Buffer.isBuffer(hosts[0].raw));
  assertCode(() => readHostsStrict(root), 'HOSTS_INVALID');
  const expectedHostHash = sha256Hex(Buffer.from(
    `alpha.json ${sha256Hex(readFileSync(join(hostsDir, 'alpha.json')))}\n`
    + `beta.json ${sha256Hex(readFileSync(join(hostsDir, 'beta.json')))}\n`, 'utf8'));
  assert.equal(hashHostsDir(root), expectedHostHash);

  const missing = readBaseFileHashes(root);
  assert.equal(missing.clientMapExists, false);
  assert.equal(missing.sumsExists, false);
  assert.equal(missing.clientMap, null);
  assert.equal(missing.sha256sums, null);
  assert.equal(missing.hosts, expectedHostHash);
  mkdirSync(join(root, 'config'), { recursive: true });
  writeFileSync(join(root, 'config', 'client-map.json'), '{}\n');
  writeFileSync(join(root, 'tool', 'harness-adapters', 'SHA256SUMS'), 'sums\n');
  const present = readBaseFileHashes(root);
  assert.equal(present.clientMapExists, true);
  assert.equal(present.sumsExists, true);
  assert.equal(present.clientMap, sha256Hex(Buffer.from('{}\n')));
  assert.equal(present.sha256sums, sha256Hex(Buffer.from('sums\n')));

  const existing = join(root, 'config', 'client-map.json');
  const tx = createWorkspaceTransaction(root);
  tx.write(existing, Buffer.from('{"changed":true}\n'));
  tx.write(join(root, 'new', 'nested', 'file.txt'), Buffer.from('created'));
  assert.equal(readFileSync(existing, 'utf8'), '{"changed":true}\n');
  assert.deepEqual(tx.rollback(), []);
  assert.equal(readFileSync(existing, 'utf8'), '{}\n');
  assert.equal(existsSync(join(root, 'new')), false);
});

test('fs-atomic: merged host readers prefer workspace hosts/ over bundled descriptors', (t) => {
  const root = tempDir(t, 'shared-merged-hosts-');
  const bundledDir = join(root, 'tool', 'harness-adapters', 'hosts');
  const workspaceDir = join(root, 'hosts');
  mkdirSync(bundledDir, { recursive: true });
  mkdirSync(workspaceDir, { recursive: true });
  writeFileSync(join(bundledDir, 'alpha.json'), '{"shellId":"alpha","scope":"bundled"}\n');
  writeFileSync(join(bundledDir, 'beta.json'), '{"shellId":"beta","scope":"bundled"}\n');
  writeFileSync(join(workspaceDir, 'alpha.json'), '{"shellId":"alpha","scope":"workspace"}\n');
  writeFileSync(join(workspaceDir, 'gamma.json'), '{"shellId":"gamma","scope":"workspace"}\n');

  const hosts = readHostsLight(root);
  assert.deepEqual(hosts.map((host) => [host.name, host.stem, host.path]), [
    ['alpha.json', 'alpha', 'hosts/alpha.json'],
    ['beta.json', 'beta', 'tool/harness-adapters/hosts/beta.json'],
    ['gamma.json', 'gamma', 'hosts/gamma.json']
  ]);
  assert.equal(hosts[0].descriptor.scope, 'workspace');
  assert.equal(hosts[1].descriptor.scope, 'bundled');
  assert.equal(hosts[0].abs, join(workspaceDir, 'alpha.json'));
  assert.equal(hosts[1].abs, join(bundledDir, 'beta.json'));
  const strict = readHostsStrict(root);
  assert.deepEqual(strict.map((host) => host.name), ['alpha.json', 'beta.json', 'gamma.json']);

  const expectedHash = sha256Hex(Buffer.from(
    `alpha.json ${sha256Hex(readFileSync(join(workspaceDir, 'alpha.json')))}\n`
    + `beta.json ${sha256Hex(readFileSync(join(bundledDir, 'beta.json')))}\n`
    + `gamma.json ${sha256Hex(readFileSync(join(workspaceDir, 'gamma.json')))}\n`, 'utf8'));
  assert.equal(hashHostsDir(root), expectedHash);
  assert.equal(readBaseFileHashes(root).hosts, expectedHash);

  writeFileSync(join(workspaceDir, 'broken.json'), '{broken');
  assertCode(() => readHostsStrict(root), 'HOSTS_INVALID');
});

test('python-runner: aliases are stripped, versions parsed and spawns fail closed', (t) => {
  const alias = 'C:\\Users\\example\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe';
  assert.equal(isWindowsStorePythonAlias(alias), true);
  assert.equal(isWindowsStorePythonAlias('/usr/bin/python3'), false);
  assert.equal(probePythonCandidate(alias, [], {}), null);
  const realDir = tempDir(t, 'shared-bin-');
  const pathValue = [realDir, 'C:\\Users\\example\\AppData\\Local\\Microsoft\\WindowsApps', alias].join(pathDelimiter);
  assert.equal(stripWindowsAppsPathValue(pathValue), realDir);
  if (process.platform === 'win32') {
    const env = cleanWindowsPathEnv({ PATH: pathValue });
    const key = Object.keys(env).find((name) => name.toUpperCase() === 'PATH');
    assert.equal(key.toUpperCase().includes('WINDOWSAPPS'), false);
    assert.equal(env[key].includes('WindowsApps'), false);
    assert.equal(env[key].includes(realDir), true);
  }

  assert.deepEqual(normalizeVersion('3.12.4'), [3, 12, 4]);
  assert.deepEqual(normalizeVersion([3, 11]), [3, 11]);
  assert.deepEqual(normalizeVersion({ major: 3, minor: 10, micro: 1 }), [3, 10, 1]);
  assert.deepEqual(versionRank([3, 9, 0]), { supported: true, preferred: false });
  assert.deepEqual(versionRank([3, 10, 0]), { supported: true, preferred: true });
  assert.deepEqual(parseLastJson('warning\n{"ok":true}\n'), { ok: true });
  assert.equal(parseLastJson('not json'), null);
  const env = pythonEnv('/workspace', '/home');
  assert.equal(env.AI_ROOT, '/workspace');
  assert.equal(env.PYTHONUTF8, '1');
  assert.equal(env.PYTHONDONTWRITEBYTECODE, '1');
  assert.equal(env.HOME, '/home');
  assert.equal(env.USERPROFILE, '/home');

  const empty = tempDir(t, 'shared-empty-');
  const noPython = probePython({ env: { PATH: empty }, cache: false });
  assert.equal(noPython.found, false);
  assert.equal(noPython.executable, null);
  assert.match(noPython.reason, /Python/);
  assert.equal(resolvePythonBin({ env: { PATH: empty }, cache: false }), 'python');
  assert.equal(runJsonPython('/missing-root', '/home', 'python', 'missing.py', []).spawnError, 'MISSING_SCRIPT: missing.py');
  assert.equal(runPythonScript('/missing-root', '/home', 'python', 'missing.py', []).spawnError, 'MISSING_SCRIPT: missing.py');
});

test('shadow-backup: byte-exact backup and restore report rollbackErrors without swallowing failures', (t) => {
  const workspace = tempDir(t, 'shared-shadow-ws-');
  const home = tempDir(t, 'shared-shadow-home-');
  const backupAbs = join(workspace, 'inbox', 'backup', 'case');
  mkdirSync(backupAbs, { recursive: true });
  const bytes = Buffer.from([0, 1, 2, 10, 255, 13, 10]);
  const skillPath = join(home, '.gemini', 'config', 'skills', 'wf', 'SKILL.md');
  mkdirSync(dirname(skillPath), { recursive: true });
  writeFileSync(skillPath, bytes);
  writeFileSync(join(dirname(skillPath), 'nested.txt'), 'nested');
  writeFileSync(join(home, '.gemini', 'config', 'skills', 'unrelated.txt'), 'keep');

  const fileShadow = join(home, '.claude', 'commands', 'wf.md');
  mkdirSync(dirname(fileShadow), { recursive: true });
  writeFileSync(fileShadow, 'flat-shadow');

  const backup = backupHomeShadows({
    root: workspace,
    home,
    backupAbs,
    includeClientId: true,
    shadows: [
      { clientId: 'antigravity', root: 'user-home', path: '.gemini/config/skills/wf' },
      { clientId: 'claude-code', root: 'user-home', path: '.claude/commands/wf.md' },
      { clientId: 'ignored', root: 'repo', path: 'logical' }
    ]
  });
  assert.equal(backup.entries.length, 2);
  const dirEntry = backup.entries.find((entry) => entry.path === '.gemini/config/skills/wf');
  assert.equal(dirEntry.clientId, 'antigravity');
  assert.equal(dirEntry.kind, 'directory');
  assert.equal(dirEntry.backupPath, 'home-shadows/user-home/.gemini/config/skills/wf');
  const skillFile = dirEntry.files.find((file) => file.rel === 'SKILL.md');
  assert.equal(skillFile.sha256, sha256Hex(bytes));
  assert.equal(readFileSync(join(backupAbs, ...skillFile.backupPath.split('/'))).equals(bytes), true);
  const flatEntry = backup.entries.find((entry) => entry.path === '.claude/commands/wf.md');
  assert.equal(flatEntry.kind, 'file');
  assert.equal(flatEntry.files[0].rel, '');

  rmSync(join(home, '.gemini', 'config', 'skills', 'wf'), { recursive: true, force: true });
  rmSync(fileShadow, { force: true });
  const restored = restoreShadowBackups({ home, backupAbs, entries: backup.entries });
  assert.deepEqual(restored.rollbackErrors, []);
  assert.deepEqual(restored.restored.sort(), ['.claude/commands/wf.md', '.gemini/config/skills/wf']);
  assert.equal(readFileSync(skillPath).equals(bytes), true);
  assert.equal(readFileSync(join(dirname(skillPath), 'nested.txt'), 'utf8'), 'nested');
  assert.equal(readFileSync(fileShadow, 'utf8'), 'flat-shadow');

  const tamperedBackup = join(backupAbs, 'home-shadows', 'user-home', '.gemini', 'config', 'skills', 'wf', 'SKILL.md');
  writeFileSync(tamperedBackup, 'tampered');
  rmSync(join(home, '.gemini', 'config', 'skills', 'wf'), { recursive: true, force: true });
  const failed = restoreShadowBackups({ home, backupAbs, entries: [dirEntry] });
  assert.equal(failed.rollbackErrors.length, 1);
  assert.equal(failed.rollbackErrors[0].path, '.gemini/config/skills/wf');
  assert.equal(failed.rollbackErrors[0].code, 'SHADOW_RESTORE_FAILED');
  assert.match(failed.rollbackErrors[0].message, /备份|SHADOW_RESTORE_FAILED/);
  assert.equal(existsSync(skillPath), false);

  const borrowed = tempDir(t, 'shared-borrow-');
  const borrowedFile = join(borrowed, 'SKILL.md');
  writeFileSync(borrowedFile, 'marker [client:codex]\n');
  assert.equal(readBorrowedClient(borrowedFile, 'antigravity'), 'codex');
  assert.equal(readBorrowedClient(borrowedFile, 'codex'), null);
  mkdirSync(join(borrowed, 'wf'), { recursive: true });
  writeFileSync(join(borrowed, 'wf', 'SKILL.md'), '[client:other]\n');
  const shadowRow = inspectShadow({ baseAbs: borrowed, rootKind: 'user-home', path: 'wf', clientId: 'antigravity' });
  assert.equal(shadowRow.exists, true);
  assert.equal(shadowRow.isDir, true);
  assert.equal(shadowRow.borrowedClient, 'other');
  assert.equal(inspectShadow({ baseAbs: borrowed, rootKind: 'user-home', path: '.ssh/wf', clientId: 'x' }).exists, false);
});

test('client presets are data-driven, frozen and preserve both export contracts', () => {
  assert.deepEqual(ENTRY_NAMES, ['wf', 'wfa', 'wfat']);
  assert.deepEqual([...ENTRY_ARTIFACTS], ['wf/SKILL.md', 'wfa/SKILL.md', 'wfat/SKILL.md']);
  assert.deepEqual(CLIENT_PROFILES.map((profile) => profile.id), [
    'codebuddy', 'antigravity', 'codex', 'claude-code', 'cursor', 'windsurf',
    'cline', 'workbuddy', 'zcode', 'trae', 'qoder', 'doubao'
  ]);
  assert.deepEqual(CLIENT_ONBOARDING_PRESETS.map((preset) => preset.key), [
    'codebuddy', 'antigravity', 'claude-code', 'cursor', 'windsurf', 'cline', 'custom'
  ]);
  assert.equal(Object.isFrozen(CLIENT_ONBOARDING_PRESETS), true);
  assert.equal(Object.isFrozen(CLIENT_ONBOARDING_PRESETS[0].target), true);
  assert.equal(Object.isFrozen(CLIENT_ONBOARDING_PRESETS[0].shadowPaths[0]), true);
  const descriptor = buildDelegatedDescriptor({
    clientId: 'antigravity',
    displayName: 'Antigravity',
    platform: 'codex',
    targetRoot: 'repo',
    targetPath: '.agents/skills',
    shadows: CLIENT_ONBOARDING_PRESETS[1].shadowPaths,
    reloadHint: ''
  });
  assert.equal(descriptor.shellId, 'antigravity');
  assert.equal(descriptor.platform, 'codex');
  assert.equal(descriptor.rollbackSlot.path, 'inbox/backup/harness-shell-vault/antigravity');
  assert.equal(descriptor.preflight.find((item) => item.id === 'retire-shadows').blocking, true);
  assert.deepEqual(descriptor.writeSet.map((item) => item.path), [
    '.agents/skills/wf/SKILL.md', '.agents/skills/wfa/SKILL.md', '.agents/skills/wfat/SKILL.md'
  ]);
  const userHomeDescriptor = buildDelegatedDescriptor({
    clientId: 'my-tool', displayName: 'My Tool', platform: 'codex', targetRoot: 'user-home',
    targetPath: '.my-tool/skills', shadows: [], reloadHint: ''
  });
  assert.equal(userHomeDescriptor.targets[0].root, 'user-home');
  assert.match(userHomeDescriptor.reload.hint, /用户目录/);
  assert.equal(userHomeDescriptor.preflight.some((item) => item.id === 'retire-shadows'), false);
});
