// Application-layer wiring for plan kinds. All domain imports required by plan
// apply/verify handlers live here; src/transactions/router.mjs stays a pure dispatcher.
import {applyMachineLocal, verifyMachineLocal} from '../domains/platforms/machine-local.mjs';
import {applyPlatformResourceDefault, verifyPlatformResourceDefault} from '../domains/platforms/resource-defaults.mjs';
import {applyGlobalUpdate, verifyGlobalUpdate, applyGlobalUpdateRestore} from '../domains/platforms/global-update.mjs';
import {applyAutomaticSoftware, verifyAutomaticSoftware} from '../domains/intake/automatic-software.mjs';
import {applyGatewayMigration, verifyGatewayMigration} from '../domains/software/gateway-migration.mjs';
import {applyNativeClient, verifyNativeClient} from '../domains/platforms/native-client.mjs';
import {applyExistingSoftwareBinding, verifyExistingSoftwareBinding} from '../domains/intake/software-binding.mjs';
import {applyNativeCredential, verifyNativeCredential, applyNativeCredentialProvider, verifyNativeCredentialProvider} from '../domains/software/credentials.mjs';
import {applyPlatformBody, verifyPlatformBody} from '../domains/intake/platform-body.mjs';
import {applySoftwareCommand, verifySoftwareCommand} from '../domains/software/actions.mjs';
import {applyIntakePublication, verifyIntakePublication, revertIntakePublication, assertIntakeRevertPlan, verifyIntakeRevert} from '../domains/intake/publication.mjs';
import {validateRegistry} from '../domains/resources/registry.mjs';
import {buildRegistryPlan} from '../domains/resources/catalog.mjs';
import {buildDefectBookEditPlan} from '../domains/audit/defects.mjs';
import {applyGitTransaction, verifyGitTransaction} from '../domains/git/git-executor.mjs';
import {applyRelease, verifyRelease} from '../domains/intake/releases.mjs';
import {applySoftwareLaunch, verifySoftwareLaunch} from '../domains/software/software-launch.mjs';
import {applyPlatformScaffold, verifyPlatformScaffold} from '../domains/onboarding/onboarding.mjs';
import {applyOnboardingConfig, verifyOnboardingConfig} from '../domains/onboarding/onboarding-config.mjs';
import {applyAnchorAlignment, applyAnchorMaterialisation, verifyAnchorAlignment, verifyAnchorMaterialisation} from '../domains/certification/anchor-plans.mjs';
import {applyOnboardingRuntime, verifyOnboardingRuntime, applyOnboardingBackend, verifyOnboardingBackend} from '../domains/onboarding/onboarding-runtime.mjs';
import {applyOnboardingClient, verifyOnboardingClient} from '../domains/onboarding/onboarding-client.mjs';
import {applyOnboardingProviders, verifyOnboardingProviders} from '../domains/onboarding/onboarding-providers.mjs';
import {applyOnboardingAttestation, verifyOnboardingAttestation} from '../domains/onboarding/onboarding-attestation.mjs';
import {applyOnboardingGovernance, verifyOnboardingGovernance} from '../domains/onboarding/onboarding-governance.mjs';
import {applyOnboardingFinalize, verifyOnboardingFinalize} from '../domains/onboarding/onboarding-finalize.mjs';
import {applyAutomaticOnboarding, verifyAutomaticOnboarding} from '../domains/onboarding/onboarding-auto.mjs';
import {inspectPlatformDirectory} from '../domains/resources/inventory.mjs';
import {assertPublishedVersion} from '../domains/plans/plans.mjs';
import {applySoftwareImport, verifySoftwareImport} from '../domains/software/software-intake.mjs';
import {applySoftwareRecipe, verifySoftwareRecipe} from '../domains/software/software-publish.mjs';
import {revertSoftwareTransaction, verifySoftwareRevert} from '../domains/software/software-recovery.mjs';
import {buildIntegrationPlan} from '../domains/platforms/integration.mjs';
import {existsSync, mkdirSync, readFileSync, statSync} from 'node:fs';
import {resolve} from 'node:path';
import {parseJson} from '../core/json.mjs';
import {defaultAuditRoot, localViewPath, safeRelative, targetPath} from '../core/paths.mjs';
import {sha256} from '../core/hash.mjs';
import {atomicWrite, makeId, output, requirePlan, saveCheckpoint, writeAudit} from '../transactions/kernel.mjs';
import {restoreOwnedFiles} from '../transactions/recovery.mjs';
import {applyIntegration} from '../transactions/integration.mjs';
import {registerPlanHandlers} from '../transactions/router.mjs';

