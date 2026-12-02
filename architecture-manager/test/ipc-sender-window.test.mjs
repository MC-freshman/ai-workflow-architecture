// V4 window-level proof: real BrowserWindows send real IPC through the production preload.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const enabled = process.env.MANAGER_ELECTRON_WINDOW_GUARD === '1';

test('V4 real second window, destroyed sender and destroyed child frame fail closed', {
  skip: enabled ? false : 'opt-in: set MANAGER_ELECTRON_WINDOW_GUARD=1',
  timeout: 180000
}, () => {
  const electron = path.join(ROOT, 'node_modules/electron/dist/electron.exe');
  const harness = path.join(ROOT, 'scripts/electron-sender-window-check.mjs');
  assert.ok(fs.existsSync(electron), 'electron binary present');
  assert.ok(fs.existsSync(harness), 'window harness present');
  assert.ok(fs.existsSync(path.join(ROOT, 'dist/index.html')), 'built renderer present');
  const profile = path.join(os.tmpdir(), 'manager-v4-profile-' + process.pid + '-' + Date.now());
  const result = spawnSync(electron, [harness, '--disable-gpu', '--no-sandbox', `--user-data-dir=${profile}`], {
    cwd: ROOT, encoding: 'utf8', timeout: 150000, windowsHide: true,
    env: {...process.env, ARCHITECTURE_MANAGER_TEST_HIDDEN: '1'}
  });
  const marker = result.stdout.split(/\r?\n/).find((line) => line.startsWith('V4_EVIDENCE='));
  assert.ok(marker, 'evidence marker missing; stdout=' + result.stdout.slice(0, 500) + ' stderr=' + result.stderr.slice(0, 500));
  const evidence = JSON.parse(marker.slice('V4_EVIDENCE='.length));
  assert.equal(evidence.ok, true, JSON.stringify(evidence));
  assert.equal(evidence.mainAllowed, true);
  assert.equal(evidence.secondWindowRejected, 'IPC_SENDER_REJECTED');
  assert.equal(evidence.handlerCalls, 1);
  assert.equal(evidence.senderDestroyedCode, 'SENDER_DESTROYED');
  assert.equal(evidence.childFrameDestroyed, true);
  assert.equal(evidence.destroyedChildFrameCode, 'SENDER_FRAME_DESTROYED');
  assert.equal(evidence.auditStable, true);
});
