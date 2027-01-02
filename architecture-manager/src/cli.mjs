import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { scanWorkspace } from './domains/resources/inventory.mjs';
import { diagnoseMultiEnd } from './domains/platforms/multi-end-doctor.mjs';
import { CLIENT_ONBOARDING_PRESETS, buildNewClientOnboardingPlan, applyNewClientOnboardingPlan } from './domains/platforms/client-onboarding.mjs';
import { detectLocalBootstrapState, buildLocalBootstrapPlan, applyLocalBootstrapPlan } from './domains/platforms/workspace-bootstrap-local.mjs';
import { readT3OrchestrationGraph } from './domains/resources/architecture-topology.mjs';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const argv = process.argv.slice(2);
const error = value => JSON.stringify({ schema: 'architecture-manager-error/v1', error: String(value?.message ?? value) });
const flagOf = (args, name, fallback) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};

// Read-only multi-end doctor (no writes; fast metadata checks only).
function doctor(args) {
  const asJson = args.includes('--json');
  const root = path.resolve(flagOf(args, '--root', path.resolve(managerRoot, '..')));
  const report = diagnoseMultiEnd({ workspaceRoot: root });
  if (asJson) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    return;
  }
  const lines = [
    `multi-end doctor · ${report.schema} · fast=${report.fast} · probe=${report.probe.ok ? 'ok' : (report.probe.errorCode || 'failed')}`,
    `platforms ${report.summary.totalPlatforms} · clients ${report.summary.totalClients} · in-sync ${report.summary.inSyncCount} · stale ${report.summary.staleCount} · tamper ${report.summary.tamperCount} · shadow-warn ${report.summary.shadowWarningCount} · unverified ${report.summary.unverifiedCount}`,
    `batchPlan: ready ${report.batchPlan.counts.ready} · autoFixable ${report.batchPlan.counts.autoFixable} · needsApproval ${report.batchPlan.counts.needsApproval} · manualOnly ${report.batchPlan.counts.manualOnly}`
  ];
  for (const row of report.clients) {
    const cells = Object.entries(row.cells).map(([key, value]) => `${key}=${value.state}`).join(' ');
    lines.push(`  ${row.client} (${row.platform}/${row.dispatch}/${row.status}) shell=${row.shellState} :: ${cells}`);
  }
  for (const issue of report.translatedIssues) lines.push(`  ! ${issue.code} [${issue.source || '—'}] ${issue.title}`);
  process.stdout.write(lines.join('\n') + '\n');
}

// Read-only T3 orchestration graph parse for a workspace-relative docs P-table/JSON file.
function t3Graph(args) {
  const asJson = args.includes('--json');
  const root = path.resolve(flagOf(args, '--root', path.resolve(managerRoot, '..')));
  const fileArg = flagOf(args, '--file', '');
  if (!fileArg) throw Error('MISSING_INPUT: --file <workspace-relative path> 必填');
  let relativePath = fileArg;
  if (path.isAbsolute(fileArg)) {
    const rel = path.relative(root, fileArg);
    if (!rel || rel.startsWith('..') || path.isAbsolute(rel)) throw Error('T3_GRAPH_PATH_ESCAPE: 只接受工作区内相对路径');
    relativePath = rel.replaceAll('\\', '/');
  }
  const graph = readT3OrchestrationGraph({ workspaceRoot: root, relativePath });
  if (asJson) {
    process.stdout.write(`${JSON.stringify(graph, null, 2)}\n`);
    return;
  }
  const lines = [
    `t3-graph · ${graph.schema} · ${graph.graphId || '—'} · ${graph.title || '—'} · source ${graph.relativePath || graph.sourceName}`,
    `nodes ${graph.counts.nodes} · edges ${graph.counts.edges} · ready ${graph.counts.ready} · cycles ${graph.counts.cycles} · conflicts ${graph.counts.conflicts} · invalidBindings ${graph.counts.invalidBindings}`,
    `readyNodes: ${graph.readyNodes.join(', ') || 'none'}`,
    `topologicalOrder: ${graph.topologicalOrder.join(' → ') || 'none'}`
  ];
  if (graph.cycleNodes.length) lines.push(`cycleNodes: ${graph.cycleNodes.join(', ')}`);
  for (const conflict of graph.writeConflicts) lines.push(`  conflict ${conflict.from} <-> ${conflict.to}: ${(conflict.scope || []).join(', ')}`);
  for (const invalid of graph.invalidBindings) lines.push(`  invalid-binding ${invalid.nodeId}: ${invalid.reason}`);
  for (const warning of graph.warnings) lines.push(`  ! ${warning}`);
  process.stdout.write(lines.join('\n') + '\n');
}

