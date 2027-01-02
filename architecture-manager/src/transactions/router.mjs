// Pure plan dispatcher. This module deliberately imports no domain, app, electron or
// renderer module: plan-kind wiring is registered by src/app/plan-handlers.mjs from the
// application layer. Calling applyPlan/verifyPlanTarget before registration fails closed.
import {auditPlanOperation} from './operation-audit.mjs';
import {requirePlan} from './kernel.mjs';

const exactApply = new Map();
const prefixApply = new Map();
const exactVerify = new Map();
const prefixVerify = new Map();

function coded(code) {
  return Object.assign(new Error(code), {code});
}

function keyOf(kind) {
  return kind.endsWith('*') ? kind.slice(0, -1) : kind;
}

export function registerPlanHandler(kind, handlers = {}) {
  if (typeof kind !== 'string' || !kind) throw coded('TRANSACTION_HANDLER_REGISTRATION_INVALID');
  const prefix = kind.endsWith('*');
  const key = keyOf(kind);
  for (const phase of ['apply', 'verify']) {
    if (handlers[phase] === undefined) continue;
    if (typeof handlers[phase] !== 'function') throw coded('TRANSACTION_HANDLER_REGISTRATION_INVALID');
    const table = phase === 'apply' ? (prefix ? prefixApply : exactApply) : (prefix ? prefixVerify : exactVerify);
    table.set(key, handlers[phase]);
  }
}

export function registerPlanHandlers({apply = {}, verify = {}} = {}) {
  for (const [kind, handler] of Object.entries(apply)) registerPlanHandler(kind, {apply: handler});
  for (const [kind, handler] of Object.entries(verify)) registerPlanHandler(kind, {verify: handler});
}

function lookup(exact, prefix, kind) {
  const key = typeof kind === 'string' ? kind : '';
  if (exact.has(key)) return exact.get(key);
  for (const [prefixKey, handler] of prefix) if (key.startsWith(prefixKey)) return handler;
  return null;
}

export function applyPlan(options) {
  if (exactApply.size === 0 && prefixApply.size === 0) throw coded('TRANSACTION_HANDLER_MISSING');
  return auditPlanOperation(options, () => {
    const plan = options?.plan;
    const handler = lookup(exactApply, prefixApply, plan?.kind);
    if (!handler) {
      requirePlan(plan);
      throw coded('TRANSACTION_KIND_UNSUPPORTED');
    }
    return handler(options);
  });
}

export function verifyPlanTarget(input) {
  if (exactVerify.size === 0 && prefixVerify.size === 0) throw coded('TRANSACTION_HANDLER_MISSING');
  const plan = input?.plan;
  const handler = lookup(exactVerify, prefixVerify, plan?.kind);
  if (!handler) {
    requirePlan(plan);
    throw coded('TRANSACTION_KIND_UNSUPPORTED');
  }
  return handler(input);
}
