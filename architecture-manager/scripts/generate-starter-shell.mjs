// Deterministically generates the bundled standard starter shell under
// src/runtime/starter-shell/. The starter shell is machine-independent and
// contains no credentials or absolute paths: it only describes the lightweight
// local platform (local/bridge/*), the local host descriptor, the rendered
// /wf /wfa /wfat entry skills, and a local-only client map.
//
// Usage:
//   node scripts/generate-starter-shell.mjs [--root <workspace-root>] [--out <dir>]
//   node scripts/generate-starter-shell.mjs --check [--root <workspace-root>] [--out <dir>]
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, rmdirSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptDir = dirname(fileURLToPath(import.meta.url));
const managerRoot = resolve(scriptDir, '..');

const ENTRIES = {
  wf: {
    description: '调用共享工作流（/wf）。',
    command: 'dispatch --mode workflow --ident <workflow-id>'
  },
  wfa: {
    description: '以专家模式调用共享流程（/wfa）。',
    command: 'dispatch --mode agent --ident <expert-id>'
  },
  wfat: {
    description: '召唤专家团执行任务（/wfat）。',
    command: 'dispatch --mode team --ident <team-id>'
  }
};
const ENTRY_NAMES = ['wf', 'wfa', 'wfat'];

function sha256(data) {
  return createHash('sha256').update(data).digest('hex');
}

function parseArgs(argv) {
  const args = { check: false, root: null, out: null };
  for (let i = 0; i < argv.length; i += 1) {
    const item = argv[i];
    if (item === '--check') args.check = true;
    else if (item === '--root') { args.root = argv[i + 1]; i += 1; }
    else if (item === '--out') { args.out = argv[i + 1]; i += 1; }
    else throw new Error(`UNKNOWN_ARGUMENT: ${item}`);
  }
  if (args.root !== null && !args.root) throw new Error('MISSING_INPUT: --root 需要路径');
  if (args.out !== null && !args.out) throw new Error('MISSING_INPUT: --out 需要路径');
  return args;
}

function listFiles(dir) {
  const result = [];
  const walk = (current) => {
    for (const entry of readdirSync(current, { withFileTypes: true })) {
      if (entry.name === '__pycache__') continue;
      const abs = join(current, entry.name);
      if (entry.isDirectory()) walk(abs);
      else if (entry.isFile()) result.push(abs);
    }
  };
  walk(dir);
  return result;
}

function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

function coreRendererSha256(adapterDir, sourceMap) {
  const manifest = {};
  for (const name of ['projector.py', 'install_transaction.py', 'manifest.json']) {
    const abs = join(adapterDir, name);
    if (!existsSync(abs)) throw new Error(`HARNESS_ADAPTER_MISSING: tool/harness-adapters/${name}`);
    manifest[name] = sha256(readFileSync(abs));
  }
  for (const key of Object.keys(sourceMap).sort()) manifest[`source/${key}`] = sourceMap[key];
  const ordered = {};
  for (const key of Object.keys(manifest).sort()) ordered[key] = manifest[key];
  return sha256(Buffer.from(canonicalJson(ordered), 'utf8'));
}

function adapterIdentity(repoRoot) {
  const adapterDir = join(repoRoot, 'tool', 'harness-adapters');
  const sourceDir = join(adapterDir, 'source');
  const sumsPath = join(adapterDir, 'SHA256SUMS');
  const rulesPath = join(sourceDir, 'entry-rules.md');
  if (!existsSync(sumsPath)) throw new Error('HARNESS_ADAPTER_MISSING: tool/harness-adapters/SHA256SUMS');
  if (!existsSync(rulesPath)) throw new Error('HARNESS_ADAPTER_MISSING: tool/harness-adapters/source/entry-rules.md');
  const sourceMap = {};
  for (const abs of listFiles(sourceDir).sort()) {
    const rel = relative(sourceDir, abs).split(sep).join('/');
    sourceMap[rel] = sha256(readFileSync(abs));
  }
  if (!Object.keys(sourceMap).length) throw new Error('HARNESS_ADAPTER_MISSING: source/ is empty');
  const ordered = {};
  for (const key of Object.keys(sourceMap).sort()) ordered[key] = sourceMap[key];
  const sourceSha256 = sha256(Buffer.from(JSON.stringify(ordered), 'utf8'));
  const coreRendererSha256Value = coreRendererSha256(adapterDir, sourceMap);
  const packageSha256 = sha256(readFileSync(sumsPath));
  const rules = readFileSync(rulesPath, 'utf8');
  return {
    sourceSha256,
    coreRendererSha256: coreRendererSha256Value,
    rendererSha256: coreRendererSha256Value,
    packageSha256,
    rules
  };
}

