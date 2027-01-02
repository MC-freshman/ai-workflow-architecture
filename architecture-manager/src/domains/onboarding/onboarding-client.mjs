import {parseJson as parseJsonText} from '../../core/json.mjs';
import {managementRuntimePlan,installManagementRuntime} from '../platforms/management-runtime.mjs';
import { platformPython } from '../platforms/runtime-binding.mjs';
import { readMachineLocal, resolveMachineTool } from '../platforms/machine-local.mjs';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { isAbsolute, join, relative, resolve, extname, sep } from 'node:path';
import { randomBytes, randomUUID } from 'node:crypto';
import { targetPath } from '../../core/paths.mjs';
import { sha256,sha256File } from '../../core/hash.mjs';
import {assertScopedActive} from '../../infrastructure/process-scope.mjs';
import { readOnboardingConfig } from './onboarding-config.mjs';
import { collectEntrySkillFiles } from './onboarding-entry-skills.mjs';
import { plannedFiles, applyGeneratedFiles, verifyFiles } from '../../transactions/onboarding-files.mjs';
import { atomicWrite } from '../../transactions/kernel.mjs';
import { runOwnedProcess } from '../../core/owned-process.mjs';
import { runtimeFile } from '../../core/runtime-path.mjs';

const json = (value) => `${JSON.stringify(value, null, 2)}\n`;
const load = (path) => parseJsonText(readFileSync(path, 'utf8'));
const portable = (workspaceRoot, value) => {
  if (typeof value !== 'string' || !value) return '';
  const absolute = isAbsolute(value) ? resolve(value) : resolve(workspaceRoot, value);
  const rel = relative(workspaceRoot, absolute).replaceAll('\\', '/');
  if (!rel || rel === '..' || rel.startsWith('../') || isAbsolute(rel)) return '';
  return rel;
};
const anchored = (workspaceRoot, value) => {
  if (typeof value !== 'string' || !value) return value;
  return isAbsolute(value) ? resolve(value) : targetPath(workspaceRoot, value);
};
const insideOrEqual = (parent, candidate) => {
  if (typeof candidate !== 'string' || !candidate) return false;
  const rel = relative(parent, resolve(candidate));
  return rel === '' || (rel !== '..' && !rel.startsWith(`..${sep}`) && !isAbsolute(rel));
};

export function buildOnboardingClientPlan({ workspaceRoot, platformId, now = new Date().toISOString() }) {
  const snapshot = readOnboardingConfig({ workspaceRoot, platformId });
  const { python } = platformPython(workspaceRoot, platformId);
  const base = `${platformId}/bridge/manager-client`;
  const files = ['cli_client.py', 'platform_defaults.mjs'].map((name) => ({
    path: `${base}/${name}`, content: readFileSync(runtimeFile(name), 'utf8')
  }));
  const managementRuntime = managementRuntimePlan(workspaceRoot, platformId);
  const portablePython = portable(workspaceRoot, python);
  const adapter = `${platformId}/bridge/client-adapter.json`;
  let descriptor = {
    schema: 'architecture-manager-client/v1', platformId, kind: 'cli', executable: portablePython,
    args: ['-B', `${base}/cli_client.py`, adapter], preset: 'architecture-json-cli',
    nativeVerified: false, installedClient: true
  };
  const previous = targetPath(workspaceRoot, adapter);
  if (existsSync(previous)) {
    const native = load(previous);
    if (native.sourceBody) {
      descriptor = { ...native };
      if (extname(native.sourceBody.path) === '.py') descriptor.executable = portablePython;
    }
    if (native.server && !retiredRoute(native.server.args)) descriptor.server = native.server;
    else delete descriptor.server;
  }
  descriptor.management={executable:portable(workspaceRoot,managementRuntime.target),executableSha256:managementRuntime.sha256,args:[`${base}/platform_defaults.mjs`,snapshot.configPath],moduleSha256:sha256(files.find(file=>file.path.endsWith('platform_defaults.mjs')).content)};

  files.push({ path: adapter, content: json(descriptor) });
  const entrySkills = collectEntrySkillFiles({ workspaceRoot, platformId });
  const planned = plannedFiles(workspaceRoot, files);
  return {
    schema: 'architecture-manager-plan/v1', kind: 'platform-client', planId: `client-${randomUUID()}`,
    workspaceRoot, generatedAt: now, applyMode: 'confirmation-required', writePerformed: false,
    target: { platformId }, payload: { files: planned, managementRuntime, entrySkills: entrySkills.summary },
    steps: [{ operation: '安装本平台管理命令运行时并恢复验证', target: managementRuntime.target },
      ...planned.map((file) => ({ operation: 'install-client-entry', target: file.path,
        oldSha256: file.beforeSha256, newSha256: file.newSha256 }))],
    verification: ['独立 CLI 只读核验本端配置和三仓登记', '挑战值绑定配置、客户端及发布清单',
      '原生客户端另行验证', '独立管理运行时有备份和恢复凭据', '壳同步单独预览、单独确认']
  };
}

