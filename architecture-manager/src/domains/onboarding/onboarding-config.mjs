import {readMachineLocal} from '../platforms/machine-local.mjs';
import {platformPath} from '../../core/platform-path.mjs';
import {bridgeCompatibility,normaliseRunner} from '../platforms/bridge-compatibility.mjs';
import {reconcileHostManifest} from '../platforms/host-manifest.mjs';
import {providerTemplateStatus} from '../platforms/provider-templates.mjs';
import {gatewayBinding,assertGatewaySelection} from '../software/gateway-binding.mjs';
import {parseJson as parseJsonText} from '../../core/json.mjs';
// Configuration plans for an existing or new platform. All generated paths are
// derived from the selected workspace; platform-specific state never becomes shared code.
import { existsSync, mkdirSync, readFileSync, unlinkSync } from 'node:fs';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { randomUUID } from 'node:crypto';
import { sha256 } from '../../core/hash.mjs';
import { targetPath, defaultAuditRoot } from '../../core/paths.mjs';
import { validPlatformId } from '../../core/platforms.mjs';

import {recommendedCertificationPair} from '../certification/releases.mjs';
import {onboardingResumePreview} from '../platforms/onboarding-resume.mjs';
import { atomicWrite, makeId, output, requirePlan, saveCheckpoint, writeAudit } from '../../transactions/kernel.mjs';

const stringify = (value) => `${JSON.stringify(value, null, 2)}\n`;
const read = (path, fallback = {}) => existsSync(path) ? parseJsonText(readFileSync(path, 'utf8')) : fallback;
const SECRET = /password|passwd|secret|token|api[_-]?key|private[_-]?key/i;

export function assertConfigurationReferences(value) {
  if (!value || typeof value !== 'object') return;
  for (const [key, item] of Object.entries(value)) {
    if (key !== 'contextWindowTokens' && SECRET.test(key) && typeof item === 'string' && item && !item.startsWith('reference:') && !item.startsWith('${')) throw new Error(`RAW_SECRET_NOT_ALLOWED:${key}`);
    if (item && typeof item === 'object') assertConfigurationReferences(item);
  }
}

function context(workspaceRoot, platformId) {
  const root = resolve(workspaceRoot);
  if (!validPlatformId(platformId)) throw new Error('INVALID_PLATFORM_ID');
  targetPath(root, platformId);
  const configPath = [`${platformId}/bridge/runner-config.json`, `${platformId}/bridge/${platformId}-config.json`].find((path) => existsSync(targetPath(root, path))) || `${platformId}/bridge/${platformId}-config.json`;
  const config=read(targetPath(root,configPath));
  return { root, platformId, configPath, config, bridge: bridgeCompatibility(root,platformId,config).value, capabilities: read(targetPath(root, `${platformId}/bridge/capabilities.json`)) };
}

// Map 3 / 1C flat resource model: a resource root (tool/<id>, agent/<id>, software/<id>) carries
// manifest.json + SHA256SUMS. manifest.version is a label only; there is no current.json pointer
// and no versions/<v> directory to select. `requested` is accepted for caller compatibility but
// cannot change which bytes are selected.
function release(root, repository, id, _requested) {
  const path = targetPath(root, `${repository}/${id}`);
  const manifest = read(join(path, 'manifest.json'));
  const version = manifest.version;
  if (manifest.id !== id || typeof version !== 'string' || !version) throw new Error('RELEASE_IDENTITY_MISMATCH');
  return { id, version, path, manifestSha256: sha256(readFileSync(join(path, 'manifest.json'))), hashManifestSha256: sha256(readFileSync(join(path, 'SHA256SUMS'))) };
}

