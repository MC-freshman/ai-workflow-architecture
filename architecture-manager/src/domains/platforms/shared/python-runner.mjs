import { spawnSync } from 'node:child_process';
import { existsSync, realpathSync, statSync } from 'node:fs';
import { delimiter as pathDelimiter, join } from 'node:path';
import { HASH_RE } from './path-safety.mjs';
import { redactPaths } from './redaction.mjs';

export const PYTHON_PROBE_SOURCE = 'import importlib.util,json,sys;mods=["jsonschema","packaging"];miss=[m for m in mods if importlib.util.find_spec(m) is None];print(json.dumps({"executable":sys.executable,"version":list(sys.version_info[:3]),"missingDeps":miss}))';
export const PROBE_TIMEOUT_MS = 8000;
export const CHECK_TIMEOUT_MS = 60000;
export const APPLY_TIMEOUT_MS = 180000;

const PROBE_CACHE_TTL_MS = 60000;
const PROBE_CACHE_MAX = 32;
const probeCache = new Map();

export function normalizeVersion(value) {
  if (Array.isArray(value) && value.length >= 2) {
    const nums = value.map((item) => Number(item));
    if (nums.every((item) => Number.isFinite(item))) return nums.slice(0, 3);
  }
  if (typeof value === 'string') {
    const match = value.match(/(\d+)\.(\d+)(?:\.(\d+))?/);
    if (match) return [Number(match[1]), Number(match[2]), Number(match[3] || 0)];
  }
  if (value && typeof value === 'object' && Number.isFinite(Number(value.major))) {
    return [Number(value.major), Number(value.minor || 0), Number(value.micro || 0)];
  }
  return null;
}

export function versionRank(version) {
  if (!version) return null;
  const [major, minor] = version;
  return { supported: major > 3 || (major === 3 && minor >= 9), preferred: major > 3 || (major === 3 && minor >= 10) };
}

export function effectEnv(env) {
  const merged = {};
  const assign = (source) => {
    if (!source || typeof source !== 'object') return;
    for (const [key, value] of Object.entries(source)) {
      if (process.platform === 'win32' && key.toUpperCase() === 'PATH') {
        for (const existing of Object.keys(merged)) {
          if (existing.toUpperCase() === 'PATH') delete merged[existing];
        }
        merged.PATH = value;
      } else {
        merged[key] = value;
      }
    }
  };
  assign(process.env);
  assign(env);
  return merged;
}

export function isWindowsStorePythonAlias(exePath) {
  if (typeof exePath !== 'string' || !exePath) return false;
  const matches = (value) => {
    const normalized = String(value).replace(/\\/g, '/').toLowerCase();
    return /(^|\/)microsoft\/windowsapps(\/|$)/.test(normalized);
  };
  if (matches(exePath)) return true;
  try {
    return matches(realpathSync(exePath));
  } catch {
    return false;
  }
}

export function stripWindowsAppsPathValue(pathValue) {
  if (typeof pathValue !== 'string' || !pathValue) return pathValue;
  return pathValue
    .split(pathDelimiter)
    .filter((entry) => entry && !isWindowsStorePythonAlias(entry))
    .join(pathDelimiter);
}

export function cleanWindowsPathEnv(env) {
  const merged = effectEnv(env);
  if (process.platform !== 'win32') return merged;
  for (const key of Object.keys(merged)) {
    if (key.toUpperCase() === 'PATH' && typeof merged[key] === 'string') {
      merged[key] = stripWindowsAppsPathValue(merged[key]);
    }
  }
  return merged;
}

export function pathEntries(env) {
  const merged = effectEnv(env);
  for (const key of Object.keys(merged)) {
    if (key.toUpperCase() === 'PATH' && typeof merged[key] === 'string') {
      return merged[key].split(pathDelimiter).filter(Boolean);
    }
  }
  return [];
}

