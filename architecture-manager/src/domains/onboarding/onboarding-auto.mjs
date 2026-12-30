import {providerTemplateStatus} from '../platforms/provider-templates.mjs';
import {discoverOnboardingRuntime} from '../platforms/runtime-discovery.mjs';
import {buildNativeClientPlan,applyNativeClient,nativeClientStatus} from '../platforms/native-client.mjs';
import {gatewayBinding} from '../software/gateway-binding.mjs';
import {parseJson as parseJsonText} from '../../core/json.mjs';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { randomUUID } from 'node:crypto';
import { readOnboardingConfig, buildOnboardingConfigPlan, applyOnboardingConfig } from './onboarding-config.mjs';
import { buildOnboardingBackendPlan, applyOnboardingBackend, buildOnboardingRuntimePlan, applyOnboardingRuntime, runtimeRequirements } from './onboarding-runtime.mjs';
import { buildOnboardingProvidersPlan, applyOnboardingProviders } from './onboarding-providers.mjs';
import { probeOnboardingCapabilities, buildOnboardingAttestationPlan, applyOnboardingAttestation } from './onboarding-attestation.mjs';
import { buildOnboardingClientPlan, applyOnboardingClient,probeOnboardingClient,clientBinding } from './onboarding-client.mjs';
import { buildOnboardingGovernancePlan, applyOnboardingGovernance } from './onboarding-governance.mjs';
import { buildOnboardingFinalizePlan, applyOnboardingFinalize } from './onboarding-finalize.mjs';
import { executeOnboardingChecks, savePendingOnboarding } from './onboarding-state.mjs';
import { locateSeed, applySeed } from './onboarding-seed.mjs';
import { runL1DualCell } from './onboarding-l1.mjs';
import { readAdoptionCompletion } from '../platforms/adoption-completion.mjs';
import {onboardingDeferrals,onboardingResumePreview,assertResumePreview,archiveAutomaticJournal,reconcileAutomaticJournal,inputInvalidations,invalidateRuntimePlan} from '../platforms/onboarding-resume.mjs';
import { targetPath } from '../../core/paths.mjs';
import { sha256 } from '../../core/hash.mjs';
import { atomicWrite, requirePlan } from '../../transactions/kernel.mjs';
import { startOnboardingJob } from '../../core/onboarding-jobs.mjs';

const active = new Set();
const json = (value) => `${JSON.stringify(value, null, 2)}\n`;
const load = (path) => parseJsonText(readFileSync(path, 'utf8'));
function withSeed(plan, seed) { plan.preparation = { ...(plan.preparation || {}), seed }; return plan; }

export async function prepareAutomaticOnboardingPlan(input) {
  // Seed the three shared repositories into an empty workspace before plan
  // generation reads them (runtimeRequirements requires the registries on
  // disk). A non-empty workspace is only assessed, never overwritten
  // (owner rulings 2026-10-13/14). Seed absence keeps the original
  // fail-closed behavior unchanged.
  const seed = applySeed({ workspaceRoot: input.workspaceRoot, seedRoot: locateSeed() });
  if((input.deferred || []).includes('environment'))return withSeed(buildAutomaticOnboardingPlan(input), seed);
  const discovery=await discoverOnboardingRuntime(input);
  if(!discovery.pythonExecutable)throw Error('RUNTIME_COMPATIBLE_PYTHON_REQUIRED');
  if(!discovery.backendFields)throw Error('RUNTIME_COMPATIBLE_BACKEND_REQUIRED');
  const snapshot=readOnboardingConfig(input),ownBackend=snapshot.fields.executionBackend;
  const sameBackend=ownBackend && existsSync(ownBackend) && snapshot.backendFields?.distro===discovery.backendFields.distro && snapshot.backendFields?.guestInterpreter===discovery.backendFields.guestInterpreter;
  const legacyBackend=sameBackend && !ownBackend.endsWith('manager-sealed.json');
  const plan=buildAutomaticOnboardingPlan({...input,fields:{...input.fields,pythonExecutable:discovery.pythonExecutable,...(legacyBackend?{executionBackend:ownBackend}:{})},backendFields:legacyBackend?{}:discovery.backendFields});
  plan.preparation={...discovery,seed};return plan;
}
function preparationInputs(value) {
  if (!value) return null;
  const fields = { ...value.fields };
  delete fields.gitAuthorName; delete fields.gitAuthorEmail;
  const copy={...value,fields};delete copy.deferred;return copy;
}