function contextOf(options) {
  return {
    plan: options.plan,
    confirmed: options.confirmed === undefined ? false : options.confirmed,
    afterText: options.afterText === undefined ? null : options.afterText,
    credentialValue: options.credentialValue === undefined ? null : options.credentialValue,
    actor: options.actor === undefined ? 'local-user' : options.actor,
    auditRoot: options.auditRoot === undefined ? defaultAuditRoot() : options.auditRoot,
    now: options.now === undefined ? new Date().toISOString() : options.now,
    failAfterCheckpoint: options.failAfterCheckpoint === undefined ? false : options.failAfterCheckpoint,
    onProgress: options.onProgress === undefined ? () => {} : options.onProgress
  };
}

function standardApply(handler) {
  return (options) => {
    const context = contextOf(options);
    requirePlan(context.plan);
    return handler(context);
  };
}

function standardVerify(handler, requirePlanFirst = true) {
  return (input) => {
    const plan = input.plan;
    if (requirePlanFirst) requirePlan(plan);
    return handler(plan);
  };
}

function applyPlatformView(plan, context) {
  const platformId = plan.target?.platformId;
  const desired = plan.target?.desiredEnabled;
  if (typeof platformId !== 'string' || typeof desired !== 'boolean') throw new Error('INVALID_PLATFORM_STATE');
  const inspected = inspectPlatformDirectory(plan.workspaceRoot, platformId, plan.target.directoryRelative || platformId);
  if (desired && !inspected.validForView) throw new Error('PLATFORM_MARKERS_MISSING');
  const target = localViewPath(plan.workspaceRoot);
  const existed=existsSync(target);
  const before = existed ? readFileSync(target, 'utf8') : JSON.stringify({ schema: 'architecture-manager-view/v1', workspaceRoot: resolve(plan.workspaceRoot), enabled: {} }, null, 2);
  let state;
  try { state = parseJson(before); } catch { throw new Error('LOCAL_VIEW_CORRUPT'); }
  state.enabled = state.enabled && typeof state.enabled === 'object' ? state.enabled : {};
  const current = state.enabled[platformId] !== false;
  const id = makeId(plan, context.now);
  if (current === desired) return output(writeAudit({ ...context, transactionId: id, plan, action: 'platform-view', status: 'already-applied', target: `platform:${platformId}` }));
  if (current !== plan.target.currentEnabled) throw new Error('EXTERNAL_CHANGE_DETECTED');
  state.enabled[platformId] = desired;
  const after = `${JSON.stringify(state, null, 2)}\n`;
  const saved = saveCheckpoint(context.auditRoot, id, before);
  if (context.failAfterCheckpoint) throw Object.assign(new Error('SIMULATED_INTERRUPT'), { checkpointPath: saved.path });
  try {
    mkdirSync(resolve(target, '..'), { recursive: true });
    atomicWrite(target, after, id);
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'platform-view', status: 'applied', target: `platform:${platformId}`, oldSha256: sha256(before), newSha256: sha256(after), checkpointSha256: saved.sha256, checkpointPath: saved.path, writePerformed: true });
    return output(event, saved.path);
  } catch (error) {
    const recovered=restoreOwnedFiles([{target,before:existed?before:null,afterSha256:sha256(after)}],id);
    const audit=writeAudit({...context,transactionId:id,plan,action:plan.kind,status:recovered.ok?'recovered-after-failure':'failed-external-change',target,checkpointPath:saved.path,error:recovered.ok?error.message:'RECOVERY_EXTERNAL_CHANGE'});
    throw Object.assign(new Error(recovered.ok?error.message:'RECOVERY_EXTERNAL_CHANGE'),{audit,checkpointPath:saved.path,recovery:recovered});
  }
}

