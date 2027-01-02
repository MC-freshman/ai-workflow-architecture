"""Shared software connector (architecture 3.2, step P3).

One JSON object in on stdin, one JSON object out on stdout - the dispatch shape the engine already
uses. It replaces the reference gateway's role for a platform that adopts it, and it keeps the three
published engine-facing shapes (`ai-software-call/v1`, `ai-software-inventory/v1`,
`ai-software-instance/v1`) byte-for-byte as the engine knows them, so adopting this component asks
nothing of `wf-runner`. The five read-facing entries (`software.list`, `software.describe`,
`software.health`, `software.artifact`, `software.evidence`) ride one new envelope defined beside this
file, and long-lived GUI/MCP sessions answer to `ai-software-session/v1` - the only 3.2 shape that was
genuinely missing. No new error code appears anywhere: the vocabulary is the published eleven.

What it does instead of asking a CLI body a question it cannot answer (D-60): a frozen capability
snapshot is the baseline, and every answer says which attestation it used. `snapshot-only` proves
"declared + frozen + body present with the recipe's digest"; it never claims "the body advertised
this tool". A body is asked for its capability list only where the recipe's transport is native MCP
and the release declares `native-tools-list`.

Every refusal happens before a body is started, and names the key that caused it.
"""
import datetime
import hashlib
import hmac
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CALL = 'ai-software-call/v1'
INVENTORY = 'ai-software-inventory/v1'
INSTANCE = 'ai-software-instance/v1'
SESSION = 'ai-software-session/v1'
ADMIN = 'ai-software-admin/v1'
ENVELOPES = (CALL, INVENTORY, INSTANCE, SESSION, ADMIN)
CALL_ROOT_NAME = 'software-calls'
SESSION_ROOT_NAME = 'software-sessions'
ARTIFACT_CAP = 200
STALE_AFTER_SECONDS = 3600
FORBIDDEN_ARGV_FLAGS = ('--tools',)
ENGINE_ADDED_CALL_KEYS = ('consented', 'holder', 'consentAssertion')
CONSENT_ASSERTION_SCHEME = 'hmac-sha256/v1'
EXPIRES_AT_RE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
HEX64_RE = re.compile(r'^[0-9a-f]{64}$')
URL_LIKE = re.compile(r'^[A-Za-z][A-Za-z0-9+.-]*://')
CREDENTIAL_REF = re.compile(r'^reference:([A-Za-z0-9._-]+)$')
PLACEHOLDER = re.compile(r'\$\{([A-Za-z0-9._-]+)\}')
SEMVER = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+$')
KIND_ADAPTER = {'cli-wrapper': 'generic-cli', 'mcp-stdio': 'mcp-proxy', 'mcp-http': 'http-adapter',
                'local-process': 'generic-cli'}


_PILOT_ALLOWLIST_PATH = pathlib.Path(__file__).resolve().with_name('pilot-allowlist.json')
_PILOT_ALLOWLIST_CACHE = None


