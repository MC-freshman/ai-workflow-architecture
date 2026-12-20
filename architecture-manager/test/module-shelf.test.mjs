import { test } from 'node:test';
import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { listModuleShelf } from '../src/domains/resources/module-shelf.mjs';

const workspaceRoot = join(dirname(dirname(fileURLToPath(import.meta.url))), '..');

test('module shelf projects registry/contracts/status without claiming replacements', () => {
  const shelf = listModuleShelf({ workspaceRoot });
  assert.equal(shelf.schema, 'ai-manager-module-shelf/v1');
  assert.equal(shelf.summary.moduleCount, 85);
  assert.equal(shelf.summary.replaceable, 81);
  assert.equal(shelf.summary.protected, 4);
  assert.equal(shelf.summary.adapterSlots, 81);
  assert.equal(shelf.summary.realReplacement, 0);
  assert.equal(shelf.summary.channelCount, 127);
  assert.equal(shelf.modules.length, 85);

  const resources = shelf.modules.find((row) => row.id === 'domain-resources');
  assert.equal(resources.adapterSlot, true);
  assert.equal(resources.runtimeSeam, 'composition');
  assert.equal(resources.pilot, 'explicit-adapter-pilot');

  const preload = shelf.modules.find((row) => row.id === 'entry-preload');
  assert.equal(preload.protected, true);
  assert.equal(preload.adapterSlot, false);
  assert.equal(preload.status, 'protected');
});