export function readOnboardingConfig({ workspaceRoot, platformId }) {
  const ctx = context(workspaceRoot, platformId);
  const versions = Object.fromEntries(['wf-runner', 'runtime-contracts', 'repo-lint'].map((id) => [id, release(ctx.root, 'tool', id)]));
  const client = read(targetPath(ctx.root, `${platformId}/bridge/client-adapter.json`));
  const automatic = read(targetPath(ctx.root, `${platformId}/runtime/maintenance/manager-onboarding/automatic.json`), null);
  const pendingAutomatic = automatic && automatic.status !== 'complete' && automatic.inputs && sha256(stringify(automatic.inputs)) === automatic.inputsSha256 ? { status: automatic.status, stoppedAt: automatic.stoppedAt, inputs: automatic.inputs, pending:automatic.pending || [],pendingSoftware:automatic.pendingSoftware || [] } : null;
  const binding=gatewayBinding(ctx.root,platformId,ctx.config),gateway=binding.value;
  const resolved = (value) => {
    if (typeof value !== 'string' || !value) return '';
    if (isAbsolute(value)) return resolve(value);
    return targetPath(ctx.root, value);
  };
  const resolvedMap = (value) => Object.fromEntries(Object.entries(value || {}).map(([key, path]) => [key, resolved(path)]));
  const backendRelative = ctx.config.executionBackend || (existsSync(join(ctx.root, platformId, 'bridge/backends/manager-sealed.json')) ? `${platformId}/bridge/backends/manager-sealed.json` : '');
  const backendPath = backendRelative ? resolved(backendRelative) : '';
  const machine=readMachineLocal(ctx.root,platformId);
  const python = machine.interpreters?.['.py'] ?? ctx.config.interpreters?.['.py'] ?? ctx.bridge.runner?.python ?? '';
  return { platformId, providerTemplates:providerTemplateStatus(ctx.root,platformId), backendFields:backendPath && existsSync(backendPath)?(()=>{const b=read(backendPath);return {distro:b.distro || '',guestInterpreter:b.interpreter || '/usr/bin/python3',wslExecutable:machine.wslExecutable || '',sharedReadOnlyBinds:b.sharedReadOnlyBinds??[],pathMap:b.pathMap??[]};})():{}, exists: existsSync(join(ctx.root, platformId)), configPath: ctx.configPath, config: ctx.config, versions, client, pendingAutomatic, gatewayBinding:{path:binding.path,recovered:binding.recovered,alternatives:binding.alternatives,selectionRequired:binding.selectionRequired},registeredBodies:resolvedMap({...gateway.bodies,...machine.bodies}),registeredInterpreterAliases:resolvedMap({...gateway.interpreterAliases,...machine.interpreterAliases}),resumePreview:onboardingResumePreview(ctx.root,platformId),performanceRecommendation:recommendedCertificationPair(ctx.root),fields: {
    displayName: ctx.bridge.displayName || platformId,
    pythonExecutable: resolved(python),
    environmentManifest: resolved(ctx.config.environmentManifest), scriptEnvironment: resolved(ctx.config.scriptEnvironment), executionBackend: backendPath,
    peerDispatcherModule: resolved(ctx.config.peerDispatcherModule), peerContentRoot: resolved(ctx.config.peerContentRoot),
    softwareGateway: ctx.config.softwareGateway?.replaceAll('\\', '/').includes('/_connector/') ? resolved(ctx.config.softwareGateway) : join(release(ctx.root, 'software', '_connector').path, 'connector.py'),
    softwareEnvironment: resolved(ctx.config.softwareEnvironment),
    clientKind: client.kind || 'cli', clientExecutable: resolved(machine.clientExecutable || client.executable) || '', clientArgs: client.args || [],
    probeTool: client.probeTool || '', probeArguments: client.probeArguments || {},
    gitAuthorName: ctx.config.commitIdentity?.name || '', gitAuthorEmail: ctx.config.commitIdentity?.email || '',
    contextWindowTokens:ctx.config.contextWindowTokens ?? '',contextWindowSource:ctx.config.contextWindowSource || '',resourceEnvironmentManifest:resolved(ctx.config.resourceEnvironmentManifest),
    runnerVersion: versions['wf-runner'].version, contractsVersion: versions['runtime-contracts'].version, scannerVersion: versions['repo-lint'].version,matrixVersion:(()=>{try{return release(ctx.root,'tool','architecture-ops').version;}catch{return null;}})()
  }, writePerformed: false };
}

