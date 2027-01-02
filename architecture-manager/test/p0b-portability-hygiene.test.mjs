import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { defaultAuditRoot, localViewPath } from '../src/core/paths.mjs';
import { sha256 } from '../src/core/hash.mjs';
import { atomicWrite } from '../src/transactions/kernel.mjs';
import { plannedFiles, applyGeneratedFiles } from '../src/transactions/onboarding-files.mjs';
import { buildOnboardingConfigPlan, applyOnboardingConfig } from '../src/domains/onboarding/onboarding-config.mjs';
import { buildOnboardingClientPlan, applyOnboardingClient, probeOnboardingClient } from '../src/domains/onboarding/onboarding-client.mjs';
import { buildOnboardingAttestationPlan } from '../src/domains/onboarding/onboarding-attestation.mjs';
import { runDeriveDocs } from '../scripts/derive-docs.mjs';
import { readJsonFile, readDocsProfiles, gateExitCode } from '../scripts/release-gate.mjs';
import { npmInvocation } from '../scripts/supply-chain/audit.mjs';
import { seedRuntimeReleases } from './support/resources.mjs';
import { writeClientMap } from './support/client-map-fixture.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const testPython = process.env.ARCHITECTURE_MANAGER_TEST_PYTHON || 'python';
const pythonExecutable = execFileSync(testPython, ['-B', '-c', 'import sys;print(sys.executable)'], { encoding: 'utf8', windowsHide: true }).trim();

function tempRoot(t, prefix) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

function put(root, rel, value) {
  const abs = path.join(root, rel);
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  fs.writeFileSync(abs, typeof value === 'string' ? value : JSON.stringify(value, null, 2) + '\n');
}

test('ARCH-07: app-data roots are platform-aware for win32, darwin and linux', t => {
  const root = tempRoot(t, 'p0b-paths-');
  const home = path.join(path.parse(root).root, 'p0b-home');
  const winLocal = path.join(path.parse(root).root, 'p0b-local-app-data');

  assert.equal(
    defaultAuditRoot({ platform: 'win32', env: { LOCALAPPDATA: winLocal }, home }),
    path.join(winLocal, 'ArchitectureManager', 'audit')
  );
  assert.equal(
    defaultAuditRoot({ platform: 'win32', env: {}, home }),
    path.join(home, 'AppData', 'Local', 'ArchitectureManager', 'audit')
  );

  const darwin = defaultAuditRoot({ platform: 'darwin', env: {}, home });
  assert.equal(darwin, path.join(home, 'Library', 'Application Support', 'ArchitectureManager', 'audit'));
  assert.equal(darwin.includes('AppData'), false);
  assert.equal(darwin.includes(`${path.sep}Local${path.sep}`), false);

  const linux = defaultAuditRoot({ platform: 'linux', env: {}, home });
  assert.equal(linux, path.join(home, '.local', 'share', 'ArchitectureManager', 'audit'));
  assert.equal(linux.includes('AppData'), false);
  const xdg = defaultAuditRoot({ platform: 'linux', env: { XDG_DATA_HOME: path.join(root, 'xdg') }, home });
  assert.equal(xdg, path.join(root, 'xdg', 'ArchitectureManager', 'audit'));
  const freebsd = defaultAuditRoot({ platform: 'freebsd', env: {}, home });
  assert.equal(freebsd, linux);

  const workspace = path.join(root, 'workspace');
  fs.mkdirSync(workspace);
  const viewKey = sha256(fs.realpathSync(workspace)).slice(0, 24);
  const darwinView = localViewPath(workspace, { platform: 'darwin', env: {}, home });
  assert.equal(darwinView, path.join(home, 'Library', 'Application Support', 'ArchitectureManager', 'views', `${viewKey}.json`));
  assert.equal(darwinView.includes('AppData'), false);
  const linuxView = localViewPath(workspace, { platform: 'linux', env: { XDG_DATA_HOME: path.join(root, 'xdg') }, home });
  assert.equal(linuxView, path.join(root, 'xdg', 'ArchitectureManager', 'views', `${viewKey}.json`));
  const winView = localViewPath(workspace, { platform: 'win32', env: { LOCALAPPDATA: winLocal }, home });
  assert.equal(winView, path.join(winLocal, 'ArchitectureManager', 'views', `${viewKey}.json`));
});

