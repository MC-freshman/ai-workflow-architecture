import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { runDeriveDocs } from '../scripts/derive-docs.mjs';

function makeWorkspace() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'derive-docs-test-'));
  const w = (rel, content) => {
    const abs = path.join(root, rel);
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, content, 'utf8');
  };
  w('tool/registry.json', JSON.stringify({
    workflows: [
      { id: 'wf-a', path: 'wf-a', enabled: true, invocable: true },
      { id: 'wf-b', path: 'wf-b', enabled: true, invocable: false },
    ],
    skills: [{ id: 'sk-1', path: 'skills/sk-1', state: 'active' }],
    packs: [{ id: 'pk-1' }],
    contracts: [{ id: 'c-1' }],
    governance: [{ id: 'g-1' }],
    tools: [{ id: 't-1' }],
  }));
  fs.mkdirSync(path.join(root, 'tool/skills/sk-1'), { recursive: true });
  fs.mkdirSync(path.join(root, 'tool/skills/market-extra'), { recursive: true });
  w('agent/registry.json', JSON.stringify({ agents: [{ id: 'a-1' }] }));
  w('software/registry.json', JSON.stringify({ software: [{ id: 's-1' }] }));
  w('tool/team-group/registry.json', JSON.stringify({ teams: [{ id: 'team-x', path: 'team-x' }] }));
  fs.mkdirSync(path.join(root, 'tool/team-x/agents/a-1'), { recursive: true });
  w('config/client-map.json', JSON.stringify({
    schema: 'ai-client-map/v1',
    platforms: ['p1'],
    clients: [{ client: 'c1', platform: 'p1', dispatch: 'runnable', status: 'active', displayName: 'Client One' }],
  }));
  w('architecture-manager/package.json', JSON.stringify({ version: '1.2.3' }));
  w('AGENTS.md', '# Startup\nNo derive tags allowed.\n');
  w('README.md', '# Top\n\n<!-- derive:registry-summary:start -->\nstale\n<!-- derive:registry-summary:end -->\n\n<!-- derive:client-matrix:start -->\nstale\n<!-- derive:client-matrix:end -->\n\nKeep this prose.\n');
  return root;
}

test('derive-docs detects drift in both directions and preserves outside prose', () => {
  const root = makeWorkspace();
  try {
    const before = runDeriveDocs(root, { mode: 'check', targets: ['README.md'] });
    assert.equal(before.ok, false);
    assert.ok(before.failed.includes('derive:README.md'));

    const written = runDeriveDocs(root, { mode: 'write', targets: ['README.md'] });
    assert.equal(written.ok, true);
    assert.deepEqual(written.updated, ['README.md']);

    const after = runDeriveDocs(root, { mode: 'check', targets: ['README.md'] });
    assert.equal(after.ok, true);
    const readme = fs.readFileSync(path.join(root, 'README.md'), 'utf8');
    assert.ok(readme.includes('Keep this prose.'));
    assert.ok(readme.includes('未登记一级目录 1'));
    assert.ok(readme.includes('现行管理台为 1.2.3'));
    assert.ok(readme.includes('| `c1` | Client One | `p1` | `runnable` | `active` |'));

    // Direction 1: edit derived doc without changing source -> fails.
    fs.writeFileSync(path.join(root, 'README.md'), readme.replace('Client One', 'Fake Client'), 'utf8');
    assert.equal(runDeriveDocs(root, { mode: 'check', targets: ['README.md'] }).ok, false);

    // Restore green, then Direction 2: change source without re-running --write -> fails.
    assert.equal(runDeriveDocs(root, { mode: 'write', targets: ['README.md'] }).ok, true);
    fs.writeFileSync(path.join(root, 'agent/registry.json'), JSON.stringify({ agents: [{ id: 'a-1' }, { id: 'a-2' }] }), 'utf8');
    assert.equal(runDeriveDocs(root, { mode: 'check', targets: ['README.md'] }).ok, false);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('derive-docs fails closed on AGENTS.md marker and unclosed marker', () => {
  const root = makeWorkspace();
  try {
    fs.writeFileSync(path.join(root, 'AGENTS.md'), '<!-- derive:registry-summary:start -->\n', 'utf8');
    const badAgents = runDeriveDocs(root, { mode: 'check', targets: ['README.md'] });
    assert.equal(badAgents.ok, false);
    assert.ok(badAgents.failed.includes('derive:agents-md-clean'));

    fs.writeFileSync(path.join(root, 'AGENTS.md'), '# Clean\n', 'utf8');
    fs.writeFileSync(path.join(root, 'README.md'), '<!-- derive:registry-summary:start -->\nunclosed\n', 'utf8');
    const unclosed = runDeriveDocs(root, { mode: 'check', targets: ['README.md'] });
    assert.equal(unclosed.ok, false);
    assert.ok(unclosed.failed.includes('derive:README.md'));
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
