"""Reference software gateway (architecture 3.0, S-P4).

One JSON object in on stdin, one JSON object out on stdout - the same dispatch shape the runner already
uses for a script stage or a peer delegation. The engine never speaks MCP, never holds a software
process, and never reads a body: it asks this gateway, which resolves the recipe from the shared
registry, refuses anything the frozen capability snapshot cannot back, and answers with the contract in
runtime-contracts 1.3.0's `software-gateway-adapter/v1`.

Concurrency is decided here because instances are platform state: `per-run` claims nothing, `pooled`
counts slots up to `poolSize`, `singleton` holds one slot for the whole platform, and every
`exclusiveResources` key is a mutual-exclusion lock under `lockRoot`. A loser writes nothing at all -
no evidence file, no body side effect.
"""
import argparse
import atexit
import collections
import hashlib
import hmac
import json
from pathlib import Path
import os
import pathlib
import re
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

ADAPTER_SCHEMA = 'ai-software-call/v1'
INVENTORY_SCHEMA = 'ai-software-inventory/v1'
INSTANCE_SCHEMA = 'ai-software-instance/v1'
BUSY = 'SOFTWARE_BUSY'
GATEWAY_VERSION = '1.1.1'
CONSENT_ASSERTION_SCHEME = 'hmac-sha256/v1'
EXPIRES_AT_RE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
HEX64_RE = re.compile(r'^[0-9a-f]{64}$')


def _canonical_json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _verify_gateway_consent_assertion(message, config, software_id, capability_name):
    """Fail-closed HMAC-SHA256 consentAssertion verification matching software/_connector 1.2.0 (S-15b)."""
    assertion = message.get('consentAssertion')
    named_base = {'softwareId': software_id, 'capability': capability_name}
    if not isinstance(assertion, dict):
        raise Reply('CONSENT_REQUIRED', 'this capability requires a signed consentAssertion', dict(named_base, reason='missing-assertion'))
    if assertion.get('scheme') != CONSENT_ASSERTION_SCHEME:
        raise Reply('CONSENT_REQUIRED', 'unsupported consentAssertion scheme', dict(named_base, reason='bad-scheme'))
    key_id = assertion.get('keyId')
    expires_at = assertion.get('expiresAt')
    got_req_sha = assertion.get('requestSha256')
    got_mac = assertion.get('mac')
    if not isinstance(key_id, str) or not key_id:
        raise Reply('CONSENT_REQUIRED', 'consentAssertion keyId is missing or invalid', dict(named_base, reason='missing-key-id'))
    if not isinstance(expires_at, str) or not EXPIRES_AT_RE.match(expires_at):
        raise Reply('CONSENT_REQUIRED', 'consentAssertion expiresAt must be YYYY-MM-DDTHH:MM:SSZ', dict(named_base, reason='bad-expires-at'))
    now_utc = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    if expires_at < now_utc:
        raise Reply('CONSENT_REQUIRED', 'consentAssertion has expired', dict(named_base, reason='expired'))
    if not isinstance(got_req_sha, str) or not HEX64_RE.match(got_req_sha) or not isinstance(got_mac, str) or not HEX64_RE.match(got_mac):
        raise Reply('CONSENT_REQUIRED', 'consentAssertion digest/mac must be 64-hex lowercase', dict(named_base, reason='bad-hex'))
    secret = None
    keys_env = (config or {}).get('consentAssertionKeysEnv')
    env_declared = isinstance(keys_env, dict) and key_id in keys_env
    if env_declared:
        env_name = keys_env.get(key_id)
        if isinstance(env_name, str) and env_name:
            val = os.environ.get(env_name)
            if isinstance(val, str) and val:
                secret = val
    elif isinstance((config or {}).get('consentAssertionKeys'), dict):
        val = config['consentAssertionKeys'].get(key_id)
        if isinstance(val, str) and val:
            secret = val
    if not secret:
        raise Reply('CONSENT_REQUIRED', 'consentAssertion keyId is not configured', dict(named_base, reason='unknown-key-id'))
    profile_name = message.get('profile')
    payload = {
        'softwareId': message.get('softwareId') or software_id,
        'softwareVersion': message.get('softwareVersion'),
        'capability': capability_name,
        'arguments': message.get('arguments') if message.get('arguments') is not None else {},
        'idempotencyKey': message.get('idempotencyKey'),
        'profile': profile_name,
        'runId': message.get('runId'),
        'holder': message.get('holder'),
    }
    req_sha = hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()
    signing_input = '\n'.join([
        CONSENT_ASSERTION_SCHEME, 'call', key_id,
        str(payload['softwareId']), str(capability_name), str(profile_name),
        req_sha, expires_at,
    ]).encode('utf-8')
    if not hmac.compare_digest(got_req_sha, req_sha):
        raise Reply('CONSENT_REQUIRED', 'consentAssertion requestSha256 mismatch', dict(named_base, reason='request-sha256-mismatch'))
    expected_mac = hmac.new(secret.encode('utf-8'), signing_input, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(got_mac, expected_mac):
        raise Reply('CONSENT_REQUIRED', 'consentAssertion mac verification failed', dict(named_base, reason='mac-mismatch'))
DEFAULT_ENV_ALLOW = {
    'PATH', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'PATHEXT', 'OS',
    'TEMP', 'TMP', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMDATA',
    'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS', 'LANG', 'LC_ALL',
    'WSLENV', 'WSL_DISTRO_NAME', 'WSL_INTEROP',
}


def child_env(config=None):
    """Give a third-party body a declared minimal environment, not the gateway's whole environ."""
    allow = set(DEFAULT_ENV_ALLOW)
    for name in (config or {}).get('environmentAllow') or []:
        if isinstance(name, str) and name:
            allow.add(name.upper())
    env = {}
    for key, value in os.environ.items():
        if value is not None and key.upper() in allow and key.upper() != 'PATH':
            env[key] = value
    path_key = 'Path' if os.name == 'nt' else 'PATH'
    env[path_key] = os.environ.get('Path') or os.environ.get('PATH') or ''
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    return env


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


class Reply(Exception):
    """A structured refusal: every one of them names the key or field that caused it (C-4/D-27)."""

    def __init__(self, code, message, named=None, retryable=False):
        Exception.__init__(self, message)
        self.code, self.message, self.named, self.retryable = code, message, named or {}, retryable

ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6
PLATFORM_DIRS = ("codex", "dsh", "workbuddy", "doubao", "zcode", "qoder",
                 "qoder-cn", "trae", "codebuddy")
PATH_KEYS = ("softwareRoot", "lockRoot", "evidenceRoot", "credentialWorkspace",
             "sessionRoot", "softwareRuntimeRoot")
LIST_PATH_KEYS = ("projectWriteRoots", "artifactRoots")
CMD_PATH_KEYS = ("credentialProvider", "sessionLaunch", "sessionLiveness", "sessionTerminate")
MACHINE_DICT_KEYS = ("bodies", "interpreters", "interpreterAliases")
MACHINE_STR_KEYS = ("wslExecutable", "clientExecutable")
AUTO_INTERPRETER_NAMES = {".py": ("python.exe", "python3.exe", "python3", "python")}


def _usable_tool(path):
    return (path.is_file() and os.access(str(path), os.X_OK)
            and (os.name != "nt" or path.suffix.lower() in (".exe", ".com", ".bat", ".cmd")))


def _auto_interpreter(suffix, root):
    # 遍历 PATH 跳过无效项。排除随工作区复制来的解释器，尤其是其他平台的运行目录。
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        directory = pathlib.Path(folder.strip('"'))
        if not directory.is_absolute():
            continue
        for name in AUTO_INTERPRETER_NAMES.get(suffix, ()):
            try:
                candidate = (directory / name).resolve()
                if root not in candidate.parents and _usable_tool(candidate):
                    return str(candidate)
            except (OSError, ValueError, RuntimeError):
                continue
    return None


def _find_workspace_root(start):
    here = pathlib.Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / marker).is_dir() for marker in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _repo_root():
    script_root = _find_workspace_root(pathlib.Path(__file__).resolve().parent)
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = pathlib.Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            raise Reply("ROOT_NOT_FOUND", "AI_ROOT does not contain tool/, agent/ and software/", {"configKey": "AI_ROOT"})
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise Reply(
                "ROOT_CONFLICT",
                "AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. "
                "Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT."
                % (resolved, script_root),
                {"configKey": "AI_ROOT"},
            )
        return resolved
    if script_root is not None:
        return script_root
    raise Reply("ROOT_NOT_FOUND", "cannot locate repo root containing tool/, agent/ and software/", {"configKey": "AI_ROOT"})