function ownPath(root,platformId,path) {return path?platformPath(root,platformId,path):null;}

export function buildOnboardingConfigPlan({ workspaceRoot, platformId, fields = {}, confirmed = false, now = new Date().toISOString() }) {
  const ctx = context(workspaceRoot, platformId);
  const { root } = ctx;
  const portable = (value) => {
    if (typeof value !== 'string' || !value) return null;
    const absolute = isAbsolute(value) ? resolve(value) : resolve(root, value);
    const rel = relative(root, absolute).replaceAll('\\', '/');
    if (!rel || rel === '..' || rel.startsWith('../') || isAbsolute(rel)) return null;
    if (/[${}<>%]/.test(rel) || value.split(/[\\/]/).includes('..')) throw new Error('PLATFORM_CONFIGURATION_PATH_MISMATCH');
    targetPath(root, rel);
    return rel;
  };
  const mustPortable = (value) => { const rel = portable(value); if (rel === null) throw new Error('PLATFORM_CONFIGURATION_PATH_MISMATCH'); return rel; };
  const creating = !existsSync(join(root, platformId));
  if (creating && confirmed !== true) throw new Error('PLATFORM_SCAFFOLD_CONFIRMATION_REQUIRED');
  assertConfigurationReferences(fields);
  const runner = release(root, 'tool', 'wf-runner', fields.runnerVersion);
  const contracts = release(root, 'tool', 'runtime-contracts', fields.contractsVersion);
  const scanner = release(root, 'tool', 'repo-lint', fields.scannerVersion);
  const scannerPin=read(join(runner.path,'manifest.json')).dependencies?.workflows?.['repo-lint'];
  // The engine manifest records the generation that engine was tested with; a platform pin is a
  // moving adoption target, and the two ends are not changed by the same action. So a mismatch is a
  // named warning carried into the plan and the records, never a refusal. The declared checker still
  // wins for the pair, because the engine's own declaration is the authority the runner enforces at
  // resolve time; the requested version is reported rather than silently obeyed.
  const pairingWarnings=[];
  if(scannerPin && scannerPin!==scanner.version) {
    pairingWarnings.push(`VERSION_PAIR_MISMATCH: the scanner root label ${scanner.version} differs from the checker the selected engine declares (${scannerPin}); the flat root is the only selectable bytes and the request is recorded`);
  }
  if (!existsSync(join(runner.path, 'cli.py')) || !existsSync(join(contracts.path, 'contracts/runtime/validate_contracts.py')) || !existsSync(join(scanner.path, 'scripts/repo_lint.py'))) throw new Error('ONBOARDING_RELEASE_ENTRY_MISSING');
  const config = { ...ctx.config, platform: platformId, platformRoot: platformId, toolRoot: 'tool', agentRoot: 'agent', softwareRoot: 'software', runsRoot: `${platformId}/runtime/runs`, runner: 'tool/wf-runner', contracts: mustPortable(contracts.path), scannerRelease: 'tool/repo-lint', bridge: `${platformId}/bridge.json`, capabilities: `${platformId}/bridge/capabilities.json`, softwareRuntimeRoot: `${platformId}/runtime/software`, projectWriteRoots: (ctx.config.projectWriteRoots || [`${platformId}/workspaces`]).map(mustPortable), inputRoots: (ctx.config.inputRoots || [`${platformId}/workspaces`]).map(mustPortable) };
  const supportsSmoke=read(join(runner.path,'manifest.json')).interface?.['x-invocationSmoke']==='ai-invocation-smoke/v1';
  const judge=release(root,'tool','architecture-ops');
  if(supportsSmoke && read(join(judge.path,'manifest.json')).interface?.invocationSmoke!=='ai-invocation-smoke/v1') throw new Error('VERSION_PAIR_MISMATCH');
  config.invocationMatrixRelease=mustPortable(judge.path);
  delete config.pendingKeys;
  if('contextWindowTokens' in fields && fields.contextWindowTokens!=='') {
    const tokens=Number(fields.contextWindowTokens);if(!Number.isSafeInteger(tokens) || tokens<=0)throw Error('CONTEXT_WINDOW_REQUIRED');
    config.contextWindowTokens=tokens;config.contextWindowSource=fields.contextWindowSource || config.contextWindowSource || 'user-declared';
  }
  if (fields.gitAuthorName || fields.gitAuthorEmail) config.commitIdentity = { name: fields.gitAuthorName || '', email: fields.gitAuthorEmail || '' };
  for (const key of ['environmentManifest', 'scriptEnvironment', 'executionBackend', 'peerDispatcherModule', 'peerContentRoot', 'softwareEnvironment','resourceEnvironmentManifest']) {
    if (key in fields) {
      const path = ownPath(root, platformId, fields[key]);
      if (path) config[key] = mustPortable(path); else delete config[key];
    }
  }
  const pythonValue = fields.pythonExecutable || config.interpreters?.['.py'] || ctx.bridge.runner?.python;
  const python = pythonValue ? (isAbsolute(pythonValue) ? resolve(pythonValue) : (portable(pythonValue) ? targetPath(root, pythonValue) : pythonValue)) : pythonValue;
  const hostManifest=reconcileHostManifest(root,platformId,config,python);
  if(hostManifest.path)config.hostEnvironmentManifest=mustPortable(hostManifest.path);
  const portablePython = portable(python);
  if (python) {
    const interpreters = { ...(config.interpreters || {}) };
    if (portablePython) interpreters['.py'] = portablePython;
    else if (interpreters['.py'] && !portable(interpreters['.py'])) delete interpreters['.py'];
    if (Object.keys(interpreters).length) config.interpreters = interpreters; else delete config.interpreters;
  }
  if (config.executionBackend) config.scriptEnvironmentRungs = [{ execPath: 'kernel-sandbox', executionBackend: config.executionBackend, ...(config.scriptEnvironment ? { scriptEnvironment: config.scriptEnvironment } : {}), requiresSealedEnvironment: true }];
  else if ('executionBackend' in fields) config.scriptEnvironmentRungs = [];
  if ('softwareGateway' in fields && fields.softwareGateway) {
    const gateway = targetPath(root, mustPortable(fields.softwareGateway));
    const allowed = targetPath(root, 'software/_connector');
    if (!gateway.startsWith(`${allowed}\\`) && !gateway.startsWith(`${allowed}/`)) throw new Error('SOFTWARE_CONNECTOR_NOT_CONFIGURED');
    if (!existsSync(gateway)) throw new Error('SOFTWARE_CONNECTOR_ENTRY_MISSING');
    config.softwareGateway = mustPortable(gateway);
  } else if (!config.softwareGateway) config.softwareGateway = mustPortable(join(release(root, 'software', '_connector').path, 'connector.py'));
  const gatewayRegistration=assertGatewaySelection(gatewayBinding(root,platformId,config));
  config.softwareGatewayConfig = gatewayRegistration.relativePath;
  ownPath(root, platformId, config.softwareGatewayConfig);
  const cleanDefaults = { ...(ctx.bridge.defaults || {}) };
  delete cleanDefaults.workflowVersions;
  const baseRunner = normaliseRunner(ctx.bridge.runner);
  delete baseRunner.version;
  delete baseRunner.release;
  if (baseRunner.python && !portable(baseRunner.python)) delete baseRunner.python;
  const bridge = { ...ctx.bridge, schema: 'ai-platform-bridge/v1.1', platform: platformId, displayName: fields.displayName || ctx.bridge.displayName || platformId, shared: { ...ctx.bridge.shared, toolRegistry: 'tool/registry.json', agentRegistry: 'agent/registry.json', softwareRegistry: 'software/registry.json', architecturePrompt: 'AGENTS.md', readOnly: true }, runtimeRoot: `${platformId}/runtime`, modes: ['workflow', 'agent-workflow'], defaults: cleanDefaults, runner: { ...baseRunner, enabled: true, config: ctx.configPath, ...(portablePython ? { python: portablePython } : {}) } };
  const capabilities = Object.keys(ctx.capabilities).length ? ctx.capabilities : { schema: 'ai-platform-capabilities/v1', platform: platformId, checks: {}, permissionAdapters: [], profiles: {}, descriptor: { schema: 'ai-platform-descriptor/v2', platformId, protocols: ['ai-run-protocol/v1.1', 'ai-run-protocol/v1.2', 'ai-run-protocol/v1.3'], operations: ['prepare', 'next', 'submit', 'status', 'stop'], actions: {}, profiles: {}, enforcement: 'mediated', recovery: ['replay'] }, declaredAbsent: {}, unverified: {}, gapPlan: {} };
  if (!['cli', 'mcp-stdio', 'manual-native'].includes(fields.clientKind || 'cli')) throw new Error('CLIENT_ADAPTER_UNSUPPORTED');
  const oldClient = read(targetPath(root, `${platformId}/bridge/client-adapter.json`));
  const clientExecutable = portable(fields.clientExecutable || '') || portable(oldClient.executable || '') || '';
  const client = { ...oldClient, schema: 'architecture-manager-client/v1', platformId, kind: fields.clientKind || oldClient.kind || 'cli', executable: clientExecutable, args: fields.clientArgs || oldClient.args || [], probeTool: fields.probeTool || oldClient.probeTool || '', probeArguments: fields.probeArguments || {}, nativeVerified: false };
  if (client.server?.args?.some(arg => /(?:^|[\\/])mcp_service\.py$/i.test(String(arg)))) delete client.server;
  if (client.kind !== oldClient.kind || client.executable !== oldClient.executable || JSON.stringify(client.args) !== JSON.stringify(oldClient.args)) { delete client.preset; delete client.installedClient; delete client.server; }
  if (!Array.isArray(client.args) || client.args.some((value) => typeof value !== 'string')) throw new Error('CLIENT_ARGUMENTS_INVALID');
  const proposed = [...hostManifest.files,
    { path: `${platformId}/bridge.json`, content: stringify(bridge) },
    { path: ctx.configPath, content: stringify(config) },
    { path: `${platformId}/bridge/capabilities.json`, content: stringify(capabilities) },
    { path: `${platformId}/bridge/client-adapter.json`, content: stringify(client) }
  ];
  if (existsSync(targetPath(root, `${platformId}/bridge/bridge.json`))) proposed.push({ path: `${platformId}/bridge/bridge.json`, content: stringify(bridge) });
  if (!existsSync(targetPath(root, gatewayRegistration.relativePath)) || gatewayRegistration.recovered.length) proposed.push({ path: gatewayRegistration.relativePath, content: stringify({ schema: 'ai-software-gateway-config/v1', platformId, platform: process.platform === 'win32' ? 'windows' : process.platform === 'darwin' ? 'macos' : process.platform, softwareRoot: 'software', lockRoot: `${platformId}/runtime/software/locks`, evidenceRoot: `${platformId}/runtime/software/evidence`, bodies: {}, interpreters: portablePython ? { '.py': portablePython } : {},...gatewayRegistration.value }) });
  if (!existsSync(join(root, platformId, 'bridge/platform.md'))) proposed.push({ path: `${platformId}/bridge/platform.md`, content: `# ${bridge.displayName}\n\n平台 ID：${platformId}。管理台创建配置；接入状态以本平台的环境、能力、矩阵与客户端回环证据为准。\n` });
  const files = proposed.map((file) => {
    assertConfigurationReferences(file.path.endsWith('.json') ? parseJsonText(file.content) : {});
    const target = targetPath(root, file.path);
    return { ...file, beforeSha256: existsSync(target) ? sha256(readFileSync(target)) : null, newSha256: sha256(file.content) };
  });
  const plan = { schema: 'architecture-manager-plan/v1', kind: 'platform-configuration', planId: `onboard-config-${platformId}-${randomUUID()}`, workspaceRoot: root, generatedAt: now, applyMode: 'confirmation-required', writePerformed: false, target: { platformId, creating, userAuthorized: !creating || confirmed, inputs: fields, versions: { runner, contracts, scanner }, pairing: { declaredByEngine: scannerPin || null, requested: scanner.version, applied: scanner.version, mismatch: pairingWarnings.length > 0 } }, steps: files.map((file) => ({ operation: file.beforeSha256 === null ? 'create-config' : 'replace-config', target: file.path, oldSha256: file.beforeSha256, newSha256: file.newSha256 })), payload: { files }, hostManifest:{previousPath:hostManifest.previousPath || null,path:hostManifest.path || null,scope:hostManifest.scope || null},recoveredBindings:gatewayRegistration.recovered,warnings: pairingWarnings, verification: ['validate the exact generated targets and baselines', 'preserve unrelated existing fields', 'read back every applied file; declarations alone are not certification'] };
  return plan;
}