// N5 (approved U-table 20261113): read-only module registry / override visibility for CLI & AI sessions.
function modules(args) {
  const asJson = args.includes('--json');
  const registry = JSON.parse(fs.readFileSync(path.join(managerRoot, 'src', 'app', 'module-registry.json'), 'utf8'));
  const overrides = JSON.parse(fs.readFileSync(path.join(managerRoot, 'src', 'app', 'module-overrides.json'), 'utf8'));
  const detached = registry.modules.filter(m => m.enabled === false).map(m => m.id);
  const replaced = registry.modules.filter(m => m.replacement != null).map(m => ({ id: m.id, replacement: m.replacement }));
  const matrix = [...new Set(registry.modules.map(m => m.matrixRef))].sort();
  const report = {
    schema: 'architecture-manager-modules/v1',
    generatedAt: registry.generatedAt,
    summary: registry.summary,
    views: registry.views.map(v => ({ id: v.id, label: v.label, group: v.group, panels: v.panels })),
    overrides: overrides.overrides || {},
    detached,
    replaced,
    matrixCoverage: matrix,
    replaceableCount: registry.modules.filter(m => m.replaceable).length
  };
  if (asJson) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    return;
  }
  const lines = [
    `modules: ${report.summary.moduleCount} (domains ${report.summary.domainCount} / panels ${report.summary.panelCount} / views ${report.summary.viewCount}) · channels ${report.summary.channelCount}`,
    `matrix coverage: ${matrix.join(' ')}`,
    `replaceable: ${report.replaceableCount} · detached: ${detached.length ? detached.join(', ') : 'none'} · replaced: ${replaced.length ? replaced.map(r => `${r.id}->${r.replacement}`).join(', ') : 'none'}`,
    `overrides: ${Object.keys(report.overrides).length ? JSON.stringify(report.overrides) : '{}'}`,
    'views:'
  ];
  for (const v of report.views) lines.push(`  ${v.id} [${v.group}] ${v.label} :: ${v.panels.join(', ')}`);
  process.stdout.write(lines.join('\n') + '\n');
}

// Read-only presets for one-click onboarding of delegated skill clients.
function clientPresets(args) {
  const asJson = args.includes('--json');
  const report = { schema: 'architecture-manager-client-presets/v1', presets: CLIENT_ONBOARDING_PRESETS };
  if (asJson) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    return;
  }
  const lines = [`client-presets · ${report.schema}`];
  for (const preset of CLIENT_ONBOARDING_PRESETS) {
    const shadows = preset.shadowPaths.map((item) => `${item.root}:${item.path}`).join(', ') || 'none';
    lines.push(`  ${preset.key} (${preset.displayName || '自定义'}) -> ${preset.target.root}:${preset.target.path || '<待填>'} · shadows: ${shadows}`);
  }
  process.stdout.write(`${lines.join('\n')}\n`);
}

