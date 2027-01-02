// Single-source governance doc block derivation (Map 103 PE.1a, #114-1 + E114-3).
// Rewrites ONLY content between matching HTML comment markers; never touches AGENTS.md
// or architecture-manager/src/core/platforms.mjs.
//
// usage: node architecture-manager/scripts/derive-docs.mjs --root <workspaceRoot> (--write | --check)
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

export const TARGET_DOCS = [
  'README.md',
  'tool/README.md',
  'agent/README.md',
  'software/README.md',
  'docs/接入工具更新规范.md',
  'docs/环境环-使用与更新手册.md',
];

const MARKER_START_RE = /<!--\s*derive:([a-z0-9-]+):start\s*-->/g;
const MARKER_END_TAG = (kind) => `<!-- derive:${kind}:end -->`;
const MARKER_START_TAG = (kind) => `<!-- derive:${kind}:start -->`;

function readJson(absPath) {
  return JSON.parse(fs.readFileSync(absPath, 'utf8').replace(/^\uFEFF/, ''));
}

function listImmediateDirs(dirAbs) {
  if (!fs.existsSync(dirAbs)) return [];
  return fs.readdirSync(dirAbs, { withFileTypes: true })
    .filter((d) => d.isDirectory())
    .map((d) => d.name);
}

export function computeFacts(root) {
  const toolReg = readJson(path.join(root, 'tool/registry.json'));
  const agentReg = readJson(path.join(root, 'agent/registry.json'));
  const swReg = readJson(path.join(root, 'software/registry.json'));
  const teamReg = readJson(path.join(root, 'tool/team-group/registry.json'));
  const clientMap = readJson(path.join(root, 'config/client-map.json'));
  const pkg = readJson(path.join(root, 'architecture-manager/package.json'));

  const workflows = Array.isArray(toolReg.workflows) ? toolReg.workflows : [];
  const invocableWorkflows = workflows.filter((w) => w && w.enabled === true && w.invocable === true);
  const skills = Array.isArray(toolReg.skills) ? toolReg.skills : [];
  const skillStates = {};
  const registeredSkillDirs = new Set();
  for (const s of skills) {
    const st = s?.state || 'unknown';
    skillStates[st] = (skillStates[st] || 0) + 1;
    if (typeof s?.path === 'string' && s.path) {
      registeredSkillDirs.add(path.posix.basename(s.path.replace(/\\/g, '/').replace(/\/+$/, '')));
    }
  }
  // Immediate subdirectories only (never recurse into the 1,646 market directories).
  const onDiskSkillDirs = listImmediateDirs(path.join(root, 'tool/skills'));
  const unregisteredSkillDirs = onDiskSkillDirs.filter((name) => !registeredSkillDirs.has(name)).length;

  const teams = Array.isArray(teamReg.teams) ? teamReg.teams : [];
  let teamAgentRefs = 0;
  const uniqueTeamAgents = new Set();
  for (const t of teams) {
    const tDir = path.join(root, 'tool', String(t.path || t.id));
    const agentsDir = path.join(tDir, 'agents');
    const peerLockPath = path.join(tDir, 'peer-lock.json');
    let ids = [];
    if (fs.existsSync(agentsDir)) {
      ids = listImmediateDirs(agentsDir);
    } else if (fs.existsSync(peerLockPath)) {
      const pl = readJson(peerLockPath);
      ids = Array.isArray(pl.peers) ? pl.peers.filter((x) => typeof x === 'string') : [];
    }
    teamAgentRefs += ids.length;
    for (const id of ids) uniqueTeamAgents.add(id);
  }

  return {
    tool: {
      workflowsTotal: workflows.length,
      workflowsInvocable: invocableWorkflows.length,
      skillsTotal: skills.length,
      skillStates,
      unregisteredSkillDirs,
      packs: Array.isArray(toolReg.packs) ? toolReg.packs.length : 0,
      contracts: Array.isArray(toolReg.contracts) ? toolReg.contracts.length : 0,
      governance: Array.isArray(toolReg.governance) ? toolReg.governance.length : 0,
      tools: Array.isArray(toolReg.tools) ? toolReg.tools.length : 0,
      invocableWorkflowIds: invocableWorkflows.map((w) => w.id).sort(),
    },
    agents: Array.isArray(agentReg.agents) ? agentReg.agents.length : 0,
    software: Array.isArray(swReg.software) ? swReg.software.length : 0,
    teams: {
      total: teams.length,
      embeddedAgentRefs: teamAgentRefs,
      uniqueEmbeddedAgents: uniqueTeamAgents.size,
    },
    clientMap: {
      platforms: Array.isArray(clientMap.platforms) ? [...clientMap.platforms] : [],
      clients: Array.isArray(clientMap.clients) ? [...clientMap.clients] : [],
    },
    managerVersion: String(pkg.version),
  };
}

