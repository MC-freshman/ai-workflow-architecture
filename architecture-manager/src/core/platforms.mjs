// Single source of truth for registered platforms (#152 Q6): config/client-map.json.
import { loadClientMap } from './client-map.mjs';

const RESERVED = new Set(['tool', 'agent', 'software', 'versions', 'inbox', 'docs-site', 'architecture-manager']);

export function validPlatformId(id) {
  return typeof id === 'string' && /^[a-z][a-z0-9-]{1,30}$/.test(id) && !RESERVED.has(id);
}

export function allPlatformIds(workspaceRoot) {
  return [...loadClientMap(workspaceRoot).platforms];
}

export function isRegisteredPlatform(id, workspaceRoot) {
  return allPlatformIds(workspaceRoot).includes(id);
}

export function resolveClientPlatform(clientId, workspaceRoot) {
  const map = loadClientMap(workspaceRoot);
  if (typeof clientId !== 'string' || !clientId) {
    throw Object.assign(new Error('INVALID_REQUEST: clientId must be a non-empty string'), {
      code: 'INVALID_REQUEST'
    });
  }
  const row = map.clients.find((item) => item.client === clientId);
  if (!row) {
    throw Object.assign(new Error(`INVALID_REQUEST: unknown client ${clientId}`), {
      code: 'INVALID_REQUEST'
    });
  }
  return row.platform;
}
