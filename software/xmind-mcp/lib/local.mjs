// Local XMind installation discovery, launching and .xmind file scanning (Windows-first).
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawn } from 'node:child_process';
import { fail, clamp, normalizePath, log } from './util.mjs';
import { readXmind } from './xmind.mjs';
import { sheetSummary } from './model.mjs';

const KNOWN = [
  String.raw`E:\电子取证软件\软件包\02 常用软件工具\07 流程图工具\Xmind\XMind\XMind.exe`,
  String.raw`C:\Program Files\XMind\XMind.exe`,
  String.raw`C:\Program Files (x86)\XMind\XMind.exe`,
  String.raw`C:\Program Files\XMind 8\XMind.exe`,
  String.raw`C:\Program Files (x86)\XMind 8\XMind.exe`,
  String.raw`C:\Program Files\XMind\XMind 8\XMind.exe`,
];

function candidates() {
  const out = [];
  if (process.env.XMIND_EXE) out.push(process.env.XMIND_EXE);
  out.push(...KNOWN);
  const local = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  out.push(path.join(local, 'Programs', 'XMind', 'XMind.exe'));
  out.push(path.join(local, 'XMind', 'XMind.exe'));
  out.push(path.join(os.homedir(), 'Desktop', 'XMind.exe'));
  return out;
}

export function locateXmind() {
  const checked = [];
  for (const c of candidates()) {
    const abs = normalizePath(c);
    const exists = fs.existsSync(abs);
    checked.push({ path: abs, exists });
    if (!exists) continue;
    const dir = path.dirname(abs);
    let version = null, edition = null;
    try {
      const artifacts = fs.readFileSync(path.join(dir, 'artifacts.xml'), 'utf8');
      const m = /id="org\.xmind\.[^"]*"\s+version="([^"]+)"/.exec(artifacts) || /version="(3\.|8\.|2\.)[^"]*"/.exec(artifacts);
      if (m) version = m[1];
    } catch { /* optional */ }
    try {
      const readme = fs.readFileSync(path.join(dir, 'readme.txt'), 'utf8');
      const v = /XMind\s*(?:v)?([0-9]+(?:\.[0-9]+)?(?:\.[0-9]+)?)/i.exec(readme);
      if (v) edition = v[0];
    } catch { /* optional */ }
    // XMind 8 (Eclipse RCP) ships plugins/, configuration/, jre/ -> legacy content.xml format
    const isLegacy = fs.existsSync(path.join(dir, 'plugins')) && fs.existsSync(path.join(dir, 'configuration'));
    return {
      found: true, exe: abs, installDir: dir, version, edition,
      guessedGeneration: isLegacy ? 'XMind 8 / legacy content.xml' : 'XMind 2020+ / content.json',
      legacyFormatPreferred: isLegacy,
      ini: fs.existsSync(path.join(dir, 'XMind.ini')) ? path.join(dir, 'XMind.ini') : null,
      checked,
    };
  }
  return { found: false, exe: null, checked, hint: 'Set XMIND_EXE to the absolute path of XMind.exe' };
}

/** Launch the desktop app with a file. Uses async spawn (spawnSync is blocked in agent process trees). */
export function launchXmind(file = null, { exeOverride = null } = {}) {
  const info = exeOverride ? { found: true, exe: normalizePath(exeOverride) } : locateXmind();
  if (!info.found || !fs.existsSync(info.exe)) fail('XMIND_NOT_FOUND', 'XMind.exe was not found on this machine', { hint: 'Set XMIND_EXE', checked: info.checked });
  let target = null;
  if (file) {
    target = normalizePath(file);
    if (!fs.existsSync(target)) fail('FILE_NOT_FOUND', `Cannot open: ${target}`, { path: target });
  }
  // Strip host-injected variables: CLI/GUI apps may try to bind the host service-proxy port.
  const env = {};
  for (const [k, v] of Object.entries(process.env)) if (!/^(CODEBUDDY_|SERVER__|CLAUDE_|WB_)/.test(k)) env[k] = v;
  const args = target ? [target] : [];
  try {
    const child = spawn(info.exe, args, { cwd: path.dirname(info.exe), env, detached: true, stdio: 'ignore', windowsHide: false });
    child.on('error', e => log(`XMind spawn error: ${e.message}`));
    child.unref();
    return { launched: true, exe: info.exe, file: target, pid: child.pid ?? null, note: 'Launched detached; GUI availability depends on the desktop session.' };
  } catch (e) {
    fail('LAUNCH_FAILED', `Cannot launch XMind: ${e.message}`, { exe: info.exe });
  }
}

const SKIP = new Set(['node_modules', '.git', '.svn', '$RECYCLE.BIN', 'System Volume Information', 'AppData', '__pycache__', '.workbuddy', 'dist', 'build']);

/** Recursively find local .xmind files, optionally with a lightweight summary. */
export function scanLocal(root, { max = 100, depth = 6, summarize = false } = {}) {
  const start = normalizePath(root || process.cwd());
  if (!fs.existsSync(start)) fail('DIR_NOT_FOUND', `Directory not found: ${start}`, { path: start });
  const limit = clamp(max, 1, 1000, 100);
  const maxDepth = clamp(depth, 0, 12, 6);
  const stat = fs.statSync(start);
  const files = [];
  const walkDir = (dir, d) => {
    if (files.length >= limit || d > maxDepth) return;
    let names;
    try { names = fs.readdirSync(dir); } catch { return; }
    for (const n of names) {
      if (files.length >= limit) break;
      if (SKIP.has(n)) continue;
      const p = path.join(dir, n);
      let st;
      try { st = fs.statSync(p); } catch { continue; }
      if (st.isDirectory()) walkDir(p, d + 1);
      else if (st.isFile() && /\.xmind$/i.test(n)) files.push({ path: p, bytes: st.size, mtime: st.mtime.toISOString() });
    }
  };
  if (stat.isFile() && /\.xmind$/i.test(start)) files.push({ path: start, bytes: stat.size, mtime: stat.mtime.toISOString() });
  else if (stat.isDirectory()) walkDir(start, 0);
  if (summarize) {
    for (const f of files) {
      try {
        const p = readXmind(f.path);
        f.format = p.meta.format;
        f.sheets = p.model.sheets.map((s, i) => sheetSummary(s, i));
      } catch (e) { f.error = `${e.code || 'READ_FAILED'}: ${e.message}`; }
    }
  }
  return { root: start, count: files.length, limit, truncated: files.length >= limit, summarize, files };
}
