import { onboardingHarnessPlan } from '../platforms/harness-sync.mjs';

const entries = ['wf', 'wfa', 'wfat'];

export function entrySkillSlots(platformId) {
  if (typeof platformId !== 'string' || !/^[a-z][a-z0-9-]{1,30}$/.test(platformId)) {
    throw new Error(`ENTRY_SKILL_SLOT_UNKNOWN:${platformId}`);
  }
  return { platformId, kind: 'read-only' };
}

export function renderEntrySkills({ workspaceRoot, platformId }) {
  entrySkillSlots(platformId);
  const plan = onboardingHarnessPlan(workspaceRoot, platformId);
  return { platformId, plan, entries: entries.map(skill => {
    const item = plan?.diff.find(d => d.role === 'artifact' &&
      (d.path === `${skill}/SKILL.md` || d.path.endsWith(`/${skill}/SKILL.md`)));
    return { skill, action: item?.action ?? null, existingSha256: item?.currentSha256 ?? null,
      issues: plan ? [] : ['NO_INSTALL_DESCRIPTOR'] };
  }) };
}

export function collectEntrySkillFiles(input) {
  const { platformId, plan, entries } = renderEntrySkills(input);
  const summary = {
    schema: 'entry-skills-plan/v1', platformId, pluginPackage: null, slotKind: plan ? 'read-only' : 'none',
    derivedSlot: !plan, files: [], exported: [], plan,
    keptIdentical: plan?.diff.filter(d => d.action === 'noop').map(d => d.path) || [],
    keptDivergent: plan?.diff.filter(d => d.action === 'replace').map(d => d.path) || [],
    unplaced: plan ? [] : entries.map(({ skill }) => ({ skill, reason: 'NO_INSTALL_DESCRIPTOR' })),
    issues: entries.flatMap(({ skill, issues }) => issues.map(issue => ({ skill, issue })))
  };
  return { files: [], summary };
}