const retiredRoute = (args) => Array.isArray(args) && args.some((arg) => /(?:^|[\\/])mcp_service\.py$/i.test(arg));

export function applyOnboardingClient(plan, options) {
  const expected=buildOnboardingClientPlan({workspaceRoot:plan.workspaceRoot,platformId:plan.target.platformId,now:plan.generatedAt});
  if(JSON.stringify(expected.payload)!==JSON.stringify(plan.payload))throw Error('PLAN_PAYLOAD_MISMATCH');
  installManagementRuntime(plan);
  return applyGeneratedFiles(plan,()=>expected,options);
}
export const verifyOnboardingClient = verifyFiles;

export function clientBinding(workspaceRoot, platformId) {
  const snapshot = readOnboardingConfig({ workspaceRoot, platformId });
  const configPath = targetPath(workspaceRoot, snapshot.configPath);
  const pins = Object.fromEntries(['runner', 'contracts', 'scannerRelease'].map((key) => [key, { path: snapshot.config[key], sha256: sha256(readFileSync(targetPath(workspaceRoot, `${snapshot.config[key]}/SHA256SUMS`))) }]));
  // Python json.dumps(sort_keys=True) recursively sorts keys; build the same byte stream.
  const ordered = Object.fromEntries(Object.keys(pins).sort().map((key) => [key, { path: pins[key].path, sha256: pins[key].sha256 }]));
  return { platformId, configSha256: sha256(readFileSync(configPath)), versionsSha256: sha256(JSON.stringify(ordered)), adapterSha256: sha256(readFileSync(targetPath(workspaceRoot, `${platformId}/bridge/client-adapter.json`))) };
}

export function validateClientReceipt(value, expected) {
  if (value?.schema !== 'architecture-client-receipt/v1' || value.challenge !== expected.challenge || value.platformId !== expected.platformId || value.configSha256 !== expected.configSha256 || value.versionsSha256 !== expected.versionsSha256 || value.businessRunExecuted !== false) throw new Error('CLIENT_RECEIPT_MISMATCH');
  if (value.client !== (expected.clientIdentity || 'architecture-json-cli-client') ||
      !['mcp-stdio', 'json-cli'].includes(value.transport) ||
      (expected.standard && (value.transport !== 'json-cli' || value.service !== 'platform-owned-json-cli' ||
        value.adapterSha256 !== expected.adapterSha256)) ||
      value.nativeVendorClientVerified === true ||
      !['tool', 'agent', 'software'].every((name) => Number.isInteger(value.registriesRead?.[name]) && value.registriesRead[name] >= 0)) {
    throw new Error('CLIENT_ROUTE_NOT_VERIFIED');
  }
  return true;
}

