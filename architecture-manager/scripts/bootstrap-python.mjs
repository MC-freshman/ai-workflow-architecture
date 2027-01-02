// Safe, idempotent Python bootstrap for a Sunmao workspace.
//
// Default mode is a dry-run plan (JSON only, zero writes). `--apply` creates
// <workspace>/.sunmao/venv from a probed Python >= 3.9 (WindowsApps aliases are
// rejected) and installs the hash-pinned lockfile inside that venv only. It
// never installs into or mutates the system Python and never fabricates hashes.
//
// usage: node scripts/bootstrap-python.mjs [--root <workspace>] [--lock <path>]
//        [--python <exe>] [--apply]
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptRoot = dirname(fileURLToPath(import.meta.url));
const PROBE_SCRIPT = "import json,sys; print(json.dumps({'version': list(sys.version_info[:3]), 'executable': sys.executable}))";
const VERIFY_SCRIPT = "import importlib.metadata as m,json,sys\nout={}\nfor name in json.loads(sys.argv[1]):\n    try: out[name]=m.version(name)\n    except m.PackageNotFoundError: out[name]=None\nprint(json.dumps(out))";
const MIN_PYTHON = [3, 9];
const LOCK_REQUIREMENT_RE = /^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;\\]+)/;
const HASH_RE = /--hash=sha256:([0-9a-f]{64})/gi;

export function isWindowsAppsPath(value) {
  return /[\\/]WindowsApps[\\/]/i.test(String(value ?? ''));
}

export function venvPythonPath(venvDir, platform = process.platform) {
  return platform === 'win32'
    ? join(venvDir, 'Scripts', 'python.exe')
    : join(venvDir, 'bin', 'python');
}

export function parseLockfile(text) {
  const logical = [];
  let pending = '';
  for (const rawLine of String(text ?? '').split(/\r?\n/)) {
    const trimmed = rawLine.trim();
    if (!trimmed || trimmed.startsWith('#')) {
      if (pending) { logical.push(pending); pending = ''; }
      continue;
    }
    if (trimmed.endsWith('\\')) {
      pending += `${trimmed.slice(0, -1)} `;
      continue;
    }
    pending += trimmed;
    logical.push(pending);
    pending = '';
  }
  if (pending) logical.push(pending);
  const requirements = [];
  let exactPins = true;
  for (const line of logical) {
    const match = line.match(LOCK_REQUIREMENT_RE);
    if (!match) { exactPins = false; continue; }
    const [, name, version] = match;
    const hashes = [...line.matchAll(HASH_RE)].map((item) => item[1]);
    requirements.push({ name, version, hashes, hashed: hashes.length > 0 });
  }
  return {
    requirements,
    exactPins: exactPins && requirements.length > 0,
    allHashed: requirements.length > 0 && requirements.every((item) => item.hashed)
  };
}

function candidateSpecs({ python, env }) {
  if (python) return [{ command: python, argsPrefix: [], source: 'explicit' }];
  const specs = [];
  if (env?.SUNMAO_PYTHON) specs.push({ command: env.SUNMAO_PYTHON, argsPrefix: [], source: 'env' });
  if (process.platform === 'win32') {
    specs.push({ command: 'python', argsPrefix: [], source: 'path' });
    specs.push({ command: 'python3', argsPrefix: [], source: 'path' });
    specs.push({ command: 'py', argsPrefix: ['-3'], source: 'launcher' });
  } else {
    specs.push({ command: 'python3', argsPrefix: [], source: 'path' });
    specs.push({ command: 'python', argsPrefix: [], source: 'path' });
  }
  return specs;
}

