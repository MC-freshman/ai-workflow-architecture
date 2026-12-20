import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';

test('workspace-relative paths, machine-local precedence, isolated run and checkpoint roots', () => {
  const file = fileURLToPath(new URL('./support/workspace_paths.py', import.meta.url));
  const result = spawnSync(process.env.ARCHITECTURE_MANAGER_TEST_PYTHON || 'python', ['-B', file, '-v'], {
    encoding: 'utf8', env: {...process.env, PYTHONUTF8: '1'}, timeout: 120000, windowsHide: true
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr + result.stdout);
});