// One-click onboarding: dry-run preview by default; --apply is the only writer.
function onboardClient(args) {
  const asJson = args.includes('--json');
  const root = path.resolve(flagOf(args, '--root', path.resolve(managerRoot, '..')));
  const presetKey = flagOf(args, '--preset', '');
  const preset = presetKey ? CLIENT_ONBOARDING_PRESETS.find((item) => item.key === presetKey) : null;
  if (presetKey && !preset) throw Error(`MISSING_INPUT: 未知预设 ${presetKey}`);
  const id = flagOf(args, '--id', preset?.key === 'custom' ? '' : (preset?.key || ''));
  const platform = flagOf(args, '--platform', '');
  if (!id) throw Error('MISSING_INPUT: --id 或 --preset 必填');
  if (!platform) throw Error('MISSING_INPUT: --platform 必填');
  const displayName = flagOf(args, '--display-name', preset?.displayName || id);
  const targetArg = flagOf(args, '--target', '');
  let targetRoot = preset?.target?.root || 'repo';
  let targetPath = preset?.target?.path || '';
  if (targetArg) {
    const index = targetArg.indexOf(':');
    if (index <= 0) throw Error('MISSING_INPUT: --target 需要 root:path 形式');
    targetRoot = targetArg.slice(0, index);
    targetPath = targetArg.slice(index + 1);
  }
  const shadowArgs = [];
  for (let index = 0; index < args.length; index += 1) {
    if (args[index] !== '--shadow') continue;
    const value = args[index + 1];
    if (!value) throw Error('MISSING_INPUT: --shadow 需要 root:path 形式');
    const split = value.indexOf(':');
    if (split <= 0) throw Error('MISSING_INPUT: --shadow 需要 root:path 形式');
    shadowArgs.push({ root: value.slice(0, split), path: value.slice(split + 1) });
    index += 1;
  }
  const shadowPaths = shadowArgs.length ? shadowArgs : (preset?.shadowPaths || []).map((item) => ({ root: item.root, path: item.path }));
  const retireBlockingShadows = args.includes('--retire-shadows');
  const syncExistingShells = args.includes('--sync-existing');
  const homeFlag = flagOf(args, '--home', '');
  if (args.includes('--home') && !homeFlag) throw Error('MISSING_INPUT: --home 需要目录路径');
  const homeDir = homeFlag || undefined;
  const plan = buildNewClientOnboardingPlan({
    workspaceRoot: root,
    clientId: id,
    displayName,
    platform,
    targetRoot,
    targetPath,
    shadowPaths,
    retireBlockingShadows,
    syncExistingShells,
    reloadHint: preset?.reloadHint || undefined,
    ...(homeDir ? { homeDir } : {})
  });
  const apply = args.includes('--apply');
  const result = apply
    ? applyNewClientOnboardingPlan(plan, { confirmed: true, retireBlockingShadows, syncExistingShells, ...(homeDir ? { homeDir } : {}) })
    : plan;
  if (asJson) {
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  } else if (apply) {
    const lines = [
      `onboard-client ${result.ok ? '已接入' : '未完成'} · ${result.clientId} (${result.platform})`,
      `writePerformed=${result.writePerformed} · rolledBack=${result.rolledBack} · backup=${result.backupDir || '—'}`,
      `steps: clientMap=${result.steps.clientMap.ok} descriptor=${result.steps.descriptor.ok} reseal=${result.steps.reseal.ok} validate=${result.steps.validate.ok} clientApply=${result.steps.clientApply.ok}`,
      `activation: ${result.activationCard?.activationStatus || 'unverified'} (verified=${result.activationCard?.verified === true})`
    ];
    if (result.error) lines.push(`error: ${result.error.code || ''} ${result.error.message || ''}`);
    process.stdout.write(`${lines.join('\n')}\n`);
  } else {
    const lines = [
      `onboard-client 预览（未写入任何文件）· ${plan.clientId} (${plan.platform})`,
      `目标：${plan.targetRoot}:${plan.targetPath} · 遮蔽目录 ${plan.shadowPaths.length} 个 · 现有可操作壳 ${plan.impact.existingOperableShells.length} 个`,
      `确认后写入：${plan.filesToWrite.map((item) => `${item.root}:${item.path}`).join(', ')}`,
      `activation.status=${plan.descriptor.activation.status} · 加 --apply 才会执行写入与接入`
    ];
    process.stdout.write(`${lines.join('\n')}\n`);
  }
  if (apply && !result.ok) process.exitCode = 1;
}