function onboardingFixture(t) {
  const root = tempRoot(t, 'p0b-onboarding-');
  seedRuntimeReleases(root, { flat: true });
  for (const [repo, key] of [['tool', 'workflows'], ['agent', 'agents'], ['software', 'software']]) {
    put(root, `${repo}/registry.json`, { [key]: [] });
  }
  put(root, 'config/client-map.json', {
    schema: 'ai-client-map/v1',
    platforms: ['p0b-client'],
    clients: [{ client: 'p0b-client', platform: 'p0b-client', dispatch: 'cli', status: 'active', displayName: 'P0B Client' }]
  });
  const input = { workspaceRoot: root, platformId: 'p0b-client' };
  const auditRoot = path.join(root, 'audit');
  applyOnboardingConfig(buildOnboardingConfigPlan({ ...input, confirmed: true, fields: { pythonExecutable } }), { auditRoot });
  return { root, input, auditRoot, put };
}

test('PORT-05: attestation containment accepts POSIX-style inside paths and rejects traversal and sibling prefixes', t => {
  const { root, input, put } = onboardingFixture(t);
  const configPath = path.join(root, input.platformId, 'bridge', `${input.platformId}-config.json`);
  const capabilityRoot = path.join(root, input.platformId, 'runtime', 'maintenance', 'manager-onboarding', 'capabilities');
  const relative = path.posix.join(input.platformId, 'runtime', 'maintenance', 'manager-onboarding', 'capabilities', 'fixture', 'probe.json');
  put(root, relative, {
    platformId: input.platformId,
    configSha256: sha256(fs.readFileSync(configPath)),
    checks: {},
    prompt: {},
    software: []
  });
  const plan = buildOnboardingAttestationPlan({ ...input, evidencePath: path.join(root, relative) });
  assert.equal(plan.kind, 'platform-attestation');

  const sibling = path.join(`${capabilityRoot}-evil`, 'probe.json');
  assert.throws(() => buildOnboardingAttestationPlan({ ...input, evidencePath: sibling }), /PLATFORM_CONFIGURATION_PATH_MISMATCH/);
  const traversal = `${capabilityRoot}${path.sep}..${path.sep}..${path.sep}outside-probe.json`;
  assert.throws(() => buildOnboardingAttestationPlan({ ...input, evidencePath: traversal }), /PLATFORM_CONFIGURATION_PATH_MISMATCH/);
  assert.equal(fs.existsSync(path.join(root, 'outside-probe.json')), false);
});

test('PORT-05: client route containment checks resolve separators instead of trusting backslashes', async t => {
  const { root, input, auditRoot } = onboardingFixture(t);
  applyOnboardingClient(buildOnboardingClientPlan(input), { auditRoot });
  const adapterPath = path.join(root, input.platformId, 'bridge', 'client-adapter.json');
  const adapter = JSON.parse(fs.readFileSync(adapterPath, 'utf8'));
  const runner = path.join(root, 'tool', 'wf-runner');

  const runnerArg = `${runner}${path.sep}..${path.sep}wf-runner${path.sep}cli.py`;
  fs.writeFileSync(adapterPath, JSON.stringify({
    ...adapter,
    preset: 'custom-cli',
    installedClient: false,
    executable: pythonExecutable,
    args: ['-B', runnerArg]
  }, null, 2) + '\n');
  await assert.rejects(probeOnboardingClient(input), /CLIENT_ROUTE_NOT_VERIFIED/);

  fs.writeFileSync(adapterPath, JSON.stringify({
    ...adapter,
    preset: 'custom-cli',
    installedClient: false,
    executable: pythonExecutable,
    args: ['-B', path.join(runner, 'cli.py')]
  }, null, 2) + '\n');
  await assert.rejects(probeOnboardingClient(input), /CLIENT_ROUTE_NOT_VERIFIED/);

  // A sibling directory whose name merely shares the runner prefix must not be treated as inside it.
  const siblingScript = path.join(root, 'tool', 'wf-runner-evil', 'probe.py');
  put(root, 'tool/wf-runner-evil/probe.py', 'import sys\nsys.stdin.read()\nprint("{}")\n');
  fs.writeFileSync(adapterPath, JSON.stringify({
    ...adapter,
    preset: 'custom-cli',
    installedClient: false,
    executable: pythonExecutable,
    args: ['-B', siblingScript]
  }, null, 2) + '\n');
  await assert.rejects(probeOnboardingClient(input), error => {
    assert.match(error.message, /CLIENT_RECEIPT_MISMATCH/);
    assert.doesNotMatch(error.message, /CLIENT_ROUTE_NOT_VERIFIED/);
    return true;
  });
});