function applyRegistry(plan, afterText, context) {
  if (typeof afterText !== 'string') throw new Error('REGISTRY_PAYLOAD_REQUIRED');
  const relativeTarget = safeRelative(plan.target?.path);
  if (!(relativeTarget === 'agent/registry.json' || relativeTarget === 'tool/registry.json')) throw new Error('TRANSACTION_TARGET_NOT_ALLOWED');
  const target = targetPath(plan.workspaceRoot, relativeTarget);
  if (!existsSync(target) || !statSync(target).isFile()) throw new Error('TRANSACTION_TARGET_NOT_FOUND');
  const before = readFileSync(target, 'utf8');
  const expectedOld = plan.steps?.[0]?.oldSha256;
  const expectedNew = plan.steps?.[0]?.newSha256;
  const id = makeId(plan, context.now);
  if (sha256(before) === expectedNew) return output(writeAudit({ ...context, transactionId: id, plan, action: 'registry-edit', status: 'already-applied', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew }));
  if (sha256(before) !== expectedOld) throw Object.assign(new Error('EXTERNAL_CHANGE_DETECTED'), { audit: writeAudit({ ...context, transactionId: id, plan, action: 'registry-edit', status: 'blocked-external-change', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, error: 'EXTERNAL_CHANGE_DETECTED' }) });
  if (sha256(afterText) !== expectedNew) throw new Error('PLAN_PAYLOAD_MISMATCH');
  const validated = buildRegistryPlan({ workspaceRoot: plan.workspaceRoot, kind: plan.target.catalogKind, action: plan.target.action, id: plan.target.id, entry: plan.target.entry, baselineSha256: expectedOld });
  if (validated.steps[0].newSha256 !== expectedNew) throw new Error('PLAN_PAYLOAD_MISMATCH');
  parseJson(afterText);
  const saved = saveCheckpoint(context.auditRoot, id, before);
  if (context.failAfterCheckpoint) throw Object.assign(new Error('SIMULATED_INTERRUPT'), { checkpointPath: saved.path });
  try {
    atomicWrite(target, afterText, id);
    const actual = sha256(readFileSync(target, 'utf8'));
    if (actual !== expectedNew) throw new Error('VERIFY_FAILED');
    return output(writeAudit({ ...context, transactionId: id, plan, action: 'registry-edit', status: 'applied', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, checkpointSha256: saved.sha256, checkpointPath: saved.path, writePerformed: true }), saved.path);
  } catch (error) {
    const recovered=restoreOwnedFiles([{target,before,afterSha256:expectedNew}],id);
    const audit=writeAudit({...context,transactionId:id,plan,action:plan.kind,status:recovered.ok?'recovered-after-failure':'failed-external-change',target:relativeTarget,checkpointPath:saved.path,error:recovered.ok?error.message:'RECOVERY_EXTERNAL_CHANGE'});
    throw Object.assign(new Error(recovered.ok?error.message:'RECOVERY_EXTERNAL_CHANGE'),{audit,checkpointPath:saved.path,recovery:recovered});
  }
}

function applyDocument(plan, afterText, context) {
  if (typeof afterText !== 'string') throw new Error('DOCUMENT_PAYLOAD_REQUIRED');
  const relativeTarget = safeRelative(plan.target?.path);
  const target = targetPath(plan.workspaceRoot, relativeTarget);
  if (!existsSync(target) || !statSync(target).isFile()) throw new Error('TRANSACTION_TARGET_NOT_FOUND');
  const step = plan.steps?.[0];
  const expectedOld = step?.oldSha256;
  const expectedNew = step?.newSha256;
  const before = readFileSync(target, 'utf8');
  const currentSha = sha256(before);
  const id = makeId(plan, context.now);
  if (currentSha === expectedNew) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'document-edit', status: 'already-applied', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew });
    return output(event);
  }
  if (currentSha !== expectedOld) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'document-edit', status: 'blocked-external-change', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, error: 'EXTERNAL_CHANGE_DETECTED' });
    throw Object.assign(new Error('EXTERNAL_CHANGE_DETECTED'), { audit: event });
  }
  if (sha256(afterText) !== expectedNew) throw new Error('PLAN_PAYLOAD_MISMATCH');
  const saved = saveCheckpoint(context.auditRoot, id, before);
  if (context.failAfterCheckpoint) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'document-edit', status: 'interrupted-before-write', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, checkpointSha256: saved.sha256, checkpointPath: saved.path, error: 'SIMULATED_INTERRUPT' });
    throw Object.assign(new Error('SIMULATED_INTERRUPT'), { audit: event, checkpointPath: saved.path });
  }
  try {
    atomicWrite(target, afterText, id);
    const actual = sha256(readFileSync(target, 'utf8'));
    if (actual !== expectedNew) throw new Error('VERIFY_FAILED');
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'document-edit', status: 'applied', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, checkpointSha256: saved.sha256, checkpointPath: saved.path, writePerformed: true });
    return output(event, saved.path);
  } catch (error) {
    const recovered=restoreOwnedFiles([{target,before,afterSha256:expectedNew}],id);
    if(!recovered.ok) {writeAudit({...context,transactionId:id,plan,action:plan.kind,status:'failed-external-change',target:relativeTarget,checkpointPath:saved.path,error:'RECOVERY_EXTERNAL_CHANGE'});throw Object.assign(new Error('RECOVERY_EXTERNAL_CHANGE'),{checkpointPath:saved.path,recovery:recovered});}
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'document-edit', status: 'recovered-after-failure', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, checkpointSha256: saved.sha256, checkpointPath: saved.path, error: String(error?.message ?? error) });
    throw Object.assign(new Error(String(error?.message ?? error)), { audit: event, checkpointPath: saved.path });
  }
}