export async function probeOnboardingClient({ workspaceRoot, platformId }, { registerCancel = () => {}, serviceOnly=false } = {}) {
  const descriptor = targetPath(workspaceRoot, `${platformId}/bridge/client-adapter.json`);
  const installed = load(descriptor);
  const { python } = platformPython(workspaceRoot, platformId);
  const client = targetPath(workspaceRoot, `${platformId}/bridge/manager-client/cli_client.py`);
  const expectedClientArgs = ['-B', client, descriptor];
  if (installed.platformId !== platformId || retiredRoute(installed.server?.args) || retiredRoute(installed.args)) {
    throw Error('CLIENT_ROUTE_NOT_VERIFIED');
  }
  const adapter = serviceOnly ? { ...installed, kind: 'cli', sourceBody: null, executable: '',
    preset: 'architecture-json-cli', installedClient: true, args: expectedClientArgs } : installed;
  if(adapter.sourceBody) {
    const body=anchored(workspaceRoot,adapter.sourceBody.path),own=relative(targetPath(workspaceRoot,`${platformId}/runtime`),body);
    if(own.startsWith('..') || /^[A-Za-z]:/.test(own) || sha256File(body,{onBlock:assertScopedActive})!==adapter.sourceBody.entrySha256)throw Error('CLIENT_BODY_DRIFT');
  }
  if (adapter.kind === 'manual-native') return { platformId, status: 'waiting-user', issues: ['原生客户端尚未提交可验证回执；请选择已支持的 CLI 入口或导入 MCP 配置后测试。'], nativeVendorClientVerified: false };
  if (!['cli', 'mcp-stdio'].includes(adapter.kind)) throw new Error('CLIENT_ADAPTER_PENDING');
  const snapshot = readOnboardingConfig({ workspaceRoot, platformId });
  const standard = adapter.preset === 'architecture-json-cli' && adapter.installedClient === true;
  const local = readMachineLocal(workspaceRoot, platformId);
  const usesPython = standard || extname(adapter.sourceBody?.path || '') === '.py';
  const declared = anchored(workspaceRoot, adapter.executable);
  const explicit = !usesPython && local.clientExecutable ? resolveMachineTool({
    root: workspaceRoot, id: platformId, key: 'clientExecutable', local
  }) : null;
  const adapterExecutable = usesPython ? python : explicit?.path || declared;
  const adapterArgs = (adapter.args || []).map((arg) =>
    (arg.startsWith('-') || !arg.includes('/') && !arg.includes('\\')) ? arg : anchored(workspaceRoot, arg));
  if (!adapterExecutable || !existsSync(adapterExecutable)) throw new Error('CLIENT_CONNECTION_FAILED');
  const runner = anchored(workspaceRoot, snapshot.config.runner);
  if ([adapterExecutable, ...adapterArgs].some(arg => insideOrEqual(runner, arg))) throw new Error('CLIENT_ROUTE_NOT_VERIFIED');
  if (standard) {
    const bundled = snapshot.config.interpreters?.['.py'];
    if (adapter.kind !== 'cli' || (declared && declared !== python &&
        (!bundled || declared !== anchored(workspaceRoot, bundled))) ||
        JSON.stringify(adapterArgs) !== JSON.stringify(expectedClientArgs)) throw Error('CLIENT_ROUTE_NOT_VERIFIED');
    if (sha256File(client) !== sha256File(runtimeFile('cli_client.py'))) throw Error('CLIENT_ENTRY_DRIFT');
  }
  const expected = { ...clientBinding(workspaceRoot, platformId), standard, challenge: randomBytes(32).toString('hex'),
    clientIdentity: !standard && adapter.kind === 'cli' ? adapter.clientIdentity || 'architecture-json-cli-client' : 'architecture-json-cli-client' };
  const directory = targetPath(workspaceRoot, `${platformId}/runtime/maintenance/manager-onboarding/client-probes/${randomUUID()}`); mkdirSync(directory, { recursive: true });
  let executable = adapterExecutable; let args = adapterArgs; let request = expected;
  if (adapter.kind === 'mcp-stdio') {
    const transport = join(directory, 'mcp-transport.json');
    atomicWrite(transport, json({ server: { executable, args } }), randomUUID());
    executable = python; args = ['-B', runtimeFile('cli_client.py'), transport];
    request = { tool: adapter.probeTool || 'architecture_probe', arguments: { ...adapter.probeArguments, ...expected } };
  }
  const response = await runOwnedProcess({ python, executable, args, input: json(request), cwd: directory, env: { ...process.env, AI_ROOT: resolve(workspaceRoot), PYTHONUTF8: "1" }, timeout: 30000, registerCancel });
  if (response.cancelled) throw new Error('ONBOARDING_CANCELLED');
  if (response.exitCode !== 0) throw new Error('CLIENT_CONNECTION_FAILED');
  const receipt = parseJsonText(response.stdout); validateClientReceipt(receipt, expected);
  if (standard && sha256File(client) !== sha256File(runtimeFile('cli_client.py'))) throw Error('CLIENT_ENTRY_DRIFT');
  const fresh = clientBinding(workspaceRoot, platformId);
  if (fresh.configSha256 !== expected.configSha256 || fresh.versionsSha256 !== expected.versionsSha256 || fresh.adapterSha256 !== expected.adapterSha256) throw new Error('INTEGRATION_BASELINE_MISMATCH');
  const result = { schema: 'architecture-manager-client-check/v1', status: 'passed', ...expected, receipt, checkedAt: new Date().toISOString(), serviceOnly,nativeVendorClientVerified: false,importedClientVerified:Boolean(adapter.sourceBody && adapter.kind==='cli' && adapter.sourceBody.mode==='json-cli'),bodyEntrySha256:adapter.sourceBody?.entrySha256 || null, writePerformed: true };
  const evidencePath = join(directory, `client-${randomUUID()}.json`);
  atomicWrite(evidencePath, json(result), randomUUID());
  atomicWrite(targetPath(workspaceRoot, `${platformId}/runtime/maintenance/manager-onboarding/client-latest.json`), json(result), randomUUID()); return { ...result, evidencePath };
}
