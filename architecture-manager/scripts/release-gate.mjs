// Manual release-gate reader: collects the two independent gate readouts plus the
// four BP-6 commit readings into one reviewable draft. Deliberately does NOT run
// conform, commit, or push (see docs/发布门禁.md:14-32 and AD-3).
//
// Artifact smoke (裁定 D6, 2026-12-07): launches the packaged artifact and reads ui:version plus
// scan readiness back (scripts/electron-artifact-check.mjs). Default ON; `--no-artifact-smoke`
// turns it off; `--evidence` (synthetic evidence injection, tests only) skips it unless
// `--artifact-smoke` is passed explicitly. A failed smoke makes the draft red and exits 1.
// PORT-02: any red draft fails closed (exit 1) unless `--warn` is passed; synthetic
// `--evidence` injection is tests-only and never gates the exit code.
//
// usage: node scripts/release-gate.mjs [--profile governance|public] [--out <draft.json>]
//        [--evidence <conform.json>] [--with-sbom] [--with-audit]
//        [--artifact-smoke] [--no-artifact-smoke] [--artifact <exe>] [--warn] [--synthetic]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { computeWaiting } from './release-gate-waiting.mjs';
import { sourceSnapshot } from './conform-proof.mjs';
import { npmInvocation, runProductionAudit, runSupplyChainAudit } from './supply-chain/audit.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
export const DOCS_PROFILES = ['internal', 'shareable'];
export const RELEASE_PROFILES = ['governance', 'public'];

export function readJsonFile(file) {
  if (!fs.existsSync(file)) return { status: 'MISSING', file, value: null, error: null };
  try {
    return { status: 'ok', file, value: JSON.parse(fs.readFileSync(file, 'utf8')), error: null };
  } catch (error) {
    return { status: 'UNPARSEABLE', file, value: null, error: String(error?.message ?? error) };
  }
}

export function readDocsProfiles(root) {
  const readErrors = [];
  const profiles = Object.fromEntries(DOCS_PROFILES.map((profile) => {
    const siteRead = readJsonFile(path.join(root, 'docs-site', 'data', `conform-report.${profile}.json`));
    const lockRead = readJsonFile(path.join(root, 'docs-site', 'data', `source-lock.${profile}.json`));
    const generatedRead = readJsonFile(path.join(root, 'docs-site', 'data', `generated-report.${profile}.json`));
    for (const [kind, result] of [['site', siteRead], ['lock', lockRead], ['generated', generatedRead]]) {
      if (result.status === 'ok') continue;
      readErrors.push({
        profile,
        kind,
        path: path.relative(root, result.file).split(path.sep).join('/'),
        status: result.status,
        error: result.error
      });
    }
    const site = siteRead.value;
    const lock = lockRead.value;
    const generated = generatedRead.value;
    const sourceLockMatches = !!site && !!lock && site.sourceLockDigest === lock.digest;
    const generatedMatches = !!site && !!generated && site.generatedDigest === generated.digest;
    const ok = siteRead.status === 'ok' && site.counts?.fail === 0 && sourceLockMatches && generatedMatches;
    return [profile, {
      present: siteRead.status === 'ok',
      readStatus: { site: siteRead.status, lock: lockRead.status, generated: generatedRead.status },
      profile: site?.profile ?? profile,
      counts: site?.counts ?? null,
      digest: site?.digest ?? null,
      sourceLockDigest: site?.sourceLockDigest ?? null,
      generatedDigest: site?.generatedDigest ?? null,
      sourceLockMatches,
      generatedMatches,
      ok
    }];
  }));
  return { profiles, readErrors, ok: DOCS_PROFILES.every((profile) => profiles[profile].ok) };
}

export function gateExitCode(draft, { warn = false, synthetic = false } = {}) {
  const artifactSmokeBlocking = draft?.artifactSmoke?.ran === true && draft?.artifactSmoke?.ok !== true;
  if (artifactSmokeBlocking) return 1;
  if (draft?.ok === true) return 0;
  return warn || synthetic ? 0 : 1;
}

