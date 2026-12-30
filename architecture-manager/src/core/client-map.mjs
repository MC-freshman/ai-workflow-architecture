// Single source of truth validator/loader for config/client-map.json (#152 Q6).
// Every failure throws Error with .code = 'CLIENT_MAP_INVALID' (fail-closed, zero fallback).
import { readFileSync } from 'node:fs';
import { isAbsolute, resolve } from 'node:path';

export const CLIENT_MAP_REL = 'config/client-map.json';
const ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
const DISPATCHES = new Set(['runnable', 'delegated', 'cli', 'control-only']);
const STATUSES = new Set(['active', 'unverified']);
const ALLOWED_FIELDS = new Set(['client', 'platform', 'dispatch', 'status', 'displayName']);

function fail(message) {
  throw Object.assign(new Error(`CLIENT_MAP_INVALID: ${CLIENT_MAP_REL}: ${message}`), {
    code: 'CLIENT_MAP_INVALID'
  });
}

function isObject(value) {
  return value && typeof value === 'object' && !Array.isArray(value);
}

export function validateClientMap(doc) {
  if (!isObject(doc)) fail('root must be an object');
  if (Object.keys(doc).sort().join(',') !== 'clients,platforms,schema') {
    fail('unknown or missing top-level field');
  }
  if (doc.schema !== 'ai-client-map/v1') fail('schema must be ai-client-map/v1');
  if (!Array.isArray(doc.platforms) || doc.platforms.length === 0) {
    fail('platforms must be a non-empty array');
  }
  if (doc.platforms.some((id) => typeof id !== 'string' || !ID_RE.test(id))) {
    fail('platforms contains an invalid id');
  }
  if (new Set(doc.platforms).size !== doc.platforms.length) {
    fail('platforms contains a duplicate');
  }
  if (!Array.isArray(doc.clients) || doc.clients.length === 0) {
    fail('clients must be a non-empty array');
  }
  const seen = new Set();
  const clients = doc.clients.map((row, index) => {
    if (!isObject(row)) fail(`clients[${index}] must be an object`);
    if (Object.keys(row).some((key) => !ALLOWED_FIELDS.has(key))) {
      fail(`clients[${index}] has unknown field`);
    }
    for (const key of ['client', 'platform', 'dispatch', 'status']) {
      if (typeof row[key] !== 'string' || !row[key]) {
        fail(`clients[${index}].${key} must be a non-empty string`);
      }
    }
    if (row.displayName !== undefined && (typeof row.displayName !== 'string' || !row.displayName)) {
      fail(`clients[${index}].displayName must be a non-empty string`);
    }
    if (!ID_RE.test(row.client)) fail(`clients[${index}].client has an invalid id`);
    if (seen.has(row.client)) fail(`duplicate client ${row.client}`);
    seen.add(row.client);
    if (!doc.platforms.includes(row.platform)) {
      fail(`client ${row.client} references unknown platform ${row.platform}`);
    }
    if (!DISPATCHES.has(row.dispatch)) fail(`client ${row.client} has invalid dispatch ${row.dispatch}`);
    if (!STATUSES.has(row.status)) fail(`client ${row.client} has invalid status ${row.status}`);
    if (row.dispatch === 'runnable' && row.platform !== row.client) {
      fail(`runnable client ${row.client} must use platform ${row.client}`);
    }
    if (row.dispatch === 'delegated' && row.platform === row.client) {
      fail(`delegated client ${row.client} must use another platform`);
    }
    return {
      client: row.client,
      platform: row.platform,
      dispatch: row.dispatch,
      status: row.status,
      ...(row.displayName !== undefined ? { displayName: row.displayName } : {})
    };
  });
  return {
    schema: doc.schema,
    platforms: [...doc.platforms],
    clients
  };
}

export function loadClientMap(workspaceRoot) {
  if (typeof workspaceRoot !== 'string' || !isAbsolute(workspaceRoot)) {
    throw Object.assign(new Error(`CLIENT_MAP_INVALID: workspaceRoot must be an absolute path`), {
      code: 'CLIENT_MAP_INVALID'
    });
  }
  let raw;
  try {
    raw = readFileSync(resolve(workspaceRoot, CLIENT_MAP_REL), 'utf8');
  } catch {
    throw Object.assign(new Error(`CLIENT_MAP_INVALID: ${CLIENT_MAP_REL} is missing or unreadable`), {
      code: 'CLIENT_MAP_INVALID'
    });
  }
  let doc;
  try {
    doc = JSON.parse(raw.replace(/^\uFEFF/, ''));
  } catch {
    throw Object.assign(new Error(`CLIENT_MAP_INVALID: ${CLIENT_MAP_REL} is not valid JSON`), {
      code: 'CLIENT_MAP_INVALID'
    });
  }
  return validateClientMap(doc);
}