export function renderBlock(kind, facts) {
  if (kind === 'registry-summary') {
    const stateDesc = Object.keys(facts.tool.skillStates)
      .sort()
      .map((k) => `${k} ${facts.tool.skillStates[k]}`)
      .join(' + ');
    return [
      '| 管理表 | 机器派生读数（单源：`registry.json` / `client-map.json` / `package.json`） |',
      '| --- | --- |',
      `| \`tool/registry.json\` | 工作流 ${facts.tool.workflowsTotal}（可调用 ${facts.tool.workflowsInvocable}） · 技能 ${facts.tool.skillsTotal}（${stateDesc}；\`tool/skills/\` 未登记一级目录 ${facts.tool.unregisteredSkillDirs}） · 能力包 ${facts.tool.packs} · 契约 ${facts.tool.contracts} · 治理工具 ${facts.tool.governance} · 工具 ${facts.tool.tools} |`,
      `| \`agent/registry.json\` | 独立专家 ${facts.agents} |`,
      `| \`software/registry.json\` | 软件配方 ${facts.software} |`,
      `| \`tool/team-group/registry.json\` | 团队 ${facts.teams.total}（内嵌专家引用 ${facts.teams.embeddedAgentRefs}，按 id 去重 ${facts.teams.uniqueEmbeddedAgents}） |`,
      `| \`config/client-map.json\` | 运行平台 ${facts.clientMap.platforms.length} · 客户端 ${facts.clientMap.clients.length} |`,
      `| \`architecture-manager/package.json\` | 现行管理台为 ${facts.managerVersion} |`,
    ].join('\n');
  }
  if (kind === 'client-matrix') {
    const rows = facts.clientMap.clients.map((c) => {
      const display = c.displayName || c.client;
      return `| \`${c.client}\` | ${display} | \`${c.platform}\` | \`${c.dispatch}\` | \`${c.status}\` |`;
    });
    return [
      '| 客户端 (`client`) | 显示名 | 所属平台 (`platform`) | 派发 (`dispatch`) | 状态 (`status`) |',
      '| --- | --- | --- | --- | --- |',
      ...rows,
    ].join('\n');
  }
  if (kind === 'manager-version') {
    return `现行管理台为 ${facts.managerVersion}`;
  }
  throw new Error(`unknown derive block kind: ${kind}`);
}

function processDocText(text, facts) {
  const eol = text.includes('\r\n') ? '\r\n' : '\n';
  const blocks = [];
  let cursor = 0;
  let out = '';
  let error = null;
  MARKER_START_RE.lastIndex = 0;
  while (true) {
    const m = MARKER_START_RE.exec(text);
    if (!m) {
      out += text.slice(cursor);
      break;
    }
    const kind = m[1];
    const startIdx = m.index;
    const startEnd = startIdx + m[0].length;
    const endTag = MARKER_END_TAG(kind);
    const endIdx = text.indexOf(endTag, startEnd);
    if (endIdx < 0) {
      error = `unclosed derive block ${kind}`;
      break;
    }
    let body;
    try {
      body = renderBlock(kind, facts);
    } catch (e) {
      error = String(e.message || e);
      break;
    }
    const expectedInner = `${eol}${body.replace(/\n/g, eol)}${eol}`;
    const actualInner = text.slice(startEnd, endIdx);
    const match = actualInner === expectedInner;
    blocks.push({ kind, match, actualInner, expectedInner });
    out += text.slice(cursor, startEnd) + expectedInner + endTag;
    cursor = endIdx + endTag.length;
    MARKER_START_RE.lastIndex = cursor;
  }
  return { out, blocks, error };
}

function defaultAtomicWrite(target, content) {
  const dir = path.dirname(target);
  const temp = path.join(dir, `.${path.basename(target)}.derive-${process.pid}-${Date.now()}-${Math.random().toString(16).slice(2)}.tmp`);
  try {
    fs.writeFileSync(temp, content);
    fs.renameSync(temp, target);
  } catch (error) {
    try { fs.rmSync(temp, { force: true }); } catch { /* temp cleanup must not mask the write error */ }
    throw error;
  }
}