export function probePython({ python, spawn = spawnSync, env = process.env } = {}) {
  const probed = [];
  let selected = null;
  for (const spec of candidateSpecs({ python, env })) {
    const args = [...spec.argsPrefix, '-c', PROBE_SCRIPT];
    let run = null;
    try {
      run = spawn(spec.command, args, { encoding: 'utf8', windowsHide: true, timeout: 15000, env, shell: false });
    } catch (error) {
      probed.push({ command: spec.command, source: spec.source, ok: false, error: String(error?.message ?? error) });
      continue;
    }
    if (!run || run.error || run.status !== 0) {
      const error = run?.error ? String(run.error.code || run.error.message || run.error) : `exit-${run?.status ?? 'null'}`;
      probed.push({ command: spec.command, source: spec.source, ok: false, error });
      continue;
    }
    let doc = null;
    for (const line of String(run.stdout ?? '').split(/\r?\n/).reverse()) {
      const trimmed = line.trim();
      if (!trimmed.startsWith('{')) continue;
      try { doc = JSON.parse(trimmed); break; } catch { /* keep scanning */ }
    }
    if (!doc || !Array.isArray(doc.version) || doc.version.length < 2) {
      probed.push({ command: spec.command, source: spec.source, ok: false, error: 'PROBE_INVALID_OUTPUT' });
      continue;
    }
    const executable = String(doc.executable || spec.command);
    if (isWindowsAppsPath(spec.command) || isWindowsAppsPath(executable)) {
      probed.push({ command: spec.command, source: spec.source, ok: false, error: 'WINDOWSAPPS_ALIAS', executable });
      continue;
    }
    const versionParts = doc.version.map(Number);
    const version = versionParts.slice(0, 3).join('.');
    const versionOk = versionParts[0] > MIN_PYTHON[0]
      || (versionParts[0] === MIN_PYTHON[0] && versionParts[1] >= MIN_PYTHON[1]);
    if (!versionOk) {
      probed.push({ command: spec.command, source: spec.source, ok: false, error: 'PYTHON_TOO_OLD', version, executable });
      continue;
    }
    const info = {
      command: spec.command,
      argsPrefix: spec.argsPrefix,
      source: spec.source,
      executable,
      version,
      versionParts,
      ok: true
    };
    probed.push(info);
    if (!selected) selected = info;
  }
  return { selected, probed };
}

function loadLockfile(lockPath) {
  const info = {
    path: lockPath,
    exists: existsSync(lockPath),
    requirements: [],
    exactPins: false,
    allHashed: false,
    ok: false,
    error: null
  };
  if (!info.exists) {
    info.error = 'LOCKFILE_NOT_FOUND';
    return info;
  }
  let text;
  try {
    text = readFileSync(lockPath, 'utf8');
  } catch (error) {
    info.error = `LOCKFILE_UNREADABLE:${String(error?.code || error?.message || error)}`;
    return info;
  }
  const parsed = parseLockfile(text);
  Object.assign(info, parsed);
  if (!parsed.requirements.length) {
    info.error = 'LOCKFILE_EMPTY';
  } else if (!parsed.exactPins) {
    info.error = 'LOCKFILE_UNPINNED';
  } else if (!parsed.allHashed) {
    info.error = 'LOCKFILE_HASHES_MISSING';
  } else {
    info.ok = true;
  }
  return info;
}

function verifyArgs(requirements) {
  return ['-c', VERIFY_SCRIPT, JSON.stringify(requirements.map((item) => item.name))];
}

export function planPythonBootstrap({
  root,
  lockFile,
  python,
  spawn = spawnSync,
  env = process.env,
  platform = process.platform
} = {}) {
  const workspaceRoot = resolve(root || resolve(scriptRoot, '..', '..'));
  const lockPath = resolve(lockFile || join(workspaceRoot, 'tool', 'wf-runner', 'requirements.lock.txt'));
  const errors = [];
  if (!existsSync(workspaceRoot) || !statSync(workspaceRoot).isDirectory()) {
    errors.push({ code: 'ROOT_NOT_FOUND', message: `workspace root is not a directory: ${workspaceRoot}` });
  }
  const lock = loadLockfile(lockPath);
  if (lock.error) {
    errors.push({
      code: lock.error,
      message: lock.error === 'LOCKFILE_HASHES_MISSING'
        ? 'lockfile requirements are not pinned with sha256 --hash entries; refusing to fabricate hashes'
        : `lockfile invalid or missing: ${lockPath}`
    });
  }
  const probe = probePython({ python, spawn, env });
  if (!probe.selected) {
    const codes = new Set(probe.probed.map((item) => item.error));
    errors.push({
      code: codes.has('PYTHON_TOO_OLD') ? 'PYTHON_TOO_OLD' : 'PYTHON_NOT_FOUND',
      message: codes.has('WINDOWSAPPS_ALIAS') && probe.probed.every((item) => item.error === 'WINDOWSAPPS_ALIAS')
        ? 'only WindowsApps Python aliases were found; install a real Python >= 3.9'
        : `no usable Python >= ${MIN_PYTHON.join('.')} found`
    });
  }
  const venvDir = join(workspaceRoot, '.sunmao', 'venv');
  const venvPython = venvPythonPath(venvDir, platform);
  const venvExists = existsSync(venvPython);
  const actions = [];
  if (probe.selected) {
    actions.push({
      name: 'create-venv',
      status: venvExists ? 'skipped-venv-exists' : 'planned',
      command: venvExists ? null : probe.selected.executable,
      args: venvExists ? [] : [...probe.selected.argsPrefix, '-m', 'venv', venvDir]
    });
    actions.push({
      name: 'install-requirements',
      status: 'planned',
      command: venvPython,
      args: ['-m', 'pip', 'install', '--no-cache-dir', '--require-hashes', '-r', lockPath]
    });
    actions.push({
      name: 'verify-installed',
      status: 'planned',
      command: venvPython,
      args: verifyArgs(lock.requirements)
    });
  }
  const ok = errors.length === 0 && Boolean(probe.selected) && lock.ok;
  return {
    schema: 'sunmao-python-bootstrap-plan/v1',
    mode: 'dry-run',
    apply: false,
    ok,
    root: workspaceRoot,
    venvDir,
    venvExists,
    lockFile: lockPath,
    lock,
    python: {
      required: `>=${MIN_PYTHON.join('.')}`,
      selected: probe.selected,
      probed: probe.probed
    },
    actions,
    errors
  };
}

