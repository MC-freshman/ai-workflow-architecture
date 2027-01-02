import presetsData from './client-presets.json' with { type: 'json' };
import { fail } from './path-safety.mjs';

export const ENTRY_NAMES = Object.freeze([...presetsData.entries]);
export const ENTRY_ARTIFACTS = Object.freeze(ENTRY_NAMES.map((name) => `${name}/SKILL.md`));

function freezeShadows(shadows) {
  return Object.freeze((Array.isArray(shadows) ? shadows : []).map((item) => Object.freeze({ root: item.root, path: item.path })));
}

export const CLIENT_PROFILES = Object.freeze(presetsData.clients.map((item) => Object.freeze({
  id: item.id,
  displayName: item.displayName,
  targetPath: item.targetPath,
  shadows: freezeShadows(item.shadows),
  reloadHint: item.reloadHint,
  homeMarkers: Object.freeze([...(item.homeMarkers || [])]),
  pathCommands: Object.freeze([...(item.pathCommands || [])]),
  workspaceMarkers: Object.freeze([...(item.workspaceMarkers || [])])
})));

export const CLIENT_PROFILE_BY_ID = new Map(CLIENT_PROFILES.map((item) => [item.id, item]));

function onboardingPresetFor(profile) {
  return Object.freeze({
    key: profile.id,
    displayName: profile.displayName,
    target: Object.freeze({ root: 'repo', path: profile.targetPath }),
    shadowPaths: freezeShadows(profile.shadows),
    reloadHint: profile.reloadHint
  });
}

export const CLIENT_ONBOARDING_PRESETS = Object.freeze([
  ...presetsData.onboardingOrder.map((key) => {
    const profile = CLIENT_PROFILE_BY_ID.get(key);
    if (!profile) throw fail('CLIENT_PRESET_INVALID', key);
    return onboardingPresetFor(profile);
  }),
  Object.freeze({
    key: presetsData.custom.key,
    displayName: presetsData.custom.displayName,
    target: Object.freeze({ root: 'repo', path: presetsData.custom.targetPath }),
    shadowPaths: freezeShadows(presetsData.custom.shadows),
    reloadHint: presetsData.custom.reloadHint
  })
]);

export function buildDelegatedDescriptor({
  clientId, displayName, platform, platformId, targetRoot = 'repo', targetPath, shadows = [], reloadHint, rollbackSlot
}) {
  const platformRef = platform ?? platformId;
  // Existing non-starter onboarding keeps the legacy inbox vault unless the caller
  // overrides it; starter-mode bootstrap passes an explicit .sunmao rollbackSlot.
  const resolvedRollbackSlot = rollbackSlot && typeof rollbackSlot === 'object'
    && typeof rollbackSlot.root === 'string' && typeof rollbackSlot.path === 'string'
    ? { root: rollbackSlot.root, path: rollbackSlot.path }
    : { root: 'repo', path: `inbox/backup/harness-shell-vault/${clientId}` };
  const preflight = [{ id: 'frontmatter', rule: '统一补齐 YAML frontmatter', blocking: false }];
  const retirePaths = shadows.filter((item) => item.root === 'user-home');
  if (retirePaths.length) {
    preflight.push({
      id: 'retire-shadows',
      rule: '先消除用户级遮蔽，再开新会话验证',
      blocking: true,
      paths: retirePaths.map((item) => ({ root: item.root, path: item.path }))
    });
  }
  const hint = typeof reloadHint === 'string' && reloadHint.trim()
    ? reloadHint.trim()
    : `新开 ${displayName} 会话并确认命中${targetRoot === 'repo' ? '工作区' : '用户目录'} ${targetPath}`;
  return {
    shellId: clientId,
    client: clientId,
    platform: platformRef,
    dispatch: 'delegated',
    targets: [{ root: targetRoot, path: targetPath, role: 'primary' }],
    projection: { forms: ['skill'], artifacts: [...ENTRY_ARTIFACTS] },
    writeSet: ENTRY_ARTIFACTS.map((name) => ({ root: targetRoot, path: `${targetPath}/${name}` })),
    preflight,
    shadowPaths: shadows.map((item) => ({ root: item.root, path: item.path })),
    rollbackSlot: resolvedRollbackSlot,
    reload: { kind: 'new-session', hint },
    activation: {
      signal: `新会话由 /wf、/wfa 或 /wfat 产生 ${platformRef}/runtime/runs 证据且 objective 带 [client:${clientId}]`,
      status: 'unverified'
    }
  };
}
