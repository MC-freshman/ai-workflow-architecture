import {portableGateway} from '../../core/platform-path.mjs';
import {relative,resolve,isAbsolute} from 'node:path';
import {readMachineLocal} from '../platforms/machine-local.mjs';
import {gatewayBinding,assertGatewaySelection} from '../software/gateway-binding.mjs';
import {parseJson as parseJsonText} from '../../core/json.mjs';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { readOnboardingConfig, assertConfigurationReferences } from './onboarding-config.mjs';
import { targetPath } from '../../core/paths.mjs';
import { plannedFiles, applyGeneratedFiles, verifyFiles } from '../../transactions/onboarding-files.mjs';

export function applyBindingEdits(previous={},edits={}) {const result={...previous};for(const [id,path] of Object.entries(edits)){if(path)result[id]=path;else delete result[id];}return result;}
const json = (value) => `${JSON.stringify(value, null, 2)}\n`;
export function buildOnboardingProvidersPlan({ workspaceRoot, platformId, bodies = {}, interpreterAliases = {}, now = new Date().toISOString() }) {
  const snapshot = readOnboardingConfig({ workspaceRoot, platformId }); const root=resolve(workspaceRoot);
  const local=readMachineLocal(root,platformId);
  const portable=(value)=>{
    const rel=relative(root,resolve(root,value)).replaceAll('\\','/');
    if(!rel || rel==='..' || rel.startsWith('../') || isAbsolute(rel)) return null;
    targetPath(root,rel);
    return rel;
  };
  const edits=(section,values)=>Object.fromEntries(Object.entries(values).flatMap(([key,path])=>{
    if(!path) return [[key,'']];
    const rel=portable(path);
    if(rel) return [[key,rel]];
    if(local[section]?.[key]===resolve(path)) return [];
    throw Error('TRANSACTION_CONFIRMATION_REQUIRED:machine-local.'+section+'.'+key);
  }));
  if (!snapshot.exists || !snapshot.config.platform) throw new Error('ONBOARDING_CONFIGURATION_REQUIRED');
  const python = snapshot.fields.pythonExecutable;
  if (!python || !existsSync(python)) throw new Error('RUNTIME_PYTHON_REQUIRED');
  const registered = parseJsonText(readFileSync(targetPath(workspaceRoot, 'software/registry.json'), 'utf8')).software || [];
  for (const [id, path] of Object.entries(bodies)) {
    if (!registered.some((item) => item.id === id) || typeof path !== 'string' || (path && !existsSync(resolve(root,path)))) throw new Error('SOFTWARE_BODY_PATH_NOT_FOUND');
  }
  for (const path of Object.values(interpreterAliases)) if (typeof path!=='string' || (path && !existsSync(resolve(root,path)))) throw new Error('RUNTIME_PYTHON_REQUIRED');
  const providerPath = `${platformId}/bridge/manager-providers/platform_provider.py`;
  const providerRoot=`${platformId}/runtime/software/provider-state`;
  const bundled=portable(snapshot.config.interpreters?.['.py'] || python);
  if(!bundled) throw Error('RUNTIME_PYTHON_REQUIRED:bundled');
  const command = operation => [bundled,'-B',providerPath,operation,providerRoot];
  const binding=assertGatewaySelection(gatewayBinding(workspaceRoot,platformId,snapshot.config)),gatewayPath=binding.relativePath,oldGateway=binding.value;
  const gateway = { ...oldGateway, softwareRoot: snapshot.config.softwareRoot, lockRoot: `${platformId}/runtime/software/locks`, evidenceRoot: `${platformId}/runtime/software/evidence`, bodies: applyBindingEdits(oldGateway.bodies,edits('bodies',bodies)), interpreterAliases: applyBindingEdits(oldGateway.interpreterAliases,edits('interpreterAliases',interpreterAliases)), interpreters: { ...oldGateway.interpreters, '.py': bundled }, credentialProvider: command('credential'), sessionLaunch: command('launch'), sessionLiveness: command('liveness'), sessionTerminate: command('terminate'), credentialWorkspace: `${platformId}/runtime/software/credentials`, allowGuiLaunch: false, projectWriteRoots: snapshot.config.projectWriteRoots, artifactRoots: [`${platformId}/runtime/software`], softwareProfiles: { ...oldGateway.softwareProfiles, 'readonly-version': { filesystem: ['none', 'read'], network: ['none'], credentials: ['none'] }, administrator: { filesystem: ['none', 'read', 'system'], network: ['none'], credentials: ['none'], consentPolicy: 'per-call-user-confirmation' } } };
  gateway.platformId = platformId;
  gateway.platform = process.platform === 'win32' ? 'windows' : process.platform === 'darwin' ? 'macos' : process.platform;
  const config = { ...snapshot.config, softwareGatewayConfig: gatewayPath, softwareEnvironment: snapshot.config.softwareEnvironment || `${platformId}/runtime/software/software-environment.json`, peerDispatcherModule: `${platformId}/bridge/manager-providers/peer_dispatcher.py`, peerContentRoot: snapshot.config.peerContentRoot || `${platformId}/runtime/peer-content` };
  const files = ['platform_provider.py', 'peer_dispatcher.py'].map((name) => ({ path: `${platformId}/bridge/manager-providers/${name}`, content: readFileSync(fileURLToPath(new URL(`../../runtime/${name}`, import.meta.url)), 'utf8') }));
  files.push({ path: snapshot.configPath, content: json(config) }, { path: gatewayPath, content: json(portableGateway(root,platformId,gateway,local)) }, { path: `${platformId}/bridge/manager-providers/dispatcher-config.json`, content: json({ runnerConfig: snapshot.configPath }) });
  files.forEach((file) => { if (file.path.endsWith('.json')) assertConfigurationReferences(parseJsonText(file.content)); });
  const planned = plannedFiles(workspaceRoot, files);
  return { schema: 'architecture-manager-plan/v1', kind: 'platform-providers', planId: `providers-${randomUUID()}`, workspaceRoot, generatedAt: now, applyMode: 'confirmation-required', writePerformed: false, target: { platformId, bodies, interpreterAliases }, payload: { files: planned }, steps: planned.map((file) => ({ operation: 'bind-platform-provider', target: file.path, oldSha256: file.beforeSha256, newSha256: file.newSha256 })), recoveredBindings:binding.recovered,verification: ['credential references only; values use Windows Credential Manager', 'no permanent GUI or administrator grant', 'software health and peer dispatch require separate live probes'] };
}
export function applyOnboardingProviders(plan, options) { return applyGeneratedFiles(plan, () => buildOnboardingProvidersPlan({ workspaceRoot: plan.workspaceRoot, platformId: plan.target.platformId, bodies: plan.target.bodies, interpreterAliases: plan.target.interpreterAliases, now: plan.generatedAt }), options); }
export const verifyOnboardingProviders = verifyFiles;
