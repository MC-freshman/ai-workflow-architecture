// Read-only artifact reader for the run graph panel (方案 P3). Returns the sealed
// output.json of one stage attempt, with path-escape guards and a 2 MB text ceiling.
// Never writes; never follows a link out of the run's evidence directory.
import { createHash } from 'node:crypto';
import { readFileSync, realpathSync, statSync } from 'node:fs';
import { join, sep } from 'node:path';
import { parseJson } from '../../core/json.mjs';

const STAGE_ID_PATTERN = /^[A-Z][A-Z0-9_]{1,31}$/;
const MAX_TEXT_BYTES = 2 * 1024 * 1024;

function fail(code) {
  throw Object.assign(new Error(code), { code });
}

export function readRunArtifact({ workspaceRoot, platformId, runId, stageId, attempt } = {}) {
  if (!workspaceRoot || !platformId || !runId || !stageId || attempt === undefined || attempt === null) {
    fail('RUN_ARTIFACT_INPUT_REQUIRED');
  }
  if (typeof runId !== 'string' || /[\\/]/.test(runId) || runId.includes('..')) fail('RUN_ARTIFACT_PATH_ESCAPE');
  if (typeof stageId !== 'string' || !STAGE_ID_PATTERN.test(stageId)) fail('RUN_ARTIFACT_PATH_ESCAPE');
  if (!Number.isInteger(attempt) || attempt < 1) fail('RUN_ARTIFACT_PATH_ESCAPE');

  const runRoot = join(workspaceRoot, platformId, 'runtime', 'runs', runId);
  const base = join(runRoot, 'evidence', stageId, String(attempt));
  const target = join(base, 'output.json');
  let baseReal;
  let targetReal;
  try {
    baseReal = realpathSync(base);
    targetReal = realpathSync(target);
  } catch {
    fail('RUN_ARTIFACT_NOT_FOUND');
  }
  if (!targetReal.startsWith(baseReal + sep)) fail('RUN_ARTIFACT_PATH_ESCAPE');
  let size;
  try {
    size = statSync(targetReal).size;
  } catch {
    fail('RUN_ARTIFACT_NOT_FOUND');
  }
  const relativePath = `evidence/${stageId}/${attempt}/output.json`;
  const sha256 = createHash('sha256').update(readFileSync(targetReal)).digest('hex');
  const header = { path: relativePath, sha256, size, mediaType: 'json' };
  if (size > MAX_TEXT_BYTES) return { ...header, text: null, truncated: true };
  const raw = readFileSync(targetReal, 'utf8');
  return { ...header, text: raw, truncated: false, parsed: safeParse(raw) };
}

function safeParse(raw) {
  try {
    return parseJson(raw);
  } catch {
    return null;
  }
}