// First-launch local platform bootstrap: read-only detect, dry-run preview by
// default; --apply is the only writer and runs the full 7-step confirmation flow.
function bootstrapDetect(args) {
  const asJson = args.includes('--json');
  const root = path.resolve(flagOf(args, '--root', path.resolve(managerRoot, '..')));
  const homeFlag = flagOf(args, '--home', '');
  if (args.includes('--home') && !homeFlag) throw Error('MISSING_INPUT: --home 需要目录路径');
  const report = detectLocalBootstrapState({
    workspaceRoot: root,
    ...(homeFlag ? { homeDir: homeFlag } : {})
  });
  if (asJson) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    return;
  }
  const detectedClients = report.clients.filter((item) => item.detected).map((item) => item.id);
  const lines = [
    `bootstrap-detect · ${report.schema} · workspaceMode=${report.workspaceMode}`,
    `platforms usable=[${report.usablePlatforms.join(', ')}] missing=[${report.missingPlatforms.join(', ')}] requiresResetMissing=${report.requiresResetMissing}`,
    `python: ${report.python.found ? `${report.python.executable} (${report.python.versionString || '?'}${report.python.preferred ? '' : report.python.supported ? ', 建议 3.10+' : ', 低于最低要求'})` : `未找到 (${report.python.reason || 'unknown'})`}`,
    `客户端（检测到即预选）: ${report.clients.map((item) => `${item.id}${item.detected ? '*' : ''}`).join(', ')}`,
    `已检测到: ${detectedClients.join(', ') || 'none'} · 现有阻塞影子 ${report.blockingShadows.length} 个`,
    `starter-shell: ${report.starter.ok ? `ok (${report.starter.files} files)` : `INVALID (${report.starter.problems.join('; ')})`}`
  ];
  for (const client of report.clients.filter((item) => item.detected)) {
    const evidence = client.evidence.map((entry) => `${entry.kind}:${entry.location}`).join(', ');
    lines.push(`  ${client.id} (${client.displayName}) -> ${client.targetPath} · ${evidence}`);
  }
  process.stdout.write(`${lines.join('\n')}\n`);
}

