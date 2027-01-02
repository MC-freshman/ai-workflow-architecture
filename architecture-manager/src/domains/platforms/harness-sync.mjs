import { execFile, spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { isAbsolute, resolve } from 'node:path';
import { loadClientMap } from '../../core/client-map.mjs';
import { targetPath } from '../../core/paths.mjs';

const adapterId = 'harness-adapters';
const hash = /^[0-9a-f]{64}$/;
const object = value => value && typeof value === 'object' && !Array.isArray(value);
const validHash = value => typeof value === 'string' && hash.test(value);
const invalid = () => { throw Error('INVALID_REQUEST'); };

function operableShells(clientMap) {
  return clientMap.clients
    .filter((row) => row.status === 'active' && (row.dispatch === 'runnable' || row.dispatch === 'delegated'))
    .map((row) => row.client);
}

function launch(workspaceRoot, tool, args) {
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) invalid();
  const cwd = resolve(workspaceRoot);
  const script = targetPath(cwd, tool === adapterId ? 'tool/harness-adapters/projector.py' : 'tool/environment-bridge/bridge.py');
  return { argv: ['-B', script, ...args], options: { cwd, windowsHide: true, shell: false, encoding: 'utf8',
    env: { ...process.env, AI_ROOT: cwd, PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1' },
    maxBuffer: 4 * 1024 * 1024 } };
}

function parse(stdout, exitCode, validation) {
  let out;
  try { out = JSON.parse(stdout); } catch { throw Error('HARNESS_RESPONSE_INVALID'); }
  if (validation && [0, 1].includes(exitCode) && out?.ok === (exitCode === 0)) return out;
  if (!validation && out?.schema === 'ai-bridge-result/v1' && object(out.machine)
      && typeof out.ok === 'boolean' && out.ok === (exitCode === 0)) return out;
  const error = out?.error || {};
  throw Error(error.code ? error.code + (error.message ? ': ' + error.message : '') : 'HARNESS_RESPONSE_INVALID');
}

function call(root, args, { validation = false, preview = null } = {}) {
  const { argv, options } = launch(root, validation ? adapterId : 'bridge', args);
  return new Promise((accept, reject) => {
    // Never terminate a cutover part way through a filesystem transaction.
    const child = execFile('python', argv, { ...options, timeout: args[0] === 'upgrade-apply' ? 0 : 45000 },
      (error, stdout) => {
        try {
          if (error && typeof error.code !== 'number') throw error;
          accept(parse(stdout, error?.code || 0, validation));
        } catch (failure) { reject(failure); }
      });
    child.stdin.on('error', error => { if (error.code !== 'EPIPE') reject(error); });
    child.stdin.end(preview || '');
  });
}

function requirePlan(envelope, shellId) {
  const plan = envelope.machine;
  // A refused local edit is still displayable. Applying it needs the original
  // plan and separate explicit approval, checked by the projector.
  const conflict = !envelope.ok && plan.ok === false && plan.error?.code === 'VERSION_CONFLICT' &&
    plan.from?.status === 'local-tamper' && plan.riskFlags?.overwriteTamper === true;
  if (!envelope.ok && !conflict) throw Error(plan.error?.code || 'HARNESS_PREVIEW_FAILED');
  if (envelope.command !== 'upgrade-check' || plan.shellId !== shellId || plan.verb !== 'upgrade-apply'
      || !validHash(plan.to?.sourceSha256) || !validHash(plan.to?.rendererSha256) ||
      !Array.isArray(plan.diff) || !Array.isArray(plan.writeSet)) throw Error('HARNESS_PREVIEW_INVALID');
  // Integrity axes: rendererSha256 stays the core renderer for compatibility;
  // descriptorSha256 pins only this shell's host descriptor.
  for (const field of ['coreRendererSha256', 'descriptorSha256', 'packageSha256']) {
    if (plan[field] !== undefined && !validHash(plan[field])) throw Error('HARNESS_PREVIEW_INVALID');
  }
  if (plan.coreRendererSha256 !== undefined && plan.coreRendererSha256 !== plan.to.rendererSha256) {
    throw Error('HARNESS_PREVIEW_INVALID');
  }
  return plan;
}

// Compatibility with the synchronous onboarding planner. No shell bytes enter its write set.
export function onboardingHarnessPlan(workspaceRoot, shellId) {
  if (typeof shellId !== 'string' || !shellId) return null;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) return null;
  const shells = operableShells(loadClientMap(workspaceRoot));
  if (!shells.includes(shellId)) return null;
  const { argv, options } = launch(workspaceRoot, 'bridge', ['upgrade-check', '--shell', shellId]);
  const child = spawnSync('python', argv, { ...options, timeout: 45000 });
  if (child.error) throw child.error;
  return requirePlan(parse(child.stdout, child.status, false), shellId);
}