function runStep(step, spawn, options) {
  let run = null;
  try {
    run = spawn(step.command, step.args, {
      encoding: 'utf8',
      windowsHide: true,
      timeout: options.timeout ?? 600000,
      shell: false,
      env: options.env,
      cwd: options.cwd
    });
  } catch (error) {
    step.ok = false;
    step.exitCode = null;
    step.error = String(error?.message ?? error);
    return run;
  }
  const exitCode = Number.isInteger(run?.status) ? run.status : null;
  step.exitCode = exitCode;
  step.ok = !run?.error && exitCode === 0;
  if (run?.error) step.error = String(run.error.code || run.error.message || run.error);
  if (!step.ok) {
    step.stderr = String(run?.stderr ?? '').slice(0, 600);
    step.stdout = String(run?.stdout ?? '').slice(0, 600);
  }
  return run;
}

function parseVerifyOutput(stdout) {
  for (const line of String(stdout ?? '').split(/\r?\n/).reverse()) {
    const trimmed = line.trim();
    if (!trimmed.startsWith('{')) continue;
    try { return JSON.parse(trimmed); } catch { /* keep scanning */ }
  }
  return null;
}

export function applyPythonBootstrap({
  root,
  lockFile,
  python,
  spawn = spawnSync,
  env = process.env,
  platform = process.platform,
  timeout
} = {}) {
  const plan = planPythonBootstrap({ root, lockFile, python, spawn, env, platform });
  const report = {
    schema: 'sunmao-python-bootstrap/v1',
    mode: 'apply',
    apply: true,
    ok: false,
    root: plan.root,
    venvDir: plan.venvDir,
    lockFile: plan.lockFile,
    lock: plan.lock,
    python: plan.python,
    steps: [],
    installed: [],
    missing: [],
    exitCode: null,
    errors: [...plan.errors]
  };
  if (!plan.ok) {
    report.exitCode = 1;
    return report;
  }
  const selected = plan.python.selected;
  const stepEnv = { ...env, PYTHONDONTWRITEBYTECODE: '1', PIP_DISABLE_PIP_VERSION_CHECK: '1' };
  let venvPython = venvPythonPath(plan.venvDir, platform);
  if (!plan.venvExists) {
    mkdirSync(dirname(plan.venvDir), { recursive: true });
    const createStep = {
      name: 'create-venv',
      command: selected.executable,
      args: [...selected.argsPrefix, '-m', 'venv', plan.venvDir]
    };
    report.steps.push(createStep);
    runStep(createStep, spawn, { env: stepEnv, cwd: plan.root, timeout });
    if (!createStep.ok) {
      report.errors.push({ code: 'VENV_CREATE_FAILED', message: 'failed to create workspace venv', exitCode: createStep.exitCode, stderr: createStep.stderr ?? null });
      report.exitCode = createStep.exitCode ?? 1;
      return report;
    }
    if (!existsSync(venvPython)) {
      report.errors.push({ code: 'VENV_PYTHON_MISSING', message: `venv python not found after creation: ${venvPython}` });
      report.exitCode = 1;
      return report;
    }
  } else {
    report.steps.push({ name: 'create-venv', status: 'skipped-venv-exists', command: null, args: [], ok: true, exitCode: 0 });
  }

  const buildInstalled = (observed) => plan.lock.requirements.map((item) => {
    const actual = observed && Object.prototype.hasOwnProperty.call(observed, item.name) ? observed[item.name] : null;
    return { name: item.name, expected: item.version, version: actual, ok: actual === item.version };
  });

  const collectMissing = (installed) => installed.filter((item) => !item.ok)
    .map((item) => ({ name: item.name, expected: item.expected, actual: item.version }));

  if (plan.venvExists) {
    const verifyStep = { name: 'verify-installed', command: venvPython, args: verifyArgs(plan.lock.requirements) };
    report.steps.push(verifyStep);
    const verifyRun = runStep(verifyStep, spawn, { env: stepEnv, cwd: plan.root, timeout });
    const observed = verifyStep.ok ? parseVerifyOutput(verifyRun?.stdout) : null;
    const installed = buildInstalled(observed);
    if (verifyStep.ok && installed.every((item) => item.ok)) {
      report.installed = installed;
      report.ok = true;
      report.exitCode = 0;
      report.steps.push({ name: 'install-requirements', status: 'skipped-already-satisfied', command: null, args: [], ok: true, exitCode: 0 });
      return report;
    }
  }

  const installStep = {
    name: 'install-requirements',
    command: venvPython,
    args: ['-m', 'pip', 'install', '--no-cache-dir', '--require-hashes', '-r', plan.lockFile]
  };
  report.steps.push(installStep);
  runStep(installStep, spawn, { env: stepEnv, cwd: plan.root, timeout });
  if (!installStep.ok) {
    report.errors.push({ code: 'PIP_INSTALL_FAILED', message: 'pip install failed inside workspace venv', exitCode: installStep.exitCode, stderr: installStep.stderr ?? null });
    report.exitCode = installStep.exitCode ?? 1;
    return report;
  }

  const verifyStep = { name: 'verify-installed', command: venvPython, args: verifyArgs(plan.lock.requirements) };
  report.steps.push(verifyStep);
  const verifyRun = runStep(verifyStep, spawn, { env: stepEnv, cwd: plan.root, timeout });
  if (!verifyStep.ok) {
    report.errors.push({ code: 'VERIFY_FAILED', message: 'could not read installed versions from workspace venv', exitCode: verifyStep.exitCode });
    report.exitCode = verifyStep.exitCode ?? 1;
    return report;
  }
  const observed = parseVerifyOutput(verifyRun?.stdout);
  if (!observed || typeof observed !== 'object') {
    report.errors.push({ code: 'VERIFY_INVALID_OUTPUT', message: 'venv verification did not return JSON' });
    report.exitCode = 1;
    return report;
  }
  report.installed = buildInstalled(observed);
  report.missing = collectMissing(report.installed);
  if (report.missing.length) {
    report.errors.push({ code: 'INSTALLED_VERSION_MISMATCH', message: 'installed package versions do not match the lockfile', missing: report.missing });
    report.exitCode = 1;
    return report;
  }
  report.ok = true;
  report.exitCode = installStep.exitCode ?? 0;
  return report;
}