function bootstrapLocal(args) {
  const asJson = args.includes('--json');
  const root = path.resolve(flagOf(args, '--root', path.resolve(managerRoot, '..')));
  const platformId = flagOf(args, '--platform', 'local');
  const displayName = flagOf(args, '--display-name', 'Local Default');
  const homeFlag = flagOf(args, '--home', '');
  if (args.includes('--home') && !homeFlag) throw Error('MISSING_INPUT: --home 需要目录路径');
  const homeDir = homeFlag || undefined;
  const resetMissingPlatforms = args.includes('--reset-missing');
  const retireBlockingShadows = args.includes('--retire-shadows');
  const detected = detectLocalBootstrapState({ workspaceRoot: root, ...(homeDir ? { homeDir } : {}) });
  if (!detected.starter || detected.starter.ok !== true) {
    const problems = (detected.starter?.problems || []).join('; ') || 'unknown starter-shell problem';
    throw Error(`STARTER_SHELL_DRIFT: ${problems}；请运行 node scripts/generate-starter-shell.mjs 重新生成 starter-shell`);
  }
  const pythonFlag = flagOf(args, '--python', '');
  const pythonExecutable = pythonFlag || (detected.python.found ? detected.python.executable : '');
  if (!pythonExecutable) throw Error(`PYTHON_NOT_FOUND: ${detected.python.reason || '未找到本机 Python，可用 --python 指定'}`);
  let selectedClients;
  const clientsIndex = args.indexOf('--clients');
  if (clientsIndex >= 0) {
    const rawClients = args[clientsIndex + 1];
    if (rawClients === undefined) throw Error('MISSING_INPUT: --clients 需要逗号分隔的客户端 ID 列表');
    selectedClients = rawClients.split(',').map((item) => item.trim()).filter(Boolean);
  } else {
    selectedClients = detected.clients.filter((item) => item.detected).map((item) => item.id);
  }
  const plan = buildLocalBootstrapPlan({
    workspaceRoot: root,
    ...(homeDir ? { homeDir } : {}),
    platformId,
    displayName,
    pythonExecutable,
    selectedClients,
    resetMissingPlatforms,
    retireBlockingShadows
  });
  const apply = args.includes('--apply');
  const result = apply
    ? applyLocalBootstrapPlan(plan, {
      confirmed: true,
      ...(homeDir ? { homeDir } : {}),
      resetMissingPlatforms,
      retireBlockingShadows
    })
    : plan;
  if (asJson) {
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  } else if (apply) {
    const lines = [
      `bootstrap-local ${result.ok ? '已初始化' : '未完成'} · 平台 ${result.platformId} · 客户端 ${result.clientsClaimed.join(', ')}`,
      `writePerformed=${result.writePerformed} · rolledBack=${result.rolledBack} · backup=${result.backupDir || '—'}`,
      `steps: platform=${result.steps.platform.ok} clientMap=${result.steps.clientMap.ok} descriptors=${result.steps.descriptors.ok} reseal=${result.steps.reseal.ok} skills=${result.steps.skills.ok} validate=${result.steps.validate.ok} bridge=${result.steps.bridge.ok} smoke=${result.steps.smoke.ok}`,
      `pendingSiblingShells: ${(result.pendingSiblingShells || []).join(', ') || 'none'}`,
      `smoke select: ${result.smokeSelect?.accepted === true ? `accepted agent=${result.smokeSelect.agent} closure=${result.smokeSelect.closureCount} singleSource=${result.smokeSelect.singleSource}` : 'failed'}`,
      `activation: ${result.activationCards.map((card) => `${card.client}(${card.activationStatus}/verified=${card.verified})`).join(', ') || '—'}`
    ];
    if (result.error) lines.push(`error: ${result.error.code || ''} ${result.error.message || ''}`);
    process.stdout.write(`${lines.join('\n')}\n`);
  } else {
    const lines = [
      `bootstrap-local 预览（未写入任何文件）· 平台 ${plan.platformId} (${plan.displayName}) · 模式 ${plan.workspaceMode}`,
      `Python: ${plan.pythonExecutable}`,
      `客户端: ${plan.selectedClientIds.join(', ') || 'none'} · 清理缺失旧平台登记=${plan.resetMissingPlatforms} · 退役阻塞影子=${plan.retireBlockingShadows}`,
      `将写入: ${plan.filesToWrite.join(', ')}`,
      `将归档旧宿主描述符: ${plan.removeHostFiles.join(', ') || 'none'}`,
      `blockingShadows=${plan.blockingShadows.length}${plan.blockedReason ? ` · blockedReason=${plan.blockedReason}` : ''}`,
      '加 --apply 才会执行写入与初始化'
    ];
    process.stdout.write(`${lines.join('\n')}\n`);
  }
  if (apply && !result.ok) process.exitCode = 1;
}

const COMPONENTS = [
  'bridge/manager-client/cli_client.py',
  'bridge/manager-client/platform_defaults.mjs',
  'bridge/manager-providers/platform_provider.py'
];
const sha = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');