function applyDefectBook(plan, afterText, context) {
  const relativeTarget = safeRelative(plan.target?.path);
  if (relativeTarget !== 'versions/缺陷状态簿.json') throw new Error('TRANSACTION_TARGET_NOT_ALLOWED');
  const target = targetPath(plan.workspaceRoot, relativeTarget);
  if (!existsSync(target) || !statSync(target).isFile()) throw new Error('TRANSACTION_TARGET_NOT_FOUND');
  const before = readFileSync(target, 'utf8');
  const expectedOld = plan.steps?.[0]?.oldSha256;
  const expectedNew = plan.steps?.[0]?.newSha256;
  const id = makeId(plan, context.now);
  if (sha256(before) === expectedNew) return output(writeAudit({ ...context, transactionId: id, plan, action: 'defect-book-edit', status: 'already-applied', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew }));
  if (sha256(before) !== expectedOld) throw Object.assign(new Error('EXTERNAL_CHANGE_DETECTED'), { audit: writeAudit({ ...context, transactionId: id, plan, action: 'defect-book-edit', status: 'blocked-external-change', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, error: 'EXTERNAL_CHANGE_DETECTED' }) });
  if (sha256(afterText) !== expectedNew) throw new Error('PLAN_PAYLOAD_MISMATCH');
  const validated = buildDefectBookEditPlan({ workspaceRoot: plan.workspaceRoot, operation: plan.target.operation, rowId: plan.target.rowId, newStatus: plan.target.newStatus, row: plan.target.row ?? null, note: plan.target.note ?? null, baselineSha256: sha256(before) });
  if (validated.steps[0].newSha256 !== expectedNew) throw new Error('PLAN_PAYLOAD_MISMATCH');
  parseJson(afterText);
  const saved = saveCheckpoint(context.auditRoot, id, before);
  if (context.failAfterCheckpoint) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'defect-book-edit', status: 'interrupted-before-write', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, checkpointSha256: saved.sha256, checkpointPath: saved.path, error: 'SIMULATED_INTERRUPT' });
    throw Object.assign(new Error('SIMULATED_INTERRUPT'), { audit: event, checkpointPath: saved.path });
  }
  try {
    atomicWrite(target, afterText, id);
    const actual = sha256(readFileSync(target, 'utf8'));
    if (actual !== expectedNew) throw new Error('VERIFY_FAILED');
    return output(writeAudit({ ...context, transactionId: id, plan, action: 'defect-book-edit', status: 'applied', target: relativeTarget, oldSha256: expectedOld, newSha256: expectedNew, checkpointSha256: saved.sha256, checkpointPath: saved.path, writePerformed: true }), saved.path);
  } catch (error) {
    const recovered=restoreOwnedFiles([{target,before,afterSha256:expectedNew}],id);
    const audit=writeAudit({...context,transactionId:id,plan,action:plan.kind,status:recovered.ok?'recovered-after-failure':'failed-external-change',target:relativeTarget,checkpointPath:saved.path,error:recovered.ok?error.message:'RECOVERY_EXTERNAL_CHANGE'});
    throw Object.assign(new Error(recovered.ok?error.message:'RECOVERY_EXTERNAL_CHANGE'),{audit,checkpointPath:saved.path,recovery:recovered});
  }
}