export async function readHarnessSync(input) {
  if (!object(input) || typeof input.workspaceRoot !== 'string' || !isAbsolute(input.workspaceRoot)) invalid();
  const { workspaceRoot } = input;
  const clientMap = loadClientMap(workspaceRoot);
  const shells = operableShells(clientMap);
  const response = await call(workspaceRoot, ['validate'], { validation: true });
  const { descriptors, receipts, ...validation } = response;
  const expectedDescriptorKeys = [...shells, 'architecture-manager'].sort().join(',');
  const axisValid = (value) => value === undefined || validHash(value);
  if (!validHash(validation.sourceSha256) || !validHash(validation.rendererSha256) ||
      !axisValid(validation.coreRendererSha256) || !axisValid(validation.packageSha256) ||
      (validation.coreRendererSha256 !== undefined
        && validation.coreRendererSha256 !== validation.rendererSha256) ||
      !Array.isArray(validation.rows) || !Array.isArray(validation.shadows) ||
      !object(descriptors) || !object(receipts) || Object.keys(receipts).length !== shells.length ||
      Object.keys(receipts).some((id) => !shells.includes(id)) ||
      Object.keys(descriptors).sort().join(',') !== expectedDescriptorKeys ||
      descriptors['architecture-manager']?.dispatch !== 'control-only' ||
      validation.rows.filter(r => r.shellId === 'architecture-manager' && r.role === 'control-only').length !== 1) {
    throw Error('VERSION_CONFLICT: harness validation does not match client-map');
  }
  const plans = {};
  for (const shellId of shells) {
    const desc = descriptors[shellId];
    const rows = validation.rows.filter(row => row.shellId === shellId);
    const mapping = clientMap.clients.find((row) => row.client === shellId);
    if (desc?.shellId !== shellId || desc?.client !== shellId ||
        desc?.platform !== mapping.platform || desc?.dispatch !== mapping.dispatch ||
        !desc.targets?.length || rows.length !== desc.targets.length ||
        desc.targets.some(target => !rows.some(row => row.role === target.role &&
          row.root === target.root && row.path === target.path))) {
      throw Error('VERSION_CONFLICT: harness descriptor does not match client-map: ' + shellId);
    }
    const receipt = receipts[shellId];
    if (receipt !== null && (receipt?.shellId !== shellId || Object.keys(receipt).length !== 6 ||
      !validHash(receipt.sourceSha256) || !validHash(receipt.rendererSha256) ||
      typeof receipt.installedAt !== 'string' || typeof receipt.rollbackAvailable !== 'boolean' ||
      !Array.isArray(receipt.appliedTargets))) throw Error('VERSION_CONFLICT: invalid receipt: ' + shellId);
    plans[shellId] = null;
    if (rows.every(row => row.present && row.status === 'in-sync')) continue;
    const plan = requirePlan(await call(workspaceRoot, ['upgrade-check', '--shell', shellId]), shellId);
    if (plan.to.sourceSha256 !== validation.sourceSha256 || plan.to.rendererSha256 !== validation.rendererSha256 ||
        plan.from?.status === 'in-sync') throw Error('HARNESS_PREVIEW_CHANGED');
    plans[shellId] = plan;
  }
  return { checkedAt: new Date().toISOString(), adapterId, clientMap, validation, descriptors, receipts, plans };
}

// The second IPC argument is the original displayed preview. It is copied only to stdin, never to argv.
export async function applyHarnessSync(input, displayedPreview = null) {
  if (!object(input) || !['apply', 'rollback'].includes(input.action)) invalid();
  const { workspaceRoot, shellId, action, sourceSha256, rendererSha256 } = input;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) invalid();
  if (typeof shellId !== 'string' || !shellId) invalid();
  const allowed = ['workspaceRoot', 'action', 'shellId'];
  if (action === 'apply') allowed.push('sourceSha256', 'rendererSha256', 'overwriteTamper', 'retireShadows');
  if (Object.keys(input).some(k => !allowed.includes(k))) invalid();
  let preview = null;
  if (action === 'rollback') {
    if (displayedPreview !== null) invalid();
  } else {
    if (!validHash(sourceSha256) || !validHash(rendererSha256) ||
        ['overwriteTamper', 'retireShadows'].some(k => k in input && typeof input[k] !== 'boolean') ||
        !object(displayedPreview) || displayedPreview.shellId !== shellId ||
        displayedPreview.to?.sourceSha256 !== sourceSha256 ||
        displayedPreview.to?.rendererSha256 !== rendererSha256) invalid();
    preview = JSON.stringify(displayedPreview);
    if (Buffer.byteLength(preview) > 4 * 1024 * 1024) invalid();
  }
  const clientMap = loadClientMap(workspaceRoot);
  if (!operableShells(clientMap).includes(shellId)) invalid();
  const args = ['upgrade-apply', '--shell', shellId];
  if (action === 'rollback') args.push('--rollback');
  else {
    args.push('--source', sourceSha256, '--renderer', rendererSha256);
    if (input.overwriteTamper === true) args.push('--overwrite-tamper');
    if (input.retireShadows === true) args.push('--retire-shadows');
  }
  const result = await call(workspaceRoot, args, { preview });
  if (result.command !== 'upgrade-apply') throw Error('HARNESS_RESPONSE_INVALID');
  return result;
}