def _load_pilot_allowlist():
    """Lazy-load and strictly validate pilot-allowlist.json inside the guard (never at import)."""
    global _PILOT_ALLOWLIST_CACHE
    if _PILOT_ALLOWLIST_CACHE is not None:
        return _PILOT_ALLOWLIST_CACHE
    if not _PILOT_ALLOWLIST_PATH.is_file():
        raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist file is missing',
                     {'gate': 'pilot-allowlist', 'reason': 'missing-file'})
    try:
        doc = json.loads(_PILOT_ALLOWLIST_PATH.read_bytes().decode('utf-8'))
    except (OSError, ValueError) as error:
        raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist file cannot be parsed: %s' % error,
                     {'gate': 'pilot-allowlist', 'reason': 'invalid-json'})
    if not isinstance(doc, dict) or doc.get('schema') != 'ai-software-pilot-allowlist/v1':
        raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist schema mismatch',
                     {'gate': 'pilot-allowlist', 'reason': 'invalid-schema'})
    raw_calls = doc.get('allowedCalls')
    raw_software = doc.get('allowedSoftware')
    if not isinstance(raw_calls, list) or not raw_calls:
        raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist allowedCalls must be a non-empty array',
                     {'gate': 'pilot-allowlist', 'reason': 'invalid-allowed-calls'})
    if not isinstance(raw_software, list) or not raw_software:
        raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist allowedSoftware must be a non-empty array',
                     {'gate': 'pilot-allowlist', 'reason': 'invalid-allowed-software'})
    allowed_software = set()
    for item in raw_software:
        if not isinstance(item, str) or not item.strip():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist allowedSoftware contains invalid entry',
                         {'gate': 'pilot-allowlist', 'reason': 'invalid-allowed-software'})
        allowed_software.add(item)
    allowed_calls = set()
    for pair in raw_calls:
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(isinstance(v, str) and v.strip() for v in pair)):
            raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist allowedCalls entries must be [softwareId, capability]',
                         {'gate': 'pilot-allowlist', 'reason': 'invalid-allowed-calls'})
        if pair[0] not in allowed_software:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'pilot allowlist allowedCalls references software absent from allowedSoftware',
                         {'gate': 'pilot-allowlist', 'reason': 'inconsistent-allowlist', 'softwareId': pair[0]})
        allowed_calls.add((pair[0], pair[1]))
    _PILOT_ALLOWLIST_CACHE = (frozenset(allowed_calls), frozenset(allowed_software))
    return _PILOT_ALLOWLIST_CACHE


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def canonical_json_bytes(value):
    """Compact canonical JSON bytes aligned with runtime-contracts validate_contracts.py."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def canonical_sha256(value):
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _ini_value(value):
    """An option file quotes a value that contains a space, a comment marker or a quote; the secret is
    never inspected beyond that, and nothing about it is returned to the caller."""
    text = str(value)
    if any(c in text for c in ' #;\t"\\') or text != text.strip():
        return '"%s"' % text.replace('\\', '\\\\').replace('"', '\\"')
    return text


class Refuse(Exception):
    """A structured refusal. `named` always points at the recipe or config key at fault, because a
    refusal the operator cannot act on is not a refusal."""

    def __init__(self, code, message, named=None, retryable=False, state=None):
        Exception.__init__(self, message)
        self.code, self.message = code, message
        self.named = dict(named or {})
        self.retryable = retryable
        self.state = state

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
            raise Refuse("ROOT_NOT_FOUND", "AI_ROOT does not contain tool/, agent/ and software/", {"configKey": "AI_ROOT"})
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise Refuse(
                "ROOT_CONFLICT",
                "AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. "
                "Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT."
                % (resolved, script_root),
                {"configKey": "AI_ROOT"},
            )
        return resolved
    if script_root is not None:
        return script_root
    raise Refuse("ROOT_NOT_FOUND", "cannot locate repo root containing tool/, agent/ and software/", {"configKey": "AI_ROOT"})


def _config_path(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise Refuse("INVALID_REQUEST", "config." + key + " must be a non-empty path string", {"configKey": key})
    if "${" in value or value.startswith("~"):
        raise Refuse("INVALID_REQUEST", "config." + key + " must not be a placeholder", {"configKey": key})
    path = pathlib.Path(value)
    if (value.strip() != value or pathlib.PureWindowsPath(value).drive or
            any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00")) or
            any(part in ("", ".", "..") for part in value.split("/"))):
        raise Refuse("INVALID_REQUEST", "config." + key + " must be a relative / path", {"configKey": key})
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise Refuse("INVALID_REQUEST", "config." + key + " escapes the repo root: " + repr(value), {"configKey": key})
    return candidate


def _outside_target(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise Refuse("INVALID_REQUEST", "machine-local." + key + " must be a non-empty path string", {"configKey": key})
    if "${" in value or value.startswith("~"):
        raise Refuse("INVALID_REQUEST", "machine-local." + key + " must not be a placeholder", {"configKey": key})
    target = pathlib.Path(value)
    if (not target.is_absolute() or ".." in target.parts or value != value.strip()
            or any(c in value for c in ("$", "{", "}", "<", ">", "%", "\x00", "\r", "\n"))):
        raise Refuse("INVALID_REQUEST", "machine-local." + key + " must be absolute", {"configKey": key})
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError:
        return str(target)
    raise Refuse("INVALID_REQUEST", "machine-local." + key + " must not point inside the repo", {"configKey": key})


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
        raise Refuse("INVALID_REQUEST", "invalid machine-local location", {"configKey": "machineLocal"})
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Refuse("INVALID_REQUEST", "machine-local.json is not valid JSON: " + str(exc), {"configKey": "machineLocal"})
    if not isinstance(data, dict) or data.get("schema") != "ai-machine-local/v1":
        raise Refuse("INVALID_REQUEST", "machine-local.json schema must be ai-machine-local/v1", {"configKey": "machineLocal"})
    if data.get("platform") != platform:
        raise Refuse("INVALID_REQUEST", "machine-local.json platform mismatch for " + platform, {"configKey": "machineLocal"})
    overrides = {}
    for key, value in data.items():
        if key in ("schema", "platform"):
            continue
        if key in MACHINE_DICT_KEYS:
            if not isinstance(value, dict):
                raise Refuse("INVALID_REQUEST", "machine-local." + key + " must be an object", {"configKey": key})
            clean = {}
            for leaf, target in value.items():
                if (not isinstance(leaf, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}", leaf)
                        or leaf in {".", "..", "__proto__", "constructor", "prototype"}):
                    raise Refuse("INVALID_REQUEST", "machine-local." + key + " has an invalid leaf", {"configKey": key})
                clean[leaf] = _outside_target(target, root, key + "." + leaf)
            overrides[key] = clean
        elif key in MACHINE_STR_KEYS:
            overrides[key] = _outside_target(value, root, key)
        else:
            raise Refuse("INVALID_REQUEST", "unknown machine-local key: " + str(key), {"configKey": key})
    return overrides


def _resolve_config(raw, config_path, resolved_from=None):
    if not isinstance(raw, dict):
        raise Refuse("INVALID_REQUEST", "gateway config must be a JSON object", {"configKey": "config"})
    root = _repo_root()
    platform = _platform_from_path(config_path, root)
    # platform selects an OS recipe, platformId owns the bridge and overrides.
    if platform and raw.get("platformId", platform) != platform:
        raise Refuse("INVALID_REQUEST", "config platform mismatch", {"configKey": "platformId"})
    overrides = _load_machine_local(platform, root)
    config = dict(raw)
    for key in PATH_KEYS:
        if config.get(key) is not None:
            config[key] = str(_config_path(config[key], root, key))
    for key in LIST_PATH_KEYS:
        if config.get(key) is not None:
            if not isinstance(config[key], list):
                raise Refuse("INVALID_REQUEST", "config." + key + " must be a list", {"configKey": key})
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
                raise Refuse("INVALID_REQUEST", "config." + key + " must be an object", {"configKey": key})
            for leaf, target in raw_map.items():
                merged[str(leaf)] = str(_config_path(target, root, key + "." + str(leaf)))
        explicit = overrides.get(key) or {}
        merged.update(explicit)
        for leaf in sorted(set(merged) | ({".py"} if key == "interpreters" else set())):
            kind = "explicit" if leaf in explicit else "bundled"
            path = pathlib.Path(merged[leaf]) if leaf in merged else None
            if path and kind == "bundled" and platform and path != root and path.relative_to(root).parts[0] in PLATFORM_DIRS:
                if path.relative_to(root).parts[0] != platform:
                    raise Refuse("INVALID_REQUEST", "cross-platform tool path", {"configKey": key + "." + leaf})
            if kind != "explicit" and key == "interpreters" and (not path or not path.exists()):
                found = _auto_interpreter(leaf, root)
                if found:
                    kind, path, merged[leaf] = "auto-detected", pathlib.Path(found), found
            if path is None:
                continue
            if not (path.is_file() if key == "bodies" else _usable_tool(path)):
                raise Refuse("CAPABILITY_UNAVAILABLE", kind + " target is missing or unusable",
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


class Release(object):
    """One pinned release of one recipe: its directory, manifest, frozen-or-not snapshot and overlay."""

    def __init__(self, software_id, version, directory, manifest, snapshot):
        self.software_id = software_id
        self.version = version
        self.directory = directory
        self.manifest = manifest
        self.snapshot = snapshot

    @property
    def frozen(self):
        return bool(self.snapshot.get('frozen'))

    @property
    def snapshot_names(self):
        return sorted(str(c.get('name')) for c in self.snapshot.get('capabilities') or [])

    def capability(self, name):
        return next((c for c in self.manifest.get('capabilities') or [] if c.get('name') == name), None)

    def snapshot_capability(self, name):
        return next((c for c in self.snapshot.get('capabilities') or [] if c.get('name') == name), None)

    def recipe(self, platform):
        path = self.directory / 'recipes' / ('%s.json' % platform)
        if not path.is_file():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'this release carries no recipe for the running OS, so '
                         'the connector will not guess an install layout',
                         {'softwareId': self.software_id, 'missing': 'recipes/%s.json' % platform})
        return read_json(path)


class Connector(object):
    def __init__(self, config):
        self.config = config or {}
        missing = [k for k in ('softwareRoot', 'lockRoot', 'evidenceRoot') if not self.config.get(k)]
        if missing:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the connector config declares no ' + ', '.join(missing),
                         {'configKeys': missing})
        self.root = pathlib.Path(self.config['softwareRoot'])
        self.lock_root = pathlib.Path(self.config['lockRoot'])
        self.call_root = pathlib.Path(self.config['evidenceRoot'])
        if self.call_root.name != CALL_ROOT_NAME:
            self.call_root = self.call_root / CALL_ROOT_NAME
        self.session_root = pathlib.Path(self.config.get('sessionRoot') or
                                         (self.call_root.parent / SESSION_ROOT_NAME))
        self.bodies = {k: pathlib.Path(v) for k, v in (self.config.get('bodies') or {}).items()}
        self.suffix_interpreters = self.config.get('interpreters') or {}
        self.alias_interpreters = self.config.get('interpreterAliases') or {}
        self.profiles = self.config.get('softwareProfiles')
        self.consent_assertion_keys = self.config.get('consentAssertionKeys')
        self.consent_assertion_keys_env = self.config.get('consentAssertionKeysEnv')
        self.allowed_hosts = self.config.get('allowedHosts')
        self.project_roots = [pathlib.Path(p) for p in (self.config.get('projectWriteRoots') or [])]
        self.artifact_roots = [pathlib.Path(p) for p in (self.config.get('artifactRoots') or [])] or \
            list(self.project_roots)
        self.allow_gui_launch = bool(self.config.get('allowGuiLaunch'))
        self.session_launch_arguments = self.config.get('sessionLaunchArguments') or {}
        self.credential_provider = list(self.config.get('credentialProvider') or [])
        self.session_liveness = list(self.config.get('sessionLiveness') or [])
        self.session_terminate = list(self.config.get('sessionTerminate') or [])
        self.credential_workspace = pathlib.Path(self.config.get('credentialWorkspace') or
                                                 (self.lock_root / 'credentials'))
        self._pending_secrets = []
        self.platform = (self.config.get('platform') or
                         ('windows' if os.name == 'nt' else 'linux'))

    # ------------------------------------------------------------------ resolution

    def registry(self):
        path = self.root / 'registry.json'
        if not path.is_file():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the software registry is missing',
                         {'configKey': 'softwareRoot', 'expected': str(path)})
        return read_json(path)

    def _entry_and_dir(self, software_id):
        entry = next((e for e in self.registry().get('software') or [] if e.get('id') == software_id), None)
        if entry is None:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'no such recipe in the registry',
                         {'registry': 'software/registry.json', 'softwareId': software_id})
        rel_dir = entry.get('path') or software_id
        directory = (self.root / rel_dir).resolve()
        root_resolved = self.root.resolve()
        if directory != root_resolved and root_resolved not in directory.parents:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'registry path escapes software root',
                         {'registry': 'software/registry.json', 'softwareId': software_id})
        return entry, self.root / rel_dir

    def pinned_version(self, software_id):
        _, directory = self._entry_and_dir(software_id)
        manifest_path = directory / 'manifest.json'
        if not manifest_path.is_file():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the flat recipe directory carries no manifest',
                         {'softwareId': software_id, 'missing': str(manifest_path.relative_to(self.root))})
        manifest = read_json(manifest_path)
        if manifest.get('id') != software_id:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'recipe manifest id does not match registry id',
                         {'softwareId': software_id, 'manifestId': manifest.get('id')})
        return manifest.get('version')

    def release(self, software_id, version=None):
        """`version` is resolved from the flat package manifest, never trusted from the caller."""
        _, directory = self._entry_and_dir(software_id)
        pinned = self.pinned_version(software_id)
        if version not in (None, 'current', '', pinned):
            raise Refuse('SOFTWARE_NOT_INSTALLED', 'the connector only serves the pinned release of a recipe',
                         {'softwareId': software_id, 'asked': version, 'pinned': pinned})
        if not SEMVER.match(str(pinned or '')):
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the manifest for this recipe names no semantic version',
                         {'softwareId': software_id, 'manifestVersion': pinned})
        manifest_path = directory / 'manifest.json'
        if not manifest_path.is_file():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the pinned release carries no manifest',
                         {'softwareId': software_id, 'missing': str(manifest_path.relative_to(self.root))})
        manifest = read_json(manifest_path)
        snapshot_path = directory / manifest.get('snapshot', 'capabilities.snapshot.json')
        if not snapshot_path.is_file():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the manifest names a snapshot that is not in the release',
                         {'softwareId': software_id, 'field': 'manifest.json#snapshot',
                          'expected': str(snapshot_path.name)})
        return Release(software_id, str(pinned), directory, manifest, read_json(snapshot_path))

    # ------------------------------------------------------------------ per-release overlay (connector.json)

    def declaration(self, rel):
        """The 3.2 overlay, or a derivation of the published manifest when a release carries none.

        Derived rather than required: the six published recipes are immutable (red line 1) and P2's
        judgement is that they stay usable byte-for-byte. A derived overlay claims nothing the
        manifest and snapshot do not already say, and every answer names itself `derived`.
        """
        path = rel.directory / 'connector.json'
        if path.is_file():
            doc = read_json(path)
            if doc.get('schema') != 'ai-software-connector/v1':
                raise Refuse('CAPABILITY_UNAVAILABLE', 'connector.json is not an ai-software-connector/v1 '
                             'document', {'softwareId': rel.software_id, 'field': 'connector.json#schema'})
            if doc.get('softwareId') != rel.software_id or doc.get('softwareVersion') != rel.version:
                raise Refuse('SOFTWARE_DRIFT', 'connector.json names a different release than the manifest '
                             'beside it', {'softwareId': rel.software_id, 'asked': '%s/%s' %
                                           (doc.get('softwareId'), doc.get('softwareVersion')),
                                           'pinned': '%s/%s' % (rel.software_id, rel.version)})
            return doc, 'declared'
        operations = {}
        for cap in rel.manifest.get('capabilities') or []:
            requests = cap.get('permissionRequests') or {}
            operations[cap['name']] = {
                'capability': cap['name'],
                'inputSchemaRef': cap.get('inputSchemaRef'),
                'outputSchemaRef': cap.get('outputSchemaRef'),
                'credentials': [requests.get('credentials') or 'none'],
                'interactive': False,
            }
        runtime = rel.snapshot.get('runtime') or {}
        transport = rel.manifest.get('transport') or {}
        adapter = KIND_ADAPTER.get(rel.manifest.get('kind'), 'generic-cli')
        if transport.get('protocol') == 'mcp-sse':
            adapter = 'mcp-proxy'
        doc = {
            'schema': 'ai-software-connector/v1',
            'softwareId': rel.software_id,
            'softwareVersion': rel.version,
            'adapter': adapter,
            'transports': [rel.manifest.get('kind') or 'cli-wrapper'],
            'connectorRuntime': 'python-3.9',
            'interpreterAlias': runtime.get('interpreter'),
            'userModes': ['direct-cli', 'mediated-call'],
            'sessionModel': (rel.manifest.get('concurrency') or {}).get('instanceMode') or 'per-run',
            'requiresConsent': any((c.get('consent') or 'auto') != 'auto'
                                   for c in rel.manifest.get('capabilities') or []),
            'exclusiveResources': (rel.manifest.get('concurrency') or {}).get('exclusiveResources') or [],
            'operations': operations,
        }
        if (rel.manifest.get('transport') or {}).get('capabilityAttestation'):
            doc['attestation'] = (rel.manifest.get('transport') or {}).get('capabilityAttestation')
        return doc, 'derived'

    def operation(self, rel, decl, name):
        item = (decl.get('operations') or {}).get(name)
        if item is None:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the release does not offer that operation',
                         {'softwareId': rel.software_id, 'operation': name,
                          'offered': sorted((decl.get('operations') or {}).keys())})
        if rel.capability(item.get('capability')) is None:
            raise Refuse('SOFTWARE_DRIFT', 'the operation names a capability the manifest does not declare',
                         {'softwareId': rel.software_id, 'operation': name,
                          'capability': item.get('capability')})
        return item

    def permissions(self, rel, operation):
        """What a call may touch comes from the published capability, not from the overlay: a
        `connector.json` has no axis for network or filesystem reach (D-84), so it can narrow which
        credential references a call carries but it cannot widen what the manifest already declares."""
        capability = rel.capability(operation.get('capability')) or {}
        requests = dict(capability.get('permissionRequests') or {})
        requests['network'] = requests.get('network') or 'none'
        requests['credentials'] = list(operation.get('credentials') or
                                       [requests.get('credentials') or 'none'])
        requests['sideEffects'] = capability.get('sideEffects')
        return requests

    # ------------------------------------------------------------------ bodies, interpreters, digests

    def body(self, rel):
        path = self.bodies.get(rel.software_id)
        expected = (self.config.get('bodies') or {}).get(rel.software_id, '')
        if path is None or not path.is_file():
            raise Refuse('SOFTWARE_NOT_INSTALLED', 'this platform has no installed body for the recipe',
                         {'configKey': 'bodies.%s' % rel.software_id, 'expectedPath': str(expected)})
        return path

    def interpreter_for(self, rel, decl, body):
        """Two different things are resolved here and the 3.2 ruling keeps them apart: the connector's
        own runtime, and the interpreter the software body needs (which comes from the frozen
        snapshot's alias, not from whatever python the platform happens to have)."""
        alias = decl.get('interpreterAlias') or (rel.snapshot.get('runtime') or {}).get('interpreter')
        suffix = body.suffix.lower()
        resolved = self.alias_interpreters.get(alias or '') or self.suffix_interpreters.get(suffix)
        needs = suffix in ('.py', '')
        if not needs:
            return None, alias
        if not resolved:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the platform config resolves no interpreter for this '
                         'body, and the connector will not guess one',
                         {'configKey': 'interpreterAliases.%s' % (alias or '<none>'),
                          'fallbackKey': 'interpreters.%s' % suffix})
        if not pathlib.Path(resolved).is_file():
            raise Refuse('SOFTWARE_NOT_INSTALLED', 'the interpreter the platform resolves does not exist',
                         {'configKey': 'interpreterAliases.%s' % alias, 'expectedPath': str(resolved)})
        return str(resolved), alias

    def body_digest_state(self, rel):
        """`ok` / `missing` / `mismatch` / `unverifiable`: the recipe's own verify.files list is the
        only baseline, and a malformed digest is reported as unverifiable rather than as a pass."""
        body = self.bodies.get(rel.software_id)
        if body is None:
            return 'missing', {'configKey': 'bodies.%s' % rel.software_id}
        if not body.is_file():
            return 'missing', {'configKey': 'bodies.%s' % rel.software_id, 'expectedPath': str(body)}
        try:
            recipe = rel.recipe(self.platform)
        except Refuse as refusal:
            return 'unverifiable', dict(refusal.named, reason='no-recipe-for-platform')
        wanted = [e for e in (recipe.get('verify') or {}).get('files') or []
                  if pathlib.Path(str(e.get('path', ''))).name.lower() == body.name.lower()]
        if not wanted:
            return 'unverifiable', {'reason': 'recipe.verify.files names no entry for the body',
                                    'body': body.name}
        entry = wanted[0]
        expected = str(entry.get('sha256') or '')
        if not re.fullmatch(r'[0-9a-fA-F]{64}', expected):
            return 'unverifiable', {'reason': 'recipe digest is not 64 hex characters',
                                    'length': len(expected)}
        if file_sha256(body) != expected.lower():
            return 'mismatch', {'configKey': 'bodies.%s' % rel.software_id, 'expected': expected.lower(),
                                'actual': file_sha256(body)}
        return 'ok', {}

    def variables(self, rel, recipe, body):
        """`softwareRoot` in a recipe means the *install* root, not the shared repository: that is what
        the published recipes' own `verify.versionCall` lines assume (D-48 was never about the repo).
        The release directory gets its own key so a declaration can name schemas without a body path."""
        install = recipe.get('install') or {}
        detected = str(install.get('detectedPath') or (body.parent if body else ''))
        vars_ = {'softwareRoot': detected, 'detectedPath': detected,
                 'recipeRoot': str(rel.directory), 'platformRuntime':
                 str(self.config.get('softwareRuntimeRoot') or ''),
                 'pythonPath': str(install.get('pythonPath') or ''),
                 'bodyPath': str(body), 'bodyDir': str(body.parent if body else detected),
                 'bodyName': body.name if body else ''}
        for key, value in (self.config.get('recipeVariables') or {}).items():
            vars_.setdefault(key, str(value))
        return vars_

    def resolve_program(self, rel, name, vars_, where):
        """A bare program name in a recipe (`mysql.exe`, `mysqldump.exe`, `editcap.exe`) is resolved
        against the install directory or the platform's tool map, and never against PATH: a connector
        that searches PATH can dispatch a different program than the one the recipe pinned."""
        text = self.interpolate(name, vars_, where)
        candidate = pathlib.Path(text)
        if candidate.is_absolute() or str(candidate.parent) != '.':
            resolved = candidate
        else:
            tools = self.config.get('tools') or {}
            if text in tools:
                resolved = pathlib.Path(str(tools[text]))
            else:
                resolved = pathlib.Path(vars_['bodyDir']) / text
                if not resolved.is_file():
                    resolved = pathlib.Path(vars_['detectedPath']) / text
        if not resolved.is_file():
            raise Refuse('SOFTWARE_NOT_INSTALLED', 'the program the capability names cannot be resolved on '
                         'this platform, and the connector will not search PATH for a substitute',
                         {'softwareId': rel.software_id, 'program': text, 'tried': str(resolved),
                          'configKey': 'tools.%s' % text})
        return str(resolved)

    def interpolate(self, text, vars_, where):
        def take(match):
            key = match.group(1)
            value = vars_.get(key)
            if not value:
                raise Refuse('CAPABILITY_UNAVAILABLE', 'a launch path names %s, which nothing on this '
                             'platform resolves; the connector will not substitute a guess' % key,
                             {'field': where, 'placeholder': '${%s}' % key,
                              'configKey': 'recipeVariables.%s' % key})
            return value

        out = PLACEHOLDER.sub(take, str(text))
        if PLACEHOLDER.search(out):
            raise Refuse('INVALID_REQUEST', 'an unresolvable placeholder is still in %s' % where,
                         {'field': where})
        return out

    # ------------------------------------------------------------------ locks (platform-internal, C-8)

    def lock_file(self, key):
        return self.lock_root / (hashlib.sha256(key.encode('utf-8')).hexdigest() + '.json')

    def claim(self, key, holder):
        self.lock_root.mkdir(parents=True, exist_ok=True)
        path = self.lock_file(key)
        record = {'key': key, 'holder': holder, 'claimedAt': now()}
        try:
            with path.open('x', encoding='utf-8') as stream:
                json.dump(record, stream, ensure_ascii=False)
            return True
        except FileExistsError:
            try:
                current = json.loads(path.read_text(encoding='utf-8'))
            except ValueError:
                current = {}
            stale = path.stat().st_mtime < time.time() - STALE_AFTER_SECONDS
            if not current.get('holder') or stale:
                self._write(path, record)
                return True
            return False

    def release_lock(self, key, holder):
        path = self.lock_file(key)
        if not path.is_file():
            return
        try:
            owner = json.loads(path.read_text(encoding='utf-8')).get('holder')
        except ValueError:
            owner = None
        if owner in (None, holder):
            try:
                path.unlink()
            except OSError:
                pass

    def instance_keys(self, rel, decl):
        mode = decl.get('sessionModel') or (rel.manifest.get('concurrency') or {}).get('instanceMode') or 'per-run'
        if mode == 'per-run':
            return mode, []
        if mode == 'pooled':
            size = max(1, int((rel.manifest.get('concurrency') or {}).get('poolSize') or 1))
            return mode, ['%s:pooled:%d' % (rel.software_id, int(digest('adhoc'), 16) % size)]
        return mode, ['%s:singleton' % rel.software_id]

    def exclusive_keys(self, rel, decl):
        return ['%s:%s' % (rel.software_id, r) for r in decl.get('exclusiveResources') or []]

    @staticmethod
    def _write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(value, ensure_ascii=False, indent=1).encode('utf-8') + b'\n')

    @staticmethod
    def _write_line(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(value, ensure_ascii=False).encode('utf-8') + b'\n')

    # ------------------------------------------------------------------ evidence and idempotency

    def next_sequence(self, root):
        """Numbered, exclusive, and never `len(dirs) + 1` over a glob that also sees index files: the
        sequence is what the engine indexes its ledger by, so a collision would overwrite evidence."""
        root.mkdir(parents=True, exist_ok=True)
        taken = {int(p.name) for p in root.iterdir() if p.is_dir() and p.name.isdigit()}
        n = max(taken) + 1 if taken else 1
        while True:
            try:
                (root / str(n)).mkdir()
                return n
            except FileExistsError:
                n += 1

    def index_path(self):
        return self.call_root.parent / 'software-call-index.json'

    def read_index(self):
        path = self.index_path()
        if path.is_file():
            return read_json(path)
        return {'schema': 'ai-software-call-index/v1', 'byIdempotencyKey': {}}

    def remember(self, key, entry):
        path = self.index_path()
        index = self.read_index()
        entry = dict(entry, at=now())
        index['byIdempotencyKey'][key] = entry
        self._write(path, index)
        return entry

    def evidence_answer(self, call_dir, response):
        self._write_line(call_dir / 'response.json', response)
        return response

    # ------------------------------------------------------------------ arguments: validate, then build argv

    def validate_arguments(self, rel, operation, arguments):
        """A refusal has to name the field, so each document is checked against its own $def rather
        than the root oneOf (the P2 observation). Schema validation is fail-closed: without the
        validator the connector will not dispatch an argument set it could not read."""
        ref = operation.get('inputSchemaRef')
        if not ref:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the operation declares no input schema, so its '
                         'arguments cannot be checked',
                         {'softwareId': rel.software_id, 'operation': operation.get('capability'),
                          'field': 'operations.*.inputSchemaRef'})
        path = rel.directory / ref
        if not path.is_file():
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the input schema the operation names is not in the '
                         'release', {'softwareId': rel.software_id, 'missing': ref})
        schema = read_json(path)
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the connector cannot validate arguments because no '
                         'JSON Schema validator is importable in its runtime; it will not dispatch an '
                         'unchecked argument set',
                         {'configKey': 'interpreters..py', 'module': 'jsonschema'})
        errors = sorted(Draft202012Validator(schema).iter_errors(arguments), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            # `err.message` quotes the offending value, and an offending value is exactly what a password
            # looks like when a caller gets it wrong - so the refusal names the rule and the location only.
            raise Refuse('INVALID_REQUEST', 'the arguments do not match the operation input schema',
                         {'softwareId': rel.software_id, 'jsonPointer': '/' + '/'.join(str(p) for p in first.path),
                          'rule': str(first.validator), 'count': len(errors)})
        for name, value in sorted((arguments or {}).items()):
            if isinstance(value, str) and (value.startswith('-') or any(c in value for c in '\r\n\x00')):
                raise Refuse('INVALID_REQUEST', 'an argument value would be read by the body as a flag or '
                             'carries a control character',
                             {'softwareId': rel.software_id, 'argument': name, 'reason': 'flag-or-control-char'})
        return schema

    def build_argv(self, rel, recipe, invocation, interpreter, body, arguments, decl):
        vars_ = self.variables(rel, recipe, body)
        executable = invocation.get('executable')
        base = [self.resolve_argument_path(rel, item, vars_) for item in invocation.get('baseArgv') or []]
        if executable:
            launcher = self.resolve_program(rel, executable, vars_, 'manifest.invocation.executable')
            needs_runtime = body.suffix.lower() in ('.py', '')
            if needs_runtime and not any(os.path.realpath(str(p)) == os.path.realpath(str(body))
                                         for p in base):
                argv = [launcher, str(body)]
            else:
                argv = [launcher]
        elif interpreter:
            argv = [str(interpreter), str(body)]
        else:
            argv = [str(body)]
        argv += base
        self.check_interpreter_alias(rel, decl, argv[0])
        given = dict(arguments or {})
        for spec in invocation.get('argMapping') or []:
            param = spec.get('param')
            if param not in given:
                if spec.get('required'):
                    raise Refuse('INVALID_REQUEST', 'a required parameter is missing from the arguments',
                                 {'softwareId': rel.software_id, 'parameter': param})
                continue
            value = given.pop(param)
            flag = spec.get('flag') or ''
            style = spec.get('style') or 'repeat'
            values = value if isinstance(value, list) else [value]
            for single in values:
                text = str(single)
                if style == 'positional':
                    argv.append(text)
                elif style == 'equals':
                    argv.append('%s=%s' % (flag, text))
                else:
                    argv.extend([flag, text] if flag else [text])
        if given:
            raise Refuse('INVALID_REQUEST', 'the arguments carry parameters this capability does not map',
                         {'softwareId': rel.software_id, 'unmapped': sorted(given),
                          'mapped': sorted(spec.get('param') for spec in invocation.get('argMapping') or [])})
        for item in argv:
            if str(item) in FORBIDDEN_ARGV_FLAGS:
                raise Refuse('CAPABILITY_UNAVAILABLE', 'the connector never asks a body for a tool list it '
                             'does not advertise (D-60)', {'softwareId': rel.software_id, 'flag': item})
        return argv

    PATHISH = re.compile(r'([/\\]|\.[A-Za-z0-9]{1,5}$)')

    def resolve_argument_path(self, rel, item, vars_):
        """An argument position that names a file (a script entry, a capture fixture) has to exist
        before the body is started; a flag stays a flag."""
        text = self.interpolate(item, vars_, 'manifest.invocation.baseArgv')
        if not self.PATHISH.search(text) or text.startswith('-'):
            return text
        candidate = pathlib.Path(text)
        if not candidate.is_absolute():
            for base in (vars_['bodyDir'], vars_['detectedPath']):
                if (pathlib.Path(base) / text).is_file():
                    candidate = pathlib.Path(base) / text
                    break
        if not candidate.is_file():
            raise Refuse('SOFTWARE_NOT_INSTALLED', 'a launch path in the recipe does not exist on this '
                         'platform', {'softwareId': rel.software_id, 'path': text, 'tried': str(candidate)})
        return str(candidate)

    def check_interpreter_alias(self, rel, decl, launcher):
        """The 3.2 ruling separates the connector's own runtime from the body's interpreter, and P4 has
        to prove the body's interpreter is the one the frozen snapshot recorded - so a recipe that
        resolves to a different program than the alias is refused rather than quietly run."""
        alias = decl.get('interpreterAlias') or (rel.snapshot.get('runtime') or {}).get('interpreter')
        declared = self.alias_interpreters.get(str(alias))
        if not declared:
            return
        if os.path.realpath(str(declared)).lower() != os.path.realpath(str(launcher)).lower():
            raise Refuse('SOFTWARE_DRIFT', 'the recipe launches a different interpreter than the one the '
                         'frozen snapshot names',
                         {'softwareId': rel.software_id, 'alias': alias, 'snapshotInterpreter': str(declared),
                          'recipeLauncher': str(launcher)})

    # ------------------------------------------------------------------ credential materialization

    def materialize(self, rel, decl, perms):
        """Turn a `reference:<name>` into what the body needs, so the value crosses nothing else.

        Where a secret comes from is platform state, so the connector asks a platform-declared
        provider command rather than linking a keyring library of its own - shared code stays free of
        platform-specific constants (BP-2). Where it goes is the release's own declaration:
        `credentialInjection` names the file format, the keys and the argv slots that point at the
        file, so no client's flag spelling is hardcoded here either.
        """
        refs = [c for c in perms.get('credentials') or [] if c and c != 'none']
        if not refs:
            return None
        injection = decl.get('credentialInjection')
        if injection is None:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the release needs a credential but declares no '
                         'injection shape, and the connector will not guess where a secret goes',
                         {'softwareId': rel.software_id, 'required': refs,
                          'field': 'connector.json#credentialInjection'})
        if len(refs) > 1:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'one call materializes one credential; this release '
                         'declares several', {'softwareId': rel.software_id, 'required': refs})
        match = CREDENTIAL_REF.match(refs[0])
        if not match:
            raise Refuse('INVALID_REQUEST', 'a declared credential is not a `reference:<name>`',
                         {'softwareId': rel.software_id, 'declared': refs[0]})
        name = match.group(1)
        if not self.credential_provider:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'this platform declares no credential provider, so a '
                         'credential-requiring call cannot be dispatched',
                         {'softwareId': rel.software_id, 'configKey': 'credentialProvider',
                          'reference': refs[0]})
        try:
            proc = subprocess.run([str(part) for part in self.credential_provider] + [name],
                                  capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the credential provider could not be run',
                         {'configKey': 'credentialProvider', 'reason': str(error)[:160]})
        if proc.returncode != 0:
            # A provider's error stream is the one place a helper might print the value while explaining
            # why it could not, so it is withheld entirely: the exit code is the whole report.
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the credential provider refused to hand over the '
                         'reference', {'configKey': 'credentialProvider', 'reference': refs[0],
                                       'exitCode': int(proc.returncode),
                                       'stderr': 'withheld (a provider may print the secret there)'})
        try:
            payload = json.loads(proc.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the credential provider answered without one JSON '
                         'object', {'configKey': 'credentialProvider', 'reference': refs[0]})
        secret = str(payload.get('password') or '')
        user = str(payload.get('username') or '')
        if not secret or any(c in secret for c in '\r\n\x00'):
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the credential provider answered with a value the '
                         'connector cannot place safely',
                         {'configKey': 'credentialProvider', 'reference': refs[0], 'field': 'password'})
        path = self._secret_file(rel, injection, user, secret, refs[0])
        self._pending_secrets.append(path)
        argv = [str(slot).replace('{file}', str(path)) for slot in injection.get('argv') or []]
        return {'reference': refs[0], 'path': path, 'argv': argv, 'secret': secret, 'user': user,
                'format': injection.get('format') or 'ini'}

    def _secret_file(self, rel, injection, user, secret, reference):
        self.credential_workspace.mkdir(parents=True, exist_ok=True)
        stem = '%s-%s-%s' % (injection.get('filePrefix') or 'credential', rel.software_id,
                             digest([reference, now(), str(secret)])[:12])
        path = self.credential_workspace / (stem + ('.%s' % (injection.get('extension') or 'ini')))
        lines = {'ini': ['[%s]' % (injection.get('section') or 'client'),
                         '%s=%s' % (injection.get('userKey') or 'username', _ini_value(user)),
                         '%s=%s' % (injection.get('passwordKey') or 'password', _ini_value(secret))],
                 'env': ['%s=%s' % ((injection.get('userKey') or 'USERNAME').upper(), user),
                         '%s=%s' % ((injection.get('passwordKey') or 'PASSWORD').upper(), secret)]}
        body = lines.get(injection.get('format') or 'ini')
        if body is None:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the release declares an injection format this '
                         'connector does not write', {'field': 'credentialInjection.format',
                                                      'asked': injection.get('format')})
        handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(handle, ('\n'.join(body) + '\n').encode('utf-8'))
        finally:
            os.close(handle)
        return path

    def _discard_pending(self):
        for path in self._pending_secrets:
            try:
                os.unlink(str(path))
            except OSError:
                pass
        del self._pending_secrets[:]

    @staticmethod
    def _redact(argv, credential):
        """The file path belongs in evidence; the value never does, and an argv slot that happens to
        carry it is replaced rather than hashed - a digest of a short secret is a guessing oracle."""
        if not credential:
            return list(argv)
        return ['<credential>' if credential['secret'] in str(item) else item for item in argv]

    # ------------------------------------------------------------------ boundary checks

    UNBOUNDED = ('*', 'any', 'all', '0.0.0.0/0', '::/0', '')
    CONSENT_STRENGTH = {'auto': 0, 'confirm-stage': 1, 'confirm-call': 2}
    PROFILE_REQUIRED_AXES = ('filesystem', 'network', 'credentials', 'process', 'sideEffects')
    PROFILE_ALLOWED_KEYS = frozenset(PROFILE_REQUIRED_AXES + ('consent', 'hosts', 'pathRoots', 'ports'))
    PROFILE_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z')
    AXIS_PATTERNS = {
        'filesystem': re.compile(r'^(none|read|workspace|system|paths:.+)\Z'),
        'network': re.compile(r'^(none|loopback|scoped|public|scoped:.+)\Z'),
        'credentials': re.compile(r'^(none|reference:[A-Za-z0-9._-]+)\Z'),
        'process': re.compile(r'^(none|self|children)\Z'),
        'sideEffects': re.compile(r'^(none|local-write|external)\Z'),
    }

    @classmethod
    def _honours(cls, granted, value):
        if value in (None, 'none'):
            return True
        if isinstance(value, list):
            return all(cls._honours(granted, item) for item in value)
        if granted is None:
            return False
        return value in (granted if isinstance(granted, list) else [granted])

    def _validate_profiles_map(self, profiles):
        """Pure-Python isomorphic validation matching tool/wf-runner/software_gate.py."""
        if not isinstance(profiles, dict):
            raise Refuse('PROFILE_NOT_DECLARED', 'softwareProfiles must be a mapping object',
                         {'configKey': 'softwareProfiles'})
        effective = {}
        for name, entry in sorted(profiles.items()):
            if not isinstance(name, str) or not self.PROFILE_NAME_RE.fullmatch(name):
                raise Refuse('PROFILE_NOT_DECLARED', 'software profile name is invalid',
                             {'configKey': 'softwareProfiles', 'profile': name})
            if not isinstance(entry, dict):
                raise Refuse('PROFILE_NOT_DECLARED', 'software profile entry must be an object',
                             {'configKey': 'softwareProfiles', 'profile': name})
            unknown = sorted(set(entry.keys()) - self.PROFILE_ALLOWED_KEYS)
            if unknown:
                raise Refuse('PROFILE_NOT_DECLARED', 'software profile contains disallowed keys',
                             {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': unknown})
            for axis in self.PROFILE_REQUIRED_AXES:
                vals = entry.get(axis)
                if not isinstance(vals, list) or not vals:
                    raise Refuse('PROFILE_NOT_DECLARED',
                                 'software profile axis %s must be a non-empty array' % axis,
                                 {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': [axis]})
                seen = set()
                pat = self.AXIS_PATTERNS[axis]
                for item in vals:
                    if not isinstance(item, str) or not pat.fullmatch(item) or '\n' in item or '\r' in item or item in seen:
                        raise Refuse('PROFILE_NOT_DECLARED',
                                     'software profile axis %s contains an invalid or duplicate value' % axis,
                                     {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': [axis]})
                    seen.add(item)
            for key in ('hosts', 'pathRoots'):
                if key in entry:
                    vals = entry[key]
                    if not isinstance(vals, list) or not vals:
                        raise Refuse('PROFILE_NOT_DECLARED',
                                     '%s must be a non-empty array of bounded strings' % key,
                                     {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': [key]})
                    seen = set()
                    for item in vals:
                        if not isinstance(item, str) or item in self.UNBOUNDED or item in seen:
                            raise Refuse('PROFILE_NOT_DECLARED',
                                         '%s contains an invalid, unbounded, or duplicate value' % key,
                                         {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': [key]})
                        seen.add(item)
            if 'ports' in entry:
                ports = entry['ports']
                if not isinstance(ports, list) or not ports:
                    raise Refuse('PROFILE_NOT_DECLARED',
                                 'ports must be a non-empty array of integers 1..65535',
                                 {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['ports']})
                seen_ports = set()
                for port in ports:
                    if isinstance(port, bool) or not isinstance(port, int) or port < 1 or port > 65535 or port in seen_ports:
                        raise Refuse('PROFILE_NOT_DECLARED',
                                     'ports contains an invalid or duplicate port',
                                     {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['ports']})
                    seen_ports.add(port)
            fs_set = set(entry['filesystem'])
            se_set = set(entry['sideEffects'])
            requires_call = ('system' in fs_set) or ('external' in se_set)
            requires_stage = ('local-write' in se_set) and ('external' not in se_set)
            if 'consent' not in entry:
                if requires_call or requires_stage:
                    raise Refuse('PROFILE_NOT_DECLARED',
                                 'consent is required for profiles granting system, local-write, or external',
                                 {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
                effective[name] = 'auto'
            else:
                cval = entry['consent']
                if not isinstance(cval, str) or cval not in self.CONSENT_STRENGTH:
                    raise Refuse('PROFILE_NOT_DECLARED',
                                 'consent must be one of auto, confirm-stage, confirm-call',
                                 {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
                if requires_call and cval != 'confirm-call':
                    raise Refuse('PROFILE_NOT_DECLARED',
                                 'profiles granting system filesystem or external sideEffects require consent=confirm-call',
                                 {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
                if requires_stage and self.CONSENT_STRENGTH[cval] < self.CONSENT_STRENGTH['confirm-stage']:
                    raise Refuse('PROFILE_NOT_DECLARED',
                                 'profiles granting local-write sideEffects require consent>=confirm-stage',
                                 {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
                effective[name] = cval
        return effective

    def validate_profiles(self):
        return self._validate_profiles_map(self.profiles)

    def _verify_consent_assertion(self, mode, rel, message, profile_name, capability_name=None, operation=None):
        """Verify HMAC-SHA256 consentAssertion for non-auto calls/session opens (#140/#154/#155 S-15).

        Bare `consented: true` and arbitrary `consentToken` strings are NEVER trusted here.
        """
        named_base = {'softwareId': rel.software_id, 'profile': profile_name}
        if mode == 'call':
            named_base['capability'] = capability_name
        else:
            named_base['operation'] = operation
        assertion = message.get('consentAssertion')
        if not isinstance(assertion, dict):
            raise Refuse('CONSENT_REQUIRED', 'this operation requires a signed consentAssertion',
                         dict(named_base, reason='missing-assertion'))
        if assertion.get('scheme') != CONSENT_ASSERTION_SCHEME:
            raise Refuse('CONSENT_REQUIRED', 'unsupported consentAssertion scheme',
                         dict(named_base, reason='bad-scheme'))
        key_id = assertion.get('keyId')
        if not isinstance(key_id, str) or not key_id:
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion keyId is missing or invalid',
                         dict(named_base, reason='missing-key-id'))
        expires_at = assertion.get('expiresAt')
        if not isinstance(expires_at, str) or not EXPIRES_AT_RE.match(expires_at):
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion expiresAt must be YYYY-MM-DDTHH:MM:SSZ',
                         dict(named_base, reason='bad-expires-at'))
        try:
            datetime.datetime.strptime(expires_at, '%Y-%m-%dT%H:%M:%SZ')
        except ValueError:
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion expiresAt is not a valid UTC timestamp',
                         dict(named_base, reason='bad-expires-at'))
        if expires_at < now():
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion has expired',
                         dict(named_base, reason='expired'))
        got_req_sha = assertion.get('requestSha256')
        got_mac = assertion.get('mac')
        if not isinstance(got_req_sha, str) or not HEX64_RE.match(got_req_sha):
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion requestSha256 must be 64-hex lowercase',
                         dict(named_base, reason='bad-request-sha256'))
        if not isinstance(got_mac, str) or not HEX64_RE.match(got_mac):
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion mac must be 64-hex lowercase',
                         dict(named_base, reason='bad-mac'))
        secret = None
        env_declared = isinstance(self.consent_assertion_keys_env, dict) and key_id in self.consent_assertion_keys_env
        if env_declared:
            env_name = self.consent_assertion_keys_env.get(key_id)
            if isinstance(env_name, str) and env_name:
                val = os.environ.get(env_name)
                if isinstance(val, str) and val:
                    secret = val
        elif isinstance(self.consent_assertion_keys, dict):
            val = self.consent_assertion_keys.get(key_id)
            if isinstance(val, str) and val:
                secret = val
        if not secret:
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion keyId is not configured on this platform',
                         dict(named_base, reason='unknown-key-id'))
        try:
            if mode == 'call':
                payload = {
                    'softwareId': message.get('softwareId') or rel.software_id,
                    'softwareVersion': message.get('softwareVersion'),
                    'capability': capability_name,
                    'arguments': message.get('arguments') if message.get('arguments') is not None else {},
                    'idempotencyKey': message.get('idempotencyKey'),
                    'profile': profile_name,
                    'runId': message.get('runId'),
                    'holder': message.get('holder'),
                }
                req_sha = canonical_sha256(payload)
                signing_input = '\n'.join([
                    CONSENT_ASSERTION_SCHEME, 'call', key_id,
                    str(payload['softwareId']), str(capability_name), str(profile_name),
                    req_sha, expires_at,
                ]).encode('utf-8')
            else:
                payload = {
                    'operation': operation,
                    'sessionKey': message.get('sessionKey'),
                    'softwareId': message.get('softwareId') or rel.software_id,
                    'softwareVersion': message.get('softwareVersion'),
                    'profile': profile_name,
                    'runId': message.get('runId'),
                    'holder': message.get('holder'),
                }
                req_sha = canonical_sha256(payload)
                signing_input = '\n'.join([
                    CONSENT_ASSERTION_SCHEME, 'session', key_id,
                    str(operation), str(payload['sessionKey']), str(payload['softwareId']), str(profile_name),
                    req_sha, expires_at,
                ]).encode('utf-8')
        except (TypeError, ValueError):
            raise Refuse('CONSENT_REQUIRED', 'request payload cannot be canonicalized for consent verification',
                         dict(named_base, reason='unserializable-payload'))
        if not hmac.compare_digest(got_req_sha, req_sha):
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion requestSha256 does not match this request',
                         dict(named_base, reason='request-sha256-mismatch'))
        expected_mac = hmac.new(secret.encode('utf-8'), signing_input, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(got_mac, expected_mac):
            raise Refuse('CONSENT_REQUIRED', 'consentAssertion mac verification failed',
                         dict(named_base, reason='mac-mismatch'))

    def check_consent(self, rel, operation, message):
        effective = self.validate_profiles()
        name = message.get('profile')
        if not isinstance(name, str) or not name or name not in effective:
            raise Refuse('PROFILE_NOT_DECLARED', 'this platform declares no such software profile',
                         {'configKey': 'softwareProfiles', 'profile': name,
                          'declared': sorted(effective)})
        capability = rel.capability(operation.get('capability')) or {}
        raw_suggested = capability.get('consent', 'auto')
        suggested = self.CONSENT_STRENGTH.get(raw_suggested, 2) if isinstance(raw_suggested, str) else 2
        insisted = self.CONSENT_STRENGTH[effective[name]]
        required = 'auto' if suggested == 0 and insisted == 0 else (
            'confirm-call' if max(suggested, insisted) == 2 else 'confirm-stage'
        )
        if required == 'auto':
            return
        self._verify_consent_assertion(
            'call', rel, message, name,
            capability_name=capability.get('name') or operation.get('capability'),
        )

    def check_credentials(self, rel, perms, message):
        given = list(message.get('credentialReferences') or [])
        for index, bad in enumerate(given):
            if not re.fullmatch(r'reference:[A-Za-z0-9._-]+', str(bad)):
                # The offending string is the shape a mistake takes when it is already a secret, so it is
                # never quoted back: a refusal that echoes the value writes that value into evidence and
                # into every ledger that keeps the answer.
                raise Refuse('INVALID_REQUEST', 'a credential reference must be `reference:<name>`; the '
                             'connector accepts no other form and never a literal, whatever the operation '
                             'needs', {'softwareId': rel.software_id, 'argument': 'credentialReferences',
                                       'index': index, 'why': 'not-a-reference',
                                       'length': len(str(bad))})
        wanted = [c for c in perms.get('credentials') or [] if c and c != 'none']
        if not wanted:
            return
        missing = [w for w in wanted if w not in given]
        if missing:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the operation needs credential references the request '
                         'does not carry', {'softwareId': rel.software_id, 'required': missing,
                                            'carried': given})

    REACH_ORDER = {'filesystem': ['none', 'read', 'workspace', 'system'],
                   'network': ['none', 'loopback', 'scoped', 'public']}

    @classmethod
    def _rank(cls, axis, value):
        base = str(value or 'none').split(':', 1)[0]
        order = cls.REACH_ORDER[axis]
        return order.index(base) if base in order else len(order)

    def check_profile(self, rel, perms, message):
        """Fail-closed validation across all declared profiles and all 5 permission axes."""
        effective = self.validate_profiles()
        name = message.get('profile')
        if not isinstance(name, str) or not name or name not in effective:
            raise Refuse('PROFILE_NOT_DECLARED', 'this platform declares no such software profile',
                         {'configKey': 'softwareProfiles.%s' % name,
                          'declared': sorted(effective)})
        profile = self.profiles[name]
        for axis in self.PROFILE_REQUIRED_AXES:
            needed = perms.get(axis)
            if not self._honours(profile.get(axis), needed):
                raise Refuse('PROFILE_NOT_DECLARED',
                             'the profile this call names does not declare the %s reach the capability asks for' % axis,
                             {'softwareId': rel.software_id, 'profile': name, axis: needed,
                              'declared': profile.get(axis)})

    def check_network(self, rel, perms, arguments):
        if perms.get('network') == 'none':
            for name, value in sorted((arguments or {}).items()):
                if isinstance(value, str) and URL_LIKE.match(value):
                    raise Refuse('EGRESS_DENIED', 'the capability declares no network egress but the '
                                 'arguments carry a URL',
                                 {'softwareId': rel.software_id, 'argument': name})
        if not self.allowed_hosts:
            return
        for value in (arguments or {}).values():
            if not isinstance(value, str) or not URL_LIKE.match(value):
                continue
            host = urllib.parse.urlparse(value).hostname or ''
            if host and host not in self.allowed_hosts:
                raise Refuse('EGRESS_DENIED', 'the target host is not in the platform allow list',
                             {'softwareId': rel.software_id, 'host': host,
                              'configKey': 'allowedHosts'})

    def check_paths(self, rel, arguments):
        if not self.project_roots:
            return
        for name, value in sorted((arguments or {}).items()):
            if not isinstance(value, str) or URL_LIKE.match(value) or not re.search(r'[\\/]', value):
                continue
            path = pathlib.Path(value)
            if path.is_absolute() and not any(self._within(root, path) for root in self.project_roots):
                raise Refuse('INVALID_REQUEST', 'an absolute path argument escapes the roots this platform '
                             'opens for the connector',
                             {'softwareId': rel.software_id, 'argument': name,
                              'roots': [str(r) for r in self.project_roots]})

    @staticmethod
    def _within(root, path):
        try:
            pathlib.Path(os.path.realpath(str(path))).relative_to(os.path.realpath(str(root)))
            return True
        except ValueError:
            return False

    # ------------------------------------------------------------------ attestation (D-60)

    def attest(self, rel, capability_name, decl, message=None):
        """Say what was actually verified. A CLI body is never asked for a tool list; only native MCP
        transports have that question, and only when the release says so."""
        if not rel.frozen:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the capability snapshot is not frozen, so the connector '
                         'cannot verify anything against a baseline',
                         {'softwareId': rel.software_id,
                          'field': 'capabilities.snapshot.json#frozen'})
        if capability_name not in rel.snapshot_names:
            raise Refuse('SOFTWARE_DRIFT', 'the requested capability is not in the frozen snapshot',
                         {'softwareId': rel.software_id, 'capability': capability_name,
                          'snapshot': rel.snapshot_names})
        item = rel.snapshot_capability(capability_name) or {}
        if item.get('frozen') is False:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the requested capability is still pending in the frozen '
                         'snapshot, so the connector will not dispatch it',
                         {'softwareId': rel.software_id, 'capability': capability_name,
                          'field': 'capabilities.snapshot.json#capabilities.%s.frozen' % capability_name})
        if decl.get('attestation') != 'native-tools-list':
            return {'mode': 'snapshot-only', 'frozenAt': rel.snapshot.get('generatedAt')}
        if rel.manifest.get('kind') not in ('mcp-stdio', 'mcp-http'):
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the release asks for a native capability list but its '
                         'transport is not native MCP; the connector will not fake the question',
                         {'softwareId': rel.software_id, 'kind': rel.manifest.get('kind'),
                          'field': 'connector.json#attestation'})
        live = sorted(self.native_tools(rel))
        expected = sorted(str(item.get('name')) for item in (rel.snapshot.get('runtime') or {}).get('tools') or []
                          if isinstance(item, dict) and item.get('name'))
        if expected and live != expected:
            raise Refuse('SOFTWARE_DRIFT', 'the live capability list differs from the frozen snapshot',
                         {'softwareId': rel.software_id, 'added': [n for n in live if n not in expected],
                          'removed': [n for n in expected if n not in live]})
        return {'mode': 'native-tools-list', 'frozenAt': rel.snapshot.get('generatedAt')}

    def native_tools(self, rel):
        transport = rel.manifest.get('transport') or {}
        url = transport.get('baseUrl') or transport.get('endpoint')
        if url:
            protocol = transport.get('protocol') or ''
            if protocol == 'mcp-sse':
                result = self.mcp_exchange(rel, 'tools/list', {})
                return sorted(str(item.get('name')) for item in result.get('tools') or []
                              if isinstance(item, dict) and item.get('name'))
            payload = self.post(url, {'method': 'tools/list'})
            return sorted(str(item.get('name')) for item in payload.get('tools') or []
                          if isinstance(item, dict) and item.get('name'))
        raise Refuse('CAPABILITY_UNAVAILABLE', 'native attestation was declared but the recipe names no '
                     'endpoint to ask', {'softwareId': rel.software_id, 'field': 'manifest.transport'})

    def post(self, url, body):
        request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                         headers={'content-type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode('utf-8'))

    @staticmethod
    def _sse_event(stream, timeout=20):
        """Read one bounded SSE event without persisting the session token."""
        deadline = time.time() + timeout
        event = None
        data = []
        while time.time() < deadline:
            line = stream.fp.readline()
            if not line:
                break
            text = line.decode('utf-8', 'replace').rstrip('\r\n')
            if text.startswith('event:'):
                event = text[6:].strip()
            elif text.startswith('data:'):
                data.append(text[5:].lstrip())
            elif text == '' and data:
                raw = '\n'.join(data)
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    parsed = raw
                return event, parsed
        raise Refuse('SOFTWARE_TIMEOUT', 'the MCP SSE endpoint did not return a complete event',
                     {'softwareId': '<native-mcp>', 'timeoutSeconds': timeout})

    def _mcp_post(self, endpoint, payload):
        request = urllib.request.Request(
            endpoint, data=json.dumps(payload, separators=(',', ':')).encode('utf-8'),
            headers={'Content-Type': 'application/json',
                     'Accept': 'application/json, text/event-stream'}, method='POST')
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                status = int(response.status)
                response.read()
                return status
        except urllib.error.HTTPError as error:
            raise Refuse('SOFTWARE_CALL_FAILED', 'the MCP session rejected a JSON-RPC request',
                         {'httpStatus': int(error.code)})
        except urllib.error.URLError as error:
            raise Refuse('GATEWAY_UNREACHABLE', 'the MCP session endpoint could not be reached',
                         {'reason': str(error.reason)[:120]})

    def mcp_exchange(self, rel, method, params):
        """Run one bounded Burp-style SSE MCP exchange on a fresh session."""
        transport = rel.manifest.get('transport') or {}
        base = str(transport.get('baseUrl') or transport.get('endpoint') or '')
        parsed = urllib.parse.urlparse(base)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the MCP recipe declares no usable HTTP origin',
                         {'softwareId': rel.software_id, 'field': 'manifest.transport.baseUrl'})
        request = urllib.request.Request(base, headers={
            'Accept': 'text/event-stream', 'Cache-Control': 'no-cache'}, method='GET')
        try:
            stream = urllib.request.urlopen(request, timeout=20)
        except urllib.error.URLError as error:
            raise Refuse('GATEWAY_UNREACHABLE', 'the MCP SSE origin could not be reached',
                         {'softwareId': rel.software_id, 'origin': '%s://%s:%s' %
                          (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)),
                          'reason': str(error.reason)[:120]})
        try:
            if int(stream.status) != 200:
                raise Refuse('SOFTWARE_CALL_FAILED', 'the MCP SSE origin returned a non-success status',
                             {'softwareId': rel.software_id, 'httpStatus': int(stream.status)})
            event, data = self._sse_event(stream)
            if event != 'endpoint' or not isinstance(data, str) or not data.startswith('?'):
                raise Refuse('SOFTWARE_CALL_FAILED', 'the MCP SSE origin returned no session endpoint',
                             {'softwareId': rel.software_id, 'event': event or '<none>'})
            endpoint = urllib.parse.urljoin(base.rstrip('/') + '/', data)
            ep = urllib.parse.urlparse(endpoint)
            if (ep.scheme, ep.hostname, ep.port or (443 if ep.scheme == 'https' else 80)) != \
                    (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)):
                raise Refuse('EGRESS_DENIED', 'the MCP session endpoint changed origin',
                             {'softwareId': rel.software_id, 'origin': '%s://%s:%s' %
                              (parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80))})
            self._mcp_post(endpoint, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                                      'params': {'protocolVersion': transport.get('protocolVersion', '2024-11-05'),
                                                 'capabilities': {},
                                                 'clientInfo': {'name': 'ai-software-connector', 'version': '1.0.4'}}})
            _, init = self._sse_event(stream)
            if not isinstance(init, dict) or 'result' not in init:
                raise Refuse('SOFTWARE_CALL_FAILED', 'MCP initialize returned no result',
                             {'softwareId': rel.software_id})
            self._mcp_post(endpoint, {'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}})
            request_id = 2
            self._mcp_post(endpoint, {'jsonrpc': '2.0', 'id': request_id, 'method': method,
                                      'params': params or {}})
            _, response = self._sse_event(stream)
            if not isinstance(response, dict):
                raise Refuse('SOFTWARE_CALL_FAILED', 'MCP returned a non-JSON response',
                             {'softwareId': rel.software_id})
            if response.get('error') is not None:
                raise Refuse('SOFTWARE_CALL_FAILED', 'MCP returned a JSON-RPC error',
                             {'softwareId': rel.software_id, 'jsonrpcError': response.get('error', {}).get('code')})
            return response.get('result') or {}
        finally:
            try:
                stream.close()
            except OSError:
                pass

    # ------------------------------------------------------------------ the eight steps, in order

    def call(self, message):
        rel = self.release(message['softwareId'], message.get('softwareVersion'))
        decl, provenance = self.declaration(rel)
        operation = self.operation(rel, decl, message['capability'])
        perms = self.permissions(rel, operation)
        attested = self.attest(rel, operation['capability'], decl, message)
        self.check_profile(rel, perms, message)
        self.check_paths(rel, message.get('arguments') or {})
        self.check_network(rel, perms, message.get('arguments') or {})
        self.check_credentials(rel, perms, message)
        self.check_consent(rel, operation, message)
        self.validate_arguments(rel, operation, message.get('arguments') or {})
        key = message['idempotencyKey']
        prior = self.read_index()['byIdempotencyKey'].get(key)
        if prior:
            return dict(prior['result'], replayed=True, evidencePath=prior['evidencePath'])
        try:
            return self.dispatch(rel, decl, operation, message, attested, provenance, key)
        finally:
            # Whatever happened after the secret was written - a refusal, a timeout, a body that could
            # not start - the file goes with it. A credential that outlives its call is a leak.
            self._discard_pending()

    def dispatch(self, rel, decl, operation, message, attested, provenance, key):
        mode, keys = self.instance_keys(rel, decl)
        keys = keys + self.exclusive_keys(rel, decl)
        holder = message.get('runId') or message.get('holder') or 'adhoc'
        claimed = []
        try:
            for lock_key in keys:
                if not self.claim(lock_key, holder):
                    raise Refuse('SOFTWARE_BUSY', 'another holder owns %s; nothing was dispatched' % lock_key,
                                 {'key': lock_key, 'mode': mode, 'holder': holder}, retryable=True)
                claimed.append(lock_key)
            return self.invoke(rel, decl, operation, message, mode, attested, provenance, key)
        finally:
            for lock_key in claimed:
                self.release_lock(lock_key, holder)

    def invoke(self, rel, decl, operation, message, mode, attested, provenance, key):
        adapter = decl.get('adapter') or 'generic-cli'
        if adapter == 'desktop-session':
            raise Refuse('INVALID_REQUEST', 'this release is driven through a session; open one instead of '
                         'a one-shot call', {'softwareId': rel.software_id, 'adapter': adapter,
                                             'operation': operation['capability'],
                                             'use': 'software.session'})
        capability = rel.capability(operation['capability']) or {}
        invocation = capability.get('invocation') or {}
        body = self.body(rel)
        state, detail = self.body_digest_state(rel)
        if state == 'mismatch':
            raise Refuse('SOFTWARE_DRIFT', 'the installed body does not match the digest the recipe pins',
                         detail)
        if state == 'unverifiable':
            raise Refuse('CAPABILITY_UNAVAILABLE', 'the connector cannot verify the body against the recipe, '
                         'so it will not dispatch through an unchecked install',
                         dict(detail, softwareId=rel.software_id))
        if adapter == 'mcp-proxy' and (rel.manifest.get('transport') or {}).get('protocol') in ('mcp-sse', 'mcp-stdio', 'mcp-streamable-http'):
            return self.invoke_mcp(rel, decl, operation, message, mode, attested, provenance, key, body, state)
        interpreter, alias = self.interpreter_for(rel, decl, body)
        recipe = rel.recipe(self.platform)
        argv = self.build_argv(rel, recipe, invocation, interpreter, body,
                               message.get('arguments') or {}, decl)
        credential = self.materialize(rel, decl, self.permissions(rel, operation))
        if credential:
            # A defaults file is only read as the client's own first argument. When the launcher is an
            # interpreter, that means after the script name - "first" is first for the program, not first
            # for whatever process the recipe happens to start.
            index = 2 if len(argv) > 1 and os.path.realpath(argv[1]).lower() == \
                os.path.realpath(str(body)).lower() else 1
            argv = argv[:index] + credential['argv'] + argv[index:]
        redacted = self._redact(argv, credential)
        timeout = max(1, min(int(message.get('timeoutSeconds') or invocation.get('timeout') or 300), 3600))
        before = self.snapshot_files()
        sequence = self.next_sequence(self.call_root)
        call_dir = self.call_root / str(sequence)
        evidence_path = 'evidence/%s/%d/request.json' % (CALL_ROOT_NAME, sequence)
        request_doc = {'schema': CALL, 'kind': 'request', 'softwareId': rel.software_id,
                       'softwareVersion': rel.version, 'capability': operation['capability'],
                       'arguments': message.get('arguments') or {}, 'idempotencyKey': key,
                       'runId': message.get('runId'), 'adapter': adapter, 'argv': redacted,
                       'timeoutSeconds': timeout, 'cwd': str(body.parent),
                       'credential': None if credential is None else
                       {'reference': credential['reference'], 'format': credential['format'],
                        'file': str(credential['path']), 'injectedArguments': len(credential['argv'])},
                       'attestation': attested, 'declaration': provenance,
                       'interpreterAlias': alias, 'bodyDigestState': state, 'at': now()}
        self._write_line(call_dir / 'request.json', request_doc)
        try:
            process = subprocess.run(argv, capture_output=True, timeout=timeout, cwd=str(body.parent))
        except subprocess.TimeoutExpired:
            self._write_line(call_dir / 'response.json',
                             {'schema': CALL, 'kind': 'response', 'ok': False,
                              'error': {'code': 'SOFTWARE_TIMEOUT', 'retryable': False,
                                        'message': 'the body did not answer within %ds' % timeout,
                                        'named': {'softwareId': rel.software_id, 'timeoutSeconds': timeout}}})
            raise Refuse('SOFTWARE_TIMEOUT', 'the body did not answer within the timeout',
                         {'softwareId': rel.software_id, 'timeoutSeconds': timeout})
        except OSError as error:
            self._write_line(call_dir / 'response.json',
                             {'schema': CALL, 'kind': 'response', 'ok': False,
                              'error': {'code': 'SOFTWARE_CALL_FAILED', 'retryable': False,
                                        'message': 'the body could not be started: %s' % error,
                                        'named': {'softwareId': rel.software_id, 'errno': getattr(error, 'errno', None)}}})
            raise Refuse('SOFTWARE_CALL_FAILED', 'the body could not be started',
                         {'softwareId': rel.software_id, 'reason': str(error)[:200]})
        payload = {'stdout': process.stdout.decode('utf-8', 'replace'),
                   'stderr': process.stderr.decode('utf-8', 'replace'),
                   'exitCode': process.returncode, 'argvSha256': digest(argv)}
        allowed = invocation.get('successExitCodes') or [0]
        output_digest = digest(payload)
        artifacts = self.record_artifacts(call_dir, before)
        # `ai-software-call/v1`'s result is additionalProperties:false over eight keys, so everything
        # the connector additionally knows goes next to the answer, into the evidence directory - and
        # `software.artifact` / `software.evidence` are how a later reader gets it back.
        self._write(call_dir / 'connector.json',
                    {'schema': 'ai-software-call-context/v1', 'sequence': sequence, 'adapter': adapter,
                     'declaration': provenance, 'attestation': attested,
                     'capabilitySucceeded': process.returncode in allowed, 'argv': argv,
                     'cwd': str(body.parent), 'artifactIndex': 'artifacts.json', 'at': now()})
        result = {'outputSha256': output_digest, 'exitCode': int(process.returncode),
                  'instanceMode': mode, 'output': payload, 'replayed': False,
                  'evidencePath': evidence_path,
                  'requestSha256': file_sha256(call_dir / 'request.json')}
        self.evidence_answer(call_dir, {'schema': CALL, 'kind': 'response', 'ok': True, 'result': result})
        self.remember(key, {'sequence': sequence, 'evidencePath': evidence_path,
                            'result': {k: result[k] for k in ('outputSha256', 'exitCode', 'instanceMode',
                                                              'requestSha256')}})
        return result

    def invoke_mcp(self, rel, decl, operation, message, mode, attested, provenance, key, body, state):
        """Dispatch a native MCP operation without starting the GUI jar as a CLI."""
        capability = operation['capability']
        frozen_name = ((rel.capability(capability) or {}).get('invocation') or {}).get('frozenToolName')
        arguments = message.get('arguments') or {}
        if capability == 'mcpListTools':
            method, params = 'tools/list', {}
        elif capability == 'mcpCallTool' or frozen_name:
            tool_name = frozen_name or arguments.get('toolName')
            tool_args = arguments if frozen_name else arguments.get('arguments') or {}
            runtime_tools = (rel.snapshot.get('runtime') or {}).get('tools') or []
            tool = next((item for item in runtime_tools if isinstance(item, dict) and
                         item.get('name') == tool_name), None)
            if tool is None:
                raise Refuse('CAPABILITY_UNAVAILABLE', 'the requested MCP tool is not in the frozen live list',
                             {'softwareId': rel.software_id, 'toolName': tool_name,
                              'field': 'capabilities.snapshot.json#runtime.tools'})
            tool_schema = tool.get('inputSchema')
            if tool_schema:
                try:
                    from jsonschema import Draft202012Validator
                    errors = sorted(Draft202012Validator(tool_schema).iter_errors(tool_args),
                                    key=lambda error: list(error.path))
                except ImportError:
                    raise Refuse('CAPABILITY_UNAVAILABLE', 'the connector cannot validate the frozen MCP tool '
                                 'schema because no JSON Schema validator is importable',
                                 {'softwareId': rel.software_id, 'toolName': tool_name})
                if errors:
                    first = errors[0]
                    raise Refuse('INVALID_REQUEST', 'the MCP tool arguments do not match its frozen input schema',
                                 {'softwareId': rel.software_id, 'toolName': tool_name,
                                  'jsonPointer': '/' + '/'.join(str(item) for item in first.path),
                                  'rule': str(first.validator), 'count': len(errors)})
            method, params = 'tools/call', {'name': tool_name, 'arguments': tool_args}
        else:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'this MCP release exposes only the generic native operations',
                         {'softwareId': rel.software_id, 'operation': capability})
        timeout = max(1, min(int(message.get('timeoutSeconds') or 300), 3600))
        before = self.snapshot_files()
        sequence = self.next_sequence(self.call_root)
        call_dir = self.call_root / str(sequence)
        evidence_path = 'evidence/%s/%d/request.json' % (CALL_ROOT_NAME, sequence)
        request_doc = {'schema': CALL, 'kind': 'request', 'softwareId': rel.software_id,
                       'softwareVersion': rel.version, 'capability': capability,
                       'arguments': arguments, 'idempotencyKey': key, 'runId': message.get('runId'),
                       'adapter': decl.get('adapter') or 'mcp-proxy', 'argv': ['<' + (rel.manifest.get('transport') or {}).get('protocol', 'mcp') + '>', method],
                       'timeoutSeconds': timeout, 'cwd': str(body.parent), 'credential': None,
                       'attestation': attested, 'declaration': provenance, 'interpreterAlias': None,
                       'bodyDigestState': state, 'at': now()}
        self._write_line(call_dir / 'request.json', request_doc)
        try:
            result_payload = self.mcp_exchange(rel, method, params)
        except Refuse as refusal:
            self._write_line(call_dir / 'response.json',
                             {'schema': CALL, 'kind': 'response', 'ok': False,
                              'error': {'code': refusal.code, 'retryable': refusal.retryable,
                                        'message': refusal.message, 'named': refusal.named}})
            raise
        output_text = json.dumps(result_payload, ensure_ascii=False, sort_keys=True)
        payload = {'stdout': output_text, 'stderr': '', 'exitCode': 0,
                   'argvSha256': digest([(rel.manifest.get('transport') or {}).get('protocol', 'mcp'), method])}
        output_digest = digest(payload)
        artifacts = self.record_artifacts(call_dir, before)
        self._write(call_dir / 'connector.json',
                    {'schema': 'ai-software-call-context/v1', 'sequence': sequence,
                     'adapter': decl.get('adapter') or 'mcp-proxy', 'declaration': provenance,
                     'attestation': attested, 'capabilitySucceeded': True,
                     'mcpMethod': method, 'mcpEndpoint': (self.config.get('nativeMcpServers') or {}).get(rel.software_id, {}).get('endpoint'),
                     'toolName': frozen_name or arguments.get('toolName'), 'artifactIndex': 'artifacts.json', 'at': now()})
        result = {'outputSha256': output_digest, 'exitCode': 0, 'instanceMode': mode,
                  'output': payload, 'replayed': False, 'evidencePath': evidence_path,
                  'requestSha256': file_sha256(call_dir / 'request.json')}
        self.evidence_answer(call_dir, {'schema': CALL, 'kind': 'response', 'ok': True, 'result': result})
        self.remember(key, {'sequence': sequence, 'evidencePath': evidence_path,
                            'result': {k: result[k] for k in ('outputSha256', 'exitCode', 'instanceMode',
                                                              'requestSha256')}})
        return result

    # ------------------------------------------------------------------ artifacts

    def snapshot_files(self):
        seen = {}
        skip = [os.path.realpath(str(p)) for p in
                (self.call_root, self.session_root, self.lock_root, self.credential_workspace)]
        for root in self.artifact_roots:
            if not root.is_dir():
                continue
            for path in root.rglob('*'):
                if len(seen) >= ARTIFACT_CAP * 10:
                    break
                try:
                    if not path.is_file() or path.is_symlink():
                        continue
                    if any(self._under(path, s) for s in skip):
                        continue
                    stat = path.stat()
                    seen[path.as_posix()] = (int(stat.st_mtime_ns), stat.st_size)
                except OSError:
                    continue
        return seen

    @staticmethod
    def _under(path, real_parent):
        try:
            pathlib.Path(os.path.realpath(str(path))).relative_to(real_parent)
            return True
        except ValueError:
            return False

    def record_artifacts(self, call_dir, before):
        after = self.snapshot_files()
        changed = [p for p, meta in sorted(after.items()) if before.get(p) != meta]
        rows = []
        for raw in changed[:ARTIFACT_CAP]:
            path = pathlib.Path(raw)
            try:
                rows.append({'path': raw, 'size': path.stat().st_size, 'sha256': file_sha256(path)})
            except OSError:
                continue
        self._write(call_dir / 'artifacts.json', {'schema': 'ai-software-artifacts/v1',
                                                  'files': rows, 'at': now()})
        return rows

    # ------------------------------------------------------------------ inventory / instance

    def inventory(self, message):
        rel = self.release(message['softwareId'], message.get('softwareVersion'))
        capabilities = []
        for item in rel.manifest.get('capabilities') or []:
            snapshot = rel.snapshot_capability(item['name']) or {}
            row = {'name': item['name']}
            if item.get('nativeName'):
                row['description'] = '%s (frozen %s)' % (item['nativeName'], 'yes' if rel.frozen else 'no')
            if snapshot.get('inputSchemaRef'):
                row['inputSchema'] = read_json(rel.directory / snapshot['inputSchemaRef'])
            capabilities.append(row)
        # `frozen` is a registered deviation (D-85): ai-run-lock/v1.3 records `inventory.frozen` and
        # wf-runner 0.10.1 reads it (engine.py:660), but the published inventoryResponse is
        # additionalProperties:false without that key - so `_gateway` 1.0.0 was never schema-valid
        # either. Dropping it would break the engine that is already shipped; the connector keeps
        # answering it and the selftest names this as the one documented excess key.
        return {'schema': INVENTORY, 'kind': 'response', 'ok': True, 'softwareId': rel.software_id,
                'installedVersion': rel.version, 'frozen': rel.frozen, 'capabilities': capabilities}

    def instance(self, message):
        operation, software_id = message['operation'], message['softwareId']
        rel = self.release(software_id)
        decl, _ = self.declaration(rel)
        mode, keys = self.instance_keys(rel, decl)
        keys = keys + self.exclusive_keys(rel, decl)
        key = '%s:%s' % (software_id, message['key'])
        holder = message.get('holder')
        if operation == 'status':
            owners = []
            for lock_key in [key] + keys:
                path = self.lock_file(lock_key)
                if path.is_file():
                    owners.append(json.loads(path.read_text(encoding='utf-8')).get('holder'))
            return {'schema': INSTANCE, 'kind': 'response', 'ok': True,
                    'state': 'claimed' if owners else 'idle',
                    'holder': next((o for o in owners if o), None), 'queued': 0}
        if operation == 'claim':
            if not holder:
                raise Refuse('INVALID_REQUEST', 'a claim names its holder', {'missing': 'holder'})
            if not keys and mode == 'per-run':
                keys = [key]
            claimed = []
            for lock_key in keys or [key]:
                if not self.claim(lock_key, holder):
                    for done in claimed:
                        self.release_lock(done, holder)
                    return {'schema': INSTANCE, 'kind': 'response', 'ok': False,
                            'state': 'busy', 'holder': holder, 'queued': 0,
                            'error': {'code': 'SOFTWARE_BUSY', 'retryable': True,
                                      'message': 'another holder owns %s' % lock_key,
                                      'named': {'key': lock_key, 'mode': mode}}}
                claimed.append(lock_key)
            return {'schema': INSTANCE, 'kind': 'response', 'ok': True, 'state': 'claimed',
                    'holder': holder, 'queued': 0}
        if operation == 'release':
            for lock_key in keys or [key]:
                self.release_lock(lock_key, holder)
            return {'schema': INSTANCE, 'kind': 'response', 'ok': True, 'state': 'idle',
                    'holder': None, 'queued': 0}
        raise Refuse('INVALID_REQUEST', 'unknown instance operation', {'operation': operation})

    # ------------------------------------------------------------------ sessions

    def session_dir(self, key):
        return self.lock_root / 'sessions' / (hashlib.sha256(key.encode('utf-8')).hexdigest() + '.json')

    # --- the three operating-system questions, each answered by a platform provider -------------
    # A session is the one place the connector has to touch the host: something has to be started, asked
    # whether it is still there, and stopped. Those three are delegated to commands the platform registers,
    # so shared code names no operating system, no detach flag and no process API (BP-2). With no launch
    # provider the honest answer stays INTERACTIVE_REQUIRED - a human step, not a simulated success.

    def _provider(self, kind):
        provider = list(self.config.get('session%s' % kind) or [])
        if not provider:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'this platform declares no session %s provider' % kind,
                         {'configKey': 'session%s' % kind})
        return provider

    def _ask_provider(self, kind, arguments):
        proc = subprocess.run([str(part) for part in self._provider(kind)] + [str(a) for a in arguments],
                              capture_output=True, timeout=60)
        return proc

    def session_launch(self, rel, body):
        arguments = [str(body)] + [str(a) for a in (self.session_launch_arguments or {}).get(
            rel.software_id) or []]
        proc = self._ask_provider('Launch', arguments)
        if proc.returncode != 0:
            raise Refuse('SOFTWARE_CALL_FAILED', 'the platform could not start this software',
                         {'softwareId': rel.software_id, 'exitCode': int(proc.returncode),
                          'stdout': 'withheld'})
        try:
            payload = json.loads(proc.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
            return int(payload['pid'])
        except (ValueError, KeyError, IndexError):
            raise Refuse('SOFTWARE_CALL_FAILED', 'the launch provider answered without a pid',
                         {'configKey': 'sessionLaunch', 'softwareId': rel.software_id})

    def session_alive(self, pid):
        return self._ask_provider('Liveness', [pid]).returncode == 0

    def _close_record(self, key, record_path, holder):
        self.release_lock('session:' + key, holder)
        try:
            record_path.unlink()
        except OSError:
            pass

    def session_stop(self, pid):
        if self._ask_provider('Terminate', [pid]).returncode != 0:
            # Keep the lock: a session that could not be stopped is not free, and pretending otherwise
            # lets a second holder walk into a window that is still on screen.
            raise Refuse('SOFTWARE_CALL_FAILED', 'the session could not be terminated; its lock is kept',
                         {'pid': pid, 'configKey': 'sessionTerminate'})

    def session(self, message):
        operation = message['operation']
        rel = self.release(message['softwareId'], message.get('softwareVersion'))
        decl, provenance = self.declaration(rel)
        key = '%s/%s' % (rel.software_id, message['sessionKey'])
        holder = message.get('holder') or message.get('runId') or 'adhoc'
        record_path = self.session_dir(key)
        profile = message.get('profile')
        effective = None
        if 'profile' in message and profile is not None:
            effective = self.validate_profiles()
            if not isinstance(profile, str) or not profile or profile not in effective:
                raise Refuse('PROFILE_NOT_DECLARED', 'this platform declares no such software profile',
                             {'configKey': 'softwareProfiles.%s' % profile,
                              'declared': sorted(effective)})
        if operation == 'status':
            if not record_path.is_file():
                return {'schema': SESSION, 'kind': 'response', 'ok': True, 'state': 'SESSION_CLOSED',
                        'sessionKey': message['sessionKey']}
            record = read_json(record_path)
            if record.get('holder') != holder:
                return {'schema': SESSION, 'kind': 'response', 'ok': False, 'state': 'SESSION_BUSY',
                        'error': {'code': 'SOFTWARE_BUSY', 'retryable': True,
                                  'message': 'this session belongs to another holder',
                                  'named': {'sessionKey': message['sessionKey'], 'mode': decl.get('sessionModel')}}}
            if record.get('pid') and not self.session_alive(record['pid']):
                # The window went away on its own (or someone closed it). The record is dropped so the
                # next holder is not refused by a session that no longer exists.
                self._close_record(key, record_path, holder)
                return {'schema': SESSION, 'kind': 'response', 'ok': True, 'state': 'SESSION_CLOSED',
                        'sessionKey': message['sessionKey']}
            return self.session_answer(record)
        if operation == 'close':
            if record_path.is_file():
                record = read_json(record_path)
                if record.get('holder') not in (None, holder):
                    raise Refuse('SOFTWARE_BUSY', 'this session belongs to another holder',
                                 {'sessionKey': message['sessionKey'], 'mode': decl.get('sessionModel')},
                                 retryable=True)
                if record.get('pid'):
                    self.session_stop(record['pid'])
                self._close_record(key, record_path, holder)
            sequence = self.next_sequence(self.session_root)
            directory = self.session_root / str(sequence)
            self._write_line(directory / 'request.json',
                             {'schema': SESSION, 'kind': 'request', 'operation': 'close',
                              'softwareId': rel.software_id, 'softwareVersion': rel.version,
                              'sessionKey': message['sessionKey'], 'holder': holder, 'at': now()})
            answer = {'schema': SESSION, 'kind': 'response', 'ok': True, 'state': 'SESSION_CLOSED',
                      'sessionKey': message['sessionKey'],
                      'evidencePath': 'evidence/%s/%d/request.json' % (SESSION_ROOT_NAME, sequence)}
            self._write_line(directory / 'response.json', answer)
            return answer
        if operation != 'open':
            raise Refuse('INVALID_REQUEST', 'unknown session operation', {'operation': operation})
        if effective is None:
            effective = self.validate_profiles()
        if not isinstance(profile, str) or not profile or profile not in effective:
            raise Refuse('PROFILE_NOT_DECLARED', 'this platform declares no such software profile',
                         {'configKey': 'softwareProfiles.%s' % profile, 'declared': sorted(effective)})
        if decl.get('requiresConsent') or effective[profile] != 'auto':
            self._verify_consent_assertion(
                'session', rel, message, profile,
                operation=operation,
            )
        self.check_session_boundary(rel, decl, profile)
        lock_key = 'session:' + key
        if not self.claim(lock_key, holder):
            return {'schema': SESSION, 'kind': 'response', 'ok': False, 'state': 'SESSION_BUSY',
                    'error': {'code': 'SOFTWARE_BUSY', 'retryable': True,
                              'message': 'a session for this key is already held',
                              'named': {'sessionKey': message['sessionKey'], 'mode': decl.get('sessionModel')}}}
        body = self.bodies.get(rel.software_id)
        if body is None or not body.is_file():
            self.release_lock(lock_key, holder)
            return {'schema': SESSION, 'kind': 'response', 'ok': False, 'state': 'NOT_INSTALLED',
                    'sessionKey': message['sessionKey'],
                    'error': {'code': 'SOFTWARE_NOT_INSTALLED', 'retryable': False,
                              'message': 'this platform has no installed body for the recipe',
                              'named': {'configKey': 'bodies.%s' % rel.software_id}}
                    }
        record = {'schema': 'ai-software-session-record/v1', 'sessionKey': message['sessionKey'],
                  'softwareId': rel.software_id, 'softwareVersion': rel.version, 'holder': holder,
                  'adapter': decl.get('adapter'), 'profile': profile, 'declaration': provenance,
                  'openedAt': now()}
        attach_pid = message.get('attachPid')
        if attach_pid is not None:
            # D-90: attach to a process the human started. The connector verifies liveness through
            # the platform's liveness provider before claiming the session, marks the record as
            # attached (never launched), and refuses with a structured error when the pid is gone -
            # it will not quietly start a replacement process.
            if not isinstance(attach_pid, int) or isinstance(attach_pid, bool) or attach_pid < 1:
                self.release_lock(lock_key, holder)
                raise Refuse('INVALID_REQUEST', 'attachPid must be a positive integer',
                             {'softwareId': rel.software_id, 'got': str(attach_pid)[:40]})
            if not self.session_alive(attach_pid):
                self.release_lock(lock_key, holder)
                return {'schema': SESSION, 'kind': 'response', 'ok': False, 'state': 'ATTACH_FAILED',
                        'sessionKey': message['sessionKey'],
                        'error': {'code': 'SOFTWARE_CALL_FAILED', 'retryable': False,
                                  'message': 'the attach target is not running; the connector will '
                                             'not start one in its place',
                                  'named': {'attachPid': attach_pid, 'softwareId': rel.software_id}}}
            record['pid'] = attach_pid
            record['attached'] = True
            record['state'] = 'SESSION_READY'
        elif decl.get('adapter') == 'desktop-session' and (
                not self.allow_gui_launch or not self.config.get('sessionLaunch')):
            record['state'] = 'INTERACTIVE_REQUIRED'
            record['interactivePrompt'] = {
                'reason': 'the connector does not pretend a GUI opened',
                'instructions': list(decl.get('sessionInstructions') or
                                     ['start %s natively, then ask session.status with sessionKey %s'
                                      % (rel.software_id, message['sessionKey'])])}
            if not self.allow_gui_launch:
                record['interactivePrompt']['reason'] = 'launching a desktop session needs consent for ' \
                                                        'this call (config.allowGuiLaunch is off)'
            elif not self.config.get('sessionLaunch'):
                record['interactivePrompt']['reason'] = 'this platform declares no sessionLaunch provider, ' \
                                                        'so the connector will not guess how to start it'
        else:
            if decl.get('adapter') == 'desktop-session':
                record['pid'] = self.session_launch(rel, body)
            record['state'] = 'SESSION_READY'
            endpoint = self.declared_endpoint(rel)
            if endpoint:
                record['endpoint'] = endpoint
        self._write(record_path, record)
        sequence = self.next_sequence(self.session_root)
        directory = self.session_root / str(sequence)
        self._write_line(directory / 'request.json',
                         dict(message, schema=SESSION, kind='request', at=now()))
        answer = self.session_answer(record)
        answer['evidencePath'] = 'evidence/%s/%d/request.json' % (SESSION_ROOT_NAME, sequence)
        self._write_line(directory / 'response.json', answer)
        return answer

    def check_session_boundary(self, rel, decl, profile):
        """A session that reaches a declared endpoint is a network egress, so the profile named for it is
        the ceiling - and this answer comes before anything is started or locked."""
        endpoint = self.declared_endpoint(rel)
        if endpoint is None or not profile:
            return
        declared = self.profiles.get(profile) or {}
        hosts, ports = declared.get('hosts') or [], declared.get('ports') or []
        if hosts and endpoint['host'] not in hosts:
            raise Refuse('EGRESS_DENIED', 'the session endpoint host is not in the profile it opens under',
                         {'softwareId': rel.software_id, 'profile': profile, 'host': endpoint['host'],
                          'declared': hosts})
        if ports and endpoint['port'] not in ports:
            raise Refuse('EGRESS_DENIED', 'the session endpoint port is not in the profile it opens under',
                         {'softwareId': rel.software_id, 'profile': profile, 'port': endpoint['port'],
                          'declared': ports})

    def declared_endpoint(self, rel):
        transport = rel.manifest.get('transport') or {}
        url = transport.get('baseUrl') or transport.get('endpoint')
        if not url:
            return None
        parsed = urllib.parse.urlparse(str(url))
        if not parsed.hostname or not parsed.port:
            return None
        kind = rel.manifest.get('kind')
        return {'host': parsed.hostname, 'port': int(parsed.port),
                'transport': kind if kind in ('mcp-stdio', 'mcp-http') else 'mcp-http'}

    def session_answer(self, record):
        """The session response is additionalProperties:false, so what the connector knows beyond the
        contract (declaration provenance, adapter) stays in the platform-side session record."""
        answer = {'schema': SESSION, 'kind': 'response', 'ok': True, 'state': record['state'],
                  'sessionKey': record['sessionKey']}
        if record.get('endpoint'):
            answer['endpoint'] = record['endpoint']
        if record['state'] == 'INTERACTIVE_REQUIRED':
            answer['interactivePrompt'] = record['interactivePrompt']
        return answer

    # ------------------------------------------------------------------ admin entries

    def row(self, software_id, with_health=False):
        rel = self.release(software_id)
        decl, provenance = self.declaration(rel)
        body = self.bodies.get(software_id)
        row = {'softwareId': software_id, 'softwareVersion': rel.version, 'kind': rel.manifest.get('kind'),
               'adapter': decl.get('adapter'), 'transports': decl.get('transports'),
               'sessionModel': decl.get('sessionModel'), 'requiresConsent': decl.get('requiresConsent'),
               'snapshotFrozen': rel.frozen, 'capabilities': rel.snapshot_names,
               'declaration': provenance, 'installed': bool(body and body.is_file()),
               'interpreterAlias': decl.get('interpreterAlias'),
               'attestation': decl.get('attestation', 'snapshot-only')}
        if with_health:
            state, detail = self.body_digest_state(rel)
            row['bodyDigest'] = state
            row['bodyDigestDetail'] = detail
            blockers = []
            if not rel.frozen:
                blockers.append({'code': 'CAPABILITY_UNAVAILABLE',
                                 'named': {'field': 'capabilities.snapshot.json#frozen'},
                                 'what': 'the capability snapshot is not frozen'})
            if state == 'missing':
                blockers.append({'code': 'SOFTWARE_NOT_INSTALLED', 'named': detail,
                                 'what': 'no installed body'})
            elif state == 'mismatch':
                blockers.append({'code': 'SOFTWARE_DRIFT', 'named': detail,
                                 'what': 'the body digest differs from the recipe'})
            elif state == 'unverifiable':
                blockers.append({'code': 'CAPABILITY_UNAVAILABLE', 'named': detail,
                                 'what': 'the body cannot be verified against the recipe'})
            row['dispatchable'] = not blockers
            row['blocking'] = blockers
        return row

    def admin(self, message):
        operation = message['operation']
        ids = [message['softwareId']] if message.get('softwareId') else \
            sorted(e.get('id') for e in self.registry().get('software') or [] if e.get('id'))
        if operation == 'software.list':
            return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                    'result': {'software': [self.row(i) for i in ids]}}
        if operation == 'software.health':
            rows = []
            for software_id in ids:
                try:
                    rows.append(self.row(software_id, with_health=True))
                except Refuse as refusal:
                    rows.append({'softwareId': software_id, 'dispatchable': False,
                                 'blocking': [{'code': refusal.code, 'named': refusal.named,
                                               'what': refusal.message}]})
            return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                    'result': {'software': rows, 'lockScope': 'platform-internal'}}
        if operation == 'software.describe':
            rel = self.release(ids[0], message.get('softwareVersion'))
            decl, provenance = self.declaration(rel)
            operations = {}
            for name, item in sorted((decl.get('operations') or {}).items()):
                entry = dict(item)
                if message.get('withSchemas'):
                    for ref_key in ('inputSchemaRef', 'outputSchemaRef'):
                        if entry.get(ref_key):
                            entry[ref_key.replace('Ref', '')] = read_json(rel.directory / entry[ref_key])
                operations[name] = entry
            return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                    'result': {'softwareId': rel.software_id, 'softwareVersion': rel.version,
                               'declaration': provenance, 'adapter': decl.get('adapter'),
                               'connectorRuntime': decl.get('connectorRuntime'),
                               'upstreamVersion': rel.manifest.get('upstreamVersion'),
                               'snapshotRuntime': (rel.snapshot.get('runtime') or {}),
                               'operations': operations}}
        if operation == 'software.evidence':
            root = self.session_root if message.get('kindOfRecord') == 'session' else self.call_root
            sequences = sorted(int(p.name) for p in root.iterdir() if p.is_dir() and p.name.isdigit()) \
                if root.is_dir() else []
            if message.get('sequence') is not None:
                wanted = int(message['sequence'])
                if wanted not in sequences:
                    raise Refuse('INVALID_REQUEST', 'no such evidence sequence on this run',
                                 {'sequence': wanted, 'known': sequences})
                directory = root / str(wanted)
                documents = {}
                for path in sorted(directory.glob('*.json')):
                    documents[path.name] = {'document': read_json(path), 'sha256': file_sha256(path)}
                return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                        'result': {'root': root.name, 'sequence': wanted, 'documents': documents}}
            return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                    'result': {'root': root.name, 'sequences': sequences}}
        if operation == 'software.artifact':
            root = self.call_root
            if message.get('sequence') is None:
                raise Refuse('INVALID_REQUEST', 'an artifact read names the call sequence it belongs to',
                             {'missing': 'sequence'})
            path = root / str(int(message['sequence'])) / 'artifacts.json'
            if not path.is_file():
                raise Refuse('INVALID_REQUEST', 'that call recorded no artifact index',
                             {'sequence': message['sequence'], 'expected': str(path)})
            files = read_json(path).get('files') or []
            if message.get('path') is not None:
                hits = [f for f in files if f['path'] == message['path']]
                if not hits:
                    raise Refuse('INVALID_REQUEST', 'that path is not in the recorded artifacts',
                                 {'sequence': message['sequence'], 'path': message['path'],
                                  'recorded': [f['path'] for f in files]})
                return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                        'result': {'artifact': hits[0]}}
            return {'schema': ADMIN, 'kind': 'response', 'ok': True, 'operation': operation,
                    'result': {'sequence': int(message['sequence']), 'files': files}}
        raise Refuse('INVALID_REQUEST', 'unknown admin operation',
                     {'operation': operation, 'offered': ['software.list', 'software.describe',
                                                          'software.health', 'software.call',
                                                          'software.session', 'software.artifact',
                                                          'software.evidence']})

    # ------------------------------------------------------------------ envelope

    REQUIRED_KEYS = {INVENTORY: ('softwareId',), INSTANCE: ('operation', 'softwareId', 'key'),
                     SESSION: ('operation', 'softwareId', 'sessionKey', 'timeoutSeconds'),
                     ADMIN: ('operation',)}

    def check_envelope(self, message):
        if not isinstance(message, dict):
            raise Refuse('INVALID_REQUEST', 'a connector message is one JSON object',
                         {'got': type(message).__name__})
        schema = message.get('schema')
        if schema not in ENVELOPES:
            raise Refuse('INVALID_REQUEST', 'unknown connector request schema',
                         {'schema': schema, 'known': list(ENVELOPES)})
        # `kind` is omitted by the engine's own gateway messages (wf-runner 0.10.1 builds
        # {'schema': 'ai-software-inventory/v1' | 'ai-software-call/v1', ...} with no kind at all,
        # engine.py:643 and :727) even though the published request shapes require it - the same
        # family as D-86. Absent kind therefore means "request"; a wrong kind is still refused.
        # Nothing else about the envelope is loosened: every required key of each shape is still
        # checked, and unknown call keys are still refused.
        if message.get('kind', 'request') != 'request':
            raise Refuse('INVALID_REQUEST', 'a connector request carries kind "request"',
                         {'schema': schema, 'kind': message.get('kind')})
        if schema == CALL:
            required = ('softwareId', 'capability', 'arguments', 'idempotencyKey', 'timeoutSeconds')
        else:
            required = self.REQUIRED_KEYS[schema]
        missing = [key for key in required if key not in message]
        if missing:
            raise Refuse('INVALID_REQUEST', 'the request is missing keys the contract requires',
                         {'schema': schema, 'missing': missing})
        if schema == CALL and not re.fullmatch(r'[0-9a-f]{64}', str(message.get('idempotencyKey') or '')):
            raise Refuse('INVALID_REQUEST', 'an idempotency key is the 64-character digest the engine '
                         'computes; the connector will not invent one',
                         {'softwareId': message.get('softwareId'), 'key': 'idempotencyKey'})
        if schema == CALL:
            extra = [k for k in message if k not in
                     ('schema', 'kind', 'softwareId', 'softwareVersion', 'capability', 'arguments',
                      'idempotencyKey', 'timeoutSeconds', 'runId', 'credentialReferences', 'profile') +
                     ENGINE_ADDED_CALL_KEYS]
            if extra:
                raise Refuse('INVALID_REQUEST', 'the request carries keys the published call contract does '
                             'not define', {'schema': schema, 'keys': sorted(extra)})
        if schema == SESSION:
            if message['operation'] not in ('open', 'status', 'close'):
                raise Refuse('INVALID_REQUEST', 'unknown session operation',
                             {'operation': message['operation'], 'offered': ['open', 'status', 'close']})
        return message

    def _check_pilot_allowlist(self, schema, message):
        software_id = message.get('softwareId')
        capability = message.get('capability') if schema == CALL else None
        try:
            allowed_calls, allowed_software = _load_pilot_allowlist()
        except Refuse as refusal:
            named = dict(refusal.named)
            named['gate'] = 'pilot-allowlist'
            named['softwareId'] = software_id
            named['capability'] = capability
            raise Refuse('CAPABILITY_UNAVAILABLE', refusal.message, named)
        if schema == CALL:
            if (software_id, capability) not in allowed_calls:
                raise Refuse('CAPABILITY_UNAVAILABLE',
                             'target software/capability is not in the pilot allowlist (remains frozen)',
                             {'gate': 'pilot-allowlist', 'softwareId': software_id, 'capability': capability})
            return
        if schema == INVENTORY or schema == INSTANCE:
            if software_id not in allowed_software:
                raise Refuse('CAPABILITY_UNAVAILABLE',
                             'target software is not in the pilot allowlist (remains frozen)',
                             {'gate': 'pilot-allowlist', 'softwareId': software_id, 'capability': None})
            return
        if schema == SESSION:
            if message.get('operation') == 'open':
                raise Refuse('CAPABILITY_UNAVAILABLE',
                             'SESSION open is disabled by the pilot allowlist',
                             {'gate': 'pilot-allowlist', 'softwareId': software_id, 'capability': None})
            if software_id not in allowed_software:
                raise Refuse('CAPABILITY_UNAVAILABLE',
                             'target software is not in the pilot allowlist (remains frozen)',
                             {'gate': 'pilot-allowlist', 'softwareId': software_id, 'capability': None})
            return
        if schema == ADMIN and software_id is not None and software_id not in allowed_software:
            raise Refuse('CAPABILITY_UNAVAILABLE',
                         'target software is not in the pilot allowlist (remains frozen)',
                         {'gate': 'pilot-allowlist', 'softwareId': software_id, 'capability': None})

    def handle(self, message):
        schema = message.get('schema') if isinstance(message, dict) else None
        try:
            message = self.check_envelope(message)
            schema = message['schema']
            if schema == CALL or (schema == SESSION and message.get('operation') == 'open'):
                # S-15 ingress strip: never pass bare consented / consentToken downstream.
                message = {k: v for k, v in message.items() if k not in ('consented', 'consentToken')}
            self._check_pilot_allowlist(schema, message)
            if schema == CALL:
                return {'schema': CALL, 'kind': 'response', 'ok': True, 'result': self.call(message)}
            if schema == INVENTORY:
                return self.inventory(message)
            if schema == INSTANCE:
                return self.instance(message)
            if schema == SESSION:
                return self.session(message)
            return self.admin(message)
        except Refuse as refusal:
            error = {'code': refusal.code, 'message': refusal.message, 'retryable': refusal.retryable,
                     'named': refusal.named}
            if schema == SESSION:
                return {'schema': SESSION, 'kind': 'response', 'ok': False,
                        'state': refusal.state or 'SESSION_CLOSED', 'error': error}
            return {'schema': schema or CALL, 'kind': 'response', 'ok': False, 'error': error}
        except json.JSONDecodeError as error:
            return {'schema': schema or CALL, 'kind': 'response', 'ok': False,
                    'error': {'code': 'INVALID_REQUEST', 'retryable': False,
                              'message': 'the request is not valid JSON: %s' % error, 'named': {}}}
        except (ValueError, KeyError) as error:
            return {'schema': schema or CALL, 'kind': 'response', 'ok': False,
                    'error': {'code': 'SOFTWARE_CALL_FAILED', 'retryable': False,
                              'message': 'the connector could not read a recipe document: %s' % error,
                              'named': {}}}


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='shared software connector (architecture 3.2)')
    parser.add_argument('--config', required=True, help='platform connector config (JSON)')
    parser.add_argument('--request', help='a file holding one message; stdin otherwise')
    args = parser.parse_args(argv)
    try:
        config = _resolve_config(read_json(pathlib.Path(args.config)), args.config)
    except Refuse as refusal:
        print(json.dumps({'schema': ADMIN, 'kind': 'response', 'ok': False,
                          'error': {'code': refusal.code, 'retryable': refusal.retryable,
                                    'message': refusal.message, 'named': refusal.named}}, ensure_ascii=False))
        return 1
    except (OSError, ValueError) as error:
        print(json.dumps({'schema': ADMIN, 'kind': 'response', 'ok': False,
                          'error': {'code': 'GATEWAY_UNREACHABLE', 'retryable': False,
                                    'message': 'the connector config could not be read: %s' % error,
                                    'named': {'configKey': 'softwareGatewayConfig'}}}, ensure_ascii=False))
        return 1
    try:
        connector = Connector(config)
    except Refuse as refusal:
        print(json.dumps({'schema': ADMIN, 'kind': 'response', 'ok': False,
                          'error': {'code': refusal.code, 'retryable': refusal.retryable,
                                    'message': refusal.message, 'named': refusal.named}}, ensure_ascii=False))
        return 1
    raw = pathlib.Path(args.request).read_text(encoding='utf-8') if args.request else sys.stdin.read()
    try:
        message = json.loads(raw)
    except ValueError:
        message = None
    print(json.dumps(connector.handle(message), ensure_ascii=False))
    return 0