export function checkVersionMatch(root, workspaceManagerRoot = path.join(root, 'architecture-manager')) {
  const sources = [];
  const mismatches = [];
  const packageRead = readJsonFile(path.join(workspaceManagerRoot, 'package.json'));
  const expected = packageRead.status === 'ok' ? packageRead.value?.version ?? null : null;
  sources.push({ source: 'architecture-manager/package.json', status: packageRead.status, version: expected });
  if (!expected) mismatches.push({ source: 'architecture-manager/package.json', expected: null, actual: null, reason: packageRead.status === 'ok' ? 'VERSION_MISSING' : packageRead.status });
  const lockRead = readJsonFile(path.join(workspaceManagerRoot, 'package-lock.json'));
  if (lockRead.status !== 'ok') {
    sources.push({ source: 'architecture-manager/package-lock.json', status: lockRead.status, version: null });
    mismatches.push({ source: 'architecture-manager/package-lock.json', expected, actual: null, reason: lockRead.status });
  } else {
    const top = lockRead.value?.version ?? null;
    const rootPkg = lockRead.value?.packages?.['']?.version ?? null;
    sources.push({ source: 'architecture-manager/package-lock.json', status: 'ok', version: top });
    sources.push({ source: 'architecture-manager/package-lock.json#packages[""]', status: 'ok', version: rootPkg });
    if (top !== expected) mismatches.push({ source: 'architecture-manager/package-lock.json', expected, actual: top, reason: 'VERSION_MISMATCH' });
    if (rootPkg !== null && rootPkg !== expected) mismatches.push({ source: 'architecture-manager/package-lock.json#packages[""]', expected, actual: rootPkg, reason: 'VERSION_MISMATCH' });
  }
  const pyprojectPath = path.join(root, 'pyproject.toml');
  if (fs.existsSync(pyprojectPath)) {
    let pyVersion = null;
    try {
      const text = fs.readFileSync(pyprojectPath, 'utf8');
      const projectSection = text.split(/^\s*\[/m).find((section) => section.startsWith('project]'));
      pyVersion = projectSection ? /^\s*version\s*=\s*"([^"]+)"/m.exec(projectSection)?.[1] ?? null : null;
    } catch { pyVersion = null; }
    sources.push({ source: 'pyproject.toml', status: 'ok', version: pyVersion });
    if (pyVersion !== expected) mismatches.push({ source: 'pyproject.toml', expected, actual: pyVersion, reason: pyVersion === null ? 'VERSION_MISSING' : 'VERSION_MISMATCH' });
  }
  return { ok: Boolean(expected) && mismatches.length === 0, expected, sources, mismatches };
}

export function assessPublicChecks(checks, { synthetic = false } = {}) {
  const names = ['cleanTree', 'versionMatch', 'publicTree', 'portability', 'starterShell', 'supplyChain', 'artifactSmoke'];
  const failing = [];
  for (const name of names) {
    const check = checks?.[name];
    if (!check) { failing.push(`${name}:missing`); continue; }
    if (name === 'cleanTree' && (synthetic || check.skipped)) continue;
    if (name === 'supplyChain' && (synthetic || check.skipped)) continue;
    if (name === 'artifactSmoke') {
      if (check.ran === true && check.ok !== true) failing.push(name);
      continue;
    }
    if (check.ok !== true) failing.push(name);
  }
  return { ok: failing.length === 0, failing };
}

function runNodeJson(scriptPath, args, cwd) {
  const run = spawnSync(process.execPath, [scriptPath, ...args], {
    cwd, encoding: 'utf8', windowsHide: true, maxBuffer: 64 * 1024 * 1024
  });
  let doc = null;
  try { doc = JSON.parse(String(run.stdout || '')); } catch { doc = null; }
  return { run, doc };
}

function readGit(root, args) {
  const run = spawnSync('git', ['-C', root, ...args], { encoding: 'utf8', windowsHide: true });
  if (run.error || run.status !== 0) return { ok: false, stdout: '', error: String(run.error?.message || run.stderr || `exit-${run.status}`).slice(0, 240) };
  return { ok: true, stdout: String(run.stdout || '').trim() };
}