export function buildAutomaticOnboardingPlan({ workspaceRoot, platformId, fields = {}, backendFields = {}, bodies = {}, interpreterAliases = {}, nativeBodyPath='',confirmed = false, deferred = [], resumeMode = 'strict', nativeVerification = 'auxiliary', now = new Date().toISOString() }) {
  // Owner ruling 2026-10-14: "能跑" is the primary goal; the vendor native
  // receipt is auxiliary validation. Every platform defaults to auxiliary so
  // an unreachable vendor client never holds a workspace in configured-pending
  // — it is recorded honestly in journal.auxiliary instead (D-152 semantics).
  if(!['required','auxiliary'].includes(nativeVerification))throw Error('ONBOARDING_NATIVE_VERIFICATION_INVALID');
  const deferrals=onboardingDeferrals(deferred);
  const snapshot = readOnboardingConfig({ workspaceRoot, platformId });
  const executionBackend = backendFields.distro ? targetPath(workspaceRoot, `${platformId}/bridge/backends/manager-sealed.json`) : fields.executionBackend || snapshot.fields.executionBackend;
  const configuration = buildOnboardingConfigPlan({ workspaceRoot, platformId, fields: { ...fields, executionBackend }, confirmed, now });
  if (!executionBackend && !deferrals.environment) throw new Error('RUNTIME_BACKEND_REQUIRED');
  const inputFields = { ...fields, executionBackend };
  for (const key of ['gitAuthorName', 'gitAuthorEmail']) if (!inputFields[key]) delete inputFields[key];
  const inputs = { fields: inputFields, backendFields, bodies, interpreterAliases,nativeBodyPath, confirmed: configuration.target.userAuthorized, deferred:[...new Set(deferred)].sort(), nativeVerification };
  const requirements = runtimeRequirements(workspaceRoot);
  const recovery=onboardingResumePreview(workspaceRoot,platformId,resumeMode,configuration.target.versions);
  const oldPath=targetPath(workspaceRoot,`${platformId}/runtime/maintenance/manager-onboarding/automatic.json`);
  const inputInvalidatedSteps=resumeMode==='reconcile' && existsSync(oldPath)?inputInvalidations(load(oldPath),inputs,configuration.target.versions):[];
  return { schema: 'architecture-manager-plan/v1', kind: 'platform-onboarding', planId: `automatic-${randomUUID()}`, workspaceRoot, generatedAt: now, applyMode: 'confirmation-required', writePerformed: false, target: { platformId, inputs, inputsSha256: sha256(json(inputs)), creating: configuration.target.creating, versions: configuration.target.versions, recovery, deferrals,inputInvalidatedSteps,providerTemplates:providerTemplateStatus(workspaceRoot,platformId) }, payload: { configuration, requirements }, steps: ['配置与版本', '独立环境与恢复', '软件及 provider', '客户端工具入口与真实回执', '真实能力探针与声明', 'conform 与首次矩阵', '五件治理登记', '配置提交与完成回读'].map((operation) => ({ operation, target: platformId })), verification: ['one confirmed plan; no AI maintenance session', 'deferred items are pending, never passed or complete', 'auxiliary native verification is recorded honestly without gating completion (owner ruling 2026-10-13, D-152 vendor defect)', 'changed baselines require explicit reconciliation and invalidate affected results', 'stop and resume at a persisted safe step', 'no completion before every real check and Git readback', 'system login/UAC/restart pause instead of bypass'] };
}

