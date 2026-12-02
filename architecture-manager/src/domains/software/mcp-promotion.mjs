// V5 promotion evidence gate. A candidate may not become current unless export coverage,
// a real read-only jail lint, a real r3 probe and a verified rollback point all exist.
const REQUIRED_JAILS = ['/shared/tool', '/shared/agent', '/shared/software'];

export function evaluateMcpPromotion({candidate = {}, liveLint = {}, r3 = {}, rollback = {}} = {}) {
  const blockers = [];
  const dimensions = {exports: 'PASS', liveLint: 'PASS', r3: 'PASS', rollback: 'PASS'};

  if (!candidate.version || candidate.manifestVersion !== candidate.version || candidate.hashSumsVerified !== true) {
    blockers.push('CANDIDATE_HASH_DRIFT');
  }
  const staticExports = candidate.staticExports || {};
  const candidateExports = candidate.candidateExports || {};
  const exclusions = Array.isArray(candidate.intentionalExclusions) ? candidate.intentionalExclusions : [];
  const justified = new Map(exclusions
    .filter((entry) => typeof entry.reason === 'string' && entry.reason.trim().length >= 12 && entry.owner)
    .map((entry) => [entry.module + '#' + entry.export, entry]));
  for (const [module, names] of Object.entries(staticExports)) {
    if (!Array.isArray(names)) continue;
    for (const name of names) {
      if ((candidateExports[module] || []).includes(name)) continue;
      if (justified.has(module + '#' + name)) continue;
      blockers.push('EXPORT_COVERAGE_GAP');
      dimensions.exports = 'FAIL';
    }
  }
  for (const entry of exclusions) {
    if (!justified.has(entry.module + '#' + entry.export)) {
      blockers.push('INTENTIONAL_EXCLUSION_UNJUSTIFIED');
      dimensions.exports = 'FAIL';
    }
  }

  const mounts = Array.isArray(liveLint.jailMounts) ? liveLint.jailMounts : [];
  const completeScope = REQUIRED_JAILS.every((path) => mounts.some((mount) => mount.path === path && mount.readOnly === true));
  if (!completeScope) {
    blockers.push('LIVE_JAIL_SCOPE_INCOMPLETE');
    dimensions.liveLint = 'BLOCKED';
  }
  if (liveLint.exitCode !== 0 || liveLint.errorCount !== 0) {
    blockers.push('LIVE_LINT_FAILED');
    dimensions.liveLint = 'BLOCKED';
  }

  const servers = Array.isArray(r3.serverVersions) ? r3.serverVersions : [];
  if (r3.ok !== true || !Number.isInteger(r3.requests) || r3.requests < 1 || servers.length < 2) {
    blockers.push('R3_PROBE_UNPROVEN');
    dimensions.r3 = 'BLOCKED';
  }

  const previous = rollback.previousCurrent;
  if (!previous || typeof previous !== 'object' || Object.keys(previous).length === 0) {
    blockers.push('ROLLBACK_POINT_MISSING');
    dimensions.rollback = 'BLOCKED';
  }
  if (rollback.switchVerified !== true || rollback.restoreVerified !== true) {
    blockers.push('ROLLBACK_UNPROVEN');
    dimensions.rollback = 'BLOCKED';
  }

  return {ok: blockers.length === 0, blockers: [...new Set(blockers)], dimensions};
}
