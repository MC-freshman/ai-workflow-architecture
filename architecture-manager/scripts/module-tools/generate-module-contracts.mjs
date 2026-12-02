// Derives the V3 module contract matrix from committed manifests + registry.
// This is a declaration matrix, not proof that a replacement implementation exists.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const readJson = (rel) => JSON.parse(fs.readFileSync(path.join(ROOT, rel), 'utf8'));

export function generateModuleContracts({registry, manifests, now = new Date().toISOString()}) {
  const manifestById = new Map(manifests.map((manifest) => [manifest.id, manifest]));
  const reverse = new Map(manifests.map((manifest) => [manifest.id, []]));
  for (const manifest of manifests) {
    for (const target of new Set([...manifest.dependsOn, ...manifest.runtimeCoupling])) {
      if (reverse.has(target)) reverse.get(target).push(manifest.id);
    }
  }
  const closureOf = (id) => {
    const seen = new Set([id]);
    const queue = [id];
    while (queue.length) {
      const current = queue.shift();
      for (const dependent of reverse.get(current) || []) {
        if (seen.has(dependent)) continue;
        seen.add(dependent);
        queue.push(dependent);
      }
    }
    return [...seen].sort();
  };
  const rows = manifests.slice().sort((a, b) => a.id.localeCompare(b.id)).map((manifest) => {
    const module = registry.modules.find((item) => item.id === manifest.id);
    const closure = closureOf(manifest.id);
    return {
      id: manifest.id,
      kind: manifest.kind,
      matrixRef: manifest.matrixRef,
      composeMode: manifest.composeMode,
      replaceable: manifest.replacement.replaceable,
      adapterSlot: manifest.adapterSlot === true,
      runtimeSeam: manifest.runtimeSeam || null,
      replacementContract: manifest.replacement.contract,
      replacementOptions: manifest.replacement.options,
      healthCheck: manifest.healthCheck,
      dependsOn: [...manifest.dependsOn],
      runtimeCoupling: [...manifest.runtimeCoupling],
      closure,
      closureSize: closure.length,
      channels: [...manifest.permissions.channels],
      permissions: {read: [...manifest.permissions.read], write: [...manifest.permissions.write]},
      entry: manifest.entry,
      remoteLoad: false,
      enabled: module?.enabled !== false,
      replacement: module?.replacement ?? null
    };
  });
  const composeModes = {'startup': 0, 'ui-lazy': 0, 'external-adapter': 0};
  for (const row of rows) composeModes[row.composeMode] += 1;
  return {
    schema: 'ai-manager-module-contracts/v1',
    generatedAt: now,
    summary: {
      moduleCount: rows.length,
      replaceableCount: rows.filter((row) => row.replaceable).length,
      protectedCount: rows.filter((row) => !row.replaceable).length,
      composeModes,
      panelCount: rows.filter((row) => row.kind === 'panel').length,
      viewCount: rows.filter((row) => row.kind === 'view').length,
      channelCount: rows.reduce((sum, row) => sum + row.channels.length, 0)
    },
    modules: rows
  };
}

export function serializeContracts(contracts) { return JSON.stringify(contracts, null, 2) + '\n'; }

function main() {
  const registry = readJson('src/app/module-registry.json');
  const manifests = fs.readdirSync(path.join(ROOT, 'src/app/module-manifests'))
    .filter((name) => name.endsWith('.json'))
    .sort()
    .map((name) => readJson('src/app/module-manifests/' + name));
  const contracts = generateModuleContracts({registry, manifests});
  const output = path.join(ROOT, 'src/app/module-contracts.json');
  if (process.argv.includes('--check')) {
    const committed = JSON.parse(fs.readFileSync(output, 'utf8'));
    const {generatedAt, ...expected} = contracts;
    const {generatedAt: _ignored, ...actual} = committed;
    if (JSON.stringify(expected) !== JSON.stringify(actual)) throw Error('MODULE_CONTRACTS_DRIFT');
    console.log('module contracts fresh:', contracts.summary.moduleCount, 'modules /', contracts.summary.replaceableCount, 'replaceable /', contracts.summary.protectedCount, 'protected');
    return;
  }
  fs.writeFileSync(output, serializeContracts(contracts));
  console.log('module contracts written:', contracts.summary.moduleCount, 'modules /', contracts.summary.replaceableCount, 'replaceable /', contracts.summary.protectedCount, 'protected');
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) main();
