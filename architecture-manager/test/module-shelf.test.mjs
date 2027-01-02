import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { listModuleShelf } from '../src/domains/resources/module-shelf.mjs';

const workspaceRoot = join(dirname(dirname(fileURLToPath(import.meta.url))), '..');
const readJson = (relative) => JSON.parse(readFileSync(new URL(relative, import.meta.url), 'utf8'));
const REGISTRY = readJson('../src/app/module-registry.json');
const CONTRACTS = readJson('../src/app/module-contracts.json');
const STATUS = readJson('../src/app/module-replacement-status.json');
const OPERATIONS = readJson('../src/core/operations.json');

test('module shelf projects registry/contracts/status without claiming replacements', () => {
  const shelf = listModuleShelf({ workspaceRoot });
  assert.equal(shelf.schema, 'ai-manager-module-shelf/v1');
  assert.ok(REGISTRY.modules.length > 0, 'registry must declare modules');
  assert.equal(shelf.summary.moduleCount, REGISTRY.modules.length);
  assert.equal(shelf.summary.replaceable, CONTRACTS.modules.filter((row) => row.replaceable).length);
  assert.equal(shelf.summary.replaceable, REGISTRY.modules.filter((module) => module.replaceable).length);
  assert.equal(shelf.summary.protected, CONTRACTS.modules.filter((row) => !row.replaceable).length);
  assert.equal(shelf.summary.protected, REGISTRY.modules.filter((module) => !module.replaceable).length);
  assert.equal(shelf.summary.adapterSlots, CONTRACTS.modules.filter((row) => row.adapterSlot === true).length);
  assert.equal(shelf.summary.adapterSlots, shelf.summary.replaceable);
  assert.equal(shelf.summary.realReplacement, STATUS.summary.realReplacement);
  assert.equal(shelf.summary.realReplacement, 0, 'shelf must not claim real replacements');
  assert.equal(shelf.summary.channelCount, Object.keys(OPERATIONS.operations).length);
  assert.equal(shelf.summary.channelCount, REGISTRY.summary.channelCount);
  assert.equal(shelf.modules.length, REGISTRY.modules.length);
  assert.deepEqual(shelf.modules.map((row) => row.id).sort(), REGISTRY.modules.map((module) => module.id).sort());

  const resources = shelf.modules.find((row) => row.id === 'domain-resources');
  assert.equal(resources.adapterSlot, true);
  assert.equal(resources.runtimeSeam, 'composition');
  assert.equal(resources.pilot, 'explicit-adapter-pilot');

  const preload = shelf.modules.find((row) => row.id === 'entry-preload');
  assert.equal(preload.protected, true);
  assert.equal(preload.adapterSlot, false);
  assert.equal(preload.status, 'protected');
});