BaseConnector = Connector
class Connector(BaseConnector):
    def validate_arguments(self, rel, operation, arguments):
        if (rel.manifest.get('transport') or {}).get('protocol') not in ('mcp-sse', 'mcp-stdio', 'mcp-streamable-http'):
            return super().validate_arguments(rel, operation, arguments)
        from jsonschema import validators
        schema = read_json(rel.directory / operation['inputSchemaRef'])
        if not validators.validator_for(schema)(schema).is_valid(arguments):
            raise Refuse('INVALID_REQUEST', 'Native arguments do not match the frozen schema', {'softwareId': rel.software_id})
        return schema

    def build_argv(self, rel, recipe, invocation, interpreter, body, arguments, decl):
        if (rel.manifest.get('transport') or {}).get('protocol') in ('mcp-sse', 'mcp-stdio', 'mcp-streamable-http'):
            return ['<native-mcp>']
        return super().build_argv(rel, recipe, invocation, interpreter, body, arguments, decl)

    def native_spec(self, rel):
        native = (self.config.get('nativeMcpServers') or {}).get(rel.software_id)
        if not native:
            transport = rel.manifest.get('transport') or {}
            if transport.get('protocol') != 'mcp-sse':
                raise Refuse('CAPABILITY_UNAVAILABLE', 'Native MCP route is not configured', {'configKey': 'nativeMcpServers.' + rel.software_id})
            native = {'kind': 'sse', 'endpoint': transport.get('baseUrl'), 'protocolVersion': '2024-11-05'}
        spec = dict(native)
        for path, expected in (spec.get('programHashes') or {}).items():
            if not pathlib.Path(path).is_file() or file_sha256(pathlib.Path(path)) != expected:
                raise Refuse('SOFTWARE_DRIFT', 'Native MCP program changed', {'softwareId': rel.software_id, 'field': 'nativeMcpServers.*.programHashes'})
        spec['env'] = dict(spec.get('env') or {})
        spec['headers'] = dict(spec.get('headers') or {})
        self._native_secrets = []
        for section in ('env', 'headers'):
            for key, value in list(spec[section].items()):
                if str(value).startswith('reference:'):
                    provider = self.config.get('nativeCredentialProvider') or []
                    if not provider:
                        raise Refuse('CAPABILITY_UNAVAILABLE', 'A native credential provider is required', {'configKey': 'nativeCredentialProvider'})
                    result = subprocess.run(provider, input=json.dumps({'name': str(value)[10:]}).encode('utf-8'), capture_output=True, timeout=15)
                    if result.returncode:
                        raise Refuse('CAPABILITY_UNAVAILABLE', 'Referenced native credential is unavailable', {'reference': value})
                    try:
                        secret = json.loads(result.stdout.decode('utf-8'))['value']
                        if not isinstance(secret, str) or not secret:
                            raise ValueError()
                    except (ValueError, KeyError):
                        raise Refuse('CAPABILITY_UNAVAILABLE', 'Native credential provider returned no value', {'reference': value})
                    self._native_secrets.append(secret)
                    spec[section][key] = secret
        return spec

    def mcp_exchange(self, rel, method, params):
        from native_mcp import exchange, McpFailure
        try:
            value = exchange(self.native_spec(rel), method, params)['result']
            if method == 'tools/call':
                tool = next((tool for tool in (rel.snapshot.get('runtime') or {}).get('tools') or [] if tool.get('name') == (params or {}).get('name')), {})
                if tool.get('outputSchema'):
                    from jsonschema import validators
                    validator = validators.validator_for(tool['outputSchema'])(tool['outputSchema'])
                    if not validator.is_valid(value.get('structuredContent')):
                        raise Refuse('SOFTWARE_CALL_FAILED', 'Native tool output does not match its frozen schema', {'softwareId': rel.software_id, 'nativeCallMayHaveRun': True})
            encoded = json.dumps(value, ensure_ascii=False)
            for secret in self._native_secrets:
                encoded = encoded.replace(json.dumps(secret, ensure_ascii=False)[1:-1], '<credential>')
            return json.loads(encoded)
        except McpFailure as error:
            codes = {'SOFTWARE_TIMEOUT': 'SOFTWARE_TIMEOUT', 'GATEWAY_UNREACHABLE': 'GATEWAY_UNREACHABLE', 'EGRESS_DENIED': 'EGRESS_DENIED', 'MCP_REQUEST_FAILED': 'SOFTWARE_CALL_FAILED', 'MCP_TOOL_FAILED': 'SOFTWARE_CALL_FAILED'}
            raise Refuse(codes.get(error.code, 'CAPABILITY_UNAVAILABLE'), 'Native MCP request did not complete', {'softwareId': rel.software_id, 'reason': error.code, 'nativeCallMayHaveRun': method == 'tools/call'})
        finally:
            self._native_secrets = []

    def native_tools(self, rel):
        protocol = (rel.manifest.get('transport') or {}).get('protocol')
        if protocol not in ('mcp-sse', 'mcp-stdio', 'mcp-streamable-http'):
            return super().native_tools(rel)
        return [str(tool['name']) for tool in self.mcp_exchange(rel, 'tools/list', {})['tools']]

    def declared_endpoint(self, rel):
        spec = (self.config.get('nativeMcpServers') or {}).get(rel.software_id)
        if not spec or spec.get('kind') == 'stdio':
            return super().declared_endpoint(rel)
        parsed = urllib.parse.urlparse(str(spec.get('endpoint') or ''))
        if not parsed.hostname or parsed.scheme not in ('http', 'https') or parsed.username or parsed.password:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'Native endpoint is invalid', {'configKey': 'nativeMcpServers.*.endpoint'})
        return {'host': parsed.hostname, 'port': parsed.port or (443 if parsed.scheme == 'https' else 80), 'transport': 'mcp-http'}

    def attest(self, rel, capability_name, decl, message=None):
        protocol = (rel.manifest.get('transport') or {}).get('protocol')
        if protocol not in ('mcp-sse', 'mcp-stdio', 'mcp-streamable-http'):
            return super().attest(rel, capability_name, decl)
        if not rel.frozen or rel.snapshot_capability(capability_name) is None or rel.snapshot_capability(capability_name).get('frozen') is False:
            raise Refuse('CAPABILITY_UNAVAILABLE', 'Native capability is not frozen', {'softwareId': rel.software_id, 'capability': capability_name})
        operation = self.operation(rel, decl, capability_name)
        perms = self.permissions(rel, operation)
        message = message or {}
        # Profile, target origin and credentials precede any network attestation.
        self.check_profile(rel, perms, message)
        flattened = {}
        def collect(value, prefix=''):
            if isinstance(value, dict):
                for name, item in value.items():
                    collect(item, prefix + '/' + str(name))
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    collect(item, prefix + '/' + str(index))
            else:
                flattened[prefix] = value
        collect(message.get('arguments') or {})
        self.check_paths(rel, flattened)
        self.check_network(rel, perms, flattened)
        self.check_credentials(rel, perms, message)
        route = (self.config.get('nativeMcpServers') or {}).get(rel.software_id) or {}
        required = {value for section in ('env', 'headers') for value in (route.get(section) or {}).values() if str(value).startswith('reference:')}
        if not required.issubset(set(message.get('credentialReferences') or [])):
            raise Refuse('CAPABILITY_UNAVAILABLE', 'Native credential references are required', {'required': sorted(required)})
        self.check_consent(rel, operation, message)
        endpoint = self.declared_endpoint(rel)
        if endpoint:
            profile = self.profiles.get(message.get('profile')) or {}
            if not profile.get('hosts') or endpoint['host'] not in profile['hosts'] or not profile.get('ports') or endpoint['port'] not in profile['ports']:
                raise Refuse('EGRESS_DENIED', 'Native origin is outside the declared profile', {'softwareId': rel.software_id, 'profile': message.get('profile')})
            if perms.get('network') == 'none' or (perms.get('network') == 'loopback' and endpoint['host'] not in ('localhost', '127.0.0.1', '::1')):
                raise Refuse('EGRESS_DENIED', 'Native origin exceeds capability network permission', {'softwareId': rel.software_id})
        expected = (rel.snapshot.get('runtime') or {}).get('tools') or []
        live = self.mcp_exchange(rel, 'tools/list', {})['tools']
        def identities(tools):
            return sorted([{'name': tool.get('name'), 'inputSchema': tool.get('inputSchema'), 'outputSchema': tool.get('outputSchema'), 'annotations': tool.get('annotations')} for tool in tools], key=lambda tool: str(tool.get('name')))
        if identities(expected) != identities(live):
            raise Refuse('SOFTWARE_DRIFT', 'Native tool names or schemas changed', {'softwareId': rel.software_id, 'field': 'capabilities.snapshot.json#runtime.tools'})
        return {'mode': 'native-tools-list', 'frozenAt': rel.snapshot.get('generatedAt')}


if __name__ == '__main__':
    sys.exit(main())
