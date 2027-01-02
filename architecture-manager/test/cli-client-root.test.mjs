import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync
} from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const TEST_DIR = dirname(fileURLToPath(import.meta.url));
const MANAGER = resolve(TEST_DIR, '..');
const REPO = resolve(MANAGER, '..');
const CLIENT = join(MANAGER, 'src', 'runtime', 'cli_client.py');

const PROBE = `import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('cli_client_probe', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
sys.modules['cli_client_probe'] = mod
try:
    spec.loader.exec_module(mod)
    print(json.dumps({'ok': True, 'root': str(mod._repo_root())}))
except Exception as exc:
    message = str(exc)
    print(json.dumps({'ok': False, 'code': message.split(':', 1)[0], 'message': message}))
`;

function snapshot(root) {
  const out = {};
  const walk = (dir) => {
    for (const name of readdirSync(dir).sort()) {
      const abs = join(dir, name);
      const st = statSync(abs);
      if (st.isDirectory()) walk(abs);
      else out[abs.slice(root.length + 1)] = readFileSync(abs).toString('hex');
    }
  };
  walk(root);
  return out;
}

function makeOtherRoot() {
  const base = mkdtempSync(join(tmpdir(), 'cli-client-root-'));
  const other = join(base, 'other_root');
  for (const marker of ['tool', 'agent', 'software']) mkdirSync(join(other, marker), { recursive: true });
  const sentinel = join(other, 'tool', 'sentinel.txt');
  writeFileSync(sentinel, 'SENTINEL-UNTOUCHED\n');
  return { base, other, sentinel };
}

function probe(extraEnv) {
  const env = { ...process.env, PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1', ...extraEnv };
  if (!('AI_ROOT' in extraEnv)) delete env.AI_ROOT;
  const proc = spawnSync('python', ['-B', '-c', PROBE, CLIENT], { encoding: 'utf8', env, windowsHide: true });
  assert.ifError(proc.error);
  return JSON.parse(proc.stdout.trim().split('\n').pop());
}

const norm = (value) => (process.platform === 'win32' ? value.toLowerCase() : value);

test('cli_client prefers script workspace root when AI_ROOT is unset or equal', () => {
  const unset = probe({});
  assert.equal(unset.ok, true, JSON.stringify(unset));
  assert.equal(norm(unset.root), norm(REPO));
  const same = probe({ AI_ROOT: REPO });
  assert.equal(same.ok, true, JSON.stringify(same));
  assert.equal(norm(same.root), norm(REPO));
});

test('cli_client fails fast with ROOT_CONFLICT on mismatched AI_ROOT without touching the other root', () => {
  const { base, other, sentinel } = makeOtherRoot();
  try {
    const before = snapshot(other);
    const out = probe({ AI_ROOT: other });
    assert.equal(out.ok, false, JSON.stringify(out));
    assert.equal(out.code, 'ROOT_CONFLICT');
    assert.match(out.message, /refusing cross-workspace access/);
    assert.equal(readFileSync(sentinel, 'utf8'), 'SENTINEL-UNTOUCHED\n');
    assert.deepEqual(snapshot(other), before);
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});

test('cli_client reports structured ROOT_NOT_FOUND for an invalid AI_ROOT', () => {
  const base = mkdtempSync(join(tmpdir(), 'cli-client-root-'));
  try {
    const missing = join(base, 'not-a-workspace');
    mkdirSync(missing, { recursive: true });
    const out = probe({ AI_ROOT: missing });
    assert.equal(out.ok, false, JSON.stringify(out));
    assert.equal(out.code, 'ROOT_NOT_FOUND');
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});