function relayout(args) {
  const flag = (name, fallback) => {
    const i = args.indexOf(name);
    return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
  };
  const root = path.resolve(flag('--root', path.resolve(managerRoot, '..')));
  const dryRun = args.includes('--dry-run');
  const stamp = new Date().toISOString().slice(0, 10);
  const canonical = path.join(managerRoot, 'src', 'runtime');
  const platforms = fs.readdirSync(root, { withFileTypes: true })
    .filter(entry => entry.isDirectory() && fs.existsSync(path.join(root, entry.name, 'bridge')))
    .map(entry => entry.name)
    .filter(id => COMPONENTS.some(rel => fs.existsSync(path.join(root, id, rel))));

  const changes = [];
  const backups = [];
  for (const id of platforms) {
    for (const rel of COMPONENTS) {
      const dst = path.join(root, id, rel);
      const src = path.join(canonical, path.basename(rel));
      if (!fs.existsSync(dst) || !fs.existsSync(src)) continue;
      const want = sha(src);
      const have = sha(dst);
      if (want === have) continue;
      if (!dryRun) {
        const dir = path.join(root, 'inbox', 'backup', id, 'runtime-components', stamp);
        fs.mkdirSync(dir, { recursive: true });
        const backup = path.join(dir, rel.replace(/\//g, '__'));
        fs.copyFileSync(dst, backup);
        backups.push({ dst, backup });
        fs.copyFileSync(src, dst);
      }
      changes.push({ platformId: id, rel, before: have.slice(0, 12), after: want.slice(0, 12) });
    }
  }

  const mismatches = [];
  if (!dryRun) {
    for (const id of platforms) {
      for (const rel of COMPONENTS) {
        const dst = path.join(root, id, rel);
        const src = path.join(canonical, path.basename(rel));
        if (fs.existsSync(dst) && fs.existsSync(src) && sha(dst) !== sha(src)) mismatches.push(`${id}/${rel}`);
      }
    }
    if (mismatches.length) for (const item of backups) fs.copyFileSync(item.backup, item.dst);
  }

  const report = {
    schema: 'architecture-manager-relayout/v1',
    workspaceRoot: root,
    dryRun,
    checkedAt: new Date().toISOString(),
    platforms,
    changes,
    backups: backups.length,
    mismatches,
    ok: mismatches.length === 0
  };
  process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  if (mismatches.length) process.exitCode = 1;
}

if (argv[0] === 'relayout') {
  try { relayout(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 'modules') {
  try { modules(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 'doctor') {
  try { doctor(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 't3-graph') {
  try { t3Graph(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 'client-presets') {
  try { clientPresets(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 'onboard-client') {
  try { onboardClient(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 'bootstrap-detect') {
  try { bootstrapDetect(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else if (argv[0] === 'bootstrap-local') {
  try { bootstrapLocal(argv.slice(1)); }
  catch (failure) { console.error(error(failure)); process.exitCode = 1; }
} else {
  const root = argv[0];
  if (!root) {
    console.error('usage: npm run scan -- <workspace-root> | node src/cli.mjs relayout [--dry-run] [--root <workspace-root>] | node src/cli.mjs modules [--json] | node src/cli.mjs doctor [--root <workspace-root>] [--json] | node src/cli.mjs t3-graph --file <path> [--root <workspace-root>] [--json] | node src/cli.mjs client-presets [--json] | node src/cli.mjs onboard-client --id <id> --platform <p> [--preset <key>] [--target <root:path>] [--shadow <root:path>]... [--home <dir>] [--retire-shadows] [--sync-existing] [--apply] [--root <workspace-root>] [--json] | node src/cli.mjs bootstrap-detect [--root <workspace-root>] [--home <dir>] [--json] | node src/cli.mjs bootstrap-local [--platform <id>] [--display-name <name>] [--clients a,b] [--python <path>] [--home <dir>] [--reset-missing] [--retire-shadows] [--apply] [--root <workspace-root>] [--json]');
    process.exitCode = 2;
  } else {
    try { process.stdout.write(`${JSON.stringify(scanWorkspace(root), null, 2)}\n`); }
    catch (failure) { console.error(error(failure)); process.exitCode = 1; }
  }
}