test('PORT-10: npmInvocation runs npm via process.execPath without shell:true on Windows', () => {
  const real = npmInvocation();
  assert.equal(real.command, process.execPath);
  assert.equal(real.args.length, 1);
  assert.equal(fs.existsSync(real.args[0]), true);
  assert.match(real.args[0].replaceAll('\\', '/'), /npm-cli\.js$/);
  const version = spawnSync(real.command, [...real.args, '--version'], {
    encoding: 'utf8', windowsHide: true, shell: false, timeout: 30000
  });
  assert.equal(version.status, 0, version.stderr);
  assert.match(version.stdout.trim(), /^\d+\.\d+\.\d+/);

  assert.deepEqual(npmInvocation({ platform: 'win32', execPath: path.join(os.tmpdir(), 'missing-node', 'node.exe'), env: {} }), {
    command: null, args: [], error: 'NPM_UNAVAILABLE'
  });
  assert.deepEqual(npmInvocation({ platform: 'linux', execPath: path.join(os.tmpdir(), 'missing-node', 'node'), env: {} }), {
    command: 'npm', args: []
  });
});

test('PORT-08: applyGeneratedFiles records rollbackErrors and still writes the audit event', t => {
  const root = tempRoot(t, 'p0b-rollback-');
  const auditRoot = path.join(root, 'audit');
  put(root, 'p0b/bridge/a.json', 'old-a');
  put(root, 'p0b/bridge/b.json', 'old-b');
  const files = plannedFiles(root, [
    { path: 'p0b/bridge/a.json', content: 'new-a' },
    { path: 'p0b/bridge/b.json', content: 'new-b' }
  ]);
  const plan = {
    schema: 'architecture-manager-plan/v1',
    planId: 'p0b-rollback',
    kind: 'platform-test',
    workspaceRoot: root,
    applyMode: 'confirmation-required',
    writePerformed: false,
    target: { platformId: 'p0b' },
    payload: { files }
  };
  let calls = 0;
  const faultingWriter = (target, content, transactionId) => {
    calls += 1;
    if (calls === 1) return atomicWrite(target, content, transactionId);
    throw Object.assign(new Error('SIMULATED_ROLLBACK_DENIED'), { code: 'EACCES' });
  };
  assert.throws(
    () => applyGeneratedFiles(plan, () => plan, { auditRoot, failAfterFiles: 1, atomicWriter: faultingWriter }),
    error => {
      assert.match(error.message, /SIMULATED_INTERRUPT/);
      assert.match(error.message, /ROLLBACK_INCOMPLETE/);
      assert.equal(error.rollbackErrors.length, 1);
      assert.equal(error.rollbackErrors[0].path, 'p0b/bridge/a.json');
      assert.equal(error.rollbackErrors[0].code, 'EACCES');
      assert.equal(error.transactionId.startsWith('p0b-rollback-'), true);
      return true;
    }
  );
  assert.equal(fs.readFileSync(path.join(root, 'p0b/bridge/a.json'), 'utf8'), 'new-a', 'failed rollback leaves the dirty state visible');
  assert.equal(fs.readFileSync(path.join(root, 'p0b/bridge/b.json'), 'utf8'), 'old-b');
  const events = fs.readFileSync(path.join(auditRoot, 'events.jsonl'), 'utf8').trim().split('\n').map(line => JSON.parse(line));
  const last = events.at(-1);
  assert.equal(last.status, 'failed-rollback-incomplete');
  assert.match(last.error, /SIMULATED_INTERRUPT/);
  assert.match(last.error, /ROLLBACK_INCOMPLETE/);
  assert.match(last.error, /p0b\/bridge\/a\.json/);
});