export function probePythonCandidate(command, prefixArgs, env) {
  if (isWindowsStorePythonAlias(command)) return null;
  let result;
  try {
    result = spawnSync(command, [...prefixArgs, '-B', '-c', PYTHON_PROBE_SOURCE], {
      env,
      encoding: 'utf8',
      timeout: PROBE_TIMEOUT_MS,
      maxBuffer: 1024 * 1024,
      windowsHide: true,
      shell: false
    });
  } catch {
    return null;
  }
  if (result.error || result.status !== 0) return null;
  const lines = String(result.stdout || '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    if (!lines[i].startsWith('{')) continue;
    try {
      const doc = JSON.parse(lines[i]);
      if (!doc || typeof doc.executable !== 'string' || !doc.executable) continue;
      if (isWindowsStorePythonAlias(doc.executable)) continue;
      let info;
      try {
        info = statSync(doc.executable);
      } catch {
        continue;
      }
      if (!info.isFile()) continue;
      const version = normalizeVersion(doc.version);
      if (!version) continue;
      const missingDeps = Array.isArray(doc.missingDeps) ? doc.missingDeps.filter((item) => typeof item === 'string' && item) : [];
      const rank = versionRank(version);
      return {
        executable: doc.executable,
        version,
        versionString: version.join('.'),
        supported: rank.supported,
        preferred: rank.preferred,
        depsOk: missingDeps.length === 0,
        missingDeps
      };
    } catch {
      // try previous line
    }
  }
  return null;
}

function statStamp(absPath) {
  try {
    const info = statSync(absPath);
    return `${info.isDirectory() ? 'd' : 'f'}:${info.mtimeMs}:${info.size}`;
  } catch {
    return 'missing';
  }
}

function probeCacheKey(env, merged) {
  const parts = [`platform=${process.platform}`];
  const raw = env && typeof env === 'object' ? env : {};
  for (const [key, value] of Object.entries(raw)) {
    const upper = key.toUpperCase();
    if (upper === 'PYTHON' || upper === 'PYTHON3') {
      const text = typeof value === 'string' ? value : String(value);
      parts.push(`${upper}=${text}|${statStamp(text)}`);
    }
  }
  let pathValue = '';
  for (const [key, value] of Object.entries(merged)) {
    if (key.toUpperCase() === 'PATH' && typeof value === 'string') {
      pathValue = value;
      break;
    }
  }
  parts.push(`PATH=${pathValue}`);
  for (const entry of pathValue.split(pathDelimiter).filter(Boolean)) {
    parts.push(`DIR=${entry}|${statStamp(entry)}`);
  }
  parts.sort();
  return parts.join('\u0000');
}

export function clearPythonProbeCache() {
  probeCache.clear();
}

export function probePython({ env = {}, cache = true } = {}) {
  const merged = cleanWindowsPathEnv(env);
  const cacheKey = cache ? probeCacheKey(env, merged) : null;
  if (cacheKey) {
    const hit = probeCache.get(cacheKey);
    if (hit && Date.now() - hit.at < PROBE_CACHE_TTL_MS) return hit.value;
  }
  const runs = [];
  for (const key of Object.keys(env || {})) {
    if (key.toUpperCase() === 'PYTHON' || key.toUpperCase() === 'PYTHON3') {
      const value = env[key];
      if (typeof value === 'string' && value.trim()) runs.push([value.trim(), []]);
    }
  }
  if (process.platform === 'win32') {
    runs.push(['py', ['-3']], ['python', []], ['python3', []]);
    for (const dir of pathEntries(merged)) {
      if (isWindowsStorePythonAlias(dir)) continue;
      for (const name of ['python.exe', 'python3.exe', 'python', 'python3']) {
        const candidate = join(dir, name);
        try {
          if (existsSync(candidate) && statSync(candidate).isFile() && !isWindowsStorePythonAlias(candidate)) {
            runs.push([candidate, []]);
          }
        } catch {
          // ignore unreadable PATH candidate
        }
      }
    }
  } else {
    runs.push(['python3', []], ['python', []]);
  }
  const seen = new Set();
  const candidates = [];
  for (const [command, prefixArgs] of runs) {
    const key = `${command}\u0000${prefixArgs.join(' ')}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const found = probePythonCandidate(command, prefixArgs, merged);
    if (!found) continue;
    const duplicate = candidates.some((item) => (process.platform === 'win32'
      ? item.executable.toLowerCase() === found.executable.toLowerCase()
      : item.executable === found.executable));
    if (duplicate) continue;
    candidates.push(found);
  }
  const chosen = candidates.find((item) => item.depsOk && item.preferred)
    || candidates.find((item) => item.depsOk && item.supported)
    || candidates.find((item) => item.preferred)
    || candidates.find((item) => item.supported)
    || candidates[0]
    || null;
  let result;
  if (!chosen) {
    result = {
      found: false,
      executable: null,
      version: null,
      versionString: null,
      supported: false,
      preferred: false,
      candidates: [],
      reason: '未在本机 PATH 或 PYTHON/PYTHON3 中找到 Python'
    };
  } else {
    const missingNote = Array.isArray(chosen.missingDeps) && chosen.missingDeps.length
      ? `缺少依赖：${chosen.missingDeps.join(', ')}`
      : null;
    result = {
      found: true,
      executable: chosen.executable,
      version: chosen.version,
      versionString: chosen.versionString,
      supported: chosen.supported,
      preferred: chosen.preferred,
      candidates,
      reason: !chosen.supported
        ? `Python ${chosen.versionString} 低于最低要求 3.9（建议 3.10+）`
        : missingNote
    };
  }
  if (cacheKey) {
    if (probeCache.size >= PROBE_CACHE_MAX) {
      const oldest = probeCache.keys().next().value;
      if (oldest !== undefined) probeCache.delete(oldest);
    }
    probeCache.set(cacheKey, { at: Date.now(), value: result });
  }
  return result;
}

export function resolvePythonBin({ env = process.env, cache = true } = {}) {
  const probe = probePython({ env, cache });
  return probe.found && probe.executable ? probe.executable : 'python';
}

export function pythonEnv(root, home) {
  return cleanWindowsPathEnv({
    AI_ROOT: root,
    PYTHONUTF8: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    HOME: home,
    USERPROFILE: home
  });
}

export function parseLastJson(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  try { return JSON.parse(raw); } catch { /* fall through to last line scan */ }
  const lines = raw.split(/\r?\n/);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const line = lines[i].trim();
    if (!line.startsWith('{')) continue;
    try { return JSON.parse(line); } catch { /* continue */ }
  }
  return null;
}

export function runPythonScript(root, home, pythonBin, scriptRel, args, { input, timeout, envExtra, maxBuffer = 16 * 1024 * 1024 } = {}) {
  const script = join(root, ...scriptRel.split('/'));
  if (!existsSync(script)) return { spawnError: `MISSING_SCRIPT: ${scriptRel}` };
  const baseEnv = pythonEnv(root, home);
  const env = envExtra && typeof envExtra === 'object' && Object.keys(envExtra).length
    ? cleanWindowsPathEnv({ ...baseEnv, ...envExtra })
    : baseEnv;
  const result = spawnSync(pythonBin, ['-B', script, ...args], {
    cwd: root,
    env,
    encoding: 'utf8',
    timeout,
    maxBuffer,
    windowsHide: true,
    shell: false,
    ...(input !== undefined ? { input } : {})
  });
  if (result.error) {
    const code = result.error.code === 'ETIMEDOUT' ? 'TIMEOUT' : (result.error.code || 'SPAWN_FAILED');
    return {
      error: result.error,
      spawnError: redactPaths(`${code}: ${result.error.message || result.error}`, root, home),
      status: result.status ?? null
    };
  }
  return { status: result.status, stdout: result.stdout, stderr: result.stderr };
}

export function runJsonPython(root, home, pythonBin, scriptRel, args, options = {}) {
  const run = runPythonScript(root, home, pythonBin, scriptRel, args, options);
  if (run.spawnError) return run;
  return { status: run.status, doc: parseLastJson(run.stdout), stdout: run.stdout, stderr: run.stderr };
}

export function runBridgeCheck(root, home, pythonBin, shellId) {
  const run = runJsonPython(root, home, pythonBin, 'tool/environment-bridge/bridge.py', ['upgrade-check', '--shell', shellId], { timeout: CHECK_TIMEOUT_MS });
  if (run.spawnError) return { ok: false, error: { code: 'BRIDGE_SPAWN_FAILED', message: redactPaths(run.spawnError, root, home) } };
  const envelope = run.doc;
  if (!envelope || envelope.schema !== 'ai-bridge-result/v1') {
    return { ok: false, error: { code: 'BRIDGE_RESPONSE_INVALID', message: `upgrade-check 输出不合法（退出码 ${run.status}）` } };
  }
  if (envelope.ok !== true) {
    return {
      ok: false,
      envelope,
      error: {
        code: envelope.machine?.error?.code || envelope.error?.code || 'UPGRADE_CHECK_FAILED',
        message: redactPaths(envelope.machine?.error?.message || envelope.humanSummary || 'upgrade-check 被拒绝', root, home)
      }
    };
  }
  const machine = envelope.machine;
  if (!machine || machine.shellId !== shellId || machine.verb !== 'upgrade-apply'
    || !HASH_RE.test(machine.to?.sourceSha256 || '') || !HASH_RE.test(machine.to?.rendererSha256 || '')) {
    return { ok: false, envelope, error: { code: 'BRIDGE_PREVIEW_INVALID', message: 'upgrade-check 计划缺少完整源/渲染哈希' } };
  }
  return { ok: true, envelope };
}

export function runBridgeApply(root, home, pythonBin, shellId, previewEnvelope, { retireShadows = false } = {}) {
  const to = previewEnvelope.machine.to;
  const args = ['upgrade-apply', '--shell', shellId, '--source', to.sourceSha256, '--renderer', to.rendererSha256];
  if (retireShadows) args.push('--retire-shadows');
  const run = runJsonPython(root, home, pythonBin, 'tool/environment-bridge/bridge.py', args, {
    input: JSON.stringify(previewEnvelope),
    timeout: APPLY_TIMEOUT_MS
  });
  if (run.spawnError) return { ok: false, error: { code: 'BRIDGE_APPLY_FAILED', message: redactPaths(run.spawnError, root, home) } };
  const envelope = run.doc;
  if (!envelope || envelope.schema !== 'ai-bridge-result/v1') {
    return { ok: false, error: { code: 'BRIDGE_APPLY_FAILED', message: `upgrade-apply 输出不合法（退出码 ${run.status}）` } };
  }
  const ok = envelope.ok === true && envelope.machine?.ok !== false;
  if (!ok) {
    return {
      ok: false,
      error: {
        code: envelope.machine?.error?.code || envelope.error?.code || 'BRIDGE_APPLY_FAILED',
        message: redactPaths(envelope.machine?.error?.message || envelope.humanSummary || 'upgrade-apply 被拒绝', root, home)
      }
    };
  }
  return { ok: true, envelope, status: typeof envelope.machine?.status === 'string' ? envelope.machine.status : 'in-sync' };
}
