import { execFile, spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { isAbsolute, resolve } from 'node:path';
import { targetPath } from '../../core/paths.mjs';

const adapterId = 'harness-adapters';
const mapRel = 'config/client-map.json';
const hash = /^[0-9a-f]{64}$/;
const object = value => value && typeof value === 'object' && !Array.isArray(value);
const validHash = value => typeof value === 'string' && hash.test(value);
const invalid = () => { throw Error('INVALID_REQUEST'); };

function validateClientMap(workspaceRoot) {
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) invalid();
  let raw;
  try {
    raw = readFileSync(resolve(workspaceRoot, mapRel), 'utf8');
  } catch {
    throw Error('CLIENT_MAP_INVALID: config/client-map.json is missing or unreadable');
  }
  let doc;
  try {
    doc = JSON.parse(raw);
  } catch {
    throw Error('CLIENT_MAP_INVALID: config/client-map.json is not valid JSON');
  }
  const fail = (message) => { throw Error(`CLIENT_MAP_INVALID: config/client-map.json: ${message}`); };
  if (!object(doc)) fail('root must be an object');
  if (Object.keys(doc).sort().join(',') !== 'clients,platforms,schema') fail('unknown or missing top-level field');
  if (doc.schema !== 'ai-client-map/v1') fail('schema must be ai-client-map/v1');
  if (!Array.isArray(doc.platforms) || doc.platforms.length === 0) fail('platforms must be a non-empty array');
  if (doc.platforms.some((id) => typeof id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(id))) {
    fail('platforms contains an invalid id');
  }
  if (new Set(doc.platforms).size !== doc.platforms.length) fail('platforms contains a duplicate');
  if (!Array.isArray(doc.clients) || doc.clients.length === 0) fail('clients must be a non-empty array');
  const dispatches = new Set(['runnable', 'delegated', 'cli', 'control-only']);
  const statuses = new Set(['active', 'unverified']);
  const allowed = new Set(['client', 'platform', 'dispatch', 'status', 'displayName']);
  const seen = new Set();
  doc.clients.forEach((row, index) => {
    if (!object(row)) fail(`clients[${index}] must be an object`);
    if (Object.keys(row).some((key) => !allowed.has(key))) fail(`clients[${index}] has unknown field`);
    for (const key of ['client', 'platform', 'dispatch', 'status']) {
      if (typeof row[key] !== 'string' || !row[key]) fail(`clients[${index}].${key} must be a non-empty string`);
    }
    if (row.displayName !== undefined && (typeof row.displayName !== 'string' || !row.displayName)) {
      fail(`clients[${index}].displayName must be a non-empty string`);
    }
    if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(row.client)) fail(`clients[${index}].client has an invalid id`);
    if (seen.has(row.client)) fail(`duplicate client ${row.client}`);
    seen.add(row.client);
    if (!doc.platforms.includes(row.platform)) fail(`client ${row.client} references unknown platform ${row.platform}`);
    if (!dispatches.has(row.dispatch)) fail(`client ${row.client} has invalid dispatch ${row.dispatch}`);
    if (!statuses.has(row.status)) fail(`client ${row.client} has invalid status ${row.status}`);
    if (row.dispatch === 'runnable' && row.platform !== row.client) {
      fail(`runnable client ${row.client} must use platform ${row.client}`);
    }
    if (row.dispatch === 'delegated' && row.platform === row.client) {
      fail(`delegated client ${row.client} must use another platform`);
    }
  });
  return {
    schema: doc.schema,
    platforms: [...doc.platforms],
    clients: doc.clients.map((row) => ({
      client: row.client,
      platform: row.platform,
      dispatch: row.dispatch,
      status: row.status,
      ...(row.displayName !== undefined ? { displayName: row.displayName } : {})
    }))
  };
}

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
  return plan;
}

// Compatibility with the synchronous onboarding planner. No shell bytes enter its write set.
export function onboardingHarnessPlan(workspaceRoot, shellId) {
  if (typeof shellId !== 'string' || !shellId) return null;
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) return null;
  const shells = operableShells(validateClientMap(workspaceRoot));
  if (!shells.includes(shellId)) return null;
  const { argv, options } = launch(workspaceRoot, 'bridge', ['upgrade-check', '--shell', shellId]);
  const child = spawnSync('python', argv, { ...options, timeout: 45000 });
  if (child.error) throw child.error;
  return requirePlan(parse(child.stdout, child.status, false), shellId);
}

export async function readHarnessSync(input) {
  if (!object(input) || typeof input.workspaceRoot !== 'string' || !isAbsolute(input.workspaceRoot)) invalid();
  const { workspaceRoot } = input;
  const clientMap = validateClientMap(workspaceRoot);
  const shells = operableShells(clientMap);
  const response = await call(workspaceRoot, ['validate'], { validation: true });
  const { descriptors, receipts, ...validation } = response;
  const expectedDescriptorKeys = [...shells, 'architecture-manager'].sort().join(',');
  if (!validHash(validation.sourceSha256) || !validHash(validation.rendererSha256) ||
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
  const clientMap = validateClientMap(workspaceRoot);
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