function renderSkill(entry, sourceText, sourceSha, rendererSha, descriptorSha, platform = 'local', client = 'local', dispatch = 'runnable') {
  const meta = ENTRIES[entry];
  const lines = [
    '---',
    `name: ${entry}`,
    `description: "${meta.description}"`,
    '---',
    '',
    `# ${entry} 入口（生成物，勿手改）`,
    '',
    'generated: true',
    'adapterSourceId: harness-adapters',
    `platform: ${platform}`,
    `client: ${client}`,
    `dispatch: ${dispatch}`,
    `sourceSha256: ${sourceSha}`,
    `coreRendererSha256: ${rendererSha}`,
    `descriptorSha256: ${descriptorSha}`,
    `rendererSha256: ${rendererSha}`,
    '',
    `来源标记：\`[client:${client}]\``,
    '',
    `本入口参数：\`${meta.command} --end ${platform} --project <id> --objective <任务> --client ${client}\`。`,
    '',
    sourceText.replace(/\n+$/, ''),
    ''
  ];
  return lines.join('\n');
}

function jsonText(value) {
  return `${JSON.stringify(value, null, 2)}\n`;
}

function buildStarterFiles(repoRoot) {
  const { sourceSha256, rendererSha256, packageSha256, rules } = adapterIdentity(repoRoot);
  const managerPackage = JSON.parse(readFileSync(join(managerRoot, 'package.json'), 'utf8'));
  const runtimeComponentVersion = managerPackage.version;
  if (typeof runtimeComponentVersion !== 'string' || !runtimeComponentVersion) {
    throw new Error('MANAGER_VERSION_MISSING: architecture-manager/package.json version');
  }
  const bridge = {
    schema: 'ai-platform-bridge/v1.1',
    platform: 'local',
    displayName: 'Local Default',
    shared: {
      agentRegistry: 'agent/registry.json',
      toolRegistry: 'tool/registry.json',
      architecturePrompt: 'AGENTS.md',
      readOnly: true,
      softwareRegistry: 'software/registry.json'
    },
    runtimeRoot: 'local/runtime',
    defaults: { agentVersions: {} },
    modes: ['workflow', 'agent-workflow'],
    runner: {
      enabled: true,
      config: 'local/bridge/runner-config.json'
    },
    runtimeComponentVersion
  };
  const runnerConfig = {
    platform: 'local',
    platformRoot: 'local',
    toolRoot: 'tool',
    agentRoot: 'agent',
    softwareRoot: 'software',
    contracts: 'tool/runtime-contracts',
    scannerRelease: 'tool/repo-lint',
    runner: 'tool/wf-runner',
    bridge: 'local/bridge.json',
    capabilities: 'local/bridge/capabilities.json',
    runsRoot: 'local/runtime/runs',
    projectWriteRoots: ['local/workspaces'],
    inputRoots: ['local/workspaces']
  };
  const capabilities = {
    schema: 'ai-platform-capabilities/v1',
    platform: 'local',
    status: 'declared-unverified',
    checks: {},
    permissions: {
      filesystem: 'workspace-local',
      network: 'deny',
      process: 'allowlisted-only'
    },
    declaredAbsent: [
      'wsl-backend',
      'software-recipe-binding',
      'verified-capability-probe'
    ],
    notes: '轻量本地母平台：只声明本机 Python 与本地工作区写入，不强制 WSL、不绑定软件配方；能力尚未实测，activation 保持 unverified。'
  };
  const localHost = {
    shellId: 'local',
    client: 'local',
    platform: 'local',
    dispatch: 'runnable',
    targets: [{ root: 'repo', path: 'local/skills', role: 'primary' }],
    projection: {
      forms: ['skill'],
      artifacts: ENTRY_NAMES.map((name) => `${name}/SKILL.md`)
    },
    writeSet: ENTRY_NAMES.map((name) => ({ root: 'repo', path: `local/skills/${name}/SKILL.md` })),
    preflight: [{ id: 'frontmatter', rule: '统一补齐 YAML frontmatter', blocking: false }],
    shadowPaths: [],
    rollbackSlot: { root: 'repo', path: '.sunmao/backup/harness-shell-vault/local' },
    reload: { kind: 'new-session', hint: '新开会话并核对工作区 local/skills 独立入口与来源标记' },
    activation: {
      signal: '新会话由 /wf、/wfa 或 /wfat 产生 local/runtime/runs 证据且 objective 带 [client:local]',
      status: 'unverified'
    }
  };
  const clientMap = {
    schema: 'ai-client-map/v1',
    platforms: ['local'],
    clients: [
      { client: 'local', platform: 'local', dispatch: 'runnable', status: 'active', displayName: 'Local Default' }
    ]
  };
  const readme = [
    '# 标准启动壳（starter-shell，生成物，勿手改）',
    '',
    '本目录由 `architecture-manager/scripts/generate-starter-shell.mjs` 确定性生成，随安装包一起分发。',
    '它是首次启动「一键初始化默认本地平台」使用的标准壳模板，不含凭据、绝对路径或机器相关信息。',
    '',
    '内容：',
    '- `config/client-map.json`：仅登记 `local` 本地母平台（runnable）；',
    '- `local/bridge.json`、`local/bridge/runner-config.json`、`local/bridge/capabilities.json`：轻量本地平台配置（不强制 WSL、不绑定软件配方，能力未实测）；',
    '- `hosts/local.json`：`local` 宿主描述符（`activation.status` 始终为 `unverified`）；',
    '- `skills/{wf,wfa,wfat}/SKILL.md`：按当前 harness-adapters 源与渲染哈希预渲染的入口技能；',
    '- `manifest.json`：逐文件 sha256 与适配器源/渲染指纹。',
    '',
    '校验：`node architecture-manager/scripts/generate-starter-shell.mjs --check`。',
    ''
  ].join('\n');
  const files = {
    'config/client-map.json': jsonText(clientMap),
    'local/bridge.json': jsonText(bridge),
    'local/bridge/runner-config.json': jsonText(runnerConfig),
    'local/bridge/capabilities.json': jsonText(capabilities),
    'hosts/local.json': jsonText(localHost),
    'README.md': readme
  };
  const descriptorSha256 = sha256(Buffer.from(canonicalJson(localHost), 'utf8'));
  for (const entry of ENTRY_NAMES) {
    files[`skills/${entry}/SKILL.md`] = renderSkill(entry, rules, sourceSha256, rendererSha256, descriptorSha256);
  }
  const fileHashes = {};
  for (const rel of Object.keys(files).sort()) fileHashes[rel] = sha256(Buffer.from(files[rel], 'utf8'));
  const manifest = {
    schema: 'ai-starter-shell/v1',
    platformId: 'local',
    displayName: 'Local Default',
    generatedBy: 'architecture-manager/scripts/generate-starter-shell.mjs',
    runtimeComponentVersion,
    adapterSourceSha256: sourceSha256,
    adapterRendererSha256: rendererSha256,
    adapterPackageSha256: packageSha256,
    files: fileHashes
  };
  files['manifest.json'] = jsonText(manifest);
  return { files, manifest };
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  const repoRoot = resolve(args.root || resolve(managerRoot, '..'));
  const out = resolve(args.out || join(managerRoot, 'src', 'runtime', 'starter-shell'));
  const { files, manifest } = buildStarterFiles(repoRoot);
  const names = Object.keys(files).sort();
  if (args.check) {
    const problems = [];
    if (!existsSync(out)) problems.push({ file: '.', problem: 'missing-directory' });
    else {
      const present = listFiles(out).map((abs) => relative(out, abs).split(sep).join('/')).sort();
      for (const rel of names) {
        const abs = join(out, ...rel.split('/'));
        if (!existsSync(abs)) { problems.push({ file: rel, problem: 'missing' }); continue; }
        const actual = readFileSync(abs);
        const expected = Buffer.from(files[rel], 'utf8');
        if (!actual.equals(expected)) problems.push({ file: rel, problem: 'drift', expectedSha256: sha256(expected), actualSha256: sha256(actual) });
      }
      for (const rel of present) {
        if (!Object.prototype.hasOwnProperty.call(files, rel)) problems.push({ file: rel, problem: 'unexpected' });
      }
    }
    const report = {
      schema: 'ai-starter-shell-check/v1',
      ok: problems.length === 0,
      mode: 'check',
      out,
      files: names.length,
      manifestSha256: sha256(Buffer.from(files['manifest.json'], 'utf8')),
      adapterSourceSha256: manifest.adapterSourceSha256,
      adapterRendererSha256: manifest.adapterRendererSha256,
      problems
    };
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    if (!report.ok) process.exitCode = 1;
    return;
  }
  mkdirSync(out, { recursive: true });
  if (existsSync(out)) {
    for (const abs of listFiles(out)) {
      const rel = relative(out, abs).split(sep).join('/');
      if (!Object.prototype.hasOwnProperty.call(files, rel)) unlinkSync(abs);
    }
  }
  for (const rel of names) {
    const abs = join(out, ...rel.split('/'));
    mkdirSync(dirname(abs), { recursive: true });
    writeFileSync(abs, files[rel], 'utf8');
  }
  const report = {
    schema: 'ai-starter-shell-generate/v1',
    ok: true,
    mode: 'write',
    out,
    files: names.length,
    manifestSha256: sha256(Buffer.from(files['manifest.json'], 'utf8')),
    adapterSourceSha256: manifest.adapterSourceSha256,
    adapterRendererSha256: manifest.adapterRendererSha256
  };
  process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
}

main();