test('PORT-09: check-runtime-drift fails closed on corrupt bridge JSON with pinStatus corrupt', t => {
  const root = tempRoot(t, 'p0b-runtime-drift-');
  writeClientMap(root, ['probe']);
  const platformRoot = path.join(root, 'probe');
  for (const rel of ['bridge/manager-client', 'bridge/manager-providers']) fs.mkdirSync(path.join(platformRoot, rel), { recursive: true });
  for (const name of ['cli_client.py', 'platform_defaults.mjs', 'platform_provider.py']) {
    const folder = name === 'platform_provider.py' ? 'bridge/manager-providers' : 'bridge/manager-client';
    fs.copyFileSync(path.join(managerRoot, 'src', 'runtime', name), path.join(platformRoot, folder, name));
  }
  fs.writeFileSync(path.join(platformRoot, 'bridge', 'bridge.json'), JSON.stringify({ schema: 'ai-platform-bridge/v1.1', platform: 'probe' }));
  fs.writeFileSync(path.join(platformRoot, 'bridge.json'), '{not valid json\n');

  const result = spawnSync(process.execPath, [path.join(managerRoot, 'scripts', 'check-runtime-drift.mjs'), '--root', root], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(result.status, 1, result.stderr);
  const report = JSON.parse(result.stdout);
  const row = report.platforms.find(platform => platform.platformId === 'probe');
  assert.equal(report.ok, false);
  assert.deepEqual(report.corrupt, ['probe']);
  assert.deepEqual(report.drifted, ['probe']);
  assert.equal(row.ok, false);
  assert.equal(row.pinStatus, 'corrupt');
  assert.equal(row.pinError.code, 'UNPARSEABLE_BRIDGE_JSON');
  assert.equal(row.pinError.path, 'probe/bridge.json');
  assert.match(result.stderr, /RUNTIME_COMPONENT_DRIFT/);
  assert.match(result.stderr, /corrupt: probe\(probe\/bridge\.json\)/);
});

test('PORT-09: release-gate distinguishes MISSING from UNPARSEABLE and surfaces read status in draft', t => {
  const root = tempRoot(t, 'p0b-gate-read-');
  const missing = readJsonFile(path.join(root, 'missing.json'));
  assert.equal(missing.status, 'MISSING');
  assert.equal(missing.value, null);
  assert.equal(missing.error, null);

  const corruptFile = path.join(root, 'corrupt.json');
  fs.writeFileSync(corruptFile, '{broken\n');
  const corrupt = readJsonFile(corruptFile);
  assert.equal(corrupt.status, 'UNPARSEABLE');
  assert.equal(corrupt.value, null);
  assert.equal(typeof corrupt.error, 'string');
  assert.ok(corrupt.error.length > 0);

  put(root, 'docs-site/data/conform-report.internal.json', '{broken');
  put(root, 'docs-site/data/source-lock.internal.json', { digest: 'a' });
  put(root, 'docs-site/data/generated-report.internal.json', { digest: 'b' });
  const docs = readDocsProfiles(root);
  assert.equal(docs.ok, false);
  assert.equal(docs.profiles.internal.readStatus.site, 'UNPARSEABLE');
  assert.equal(docs.profiles.internal.readStatus.lock, 'ok');
  assert.equal(docs.profiles.shareable.readStatus.site, 'MISSING');
  assert.equal(docs.profiles.shareable.readStatus.lock, 'MISSING');
  assert.deepEqual(
    docs.readErrors.map(row => `${row.profile}:${row.kind}:${row.status}`),
    ['internal:site:UNPARSEABLE', 'shareable:site:MISSING', 'shareable:lock:MISSING', 'shareable:generated:MISSING']
  );
});

test('PORT-02: release-gate fails closed on a red draft and honors --warn', t => {
  const root = tempRoot(t, 'p0b-gate-exit-');
  const outFile = path.join(root, 'draft.json');
  const env = { ...process.env, TMPDIR: root, TEMP: root, TMP: root };
  const gate = path.join(managerRoot, 'scripts', 'release-gate.mjs');

  const red = spawnSync(process.execPath, [gate, '--no-artifact-smoke', '--out', outFile], { cwd: managerRoot, encoding: 'utf8', env, windowsHide: true });
  assert.equal(red.status, 1, red.stderr);
  const redDraft = JSON.parse(fs.readFileSync(outFile, 'utf8'));
  assert.equal(redDraft.ok, false);
  assert.equal(redDraft.manager.evidenceStatus, 'MISSING');
  assert.equal(redDraft.manager.evidenceError, null);

  const warnFile = path.join(root, 'draft-warn.json');
  const warned = spawnSync(process.execPath, [gate, '--warn', '--no-artifact-smoke', '--out', warnFile], { cwd: managerRoot, encoding: 'utf8', env, windowsHide: true });
  assert.equal(warned.status, 0, warned.stderr);

  const corruptEvidence = path.join(root, 'corrupt-evidence.json');
  fs.writeFileSync(corruptEvidence, '{not json');
  const strictEvidenceOut = path.join(root, 'draft-evidence-strict.json');
  const strictEvidence = spawnSync(process.execPath, [gate, '--no-artifact-smoke', '--evidence', corruptEvidence, '--out', strictEvidenceOut], { cwd: managerRoot, encoding: 'utf8', env, windowsHide: true });
  assert.equal(strictEvidence.status, 1, 'plain --evidence must fail closed on a red draft');
  const strictDraft = JSON.parse(fs.readFileSync(strictEvidenceOut, 'utf8'));
  assert.equal(strictDraft.ok, false);
  assert.equal(strictDraft.manager.evidenceStatus, 'UNPARSEABLE');
  assert.equal(typeof strictDraft.manager.evidenceError, 'string');
  assert.ok(strictDraft.manager.evidenceError.length > 0);

  const syntheticOut = path.join(root, 'draft-synthetic.json');
  const synthetic = spawnSync(process.execPath, [gate, '--synthetic', '--evidence', corruptEvidence, '--out', syntheticOut], { cwd: managerRoot, encoding: 'utf8', env, windowsHide: true });
  assert.equal(synthetic.status, 0, synthetic.stderr);
  const syntheticDraft = JSON.parse(fs.readFileSync(syntheticOut, 'utf8'));
  assert.equal(syntheticDraft.ok, false);
  assert.equal(syntheticDraft.manager.evidenceStatus, 'UNPARSEABLE');
  assert.equal(syntheticDraft.artifactSmoke.skipped, 'SYNTHETIC_EVIDENCE');

  assert.equal(gateExitCode({ ok: false, artifactSmoke: { ran: false } }), 1);
  assert.equal(gateExitCode({ ok: false, artifactSmoke: { ran: false } }, { warn: true }), 0);
  assert.equal(gateExitCode({ ok: false, artifactSmoke: { ran: true, ok: false } }, { warn: true }), 1);
  assert.equal(gateExitCode({ ok: true, artifactSmoke: { ran: false } }), 0);
});

function deriveWorkspace(t) {
  const root = tempRoot(t, 'p0b-derive-');
  put(root, 'tool/registry.json', {
    workflows: [{ id: 'wf-a', path: 'wf-a', enabled: true, invocable: true }],
    skills: [{ id: 'sk-1', path: 'skills/sk-1', state: 'active' }],
    packs: [], contracts: [], governance: [], tools: []
  });
  fs.mkdirSync(path.join(root, 'tool/skills/sk-1'), { recursive: true });
  put(root, 'agent/registry.json', { agents: [{ id: 'a-1' }] });
  put(root, 'software/registry.json', { software: [] });
  put(root, 'tool/team-group/registry.json', { teams: [] });
  put(root, 'config/client-map.json', {
    schema: 'ai-client-map/v1',
    platforms: ['p1'],
    clients: [{ client: 'c1', platform: 'p1', dispatch: 'runnable', status: 'active', displayName: 'Client One' }]
  });
  put(root, 'architecture-manager/package.json', { version: '1.2.3' });
  put(root, 'AGENTS.md', '# Clean\n');
  put(root, 'README.md', '# Top\n\n<!-- derive:registry-summary:start -->\nstale\n<!-- derive:registry-summary:end -->\n\nKeep prose.\n');
  put(root, 'agent/README.md', '# Agent\n\n<!-- derive:manager-version:start -->\nold\n<!-- derive:manager-version:end -->\n\nKeep agent prose.\n');
  return root;
}

test('PORT-08: derive-docs stages, writes atomically, and rolls back a partial multi-file failure', t => {
  const root = deriveWorkspace(t);
  const readme = path.join(root, 'README.md');
  const agentReadme = path.join(root, 'agent', 'README.md');
  const originalReadme = fs.readFileSync(readme);
  const originalAgent = fs.readFileSync(agentReadme);

  const ok = runDeriveDocs(root, { mode: 'write', targets: ['README.md', 'agent/README.md'] });
  assert.equal(ok.ok, true);
  assert.deepEqual(ok.updated, ['README.md', 'agent/README.md']);
  assert.deepEqual(ok.rollbackErrors, []);
  assert.ok(fs.readFileSync(readme, 'utf8').includes('Keep prose.'));
  assert.ok(fs.readFileSync(agentReadme, 'utf8').includes('现行管理台为 1.2.3'));
  for (const dir of [root, path.join(root, 'agent')]) {
    assert.equal(fs.readdirSync(dir).some(name => name.includes('.derive-') && name.endsWith('.tmp')), false, 'no temp files left behind');
  }

  fs.writeFileSync(readme, originalReadme);
  fs.writeFileSync(agentReadme, originalAgent);
  let calls = 0;
  const failed = runDeriveDocs(root, {
    mode: 'write',
    targets: ['README.md', 'agent/README.md'],
    atomicWrite: (target, content) => {
      calls += 1;
      if (calls === 2) throw Object.assign(new Error('SIMULATED_WRITE_FAILURE'), { code: 'EIO' });
      fs.writeFileSync(target, content);
    }
  });
  assert.equal(failed.ok, false);
  assert.deepEqual(failed.updated, []);
  assert.deepEqual(failed.rollbackErrors, []);
  assert.ok(failed.failed.includes('derive:write'));
  assert.ok(failed.failed.includes('derive:README.md'));
  assert.ok(failed.failed.includes('derive:agent/README.md'));
  assert.deepEqual(fs.readFileSync(readme), originalReadme, 'first file rolled back to exact original bytes');
  assert.deepEqual(fs.readFileSync(agentReadme), originalAgent);

  calls = 0;
  const rollbackFailed = runDeriveDocs(root, {
    mode: 'write',
    targets: ['README.md', 'agent/README.md'],
    atomicWrite: (target, content) => {
      calls += 1;
      if (calls >= 2) throw Object.assign(new Error('SIMULATED_EIO'), { code: 'EIO' });
      fs.writeFileSync(target, content);
    }
  });
  assert.equal(rollbackFailed.ok, false);
  assert.equal(rollbackFailed.rollbackErrors.length, 1);
  assert.equal(rollbackFailed.rollbackErrors[0].rel, 'README.md');
  assert.equal(rollbackFailed.rollbackErrors[0].code, 'EIO');
  assert.ok(rollbackFailed.failed.includes('derive:write'));
  assert.ok(rollbackFailed.failed.includes('derive:rollback:README.md'));
  assert.notEqual(fs.readFileSync(readme, 'utf8'), originalReadme.toString('utf8'), 'dirty state is visible when rollback fails');
  assert.deepEqual(fs.readFileSync(agentReadme), originalAgent);
});

test('SEC-12/G9: check-portability walk fallback skips instance dot directories', t => {
  const root = tempRoot(t, 'p0b-dotdirs-');
  put(root, 'docs/ok.md', 'portable\n');
  put(root, '.codebuddy/skills/wf/SKILL.md', 'local: C:\\Users\\alice\\secret\n');
  put(root, '.sunmao/backup/harness-shell-vault/local/current/slot.json', '{"path":"/home/alice/x"}\n');
  put(root, '.trae/x.md', 'C:\\Users\\alice\\y\n');
  put(root, '.workbuddy/x.md', 'C:\\Users\\alice\\z\n');
  put(root, '.zcode/x.md', 'C:\\Users\\alice\\w\n');

  const script = path.join(managerRoot, 'scripts', 'check-portability.mjs');
  const run = spawnSync(process.execPath, [script, '--root', root, '--json', '--warn'], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(run.status, 0, run.stderr);
  const report = JSON.parse(run.stdout);
  assert.equal(report.fileListSource, 'walk');
  assert.deepEqual(report.hardcodedPaths, []);
});