function runArtifactSmoke({ root, managerRootPath = managerRoot, managerVersion, evidenceDir, synthetic, smokeForced, smokeDisabled, artifact }) {
  let artifactSmoke = { ran: false, ok: null, skipped: null, file: null };
  if (smokeDisabled) artifactSmoke.skipped = 'DISABLED_BY_FLAG';
  else if (synthetic && !smokeForced) artifactSmoke.skipped = 'SYNTHETIC_EVIDENCE';
  else {
    fs.mkdirSync(evidenceDir, { recursive: true });
    const file = path.join(evidenceDir, 'artifact-smoke.json');
    const smokeScript = path.join(managerRootPath, 'scripts', 'electron-artifact-check.mjs');
    const smokeArgs = [smokeScript, '--workspace', root, '--expect-version', managerVersion, '--out', file];
    if (artifact) smokeArgs.push('--artifact', artifact);
    const run = spawnSync(process.execPath, smokeArgs, {
      cwd: managerRootPath, encoding: 'utf8', windowsHide: true, timeout: 300000
    });
    let parsed = null;
    try { parsed = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { parsed = null; }
    artifactSmoke = {
      ran: true,
      ok: run.status === 0 && parsed?.ok === true,
      exitCode: run.status,
      file,
      checks: parsed?.checks ?? null,
      observed: parsed?.observed ?? null,
      failure: parsed ? (parsed.failure ?? null) : (run.error ? String(run.error.message) : 'SMOKE_EVIDENCE_MISSING')
    };
  }
  return artifactSmoke;
}

export function runPublicGate({
  root,
  managerRootPath = managerRoot,
  managerVersion,
  synthetic = false,
  smokeForced = false,
  smokeDisabled = false,
  artifact = null,
  evidenceDir,
  runSupplyChain = runSupplyChainAudit,
  spawn = spawnSync
} = {}) {
  const gitStatus = readGit(root, ['status', '--porcelain']);
  const uncommitted = gitStatus.ok ? gitStatus.stdout.split(/\r?\n/).filter(Boolean).length : null;
  const headRead = readGit(root, ['rev-parse', 'HEAD']);
  const aheadRead = readGit(root, ['rev-list', '--count', 'origin/main..HEAD']);
  const ahead = aheadRead.ok ? Number(aheadRead.stdout) : 0;
  const remoteConsistent = ahead === 0;
  const cleanTree = synthetic
    ? { ok: true, skipped: 'SYNTHETIC_EVIDENCE', uncommitted, clean: uncommitted === 0 }
    : { ok: gitStatus.ok && uncommitted === 0, uncommitted, clean: uncommitted === 0, error: gitStatus.ok ? null : gitStatus.error };
  const versionMatch = checkVersionMatch(root, path.join(root, 'architecture-manager'));
  const publicTreeRun = runNodeJson(path.join(managerRootPath, 'scripts', 'check-public-tree.mjs'), ['--root', root, '--json', '--check-gitignore'], managerRootPath);
  const publicTree = {
    ok: publicTreeRun.run.status === 0 && publicTreeRun.doc?.ok === true,
    exitCode: publicTreeRun.run.status,
    filesScanned: publicTreeRun.doc?.filesScanned ?? null,
    pathViolations: publicTreeRun.doc?.pathViolations?.length ?? null,
    secretViolations: publicTreeRun.doc?.secretViolations?.length ?? null,
    personalPathViolations: publicTreeRun.doc?.personalPathViolations?.length ?? null,
    gitignoreOk: publicTreeRun.doc?.gitignore?.ok ?? null,
    error: publicTreeRun.doc ? null : String(publicTreeRun.run.stderr || 'NO_JSON').slice(0, 300)
  };
  const portabilityRun = runNodeJson(path.join(managerRootPath, 'scripts', 'check-portability.mjs'), ['--root', root, '--strict-seals', '--json'], managerRootPath);
  const portability = {
    ok: portabilityRun.run.status === 0 && portabilityRun.doc?.ok === true,
    exitCode: portabilityRun.run.status,
    filesScanned: portabilityRun.doc?.filesScanned ?? null,
    hardcodedPaths: portabilityRun.doc?.hardcodedPaths?.length ?? null,
    sealViolations: portabilityRun.doc?.sealViolations?.length ?? null,
    error: portabilityRun.doc ? null : String(portabilityRun.run.stderr || 'NO_JSON').slice(0, 300)
  };
  const shellRun = runNodeJson(path.join(managerRootPath, 'scripts', 'generate-starter-shell.mjs'), ['--root', root, '--check'], managerRootPath);
  const starterShell = {
    ok: shellRun.run.status === 0 && shellRun.doc?.ok === true,
    exitCode: shellRun.run.status,
    problems: shellRun.doc?.problems ?? null,
    error: shellRun.doc ? null : String(shellRun.run.stderr || 'NO_JSON').slice(0, 300)
  };
  let supplyChain;
  if (synthetic) {
    supplyChain = { ok: true, skipped: 'SYNTHETIC_EVIDENCE', blocking: false };
  } else {
    const audit = runSupplyChain({ workspaceRoot: root, managerRoot: path.join(root, 'architecture-manager') });
    supplyChain = {
      ok: audit.ok === true && audit.blocking !== true,
      blocking: Boolean(audit.blocking),
      counts: audit.prod?.counts ?? null,
      names: audit.prod?.names ?? [],
      offline: audit.prod?.offline ?? false,
      endpoint: audit.prod?.endpoint ?? null,
      error: audit.prod?.error ?? audit.error ?? null,
      pythonOk: audit.python?.ok ?? null,
      issues: audit.python?.issues ?? []
    };
  }
  const artifactSmoke = runArtifactSmoke({ root, managerRootPath, managerVersion, evidenceDir, synthetic, smokeForced, smokeDisabled, artifact });
  const checks = { cleanTree, versionMatch, publicTree, portability, starterShell, supplyChain, artifactSmoke };
  const verdict = assessPublicChecks(checks, { synthetic });
  return {
    schema: 'architecture-manager-release-gate/v1',
    profile: 'public',
    generatedAt: new Date().toISOString(),
    version: managerVersion,
    root,
    manager: { skipped: 'PUBLIC_PROFILE', ok: true },
    docsSite: { skipped: 'PUBLIC_PROFILE', ok: true, profiles: null, readErrors: [] },
    fourReadings: {
      headSha: headRead.ok ? headRead.stdout : null,
      cleanStatus: uncommitted === 0,
      uncommitted,
      remoteConsistent,
      ahead,
      committedBeforeChanges: true,
      note: remoteConsistent ? '远端一致' : `远端落后 ${ahead} 提交（P6c 外部依赖）`
    },
    checks,
    supplyChain,
    artifactSmoke,
    waiting: computeWaiting({
      version: managerVersion,
      staleManagerEvidence: false,
      remoteConsistent,
      docsSiteOk: true,
      pendingTerminalRelease: false
    }),
    failing: verdict.failing,
    ok: verdict.ok
  };
}

function main() {
  const root = path.resolve(managerRoot, '..');
  const managerVersion = JSON.parse(fs.readFileSync(path.join(managerRoot, 'package.json'), 'utf8')).version;
  const outFlag = process.argv.indexOf('--out');
  const outFile = outFlag >= 0 ? path.resolve(process.argv[outFlag + 1]) : null;
  const evidenceFlag = process.argv.indexOf('--evidence');
  const evidenceFile = evidenceFlag >= 0 ? path.resolve(process.argv[evidenceFlag + 1]) : null;
  const warn = process.argv.includes('--warn');
  const synthetic = process.argv.includes('--synthetic');
  const profileFlag = process.argv.indexOf('--profile');
  const profile = profileFlag >= 0 ? (process.argv[profileFlag + 1] || '') : 'governance';
  if (!RELEASE_PROFILES.includes(profile)) throw new Error(`UNKNOWN_PROFILE: ${profile} (expected governance or public)`);
  if (profile === 'public') {
    const evidenceDir = outFile ? path.dirname(outFile) : path.join(os.tmpdir(), 'architecture-manager-conform');
    const artifactFlag = process.argv.indexOf('--artifact');
    const draft = runPublicGate({
      root,
      managerRootPath: managerRoot,
      managerVersion,
      synthetic,
      smokeForced: process.argv.includes('--artifact-smoke'),
      smokeDisabled: process.argv.includes('--no-artifact-smoke'),
      artifact: artifactFlag >= 0 && process.argv[artifactFlag + 1] ? process.argv[artifactFlag + 1] : null,
      evidenceDir
    });
    const text = JSON.stringify(draft, null, 2) + '\n';
    process.stdout.write(text);
    if (outFile) fs.writeFileSync(outFile, text, 'utf8');
    const exitCode = gateExitCode(draft, { warn, synthetic });
    if (exitCode !== 0) process.exitCode = exitCode;
    return;
  }
  const git = args => execFileSync('git', ['-C', root, ...args], { encoding: 'utf8', windowsHide: true }).trim();

  const managerRead = readJsonFile(evidenceFile || path.join(os.tmpdir(), 'architecture-manager-conform', 'conform.json'));
  const manager = managerRead.value;
  // 两档各自读三件按档位命名的证据（2026-12-09 用户裁定）：不再读无后缀的混档文件；
  // 任一档缺文件或判据不一致即该档红，两档都要 ok。
  const docsSite = readDocsProfiles(root);
  const docsProfiles = docsSite.profiles;
  const docsSiteOk = docsSite.ok;

  const stepNames = manager?.results?.map(row => row.name) || [];
  const tests = manager?.results?.find(row => row.name === 'tests') || null;
  // P6b (approved P-table 20261111): staleEvidence must also detect source-byte changes,
  // not only the absence of the governance-drift step (ledger 2026-11-05 §4 limitation).
  let sourcesDrifted = null;
  try {
    const currentSources = sourceSnapshot(managerRoot);
    sourcesDrifted = Array.isArray(manager?.sources) ? JSON.stringify(manager.sources) !== JSON.stringify(currentSources) : null;
  } catch { sourcesDrifted = null; }
  const missingGovernanceStep = !stepNames.includes('governance-drift');
  const staleManagerEvidence = missingGovernanceStep || sourcesDrifted === true;
  const staleNote = missingGovernanceStep
    ? '证据早于 governance-drift 步骤；须用户终端（Node 24）重跑 npm run conform'
    : sourcesDrifted === true
      ? '证据源快照与当前源码不一致（sourceSnapshot 漂移）；须用户终端重跑 npm run conform 回填新 digest'
      : sourcesDrifted === null
        ? '证据含 governance-drift 步骤；源快照比对不可用（缺失或 CONFORM_SOURCE_LINK）'
        : '证据含 governance-drift 步骤且源快照与当前源码一致';

  const head = git(['rev-parse', 'HEAD']);
  const uncommitted = git(['status', '--porcelain']).split(/\r?\n/).filter(Boolean).length;
  const aheadRead = readGit(root, ['rev-list', '--count', 'origin/main..HEAD']);
  const ahead = aheadRead.ok ? Number(aheadRead.stdout) : null;
  const remoteConsistent = ahead === null ? null : ahead === 0;

  // P7a (approved P-table 20261111): manual optional supply-chain steps.
  // SBOM is offline-capable (npm built-in, CycloneDX). Requested audits use the
  // allowlisted fallback records every endpoint; overall audit failure blocks green.
  const evidenceDir = outFile ? path.dirname(outFile) : path.join(os.tmpdir(), 'architecture-manager-conform');
  let supplyChain = null;
  if (process.argv.includes('--with-sbom') || process.argv.includes('--with-audit')) {
    supplyChain = { sbom: null, audit: null };
    fs.mkdirSync(evidenceDir, { recursive: true });
    const npm = npmInvocation();
    if (process.argv.includes('--with-sbom')) {
      if (!npm.command) {
        supplyChain.sbom = { error: npm.error || 'NPM_UNAVAILABLE', detail: 'npm-cli.js not found' };
      } else {
        const run = spawnSync(npm.command, [...npm.args, 'sbom', '--sbom-format', 'cyclonedx', '--json'], { cwd: managerRoot, encoding: 'utf8', windowsHide: true, maxBuffer: 64 * 1024 * 1024 });
        try {
          const bom = JSON.parse(run.stdout);
          const file = path.join(evidenceDir, 'sbom.cdx.json');
          fs.writeFileSync(file, JSON.stringify(bom, null, 2) + '\n');
          supplyChain.sbom = { file, bomFormat: bom.bomFormat, specVersion: bom.specVersion, components: (bom.components || []).length };
        } catch {
          supplyChain.sbom = { error: 'SBOM_PARSE_FAILED', detail: String(run.stderr || '').slice(0, 300) };
        }
      }
    }
    if (process.argv.includes('--with-audit')) {
      const configured = npm.command
        ? spawnSync(npm.command, [...npm.args, 'config', 'get', 'registry'], {
          cwd: managerRoot, encoding: 'utf8', windowsHide: true, timeout: 30000
        })
        : { stdout: '' };
      const audit = runProductionAudit({ cwd: managerRoot, configuredRegistry: String(configured.stdout || '').trim() });
      const file = path.join(evidenceDir, 'audit.json');
      const attemptsFile = path.join(evidenceDir, 'audit-attempts.json');
      const evidence = audit.report || {
        schema: 'manager-production-audit-error/v1', ok: false, error: audit.error, attempts: audit.attempts
      };
      fs.writeFileSync(file, JSON.stringify(evidence, null, 2) + '\n');
      fs.writeFileSync(attemptsFile, JSON.stringify({ schema: 'manager-production-audit-attempts/v1', attempts: audit.attempts }, null, 2) + '\n');
      supplyChain.audit = {
        file,
        attemptsFile,
        ok: audit.ok,
        counts: audit.counts,
        names: audit.names,
        blocking: audit.blocking,
        offline: audit.offline,
        endpoint: audit.endpoint ?? null,
        error: audit.error ?? null,
        attempts: audit.attempts
      };
    }
  }
  const supplyChainBlocking = !!supplyChain?.audit?.blocking || supplyChain?.audit?.ok === false || !!supplyChain?.sbom?.error;

  // D6 artifact smoke: packaged artifact must start, report ui:version, and reach scan readiness.
  const smokeScript = path.join(managerRoot, 'scripts', 'electron-artifact-check.mjs');
  const smokeForced = process.argv.includes('--artifact-smoke');
  const smokeDisabled = process.argv.includes('--no-artifact-smoke');
  let artifactSmoke = { ran: false, ok: null, skipped: null, file: null };
  if (smokeDisabled) artifactSmoke.skipped = 'DISABLED_BY_FLAG';
  else if (synthetic && !smokeForced) artifactSmoke.skipped = 'SYNTHETIC_EVIDENCE';
  else {
    fs.mkdirSync(evidenceDir, { recursive: true });
    const file = path.join(evidenceDir, 'artifact-smoke.json');
    const smokeArgs = [smokeScript, '--workspace', root, '--expect-version', managerVersion, '--out', file];
    const artifactFlag = process.argv.indexOf('--artifact');
    if (artifactFlag >= 0 && process.argv[artifactFlag + 1]) smokeArgs.push('--artifact', process.argv[artifactFlag + 1]);
    const run = spawnSync(process.execPath, smokeArgs, {
      cwd: managerRoot, encoding: 'utf8', windowsHide: true, timeout: 300000
    });
    let parsed = null;
    try { parsed = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { parsed = null; }
    artifactSmoke = {
      ran: true,
      ok: run.status === 0 && parsed?.ok === true,
      exitCode: run.status,
      file,
      checks: parsed?.checks ?? null,
      observed: parsed?.observed ?? null,
      failure: parsed ? (parsed.failure ?? null) : (run.error ? String(run.error.message) : 'SMOKE_EVIDENCE_MISSING')
    };
  }
  const artifactSmokeBlocking = artifactSmoke.ran && artifactSmoke.ok !== true;

  const draft = {
    schema: 'architecture-manager-release-gate/v1',
    generatedAt: new Date().toISOString(),
    version: managerVersion,
    manager: {
      ok: manager?.ok ?? null,
      evidenceStatus: managerRead.status,
      evidenceError: managerRead.error,
      digest: manager?.digest ?? null,
      node: manager?.node ?? null,
      sourceStable: manager?.sourceStable ?? null,
      recordedAt: manager?.recordedAt ?? null,
      steps: stepNames,
      tests: tests ? { tests: tests.tests, pass: tests.pass, fail: tests.fail, skipped: tests.skipped, valid: tests.valid } : null,
      staleEvidence: staleManagerEvidence,
      sourcesDrifted,
      note: staleNote
    },
    docsSite: {
      profiles: docsProfiles,
      readErrors: docsSite.readErrors,
      ok: docsSiteOk
    },
    fourReadings: {
      headSha: head,
      cleanStatus: uncommitted === 0,
      uncommitted,
      remoteConsistent,
      ahead,
      committedBeforeChanges: true,
      note: remoteConsistent ? '远端一致' : `远端落后 ${ahead} 提交（P6c 外部依赖）`
    },
    waiting: computeWaiting({
      version: managerVersion,
      staleManagerEvidence,
      remoteConsistent,
      docsSiteOk,
      pendingTerminalRelease: !(
        fs.existsSync(path.join(managerRoot, 'release', `Sunmao-${managerVersion}-setup-x64.exe`)) &&
        fs.existsSync(path.join(managerRoot, 'release', `Sunmao-${managerVersion}-portable-x64.exe`))
      )
    }),
    supplyChain,
    artifactSmoke,
    ok: !!manager?.ok && !staleManagerEvidence && !supplyChainBlocking && !artifactSmokeBlocking && docsSiteOk
  };

  const text = JSON.stringify(draft, null, 2) + '\n';
  process.stdout.write(text);
  if (outFile) fs.writeFileSync(outFile, text, 'utf8');
  const exitCode = gateExitCode(draft, { warn, synthetic });
  if (exitCode !== 0) process.exitCode = exitCode;
}

const isMain = process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href;
if (isMain) main();
