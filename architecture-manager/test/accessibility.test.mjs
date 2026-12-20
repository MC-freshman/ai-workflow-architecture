import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

const enabled = process.env.MANAGER_A11Y === '1';

test('named views have zero critical axe violations (opt-in MANAGER_A11Y=1)', {skip: enabled ? false : 'opt-in: set MANAGER_A11Y=1', timeout: 300000}, () => {
  const output = mkdtempSync(join(tmpdir(), 'manager-a11y-'));
  const run = spawnSync(process.execPath, ['scripts/accessibility/audit-electron.mjs', '--output', output], {
    cwd: process.cwd(), env: {...process.env, MANAGER_A11Y: '1'}, encoding: 'utf8', timeout: 280000
  });
  assert.equal(run.status, 0, `${run.stdout}\n${run.stderr}`);
});