function applyPointer(plan, context) {
  const targetRelative = `${plan.target?.repository}/${plan.target?.resourceId}/current.json`;
  const target = targetPath(plan.workspaceRoot, targetRelative);
  if (!existsSync(target) || !statSync(target).isFile()) throw new Error('TRANSACTION_TARGET_NOT_FOUND');
  const step = plan.steps?.[0];
  if (!step?.oldSha256) throw new Error('POINTER_BASELINE_REQUIRED');
  const before = readFileSync(target, 'utf8');
  const parsed = parseJson(before);
  const currentVersion = parsed?.version;
  const expectedOld = plan.target?.currentVersion;
  const expectedNew = plan.target?.targetVersion;
  assertPublishedVersion(plan.workspaceRoot, plan.target?.repository, plan.target?.resourceId, expectedNew);
  const id = makeId(plan, context.now);
  if (currentVersion === expectedNew) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'resource-pointer', status: 'already-applied', target: targetRelative, oldSha256: step.oldSha256 });
    return output(event);
  }
  if (currentVersion !== expectedOld || sha256(before) !== step.oldSha256) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'resource-pointer', status: 'blocked-external-change', target: targetRelative, oldSha256: step.oldSha256, error: 'EXTERNAL_CHANGE_DETECTED' });
    throw Object.assign(new Error('EXTERNAL_CHANGE_DETECTED'), { audit: event });
  }
  const next = { ...parsed, version: expectedNew };
  const after = `${JSON.stringify(next, null, 2)}\n`;
  const saved = saveCheckpoint(context.auditRoot, id, before);
  if (context.failAfterCheckpoint) {
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'resource-pointer', status: 'interrupted-before-write', target: targetRelative, oldSha256: step.oldSha256, newSha256: sha256(after), checkpointSha256: saved.sha256, checkpointPath: saved.path, error: 'SIMULATED_INTERRUPT' });
    throw Object.assign(new Error('SIMULATED_INTERRUPT'), { audit: event, checkpointPath: saved.path });
  }
  try {
    atomicWrite(target, after, id);
    const actual = parseJson(readFileSync(target, 'utf8'));
    if (actual.version !== expectedNew) throw new Error('VERIFY_FAILED');
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'resource-pointer', status: 'applied', target: targetRelative, oldSha256: step.oldSha256, newSha256: sha256(after), checkpointSha256: saved.sha256, checkpointPath: saved.path, writePerformed: true });
    return output(event, saved.path);
  } catch (error) {
    const recovered=restoreOwnedFiles([{target,before,afterSha256:typeof expectedNew==='string' && /^[0-9a-f]{64}$/.test(expectedNew)?expectedNew:sha256(after)}],id);
    if(!recovered.ok) {writeAudit({...context,transactionId:id,plan,action:plan.kind,status:'failed-external-change',target:targetRelative,checkpointPath:saved.path,error:'RECOVERY_EXTERNAL_CHANGE'});throw Object.assign(new Error('RECOVERY_EXTERNAL_CHANGE'),{checkpointPath:saved.path,recovery:recovered});}
    const event = writeAudit({ ...context, transactionId: id, plan, action: 'resource-pointer', status: 'recovered-after-failure', target: targetRelative, oldSha256: step.oldSha256, newSha256: sha256(after), checkpointSha256: saved.sha256, checkpointPath: saved.path, error: String(error?.message ?? error) });
    throw Object.assign(new Error(String(error?.message ?? error)), { audit: event, checkpointPath: saved.path });
  }
}

