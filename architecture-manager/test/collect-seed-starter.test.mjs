import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const managerRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const scriptPath = path.join(managerRoot, 'scripts', 'collect-seed.mjs');

function tempRoot(t, prefix) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

function put(root, rel, value) {
  const abs = path.join(root, ...rel.split('/'));
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  fs.writeFileSync(abs, typeof value === 'string' ? value : `${JSON.stringify(value, null, 2)}\n`);
}

function buildWorkspace(t) {
  const root = tempRoot(t, 'collect-seed-workspace-');
  put(root, 'tool/registry.json', {
    schema: 'ai-tool-registry/v2',
    version: 9,
    skills: [{ id: 'secret-skill', path: 'secret-skill' }],
    packs: [],
    workflows: [
      { id: 'game-scope-check', path: 'game-scope-check' },
      { id: 'extra-flow', path: 'extra-flow' }
    ],
    contracts: [],
    governance: [],
    tools: [{ id: 'wf-kernel', path: 'wf-kernel' }, { id: 'team-group', path: 'team-group' }]
  });
  put(root, 'tool/game-scope-check/manifest.json', { id: 'game-scope-check' });
  put(root, 'tool/wf-kernel/manifest.json', { id: 'wf-kernel' });
  put(root, 'tool/extra-flow/manifest.json', { id: 'extra-flow' });
  put(root, 'tool/team-group/manifest.json', { id: 'team-group' });
  put(root, 'tool/team-group/registry.json', {
    schema: 'ai-team-registry/v1',
    teams: [
      { id: 'team-research', path: 'team-research' },
      { id: 'team-private', path: 'team-private' }
    ]
  });
  put(root, 'tool/skills/market-skill/SKILL.md', '# market skill\n');
  put(root, 'agent/registry.json', {
    schema: 'ai-agent-registry/v2',
    version: 3,
    agents: [
      { id: 'data-analyst', path: 'data-analyst' },
      { id: 'secret-agent', path: 'secret-agent' }
    ]
  });
  put(root, 'agent/data-analyst/manifest.json', { id: 'data-analyst' });
  put(root, 'agent/secret-agent/manifest.json', { id: 'secret-agent' });
  put(root, 'software/registry.json', {
    schema: 'ai-software-registry/v1',
    version: 1,
    software: [
      { id: 'architecture-manager-mcp', path: 'architecture-manager-mcp' },
      { id: 'nmap', path: 'nmap' }
    ],
    compatibility: { keep: true }
  });
  put(root, 'software/architecture-manager-mcp/manifest.json', { id: 'architecture-manager-mcp' });
  put(root, 'software/nmap/manifest.json', { id: 'nmap' });
  put(root, 'software/_connector/manifest.json', { id: '_connector' });
  put(root, 'software/_connector/connector.py', 'print("connector")\n');
  put(root, 'software/_gateway/manifest.json', { id: '_gateway' });
  put(root, 'local/bridge.json', { schema: 'ai-platform-bridge/v1.1' });
  put(root, 'local/skills/wf/SKILL.md', '# wf\n');
  put(root, 'local/runtime/runs/x', 'runtime output\n');
  return root;
}

test('collect-seed --profile starter collects allowlisted packages, filtered registries and local/ without tool/skills', t => {
  const workspace = buildWorkspace(t);
  const out = tempRoot(t, 'collect-seed-out-');
  const run = spawnSync(process.execPath, [scriptPath, '--profile', 'starter', '--workspace', workspace, '--out', out], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(run.status, 0, run.stderr + run.stdout);
  const manifest = JSON.parse(fs.readFileSync(path.join(out, 'seed-manifest.json'), 'utf8'));
  assert.equal(manifest.profile, 'starter');
  assert.equal(manifest.workspaceRoot, null);
  const files = Object.keys(manifest.files);
  assert.ok(files.includes('tool/game-scope-check/manifest.json'));
  assert.ok(files.includes('tool/wf-kernel/manifest.json'));
  assert.ok(files.includes('agent/data-analyst/manifest.json'));
  assert.ok(files.includes('software/architecture-manager-mcp/manifest.json'));
  assert.ok(files.includes('software/_connector/connector.py'));
  assert.ok(files.includes('software/_gateway/manifest.json'));
  assert.ok(files.includes('local/bridge.json'));
  assert.ok(files.includes('local/skills/wf/SKILL.md'));
  assert.equal(files.some((rel) => rel.startsWith('tool/skills/')), false, 'starter profile must never collect tool/skills');
  assert.equal(files.some((rel) => rel.includes('extra-flow')), false);
  assert.equal(files.some((rel) => rel.includes('secret-agent')), false);
  assert.equal(files.some((rel) => rel.includes('nmap')), false);
  assert.equal(files.some((rel) => rel.includes('local/runtime/')), false);

  const toolRegistry = JSON.parse(fs.readFileSync(path.join(out, 'tool', 'registry.json'), 'utf8'));
  assert.deepEqual(toolRegistry.workflows.map((row) => row.id), ['game-scope-check']);
  assert.deepEqual(toolRegistry.tools.map((row) => row.id), ['wf-kernel', 'team-group']);
  assert.deepEqual(toolRegistry.skills, []);
  const agentRegistry = JSON.parse(fs.readFileSync(path.join(out, 'agent', 'registry.json'), 'utf8'));
  assert.deepEqual(agentRegistry.agents.map((row) => row.id), ['data-analyst']);
  const softwareRegistry = JSON.parse(fs.readFileSync(path.join(out, 'software', 'registry.json'), 'utf8'));
  assert.deepEqual(softwareRegistry.software.map((row) => row.id), ['architecture-manager-mcp']);
  assert.deepEqual(softwareRegistry.compatibility, { keep: true });
  const teamRegistry = JSON.parse(fs.readFileSync(path.join(out, 'tool', 'team-group', 'registry.json'), 'utf8'));
  assert.deepEqual(teamRegistry.teams.map((row) => row.id), ['team-research']);
  assert.equal(fs.existsSync(path.join(out, 'tool', 'extra-flow', 'manifest.json')), false);
  assert.equal(fs.existsSync(path.join(out, 'tool', 'skills')), false);
});

test('collect-seed default governance profile remains backward-compatible (collects full registries and tool/skills)', t => {
  const workspace = buildWorkspace(t);
  const out = tempRoot(t, 'collect-seed-gov-out-');
  const run = spawnSync(process.execPath, [scriptPath, '--workspace', workspace, '--out', out], {
    cwd: managerRoot, encoding: 'utf8', windowsHide: true
  });
  assert.equal(run.status, 0, run.stderr + run.stdout);
  const manifest = JSON.parse(fs.readFileSync(path.join(out, 'seed-manifest.json'), 'utf8'));
  assert.equal(manifest.profile, 'governance');
  const files = Object.keys(manifest.files);
  assert.ok(files.includes('tool/extra-flow/manifest.json'));
  assert.ok(files.includes('tool/skills/market-skill/SKILL.md'));
  assert.ok(files.includes('agent/secret-agent/manifest.json'));
  assert.ok(files.includes('software/nmap/manifest.json'));
  const toolRegistry = JSON.parse(fs.readFileSync(path.join(out, 'tool', 'registry.json'), 'utf8'));
  assert.ok(toolRegistry.workflows.some((row) => row.id === 'extra-flow'));
});