export function runDeriveDocs(root, opts = {}) {
  const mode = opts.mode === 'write' ? 'write' : 'check';
  const absRoot = path.resolve(root);
  const writeAtomic = typeof opts.atomicWrite === 'function' ? opts.atomicWrite : defaultAtomicWrite;
  const checks = [];
  const add = (id, ok, detail) => checks.push({ id, ok: !!ok, detail });

  // Hard guard: AGENTS.md must NEVER carry derive markers (owned exclusively by launch-pack exporter).
  const agentsPath = path.join(absRoot, 'AGENTS.md');
  if (fs.existsSync(agentsPath)) {
    const agentsText = fs.readFileSync(agentsPath, 'utf8');
    add('derive:agents-md-clean', !/<!--\s*derive:/.test(agentsText), 'AGENTS.md must not contain derive blocks');
  }

  let facts = null;
  try {
    facts = computeFacts(absRoot);
  } catch (e) {
    add('derive:facts', false, String(e.message || e));
    return {
      schema: 'ai-derive-docs/v1',
      mode,
      workspaceRoot: absRoot,
      ok: false,
      checks,
      failed: checks.filter((c) => !c.ok).map((c) => c.id),
      updated: [],
      rollbackErrors: [],
    };
  }

  const targets = Array.isArray(opts.targets) ? opts.targets : TARGET_DOCS;
  // Stage every rendered document in memory before touching the filesystem.
  const items = [];
  for (const rel of targets) {
    const abs = path.join(absRoot, rel);
    if (!fs.existsSync(abs)) {
      items.push({ rel, abs, error: 'target file missing' });
      continue;
    }
    const rawBytes = fs.readFileSync(abs);
    const raw = rawBytes.toString('utf8');
    const res = processDocText(raw, facts);
    if (res.error) {
      items.push({ rel, abs, rawBytes, error: res.error });
      continue;
    }
    if (res.blocks.length === 0) {
      items.push({ rel, abs, rawBytes, error: 'no derive markers found' });
      continue;
    }
    items.push({ rel, abs, raw, rawBytes, res });
  }

  const updated = [];
  const rollbackErrors = [];
  if (mode === 'write') {
    const pending = items.filter((item) => !item.error && item.res.out !== item.raw);
    const written = [];
    const failedWrites = new Map();
    let writeError = null;
    for (const item of pending) {
      try {
        writeAtomic(item.abs, Buffer.from(item.res.out, 'utf8'));
        written.push(item);
      } catch (error) {
        writeError = { item, error };
        break;
      }
    }
    if (writeError) {
      for (const item of [...written].reverse()) {
        try {
          writeAtomic(item.abs, item.rawBytes);
        } catch (rollbackError) {
          rollbackErrors.push({
            rel: item.rel,
            code: rollbackError?.code || 'ROLLBACK_FAILED',
            message: String(rollbackError?.message ?? rollbackError),
          });
        }
      }
      for (const item of written) {
        const rollbackFailed = rollbackErrors.some((row) => row.rel === item.rel);
        failedWrites.set(item.rel, rollbackFailed
          ? 'write failed; rollback failed, original bytes NOT restored'
          : 'write failed; original bytes restored');
      }
      for (const item of pending) {
        if (item === writeError.item || written.includes(item)) continue;
        failedWrites.set(item.rel, `not written (aborted after failure on ${writeError.item.rel})`);
      }
      failedWrites.set(writeError.item.rel, `write failed: ${String(writeError.error?.message ?? writeError.error)}`);
      const rollbackSummary = rollbackErrors.length
        ? `; rollback errors: ${rollbackErrors.map((row) => `${row.rel}:${row.code}`).join(', ')}`
        : '; all written files restored';
      add('derive:write', false, `${writeError.item.rel}: ${String(writeError.error?.message ?? writeError.error)}${rollbackSummary}`);
      for (const row of rollbackErrors) add(`derive:rollback:${row.rel}`, false, `${row.code}: ${row.message}`);
    } else {
      for (const item of written) updated.push(item.rel);
    }
    for (const item of items) {
      if (item.error) { add(`derive:${item.rel}`, false, item.error); continue; }
      if (failedWrites.has(item.rel)) { add(`derive:${item.rel}`, false, failedWrites.get(item.rel)); continue; }
      add(`derive:${item.rel}`, true, `synced ${item.res.blocks.map((b) => b.kind).join(',')}`);
    }
  } else {
    for (const item of items) {
      if (item.error) { add(`derive:${item.rel}`, false, item.error); continue; }
      const bad = item.res.blocks.filter((b) => !b.match).map((b) => b.kind);
      add(
        `derive:${item.rel}`,
        bad.length === 0,
        bad.length === 0
          ? `ok (${item.res.blocks.map((b) => b.kind).join(',')})`
          : `drift in block(s): ${bad.join(',')}; run derive-docs.mjs --write`,
      );
    }
  }

  const failed = checks.filter((c) => !c.ok).map((c) => c.id);
  return {
    schema: 'ai-derive-docs/v1',
    mode,
    workspaceRoot: absRoot,
    ok: failed.length === 0,
    checks,
    failed,
    updated,
    rollbackErrors,
  };
}

const isMain = process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href;
if (isMain) {
  const argv = process.argv.slice(2);
  const idx = argv.indexOf('--root');
  const root = idx >= 0 && argv[idx + 1] ? argv[idx + 1] : path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')), '../..');
  const write = argv.includes('--write');
  const check = argv.includes('--check');
  if (write === check) {
    console.error('usage: node derive-docs.mjs --root <workspaceRoot> (--write | --check)');
    process.exit(2);
  }
  const report = runDeriveDocs(root, { mode: write ? 'write' : 'check' });
  console.log(JSON.stringify(report, null, 2));
  if (!report.ok) process.exit(1);
}