export function applyOnboardingConfig(plan, { actor = 'local-user', auditRoot = defaultAuditRoot(), now = new Date().toISOString(), failAfterFiles = null } = {}) {
  requirePlan(plan);
  for (const file of plan.payload?.files || []) {
    const target = targetPath(plan.workspaceRoot, file.path);
    const actual = existsSync(target) ? sha256(readFileSync(target)) : null;
    if (actual !== file.beforeSha256) throw new Error('INTEGRATION_BASELINE_MISMATCH');
  }
  const rebuilt = buildOnboardingConfigPlan({ workspaceRoot: plan.workspaceRoot, platformId: plan.target.platformId, fields: plan.target.inputs, confirmed: plan.target.userAuthorized, now: plan.generatedAt });
  if (JSON.stringify(rebuilt.payload) !== JSON.stringify(plan.payload) || JSON.stringify(rebuilt.target.versions) !== JSON.stringify(plan.target.versions)) throw new Error('PLAN_PAYLOAD_MISMATCH');
  const id = makeId(plan, now);
  const before = plan.payload.files.map((file) => ({ ...file, before: file.beforeSha256 === null ? null : readFileSync(targetPath(plan.workspaceRoot, file.path), 'utf8') }));
  const checkpoint = saveCheckpoint(auditRoot, id, stringify({ schema: 'onboarding-checkpoint/v1', workspaceRoot: plan.workspaceRoot, platformId: plan.target.platformId, files: before }));
  const written = [];
  try {
    for (const file of before) {
      const target = targetPath(plan.workspaceRoot, file.path);
      mkdirSync(dirname(target), { recursive: true });
      atomicWrite(target, file.content, id); written.push(file);
      if (failAfterFiles === written.length) throw new Error('SIMULATED_INTERRUPT');
    }
    const verification = verifyOnboardingConfig(plan);
    if (!verification.ok) throw new Error('ONBOARDING_READBACK_FAILED');
    return output(writeAudit({ actor, auditRoot, now, transactionId: id, plan, action: plan.kind, status: 'applied', target: plan.target.platformId, checkpointPath: checkpoint.path, checkpointSha256: checkpoint.sha256, newSha256: sha256(stringify(plan.steps)), writePerformed: true }), checkpoint.path);
  } catch (error) {
    for (const file of written.reverse()) {
      const target = targetPath(plan.workspaceRoot, file.path);
      if (existsSync(target) && sha256(readFileSync(target)) === file.newSha256) {
        if (file.before === null) unlinkSync(target); else atomicWrite(target, file.before, id);
      }
    }
    writeAudit({ actor, auditRoot, now, transactionId: id, plan, action: plan.kind, status: 'failed-restored', target: plan.target.platformId, checkpointPath: checkpoint.path, checkpointSha256: checkpoint.sha256, error: String(error.message) });
    throw error;
  }
}

export function verifyOnboardingConfig(plan) {
  requirePlan(plan);
  const files = (plan.payload?.files || []).map((file) => {
    const path = targetPath(plan.workspaceRoot, file.path);
    return { path: file.path, ok: existsSync(path) && sha256(readFileSync(path)) === file.newSha256 };
  });
  return { schema: 'architecture-manager-verification/v1', ok: files.length > 0 && files.every((file) => file.ok), files, writePerformed: false };
}
