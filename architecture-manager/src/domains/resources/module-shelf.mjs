// Read-only projection of the three module declarations for the GUI module shelf.
// It never edits module-overrides.json or the derived registry; replacement actions
// remain a separate plan/apply/verify path.
import { readFileSync } from 'node:fs';

const readJson = (relative) => JSON.parse(readFileSync(new URL(relative, import.meta.url), 'utf8'));

export function listModuleShelf(_input = {}) {
  const registry = readJson('../../app/module-registry.json');
  const contracts = readJson('../../app/module-contracts.json');
  const status = readJson('../../app/module-replacement-status.json');
  const contractById = new Map(contracts.modules.map((row) => [row.id, row]));
  const statusById = new Map(status.modules.map((row) => [row.id, row]));
  const modules = registry.modules.map((module) => {
    const contract = contractById.get(module.id) || {};
    const state = statusById.get(module.id) || {};
    return {
      id: module.id,
      kind: module.kind,
      composeMode: module.composeMode,
      label: module.id.replace(/^(domain|panel|view|gate|mech|entry|external|runtime)-/, '').replaceAll('-', ' '),
      enabled: module.enabled !== false,
      replacement: module.replacement ?? null,
      replaceable: module.replaceable === true,
      protected: module.replaceable !== true,
      adapterSlot: module.adapterSlot === true,
      runtimeSeam: module.runtimeSeam ?? 'protected',
      status: state.status ?? 'contract-tested',
      pilot: state.pilot ?? null,
      closureSize: contract.closureSize ?? 0,
      channelCount: (contract.channels || module.channels || []).length,
      writeCount: (contract.permissions?.write || module.permissions?.write || []).length,
      healthCheck: module.healthCheck ?? null,
      impactScope: module.impactScope ?? '',
      selfWritten: contract.replacementOptions?.selfWritten ?? null,
      softwareIntegration: contract.replacementOptions?.softwareIntegration ?? null,
      matrixRef: module.matrixRef ?? null
    };
  });
  return {
    schema: 'ai-manager-module-shelf/v1',
    summary: {
      moduleCount: registry.summary.moduleCount,
      replaceable: contracts.summary.replaceableCount,
      protected: contracts.summary.protectedCount,
      adapterSlots: modules.filter((row) => row.adapterSlot).length,
      realReplacement: status.summary.realReplacement,
      pilots: status.summary.pilotReplacement,
      channelCount: registry.summary.channelCount
    },
    modules
  };
}
