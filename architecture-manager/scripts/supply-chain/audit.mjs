import { spawnSync } from 'node:child_process';

export const OFFICIAL_NPM_REGISTRY = 'https://registry.npmjs.org/';
const REGISTRY_ALLOWLIST = new Set([
  OFFICIAL_NPM_REGISTRY,
  'https://registry.npmmirror.com/'
]);

function allowedRegistry(value) {
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) return null;
    const normalized = url.href.endsWith('/') ? url.href : `${url.href}/`;
    return REGISTRY_ALLOWLIST.has(normalized) ? normalized : null;
  } catch {
    return null;
  }
}

function endpointFor(registry) {
  return `${registry}-/npm/v1/security/audits/quick`;
}

function finalError(attempts) {
  if (attempts.length !== 1) return 'AUDIT_ENDPOINT_FAILED';
  const status = attempts[0].status;
  if (status === 'http-404') return 'AUDIT_HTTP_404';
  if (status.startsWith('http-')) return 'AUDIT_HTTP_ERROR';
  if (status === 'timeout') return 'AUDIT_TIMEOUT';
  if (status === 'network-error') return 'AUDIT_NETWORK_ERROR';
  if (status === 'invalid-response') return 'AUDIT_INVALID_RESPONSE';
  return 'AUDIT_COMMAND_FAILED';
}

export function runProductionAudit({ cwd, configuredRegistry, spawn = spawnSync, timeout = 120000 }) {
  const registries = [...new Set([allowedRegistry(configuredRegistry), OFFICIAL_NPM_REGISTRY].filter(Boolean))];
  const attempts = [];
  for (const registry of registries) {
    const endpoint = endpointFor(registry);
    const run = spawn('npm', ['audit', '--omit=dev', '--json', `--registry=${registry}`], {
      cwd, encoding: 'utf8', shell: true, windowsHide: true,
      maxBuffer: 64 * 1024 * 1024, timeout
    });
    let report = null;
    try { report = JSON.parse(run.stdout); } catch { /* classified below */ }
    const attempt = { registry, endpoint, status: 'invalid-response', exitCode: run.status ?? null };
    if (run.error?.code === 'ETIMEDOUT') attempt.status = 'timeout';
    else if (run.error || run.status === null) attempt.status = 'network-error';
    else if (Number.isInteger(report?.statusCode) && report.statusCode >= 400) {
      attempt.status = `http-${report.statusCode}`;
      attempt.httpStatus = report.statusCode;
      if (typeof report.uri === 'string') attempt.endpoint = report.uri;
    } else if (!report || typeof report !== 'object' || !report.metadata?.vulnerabilities) {
      attempt.status = 'invalid-response';
    } else if (![0, 1].includes(run.status)) {
      attempt.status = `exit-${run.status}`;
    } else {
      attempt.status = 'ok';
    }
    attempts.push(attempt);
    if (attempt.status !== 'ok') continue;
    const counts = report.metadata.vulnerabilities;
    return {
      ok: true,
      report,
      counts,
      names: Object.keys(report.vulnerabilities || {}),
      blocking: (counts.high || 0) + (counts.critical || 0) > 0,
      offline: false,
      registry,
      endpoint,
      attempts
    };
  }
  return {
    ok: false,
    report: null,
    counts: null,
    names: [],
    blocking: false,
    offline: attempts.some(attempt => ['timeout', 'network-error'].includes(attempt.status)),
    error: finalError(attempts),
    attempts
  };
}
