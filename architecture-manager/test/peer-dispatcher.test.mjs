import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

test('a locked expert runs in its own fixture, rejects invalid work and stops on missing content', () => {
  const script = fileURLToPath(new URL('./support/peer_dispatcher_contract.py', import.meta.url));
  const result = spawnSync('python', ['-B', script], {
    encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' }, timeout: 240000,
  });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr + result.stdout);
});
