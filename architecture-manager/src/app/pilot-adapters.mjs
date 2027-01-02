// V3 pilot adapters. These are real implementations, not fixtures: a run-lock reader supplied
// by the composition caller, the already-registered panel-runs-alt lazy loader, and a real local
// git write probe that commits and reverts its own temporary repository. They are only activated
// when the caller supplies them explicitly; app/module-overrides.json stays empty.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

function coded(code, message) {
  return Object.assign(new Error(message ? `${code}: ${message}` : code), { code });
}

function gitExecutable() {
  const candidates = [
    'C:\\Program Files\\Git\\cmd\\git.exe',
    'C:\\Program Files\\Git\\bin\\git.exe',
    'git'
  ];
  return candidates.find((candidate) => candidate === 'git' || existsSync(candidate)) || 'git';
}

function git(gitBinary, cwd, args, env = {}) {
  return execFileSync(gitBinary, args, {
    cwd,
    encoding: 'utf8',
    windowsHide: true,
    env: { ...process.env, ...env },
    stdio: ['ignore', 'pipe', 'pipe']
  }).trim();
}

export function createPilotAdapters({ runLockPath, writeRoot, gitBinary = gitExecutable(), summarizeRunLock, panelLoaders } = {}) {
  if (typeof runLockPath !== 'string' || !existsSync(runLockPath)) throw new Error('PILOT_RUN_LOCK_MISSING');
  if (typeof writeRoot !== 'string' || !writeRoot) throw new Error('PILOT_WRITE_ROOT_REQUIRED');
  if (typeof summarizeRunLock !== 'function') throw coded('PILOT_RUN_LOCK_READER_REQUIRED', 'summarizeRunLock must be supplied by the app composition');
  if (!panelLoaders || typeof panelLoaders !== 'object') throw coded('PILOT_PANEL_LOADERS_REQUIRED', 'panelLoaders must be supplied by the app composition');
  let runReads = 0;
  let panelReady = false;
  let writeReady = false;
  let writeProbe = null;

  const runsAltRead = {
    activate: () => { runReads += 1; },
    health: () => ({ ok: existsSync(runLockPath), code: 'runs-alt-read', reads: runReads }),
    read: () => summarizeRunLock(JSON.parse(readFileSync(runLockPath, 'utf8'))),
    deactivate: () => { runReads = 0; },
    dispose: () => {}
  };

  const panelRunsAlt = {
    activate: () => {
      panelReady = Boolean(panelLoaders['panel-runs-alt']?.load);
      if (!panelReady) throw new Error('PILOT_PANEL_LOADER_MISSING');
    },
    health: () => ({ ok: panelReady, code: 'panel-runs-alt-registered' }),
    deactivate: () => { panelReady = false; },
    dispose: () => {}
  };

  const gitAltWrite = {
    activate: () => {
      mkdirSync(writeRoot, { recursive: true });
      if (!existsSync(path.join(writeRoot, '.git'))) {
        git(gitBinary, writeRoot, ['init', '-q']);
        git(gitBinary, writeRoot, ['-c', 'user.name=Pilot', '-c', 'user.email=pilot@local', 'commit', '--allow-empty', '-q', '-m', 'pilot-base']);
      }
      writeReady = true;
    },
    health: () => ({ ok: writeReady, code: 'git-alt-write', git: git(gitBinary, writeRoot, ['--version']) }),
    probe: () => {
      const file = path.join(writeRoot, 'pilot-write.txt');
      writeFileSync(file, 'pilot-write-1\n', 'utf8');
      git(gitBinary, writeRoot, ['add', 'pilot-write.txt']);
      const base = git(gitBinary, writeRoot, ['rev-parse', 'HEAD']);
      git(gitBinary, writeRoot, ['-c', 'user.name=Pilot', '-c', 'user.email=pilot@local', 'commit', '-q', '-m', 'pilot-write']);
      const committed = git(gitBinary, writeRoot, ['rev-parse', 'HEAD']);
      const changed = readFileSync(file, 'utf8').includes('pilot-write-1');
      git(gitBinary, writeRoot, ['-c', 'user.name=Pilot', '-c', 'user.email=pilot@local', 'revert', '--no-edit', 'HEAD']);
      const reverted = git(gitBinary, writeRoot, ['rev-parse', 'HEAD']);
      const restored = !existsSync(file) || !readFileSync(file, 'utf8').includes('pilot-write-1');
      writeProbe = { ok: changed && restored && committed !== base && reverted !== committed, base, committed, reverted, changed, restored };
      return writeProbe;
    },
    deactivate: () => { writeReady = false; },
    dispose: () => {}
  };

  return {
    adapters: { 'runs-alt-read': runsAltRead, 'panel-runs-alt': panelRunsAlt, 'git-alt-write': gitAltWrite },
    getEvidence: () => ({ runReads, panelReady, writeReady, writeProbe })
  };
}