const apply = {
  'platform-global-update': (options) => applyGlobalUpdate(options.plan, {actor: options.actor??'local-user', auditRoot: options.auditRoot??defaultAuditRoot(), onProgress: options.onProgress??(()=>{})}),
  'platform-global-update-restore': (options) => applyGlobalUpdateRestore(options.plan, {actor: options.actor??'local-user', auditRoot: options.auditRoot??defaultAuditRoot()}),
  'automatic-software-intake': standardApply(({plan, actor, auditRoot, onProgress}) => applyAutomaticSoftware(plan, {actor, auditRoot, onProgress})),
  'platform-resource-default': standardApply(({plan, actor, auditRoot, now, failAfterCheckpoint}) => applyPlatformResourceDefault(plan, {actor, auditRoot, now, failAfterCheckpoint})),
  'platform-native-client': standardApply(({plan, actor, auditRoot}) => applyNativeClient(plan, {actor, auditRoot})),
  'software-binding-migration': standardApply(({plan, actor, auditRoot, now}) => applyGatewayMigration(plan, {actor, auditRoot, now})),
  'software-binding': standardApply(({plan, actor, auditRoot, now}) => applyExistingSoftwareBinding(plan, {actor, auditRoot, now})),
  'mcp-credential': standardApply(({plan, credentialValue, actor, auditRoot}) => applyNativeCredential(plan, {value: credentialValue, actor, auditRoot})),
  'mcp-credential-provider': standardApply(({plan, actor, auditRoot}) => applyNativeCredentialProvider(plan, {actor, auditRoot})),
  'platform-body': standardApply(({plan, actor, auditRoot, onProgress}) => applyPlatformBody(plan, {actor, auditRoot, onProgress})),
  'software-command': standardApply(({plan, actor, auditRoot}) => applySoftwareCommand(plan, {actor, auditRoot})),
  'body-import': standardApply(({plan, actor, auditRoot, now, onProgress}) => applyIntakePublication(plan, {actor, auditRoot, now, onProgress})),
  'body-import-revert': standardApply(({plan, actor, auditRoot, now}) => revertIntakePublication(assertIntakeRevertPlan(plan), {actor, auditRoot, now})),
  'document-edit': standardApply(({plan, afterText, actor, auditRoot, now, failAfterCheckpoint}) => applyDocument(plan, afterText, {actor, auditRoot, now, failAfterCheckpoint})),
  'defect-book-edit': standardApply(({plan, afterText, actor, auditRoot, now, failAfterCheckpoint}) => applyDefectBook(plan, afterText || plan.payload?.afterText, {actor, auditRoot, now, failAfterCheckpoint})),
  'git-*': standardApply(({plan, actor, auditRoot, now}) => applyGitTransaction({plan, actor, auditRoot, now})),
  'release-publish': standardApply(({plan, actor, auditRoot, now, failAfterCheckpoint}) => applyRelease(plan, {actor, auditRoot, now, failAfterCheckpoint})),
  'software-launch': standardApply(({plan, actor, auditRoot, now}) => applySoftwareLaunch({plan}, {actor, auditRoot, now})),
  'platform-scaffold': standardApply(({plan, actor, auditRoot, now}) => applyPlatformScaffold(plan, {actor, auditRoot, now})),
  'platform-machine-local': standardApply(({plan, actor, auditRoot, now, confirmed}) => applyMachineLocal(plan, {actor, auditRoot, now, confirmed})),
  'platform-configuration': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingConfig(plan, {actor, auditRoot, now})),
  'platform-runtime': standardApply(({plan, actor, auditRoot, now, onProgress}) => applyOnboardingRuntime(plan, {actor, auditRoot, now, onProgress})),
  'platform-backend': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingBackend(plan, {actor, auditRoot, now})),
  'platform-client': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingClient(plan, {actor, auditRoot, now})),
  'platform-providers': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingProviders(plan, {actor, auditRoot, now})),
  'platform-attestation': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingAttestation(plan, {actor, auditRoot, now})),
  'platform-governance': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingGovernance(plan, {actor, auditRoot, now})),
  'platform-finalize': standardApply(({plan, actor, auditRoot, now}) => applyOnboardingFinalize(plan, {actor, auditRoot, now})),
  'platform-onboarding': standardApply(({plan, actor, auditRoot, now, onProgress}) => applyAutomaticOnboarding(plan, {actor, auditRoot, now, onProgress})),
  'resource-pointer': standardApply(({plan, actor, auditRoot, now, failAfterCheckpoint}) => applyPointer(plan, {actor, auditRoot, now, failAfterCheckpoint})),
  'platform-view': standardApply(({plan, actor, auditRoot, now, failAfterCheckpoint}) => applyPlatformView(plan, {actor, auditRoot, now, failAfterCheckpoint})),
  'registry-edit': standardApply(({plan, afterText, actor, auditRoot, now, failAfterCheckpoint}) => applyRegistry(plan, afterText || plan.payload?.afterText, {actor, auditRoot, now, failAfterCheckpoint})),
  'integration-config': standardApply(({plan, afterText, actor, auditRoot, now, failAfterCheckpoint}) => applyIntegration(plan, afterText || plan.payload?.afterText, {actor, auditRoot, now, failAfterCheckpoint}, {buildIntegrationPlan})),
  'integration-registry': standardApply(({plan, afterText, actor, auditRoot, now, failAfterCheckpoint}) => applyIntegration(plan, afterText || plan.payload?.afterText, {actor, auditRoot, now, failAfterCheckpoint}, {buildIntegrationPlan})),
  'software-import': standardApply(({plan, actor, auditRoot, now, failAfterCheckpoint, onProgress}) => applySoftwareImport({plan}, {actor, auditRoot, now, failAfterCheckpoint, onProgress})),
  'software-recipe-publish': standardApply(({plan, actor, auditRoot, now, failAfterCheckpoint, onProgress}) => applySoftwareRecipe({plan}, {actor, auditRoot, now, failAfterCheckpoint, onProgress})),
  'software-revert': standardApply(({plan, actor, auditRoot, now}) => revertSoftwareTransaction({plan, actor, auditRoot, now})),
  'anchor-generation': standardApply(({plan, actor, auditRoot, now}) => applyAnchorMaterialisation(plan, {actor, auditRoot, now})),
  'platform-anchor-alignment': standardApply(({plan, actor, auditRoot, now}) => applyAnchorAlignment(plan, {actor, auditRoot, now}))
};

