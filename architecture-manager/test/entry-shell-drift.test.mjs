// Map #45 P6.2: read-only drift gate backed by the single harness-adapters
// validator. The adapter package owns the descriptor list, control-only
// declaration, rendering and three-state judgement; this test only enumerates
// the closed shell set, calls the validator and reports rows/shadows.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const ADAPTER_ROOT = join(REPO_ROOT, 'tool', 'harness-adapters');
const PROJECTOR = join(ADAPTER_ROOT, 'projector.py');

function mappedOperableShells() {
  const mapping = JSON.parse(readFileSync(join(REPO_ROOT, 'config', 'client-map.json'), 'utf8'));
  return mapping.clients
    .filter((row) => row.status === 'active' && ['runnable', 'delegated'].includes(row.dispatch))
    .map((row) => row.client)
    .sort();
}

function descriptorShellIds() {
  const hostsDir = join(ADAPTER_ROOT, 'hosts');
  assert.ok(existsSync(hostsDir), 'harness-adapters hosts/ is missing');
  const ids = [];
  for (const name of readdirSync(hostsDir).filter((file) => file.endsWith('.json')).sort()) {
    const descriptor = JSON.parse(readFileSync(join(hostsDir, name), 'utf8'));
    assert.ok(Array.isArray(descriptor.targets) && descriptor.targets.length > 0,
      `${name}: descriptor targets missing`);
    ids.push(descriptor.shellId);
  }
  return ids.sort();
}

function runValidator() {
  assert.ok(existsSync(PROJECTOR), 'harness-adapters is not landed');
  const proc = spawnSync('python', ['-B', PROJECTOR, 'validate'], {
    cwd: REPO_ROOT,
    encoding: 'utf8',
    env: { ...process.env, PYTHONUTF8: '1' }
  });
  assert.equal(proc.error, undefined, `projector spawn failed: ${proc.error}`);
  assert.ok(proc.stdout && proc.stdout.trim(), `projector produced no JSON: ${proc.stderr || ''}`);
  const doc = JSON.parse(proc.stdout);
  assert.equal(doc.ok === undefined ? 'missing' : typeof doc.ok, 'boolean', 'validator JSON lacks boolean ok');
  assert.match(doc.sourceSha256 || '', /^[0-9a-f]{64}$/, 'sourceSha256 must be full 64-hex');
  assert.match(doc.rendererSha256 || '', /^[0-9a-f]{64}$/, 'rendererSha256 must be full 64-hex');
  assert.ok(Array.isArray(doc.rows), 'validator JSON lacks rows[]');
  assert.ok(Array.isArray(doc.shadows), 'validator JSON lacks shadows[]');
  return { doc, status: proc.status };
}

function diagnosticsTable(rows, shadows) {
  const lines = ['shellId | root | path | role | present | status'];
  for (const row of rows) {
    lines.push([row.shellId, row.root, row.path, row.role || '-',
      row.present === undefined ? '-' : String(row.present), row.status || '-'].join(' | '));
  }
  const hits = shadows.filter((row) => row.present);
  lines.push(`shadow hits (report only): ${hits.length ? hits.map((s) => `${s.shellId}:${s.root}:${s.path}`).join(', ') : '(none)'}`);
  return lines.join('\n');
}

test('harness-adapters drift gate: mapped operable shells + AM control-only, validator backed', (t) => {
  const expectedShells = mappedOperableShells();
  // The public starter ships only the local profile; the private governance
  // checkout maps all eight author shells. Accept either closed set, but never
  // an arbitrary partial or renamed set.
  if (expectedShells.includes('local')) {
    assert.deepEqual(expectedShells, ['local']);
  } else {
    assert.deepEqual(expectedShells, ['antigravity', 'codebuddy', 'codex', 'qoder', 'qoder-cn', 'trae', 'workbuddy', 'zcode']);
  }
  const shells = descriptorShellIds();
  assert.deepEqual(shells, expectedShells, 'descriptor set must exactly match mapped operable shells');

  const { doc } = runValidator();
  t.diagnostic(`harness-adapters drift table\n${diagnosticsTable(doc.rows, doc.shadows)}`);

  const rowShells = [...new Set(doc.rows.map((row) => row.shellId))].sort();
  assert.deepEqual(rowShells, [...expectedShells, 'architecture-manager'].sort(),
    'validation rows must cover exactly mapped operable shells plus AM control-only');
  assert.equal(doc.rows.filter((row) => row.shellId === 'architecture-manager').length, 1,
    'AM is one control-only declaration covering its three artifacts');
  assert.equal(doc.rows.filter((row) => row.shellId === 'architecture-manager')[0].role, 'control-only');
  assert.equal(Object.keys(doc.descriptors || {}).length, expectedShells.length + 1,
    'descriptors must be mapped operable shells plus AM control-only');
  assert.equal(Object.keys(doc.receipts || {}).length, expectedShells.length,
    'receipt slots must equal the mapped operable shell count');

  const failures = [];
  for (const row of doc.rows) {
    const label = `${row.shellId}:${row.root}:${row.path}`;
    if (!row.present) {
      if (row.root === 'repo') failures.push(`${label}: repo target absent`);
      continue;
    }
    if (row.status === 'in-sync') continue;
    if (row.status === 'stale-upstream') {
      failures.push(`${label}: stale-upstream -> bridge.py upgrade-check`);
    } else if (row.status === 'local-tamper') {
      failures.push(`${label}: local-tamper VERSION_CONFLICT`);
    } else {
      failures.push(`${label}: unexpected status ${row.status}`);
    }
  }
  if (!doc.ok) failures.push('validator ok=false');
  assert.deepEqual(failures, [], 'entry shell drift gate');
});

test('bundled starter-shell passes deterministic generator --check (ok=true, problems=[])', () => {
  const script = join(REPO_ROOT, 'architecture-manager', 'scripts', 'generate-starter-shell.mjs');
  const result = spawnSync(process.execPath, [script, '--root', REPO_ROOT, '--check'], {
    cwd: REPO_ROOT,
    encoding: 'utf8',
    shell: false
  });
  assert.equal(result.error, undefined, `starter-shell check spawn failed: ${result.error}`);
  assert.equal(result.status, 0, result.stderr || result.stdout);
  const doc = JSON.parse(result.stdout);
  assert.equal(doc.schema, 'ai-starter-shell-check/v1');
  assert.equal(doc.ok, true);
  assert.deepEqual(doc.problems, []);
});
