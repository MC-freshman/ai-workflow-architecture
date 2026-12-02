import { test } from 'node:test';
import assert from 'node:assert/strict';
import { listModuleShelf } from '../src/domains/resources/module-shelf.mjs';

test('module shelf projects registry/contracts/status without claiming replacements', () => {
  const shelf = listModuleShelf({ workspaceRoot: 'E:/ai' });
  assert.equal(shelf.schema, 'ai-manager-module-shelf/v1');
  assert.equal(shelf.summary.moduleCount, 78);
  assert.equal(shelf.summary.replaceable, 74);
  assert.equal(shelf.summary.protected, 4);
  assert.equal(shelf.summary.adapterSlots, 74);
  assert.equal(shelf.summary.realReplacement, 0);
  assert.equal(shelf.summary.channelCount, 120);
  assert.equal(shelf.modules.length, 78);

  const resources = shelf.modules.find((row) => row.id === 'domain-resources');
  assert.equal(resources.adapterSlot, true);
  assert.equal(resources.runtimeSeam, 'composition');
  assert.equal(resources.pilot, 'explicit-adapter-pilot');

  const preload = shelf.modules.find((row) => row.id === 'entry-preload');
  assert.equal(preload.protected, true);
  assert.equal(preload.adapterSlot, false);
  assert.equal(preload.status, 'protected');
});
