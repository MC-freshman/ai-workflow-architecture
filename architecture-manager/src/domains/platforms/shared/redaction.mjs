import { relative, resolve, sep } from 'node:path';
import { pathInside } from './path-safety.mjs';

export function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function pathTextPattern(target) {
  const trimmed = resolve(target).replace(/[\\/]+$/, '');
  const sepPattern = '(?:\\\\\\\\|\\\\/|\\\\|/)';
  if (!trimmed) return new RegExp(`${sepPattern}+`, 'g');
  if (/^[A-Za-z]:$/.test(trimmed)) {
    return new RegExp(`${escapeRegExp(trimmed)}${sepPattern}`, process.platform === 'win32' ? 'gi' : 'g');
  }
  const source = trimmed.split(/[\\/]+/).map((part) => escapeRegExp(part)).join(sepPattern);
  return new RegExp(source, process.platform === 'win32' ? 'gi' : 'g');
}

export function redactTextPath(text, target, replacement) {
  if (typeof text !== 'string' || !text || typeof target !== 'string' || !target) return text;
  return text.replace(pathTextPattern(target), replacement);
}

const SECRET_PATTERNS = [
  [/\b(Bearer)\s+[A-Za-z0-9._~+/=-]+/gi, '$1 [REDACTED]'],
  [/\b(password|passwd|secret|token|api[_-]?key|private[_-]?key|access[_-]?key)\b(\s*[:=]\s*)("[^"]*"|'[^']*'|[^\s,;]+)/gi, '$1$2[REDACTED]']
];

export function redactSecrets(text) {
  if (typeof text !== 'string' || !text) return text;
  let out = text;
  for (const [pattern, replacement] of SECRET_PATTERNS) out = out.replace(pattern, replacement);
  return out;
}

// QA-BOOT-08: strip absolute home/workspace prefixes and tokens from UI/log messages.
export function redactPaths(text, root, home) {
  if (typeof text !== 'string' || !text) return text;
  let out = redactSecrets(text);
  if (home) out = redactTextPath(out, home, '~');
  if (root) out = redactTextPath(out, root, '.');
  return out;
}

export function redactError(error, root, home) {
  if (!error || typeof error !== 'object') return error;
  const out = { ...error };
  if (error.code !== undefined && out.code === undefined) out.code = error.code;
  if (typeof error.message === 'string') out.message = redactPaths(error.message, root, home);
  if (error.cause && typeof error.cause === 'object') out.cause = redactError(error.cause, root, home);
  return out;
}

export function redactHome(absPath, home) {
  if (typeof absPath !== 'string' || !absPath) return absPath;
  const resolved = resolve(absPath);
  const base = resolve(home);
  const same = process.platform === 'win32' ? resolved.toLowerCase() === base.toLowerCase() : resolved === base;
  if (same) return '~';
  if (pathInside(resolved, base)) {
    return `~/${relative(base, resolved).split(sep).join('/')}`;
  }
  return resolved;
}
