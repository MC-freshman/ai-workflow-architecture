import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

test('client-map validation, three-layer error codes and --client pass-through use disposable fixtures', () => {
  const script = fileURLToPath(new URL('./support/client_map_commands.py', import.meta.url));
  const result = spawnSync('python', ['-B', script, '-v'], {
    encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' }, timeout: 120000
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr + result.stdout);
});