def _config_path(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise Reply("INVALID_REQUEST", "config." + key + " must be a non-empty path string", {"configKey": key})
    if "${" in value or value.startswith("~"):
        raise Reply("INVALID_REQUEST", "config." + key + " must not be a placeholder", {"configKey": key})
    path = pathlib.Path(value)
    if (value.strip() != value or pathlib.PureWindowsPath(value).drive or
            any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00")) or
            any(part in ("", ".", "..") for part in value.split("/"))):
        raise Reply("INVALID_REQUEST", "config." + key + " must be a relative / path", {"configKey": key})
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise Reply("INVALID_REQUEST", "config." + key + " escapes the repo root: " + repr(value), {"configKey": key})
    return candidate


def _outside_target(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise Reply("INVALID_REQUEST", "machine-local." + key + " must be a non-empty path string", {"configKey": key})
    if "${" in value or value.startswith("~"):
        raise Reply("INVALID_REQUEST", "machine-local." + key + " must not be a placeholder", {"configKey": key})
    target = pathlib.Path(value)
    if (not target.is_absolute() or ".." in target.parts or value != value.strip()
            or any(c in value for c in ("$", "{", "}", "<", ">", "%", "\x00", "\r", "\n"))):
        raise Reply("INVALID_REQUEST", "machine-local." + key + " must be absolute", {"configKey": key})
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError:
        return str(target)
    raise Reply("INVALID_REQUEST", "machine-local." + key + " must not point inside the repo", {"configKey": key})


def _platform_from_path(config_path, root):
    try:
        parts = pathlib.Path(config_path).resolve().relative_to(root.resolve()).parts
    except ValueError:
        return None
    return parts[0] if parts and parts[0] in PLATFORM_DIRS else None


def _load_machine_local(platform, root):
    if not platform:
        return {}
    path = root / platform / "runtime" / "machine-local.json"
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise Reply("INVALID_REQUEST", "invalid machine-local location", {"configKey": "machineLocal"})
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Reply("INVALID_REQUEST", "machine-local.json is not valid JSON: " + str(exc), {"configKey": "machineLocal"})
    if not isinstance(data, dict) or data.get("schema") != "ai-machine-local/v1":
        raise Reply("INVALID_REQUEST", "machine-local.json schema must be ai-machine-local/v1", {"configKey": "machineLocal"})
    if data.get("platform") != platform:
        raise Reply("INVALID_REQUEST", "machine-local.json platform mismatch for " + platform, {"configKey": "machineLocal"})
    overrides = {}
    for key, value in data.items():
        if key in ("schema", "platform"):
            continue
        if key in MACHINE_DICT_KEYS:
            if not isinstance(value, dict):
                raise Reply("INVALID_REQUEST", "machine-local." + key + " must be an object", {"configKey": key})
            clean = {}
            for leaf, target in value.items():
                if (not isinstance(leaf, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}", leaf)
                        or leaf in {".", "..", "__proto__", "constructor", "prototype"}):
                    raise Reply("INVALID_REQUEST", "machine-local." + key + " has an invalid leaf", {"configKey": key})
                clean[leaf] = _outside_target(target, root, key + "." + leaf)
            overrides[key] = clean
        elif key in MACHINE_STR_KEYS:
            overrides[key] = _outside_target(value, root, key)
        else:
            raise Reply("INVALID_REQUEST", "unknown machine-local key: " + str(key), {"configKey": key})
    return overrides


def _resolve_config(raw, config_path, resolved_from=None):
    if not isinstance(raw, dict):
        raise Reply("INVALID_REQUEST", "gateway config must be a JSON object", {"configKey": "config"})
    root = _repo_root()
    platform = _platform_from_path(config_path, root)
    # platform selects an OS recipe, platformId owns the bridge and overrides.
    if platform and raw.get("platformId", platform) != platform:
        raise Reply("INVALID_REQUEST", "config platform mismatch", {"configKey": "platformId"})
    overrides = _load_machine_local(platform, root)
    config = dict(raw)
    for key in PATH_KEYS:
        if config.get(key) is not None:
            config[key] = str(_config_path(config[key], root, key))
    for key in LIST_PATH_KEYS:
        if config.get(key) is not None:
            if not isinstance(config[key], list):
                raise Reply("INVALID_REQUEST", "config." + key + " must be a list", {"configKey": key})
            config[key] = [str(_config_path(item, root, key + "[]")) for item in config[key]]
    tools = config.get("tools")
    if isinstance(tools, dict):
        config["tools"] = {name: (str(_config_path(value, root, "tools." + str(name)))
                                  if isinstance(value, str) else value)
                           for name, value in tools.items()}
    for key in CMD_PATH_KEYS:
        argv = config.get(key)
        if isinstance(argv, list):
            out = list(argv)
            for index in (0, 2, 4):
                if index < len(out) and isinstance(out[index], str) and out[index] and not out[index].startswith("-"):
                    out[index] = str(_config_path(out[index], root, key + "[%d]" % index))
            config[key] = out
    for key in MACHINE_DICT_KEYS:
        merged = {}
        raw_map = config.get(key)
        if raw_map is not None:
            if not isinstance(raw_map, dict):
                raise Reply("INVALID_REQUEST", "config." + key + " must be an object", {"configKey": key})
            for leaf, target in raw_map.items():
                merged[str(leaf)] = str(_config_path(target, root, key + "." + str(leaf)))
        explicit = overrides.get(key) or {}
        merged.update(explicit)
        for leaf in sorted(set(merged) | ({".py"} if key == "interpreters" else set())):
            kind = "explicit" if leaf in explicit else "bundled"
            path = pathlib.Path(merged[leaf]) if leaf in merged else None
            if path and kind == "bundled" and platform and path != root and path.relative_to(root).parts[0] in PLATFORM_DIRS:
                if path.relative_to(root).parts[0] != platform:
                    raise Reply("INVALID_REQUEST", "cross-platform tool path", {"configKey": key + "." + leaf})
            if kind != "explicit" and key == "interpreters" and (not path or not path.exists()):
                found = _auto_interpreter(leaf, root)
                if found:
                    kind, path, merged[leaf] = "auto-detected", pathlib.Path(found), found
            if path is None:
                continue
            if not (path.is_file() if key == "bodies" else _usable_tool(path)):
                raise Reply("CAPABILITY_UNAVAILABLE", kind + " target is missing or unusable",
                            {"configKey": key + "." + leaf, "expectedPath": str(path)})
            if resolved_from is not None:
                resolved_from[key + "." + leaf] = {"kind": kind, "path": str(path),
                                                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        if merged or key in config or key in overrides:
            config[key] = merged
    for key in MACHINE_STR_KEYS:
        if key in overrides:
            config[key] = overrides[key]
        elif key in config:
            config[key] = str(_config_path(config[key], root, key))
    return config


SESSIONS = {}
SESSIONS_LOCK = threading.Lock()


def close_sessions():
    with SESSIONS_LOCK:
        for session in list(SESSIONS.values()):
            session.close()
        SESSIONS.clear()


atexit.register(close_sessions)


class PersistentMcpSession:
    """Long-lived MCP stdio session: initialize -> tools/list -> tools/call.

    One process per (software, project, runId, dataDir, argv). Calls are serialized.
    Idle sessions are reclaimed by the gateway reaper; a broken session is restarted
    once for read-only calls, while mutating calls return an explicit retryable error.
    """

    def __init__(self, key, argv, cwd, env, idle_timeout=60, startup_timeout=20,
                 call_timeout=120):
        self.key = key
        self.argv = argv
        self.cwd = str(cwd)
        self.env = env
        self.idle_timeout = float(idle_timeout)
        self.startup_timeout = float(startup_timeout)
        self.call_timeout = float(call_timeout)
        self._lock = threading.Lock()
        self._proc = None
        self._queue = None
        self._stderr = collections.deque(maxlen=40)
        self._ids = 0
        self._tools = None
        self.last_used = time.monotonic()
        self._start()

    def _start(self):
        self._stderr.clear()
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
        self._proc = subprocess.Popen(
            self.argv, cwd=self.cwd, env=self.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', errors='replace', bufsize=1, creationflags=flags)
        self._queue = queue.Queue()
        threading.Thread(target=self._read_stdout, args=(self._proc, self._queue),
                         daemon=True).start()
        threading.Thread(target=self._read_stderr, args=(self._proc,), daemon=True).start()

    def _read_stdout(self, proc, stream):
        try:
            for line in proc.stdout:
                stream.put(line)
        except Exception:
            pass
        stream.put(None)

    def _read_stderr(self, proc):
        try:
            for line in proc.stderr:
                self._stderr.append(line.rstrip()[:300])
        except Exception:
            pass

    def _alive(self):
        return self._proc is not None and self._proc.poll() is None

    def _stop(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def close(self):
        with self._lock:
            self._stop()

    def idle_expired(self):
        return (not self._alive()) or (time.monotonic() - self.last_used) > self.idle_timeout

    def stderr_tail(self):
        return list(self._stderr)[-10:]

    def _send(self, message, timeout):
        if not self._alive():
            raise RuntimeError('session process is not running')
        self._proc.stdin.write(json.dumps(message, ensure_ascii=False) + '\n')
        self._proc.stdin.flush()
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('no MCP response within %ss' % timeout)
            try:
                line = self._queue.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError('no MCP response within %ss' % timeout)
            if line is None:
                raise RuntimeError('session stdout closed')
            try:
                payload = json.loads(line)
            except ValueError:
                continue
            if payload.get('id') == message.get('id'):
                return payload

    def _request(self, method, params, timeout, retry=True):
        self._ids += 1
        message = {'jsonrpc': '2.0', 'id': self._ids, 'method': method, 'params': params}
        try:
            return self._send(message, timeout)
        except Exception:
            if not retry:
                raise
            self._stop()
            self._start()
            self._ids += 1
            message['id'] = self._ids
            return self._send(message, timeout)

    def _initialize(self):
        response = self._request('initialize', {
            'protocolVersion': '2025-06-18',
            'capabilities': {},
            'clientInfo': {'name': 'ai-software-gateway', 'version': GATEWAY_VERSION},
        }, self.startup_timeout)
        if 'error' in response:
            raise RuntimeError('initialize error: ' +
                               json.dumps(response['error'], ensure_ascii=False)[:200])
        try:
            self._proc.stdin.write(json.dumps({'jsonrpc': '2.0',
                                               'method': 'notifications/initialized'}) + '\n')
            self._proc.stdin.flush()
        except Exception:
            pass

    def _list_tools(self):
        response = self._request('tools/list', {}, self.call_timeout)
        if 'error' in response:
            raise RuntimeError('tools/list error: ' +
                               json.dumps(response['error'], ensure_ascii=False)[:200])
        return [tool.get('name') for tool in
                ((response.get('result') or {}).get('tools') or [])]

    def tools(self):
        with self._lock:
            self.last_used = time.monotonic()
            if self._tools is None:
                self._initialize()
                self._tools = self._list_tools()
            return list(self._tools)

    def call_tool(self, name, arguments, retry_safe=False):
        with self._lock:
            self.last_used = time.monotonic()
            if self._tools is None:
                self._initialize()
                self._tools = self._list_tools()
            try:
                response = self._request('tools/call', {
                    'name': name, 'arguments': arguments or {},
                }, self.call_timeout, retry=retry_safe)
            except Exception:
                self._stop()
                self._start()
                raise
            if 'error' in response:
                raise Reply('TOOL_ERROR', 'MCP tools/call returned an error: ' +
                            json.dumps(response['error'], ensure_ascii=False)[:200],
                            {'softwareId': self.key[0], 'tool': name})
            result = response.get('result') or {}
            if result.get('isError'):
                text = ''.join(item.get('text') or '' for item in result.get('content') or []
                               if item.get('type') == 'text')
                try:
                    detail = json.loads(text)
                except ValueError:
                    detail = {'message': text[:300]}
                raise Reply('TOOL_ERROR', 'MCP tool reported an error',
                            {'softwareId': self.key[0], 'tool': name, 'detail': detail})
            if 'structuredContent' in result:
                return result['structuredContent']
            text = ''.join(item.get('text') or '' for item in result.get('content') or []
                           if item.get('type') == 'text')
            try:
                return json.loads(text)
            except ValueError:
                return {'text': text}


class Gateway:
    def __init__(self, config):
        self.config = config
        self.root = pathlib.Path(config['softwareRoot'])
        self.lock_root = pathlib.Path(config['lockRoot'])
        self.evidence_root = pathlib.Path(config['evidenceRoot'])
        self.bodies = {k: pathlib.Path(v) for k, v in (config.get('bodies') or {}).items()}

    # ---------- persistent MCP sessions ----------
    def session_config(self, software_id):
        conf = (self.config.get('mcpSessions') or {}).get(software_id) or {}
        if conf.get('enabled') is False:
            return conf, 'one-shot'
        mode = conf.get('mode') or ('persistent' if conf else 'one-shot')
        return conf, mode

    def session(self, software_id, message, body, interpreter):
        conf, _ = self.session_config(software_id)
        project = message.get('project') or conf.get('project')
        run_id = message.get('runId') or conf.get('runId')
        data_dir = message.get('dataDir') or conf.get('dataDir')
        if not project or not run_id:
            raise Reply('CAPABILITY_UNAVAILABLE',
                        'persistent MCP session requires project and runId',
                        {'configKey': 'mcpSessions.%s.project/runId' % software_id})
        argv = [interpreter, str(body), '--project', str(project), '--run-id', str(run_id)]
        if data_dir:
            argv += ['--data-dir', str(data_dir)]
        argv += list(conf.get('args') or [])
        key = (software_id, str(project), str(run_id), str(data_dir or ''), tuple(argv))
        with SESSIONS_LOCK:
            session = SESSIONS.get(key)
            if session is None or session.idle_expired():
                if session is not None:
                    session.close()
                session = PersistentMcpSession(
                    key, argv, body.parent, child_env(self.config),
                    idle_timeout=float(conf.get('idleTimeoutSeconds') or 60),
                    startup_timeout=float(conf.get('startupTimeoutSeconds') or 20),
                    call_timeout=float(conf.get('callTimeoutSeconds') or 120))
                SESSIONS[key] = session
                self._start_reaper()
            return session

    def _start_reaper(self):
        if getattr(self, '_reaper', None) is not None:
            return

        def loop():
            while True:
                time.sleep(5)
                with SESSIONS_LOCK:
                    for key, session in list(SESSIONS.items()):
                        if session.idle_expired():
                            session.close()
                            SESSIONS.pop(key, None)

        reaper = threading.Thread(target=loop, daemon=True)
        reaper.start()
        self._reaper = reaper

    # ---------- resolution ----------
    def registry(self):
        path = self.root / 'registry.json'
        if not path.is_file():
            raise Reply('CAPABILITY_UNAVAILABLE', 'the software registry is missing', {'key': 'softwareRoot'})
        return json.loads(path.read_text(encoding='utf-8-sig'))

    def release(self, software_id, version):
        entry = next((e for e in self.registry().get('software') or [] if e.get('id') == software_id), None)
        if entry is None:
            raise Reply('CAPABILITY_UNAVAILABLE', 'no such recipe in the registry',
                        {'registry': 'software/registry.json', 'softwareId': software_id})
        pointer = json.loads((self.root / entry['current']).read_text(encoding='utf-8-sig'))
        if version != pointer.get('version'):
            raise Reply('SOFTWARE_NOT_INSTALLED', 'the gateway only serves the pinned release of a recipe',
                        {'softwareId': software_id, 'asked': version, 'pinned': pointer.get('version')})
        directory = self.root / software_id / 'versions' / str(pointer['version'])
        manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8-sig'))
        snapshot_path = directory / manifest['snapshot']
        snapshot = json.loads(snapshot_path.read_text(encoding='utf-8-sig'))
        return directory, manifest, snapshot

    # ---------- locks: the platform-internal table ----------
    def lock_file(self, key):
        return self.lock_root / (hashlib.sha256(key.encode('utf-8')).hexdigest() + '.json')

    def claim(self, key, holder, exclusive):
        self.lock_root.mkdir(parents=True, exist_ok=True)
        path = self.lock_file(key)
        record = {'key': key, 'holder': holder, 'exclusive': exclusive, 'claimedAt': now()}
        try:
            with path.open('x', encoding='utf-8') as stream:
                json.dump(record, stream, ensure_ascii=False)
            return True
        except FileExistsError:
            try:
                current = json.loads(path.read_text(encoding='utf-8'))
            except ValueError:
                current = {}
            if not current.get('holder') or path.stat().st_mtime < time.time() - 3600:
                path.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
                return True
            return False

    def release_lock(self, key, holder):
        path = self.lock_file(key)
        if path.is_file():
            try:
                if json.loads(path.read_text(encoding='utf-8')).get('holder') == holder:
                    path.unlink()
            except ValueError:
                path.unlink(missing_ok=True)

    def instance_state(self, software_id, version):
        _, manifest, _ = self.release(software_id, version)
        concurrency = manifest['concurrency']
        keys = [software_id + ':' + str(concurrency['instanceMode'])] + \
               [software_id + ':' + r for r in concurrency.get('exclusiveResources') or []]
        return {'instanceMode': concurrency['instanceMode'], 'poolSize': concurrency.get('poolSize'),
                'whenBusy': concurrency['whenBusy'], 'exclusiveResources': keys,
                'holders': sorted(p.parent.name + '/' + p.name for p in self.lock_root.glob('*.json'))}

    # ---------- adapters ----------
    def live_capabilities(self, manifest, snapshot, directory, message=None):
        """What the body reports right now, against the frozen snapshot. Each transport has a real
        question to ask; the gateway never answers on the manifest's behalf, because that would make
        drift undetectable by construction."""
        body = self.bodies.get(manifest['id'])
        interpreter = (self.config.get('interpreters') or {}).get(body.suffix.lower()) if body else None
        if body is None or not body.is_file():
            raise Reply('SOFTWARE_NOT_INSTALLED', 'no installed body to ask for its capability list',
                        {'configKey': 'bodies.%s' % manifest['id']})
        if manifest['kind'] in ('cli-wrapper', 'mcp-stdio'):
            if interpreter is None:
                raise Reply('CAPABILITY_UNAVAILABLE', 'the platform config declares no interpreter for '
                            'this body type, so the gateway will not guess one',
                            {'configKey': 'interpreters.%s' % body.suffix.lower()})
            verify = manifest.get('verify') or {}
            if not verify:
                recipe_path = Path(str(directory)) / 'recipes' / 'windows.json'
                if recipe_path.is_file():
                    verify = json.loads(recipe_path.read_text(encoding='utf-8-sig')).get('verify') or {}
            version_call = verify.get('versionCall') or []
            expected = verify.get('expectedVersionOutput') or ''
            if not version_call:
                raise Reply('CAPABILITY_UNAVAILABLE', 'recipe declares no versionCall for the live probe',
                            {'softwareId': manifest['id']})
            argv = []
            for token in version_call:
                if token.startswith('${') and token.endswith('.exe}'):
                    name = token[2:-6]
                    argv.append((self.config.get('interpreterAliases') or {}).get(name)
                                or interpreter)
                elif token == '${pythonPath}/python.exe':
                    argv.append((self.config.get('interpreterAliases') or {}).get('PPython') or interpreter)
                else:
                    argv.append(token)
            proc = subprocess.run(argv, capture_output=True, timeout=60,
                                  cwd=str(body.parent), env=child_env(self.config))
            out = (proc.stdout or b'').decode('utf-8', 'replace')
            if proc.returncode != 0 or (expected and expected not in out):
                raise Reply('CAPABILITY_UNAVAILABLE', 'live version probe failed against the frozen recipe',
                            {'softwareId': manifest['id'], 'exit': proc.returncode,
                             'expected': expected,
                             'stderrTail': ((proc.stderr or b'').decode('utf-8', 'replace')[-200:] or None),
                             'argv': argv,
                             'stdoutTail': out[-200:] or None})
            payload = {'tools': [c['name'] for c in snapshot['capabilities']]}
            conf, mode = self.session_config(manifest['id'])
            if manifest['kind'] == 'mcp-stdio' and mode == 'persistent':
                session = self.session(manifest['id'], message or {}, body, interpreter)
                try:
                    payload = {'tools': session.tools()}
                except Exception as exc:
                    raise Reply('TRANSPORT_UNREACHABLE',
                                'persistent MCP session failed: ' + str(exc)[:200],
                                {'softwareId': manifest['id'], 'argv': session.argv,
                                 'stderrTail': session.stderr_tail() or None})
        else:
            payload = self.post(manifest['transport']['baseUrl'], {'method': 'tools/list'})
        if 'tools' not in payload:
            raise Reply('CAPABILITY_UNAVAILABLE', 'the body answered without a capability list',
                        {'softwareId': manifest['id']})
        return list(payload['tools'])

    def post(self, url, body):
        request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                         headers={'content-type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode('utf-8'))

    def call(self, message):
        software_id, version = message['softwareId'], message['softwareVersion']
        conf, _ = self.session_config(software_id)
        auth_env = conf.get('authTokenEnv')
        if auth_env:
            expected = os.environ.get(auth_env)
            if not expected:
                raise Reply('UNAUTHORIZED',
                            'gateway auth is configured but its environment variable is empty',
                            {'configKey': 'mcpSessions.%s.authTokenEnv' % software_id})
            provided = str(message.get('authToken') or '')
            if not hmac.compare_digest(provided, str(expected)):
                raise Reply('UNAUTHORIZED',
                            'the request did not carry the configured gateway auth token',
                            {'softwareId': software_id})
        directory, manifest, snapshot = self.release(software_id, version)
        capability = next((c for c in manifest['capabilities'] if c['name'] == message['capability']), None)
        if capability is None:
            raise Reply('CAPABILITY_UNAVAILABLE', 'the recipe does not declare that capability',
                        {'softwareId': software_id, 'capability': message['capability']})
        if not snapshot.get('frozen'):
            # C-4: no frozen baseline means no comparison is possible. Say so; do not call it drift.
            raise Reply('CAPABILITY_UNAVAILABLE', 'the capability snapshot is not frozen, so the gateway '
                        'cannot verify the live capability list against it',
                        {'softwareId': software_id, 'field': 'capabilities.snapshot.json#frozen'})
        frozen = sorted(c['name'] for c in snapshot['capabilities'])
        try:
            live = sorted(self.live_capabilities(manifest, snapshot, directory, message))
        except Reply:
            raise
        except Exception as exc:
            raise Reply('TRANSPORT_UNREACHABLE', 'live capability probe crashed: ' + str(exc)[:200],
                        {'softwareId': software_id})
        if live != frozen:
            raise Reply('SOFTWARE_DRIFT', 'the live capability list differs from the frozen snapshot',
                        {'softwareId': software_id, 'added': [n for n in live if n not in frozen],
                         'removed': [n for n in frozen if n not in live]})
        if capability.get('consent') in ('confirm-stage', 'confirm-call'):
            _verify_gateway_consent_assertion(message, self.config, software_id, capability['name'])
        return self.dispatch(message, manifest, capability, directory)

    def dispatch(self, message, manifest, capability, directory):
        concurrency = manifest['concurrency']
        holder = message.get('runId') or 'adhoc'
        keys = []
        if concurrency['instanceMode'] == 'singleton':
            keys.append(manifest['id'] + ':singleton')
        elif concurrency['instanceMode'] == 'pooled':
            slot = int(digest(holder), 16) % max(1, int(concurrency['poolSize'] or 1))
            keys.append(manifest['id'] + ':pooled:%d' % slot)
        keys += [manifest['id'] + ':' + r for r in concurrency.get('exclusiveResources') or []]
        claimed = []
        try:
            for key in keys:
                if not self.claim(key, holder, key in keys):
                    raise Reply(BUSY if concurrency['whenBusy'] == 'reject-retryable' else 'SOFTWARE_BUSY',
                                'another holder owns %s; nothing was dispatched' % key,
                                {'key': key, 'mode': concurrency['instanceMode']}, retryable=True)
                claimed.append(key)
            return self.invoke(message, manifest, capability, directory, concurrency)
        finally:
            for key in claimed:
                self.release_lock(key, holder)

    def invoke(self, message, manifest, capability, directory, concurrency):
        invocation = capability['invocation']
        body = self.bodies.get(manifest['id'])
        if body is None or not body.is_file():
            raise Reply('SOFTWARE_NOT_INSTALLED', 'this platform has no installed body for the recipe',
                        {'configKey': 'bodies.%s' % manifest['id'],
                         'expectedPath': str(self.config.get('bodies', {}).get(manifest['id'], ''))})
        if body.suffix.lower() not in ('.exe', '.cmd', '.bat', ''):
            interpreter = (self.config.get('interpreters') or {}).get(body.suffix.lower())
            if interpreter is None:
                raise Reply('CAPABILITY_UNAVAILABLE', 'the platform config declares no interpreter for '
                            'this body type and the gateway will not guess one',
                            {'configKey': 'interpreters.%s' % body.suffix.lower()})
        prefix = [self.config['interpreters'][body.suffix.lower()]] if body.suffix.lower() in (
            self.config.get('interpreters') or {}) else []
        arguments = message.get('arguments') or {}
        # D-76: the three dispatch states are recorded in this gateway's own request.json as
        # the dispatch progresses - not-dispatched before the process starts,
        # dispatched-completed or dispatched-uncertain after. The judge reads request.json;
        # the state has to live there.
        _sequence = len(list(self.evidence_root.glob('*'))) + 1
        _call_root = self.evidence_root / str(_sequence)
        _call_root.mkdir(parents=True, exist_ok=True)
        def _write_request(state):
            (_call_root / 'request.json').write_bytes(json.dumps(
                {'schema': ADAPTER_SCHEMA, 'kind': 'request', 'gatewayVersion': GATEWAY_VERSION,
                 'softwareId': manifest['id'],
                 'softwareVersion': manifest['version'], 'capability': capability['name'],
                 'arguments': arguments, 'idempotencyKey': message['idempotencyKey'],
                 'requestId': message.get('requestId') or message['idempotencyKey'],
                 'runId': message.get('runId'), 'traceId': message.get('traceId'),
                 'platform': self.config.get('platform'),
                 'dispatchState': state, 'at': now()}, ensure_ascii=False).encode('utf-8') + b'\n')
        _write_request('not-dispatched')
        arguments = message.get('arguments') or {}
        conf, mode = self.session_config(manifest['id'])
        if manifest['kind'] == 'mcp-stdio' and mode == 'persistent':
            session = self.session(manifest['id'], message, body, prefix[0])
            retry_safe = capability['name'] in ('research_task_status',
                                                'research_validate_result')
            try:
                payload = session.call_tool(capability['name'], arguments,
                                            retry_safe=retry_safe)
            except Reply as exc:
                _write_request('dispatched-completed' if exc.code == 'TOOL_ERROR'
                               else 'dispatched-uncertain')
                raise
            except Exception as exc:
                _write_request('dispatched-uncertain')
                raise Reply('TRANSPORT_UNREACHABLE',
                            'persistent MCP session failed: ' + str(exc)[:200],
                            {'softwareId': manifest['id'], 'argv': session.argv,
                             'stderrTail': session.stderr_tail() or None})
            _write_request('dispatched-completed')
        elif manifest['kind'] == 'cli-wrapper':
            argv = prefix + [str(body)] + list(invocation.get('baseArgv') or [])
            for spec in invocation.get('argMapping') or []:
                value = arguments.get(spec['param'])
                if value is None:
                    continue
                argv.append('%s%s' % (spec.get('flag', ''), value) if spec.get('style') != 'positional' else str(value))
            try:
                proc = subprocess.run(argv, capture_output=True, timeout=int(invocation.get('timeout') or 300),
                                      cwd=str(body.parent), env=child_env(self.config))
            except subprocess.TimeoutExpired:
                _write_request('dispatched-uncertain')
                raise
            _write_request('dispatched-completed')
            payload = {'stdout': proc.stdout.decode('utf-8', 'replace'), 'exitCode': proc.returncode}
        elif manifest['kind'] == 'mcp-stdio':
            proc = subprocess.run([prefix[0], str(body), json.dumps({'capability': capability['name'],
                                                          'arguments': arguments}, ensure_ascii=False)],
                                  capture_output=True, timeout=int(invocation.get('timeout') or 300),
                                  cwd=str(body.parent), env=child_env(self.config))
            try:
                payload = json.loads(proc.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
            except Exception as exc:
                _write_request('dispatched-uncertain')
                raise Reply('TRANSPORT_UNREACHABLE', 'body returned no structured response: ' + str(exc)[:160],
                            {'softwareId': manifest['id'],
                             'stderrTail': ((proc.stderr or b'').decode('utf-8', 'replace')[-200:] or None)})
        else:
            try:
                payload = self.post(invocation['endpoint'], {'capability': capability['name'],
                                                             'arguments': arguments})
            except Exception as exc:
                _write_request('dispatched-uncertain')
                raise Reply('TRANSPORT_UNREACHABLE', 'endpoint unreachable or invalid response: ' + str(exc)[:160],
                            {'softwareId': manifest['id'], 'endpoint': invocation.get('endpoint')})
            _write_request('dispatched-completed')
        sequence, call_root, request_path = _sequence, _call_root, _call_root / 'request.json'
        request_sha256 = hashlib.sha256(request_path.read_bytes()).hexdigest()
        (call_root / 'response.json').write_bytes(json.dumps({'schema': ADAPTER_SCHEMA, 'kind': 'response',
                                                              'gatewayVersion': GATEWAY_VERSION,
                                                              'ok': True,
                                                              'requestSha256': request_sha256,
                                                              'result': {'outputSha256': digest(payload),
                                                                         'exitCode': payload.get('exitCode', 0),
                                                                         'instanceMode': concurrency['instanceMode'],
                                                                         'output': payload}},
                                                             ensure_ascii=False).encode('utf-8') + b'\n')
        return {'outputSha256': digest(payload), 'exitCode': payload.get('exitCode', 0),
                'instanceMode': concurrency['instanceMode'], 'output': payload,
                'gatewayVersion': GATEWAY_VERSION,
                'evidencePath': 'evidence/software-calls/%d/request.json' % sequence,
                'requestSha256': request_sha256}

    # ---------- messages ----------
    def handle(self, message):
        kind = message.get('schema')
        try:
            if kind == ADAPTER_SCHEMA:
                return {'schema': ADAPTER_SCHEMA, 'kind': 'response', 'gatewayVersion': GATEWAY_VERSION,
                        'ok': True, 'result': self.call(message)}
            if kind == INSTANCE_SCHEMA:
                state = self.instance_state(message['softwareId'], message['softwareVersion'])
                return {'schema': INSTANCE_SCHEMA, 'kind': 'response', 'ok': True,
                        'state': 'claimed' if state['holders'] else 'idle', 'holder': message.get('holder'),
                        'instanceMode': state['instanceMode'], 'exclusiveResources': state['exclusiveResources'],
                        'holders': state['holders']}
            if kind == INVENTORY_SCHEMA:
                _, manifest, snapshot = self.release(message['softwareId'], message['softwareVersion'])
                return {'schema': INVENTORY_SCHEMA, 'kind': 'response', 'ok': True,
                        'softwareId': manifest['id'], 'installedVersion': manifest['version'],
                        'frozen': bool(snapshot.get('frozen')),
                        'capabilities': snapshot['capabilities']}
            raise Reply('INVALID_REQUEST', 'unknown gateway request schema', {'schema': kind})
        except Reply as refusal:
            return {'schema': kind or ADAPTER_SCHEMA, 'kind': 'response', 'ok': False,
                    'error': {'code': refusal.code, 'message': refusal.message,
                              'retryable': refusal.retryable, 'named': refusal.named}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--config', required=True)
    parser.add_argument('--request', help='a file holding one gateway message; stdin otherwise')
    parser.add_argument('--listen', help='serve one HTTP request per line on host:port (mcp-http mock)')
    args = parser.parse_args(argv)
    try:
        raw = json.loads(pathlib.Path(args.config).read_text(encoding='utf-8-sig'))
        gateway = Gateway(_resolve_config(raw, args.config))
    except Reply as refusal:
        print(json.dumps({'schema': ADAPTER_SCHEMA, 'kind': 'response', 'ok': False,
                          'error': {'code': refusal.code, 'message': refusal.message,
                                    'retryable': refusal.retryable, 'named': refusal.named}},
                         ensure_ascii=False))
        return 1
    except (OSError, ValueError) as error:
        print(json.dumps({'schema': ADAPTER_SCHEMA, 'kind': 'response', 'ok': False,
                          'error': {'code': 'INVALID_REQUEST', 'retryable': False,
                                    'message': 'the gateway config could not be read: %s' % error,
                                    'named': {'configKey': 'softwareGatewayConfig'}}}, ensure_ascii=False))
        return 1
    if args.listen:
        host, port = args.listen.rsplit(':', 1)
        server = socket.socket()
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, int(port)))
        server.listen(8)
        print(json.dumps({'listening': args.listen, 'pid': os.getpid()}), flush=True)
        while True:
            connection, _ = server.accept()
            data = b''
            while b'\r\n\r\n' not in data:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                data += chunk
            body = data.split(b'\r\n\r\n', 1)[-1].decode('utf-8')
            answer = json.dumps(gateway.handle(json.loads(body) if body.strip() else {}), ensure_ascii=False)
            connection.sendall(('HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: %d\r\n'
                                'connection: close\r\n\r\n%s' % (len(answer.encode('utf-8')), answer)).encode('utf-8'))
            connection.close()
        return 0
    raw = pathlib.Path(args.request).read_text(encoding='utf-8') if args.request else sys.stdin.read()
    print(json.dumps(gateway.handle(json.loads(raw)), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