const verify = {
  'platform-global-update': standardVerify((plan) => verifyGlobalUpdate(plan), false),
  'platform-global-update-restore': standardVerify((plan) => ({ok: plan.payload.files.every((file) => (existsSync(targetPath(plan.workspaceRoot, file.path)) ? sha256(readFileSync(targetPath(plan.workspaceRoot, file.path))) : null) === (file.before === null ? null : sha256(file.before))), writePerformed: false}), false),
  'mcp-credential': standardVerify((plan) => verifyNativeCredential(plan), false),
  'mcp-credential-provider': standardVerify((plan) => verifyNativeCredentialProvider(plan), false),
  'software-command': standardVerify((plan) => verifySoftwareCommand(plan), false),
  'platform-body': standardVerify((plan) => verifyPlatformBody(plan), false),
  'body-import': standardVerify((plan) => verifyIntakePublication({plan})),
  'body-import-revert': standardVerify((plan) => verifyIntakeRevert(plan)),
  'platform-scaffold': standardVerify((plan) => verifyPlatformScaffold(plan)),
  'platform-machine-local': standardVerify((plan) => verifyMachineLocal(plan)),
  'platform-configuration': standardVerify((plan) => verifyOnboardingConfig(plan)),
  'platform-runtime': standardVerify((plan) => verifyOnboardingRuntime(plan)),
  'platform-backend': standardVerify((plan) => verifyOnboardingBackend(plan)),
  'platform-client': standardVerify((plan) => verifyOnboardingClient(plan)),
  'platform-native-client': standardVerify((plan) => verifyNativeClient(plan)),
  'platform-providers': standardVerify((plan) => verifyOnboardingProviders(plan)),
  'software-binding-migration': standardVerify((plan) => verifyGatewayMigration(plan)),
  'software-binding': standardVerify((plan) => verifyExistingSoftwareBinding(plan)),
  'platform-attestation': standardVerify((plan) => verifyOnboardingAttestation(plan)),
  'platform-governance': standardVerify((plan) => verifyOnboardingGovernance(plan)),
  'platform-finalize': standardVerify((plan) => verifyOnboardingFinalize(plan)),
  'platform-onboarding': standardVerify((plan) => verifyAutomaticOnboarding(plan)),
  'git-*': standardVerify((plan) => verifyGitTransaction({plan})),
  'release-publish': standardVerify((plan) => verifyRelease({plan})),
  'software-launch': standardVerify((plan) => verifySoftwareLaunch(plan)),
  'software-import': standardVerify((plan) => verifySoftwareImport({plan})),
  'software-recipe-publish': standardVerify((plan) => verifySoftwareRecipe({plan})),
  'software-revert': standardVerify((plan) => verifySoftwareRevert({plan})),
  'anchor-generation': standardVerify((plan) => verifyAnchorMaterialisation(plan)),
  'platform-anchor-alignment': standardVerify((plan) => verifyAnchorAlignment(plan)),
  'document-edit': standardVerify((plan) => {
    const target = targetPath(plan.workspaceRoot, plan.target.path);
    const content = readFileSync(target, 'utf8');
    const actual = sha256(content);
    return { schema: 'architecture-manager-verification/v1', ok: actual === plan.steps[0].newSha256, target: plan.target.path, actualSha256: actual, expectedSha256: plan.steps[0].newSha256, writePerformed: false };
  }),
  'defect-book-edit': standardVerify((plan) => {
    const target = targetPath(plan.workspaceRoot, plan.target.path);
    const actual = sha256(readFileSync(target, 'utf8'));
    return { schema: 'architecture-manager-verification/v1', ok: actual === plan.steps[0].newSha256, target: plan.target.path, actualSha256: actual, expectedSha256: plan.steps[0].newSha256, writePerformed: false };
  }),
  'resource-pointer': standardVerify((plan) => {
    const targetRelative = `${plan.target.repository}/${plan.target.resourceId}/current.json`;
    const target = targetPath(plan.workspaceRoot, targetRelative);
    const current = parseJson(readFileSync(target, 'utf8'));
    let valid=true;try {assertPublishedVersion(plan.workspaceRoot,plan.target.repository,plan.target.resourceId,plan.target.targetVersion);} catch {valid=false;}
    return { schema: 'architecture-manager-verification/v1', ok: valid && current.version === plan.target.targetVersion, target: targetRelative, actualVersion: current.version, expectedVersion: plan.target.targetVersion, writePerformed: false };
  }),
  'platform-resource-default': standardVerify((plan) => verifyPlatformResourceDefault(plan)),
  'automatic-software-intake': standardVerify((plan) => verifyAutomaticSoftware(plan)),
  'platform-view': standardVerify((plan) => {
    const path = localViewPath(plan.workspaceRoot);
    const state = existsSync(path) ? parseJson(readFileSync(path, 'utf8')) : { enabled: {} };
    const actual = state.enabled?.[plan.target.platformId] !== false;
    return { schema: 'architecture-manager-verification/v1', ok: actual === plan.target.desiredEnabled, target: `platform:${plan.target.platformId}`, actualEnabled: actual, expectedEnabled: plan.target.desiredEnabled, writePerformed: false };
  }),
  'registry-edit': standardVerify((plan) => {
    const target = targetPath(plan.workspaceRoot, plan.target.path);
    const actual = sha256(readFileSync(target, 'utf8'));
    const companionStep = plan.steps?.[1];
    const companionSha = companionStep ? sha256(readFileSync(targetPath(plan.workspaceRoot, companionStep.target), 'utf8')) : null;
    let valid=true;try {validateRegistry(plan.workspaceRoot,plan.target.path.split('/')[0],readFileSync(target,'utf8'),{validateReleases:plan.target.action==='add'||plan.target.action==='enable',onlyIds:new Set([plan.target.id])});} catch {valid=false;}
    return { schema: 'architecture-manager-verification/v1', ok: valid && actual === plan.steps[0].newSha256 && (!companionStep || companionSha === companionStep.newSha256), target: plan.target.path, actualSha256: actual, expectedSha256: plan.steps[0].newSha256, companionSha256: companionSha, writePerformed: false };
  }),
  'integration-config': standardVerify((plan) => {
    const target = targetPath(plan.workspaceRoot, plan.target.path);
    const actual = sha256(readFileSync(target, 'utf8'));
    let valid=true;
    if(plan.kind==='integration-config')valid=plan.steps.every((step)=>existsSync(targetPath(plan.workspaceRoot,step.target)) && sha256(readFileSync(targetPath(plan.workspaceRoot,step.target)))===step.newSha256);
    if(plan.kind==='integration-registry') try {validateRegistry(plan.workspaceRoot,plan.target.kind,readFileSync(target,'utf8'));} catch {valid=false;}
    return { schema: 'architecture-manager-verification/v1', ok: valid && actual === plan.steps[0].newSha256, target: plan.target.path, actualSha256: actual, expectedSha256: plan.steps[0].newSha256, writePerformed: false };
  }),
  'integration-registry': standardVerify((plan) => {
    const target = targetPath(plan.workspaceRoot, plan.target.path);
    const actual = sha256(readFileSync(target, 'utf8'));
    let valid=true;
    if(plan.kind==='integration-config')valid=plan.steps.every((step)=>existsSync(targetPath(plan.workspaceRoot,step.target)) && sha256(readFileSync(targetPath(plan.workspaceRoot,step.target)))===step.newSha256);
    if(plan.kind==='integration-registry') try {validateRegistry(plan.workspaceRoot,plan.target.kind,readFileSync(target,'utf8'));} catch {valid=false;}
    return { schema: 'architecture-manager-verification/v1', ok: valid && actual === plan.steps[0].newSha256, target: plan.target.path, actualSha256: actual, expectedSha256: plan.steps[0].newSha256, writePerformed: false };
  })
};

registerPlanHandlers({apply, verify});