export async function applyAutomaticOnboarding(plan, options = {}) {
  requirePlan(plan);
  if (plan.kind !== 'platform-onboarding' || sha256(json(plan.target.inputs)) !== plan.target.inputsSha256) throw new Error('PLAN_PAYLOAD_MISMATCH');
  if (JSON.stringify(runtimeRequirements(plan.workspaceRoot)) !== JSON.stringify(plan.payload.requirements)) throw new Error('INTEGRATION_BASELINE_MISMATCH');
  const key = `${plan.workspaceRoot}:${plan.target.platformId}`;
  if (active.has(key)) throw new Error('ONBOARDING_ALREADY_RUNNING');
  const control = startOnboardingJob(plan.workspaceRoot, plan.target.platformId);
  options = { ...options, registerCancel: control.registerCancel };
  active.add(key);
  const { workspaceRoot, target: { platformId, inputs } } = plan;
  const directory = targetPath(workspaceRoot, `${platformId}/runtime/maintenance/manager-onboarding`);
  const journalPath = join(directory, 'automatic.json');
  let journal = existsSync(journalPath) ? load(journalPath) : null;
  const progress = options.onProgress || (() => {});
  const save = () => { mkdirSync(directory, { recursive: true }); atomicWrite(journalPath, json(journal), randomUUID()); };
  let attemptStarted=false;
  try {
    if(journal?.lastAppliedPlanId===plan.planId && ['complete','configured-pending'].includes(journal.status))return {...journal,writePerformed:false};
    if(plan.target.recovery)assertResumePreview(workspaceRoot,platformId,plan.target.recovery,plan.target.versions);
    const history=archiveAutomaticJournal(journalPath);
    attemptStarted=true;
    const reasons=onboardingDeferrals(inputs.deferred || []),pending=[];
    const preparationChanged=journal?.inputs && json(preparationInputs(journal.inputs))!==json(preparationInputs(inputs));
    const samePreparation = journal?.inputs && json(preparationInputs(journal.inputs)) === json(preparationInputs(inputs));
    if (journal && plan.target.recovery?.mode==='reconcile') {
      reconcileAutomaticJournal(journal,plan.target.recovery);
      if(preparationChanged){
        const invalidate=inputInvalidations(journal,inputs,plan.target.versions);
        invalidateRuntimePlan(journal,invalidate);
        journal.steps=journal.steps.filter(item=>!invalidate.includes(item.step));
      }
    }
    if (journal && plan.target.recovery?.mode!=='restart' && (journal.inputsSha256 === plan.target.inputsSha256 || samePreparation || plan.target.recovery?.mode==='reconcile') && journal.status !== 'complete') {
      for (const [path, hash] of Object.entries(journal.finalTargets || {})) if (!existsSync(targetPath(workspaceRoot, path)) || sha256(readFileSync(targetPath(workspaceRoot, path))) !== hash) throw new Error('ONBOARDING_RESUME_DRIFT');
      const configured = readOnboardingConfig({ workspaceRoot, platformId }).config;
      if (journal.steps.some((item) => item.step === 'configuration' && item.status === 'passed') && ['runner', 'contracts', 'scanner'].some((name) => { const configuredPath = configured[name === 'scanner' ? 'scannerRelease' : name]; return !configuredPath || resolve(workspaceRoot, configuredPath) !== resolve(plan.target.versions[name].path); })) throw new Error('ONBOARDING_RESUME_DRIFT');
    } else journal = { schema: 'architecture-manager-auto/v1', planId: plan.planId, platformId, inputsSha256: plan.target.inputsSha256, status: 'running', steps: [], finalTargets: {}, startedAt: new Date().toISOString() };
    if(history)(journal.history ||= []).push(history);
    const templates=providerTemplateStatus(workspaceRoot,platformId);
    if(JSON.stringify(templates)!==JSON.stringify(plan.target.providerTemplates))throw Error('PROVIDER_TEMPLATE_CHANGED');
    if(!templates.current){journal.steps=journal.steps.filter(item=>!['providers','capabilities','client','certification','governance','git'].includes(item.step));journal.providerTemplateUpdate=templates;}
    journal.versions=plan.target.versions;
    journal.steps=journal.steps.filter(item=>!['deferred','pending'].includes(item.status) && !reasons[item.step] && !(item.step==='client' && !item.result?.clientProbe) && !['native','certification','governance','git'].includes(item.step));
    journal.inputsSha256 = plan.target.inputsSha256;
    journal.inputs = inputs;
    if (journal.error) (journal.previousAttempts ||= []).push({ status: journal.status, stoppedAt: journal.stoppedAt, error: journal.error, resumedAt: new Date().toISOString() });
    journal.error = null; journal.stoppedAt = null;
    journal.status = 'running';
    const step = async (name, operation) => {
      control.assertActive();
      if(reasons[name]){pending.push({step:name,reason:reasons[name]});journal.steps.push({step:name,status:'deferred',reason:reasons[name]});save();progress({platformId,phase:name,deferred:true,reason:reasons[name]});return;}
      if (journal.steps.some((item) => item.step === name && item.status === 'passed')) { progress({ platformId, phase: name, reused: true }); return; }
      journal.currentStep = name; save(); progress({ platformId, phase: name, reused: false });
      const result = await operation();
      control.assertActive();
      if (result?.status === 'failed' || result?.status === 'cancelled') throw new Error(`ONBOARDING_STEP_FAILED:${name}`);
      journal.steps.push({ step: name, status: 'passed', result, completedAt: new Date().toISOString() }); save();
    };
    const apply = async (generated, executor) => {
      const result = await executor(generated, { ...options, onProgress: progress });
      for (const file of generated.payload?.files || []) journal.finalTargets[file.path] = file.newSha256;
      if (generated.kind === 'platform-runtime') { const activation = load(join(targetPath(workspaceRoot, generated.target.installRoot), 'activation.json')); for (const file of activation.plan.payload.files) journal.finalTargets[file.path] = file.newSha256; }
      return result;
    };
    await step('configuration', async () => {
      const snapshot = readOnboardingConfig({ workspaceRoot, platformId });
      // Rebuild against current file baselines; original version seals remain fixed by this plan.
      const candidate = buildOnboardingConfigPlan({ workspaceRoot, platformId, fields: { ...inputs.fields, runnerVersion: plan.target.versions.runner.version, contractsVersion: plan.target.versions.contracts.version, scannerVersion: plan.target.versions.scanner.version }, confirmed: inputs.confirmed });
      if (snapshot.exists && JSON.stringify(candidate.target.versions) !== JSON.stringify(plan.target.versions)) throw new Error('INTEGRATION_BASELINE_MISMATCH');
      if (!journal.steps.length && JSON.stringify(candidate.payload) !== JSON.stringify(plan.payload.configuration.payload)) throw new Error('INTEGRATION_BASELINE_MISMATCH');
      return apply(candidate, applyOnboardingConfig);
    });
    await step('backend', async () => inputs.backendFields.distro ? apply(buildOnboardingBackendPlan({ workspaceRoot, platformId, fields: inputs.backendFields }), applyOnboardingBackend) : { status: 'existing-backend' });
    await step('environment', async () => {
      const snapshot = readOnboardingConfig({ workspaceRoot, platformId });
      const manifest = snapshot.config.environmentManifest && existsSync(snapshot.config.environmentManifest) ? load(snapshot.config.environmentManifest) : null;
      const matches = manifest && plan.payload.requirements.requirements.every((requirement) => { const [name, version] = requirement.split('=='); return manifest.packages?.[name] === version; });
      const backup = snapshot.config.scriptEnvironment ? targetPath(workspaceRoot, `inbox/backup/${platformId}/manager-environments/${snapshot.config.scriptEnvironment.split(/[\\/]/).at(-2)}/RESTORE.json`) : null;
      if (matches && backup && existsSync(backup)) return { status: 'existing-environment-to-reverify', backup };
      const runtimeFields = { pythonExecutable: snapshot.fields.pythonExecutable, executionBackend: inputs.fields.executionBackend };
      if (!journal.runtimePlan) { journal.runtimePlan = buildOnboardingRuntimePlan({ workspaceRoot, platformId, fields: runtimeFields }); save(); }
      else {
        const refreshed = buildOnboardingRuntimePlan({ workspaceRoot, platformId, fields: runtimeFields, installationId: journal.runtimePlan.target.installationId });
        if (JSON.stringify(refreshed.target) !== JSON.stringify(journal.runtimePlan.target)) throw new Error('ONBOARDING_RESUME_DRIFT');
        journal.runtimePlan = refreshed; save();
      }
      return apply(journal.runtimePlan, applyOnboardingRuntime);
    });
    await step('providers', () => apply(buildOnboardingProvidersPlan({ workspaceRoot, platformId, bodies: reasons.software?{}:inputs.bodies, interpreterAliases: reasons.software?{}:inputs.interpreterAliases }), applyOnboardingProviders));
    if(reasons.software)pending.push({step:'software',reason:reasons.software});
    await step('client', async () => {
      const installed=await apply(buildOnboardingClientPlan({ workspaceRoot, platformId }), applyOnboardingClient);
      const clientProbe=await probeOnboardingClient({workspaceRoot,platformId},{registerCancel:control.registerCancel,serviceOnly:true});
      if(clientProbe.status!=='passed')throw Error('CLIENT_CONNECTION_FAILED');
      return {...installed,clientProbe:{...clientProbe,evidenceSha256:sha256(readFileSync(clientProbe.evidencePath))}};
    });
    await step('capabilities', async () => {
      const proof = await probeOnboardingCapabilities({ workspaceRoot, platformId }, { onProgress: progress, registerCancel: control.registerCancel });
      if (!['script-environment-isolation-jail', 'prompt-stage-claim', 'administrator-consent-denied'].every((key) => proof.checks[key] === true)) throw new Error('ONBOARDING_CAPABILITY_PROBE_FAILED');
      return apply(buildOnboardingAttestationPlan({ workspaceRoot, platformId, evidencePath: proof.evidencePath }), applyOnboardingAttestation);
    });
    // NP2: L1 "usable" receipt — one workflow + one agent really driven
    // prepare→next→stop through the platform runner (owner ruling 2026-10-13:
    // the real workflow call receipt replaces the vendor native read receipt
    // as the connection criterion). Not deferrable by itself; it defers only
    // with the environment, and it stays on the journal even when the later
    // certification is deferred, so a configured-pending workspace still
    // carries a machine-verifiable usable receipt.
    await step('l1-dual-cell', () => runL1DualCell({ workspaceRoot, platformId, registerCancel: control.registerCancel, onProgress: progress }));
    const nativeAuxiliary = inputs.nativeVerification === 'auxiliary';
    journal.auxiliary = journal.auxiliary || [];
    if(!reasons.client){
      await step('native',async()=>{
        try{return await applyNativeClient(buildNativeClientPlan({workspaceRoot,platformId,bodyPath:inputs.nativeBodyPath}),{...options,registerCancel:control.registerCancel});}
        catch(error){if(error.message==='ONBOARDING_CANCELLED')throw error;return {status:'native-pending',nativeVendorClientVerified:false,reason:error.message};}
      });
      journal.native=nativeClientStatus(workspaceRoot,platformId);
      if(!journal.native.nativeVendorClientVerified){
        const row=journal.steps.find(item=>item.step==='native');
        const reason=row.result?.reason || journal.native.reason || '原生客户端尚未完成三仓真实调用验证';
        if(nativeAuxiliary){
          // Owner ruling 2026-10-13 (D-152 vendor defect): the vendor native
          // verification is auxiliary — recorded honestly, never gating completion.
          row.status='auxiliary';row.reason=reason;
          journal.native={...journal.native,auxiliary:true};
          journal.auxiliary.push({step:'native',reason});
        }else{
          row.status='pending';pending.push({step:'native',reason});
        }
      }
    }else {
      journal.native={nativeVendorClientVerified:false,...(nativeAuxiliary?{auxiliary:true}:{})};
      pending.push({step:'native',reason:'客户端验证暂缓，原生调用尚未验证'});
    }
    await step('certification', async () => {
      const proof=journal.steps.find(item=>item.step==='client')?.result?.clientProbe;
      const clientProbe=async(input,options)=>{
        const binding=clientBinding(workspaceRoot,platformId);
        if(proof && ['platformId','configSha256','versionsSha256','adapterSha256'].every(key=>proof[key]===binding[key]) && proof.evidencePath && existsSync(proof.evidencePath) && sha256(readFileSync(proof.evidencePath))===proof.evidenceSha256)return proof;
        return probeOnboardingClient(input,{...options,serviceOnly:true});
      };
      const result = await executeOnboardingChecks({ workspaceRoot, platformId }, { onProgress: progress,clientProbe });
      if (result.status === 'cancelled') throw new Error('ONBOARDING_CANCELLED');
      if (result.status !== 'verified-awaiting-governance-git') {
        const floor=result.steps?.find(item=>item.step==='conform-and-first-matrix')?.result;
        if(floor?.counts?.conform && !floor.matrixPath && !floor.commandErrors?.length && floor.gaps?.length){
          reasons.certification='能力地板未补齐，完整矩阵未启动';pending.push({step:'certification',reason:reasons.certification,gaps:floor.gaps});
          return {...result,status:'configured-pending',deferred:true};
        }
        throw new Error(`ONBOARDING_CHECK_FAILED:${result.stoppedAt}`);
      }return result;
    });
    for(const row of journal.steps)if(row.step==='certification' && row.result?.deferred)row.status='deferred';
    const gateway=gatewayBinding(workspaceRoot,platformId,readOnboardingConfig({workspaceRoot,platformId}).config).value;
    const registry=load(targetPath(workspaceRoot,'software/registry.json'));
    journal.pendingSoftware=(registry.software || []).filter(row=>row.enabled!==false && !row.id.startsWith('_') && !gateway.bodies?.[row.id]).map(row=>({id:row.id,reason:'本平台尚未绑定软件本体'}));
    journal.pending=pending;
    if(pending.length || journal.pendingSoftware.length)savePendingOnboarding({workspaceRoot,platformId,pending,pendingSoftware:journal.pendingSoftware,steps:journal.steps});
    await step('governance', () => apply(buildOnboardingGovernancePlan({ workspaceRoot, platformId }), applyOnboardingGovernance));
    await step('git', () => applyOnboardingFinalize(buildOnboardingFinalizePlan({ workspaceRoot, platformId, allowPending:pending.length>0 || journal.pendingSoftware.length>0, identity: inputs.fields.gitAuthorName || inputs.fields.gitAuthorEmail ? { name: inputs.fields.gitAuthorName, email: inputs.fields.gitAuthorEmail } : null }), options));
    if(pending.length || journal.pendingSoftware.length)savePendingOnboarding({workspaceRoot,platformId,pending,pendingSoftware:journal.pendingSoftware,steps:journal.steps});
    journal.pending=pending;journal.status = pending.length || journal.pendingSoftware.length ? 'configured-pending':'complete'; journal.completedAt = new Date().toISOString();journal.lastAppliedPlanId=plan.planId;save();
  } catch (error) { if (!attemptStarted)throw error;if (journal) { journal.status = error.message === 'ONBOARDING_CANCELLED' ? 'cancelled' : /RUNTIME_(BACKEND|SEALED_BACKEND|PYTHON)_REQUIRED|CLIENT_ADAPTER_PENDING|GIT_IDENTITY_REQUIRED/.test(error.message) ? 'waiting-user' : 'failed'; journal.error = String(error.message); journal.stoppedAt = journal.currentStep; save(); } else throw error; }
  finally { active.delete(key); control.finish(); }
  return { ...journal, writePerformed: true };
}
export function verifyAutomaticOnboarding(plan) { const path = targetPath(plan.workspaceRoot, `${plan.target.platformId}/runtime/maintenance/manager-onboarding/automatic.json`),journal=existsSync(path)?load(path):null,native=nativeClientStatus(plan.workspaceRoot,plan.target.platformId),l1=(journal?.steps||[]).find(item=>item.step==='l1-dual-cell'&&item.status==='passed')?.result||null;return {ok:Boolean(journal && journal.lastAppliedPlanId===plan.planId && ['complete','configured-pending'].includes(journal.status)),architectureComplete:readAdoptionCompletion({workspaceRoot:plan.workspaceRoot,platformId:plan.target.platformId}).complete,native,l1,pending:journal?.pending || [],auxiliary:journal?.auxiliary || [],writePerformed:false}; }
