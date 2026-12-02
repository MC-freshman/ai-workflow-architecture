import { test } from 'node:test';
import assert from 'node:assert/strict';

async function loadAudit() {
  try { return await import('../scripts/supply-chain/audit.mjs'); }
  catch { return {}; }
}

const cleanReport = {
  metadata: { vulnerabilities: { info: 0, low: 0, moderate: 0, high: 0, critical: 0, total: 0 } },
  vulnerabilities: {}
};
const response = (report, status = 0) => ({ status, stdout: JSON.stringify(report), stderr: '' });

test('mirror 404 falls back to the official audit endpoint and records both attempts', async () => {
  const { runProductionAudit } = await loadAudit();
  assert.equal(typeof runProductionAudit, 'function');
  const calls = [];
  const spawn = (command, args) => {
    calls.push(args);
    if (args.at(-1).includes('npmmirror')) {
      return response({ statusCode: 404, uri: 'https://registry.npmmirror.com/-/npm/v1/security/audits/quick' }, 1);
    }
    return response(cleanReport);
  };
  const result = runProductionAudit({
    cwd: 'unused', configuredRegistry: 'https://registry.npmmirror.com/', spawn
  });
  assert.equal(result.ok, true);
  assert.equal(result.endpoint, 'https://registry.npmjs.org/-/npm/v1/security/audits/quick');
  assert.deepEqual(result.attempts.map(attempt => attempt.status), ['http-404', 'ok']);
  assert.equal(calls.length, 2);
});

test('404 from the only allowed endpoint is a distinct non-green result', async () => {
  const { runProductionAudit } = await loadAudit();
  assert.equal(typeof runProductionAudit, 'function');
  const result = runProductionAudit({
    cwd: 'unused',
    configuredRegistry: 'https://registry.npmjs.org/',
    spawn: () => response({ statusCode: 404, uri: 'https://registry.npmjs.org/-/npm/v1/security/audits/quick' }, 1)
  });
  assert.equal(result.ok, false);
  assert.equal(result.error, 'AUDIT_HTTP_404');
  assert.equal(result.attempts[0].status, 'http-404');
});

test('timeout is a distinct non-green result', async () => {
  const { runProductionAudit } = await loadAudit();
  assert.equal(typeof runProductionAudit, 'function');
  const result = runProductionAudit({
    cwd: 'unused',
    configuredRegistry: 'https://registry.npmjs.org/',
    spawn: () => ({ status: null, stdout: '', stderr: '', error: { code: 'ETIMEDOUT' } })
  });
  assert.equal(result.ok, false);
  assert.equal(result.error, 'AUDIT_TIMEOUT');
  assert.equal(result.attempts[0].status, 'timeout');
});

test('network failure is a distinct non-green result', async () => {
  const { runProductionAudit } = await loadAudit();
  assert.equal(typeof runProductionAudit, 'function');
  const result = runProductionAudit({
    cwd: 'unused',
    configuredRegistry: 'https://registry.npmjs.org/',
    spawn: () => ({ status: null, stdout: '', stderr: 'ENOTFOUND', error: { code: 'ENOTFOUND' } })
  });
  assert.equal(result.ok, false);
  assert.equal(result.error, 'AUDIT_NETWORK_ERROR');
  assert.equal(result.attempts[0].status, 'network-error');
});

test('a valid high-severity report blocks without being misclassified as offline', async () => {
  const { runProductionAudit } = await loadAudit();
  assert.equal(typeof runProductionAudit, 'function');
  const report = {
    metadata: { vulnerabilities: { moderate: 0, high: 1, critical: 0, total: 1 } },
    vulnerabilities: { example: {} }
  };
  const result = runProductionAudit({
    cwd: 'unused', configuredRegistry: 'https://registry.npmjs.org/', spawn: () => response(report, 1)
  });
  assert.equal(result.ok, true);
  assert.equal(result.blocking, true);
  assert.equal(result.offline, false);
});

test('a registry outside the allowlist is never contacted', async () => {
  const { runProductionAudit } = await loadAudit();
  assert.equal(typeof runProductionAudit, 'function');
  const calls = [];
  const result = runProductionAudit({
    cwd: 'unused',
    configuredRegistry: 'http://untrusted.example/',
    spawn: (command, args) => { calls.push(args); return response(cleanReport); }
  });
  assert.equal(result.ok, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].at(-1), '--registry=https://registry.npmjs.org/');
});