function parseCliArgs(argv) {
  const args = { root: null, lock: null, python: null, apply: false };
  for (let i = 0; i < argv.length; i += 1) {
    const item = argv[i];
    if (item === '--root') { args.root = argv[i + 1] || null; i += 1; if (!args.root) throw new Error('MISSING_INPUT: --root 需要目录路径'); }
    else if (item === '--lock') { args.lock = argv[i + 1] || null; i += 1; if (!args.lock) throw new Error('MISSING_INPUT: --lock 需要文件路径'); }
    else if (item === '--python') { args.python = argv[i + 1] || null; i += 1; if (!args.python) throw new Error('MISSING_INPUT: --python 需要解释器路径'); }
    else if (item === '--apply') args.apply = true;
    else throw new Error(`UNKNOWN_ARGUMENT: ${item}`);
  }
  return args;
}

function isMainModule() {
  if (!process.argv[1]) return false;
  try {
    const self = fileURLToPath(import.meta.url);
    const entry = resolve(process.argv[1]);
    return process.platform === 'win32' ? self.toLowerCase() === entry.toLowerCase() : self === entry;
  } catch {
    return false;
  }
}

function main() {
  try {
    const args = parseCliArgs(process.argv.slice(2));
    const options = { root: args.root || resolve(scriptRoot, '..', '..'), lockFile: args.lock || undefined, python: args.python || undefined };
    const report = args.apply ? applyPythonBootstrap(options) : planPythonBootstrap(options);
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    if (!report.ok) process.exitCode = 1;
  } catch (error) {
    process.stdout.write(`${JSON.stringify({ ok: false, error: 'INVALID_ARGUMENT', message: String(error?.message ?? error) }, null, 2)}\n`);
    process.exitCode = 1;
  }
}

if (isMainModule()) main();
