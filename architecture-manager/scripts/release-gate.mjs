// Manual release-gate reader: collects the two independent gate readouts plus the
// four BP-6 commit readings into one reviewable draft. Deliberately does NOT run
// conform, commit, or push (see docs/发布门禁.md:14-32 and AD-3).
//
// Artifact smoke (裁定 D6, 2026-12-07): launches the packaged artifact and reads ui:version plus
// scan readiness back (scripts/electron-artifact-check.mjs). Default ON; `--no-artifact-smoke`
// turns it off; `--evidence` (synthetic evidence injection, tests only) skips it unless
// `--artifact-smoke` is passed explicitly. A failed smoke makes the draft red and exits 1.
//
// usage: node scripts/release-gate.mjs [--out <draft.json>] [--evidence <conform.json>]
//        [--with-sbom] [--with-audit]   (P7 manual optional supply-chain steps; no hooks)
//        [--artifact-smoke] [--no-artifact-smoke] [--artifact <exe>]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { computeWaiting } from './release-gate-waiting.mjs';
import { sourceSnapshot } from './conform-proof.mjs';
import { runProductionAudit } from './supply-chain/audit.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const root = path.resolve(managerRoot, '..');
const managerVersion = JSON.parse(fs.readFileSync(path.join(managerRoot, 'package.json'), 'utf8')).version;
const outFlag = process.argv.indexOf('--out');
const outFile = outFlag >= 0 ? path.resolve(process.argv[outFlag + 1]) : null;
const evidenceFlag = process.argv.indexOf('--evidence');
const evidenceFile = evidenceFlag >= 0 ? path.resolve(process.argv[evidenceFlag + 1]) : null;
const readJson = file => {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch { return null; }
};
const git = args => execFileSync('git', ['-C', root, ...args], { encoding: 'utf8', windowsHide: true }).trim();

const manager = readJson(evidenceFile || path.join(os.tmpdir(), 'architecture-manager-conform', 'conform.json'));
// 两档各自读三件按档位命名的证据（2026-12-09 用户裁定）：不再读无后缀的混档文件；
// 任一档缺文件或判据不一致即该档红，两档都要 ok。
const DOCS_PROFILES = ['internal', 'shareable'];
const docsProfiles = Object.fromEntries(DOCS_PROFILES.map((profile) => {
  const site = readJson(path.join(root, 'docs-site', 'data', `conform-report.${profile}.json`));
  const lock = readJson(path.join(root, 'docs-site', 'data', `source-lock.${profile}.json`));
  const generated = readJson(path.join(root, 'docs-site', 'data', `generated-report.${profile}.json`));
  const sourceLockMatches = !!site && !!lock && site.sourceLockDigest === lock.digest;
  const generatedMatches = !!site && !!generated && site.generatedDigest === generated.digest;
  const ok = !!site && site.counts?.fail === 0 && sourceLockMatches && generatedMatches;
  return [profile, {
    present: !!site,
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
const docsSiteOk = DOCS_PROFILES.every((profile) => docsProfiles[profile].ok);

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
const ahead = Number(git(['rev-list', '--count', 'origin/main..HEAD']));
const remoteConsistent = ahead === 0;

// P7a (approved P-table 20261111): manual optional supply-chain steps.
// SBOM is offline-capable (npm built-in, CycloneDX). Requested audits use the
// allowlisted fallback records every endpoint; overall audit failure blocks green.
const evidenceDir = outFile ? path.dirname(outFile) : path.join(os.tmpdir(), 'architecture-manager-conform');
let supplyChain = null;
if (process.argv.includes('--with-sbom') || process.argv.includes('--with-audit')) {
  supplyChain = { sbom: null, audit: null };
  fs.mkdirSync(evidenceDir, { recursive: true });
  if (process.argv.includes('--with-sbom')) {
    const run = spawnSync('npm', ['sbom', '--sbom-format', 'cyclonedx', '--json'], { cwd: managerRoot, encoding: 'utf8', shell: true, maxBuffer: 64 * 1024 * 1024 });
    try {
      const bom = JSON.parse(run.stdout);
      const file = path.join(evidenceDir, 'sbom.cdx.json');
      fs.writeFileSync(file, JSON.stringify(bom, null, 2) + '\n');
      supplyChain.sbom = { file, bomFormat: bom.bomFormat, specVersion: bom.specVersion, components: (bom.components || []).length };
    } catch {
      supplyChain.sbom = { error: 'SBOM_PARSE_FAILED', detail: String(run.stderr || '').slice(0, 300) };
    }
  }
  if (process.argv.includes('--with-audit')) {
    const configured = spawnSync('npm', ['config', 'get', 'registry'], {
      cwd: managerRoot, encoding: 'utf8', shell: true, windowsHide: true, timeout: 30000
    });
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
else if (evidenceFlag >= 0 && !smokeForced) artifactSmoke.skipped = 'SYNTHETIC_EVIDENCE';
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
      fs.existsSync(path.join(managerRoot, 'release', `Architecture-Manager-${managerVersion}-setup-x64.exe`)) &&
      fs.existsSync(path.join(managerRoot, 'release', `Architecture-Manager-${managerVersion}-portable-x64.exe`))
    )
  }),
  supplyChain,
  artifactSmoke,
  ok: !!manager?.ok && !staleManagerEvidence && !supplyChainBlocking && !artifactSmokeBlocking && docsSiteOk
};

const text = JSON.stringify(draft, null, 2) + '\n';
process.stdout.write(text);
if (outFile) fs.writeFileSync(outFile, text, 'utf8');
if (artifactSmokeBlocking) process.exitCode = 1;
